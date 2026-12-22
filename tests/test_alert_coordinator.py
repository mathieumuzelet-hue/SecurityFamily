"""Tests for AlertCoordinator."""

from __future__ import annotations

import asyncio
from unittest.mock import MagicMock

import pytest

from custom_components.shelter_finder import alert_coordinator as alert_module
from custom_components.shelter_finder.alert_coordinator import AlertCoordinator
from custom_components.shelter_finder.const import THREAT_TYPES
from custom_components.shelter_finder.routing import RouteResult


class _FakeRoutingService:
    def __init__(self, overrides: dict[tuple, RouteResult] | None = None) -> None:
        self.overrides = overrides or {}
        self.calls: list[tuple] = []

    async def async_get_route(self, lat1, lon1, lat2, lon2) -> RouteResult:
        key = (round(lat1, 4), round(lon1, 4), round(lat2, 4), round(lon2, 4))
        self.calls.append(key)
        return self.overrides.get(
            key,
            RouteResult(distance_m=999.0, eta_seconds=500.0, source="osrm"),
        )

    async def async_get_routes_batch(self, person_lat, person_lon, candidates, urgent=False):
        out: dict[str, RouteResult] = {}
        for c in candidates:
            r = await self.async_get_route(person_lat, person_lon, c["latitude"], c["longitude"])
            out[c["id"]] = r
        return out


@pytest.fixture
def mock_hass() -> MagicMock:
    hass = MagicMock()
    hass.states = MagicMock()
    return hass

@pytest.fixture
def mock_shelter_coordinator() -> MagicMock:
    coord = MagicMock()
    coord.data = [
        {"osm_id": "node/1", "name": "Abri A", "latitude": 48.856, "longitude": 2.352, "shelter_type": "bunker", "source": "osm"},
        {"osm_id": "node/2", "name": "Abri B", "latitude": 48.860, "longitude": 2.340, "shelter_type": "subway", "source": "osm"},
    ]
    coord.search_radius = 2000
    return coord

@pytest.fixture
def alert_coord(mock_hass: MagicMock, mock_shelter_coordinator: MagicMock) -> AlertCoordinator:
    return AlertCoordinator(
        hass=mock_hass,
        shelter_coordinator=mock_shelter_coordinator,
        persons=["person.alice", "person.bob"],
        travel_mode="walking",
        re_notification_interval=5,
        max_re_notifications=3,
    )

def test_initial_state(alert_coord: AlertCoordinator) -> None:
    assert alert_coord.is_active is False
    assert alert_coord.threat_type is None
    assert alert_coord.persons_safe == []

def test_trigger_alert(alert_coord: AlertCoordinator) -> None:
    alert_coord.trigger("storm", triggered_by="manual")
    assert alert_coord.is_active is True
    assert alert_coord.threat_type == "storm"
    assert alert_coord.triggered_by == "manual"
    assert alert_coord.triggered_at is not None

def test_cancel_alert(alert_coord: AlertCoordinator) -> None:
    alert_coord.trigger("storm", triggered_by="manual")
    alert_coord.cancel()
    assert alert_coord.is_active is False
    assert alert_coord.threat_type is None
    assert alert_coord.persons_safe == []

def test_confirm_safe(alert_coord: AlertCoordinator) -> None:
    alert_coord.trigger("storm", triggered_by="manual")
    alert_coord.confirm_safe("person.alice")
    assert "person.alice" in alert_coord.persons_safe

def test_confirm_safe_no_duplicate(alert_coord: AlertCoordinator) -> None:
    alert_coord.trigger("storm", triggered_by="manual")
    alert_coord.confirm_safe("person.alice")
    alert_coord.confirm_safe("person.alice")
    assert alert_coord.persons_safe.count("person.alice") == 1

def test_confirm_safe_when_no_alert(alert_coord: AlertCoordinator) -> None:
    alert_coord.confirm_safe("person.alice")
    assert alert_coord.persons_safe == []

