"""Sensor platform for Shelter Finder."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .alert_coordinator import AlertCoordinator
from .const import CONF_PERSONS, DOMAIN
from .coordinator import ShelterUpdateCoordinator

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    data = hass.data[DOMAIN][entry.entry_id]
    coordinator = data["coordinator"]
    alert_coordinator = data["alert_coordinator"]
    persons = entry.data.get(CONF_PERSONS, [])

    entities: list[SensorEntity] = []
    for person_id in persons:
        person_name = person_id.split(".")[-1]
        entities.extend(
            cls(coordinator, alert_coordinator, person_id, person_name)
            for cls in (ShelterNearestSensor, ShelterDistanceSensor, ShelterETASensor)
        )
    async_add_entities(entities, update_before_add=True)
    # Updating this one downloads the shelter list: the setup must not wait for it.
    async_add_entities([ShelterAlertTypeSensor(coordinator, alert_coordinator)])


class _RoutingBackedSensorMixin:
    """The recommended shelter, shared by the nearest/distance/ETA sensors."""

    _cached_shelter: dict[str, Any] | None = None
    # The list, the alert and the threats of the last search.
    _computed_from: tuple[Any, ...] | None = None
    _refresh_task: asyncio.Task[None] | None = None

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

    @callback
    def _handle_coordinator_update(self) -> None:
        if self._is_current(self._computed_from):
            self.async_write_ha_state()
            return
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

    async def async_will_remove_from_hass(self) -> None:
        self._cancel_refresh()
        await super().async_will_remove_from_hass()

    async def _refresh(self) -> None:
        try:
            await self.async_update()
        except Exception:
            _LOGGER.exception("Shelter search failed for %s", self._person_id)
        self.async_write_ha_state()

    async def async_update(self) -> None:
        while True:
            basis = self._basis()
            if self._computed_from is not None and self._computed_from[1:] != basis[1:]:
                # It may be dangerous now: show nothing rather than that.
                self._cached_shelter = None
            self._computed_from = basis
            shelter = await self._alert_coordinator.get_recommended_shelter(self._person_id)
            if self._is_current(basis):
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
