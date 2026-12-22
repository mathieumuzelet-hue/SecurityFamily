"""Find the phones (mobile_app notify services) of a person."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import slugify

_MOBILE_APP = "mobile_app"
_PREFIX = f"{_MOBILE_APP}_"


def find_notify_services(hass: HomeAssistant, person_id: str) -> list[str]:
    """Return the notify services of the phones of a person, best match only.

    1. The phones linked to the person entity (its `mobile_app` trackers).
    2. The phone named exactly like the person.
    3. The only phone whose name contains the person's name as whole words.

    Guesses (2 and 3) never return a phone linked to another person.
    """
    linked = _linked_services(hass, person_id)
    if linked:
        return linked

    taken = {
        service
        for state in hass.states.async_all("person")
        if state.entity_id != person_id
        for service in _linked_services(hass, state.entity_id)
    }
    free = [
        service
        for service in hass.services.async_services().get("notify", {})
        if service.startswith(_PREFIX) and service not in taken
    ]
    name = person_id.split(".")[-1].lower()
    if f"{_PREFIX}{name}" in free:
        return [f"{_PREFIX}{name}"]
    partial = [s for s in free if f"_{name}_" in f"_{s.removeprefix(_PREFIX)}_"]
    return partial if len(partial) == 1 else []


def _linked_services(hass: HomeAssistant, person_id: str) -> list[str]:
    state = hass.states.get(person_id)
    if state is None:
        return []
    registry = er.async_get(hass)
    services: list[str] = []
    for tracker_id in state.attributes.get("device_trackers") or []:
        tracker = registry.async_get(tracker_id)
        if tracker is None or tracker.platform != _MOBILE_APP or not tracker.config_entry_id:
            continue
        entry = hass.config_entries.async_get_entry(tracker.config_entry_id)
        service = _service_of(hass, entry) if entry else None
        if service and service not in services and hass.services.has_service("notify", service):
            services.append(service)
    return services


def _service_of(hass: HomeAssistant, entry: Any) -> str | None:
    """Return the notify service of a mobile_app config entry.

    Same lookup as `mobile_app.util.get_notify_service`: the webhook id tells
    apart two phones with the same name, which their service name does not.
    """
    data = hass.data.get(_MOBILE_APP)
    platform = data.get("notify") if isinstance(data, dict) else None
    targets = getattr(platform, "registered_targets", None)
    if targets is not None:
        webhook_id = entry.data.get("webhook_id")
        return next((name for name, target in targets.items() if target == webhook_id), None)
    # Private to Home Assistant: should it move, rebuild the service name.
    device_name = entry.data.get("device_name")
    return slugify(f"{_PREFIX}{device_name}") if device_name else None