def test_all_safe_property(alert_coord: AlertCoordinator) -> None:
    alert_coord.trigger("storm", triggered_by="manual")
    assert alert_coord.all_safe is False
    alert_coord.confirm_safe("person.alice")
    assert alert_coord.all_safe is False
    alert_coord.confirm_safe("person.bob")
    assert alert_coord.all_safe is True

@pytest.mark.asyncio
async def test_get_best_shelter_for_person(alert_coord: AlertCoordinator, mock_hass: MagicMock) -> None:
    alert_coord.trigger("storm", triggered_by="manual")
    mock_state = MagicMock()
    mock_state.attributes = {"latitude": 48.857, "longitude": 2.351}
    mock_hass.states.get.return_value = mock_state
    result = await alert_coord.get_best_shelter("person.alice")
    assert result is not None
    assert "name" in result
    assert "distance_m" in result
    assert "score" in result


@pytest.mark.asyncio
async def test_get_best_shelter_uses_routing_service_for_distance_and_eta(monkeypatch) -> None:
    from custom_components.shelter_finder.alert_coordinator import AlertCoordinator

    class FakeState:
        def __init__(self, lat, lon):
            self.attributes = {"latitude": lat, "longitude": lon}

    class FakeStates:
        def get(self, _): return FakeState(48.853, 2.3499)

    class FakeHass:
        states = FakeStates()

    class FakeCoord:
        data = [
            {"id": "s1", "latitude": 48.858, "longitude": 2.340, "shelter_type": "bunker"},
        ]

    routing = _FakeRoutingService(overrides={
        (48.853, 2.3499, 48.858, 2.34): RouteResult(
            distance_m=450.0, eta_seconds=320.0, source="osrm"
        ),
    })

    ac = AlertCoordinator(
        hass=FakeHass(),
        shelter_coordinator=FakeCoord(),
        persons=["person.alice"],
        travel_mode="walking",
        routing_service=routing,
    )
    ac.trigger("attack")
    best = await ac.get_best_shelter("person.alice")
    assert best is not None
    assert best["distance_m"] == 450
    # eta_minutes == 320s / 60 rounded to 1 decimal
    assert best["eta_minutes"] == pytest.approx(5.3, abs=0.1)
    assert best["route_source"] == "osrm"

def test_trigger_invalid_threat_type(alert_coord: AlertCoordinator) -> None:
    with pytest.raises(ValueError, match="Unknown threat type"):
        alert_coord.trigger("zombie_apocalypse", triggered_by="manual")

def test_should_re_notify(alert_coord: AlertCoordinator) -> None:
    alert_coord.trigger("storm", triggered_by="manual")
    assert alert_coord.should_re_notify("person.alice") is True
    alert_coord.record_notification("person.alice")  # first notification
    alert_coord.record_notification("person.alice")
    alert_coord.record_notification("person.alice")
    assert alert_coord.should_re_notify("person.alice") is True
    alert_coord.record_notification("person.alice")  # third reminder
    assert alert_coord.should_re_notify("person.alice") is False

def test_zero_re_notifications_means_none(alert_coord: AlertCoordinator) -> None:
    alert_coord.max_re_notifications = 0
    alert_coord.trigger("storm")
    assert alert_coord.should_re_notify("person.alice") is False
    alert_coord.record_notification("person.alice")
    assert alert_coord.should_re_notify("person.alice") is False

def test_each_alert_has_its_own_id(alert_coord: AlertCoordinator) -> None:
    assert alert_coord.alert_id is None
    alert_coord.trigger("storm")
    first = alert_coord.alert_id
    alert_coord.trigger("storm")
    assert first and alert_coord.alert_id and alert_coord.alert_id != first
    alert_coord.cancel()
    assert alert_coord.alert_id is None

@pytest.mark.asyncio
async def test_best_shelter_without_routing(alert_coord: AlertCoordinator, mock_hass: MagicMock) -> None:
    mock_hass.states.get.return_value.attributes = {"latitude": 48.8566, "longitude": 2.3522}
    alert_coord.routing_service = MagicMock()
    alert_coord.trigger("storm")
    best = await alert_coord.get_best_shelter("person.alice", use_routing=False)
    assert best["route_source"] == "haversine"
    alert_coord.routing_service.async_get_routes_batch.assert_not_called()

