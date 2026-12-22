"""Tests for Shelter Finder Overpass client."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
import pytest

from custom_components.shelter_finder import overpass
from custom_components.shelter_finder.cache import ShelterCache
from custom_components.shelter_finder.const import USER_AGENT
from custom_components.shelter_finder.coordinator import ShelterUpdateCoordinator
from custom_components.shelter_finder.overpass import (
    OverpassClient,
    OverpassError,
    _parse_element,
    build_overpass_query,
)

SAMPLE_OVERPASS_RESPONSE = {
    "elements": [
        {"type": "node", "id": 123456, "lat": 48.8566, "lon": 2.3522, "tags": {"amenity": "shelter", "name": "Abri du Parc"}},
        {"type": "node", "id": 789012, "lat": 48.8600, "lon": 2.3400, "tags": {"building": "bunker", "name": "Bunker Souterrain"}},
        {"type": "way", "id": 345678, "center": {"lat": 48.8550, "lon": 2.3480}, "tags": {"railway": "station", "name": "Gare du Nord"}},
    ],
}


class MockResponse:
    """Mock aiohttp response that works as an async context manager."""

    def __init__(self, json_data, status=200):
        self._json_data = json_data
        self.status = status

    async def json(self, content_type=None):
        return self._json_data

    def raise_for_status(self):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        pass


def test_build_overpass_query() -> None:
    tags = ["amenity=shelter", "building=bunker"]
    query = build_overpass_query(48.85, 2.35, 2000, tags)
    assert "around:2000,48.85,2.35" in query
    assert 'node["amenity"="shelter"]' in query
    assert 'way["amenity"="shelter"]' in query
    assert 'node["building"="bunker"]' in query
    assert "[out:json]" in query
    assert "out center;" in query

def test_build_overpass_query_wildcard() -> None:
    tags = ["shelter_type=*"]
    query = build_overpass_query(48.85, 2.35, 2000, tags)
    assert 'node["shelter_type"]' in query
    assert 'way["shelter_type"]' in query

@pytest.mark.asyncio
async def test_fetch_shelters_success() -> None:
    mock_session = MagicMock()
    mock_session.post = MagicMock(return_value=MockResponse(SAMPLE_OVERPASS_RESPONSE))

    client = OverpassClient(session=mock_session)
    shelters = await client.fetch_shelters(48.85, 2.35, 2000)

    assert len(shelters) == 3
    assert shelters[0]["name"] == "Abri du Parc"
    assert shelters[0]["latitude"] == 48.8566
    assert shelters[0]["longitude"] == 2.3522
    assert shelters[0]["shelter_type"] == "shelter"
    assert shelters[0]["source"] == "osm"
    assert shelters[2]["latitude"] == 48.8550

@pytest.mark.asyncio
async def test_fetch_shelters_empty_response() -> None:
    mock_session = MagicMock()
    mock_session.post = MagicMock(return_value=MockResponse({"elements": []}))

    client = OverpassClient(session=mock_session)
    shelters = await client.fetch_shelters(48.85, 2.35, 2000)
    assert shelters == []

def test_parse_element_node() -> None:
    element = {"type": "node", "id": 123, "lat": 48.85, "lon": 2.35, "tags": {"amenity": "shelter", "name": "Test Shelter"}}
    result = _parse_element(element)
    assert result is not None
    assert result["osm_id"] == "node/123"
    assert result["name"] == "Test Shelter"
    assert result["shelter_type"] == "shelter"
    assert result["source"] == "osm"

def test_parse_element_no_name() -> None:
    element = {"type": "node", "id": 456, "lat": 48.86, "lon": 2.36, "tags": {"building": "bunker"}}
    result = _parse_element(element)
    assert result is not None
    assert result["name"] == "bunker"


# --- v0.6.6: error pages must never be mistaken for "no shelters" -----------

FIXTURES = Path(__file__).parent / "fixtures"
EMPTY_WITH_REMARK = {
    "elements": [],
    "remark": 'runtime error: Query timed out in "query" at line 3 after 25 seconds.',
}


class HtmlResponse(MockResponse):
    """HTTP 200 carrying the HTML error page of a real Overpass server."""

    def __init__(self):
        super().__init__(None)
        self._text = (FIXTURES / "overpass_error.html").read_text(encoding="utf-8")

    async def json(self, content_type=None):
        return json.loads(self._text)


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", [
    HtmlResponse(),
    MockResponse(EMPTY_WITH_REMARK),
    MockResponse({"version": 0.6}),
    MockResponse([]),
])
async def test_error_answer_falls_back_to_next_server(bad) -> None:
    session = MagicMock()
    session.post = MagicMock(side_effect=[bad, MockResponse(SAMPLE_OVERPASS_RESPONSE)])
    shelters = await OverpassClient(session=session).fetch_shelters(48.85, 2.35, 2000)
    assert len(shelters) == 3
    assert session.post.call_count == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("bad", [HtmlResponse(), MockResponse(EMPTY_WITH_REMARK)])
async def test_error_answer_from_every_server_raises(bad) -> None:
    session = MagicMock()
    session.post = MagicMock(return_value=bad)
    with pytest.raises(OverpassError):
        await OverpassClient(session=session).fetch_shelters(48.85, 2.35, 2000)


@pytest.mark.asyncio
async def test_harmless_remark_is_accepted() -> None:
    session = MagicMock()
    session.post = MagicMock(return_value=MockResponse({"elements": [], "remark": "note"}))
    assert await OverpassClient(session=session).fetch_shelters(48.85, 2.35, 2000) == []


@pytest.mark.asyncio
async def test_error_answer_is_not_cached(tmp_path) -> None:
    session = MagicMock()
    session.post = MagicMock(return_value=MockResponse(EMPTY_WITH_REMARK))
    hass = MagicMock()
    hass.states.get.return_value.attributes = {"latitude": 48.85, "longitude": 2.35}
    hass.async_add_executor_job = AsyncMock(side_effect=lambda fn, *args: fn(*args))
    cache = ShelterCache(tmp_path)
    with patch("custom_components.shelter_finder.coordinator.DataUpdateCoordinator.__init__"):
        coordinator = ShelterUpdateCoordinator(
            hass=hass, cache=cache, overpass_client=OverpassClient(session=session),
            persons=["person.alice"], search_radius=2000,
        )
    coordinator.hass = hass
    assert await coordinator._async_update_data() == []
    assert coordinator.list_status == "missing"
    assert cache.is_valid() is False


@pytest.mark.asyncio
async def test_requests_identify_the_integration() -> None:
    session = MagicMock()
    session.post = MagicMock(return_value=MockResponse(SAMPLE_OVERPASS_RESPONSE))
    await OverpassClient(session=session).fetch_shelters(48.85, 2.35, 2000)
    assert session.post.call_args.kwargs["headers"] == {"User-Agent": USER_AGENT}


def test_user_agent_is_name_and_manifest_version() -> None:
    manifest = json.loads(
        (Path(overpass.__file__).parent / "manifest.json").read_text(encoding="utf-8")
    )
    assert USER_AGENT == f"ShelterFinder-HomeAssistant/{manifest['version']}"


async def test_failures_are_logged_without_any_position(caplog) -> None:
    errors = [
        OverpassError('runtime error: around:2000,48.8530,2.3499 timed out'),
        aiohttp.InvalidURL("http://x/?data=48.8530,2.3499"),
        aiohttp.ClientResponseError(
            MagicMock(real_url="http://x/48.8530,2.3499"), (), status=504, message="48.8530",
        ),
        TimeoutError(),
    ]
    client = OverpassClient(session=MagicMock(), url="https://overpass.example/api")
    with (
        patch.object(client, "_fetch_from_url", AsyncMock(side_effect=errors)),
        pytest.raises(TimeoutError),
    ):
        await client.fetch_shelters(48.8530, 2.3499, 2000)
    assert "48.85" not in caplog.text and "2.349" not in caplog.text
    assert "runtime error" in caplog.text
    assert "HTTP 504" in caplog.text
