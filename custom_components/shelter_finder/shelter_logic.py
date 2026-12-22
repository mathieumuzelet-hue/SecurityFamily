"""Shelter scoring, ranking, and adaptive radius logic."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from .const import (
    ADAPTIVE_RADIUS_MIN_RESULTS,
    MINUTES_PER_POINT,
    THREAT_SHELTER_SCORES,
    THREAT_TYPES,
)
from .routing import RouteResult, calculate_eta_minutes, haversine_distance


def rate_type(shelter_type: str, threats: Sequence[str]) -> float:
    """Rate a type of place from 0 to 10: its mean score over the threats, or over all."""
    threats = threats or THREAT_TYPES
    return sum(
        THREAT_SHELTER_SCORES.get(threat, {}).get(shelter_type, 0) for threat in threats
    ) / len(threats)


def rank_shelters(
    shelters: list[dict[str, Any]],
    threats: Sequence[str],
    person_lat: float,
    person_lon: float,
    travel_mode: str = "walking",
    routes: dict[str, RouteResult] | None = None,
) -> list[dict[str, Any]]:
    """Return copies of the shelters with their rating and trip, best first."""
    ranked = []
    for shelter in shelters:
        route = (routes or {}).get(shelter.get("id", ""))
        if route is not None and route.source == "osrm":
            distance, source = route.distance_m, route.source
            eta = round(route.eta_seconds / 60, 1)
        else:
            distance, source = haversine_distance(
                person_lat, person_lon, shelter["latitude"], shelter["longitude"],
            ), "haversine"
            eta = calculate_eta_minutes(distance, travel_mode)
        rating = rate_type(shelter.get("shelter_type", ""), threats)
        ranked.append({
            **shelter,
            "rating": rating,
            "distance_m": round(distance),
            "eta_minutes": eta,
            "route_source": source,
            "score": round(rating - eta / MINUTES_PER_POINT, 2),
        })
    ranked.sort(key=lambda s: s["rating"] - s["eta_minutes"] / MINUTES_PER_POINT, reverse=True)
    return ranked


def compute_adaptive_radii(base_radius: int, max_radius: int, found_count: int, min_results: int = ADAPTIVE_RADIUS_MIN_RESULTS) -> list[int]:
    if found_count >= min_results:
        return []
    expanded = []
    r1 = int(base_radius * 2.5)
    r2 = int(base_radius * 5)
    if r1 <= max_radius:
        expanded.append(r1)
    if r2 <= max_radius and r2 != r1:
        expanded.append(r2)
    return expanded


def deduplicate_shelters(shelters: list[dict[str, Any]], threshold_m: float = 50.0) -> list[dict[str, Any]]:
    """Drop the places of the same type that are next to one already kept."""
    result: list[dict[str, Any]] = []
    for shelter in shelters:
        is_dup = False
        for existing in result:
            # A park must not erase the school next to it.
            if shelter.get("shelter_type") != existing.get("shelter_type"):
                continue
            dist = haversine_distance(shelter["latitude"], shelter["longitude"], existing["latitude"], existing["longitude"])
            if dist < threshold_m:
                is_dup = True
                break
        if not is_dup:
            result.append(shelter)
    return result


def merge_shelters_and_pois(osm_shelters: list[dict[str, Any]], pois: list[dict[str, Any]]) -> list[dict[str, Any]]:
    combined = list(pois) + list(osm_shelters)
    return deduplicate_shelters(combined)