def test_should_not_re_notify_safe_person(alert_coord: AlertCoordinator) -> None:
    alert_coord.trigger("storm", triggered_by="manual")
    alert_coord.confirm_safe("person.alice")
    assert alert_coord.should_re_notify("person.alice") is False

def test_trigger_default_is_not_drill(alert_coord: AlertCoordinator) -> None:
    alert_coord.trigger("storm", triggered_by="manual")
    assert alert_coord.is_drill is False

def test_trigger_with_drill_true(alert_coord: AlertCoordinator) -> None:
    alert_coord.trigger("storm", triggered_by="manual", drill=True)
    assert alert_coord.is_active is True
    assert alert_coord.is_drill is True
    assert alert_coord.threat_type == "storm"

def test_cancel_clears_drill_flag(alert_coord: AlertCoordinator) -> None:
    alert_coord.trigger("storm", triggered_by="manual", drill=True)
    alert_coord.cancel()
    assert alert_coord.is_drill is False

def test_retrigger_real_after_drill_resets_flag(alert_coord: AlertCoordinator) -> None:
    alert_coord.trigger("storm", triggered_by="manual", drill=True)
    alert_coord.cancel()
    alert_coord.trigger("flood", triggered_by="manual")
    assert alert_coord.is_drill is False


@pytest.mark.asyncio
async def test_get_best_shelter_does_not_mutate_cached_shelter_dicts() -> None:
    """Regression: get_best_shelter must not mutate coordinator's cached shelter dicts.

    Previously, writing eta_minutes / route_source to the ranked result would
    leak into self.shelter_coordinator.data and persist across alerts.
    """
    from custom_components.shelter_finder.alert_coordinator import AlertCoordinator

    class FakeState:
        def __init__(self, lat, lon):
            self.attributes = {"latitude": lat, "longitude": lon}

    class FakeStates:
        def get(self, _): return FakeState(48.853, 2.3499)

    class FakeHass:
        states = FakeStates()

    original_shelters = [
        {"id": "s1", "latitude": 48.858, "longitude": 2.340, "shelter_type": "bunker"},
    ]

    class FakeCoord:
        data = original_shelters

    routing = _FakeRoutingService(overrides={
        (48.853, 2.3499, 48.858, 2.34): RouteResult(
            distance_m=450.0, eta_seconds=320.0, source="osrm"
        ),
    })

    ac = AlertCoordinator(
        hass=FakeHass(),
        shelter_coordinator=FakeCoord(),
        persons=["person.alice"],
        travel_mode="walking",
        routing_service=routing,
    )
    ac.trigger("attack")
    best = await ac.get_best_shelter("person.alice")
    assert best is not None
    # The returned dict has the enrichment keys.
    assert "eta_minutes" in best
    assert "route_source" in best
    # But the original cached shelter dict must NOT have been mutated.
    assert "eta_minutes" not in original_shelters[0]
    assert "route_source" not in original_shelters[0]

    # Call a second time (e.g. re-notification path) — the cached shelter
    # must still be untouched. This guards the B1 fix against a regression
    # where repeated enrichment could leak into the shared dict.
    best2 = await ac.get_best_shelter("person.alice")
    assert best2 is not None
    assert "eta_minutes" in best2
    assert "eta_minutes" not in original_shelters[0]
    assert "route_source" not in original_shelters[0]
    assert "distance_m" not in original_shelters[0]


# ---------------------------------------------------------------------------
# v0.6.3 — strict per-person distance cutoff before ranking
# ---------------------------------------------------------------------------

class _FakeState:
    def __init__(self, lat: float, lon: float) -> None:
        self.attributes = {"latitude": lat, "longitude": lon}


class _FakeStates:
    def __init__(self, state: _FakeState) -> None:
        self._state = state

    def get(self, _entity_id: str) -> _FakeState:
        return self._state


