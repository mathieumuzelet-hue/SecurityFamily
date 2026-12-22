"""Tests for the home department lookup."""

from __future__ import annotations

import aiohttp
import pytest

from custom_components.shelter_finder.alert_providers.base import ProviderError
from custom_components.shelter_finder.const import USER_AGENT
from custom_components.shelter_finder.department import (
    DepartmentResolver,
    normalize_department,
)
from tests.fakes import FakeResponse, FakeSession, geo


@pytest.mark.parametrize(("raw", "expected"), [
    ("75", "75"), (" 2a ", "2A"), ("2B", "2B"), ("1", "01"), ("01", "01"), ("95", "95"),
    ("", None), (None, None), ("20", None), ("96", None), ("00", None), ("971", None),
    ("Paris", None), ("2C", None),
])
def test_normalize_department(raw, expected) -> None:
    assert normalize_department(raw) == expected


@pytest.mark.asyncio
async def test_lookup_is_remembered() -> None:
    session = FakeSession(geo=geo("paris"))
    resolver = DepartmentResolver(session)
    assert await resolver.async_resolve(48.8566, 2.3522) == "75"
    assert await resolver.async_resolve(48.8566, 2.3522) == "75"
    assert resolver.department == "75"
    [(url, kwargs)] = session.calls
    assert url == "https://geo.api.gouv.fr/communes"
    assert kwargs["params"]["lat"] == "48.8566"
    assert kwargs["params"]["lon"] == "2.3522"
    assert kwargs["headers"] == {"User-Agent": USER_AGENT}


@pytest.mark.asyncio
async def test_lookup_again_when_home_moves() -> None:
    session = FakeSession(geo=geo("paris"))
    resolver = DepartmentResolver(session)
    await resolver.async_resolve(48.8566, 2.3522)
    session.answers["geo"] = geo("ajaccio")
    assert await resolver.async_resolve(41.9192, 8.7386) == "2A"


@pytest.mark.asyncio
async def test_failure_after_a_move_does_not_reuse_the_old_department() -> None:
    session = FakeSession(geo=geo("paris"))
    resolver = DepartmentResolver(session)
    await resolver.async_resolve(48.8566, 2.3522)
    session.answers["geo"] = FakeResponse(status=503)
    with pytest.raises(ProviderError):
        await resolver.async_resolve(41.9192, 8.7386)
    assert resolver.department is None


@pytest.mark.asyncio
async def test_option_wins_without_any_request_or_position() -> None:
    session = FakeSession()
    resolver = DepartmentResolver(session, override="2a")
    assert await resolver.async_resolve(None, None) == "2A"
    assert session.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize("answer", [
    FakeResponse(status=500),
    FakeResponse(payload=[]),
    FakeResponse(payload={"code": 400}),
    FakeResponse(payload=[{"code": "75056"}]),
    FakeResponse(text="<html>"),
    geo("pointe_a_pitre"),  # not on the mainland map
    aiohttp.ClientError("boom"),
    TimeoutError(),
])
async def test_failed_lookup_is_an_error_then_retried(answer) -> None:
    session = FakeSession(geo=answer)
    resolver = DepartmentResolver(session)
    with pytest.raises(ProviderError) as err:
        await resolver.async_resolve(48.8566, 2.3522)
    assert "48.8" not in str(err.value)
    session.answers["geo"] = geo("paris")
    assert await resolver.async_resolve(48.8566, 2.3522) == "75"


@pytest.mark.asyncio
async def test_missing_home_position_is_an_error() -> None:
    with pytest.raises(ProviderError):
        await DepartmentResolver(FakeSession()).async_resolve(None, None)
