"""Orchestrator for the French government alert sources."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Callable

from homeassistant.core import HomeAssistant
from homeassistant.helpers.event import async_track_time_interval

from .alert_coordinator import AlertCoordinator
from .alert_providers.base import (
    AlertProvider,
    GouvAlert,
    meets_min_severity,
)
from .const import SEVERITY_RANK
from .source_health import SourceHealth

_LOGGER = logging.getLogger(__name__)

_PROVIDER_TRIGGER_PREFIX = "provider:"


def _rank(alert: GouvAlert) -> int:
    return SEVERITY_RANK.get(alert.severity, -1)


class AlertProviderManager:
    """Polls providers, filters alerts, drives AlertCoordinator."""

    def __init__(
        self,
        hass: HomeAssistant,
        providers: list[AlertProvider],
        alert_coordinator: AlertCoordinator,
        trigger_callback: Callable[[], None],
        polling_interval: int,
        auto_cancel: bool,
        min_severity: str,
        zone_entity_id: str = "zone.home",
        cancel_callback: Callable[[], None] | None = None,
        entry_id: str = "",
    ) -> None:
        self._hass = hass
        self.health = SourceHealth(hass, entry_id)
        self._providers = providers
        self._coord = alert_coordinator
        self._trigger_callback = trigger_callback
        self._cancel_callback = cancel_callback
        self._polling_interval = polling_interval
        self._auto_cancel = auto_cancel
        self._min_severity = min_severity
        self._zone_entity_id = zone_entity_id
        # Alerts in force already announced, by event key.
        self._known: dict[str, GouvAlert] = {}
        # The alert behind the active Shelter Finder alert, if we started it.
        self._active: GouvAlert | None = None
        self._unsub: Callable[[], None] | None = None
        self._in_flight: asyncio.Task | None = None

    @property
    def known_alert_ids(self) -> set[str]:
        return {alert.alert_id for alert in self._known.values()}

    async def async_start(self) -> None:
        """Start periodic polling."""
        if self._unsub is not None:
            return
        # Poll at once, but without making the setup wait for the network.
        self._in_flight = self._hass.async_create_background_task(
            self.async_poll_once(), "shelter_finder first alert poll",
        )
        self._unsub = async_track_time_interval(
            self._hass,
            self._scheduled_tick,
            timedelta(seconds=self._polling_interval),
        )
        _LOGGER.info(
            "AlertProviderManager started: %d provider(s), interval=%ss",
            len(self._providers), self._polling_interval,
        )

    async def async_stop(self) -> None:
        """Stop periodic polling."""
        if self._unsub is not None:
            self._unsub()
            self._unsub = None
        if self._in_flight is not None and not self._in_flight.done():
            self._in_flight.cancel()
            try:
                await self._in_flight
            except asyncio.CancelledError:
                pass
            except Exception as err:  # pragma: no cover
                _LOGGER.debug(
                    "In-flight poll raised during async_stop: %s", err, exc_info=True,
                )
        self._in_flight = None
        self.health.clear_issues()

    async def _scheduled_tick(self, _now) -> None:
        if self._in_flight is not None and not self._in_flight.done():
            _LOGGER.debug("Previous poll still running, skipping tick")
            return
        self._in_flight = self._hass.async_create_task(self.async_poll_once())

    def _home_position(self) -> tuple[float | None, float | None]:
        home = self._hass.states.get(self._zone_entity_id)
        if home is None:
            return None, None
        return home.attributes.get("latitude"), home.attributes.get("longitude")

    async def async_poll_once(self) -> None:
        """Run one full poll cycle across all providers."""
        lat, lon = self._home_position()
        results = await asyncio.gather(
            *[p.async_fetch_alerts(lat, lon) for p in self._providers],
            return_exceptions=True,
        )
        collected: list[GouvAlert] = []
        failed: set[str] = set()
        now = datetime.now(timezone.utc)
        for provider, res in zip(self._providers, results):
            if isinstance(res, BaseException):
                failed.add(provider.source_name)
                self.health.record_failure(provider.source_name, res, provider.department)
            else:
                collected.extend(res)
                self.health.record_success(
                    provider.source_name, provider.last_contact or now, provider.department,
                )
            self.health.check_key_expiry(
                provider.source_name, provider.key_expires_at, now,
            )

        in_force = {
            alert.event_key: alert
            for alert in sorted(collected, key=_rank)
            if meets_min_severity(alert.severity, self._min_severity)
        }
        self._apply(in_force, failed)

    def _apply(self, in_force: dict[str, GouvAlert], failed: set[str]) -> None:
        """Compare the alerts in force with the active one and act on it.

        `failed` holds the sources whose situation is unknown: nothing about
        them may be concluded from the absence of an alert.
        """
        # Forget what is over, so that the same alert can trigger again later.
        self._known = {
            # Keep the current level when it drops, so that red -> orange -> red
            # is announced again.
            key: min(alert, in_force.get(key, alert), key=_rank)
            for key, alert in self._known.items()
            if key in in_force or alert.source in failed
        }
        if not (
            self._coord.is_active
            and (self._coord.triggered_by or "").startswith(_PROVIDER_TRIGGER_PREFIX)
        ):
            self._active = None

        ranked = sorted(in_force.values(), key=_rank, reverse=True)
        new = [a for a in ranked if not self._is_announced(a)]
        active = self._active

        if active is None:
            # A drill or a manual alert is not replaced: `new` stays new and
            # triggers when that one is cancelled.
            if new and not self._coord.is_active:
                self._trigger(new[0])
            return

        if new and _rank(new[0]) > _rank(active):
            self._trigger(new[0])
            return

        if active.event_key in in_force:
            self._active = active = in_force[active.event_key]
        elif active.source not in failed:
            same_threat = [a for a in ranked if a.threat_type == active.threat_type]
            if same_threat:
                self._active = active = same_threat[0]
            elif ranked:
                self._trigger(ranked[0])
                return
            else:
                self._cancel(active)
                return

        # Same threat, not worse: already covered by the active alert.
        for alert in new:
            if alert.threat_type == active.threat_type:
                self._known[alert.event_key] = alert

    def _is_announced(self, alert: GouvAlert) -> bool:
        known = self._known.get(alert.event_key)
        return known is not None and _rank(known) >= _rank(alert)

    def _trigger(self, alert: GouvAlert) -> None:
        self._known[alert.event_key] = alert
        self._active = alert
        self._coord.trigger(
            alert.threat_type,
            triggered_by=f"{_PROVIDER_TRIGGER_PREFIX}{alert.source}",
        )
        _LOGGER.info(
            "Automatic alert %s (%s, %s) from %s",
            alert.threat_type, alert.severity, alert.alert_id, alert.source,
        )
        self._run_callback(self._trigger_callback)

    def _cancel(self, alert: GouvAlert) -> None:
        if not self._auto_cancel:
            return
        _LOGGER.info("Automatic alert %s is over, cancelling", alert.alert_id)
        self._active = None
        self._coord.cancel()
        self._run_callback(self._cancel_callback)

    @staticmethod
    def _run_callback(callback: Callable[[], None] | None) -> None:
        if callback is None:
            return
        try:
            callback()
        except Exception:  # pragma: no cover
            _LOGGER.exception("Alert callback raised")