class _FakeHass:
    def __init__(self, state: _FakeState) -> None:
        self.states = _FakeStates(state)


class _FakeShelterCoord:
    def __init__(self, shelters: list[dict], search_radius: int = 2000) -> None:
        self.data = shelters
        self.search_radius = search_radius


@pytest.mark.asyncio
async def test_get_best_shelter_filters_distant_shelters() -> None:
    """A close mairie (civic, lower type-score) must beat a far metro (high type-score)."""
    # Person in central Paris (Hotel de Ville area).
    person_lat, person_lon = 48.8566, 2.3522

    # Close shelter ~500 m east: civic/mairie. Rated 7 for an attack.
    close_mairie = {
        "id": "close-mairie",
        "latitude": 48.8566,
        "longitude": 2.3590,  # ~500 m east
        "shelter_type": "civic",
    }
    # Far shelter ~22 km NW (Argenteuil/Cergy direction): subway.
    far_metro = {
        "id": "far-metro",
        "latitude": 49.0470,  # ~22 km NW of Paris center
        "longitude": 2.2470,
        "shelter_type": "subway",
    }

    ac = AlertCoordinator(
        hass=_FakeHass(_FakeState(person_lat, person_lon)),
        shelter_coordinator=_FakeShelterCoord([close_mairie, far_metro], search_radius=2000),
        persons=["person.d"],
        travel_mode="walking",
    )
    ac.trigger("attack")
    best = await ac.get_best_shelter("person.d")
    assert best is not None
    assert best["id"] == "close-mairie", (
        f"expected the 500 m mairie but got {best['id']} "
        f"(distance_m={best.get('distance_m')})"
    )


@pytest.mark.asyncio
async def test_get_best_shelter_widens_when_too_few_in_initial_cutoff() -> None:
    """If <3 shelters within 1.5x radius, widen to 3x."""
    person_lat, person_lon = 48.8566, 2.3522
    # search_radius = 2000 m -> initial cutoff = 3000 m, widen = 6000 m.
    # One close shelter within 3 km, five more in the 3-6 km ring.
    shelters: list[dict] = [
        # within 3 km (~1.5 km east)
        {
            "id": "close-1",
            "latitude": 48.8566,
            "longitude": 2.3724,
            "shelter_type": "shelter",
        },
    ]
    # 5 shelters between 3 km and 6 km away (~4.5 km south).
    for i in range(5):
        shelters.append({
            "id": f"mid-{i}",
            "latitude": 48.8566 - 0.040 - i * 0.001,
            "longitude": 2.3522,
            "shelter_type": "bunker",
        })

    ac = AlertCoordinator(
        hass=_FakeHass(_FakeState(person_lat, person_lon)),
        shelter_coordinator=_FakeShelterCoord(shelters, search_radius=2000),
        persons=["person.a"],
        travel_mode="driving",
    )
    ac.trigger("attack")
    best = await ac.get_best_shelter("person.a")
    assert best is not None
    # After widening, all 6 candidates are in play; by car, a bunker (10)
    # beats a plain shelter (3). We should get one of the "mid-*" shelters.
    assert best["id"].startswith("mid-"), (
        f"expected widened pool to be used, got {best['id']}"
    )


@pytest.mark.asyncio
async def test_get_best_shelter_returns_none_when_no_shelters_within_3x() -> None:
    """When every shelter is beyond 3x search_radius, return None."""
    person_lat, person_lon = 48.8566, 2.3522
    # search_radius = 2000 m -> 3x = 6000 m. Put all shelters ~22 km away.
    shelters = [
        {
            "id": f"far-{i}",
            "latitude": 49.0470 + i * 0.001,
            "longitude": 2.2470,
            "shelter_type": "bunker",
        }
        for i in range(3)
    ]

    ac = AlertCoordinator(
        hass=_FakeHass(_FakeState(person_lat, person_lon)),
        shelter_coordinator=_FakeShelterCoord(shelters, search_radius=2000),
        persons=["person.a"],
        travel_mode="walking",
    )
    ac.trigger("attack")
    best = await ac.get_best_shelter("person.a")
    assert best is None


