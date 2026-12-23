"""Sensor platform for Shelter Finder."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_call_later, async_track_state_change_event
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .alert_coordinator import AlertCoordinator, FoundPlace
from .const import CONF_PERSONS, DOMAIN, MOVED_M
from .coordinator import ShelterUpdateCoordinator
from .routing import haversine_distance

_LOGGER = logging.getLogger(__name__)

# A phone on the move causes at most one search, so one request, in this time.
MOVE_DELAY_S = 30

# How the unique ids of the sensors of a person end, and no other one.
PERSON_SENSOR_SUFFIXES = ("_nearest", "_distance", "_eta")


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    data = hass.data[DOMAIN][entry.entry_id]
    coordinator = data["coordinator"]
    alert_coordinator = data["alert_coordinator"]
    persons = {**entry.data, **entry.options}.get(CONF_PERSONS, [])

    entities: list[SensorEntity] = []
    for person_id in persons:
        person_name = person_id.split(".")[-1]
        entities.extend(
            cls(coordinator, alert_coordinator, person_id, person_name)
            for cls in (ShelterNearestSensor, ShelterDistanceSensor, ShelterETASensor)
        )
    _remove_old_person_sensors(hass, entry, {entity.unique_id for entity in entities})
    async_add_entities(entities, update_before_add=True)
    # Updating this one downloads the shelter list: the setup must not wait for it.
    async_add_entities([ShelterAlertTypeSensor(coordinator, alert_coordinator)])


@callback
def _remove_old_person_sensors(
    hass: HomeAssistant, entry: ConfigEntry, current: set[str | None],
) -> None:
    """Forget the sensors of the people who are no longer followed."""
    registry = er.async_get(hass)
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        if (
            entity.domain == "sensor"
            and entity.unique_id.endswith(PERSON_SENSOR_SUFFIXES)
            and entity.unique_id not in current
        ):
            registry.async_remove(entity.entity_id)


class _RoutingBackedSensorMixin:
    """The recommended shelter, shared by the nearest/distance/ETA sensors.

    During an alert, the place the phones were told about, if there is one.
    After the last reminder, only until the person moves or the list changes.
    """

    _cached_shelter: dict[str, Any] | None = None
    # The list, the alert and the threats of the last search; None when the
    # place comes from the phones.
    _computed_from: tuple[Any, ...] | None = None
    # Told to the phones, but since replaced here by a search.
    _replaced: FoundPlace | None = None
    _searched_at: tuple[float, float] | None = None
    _refresh_task: asyncio.Task[None] | None = None
    _unsub_move: Callable[[], None] | None = None

    @property
    def available(self) -> bool:
        """Unavailable, not unknown, while there is nothing to choose from."""
        return self.coordinator.has_list or bool(self.coordinator.data)

    def _basis(self) -> tuple[Any, ...]:
        alerts = self._alert_coordinator
        return self.coordinator.data, alerts.alert_id, tuple(alerts.rated_threats)

    def _is_current(self, basis: tuple[Any, ...] | None) -> bool:
        current = self._basis()
        # An equal but new list asks for a new search: someone was located.
        return basis is not None and basis[0] is current[0] and basis[1:] == current[1:]

    def _use_found_place(self) -> bool:
        """Take the place the phones were told about, if it still counts."""
        found = self._alert_coordinator.found_place(self._person_id)
        if found is None or found is self._replaced:
            return False
        if found.shelters is not self.coordinator.data and self._may_replace():
            self._replace_found_place()
            return False
        self._cached_shelter, self._computed_from = found.place, None
        self._searched_at = found.position
        return True

    def _may_replace(self) -> bool:
        """Return True if no notification will come with a newer place."""
        return not self._alert_coordinator.should_re_notify(self._person_id)

    def _replace_found_place(self) -> None:
        """Search from now on, and keep showing the place meanwhile."""
        found = self._alert_coordinator.found_place(self._person_id)
        if found is not None and found is not self._replaced:
            self._replaced, self._cached_shelter = found, found.place
            self._computed_from = (None, *self._basis()[1:])

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(async_track_state_change_event(
            self.hass, self._person_id, self._person_changed,
        ))

    async def async_will_remove_from_hass(self) -> None:
        self._cancel_refresh()
        if self._unsub_move is not None:
            self._unsub_move()
        await super().async_will_remove_from_hass()

    @callback
    def _handle_coordinator_update(self) -> None:
        if self._use_found_place():
            self._cancel_refresh()
            self.async_write_ha_state()
            self._check_move()  # maybe before the last reminder or being safe
        elif self._is_current(self._computed_from):
            self.async_write_ha_state()
        else:
            self._start_refresh()

    def _has_moved(self) -> bool:
        position = self._alert_coordinator.position_of(self._person_id)
        if position is None:
            return False
        found = self._alert_coordinator.found_place(self._person_id)
        if found is not None and found is not self._replaced and not self._may_replace():
            return False
        return (
            self._searched_at is None
            or haversine_distance(*self._searched_at, *position) >= MOVED_M
        )

    @callback
    def _person_changed(self, _event: Event) -> None:
        self._check_move()

    def _check_move(self) -> None:
        if self._unsub_move is not None or not self._has_moved():
            return
        if self._searched_at is None:  # located at last: no need to wait
            self._replace_found_place()
            self._start_refresh()
        else:
            self._unsub_move = async_call_later(self.hass, MOVE_DELAY_S, self._after_move)

    @callback
    def _after_move(self, _now: datetime) -> None:
        self._unsub_move = None
        if self._has_moved():  # not if already searched, or back
            self._replace_found_place()
            self._start_refresh()

    def _start_refresh(self) -> None:
        # Not async_schedule_update_ha_state: it ignores the request while a
        # search is running, and an alert must not wait for that one.
        self._cancel_refresh()
        self._refresh_task = self.hass.async_create_task(self._refresh())
        if not self._refresh_task.done():
            # Waiting for routes: do not leave the place of another alert.
            self.async_write_ha_state()

    def _cancel_refresh(self) -> None:
        if self._refresh_task is not None:
            self._refresh_task.cancel()

    async def _refresh(self) -> None:
        try:
            await self.async_update()
        except Exception:
            _LOGGER.exception("Shelter search failed for %s", self._person_id)
        self.async_write_ha_state()

    async def async_update(self) -> None:
        # Again if the alert or the list changes during the search.
        while not self._use_found_place():
            basis = self._basis()
            if self._computed_from is None or self._computed_from[1:] != basis[1:]:
                # It may be dangerous now: show nothing rather than that.
                self._cached_shelter = None
            self._computed_from = basis
            self._searched_at = self._alert_coordinator.position_of(self._person_id)
            shelter = await self._alert_coordinator.get_recommended_shelter(self._person_id)
            if self._is_current(basis) and not self._use_found_place():
                # Someone who lost their position keeps the place of this alert.
                if self._searched_at is not None or not self._alert_coordinator.is_active:
                    self._cached_shelter = shelter
                return


class ShelterNearestSensor(_RoutingBackedSensorMixin, CoordinatorEntity, SensorEntity):
    _attr_has_entity_name = True
    _attr_icon = "mdi:shield-home"

    def __init__(self, coordinator: ShelterUpdateCoordinator, alert_coordinator: AlertCoordinator, person_id: str, person_name: str) -> None:
        super().__init__(coordinator)
        self._alert_coordinator = alert_coordinator
        self._person_id = person_id
        self._attr_unique_id = f"{DOMAIN}_{person_name}_nearest"
        self._attr_name = f"{person_name} shelter nearest"

    @property
    def native_value(self) -> str | None:
        return self._cached_shelter["name"] if self._cached_shelter else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        s = self._cached_shelter
        if s is None:
            return {}
        return {
            "latitude": s.get("latitude"),
            "longitude": s.get("longitude"),
            "shelter_type": s.get("shelter_type"),
            "source": s.get("source"),
            "distance_m": s.get("distance_m"),
            "score": s.get("score"),
            "route_source": s.get("route_source"),
        }


class ShelterDistanceSensor(_RoutingBackedSensorMixin, CoordinatorEntity, SensorEntity):
    _attr_has_entity_name = True
    _attr_native_unit_of_measurement = "m"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:map-marker-distance"

    def __init__(self, coordinator: ShelterUpdateCoordinator, alert_coordinator: AlertCoordinator, person_id: str, person_name: str) -> None:
        super().__init__(coordinator)
        self._alert_coordinator = alert_coordinator
        self._person_id = person_id
        self._attr_unique_id = f"{DOMAIN}_{person_name}_distance"
        self._attr_name = f"{person_name} shelter distance"

    @property
    def native_value(self) -> int | None:
        return self._cached_shelter["distance_m"] if self._cached_shelter else None


class ShelterETASensor(_RoutingBackedSensorMixin, CoordinatorEntity, SensorEntity):
    _attr_has_entity_name = True
    _attr_native_unit_of_measurement = "min"
    _attr_icon = "mdi:clock-fast"

    def __init__(self, coordinator: ShelterUpdateCoordinator, alert_coordinator: AlertCoordinator, person_id: str, person_name: str) -> None:
        super().__init__(coordinator)
        self._alert_coordinator = alert_coordinator
        self._person_id = person_id
        self._attr_unique_id = f"{DOMAIN}_{person_name}_eta"
        self._attr_name = f"{person_name} shelter ETA"

    @property
    def native_value(self) -> float | None:
        if self._cached_shelter is None:
            return None
        return self._cached_shelter.get("eta_minutes")


class ShelterAlertTypeSensor(CoordinatorEntity, SensorEntity):
    _attr_has_entity_name = True
    _attr_unique_id = f"{DOMAIN}_alert_type"
    _attr_name = "Alert type"
    _attr_icon = "mdi:alert"

    def __init__(self, coordinator: ShelterUpdateCoordinator, alert_coordinator: AlertCoordinator) -> None:
        super().__init__(coordinator)
        self._alert_coordinator = alert_coordinator

    @property
    def available(self) -> bool:
        return True  # an alert does not depend on the shelter list

    @property
    def native_value(self) -> str:
        if self._alert_coordinator.is_active and self._alert_coordinator.threat_type:
            return self._alert_coordinator.threat_type
        return "none"
