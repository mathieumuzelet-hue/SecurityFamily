"""Binary sensor platform for Shelter Finder."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .alert_coordinator import AlertCoordinator
from .const import DOMAIN, GOOD_RATING
from .coordinator import ShelterUpdateCoordinator
from .shelter_logic import rate_type
from .source_health import SourceHealth, SourceStatus


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    data = hass.data[DOMAIN][entry.entry_id]
    coordinator = data["coordinator"]
    alert_coordinator = data["alert_coordinator"]
    manager = data.get("alert_provider_manager")
    async_add_entities([
        ShelterAlertBinarySensor(coordinator, alert_coordinator),
        AlertSourceProblemBinarySensor(entry.entry_id, manager.health if manager else None),
    ])


class ShelterAlertBinarySensor(CoordinatorEntity, BinarySensorEntity):
    _attr_has_entity_name = True
    _attr_unique_id = f"{DOMAIN}_alert"
    _attr_name = "Alert"
    _attr_device_class = BinarySensorDeviceClass.SAFETY
    _attr_icon = "mdi:alarm-light"
    # Too long for the history, and of no use there.
    _unrecorded_attributes = frozenset({"shelters"})

    def __init__(self, coordinator: ShelterUpdateCoordinator, alert_coordinator: AlertCoordinator) -> None:
        super().__init__(coordinator)
        self._alert_coordinator = alert_coordinator

    @property
    def available(self) -> bool:
        return True  # an alert does not depend on the shelter list

    @property
    def is_on(self) -> bool:
        return self._alert_coordinator.is_active

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        ac = self._alert_coordinator
        shelters = self.coordinator.data or []
        rated_for, enabled = ac.rated_threats, ac.enabled_threats
        shelter_list = [
            {"name": s.get("name", ""), "lat": s.get("latitude"), "lon": s.get("longitude"),
             "type": s.get("shelter_type", ""), "source": s.get("source", "osm"),
             "rating": round(rate_type(s.get("shelter_type", ""), rated_for), 1),
             "good_for": [
                 t for t in enabled if rate_type(s.get("shelter_type", ""), [t]) >= GOOD_RATING
             ]}
            for s in shelters if s.get("latitude") and s.get("longitude")
        ]
        return {
            "threat_type": ac.threat_type,
            "triggered_at": str(ac.triggered_at) if ac.triggered_at else None,
            "triggered_by": ac.triggered_by,
            "persons_total": list(ac.persons),
            "persons_safe": ac.persons_safe,
            "drill": bool(ac.is_drill),
            "rated_for": rated_for,
            "shelters": shelter_list,
            # None, not 0, while nothing is known.
            "shelter_count": (
                len(shelter_list) if shelter_list or self.coordinator.has_list else None
            ),
            "shelter_list": self.coordinator.list_status,
        }


class AlertSourceProblemBinarySensor(BinarySensorEntity):
    """On when automatic alerts cannot be received.

    Unknown when no source is enabled or before the first poll. Independent
    from the shelter coordinator, whose own failures would hide this one.
    """

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_name = "Alert source problem"
    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    def __init__(self, entry_id: str, health: SourceHealth | None) -> None:
        self._attr_unique_id = f"{entry_id}_alert_source_problem"
        self._health = health

    async def async_added_to_hass(self) -> None:
        if self._health is not None:
            self.async_on_remove(self._health.async_add_listener(self.async_write_ha_state))

    @property
    def is_on(self) -> bool | None:
        status = self._health.worst if self._health else None
        return None if status is None else status.consecutive_failures > 0

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        status = self._health.worst if self._health else None
        if status is None:
            status = SourceStatus("")
        return {
            "source": status.source or None,
            "department": status.department,
            "last_success": status.last_success and status.last_success.isoformat(),
            "last_error": status.last_error,
            "last_error_at": status.last_error_at and status.last_error_at.isoformat(),
            "consecutive_failures": status.consecutive_failures,
        }