# ---------------------------------------------------------------------------
# v0.7.0 — the most versatile place, or the best one for the threat
# ---------------------------------------------------------------------------

def _place(shelter_type: str, metres: float = 300, **extra) -> dict:
    """A place this far north of the person, named after its type."""
    return {
        "id": shelter_type, "name": shelter_type, "shelter_type": shelter_type,
        "latitude": 48.85 + metres / 111_195, "longitude": 2.35, **extra,
    }


def _coordinator(shelters: list[dict], **kwargs) -> AlertCoordinator:
    return AlertCoordinator(
        hass=_FakeHass(_FakeState(48.85, 2.35)),
        shelter_coordinator=_FakeShelterCoord(shelters),
        persons=["person.a"], **kwargs,
    )


async def _recommended(ac: AlertCoordinator, **kwargs) -> str | None:
    best = await ac.get_recommended_shelter("person.a", **kwargs)
    return best and best["name"]


async def test_attack_prefers_a_close_town_hall_to_a_far_police_station() -> None:
    ac = _coordinator([_place("police", 2500), _place("civic", 100)])
    ac.trigger("attack")
    assert await _recommended(ac) == "civic"


async def test_flood_never_recommends_an_underground_place() -> None:
    underground = [_place(t) for t in ("subway", "bunker", "underground_parking")]
    ac = _coordinator(underground)
    ac.trigger("flood")
    assert await _recommended(ac) is None
    assert await _recommended(ac, use_routing=False) is None
    assert await ac.get_best_shelter("person.a") is None
    # A usable place counts, even further than the first limit.
    ac = _coordinator([*underground, _place("school", 4000)])
    ac.trigger("flood")
    assert await _recommended(ac) == "school"


async def test_a_manual_place_has_no_privilege_during_an_alert() -> None:
    cellar = _place("bunker", source="manual")
    ac = _coordinator([cellar])
    ac.trigger("flood")
    assert await _recommended(ac) is None
    ac.trigger("storm")
    assert await _recommended(ac) == "bunker"


async def test_there_is_no_minimum_without_an_alert() -> None:
    ac = _coordinator([_place("bunker")], enabled_threats=["flood"])
    assert await _recommended(ac) == "bunker"
    assert await ac.get_best_shelter("person.a") is None


async def test_no_alert_prefers_the_most_versatile_place() -> None:
    ac = _coordinator([_place("school", 100), _place("open_space", 50), _place("bunker")])
    assert await _recommended(ac) == "bunker"


async def test_only_the_enabled_threats_count_without_an_alert() -> None:
    shelters = [_place("bunker"), _place("civic"), _place("open_space")]
    ac = _coordinator(shelters, enabled_threats=["earthquake"])
    assert await _recommended(ac) == "open_space"
    ac.trigger("attack")  # not enabled, but it is happening
    assert ac.rated_threats == ["attack"]
    assert await _recommended(ac) == "bunker"
    ac.cancel()
    assert ac.rated_threats == ["earthquake"]
    assert await _recommended(ac) == "open_space"


@pytest.mark.parametrize("enabled", [None, [], ["zombies"]])
def test_without_enabled_threats_all_of_them_count(enabled) -> None:
    ac = _coordinator([], enabled_threats=enabled)
    assert ac.rated_threats == THREAT_TYPES
    ac.rated_threats.clear()  # a copy
    assert ac.rated_threats == THREAT_TYPES


def test_unknown_enabled_threats_are_ignored() -> None:
    assert _coordinator([], enabled_threats=["zombies", "flood"]).rated_threats == ["flood"]


async def test_in_the_countryside_the_best_known_place_without_an_alert() -> None:
    ac = _coordinator([
        {"name": "nowhere", "shelter_type": "bunker"}, _place("civic", 14_000), _place("school", 9_000),
    ])
    assert await _recommended(ac) == "school"  # 107 min, against 167
    ac.trigger("storm")
    assert await _recommended(ac) is None


