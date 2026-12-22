"""Tests for Shelter Finder shelter logic."""

from __future__ import annotations

import pytest

from custom_components.shelter_finder.const import (
    SHELTER_LABELS_FR,
    SHELTER_TYPES,
    THREAT_SHELTER_SCORES,
    THREAT_TYPES,
)
from custom_components.shelter_finder.routing import RouteResult
from custom_components.shelter_finder.shelter_logic import (
    compute_adaptive_radii,
    deduplicate_shelters,
    merge_shelters_and_pois,
    rank_shelters,
    rate_type,
)


HERE = {"person_lat": 48.85, "person_lon": 2.35}


def place(shelter_type: str, metres: float = 0) -> dict:
    """A place this far north of the person, named after its type."""
    return {
        "id": shelter_type, "name": shelter_type, "shelter_type": shelter_type,
        "latitude": 48.85 + metres / 111_195, "longitude": 2.35,
    }


def ranking(shelters, threats, **kwargs) -> list[str]:
    return [s["name"] for s in rank_shelters(shelters, threats, **HERE, **kwargs)]


def test_rate_type_is_the_mean_over_the_threats() -> None:
    assert rate_type("bunker", ["storm"]) == 9
    assert rate_type("civic", ["storm", "earthquake"]) == 5.5
    assert rate_type("open_space", ["earthquake"]) > rate_type("bunker", ["earthquake"])


def test_rate_type_without_threat_uses_them_all() -> None:
    assert rate_type("civic", []) == rate_type("civic", THREAT_TYPES) == 6


def test_rate_type_unknown_type() -> None:
    assert rate_type("unknown_thing", ["storm"]) == 0
    assert rate_type("", []) == 0


def test_five_minutes_cost_one_point() -> None:
    best = rank_shelters([place("bunker", 840)], ["storm"], **HERE)[0]  # 10 min on foot
    assert (best["rating"], best["distance_m"], best["eta_minutes"]) == (9, 840, 10.0)
    assert best["route_source"] == "haversine"
    assert best["score"] == pytest.approx(7)


def test_the_score_is_rounded() -> None:
    best = rank_shelters([place("school", 100)], [], **HERE)[0]
    assert best["score"] == 4.93  # 31 / 6 - 1.2 / 5


def test_attack_close_town_hall_before_far_police() -> None:
    shelters = [place("police", 2500), place("civic", 100)]
    assert ranking(shelters, ["attack"]) == ["civic", "police"]


def test_attack_bunker_before_school_at_the_same_place() -> None:
    assert ranking([place("school"), place("bunker")], ["attack"]) == ["bunker", "school"]


def test_earthquake_park_before_gymnasium() -> None:
    shelters = [place("sports", 300), place("open_space", 300)]
    assert ranking(shelters, ["earthquake"]) == ["open_space", "sports"]


def test_most_versatile_places_first_without_a_threat() -> None:
    shelters = [place(t, 300) for t in ("school", "civic", "subway", "bunker")]
    assert ranking(shelters, []) == ["bunker", "subway", "civic", "school"]


def test_rank_shelters_empty() -> None:
    assert rank_shelters([], ["storm"], **HERE) == []


def test_rank_shelters_does_not_change_the_list() -> None:
    shelter = place("bunker")
    rank_shelters([shelter], ["storm"], **HERE)
    assert shelter == place("bunker")


def test_adaptive_radii_enough_results() -> None:
    radii = compute_adaptive_radii(2000, 15000, found_count=5, min_results=3)
    assert radii == []

def test_adaptive_radii_not_enough() -> None:
    radii = compute_adaptive_radii(2000, 15000, found_count=1, min_results=3)
    assert len(radii) > 0
    assert radii[0] == 5000
    assert radii[1] == 10000

def test_adaptive_radii_capped() -> None:
    radii = compute_adaptive_radii(5000, 15000, found_count=0, min_results=3)
    assert all(r <= 15000 for r in radii)

