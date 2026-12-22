"""The single path from a trigger to the entities, phones and speakers."""

from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from collections.abc import Callable, Coroutine, Iterable
from datetime import datetime, timedelta
from typing import Any

from homeassistant.components import persistent_notification
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.event import async_track_time_interval

from .alert_coordinator import AlertCoordinator
from .const import DOMAIN, SHELTER_LABELS_FR
from .coordinator import ShelterUpdateCoordinator
from .notify_targets import find_notify_services
from .tts_service import TTSService

_LOGGER = logging.getLogger(__name__)

ACTION_EVENT = "mobile_app_notification_action"

# Beyond this, the shelter is chosen on straight-line distances.
SHELTER_LOOKUP_TIMEOUT_S = 3
SEND_TIMEOUT_S = 20

# Rings even in silent or do-not-disturb mode, if the phone allows it.
# https://companion.home-assistant.io/docs/notifications/critical-notifications
CRITICAL_DATA: dict[str, Any] = {
    # Android
    "ttl": 0,
    "priority": "high",
    "channel": "alarm_stream",
    # iOS
    "push": {"sound": {"name": "default", "critical": 1, "volume": 1.0}},
}
QUIET_DATA: dict[str, Any] = {"priority": "normal"}


def _object_id(person_id: str) -> str:
    return person_id.split(".")[-1]


def _tag(person_id: str) -> str:
    """Return the tag that makes each notification replace the previous one.

    One per person, as two people may share a device.
    """
    return f"{DOMAIN}_alert_{_object_id(person_id)}"


