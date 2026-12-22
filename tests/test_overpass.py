"""Tests for Shelter Finder Overpass client."""

from __future__ import annotations

import json
import math
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import aiohttp
import pytest

from custom_components.shelter_finder import overpass
from custom_components.shelter_finder.cache import ShelterCache
from custom_components.shelter_finder.const import DEFAULT_OSM_TAGS, USER_AGENT
from custom_components.shelter_finder.coordinator import ShelterUpdateCoordinator
from custom_components.shelter_finder.overpass import (
    OverpassClient,
    OverpassError,
    _parse_element,
    build_overpass_query,
    classify,
)

SAMPLE_OVERPASS_RESPONSE = {
    "elements": [
        {"type": "node", "id": 123456, "lat": 48.8566, "lon": 2.3522, "tags": {"amenity": "shelter", "shelter_type": "basic_hut", "name": "Abri du Parc"}},
        {"type": "node", "id": 789012, "lat": 48.8600, "lon": 2.3400, "tags": {"building": "bunker", "name": "Bunker Souterrain"}},
        {"type": "way", "id": 345678, "center": {"lat": 48.8550, "lon": 2.3480}, "tags": {"railway": "station", "station": "subway", "name": "Gare du Nord"}},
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
    assert 'nwr["amenity"="shelter"](around:2000,48.85,2.35);' in query
    assert 'nwr["building"="bunker"](around:2000,48.85,2.35);' in query
    assert "[out:json]" in query
    assert query.endswith("out tags bb;")

def test_build_overpass_query_wildcard() -> None:
    tags = ["shelter_type=*"]
    query = build_overpass_query(48.85, 2.35, 2000, tags)
    assert 'nwr["shelter_type"](' in query


def test_build_overpass_query_two_conditions() -> None:
    query = build_overpass_query(48.85, 2.35, 2000, ["amenity=parking&parking=underground"])
    assert 'nwr["amenity"="parking"]["parking"="underground"](around:2000,48.85,2.35);' in query


@pytest.mark.parametrize("tags", [["=bunker"], ["&", " =x "]])
async def test_no_usable_custom_tag_is_an_error_not_an_empty_list(tags) -> None:
    session = MagicMock()
    client = OverpassClient(session=session, tags=tags)
    with pytest.raises(OverpassError, match="tag") as err:
        await client.fetch_shelters(48.85, 2.35, 2000)
    assert "48" not in str(err.value)
    session.post.assert_not_called()


def test_default_tags_are_queried() -> None:
    query = build_overpass_query(48.85, 2.35, 2000, DEFAULT_OSM_TAGS)
    for part in (
        '["military"="bunker"]', '["amenity"="parking"]["parking"="underground"]',
        '["amenity"="hospital"]', '["amenity"="townhall"]',
        '["leisure"="park"]', '["leisure"="pitch"]',
    ):
        assert f"nwr{part}(" in query
    # Would also return closed stations, tracks and stops.
    assert '["railway"="station"]' in query
    assert '"station"="subway"' not in query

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
    element = {"type": "node", "id": 123, "lat": 48.85, "lon": 2.35, "tags": {"amenity": "shelter", "shelter_type": "weather_shelter", "name": "Test Shelter"}}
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
    assert result["name"] == "Bunker"


# --- v0.7.0: only places that can really shelter ----------------------------

STATION = {"railway": "station"}
METRO = STATION | {"station": "subway"}
BUNKER = {"building": "bunker"}
PARKING = {"amenity": "parking", "parking": "underground"}
PITCH = {"leisure": "pitch"}


@pytest.mark.parametrize(("tags", "expected"), [
    (STATION, None),
    (STATION | {"station": "subway"}, "subway"),
    (STATION | {"subway": "yes"}, "subway"),
    (STATION | {"location": "underground"}, "subway"),
    (STATION | {"layer": "-2"}, None),
    (STATION | {"tunnel": "yes"}, "subway"),
    (STATION | {"tunnel": "yes", "layer": "1"}, None),
    (METRO | {"layer": "abc"}, "subway"),
    (METRO | {"layer": "1"}, None),
    (METRO | {"location": "overground"}, None),
    (METRO | {"location": "elevated"}, None),
    (METRO | {"location": "surface"}, None),
    (METRO | {"bridge": "yes"}, None),
    # Not a station, or no longer.
    ({"station": "subway"}, None),
    ({"station": "subway", "railway": "abandoned"}, None),
    ({"station": "subway", "railway": "stop"}, None),
    ({"railway": "subway", "tunnel": "yes"}, None),
    ({"station": "subway", "disused:railway": "station"}, None),
    (METRO | {"construction": "yes"}, None),
    (METRO | {"proposed": "yes"}, None),
    (METRO | {"old_name": "Exemple", "was:railway": "halt"}, "subway"),
    (STATION | {"layer": "-1;0"}, None),
    (STATION | {"layer": "abc"}, None),
    ({"amenity": "shelter"}, None),
    ({"amenity": "shelter", "shelter_type": "public_transport"}, None),
    ({"amenity": "shelter", "shelter_type": "picnic_shelter"}, None),
    ({"amenity": "shelter", "shelter_type": "gazebo"}, None),
    ({"amenity": "shelter", "shelter_type": "basic_hut"}, "shelter"),
    ({"amenity": "shelter", "shelter_type": "weather_shelter"}, "shelter"),
    (BUNKER, "bunker"),
    ({"military": "bunker"}, None),
    (BUNKER | {"military": "bunker"}, None),
    ({"military": "bunker", "bunker_type": "personnel_shelter"}, "bunker"),
    (BUNKER | {"bunker_type": "bomb_shelter"}, "bunker"),
    (BUNKER | {"bunker_type": "civil_defence"}, "bunker"),
    (BUNKER | {"bunker_type": "civil_defense"}, "bunker"),
    (BUNKER | {"bunker_type": "pillbox"}, None),
    (BUNKER | {"bunker_type": "gun_emplacement"}, None),
    ({"military": "bunker", "bunker_type": "munitions"}, None),
    (BUNKER | {"bunker_type": "technical"}, None),
    (BUNKER | {"historic": "yes"}, None),
    (BUNKER | {"historic": "bunker", "bunker_type": "personnel_shelter"}, None),
    (BUNKER | {"historic": "no"}, "bunker"),
    ({"amenity": "place_of_worship", "historic": "yes"}, "worship"),
    (BUNKER | {"ruins": "yes"}, None),
    (BUNKER | {"abandoned": "yes"}, None),
    (BUNKER | {"disused": "yes"}, None),
    (BUNKER | {"historic": "ruins"}, None),
    ({"amenity": "school", "ruins": "yes"}, None),
    ({"amenity": "place_of_worship", "building": "ruins"}, None),
    ({"amenity": "townhall"}, "civic"),
    ({"building": "civic"}, "civic"),
    ({"amenity": "hospital"}, "hospital"),
    ({"building": "hospital"}, "hospital"),
    (PARKING, "underground_parking"),
    (PARKING | {"access": "private"}, None),
    (PARKING | {"access": "no"}, None),
    (PARKING | {"access": "permit"}, None),
    (PARKING | {"access": "residents"}, None),
    ({"amenity": "parking"}, None),
    ({"amenity": "parking", "parking": "surface"}, None),
    ({"leisure": "park"}, "open_space"),
    (PITCH, "open_space"),
    (PITCH | {"indoor": "yes"}, None),
    (PITCH | {"covered": "yes"}, None),
    (PITCH | {"building": "yes"}, None),
    ({"amenity": "school", "access": "private"}, None),
    ({"amenity": "school", "access": "no"}, None),
    ({"amenity": "school", "building": "civic"}, "school"),
    ({"building": "school"}, "school"),
    ({"amenity": "place_of_worship"}, "worship"),
    ({"building": "government"}, "government"),
    ({"leisure": "sports_centre"}, "sports"),
    ({"amenity": "police"}, "police"),
    ({"amenity": "shelter", "building": "bunker"}, "bunker"),
    ({"amenity": "pharmacy"}, None),
    ({}, None),
])
def test_classify(tags, expected) -> None:
    assert classify(tags) == expected


PLACES = [
    {"railway": "station", "station": "subway"}, {"building": "bunker"},
    {"amenity": "parking", "parking": "underground"}, {"amenity": "hospital"},
    {"amenity": "school"}, {"amenity": "police"}, {"amenity": "place_of_worship"},
    {"amenity": "townhall"}, {"building": "government"}, {"leisure": "sports_centre"},
    {"amenity": "shelter", "shelter_type": "basic_hut"}, {"leisure": "park"}, {"leisure": "pitch"},
]


@pytest.mark.parametrize("place", PLACES)
def test_closed_and_unfinished_places_are_refused(place) -> None:
    assert classify(place) is not None
    for tags in (
        {"construction": "yes"}, {"building": "construction"}, {"proposed": "yes"},
        {"disused:amenity": "school"}, {"abandoned:railway": "station"},
        {"construction:building": "yes"}, {"proposed:leisure": "park"},
        {"demolished:building": "yes"}, {"razed:military": "bunker"}, {"ruins:building": "yes"},
        {"disused:station": "subway"}, {"disused:parking": "underground"},
    ):
        assert classify(place | tags) is None, tags


@pytest.mark.parametrize("tags", [
    {"disused:shop": "bakery"}, {"abandoned:highway": "path"}, {"construction": "no"},
    {"proposed": "no"}, {"was:amenity": "cinema"}, {"old_name": "Exemple"},
    {"disused:amenity_note": "x"}, {"disused": "no"},
])
def test_the_past_of_something_else_does_not_refuse(tags) -> None:
    assert classify({"amenity": "school"} | tags) == "school"


def _bounds(height_m: float, width_m: float) -> dict[str, float]:
    """Bounds of roughly that size around the reference point."""
    dlat = height_m / 111_195
    dlon = width_m / (111_195 * math.cos(math.radians(48.85)))
    return {"minlat": 48.85, "minlon": 2.35, "maxlat": 48.85 + dlat, "maxlon": 2.35 + dlon}


PARK = {"leisure": "park"}
SCHOOL = {"amenity": "school"}


@pytest.mark.parametrize("element_type", ["way", "relation"])
def test_position_is_the_middle_of_the_bounds(element_type) -> None:
    result = _parse_element({
        "type": element_type, "id": 1, "tags": SCHOOL,
        "bounds": {"minlat": 48.0, "minlon": 2.0, "maxlat": 49.0, "maxlon": 3.0},
    })
    assert (result["latitude"], result["longitude"]) == (48.5, 2.5)
    assert result["osm_id"] == f"{element_type}/1"
    assert result["name"] == "École"


def test_center_is_used_if_present() -> None:
    result = _parse_element({
        "type": "relation", "id": 1, "tags": SCHOOL,
        "center": {"lat": 48.1, "lon": 2.1},
        "bounds": {"minlat": 48.0, "minlon": 2.0, "maxlat": 49.0, "maxlon": 3.0},
    })
    assert (result["latitude"], result["longitude"]) == (48.1, 2.1)


def test_no_position_no_place() -> None:
    assert _parse_element({"type": "way", "id": 1, "tags": SCHOOL}) is None
    assert _parse_element({"type": "node", "id": 1, "tags": SCHOOL}) is None


@pytest.mark.parametrize(("height", "width", "kept"), [
    (60, 60, True), (40, 200, False), (200, 40, False),
])
def test_open_space_must_be_large_enough(height, width, kept) -> None:
    result = _parse_element(
        {"type": "way", "id": 1, "tags": PARK, "bounds": _bounds(height, width)},
    )
    assert (result is not None) is kept


@pytest.mark.parametrize("element", [
    {"type": "node", "id": 1, "lat": 48.85, "lon": 2.35, "tags": PARK},
    {"type": "way", "id": 1, "center": {"lat": 48.85, "lon": 2.35}, "tags": PARK},
])
def test_open_space_of_unknown_size_is_dropped(element) -> None:
    assert _parse_element(element) is None


CUSTOM_ANSWER = {"elements": [
    {"type": "node", "id": 1, "lat": 48.85, "lon": 2.35, "tags": {"railway": "station"}},
    {"type": "node", "id": 2, "lat": 48.86, "lon": 2.35, "tags": {"amenity": "school", "access": "private"}},
    {"type": "node", "id": 3, "lat": 48.87, "lon": 2.35, "tags": PARK},
    {"type": "node", "id": 4, "lat": 48.88, "lon": 2.35, "tags": {"amenity": "pharmacy"}},
]}


async def _fetch(tags) -> list[str]:
    session = MagicMock()
    session.post = MagicMock(return_value=MockResponse(CUSTOM_ANSWER))
    client = OverpassClient(session=session, tags=tags)
    return [s["shelter_type"] for s in await client.fetch_shelters(48.85, 2.35, 2000)]


async def test_default_tags_drop_unusable_places() -> None:
    assert await _fetch(None) == []


async def test_custom_tags_keep_everything() -> None:
    assert await _fetch(["amenity=pharmacy"]) == ["shelter", "shelter", "open_space", "shelter"]


def test_a_custom_station_that_is_not_one_is_a_plain_shelter() -> None:
    element = {"type": "node", "id": 1, "lat": 48.85, "lon": 2.35, "tags": {"station": "subway"}}
    assert _parse_element(element, custom_tags=True)["shelter_type"] == "shelter"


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
