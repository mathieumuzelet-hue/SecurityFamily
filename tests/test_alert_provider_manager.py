"""Tests for AlertProviderManager orchestration."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from custom_components.shelter_finder.alert_provider_manager import (
    AlertProviderManager,
)
from custom_components.shelter_finder.alert_providers.base import (
    AlertProvider,
    GouvAlert,
    ProviderError,
)


class _FakeProvider(AlertProvider):
    source_name = "fake"

    def __init__(self, alerts: list[GouvAlert]):
        self._alerts = alerts
        self.error: Exception | None = None
        self.calls = 0

    async def async_fetch_alerts(self, lat, lon):
        self.calls += 1
        if self.error is not None:
            raise self.error
        return list(self._alerts)


class _FakeCoordinator:
    def __init__(self):
        self._active = False
        self._threat: str | None = None
        self._by: str | None = None
        self.trigger_calls: list[tuple[str, str]] = []
        self.cancel_calls = 0

    @property
    def is_active(self) -> bool:
        return self._active

    @property
    def triggered_by(self) -> str | None:
        return self._by

    def trigger(
        self, threat_type: str, triggered_by: str = "manual", drill: bool = False,
    ) -> None:
        self._active = True
        self._threat = threat_type
        self._by = triggered_by
        self._drill = drill
        self.trigger_calls.append((threat_type, triggered_by))

    def cancel(self) -> None:
        self._active = False
        self._threat = None
        self._by = None
        self.cancel_calls += 1


def _alert(alert_id: str, threat: str = "flood", severity: str = "severe",
           expires: datetime | None = None, event_key: str = "") -> GouvAlert:
    return GouvAlert(
        alert_id=alert_id,
        threat_type=threat,
        severity=severity,
        title="t",
        message="m",
        source="fake",
        starts_at=datetime.now(timezone.utc),
        expires_at=expires,
        event_key=event_key,
    )


def _make_hass_with_home(lat=48.85, lon=2.35):
    hass = MagicMock()
    zone_state = MagicMock()
    zone_state.attributes = {"latitude": lat, "longitude": lon, "radius": 100}
    hass.states.get = MagicMock(return_value=zone_state)
    return hass


@pytest.mark.asyncio
async def test_poll_triggers_alert_when_matching():
    provider = _FakeProvider([_alert("a1", threat="flood", severity="severe")])
    coord = _FakeCoordinator()
    mgr = AlertProviderManager(
        hass=_make_hass_with_home(),
        providers=[provider],
        alert_coordinator=coord,
        trigger_callback=lambda: None,
        polling_interval=60,
        auto_cancel=True,
        min_severity="severe",
    )

    await mgr.async_poll_once()

    assert coord.trigger_calls == [("flood", "provider:fake")]
    assert "a1" in mgr.known_alert_ids


@pytest.mark.asyncio
async def test_poll_ignores_below_min_severity():
    provider = _FakeProvider([_alert("a1", severity="moderate")])
    coord = _FakeCoordinator()
    mgr = AlertProviderManager(
        hass=_make_hass_with_home(),
        providers=[provider],
        alert_coordinator=coord,
        trigger_callback=lambda: None,
        polling_interval=60,
        auto_cancel=True,
        min_severity="severe",
    )

    await mgr.async_poll_once()

    assert coord.trigger_calls == []
    assert mgr.known_alert_ids == set()


@pytest.mark.asyncio
async def test_poll_dedupes_existing_alert_id():
    provider = _FakeProvider([_alert("a1")])
    coord = _FakeCoordinator()
    mgr = AlertProviderManager(
        hass=_make_hass_with_home(),
        providers=[provider],
        alert_coordinator=coord,
        trigger_callback=lambda: None,
        polling_interval=60,
        auto_cancel=True,
        min_severity="severe",
    )

    await mgr.async_poll_once()
    await mgr.async_poll_once()

    assert len(coord.trigger_calls) == 1  # not re-triggered


@pytest.mark.asyncio
async def test_auto_cancel_when_alert_disappears():
    provider = _FakeProvider([_alert("a1")])
    coord = _FakeCoordinator()
    mgr = AlertProviderManager(
        hass=_make_hass_with_home(),
        providers=[provider],
        alert_coordinator=coord,
        trigger_callback=lambda: None,
        polling_interval=60,
        auto_cancel=True,
        min_severity="severe",
    )
    await mgr.async_poll_once()
    assert coord.trigger_calls

    provider._alerts = []  # source now returns nothing
    await mgr.async_poll_once()

    assert coord.cancel_calls == 1
    assert "a1" not in mgr.known_alert_ids


@pytest.mark.asyncio
async def test_auto_cancel_disabled_keeps_alert_active():
    provider = _FakeProvider([_alert("a1")])
    coord = _FakeCoordinator()
    mgr = AlertProviderManager(
        hass=_make_hass_with_home(),
        providers=[provider],
        alert_coordinator=coord,
        trigger_callback=lambda: None,
        polling_interval=60,
        auto_cancel=False,
        min_severity="severe",
    )
    await mgr.async_poll_once()
    provider._alerts = []
    await mgr.async_poll_once()

    assert coord.cancel_calls == 0


@pytest.mark.asyncio
async def test_auto_cancel_only_cancels_own_trigger():
    """If the active alert was triggered manually, manager must not cancel it."""
    provider = _FakeProvider([])
    coord = _FakeCoordinator()
    coord.trigger("storm", triggered_by="manual")
    mgr = AlertProviderManager(
        hass=_make_hass_with_home(),
        providers=[provider],
        alert_coordinator=coord,
        trigger_callback=lambda: None,
        polling_interval=60,
        auto_cancel=True,
        min_severity="severe",
    )

    await mgr.async_poll_once()

    assert coord.cancel_calls == 0


@pytest.mark.asyncio
async def test_does_not_trigger_when_alert_already_active():
    provider = _FakeProvider([_alert("a1")])
    coord = _FakeCoordinator()
    coord.trigger("attack", triggered_by="manual")  # something else is active
    mgr = AlertProviderManager(
        hass=_make_hass_with_home(),
        providers=[provider],
        alert_coordinator=coord,
        trigger_callback=lambda: None,
        polling_interval=60,
        auto_cancel=True,
        min_severity="severe",
    )

    await mgr.async_poll_once()

    # coord.trigger_calls = [("attack","manual")] from setup; no new call
    assert coord.trigger_calls == [("attack", "manual")]


@pytest.mark.asyncio
async def test_trigger_callback_called_on_trigger():
    provider = _FakeProvider([_alert("a1")])
    coord = _FakeCoordinator()
    calls: list[int] = []
    mgr = AlertProviderManager(
        hass=_make_hass_with_home(),
        providers=[provider],
        alert_coordinator=coord,
        trigger_callback=lambda: calls.append(1),
        polling_interval=60,
        auto_cancel=True,
        min_severity="severe",
    )

    await mgr.async_poll_once()

    assert calls == [1]


def _manager(provider, coord, hass=None, **kwargs) -> AlertProviderManager:
    options = {
        "trigger_callback": lambda: None,
        "polling_interval": 60,
        "auto_cancel": True,
        "min_severity": "severe",
        **kwargs,
    }
    return AlertProviderManager(
        hass=hass or _make_hass_with_home(),
        providers=[provider],
        alert_coordinator=coord,
        **options,
    )


@pytest.mark.asyncio
async def test_missing_zone_home_is_passed_to_the_source():
    """The department option works without zone.home: the source decides."""
    hass = MagicMock()
    hass.states.get = MagicMock(return_value=None)
    provider = MagicMock(source_name="fake", last_contact=None, department=None, key_expires_at=None)
    provider.async_fetch_alerts = AsyncMock(return_value=[])
    await _manager(provider, _FakeCoordinator(), hass=hass).async_poll_once()
    provider.async_fetch_alerts.assert_awaited_once_with(None, None)


# --- v0.6.6: failures, escalation, repeated alerts --------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [ProviderError("down"), RuntimeError("bug")])
async def test_failure_neither_cancels_nor_repeats_the_alert(error):
    provider = _FakeProvider([_alert("a1")])
    coord = _FakeCoordinator()
    mgr = _manager(provider, coord)
    await mgr.async_poll_once()

    provider.error = error
    for _ in range(5):
        await mgr.async_poll_once()
    assert coord.is_active
    assert coord.cancel_calls == 0

    provider.error = None
    await mgr.async_poll_once()
    assert len(coord.trigger_calls) == 1

    provider._alerts = []
    await mgr.async_poll_once()
    assert coord.cancel_calls == 1


@pytest.mark.asyncio
async def test_cancel_callback_refreshes_the_entities():
    provider = _FakeProvider([_alert("a1")])
    cancelled: list[int] = []
    mgr = _manager(
        provider, _FakeCoordinator(), cancel_callback=lambda: cancelled.append(1),
    )
    await mgr.async_poll_once()
    provider._alerts = []
    await mgr.async_poll_once()
    assert cancelled == [1]


@pytest.mark.asyncio
async def test_orange_to_red_alerts_again_red_to_orange_does_not():
    provider = _FakeProvider([_alert("e:3", severity="severe", event_key="e")])
    coord = _FakeCoordinator()
    mgr = _manager(provider, coord)
    await mgr.async_poll_once()
    provider._alerts = [_alert("e:4", severity="extreme", event_key="e")]
    await mgr.async_poll_once()
    await mgr.async_poll_once()
    assert len(coord.trigger_calls) == 2

    provider._alerts = [_alert("e:3", severity="severe", event_key="e")]
    await mgr.async_poll_once()
    assert len(coord.trigger_calls) == 2
    assert coord.is_active and coord.cancel_calls == 0


@pytest.mark.asyncio
async def test_alert_cancelled_by_the_user_stays_cancelled():
    provider = _FakeProvider([_alert("e:4", severity="extreme", event_key="e")])
    coord = _FakeCoordinator()
    mgr = _manager(provider, coord)
    await mgr.async_poll_once()
    coord.cancel()
    await mgr.async_poll_once()
    provider._alerts = [_alert("e:3", severity="severe", event_key="e")]
    await mgr.async_poll_once()
    assert len(coord.trigger_calls) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("auto_cancel", [True, False])
async def test_same_alert_id_triggers_again_after_it_ended(auto_cancel):
    """Alert ids are stable: a new storm next month has the same id."""
    provider = _FakeProvider([_alert("a1")])
    coord = _FakeCoordinator()
    mgr = _manager(provider, coord, auto_cancel=auto_cancel)
    await mgr.async_poll_once()
    coord.cancel()  # by the user
    provider._alerts = []
    await mgr.async_poll_once()
    provider._alerts = [_alert("a1")]
    await mgr.async_poll_once()
    assert len(coord.trigger_calls) == 2


@pytest.mark.asyncio
async def test_worse_alert_replaces_the_active_one():
    heat = _alert("heat", threat="storm", severity="severe")
    flood = _alert("flood", threat="flood", severity="extreme")
    provider = _FakeProvider([heat])
    coord = _FakeCoordinator()
    mgr = _manager(provider, coord)
    await mgr.async_poll_once()
    provider._alerts = [heat, flood]
    await mgr.async_poll_once()
    assert [t for t, _ in coord.trigger_calls] == ["storm", "flood"]

    # The flood ends first: back to the one still in force, no cancellation.
    provider._alerts = [heat]
    await mgr.async_poll_once()
    assert [t for t, _ in coord.trigger_calls] == ["storm", "flood", "storm"]
    assert coord.cancel_calls == 0


@pytest.mark.asyncio
async def test_same_threat_takes_over_silently():
    """Orange wind, then orange thunderstorms: one single "storm" alert."""
    wind = _alert("wind", threat="storm")
    thunder = _alert("thunder", threat="storm")
    provider = _FakeProvider([wind])
    coord = _FakeCoordinator()
    mgr = _manager(provider, coord)
    await mgr.async_poll_once()
    provider._alerts = [wind, thunder]
    await mgr.async_poll_once()
    provider._alerts = [thunder]
    await mgr.async_poll_once()
    assert len(coord.trigger_calls) == 1
    assert coord.is_active
    provider._alerts = []
    await mgr.async_poll_once()
    assert coord.cancel_calls == 1


@pytest.mark.asyncio
async def test_alert_hidden_by_a_drill_triggers_once_the_drill_ends():
    provider = _FakeProvider([_alert("a1")])
    coord = _FakeCoordinator()
    coord.trigger("storm", triggered_by="button", drill=True)
    mgr = _manager(provider, coord)
    await mgr.async_poll_once()
    assert len(coord.trigger_calls) == 1
    coord.cancel()
    await mgr.async_poll_once()
    assert coord.trigger_calls[-1] == ("flood", "provider:fake")


@pytest.mark.asyncio
async def test_start_does_not_wait_for_the_first_poll(hass):
    provider = _FakeProvider([])

    async def never_ending(lat, lon):
        provider.calls += 1
        await asyncio.Event().wait()

    provider.async_fetch_alerts = never_ending
    mgr = _manager(provider, _FakeCoordinator(), hass=hass)
    async with asyncio.timeout(1):
        await mgr.async_start()
    await asyncio.sleep(0)
    assert provider.calls == 1
    await mgr.async_stop()  # cancels the poll in progress