class AlertDispatcher:
    """Starts, repeats and ends alerts, whatever triggered them."""

    def __init__(
        self,
        hass: HomeAssistant,
        coordinator: ShelterUpdateCoordinator,
        alert_coordinator: AlertCoordinator,
        tts_service: TTSService | None = None,
    ) -> None:
        self._hass = hass
        self._coordinator = coordinator
        self._alerts = alert_coordinator
        self._tts = tts_service
        self._message = ""
        # People whose phone still shows an alert.
        self._notified: set[str] = set()
        self._tasks: set[asyncio.Task[None]] = set()
        # Keep the notifications of a person in order.
        self._locks: defaultdict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
        self._unsub_action: Callable[[], None] | None = None
        self._unsub_reminders: Callable[[], None] | None = None

    @property
    def is_active(self) -> bool:
        return self._alerts.is_active

    @property
    def is_drill(self) -> bool:
        return self._alerts.is_drill

    @property
    def triggered_by(self) -> str | None:
        return self._alerts.triggered_by

    @callback
    def async_start(self) -> None:
        """Listen to the buttons of the notifications."""
        if self._unsub_action is None:
            self._unsub_action = self._hass.bus.async_listen(ACTION_EVENT, self._handle_action)

    @callback
    def async_stop(self) -> None:
        """Stop listening, reminding and sending.

        A voice announcement goes on, so that the volume is restored.
        """
        if self._unsub_action is not None:
            self._unsub_action()
            self._unsub_action = None
        self._stop_reminders()
        self._cancel_sends()

    @callback
    def trigger(
        self,
        threat_type: str,
        triggered_by: str = "manual",
        drill: bool = False,
        message: str = "",
    ) -> None:
        """Start an alert, replacing the active one. Does not wait for the sends.

        A drill never replaces a real alert: ServiceValidationError is raised.
        """
        if drill and self._alerts.is_active and not self._alerts.is_drill:
            _LOGGER.warning("Drill refused: a real alert is active")
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="drill_during_real_alert",
            )
        self._alerts.trigger(threat_type, triggered_by=triggered_by, drill=drill)
        self._message = message
        self._stop_reminders()
        self._cancel_sends()
        for person_id in self._alerts.persons:
            self._alerts.record_notification(person_id)
        if any(map(self._alerts.should_re_notify, self._alerts.persons)):
            self._unsub_reminders = async_track_time_interval(
                self._hass,
                self._remind,
                timedelta(minutes=self._alerts.re_notification_interval),
            )
        self._send(self._announce(self._alerts.persons, with_voice=True))
        self._refresh_entities()

    @callback
    def cancel(self) -> None:
        """End the active alert and tell everyone who was notified."""
        was_active, was_drill = self._alerts.is_active, self._alerts.is_drill
        self._alerts.cancel()
        if was_active:
            self._stop_reminders()
            self._cancel_sends()
            self._send(self._announce_end(was_drill))
        self._refresh_entities()

    @callback
    def confirm_safe(self, person_id: str) -> None:
        """Record that a person is safe, which stops their reminders."""
        self._alerts.confirm_safe(person_id)
        if self._alerts.all_safe:
            self._stop_reminders()
        self._refresh_entities()

    # -- Reminders and confirmation ----------------------------------------

    @callback
    def _remind(self, _now: datetime) -> None:
        pending = [p for p in self._alerts.persons if self._alerts.should_re_notify(p)]
        for person_id in pending:
            self._alerts.record_notification(person_id)
        if not any(map(self._alerts.should_re_notify, pending)):
            self._stop_reminders()
        if pending:
            self._send(self._announce(pending))

    def _stop_reminders(self) -> None:
        if self._unsub_reminders is not None:
            self._unsub_reminders()
            self._unsub_reminders = None

    def _safe_action(self, person_id: str) -> str:
        """Return an action id that is only valid for the active alert."""
        return f"{DOMAIN}_safe_{self._alerts.alert_id}_{_object_id(person_id)}".upper()

    @callback
    def _handle_action(self, event: Event) -> None:
        if not self._alerts.is_active:
            return
        action = event.data.get("action")
        for person_id in self._alerts.persons:
            if action == self._safe_action(person_id):
                self.confirm_safe(person_id)

    # -- Sending -----------------------------------------------------------

    def _send(self, coro: Coroutine[Any, Any, None]) -> None:
        task = self._hass.async_create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def _cancel_sends(self) -> None:
        for task in self._tasks:
            task.cancel()

    def _refresh_entities(self) -> None:
        try:
            # Not async_set_updated_data, which would put off the next download.
            self._coordinator.async_update_listeners()
        except Exception:
            _LOGGER.exception("Failed to refresh the entities")

    async def _announce(self, persons: Iterable[str], with_voice: bool = False) -> None:
        alert_id = self._alerts.alert_id
        persons = list(persons)
        positions = {p: self._alerts.position_of(p) for p in persons}
        known = self._coordinator.data
        # As tasks of Home Assistant, which start at once: without a route to
        # wait for, the entities have nothing to search themselves.
        found = await asyncio.gather(*(
            self._hass.async_create_task(self._find_shelter(p)) for p in persons
        ))
        shelters = dict(zip(persons, found))
        if self._alerts.alert_id != alert_id:
            return
        # The entities show the same places, without waiting for the phones.
        for person_id, shelter in shelters.items():
            self._alerts.store_place(
                alert_id, person_id, shelter, positions[person_id], known,
            )
        self._refresh_entities()
        if with_voice and self._tts is not None:
            # Not among the sends: it must finish to restore the volume.
            self._hass.async_create_task(self._speak(
                self._tts, {p: s for p, s in shelters.items() if s is not None},
            ))
        results = await asyncio.gather(*(
            self._notify_alert(alert_id, person_id, shelter)
            for person_id, shelter in shelters.items()
        ), return_exceptions=True)
        for person_id, result in zip(shelters, results):
            if isinstance(result, Exception):
                _LOGGER.error("Failed to notify %s", person_id, exc_info=result)

    async def _find_shelter(self, person_id: str) -> dict[str, Any] | None:
        """Return the best shelter from the current position, or None."""
        try:
            async with asyncio.timeout(SHELTER_LOOKUP_TIMEOUT_S):
                return await self._alerts.get_best_shelter(person_id)
        except TimeoutError:
            _LOGGER.warning("Routing is too slow, using straight-line distances")
        except Exception:
            _LOGGER.exception("Shelter search failed for %s, trying without routing", person_id)
        try:
            return await self._alerts.get_best_shelter(person_id, use_routing=False)
        except Exception:
            _LOGGER.exception("No shelter could be searched for %s", person_id)
            return None

    async def _notify_alert(
        self, alert_id: str | None, person_id: str, shelter: dict[str, Any] | None,
    ) -> None:
        async with self._locks[person_id]:
            if self._alerts.alert_id != alert_id or person_id in self._alerts.persons_safe:
                return
            services = find_notify_services(self._hass, person_id)
            self._report_phone(person_id, found=bool(services))
            self._notified.add(person_id)
            await self._notify(services, self._alert_payload(person_id, shelter))

    async def _announce_end(self, was_drill: bool) -> None:
        await asyncio.gather(*(
            self._notify_end(person_id, was_drill) for person_id in sorted(self._notified)
        ))

    async def _notify_end(self, person_id: str, was_drill: bool) -> None:
        async with self._locks[person_id]:
            if self._alerts.is_active:
                return  # the new alert replaces the old one by itself
            await self._notify(find_notify_services(self._hass, person_id), {
                "title": f"{'[EXERCICE] ' if was_drill else ''}Shelter Finder - alerte terminée",
                "message": "L'exercice est terminé." if was_drill else "L'alerte est terminée.",
                "data": {"tag": _tag(person_id), **QUIET_DATA},
            })
            self._notified.discard(person_id)

    def _alert_payload(self, person_id: str, shelter: dict[str, Any] | None) -> dict[str, Any]:
        threat_type = self._alerts.threat_type or ""
        is_drill = self._alerts.is_drill
        data: dict[str, Any] = {
            "actions": [{"action": self._safe_action(person_id), "title": "Je suis à l'abri"}],
            "tag": _tag(person_id),
            **(QUIET_DATA if is_drill else CRITICAL_DATA),
        }
        text = f"ALERTE {threat_type.upper()}\n"
        if shelter is None:
            text += "Aucun abri adapté connu pour votre position.\nSuivez les consignes des autorités."
        else:
            shelter_type = shelter.get("shelter_type", "?")
            name = shelter.get("name") or "sans nom"
            label = SHELTER_LABELS_FR.get(shelter_type, shelter_type)
            text += (
                f"Abri: {name if name == label else f'{name} ({label})'}\n"
                f"Distance: {shelter['distance_m']}m - ETA: {shelter.get('eta_minutes', '?')} min\n"
            )
            data["url"] = data["clickAction"] = (
                "https://www.google.com/maps/dir/?api=1"
                f"&destination={shelter['latitude']},{shelter['longitude']}"
                "&travelmode=walking"
            )
        if self._message:
            text = f"{self._message}\n\n{text}"
        return {
            "title": f"{'[EXERCICE] ' if is_drill else ''}Shelter Finder - {threat_type}",
            "message": text,
            "data": data,
        }

    async def _notify(self, services: list[str], payload: dict[str, Any]) -> None:
        await asyncio.gather(*(self._call(service, payload) for service in services))

    async def _call(self, service: str, payload: dict[str, Any]) -> None:
        try:
            async with asyncio.timeout(SEND_TIMEOUT_S):
                await self._hass.services.async_call("notify", service, payload, blocking=True)
        except Exception:
            _LOGGER.exception("Failed to send a notification with notify.%s", service)

    def _report_phone(self, person_id: str, found: bool) -> None:
        notification_id = f"{DOMAIN}_no_phone_{_object_id(person_id)}"
        if found:
            persistent_notification.async_dismiss(self._hass, notification_id)
            return
        _LOGGER.warning(
            "No phone found for %s, who was not notified: link the companion app's "
            "device tracker to this person", person_id,
        )
        state = self._hass.states.get(person_id)
        name = state.name if state else person_id
        persistent_notification.async_create(
            self._hass,
            f"{name} n'a pas reçu l'alerte : aucun téléphone trouvé.\n\n"
            "Installez l'application Home Assistant sur son téléphone, puis associez-le "
            "à cette personne dans Paramètres > Personnes.",
            title="Shelter Finder",
            notification_id=notification_id,
        )

    async def _speak(self, tts: TTSService, shelters: dict[str, dict[str, Any]]) -> None:
        try:
            await tts.async_announce(
                threat_type=self._alerts.threat_type or "",
                shelters_by_person=shelters,
                is_drill=self._alerts.is_drill,
            )
        except Exception:
            _LOGGER.exception("Voice announcement failed")