def test_deduplicate_shelters_nearby() -> None:
    shelters = [
        {"osm_id": "node/1", "name": "A", "latitude": 48.85000, "longitude": 2.35000, "source": "manual"},
        {"osm_id": "node/2", "name": "B", "latitude": 48.85001, "longitude": 2.35001, "source": "osm"},
    ]
    result = deduplicate_shelters(shelters, threshold_m=50)
    assert len(result) == 1
    assert result[0]["name"] == "A"

def test_deduplicate_shelters_far_apart() -> None:
    shelters = [
        {"osm_id": "node/1", "name": "A", "latitude": 48.85, "longitude": 2.35, "source": "osm"},
        {"osm_id": "node/2", "name": "B", "latitude": 48.86, "longitude": 2.36, "source": "osm"},
    ]
    result = deduplicate_shelters(shelters, threshold_m=50)
    assert len(result) == 2

def test_merge_pois_first() -> None:
    osm = [{"osm_id": "node/1", "name": "OSM Shelter", "latitude": 48.85, "longitude": 2.35, "shelter_type": "shelter", "source": "osm"}]
    pois = [{"id": "poi1", "name": "Ma Cave", "latitude": 48.86, "longitude": 2.36, "shelter_type": "bunker", "source": "manual"}]
    merged = merge_shelters_and_pois(osm, pois)
    assert len(merged) == 2
    assert merged[0]["source"] == "manual"

def test_deduplicate_keeps_nearby_places_of_different_types() -> None:
    shelters = [
        {"name": "Parc", "latitude": 48.85, "longitude": 2.35, "shelter_type": "open_space"},
        {"name": "École", "latitude": 48.85001, "longitude": 2.35001, "shelter_type": "school"},
        {"name": "École bis", "latitude": 48.85002, "longitude": 2.35002, "shelter_type": "school"},
    ]
    assert [s["name"] for s in deduplicate_shelters(shelters)] == ["Parc", "École"]


def test_merge_deduplicates() -> None:
    osm = [{"osm_id": "node/1", "name": "OSM Shelter", "latitude": 48.85000, "longitude": 2.35000, "shelter_type": "shelter", "source": "osm"}]
    pois = [{"id": "poi1", "name": "Ma Cave", "latitude": 48.85001, "longitude": 2.35001, "shelter_type": "shelter", "source": "manual"}]
    merged = merge_shelters_and_pois(osm, pois)
    assert len(merged) == 1
    assert merged[0]["name"] == "Ma Cave"


def test_a_real_route_replaces_the_straight_line() -> None:
    shelters = [place("civic", 100), place("police", 200)]
    routes = {
        "civic": RouteResult(3000, 2400, "osrm"), "police": RouteResult(250, 200, "osrm"),
    }
    ranked = rank_shelters(shelters, ["attack"], **HERE, routes=routes)
    assert [
        (s["name"], s["distance_m"], s["eta_minutes"], s["route_source"]) for s in ranked
    ] == [("police", 250, 3.3, "osrm"), ("civic", 3000, 40.0, "osrm")]
    assert ranked[1]["score"] == pytest.approx(7 - 8)


def test_a_straight_line_uses_the_travel_mode() -> None:
    # The routing service has its own travel mode: only its real routes count.
    routes = {"civic": RouteResult(4980, 4980 / 1.4, "haversine")}
    best = rank_shelters(
        [place("civic", 4980)], ["attack"], **HERE, travel_mode="driving", routes=routes,
    )[0]
    assert (best["eta_minutes"], best["route_source"]) == (10.0, "haversine")
    assert best["score"] == pytest.approx(5)


def test_underground_parking_scores() -> None:
    assert {
        threat: scores["underground_parking"]
        for threat, scores in THREAT_SHELTER_SCORES.items()
    } == {
        "storm": 6, "earthquake": 1, "attack": 7, "armed_conflict": 9,
        "flood": 0, "nuclear_chemical": 8,
    }


def test_every_type_has_a_french_label_and_scores() -> None:
    assert set(SHELTER_LABELS_FR) == set(SHELTER_TYPES)
    for scores in THREAT_SHELTER_SCORES.values():
        assert set(scores) == set(SHELTER_TYPES)
