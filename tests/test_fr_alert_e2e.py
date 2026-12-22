"""Automatic alerts end to end: real map, real manager and alert coordinator."""
from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest

from custom_components.shelter_finder.alert_coordinator import AlertCoordinator
from custom_components.shelter_finder.alert_provider_manager import AlertProviderManager
from custom_components.shelter_finder.alert_providers.meteo_france import MeteoFranceProvider
from custom_components.shelter_finder.department import DepartmentResolver
from tests.fakes import FakeResponse, FakeSession, geo, vigilance


@pytest.mark.asyncio
async def test_red_vigilance_at_home_triggers_and_survives_an_outage():
    hass = MagicMock()
    hass.states.get.return_value.attributes = {"latitude": 48.8566, "longitude": 2.3522}
    session = FakeSession(geo=geo("paris"), DPVigilance=vigilance("2026-07-14_heat_red"))
    now = [datetime(2026, 7, 14, 21, 30, tzinfo=timezone.utc)]
    coord = AlertCoordinator(hass=hass, shelter_coordinator=MagicMock(), persons=[])
    notified: list[int] = []
    manager = AlertProviderManager(
        hass=hass,
        providers=[MeteoFranceProvider(
            session, "not-a-real-key", DepartmentResolver(session), utcnow=lambda: now[0],
        )],
        alert_coordinator=coord,
        trigger_callback=lambda: notified.append(1),
        polling_interval=60,
        auto_cancel=True,
        min_severity="severe",
    )

    await manager.async_poll_once()
    assert (coord.threat_type, coord.triggered_by) == ("storm", "provider:meteo_france")

    session.answers["DPVigilance"] = FakeResponse(status=503)
    now[0] = datetime(2026, 7, 14, 22, 30, tzinfo=timezone.utc)
    await manager.async_poll_once()
    assert coord.is_active

    session.answers["DPVigilance"] = vigilance("2026-07-14_heat_red")
    await manager.async_poll_once()  # still red in the next period
    assert coord.is_active

    # Red becomes orange at 04:00: same alert, no new notification.
    now[0] = datetime(2026, 7, 15, 5, 0, tzinfo=timezone.utc)
    await manager.async_poll_once()
    assert coord.is_active
    assert notified == [1]
