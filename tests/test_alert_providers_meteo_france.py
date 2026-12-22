"""Tests for MeteoFranceProvider, on real archived vigilance maps."""

from __future__ import annotations

import copy
import logging
from datetime import datetime, timedelta, timezone

import aiohttp
import pytest

from custom_components.shelter_finder.alert_providers.base import (
    ApiKeyMissingError,
    ApiKeyRejectedError,
    ProviderError,
)
from custom_components.shelter_finder.alert_providers.meteo_france import (
    METEO_FRANCE_URL,
    MeteoFranceProvider,
)
from custom_components.shelter_finder.const import USER_AGENT
from custom_components.shelter_finder.department import DepartmentResolver
from tests.fakes import FakeResponse, FakeSession, geo, load_fixture, vigilance

KEY = "not-a-real-key"
FLOODS = "2026-02-16_floods_red"
HEAT_TOMORROW = "2026-06-20_heat_tomorrow"
STORMS = "2026-06-28_storms_orange"
HEAT_RED = "2026-07-14_heat_red"


def at(text: str) -> datetime:
    return datetime.fromisoformat(f"2026-{text}:00+00:00")


class Clock:
    def __init__(self, text: str) -> None:
        self.now = at(text)

    def __call__(self) -> datetime:
        return self.now


def make(answer, clock, department="75", key=KEY):
    session = FakeSession(DPVigilance=answer)
    resolver = DepartmentResolver(session, override=department)
    return MeteoFranceProvider(session, key, resolver, utcnow=clock), session


async def fetch(name: str, when: str, department: str):
    provider, _ = make(vigilance(name), Clock(when), department)
    return await provider.async_fetch_alerts(None, None)


def only(phenomenon: str, alerts):
    return [a for a in alerts if a.event_key.endswith(f":{phenomenon}")]


def summary(alerts):
    return [(a.alert_id, a.threat_type, a.severity) for a in alerts]


@pytest.mark.asyncio
async def test_request_uses_the_official_api_and_key() -> None:
    provider, session = make(vigilance(HEAT_RED), Clock("07-14T21:30"), key=f" not-a-\nreal-key \r\n")
    await provider.async_fetch_alerts(None, None)
    [(url, kwargs)] = session.calls
    assert url == METEO_FRANCE_URL
    assert url == (
        "https://public-api.meteofrance.fr/public/DPVigilance/v1/cartevigilance/encours"
    )
    assert kwargs["headers"] == {"apikey": KEY, "User-Agent": USER_AGENT}


@pytest.mark.asyncio
async def test_red_heat_wave() -> None:
    [alert] = await fetch(HEAT_RED, "07-14T21:30", "75")
    assert summary([alert]) == [("meteo_france:75:6:4", "storm", "extreme")]
    assert alert.event_key == "meteo_france:75:6"
    assert alert.starts_at == at("07-14T21:00")
    assert alert.expires_at == at("07-14T22:00")


@pytest.mark.asyncio
async def test_only_the_time_slot_active_now_counts() -> None:
    assert summary(only("3", await fetch(STORMS, "06-29T00:30", "15"))) == [
        ("meteo_france:15:3:3", "storm", "severe"),
    ]
    # Same map, orange slot over: only the yellow one is left.
    assert summary(only("3", await fetch(STORMS, "06-29T01:00", "15"))) == [
        ("meteo_france:15:3:2", "storm", "minor"),
    ]
    assert only("3", await fetch(STORMS, "06-29T05:00", "15")) == []


@pytest.mark.asyncio
async def test_tomorrow_orange_does_not_trigger_today() -> None:
    assert await fetch(HEAT_TOMORROW, "06-20T20:30", "14") == []
    assert await fetch(HEAT_TOMORROW, "06-21T09:59", "14") == []
    # ...but does once its slot starts, even without a newer map.
    assert summary(await fetch(HEAT_TOMORROW, "06-21T10:00", "14")) == [
        ("meteo_france:14:6:3", "storm", "severe"),
    ]


@pytest.mark.asyncio
async def test_floods_without_slots_use_the_period_validity() -> None:
    for when in ("02-16T21:30", "02-17T12:00"):  # today's, then tomorrow's period
        alerts = await fetch(FLOODS, when, "33")
        assert ("meteo_france:33:4:4", "flood", "extreme") in summary(alerts)
        assert len({a.event_key for a in alerts}) == len(alerts)


@pytest.mark.asyncio
async def test_unsupported_phenomenon_is_ignored() -> None:
    alerts = await fetch(FLOODS, "02-16T21:30", "38")  # orange avalanches
    assert all(a.severity == "minor" for a in alerts)


@pytest.mark.asyncio
async def test_coastal_and_other_departments_are_not_mixed_up() -> None:
    assert {a.alert_id.split(":")[1] for a in await fetch(STORMS, "06-29T00:30", "2A")} == {"2A"}
    assert all(a.severity == "minor" for a in await fetch(FLOODS, "02-16T21:30", "75"))