async def test_no_place_beyond_the_widest_search() -> None:
    ac = _coordinator([_place("bunker", 16_000)])
    assert await _recommended(ac) is None
    ac.shelter_coordinator.adaptive_radius_max = 17_000
    assert await _recommended(ac) == "bunker"
    ac.shelter_coordinator.adaptive_radius_max = 15_000
    ac.shelter_coordinator.search_radius = 6_000  # within the usual limit
    assert await _recommended(ac) == "bunker"


async def test_the_limit_is_kept_when_something_is_within_it() -> None:
    ac = _coordinator(
        [_place("open_space", 5000), _place("bunker", 7000)], travel_mode="driving",
    )
    assert await _recommended(ac) == "open_space"


@pytest.mark.parametrize("active", [False, True])
async def test_only_an_alert_is_urgent(active, monkeypatch) -> None:
    seen = []

    class _Slow:
        async def async_get_routes_batch(self, lat, lon, candidates, urgent=False):
            seen.append(urgent)
            await asyncio.sleep(0.05)
            return {c["id"]: RouteResult(777, 600, "osrm") for c in candidates}

    monkeypatch.setattr(alert_module, "ROUTING_TIMEOUT_S", 0.01)
    ac = _coordinator([_place("bunker")], routing_service=_Slow())
    if active:
        ac.trigger("storm")
    best = await ac.get_recommended_shelter("person.a")
    assert seen == [active]
    assert best["route_source"] == ("haversine" if active else "osrm")


async def test_a_straight_line_from_the_service_gives_the_driving_time() -> None:
    class _Lines:
        async def async_get_routes_batch(self, lat, lon, candidates, urgent=False):
            return {c["id"]: RouteResult(2490, 2490 / 1.4, "haversine") for c in candidates}

    ac = _coordinator([_place("bunker", 2490)], travel_mode="driving", routing_service=_Lines())
    best = await ac.get_recommended_shelter("person.a")
    assert (best["eta_minutes"], best["route_source"]) == (5.0, "haversine")


async def test_a_routing_error_leaves_straight_lines_and_no_position_in_the_log(caplog) -> None:
    class _Broken:
        async def async_get_routes_batch(self, *args, **kwargs):
            raise RuntimeError("48.85,2.35")

    ac = _coordinator([_place("bunker")], routing_service=_Broken())
    best = await ac.get_recommended_shelter("person.a")
    assert (best["name"], best["route_source"]) == ("bunker", "haversine")
    assert "RuntimeError" in caplog.text and "48.85" not in caplog.text


def test_the_place_found_belongs_to_one_alert() -> None:
    ac = _coordinator([])
    found = (_place("bunker"), (48.85, 2.35), [])

    def stored(person: str = "person.a") -> dict | None:
        result = ac.found_place(person)
        return result and result.place

    ac.store_place(None, "person.a", *found)  # no alert
    assert stored() is None
    ac.trigger("storm")
    first = ac.alert_id
    ac.store_place(first, "person.a", *found)
    assert stored() == found[0]
    assert stored("person.b") is None
    ac.trigger("storm")
    assert stored() is None
    ac.store_place(first, "person.a", *found)  # too late
    assert stored() is None
    ac.store_place(ac.alert_id, "person.a", *found)
    ac.store_place(ac.alert_id, "person.a", None, *found[1:])
    assert stored() is None
    ac.store_place(ac.alert_id, "person.a", *found)
    ac.cancel()
    assert stored() is None


def test_nothing_is_stored_once_safe() -> None:
    ac = _coordinator([])
    ac.trigger("storm")
    ac.confirm_safe("person.a")
    ac.store_place(ac.alert_id, "person.a", _place("bunker"), (48.85, 2.35), [])
    assert ac.found_place("person.a") is None


async def test_a_park_is_no_refuge_from_a_flood() -> None:
    ac = _coordinator([_place("open_space", 100)])
    ac.trigger("flood")
    assert await _recommended(ac) is None
    ac = _coordinator([_place("open_space", 100), _place("civic", 2600)])
    ac.trigger("flood")
    assert await _recommended(ac) == "civic"