@pytest.mark.asyncio
async def test_alert_id_is_stable_across_maps() -> None:
    [first] = await fetch(HEAT_RED, "07-14T21:30", "75")
    # Next slot, other period, other start time: still the same alert.
    second = next(
        a for a in await fetch(HEAT_RED, "07-14T22:30", "75") if a.threat_type == "storm"
        and a.severity == "extreme"
    )
    assert first.starts_at != second.starts_at
    assert first.alert_id == second.alert_id


@pytest.mark.asyncio
async def test_department_comes_from_the_home_position() -> None:
    session = FakeSession(geo=geo("paris"), DPVigilance=vigilance(HEAT_RED))
    provider = MeteoFranceProvider(
        session, KEY, DepartmentResolver(session), utcnow=Clock("07-14T21:30"),
    )
    [alert] = await provider.async_fetch_alerts(48.8566, 2.3522)
    assert alert.alert_id == "meteo_france:75:6:4"
    assert provider.department == "75"


@pytest.mark.asyncio
async def test_map_is_downloaded_at_most_every_five_minutes() -> None:
    clock = Clock("06-29T00:58")
    provider, session = make(vigilance(STORMS), clock, "15")
    [orange] = only("3", await provider.async_fetch_alerts(None, None))
    downloaded_at = provider.last_contact
    clock.now += timedelta(minutes=3)
    [yellow] = only("3", await provider.async_fetch_alerts(None, None))
    # Kept map, but evaluated at the current time.
    assert (orange.severity, yellow.severity) == ("severe", "minor")
    assert len(session.calls) == 1
    assert provider.last_contact == downloaded_at
    clock.now += timedelta(minutes=2)
    await provider.async_fetch_alerts(None, None)
    assert len(session.calls) == 2


@pytest.mark.asyncio
async def test_missing_key_is_an_error_without_any_request() -> None:
    for key in (None, "", "  "):
        provider, session = make(vigilance(HEAT_RED), Clock("07-14T21:30"), key=key)
        with pytest.raises(ApiKeyMissingError):
            await provider.async_fetch_alerts(48.8, 2.3)
        assert session.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [401, 403])
async def test_rejected_key_is_not_retried_every_minute(status) -> None:
    clock = Clock("07-14T21:30")
    provider, session = make(FakeResponse(status=status), clock)
    for _ in range(3):
        with pytest.raises(ApiKeyRejectedError):
            await provider.async_fetch_alerts(None, None)
    assert len(session.calls) == 1
    clock.now += timedelta(minutes=5)
    session.answers["DPVigilance"] = vigilance(HEAT_RED)
    assert await provider.async_fetch_alerts(None, None)


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", [
    FakeResponse(status=404),
    FakeResponse(status=500),
    FakeResponse(text="<html>maintenance</html>"),
    FakeResponse(payload={}),
    FakeResponse(payload=[]),
    FakeResponse(payload={"product": {"periods": []}}),
    FakeResponse(payload={"product": {"periods": ["x"]}}),
    aiohttp.ClientError("boom"),
    TimeoutError(),
    ValueError("bad header"),
])
async def test_failures_raise_instead_of_returning_no_alert(answer) -> None:
    provider, _ = make(answer, Clock("07-14T21:30"))
    with pytest.raises(ProviderError):
        await provider.async_fetch_alerts(None, None)


@pytest.mark.asyncio
async def test_outdated_map_is_an_error() -> None:
    with pytest.raises(ProviderError):
        await fetch(HEAT_RED, "07-16T00:00", "75")


@pytest.mark.asyncio
async def test_department_absent_from_the_map_is_an_error() -> None:
    with pytest.raises(ProviderError):
        await fetch(HEAT_RED, "07-14T21:30", "13")


@pytest.mark.asyncio
async def test_unreadable_slot_is_an_error() -> None:
    payload = copy.deepcopy(load_fixture(f"meteo_france_{HEAT_RED}.json"))
    for period in payload["product"]["periods"]:
        for domain in period["timelaps"]["domain_ids"]:
            for item in domain["phenomenon_items"]:
                for slot in item["timelaps_items"]:
                    slot["begin_time"] = "soon"
    provider, _ = make(FakeResponse(payload=payload), Clock("07-14T21:30"))
    with pytest.raises(ProviderError):
        await provider.async_fetch_alerts(None, None)


@pytest.mark.asyncio
async def test_key_never_appears_in_logs_or_errors(caplog) -> None:
    caplog.set_level(logging.DEBUG)
    for answer in (
        FakeResponse(status=401), FakeResponse(status=500),
        ValueError(KEY), aiohttp.ClientError(KEY),
    ):
        provider, _ = make(answer, Clock("07-14T21:30"))
        with pytest.raises(ProviderError) as err:
            await provider.async_fetch_alerts(None, None)
        assert KEY not in str(err.value)
        assert err.value.__context__ is None or err.value.__suppress_context__
    assert KEY not in caplog.text
