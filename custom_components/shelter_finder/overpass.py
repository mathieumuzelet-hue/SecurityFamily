"""Overpass API client for fetching shelter data from OpenStreetMap."""

from __future__ import annotations

import logging
import re
from typing import Any

import aiohttp

from .const import (
    DEFAULT_OSM_TAGS,
    DEFAULT_OVERPASS_URL,
    MIN_OPEN_SPACE_M,
    SHELTER_LABELS_FR,
    USER_AGENT,
)
from .routing import haversine_distance

_LOGGER = logging.getLogger(__name__)


SHELTER_BUNKER_TYPES = (
    "personnel_shelter", "bomb_shelter", "civil_defence", "civil_defense",
)

# "disused:railway=station": what is written there no longer, or not yet, exists.
_NOT_IN_USE = re.compile(
    "(disused|abandoned|construction|proposed|demolished|razed|ruins)"
    ":(amenity|railway|station|building|military|leisure|parking)(:|$)"
)


def build_overpass_query(lat: float, lon: float, radius: int, tags: list[str]) -> str:
    union_parts = []
    for tag in tags:
        filters = ""
        for condition in tag.split("&"):
            key, _, value = condition.strip().partition("=")
            if not key:
                continue
            if value == "*" or value == "":
                filters += f'["{key}"]'
            else:
                filters += f'["{key}"="{value}"]'
        # Without any filter the query would return everything around.
        if filters:
            union_parts.append(f"  nwr{filters}(around:{radius},{lat},{lon});")
    # An empty answer would replace the saved list: this is a failure.
    if not union_parts:
        raise OverpassError("no usable OpenStreetMap tag in the options")
    union_body = "\n".join(union_parts)
    # "bb": the bounds give a position and a size to ways and relations.
    # "tags": their nodes and members are of no use and weigh a lot.
    return f"[out:json][timeout:25];\n(\n{union_body}\n);\nout tags bb;"


def _is_underground_station(tags: dict[str, str]) -> bool:
    location = tags.get("location")
    if location in ("overground", "elevated", "surface") or tags.get("bridge") == "yes":
        return False
    # "layer" is a stacking order, not a depth: below zero proves nothing.
    try:
        if int(tags.get("layer", "")) > 0:
            return False
    except ValueError:
        pass  # missing or unreadable
    return (
        tags.get("station") == "subway"
        or tags.get("subway") == "yes"
        or location == "underground"
        or tags.get("tunnel") == "yes"
    )


def _is_shelter_bunker(tags: dict[str, str]) -> bool:
    """Most bunkers of OpenStreetMap are war remains or military works."""
    if tags.get("historic") not in (None, "no"):
        return False
    bunker_type = tags.get("bunker_type")
    if bunker_type is None:
        return tags.get("military") != "bunker"
    return bunker_type in SHELTER_BUNKER_TYPES


def classify(tags: dict[str, str]) -> str | None:
    """Return the shelter type of an OSM element, None if it is not usable.

    When in doubt a place is refused: better none than a dangerous one.
    """
    access = tags.get("access")
    if access in ("private", "no"):
        return None
    if (
        any(tags.get(key) == "yes" for key in ("ruins", "abandoned", "disused"))
        or tags.get("historic") == "ruins"
        or tags.get("building") in ("ruins", "construction")
        or any(tags.get(key) == "yes" for key in ("construction", "proposed"))
        or any(_NOT_IN_USE.match(key) for key in tags)
    ):
        return None

    amenity = tags.get("amenity")
    building = tags.get("building")
    leisure = tags.get("leisure")

    # The order matters for places with several tags: the most solid first.
    if building == "bunker" or tags.get("military") == "bunker":
        return "bunker" if _is_shelter_bunker(tags) else None
    # "station=subway" alone is also found on closed stations and on stops.
    if tags.get("railway") == "station" and _is_underground_station(tags):
        return "subway"
    if (
        amenity == "parking"
        and tags.get("parking") == "underground"
        and access not in ("permit", "residents")
    ):
        return "underground_parking"
    if amenity == "hospital" or building == "hospital":
        return "hospital"
    if amenity == "school" or building == "school":
        return "school"
    if amenity == "police":
        return "police"
    if amenity == "place_of_worship":
        return "worship"
    if amenity == "townhall" or building == "civic":
        return "civic"
    if building == "government":
        return "government"
    if leisure == "sports_centre":
        return "sports"
    if amenity == "shelter" and tags.get("shelter_type") in ("basic_hut", "weather_shelter"):
        return "shelter"
    if leisure == "park":
        return "open_space"
    if (
        leisure == "pitch"
        and tags.get("indoor") != "yes"
        and tags.get("covered") != "yes"
        and building in (None, "no")
    ):
        return "open_space"
    return None


def _position(element: dict[str, Any]) -> tuple[float, float] | None:
    """A node has a position; ways and relations have bounds or a center."""
    point = element if element.get("type", "node") == "node" else element.get("center")
    if point is not None:
        lat, lon = point.get("lat"), point.get("lon")
        return None if lat is None or lon is None else (lat, lon)
    bounds = element.get("bounds")
    if not bounds:
        return None
    return (
        (bounds["minlat"] + bounds["maxlat"]) / 2,
        (bounds["minlon"] + bounds["maxlon"]) / 2,
    )


def _is_large_enough(bounds: dict[str, float] | None) -> bool:
    if not bounds:
        return False
    south, west = bounds["minlat"], bounds["minlon"]
    north, east = bounds["maxlat"], bounds["maxlon"]
    middle = (south + north) / 2
    return (
        haversine_distance(south, west, north, west) >= MIN_OPEN_SPACE_M
        and haversine_distance(middle, west, middle, east) >= MIN_OPEN_SPACE_M
    )


def _parse_element(element: dict[str, Any], custom_tags: bool = False) -> dict[str, Any] | None:
    """Return the shelter made of an OSM element, None to leave it out.

    With the user's own tags, what they asked for is all kept.
    """
    tags = element.get("tags", {})
    element_type = element.get("type", "node")
    element_id = element.get("id", 0)
    position = _position(element)
    if position is None:
        return None
    shelter_type = classify(tags)
    if custom_tags:
        shelter_type = shelter_type or "shelter"
    elif shelter_type is None or (
        shelter_type == "open_space" and not _is_large_enough(element.get("bounds"))
    ):
        return None
    lat, lon = position
    return {
        "osm_id": f"{element_type}/{element_id}",
        "name": tags.get("name", SHELTER_LABELS_FR[shelter_type]),
        "latitude": lat,
        "longitude": lon,
        "shelter_type": shelter_type,
        "source": "osm",
        "address": tags.get("addr:street", ""),
    }


FALLBACK_OVERPASS_URLS = [
    "https://overpass.kumi.systems/api/interpreter",
    "https://overpass-api.de/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
]


class OverpassError(Exception):
    """The server answered, but not with a usable result."""


def _extract_elements(data: Any) -> list[dict[str, Any]]:
    """Return the elements of an answer, or raise if it reports a failure.

    Overpass reports runtime errors (timeout, out of memory...) with HTTP 200,
    an empty or partial list and a `remark`: that is not "no shelters here".
    """
    if not isinstance(data, dict) or not isinstance(data.get("elements"), list):
        raise OverpassError("unexpected answer format")
    remark = str(data.get("remark") or "")
    if "error" in remark.lower():
        raise OverpassError(remark)
    return data["elements"]


def describe_error(err: Exception) -> str:
    """Describe a failure for the log, without the position of anyone.

    The text of an error may quote the request, so only ours is kept, less
    whatever looks like a coordinate.
    """
    if isinstance(err, aiohttp.ClientResponseError):
        return f"HTTP {err.status}"
    if isinstance(err, OverpassError):
        return re.sub(r"-?\d+\.\d{2,}", "...", str(err)[:200])
    return type(err).__name__


class OverpassClient:
    def __init__(self, session: aiohttp.ClientSession, url: str = DEFAULT_OVERPASS_URL, tags: list[str] | None = None) -> None:
        self._session = session
        self._url = url
        self._tags = tags or DEFAULT_OSM_TAGS
        self._custom_tags = bool(tags)

    async def fetch_shelters(self, lat: float, lon: float, radius: int) -> list[dict[str, Any]]:
        query = build_overpass_query(lat, lon, radius, self._tags)

        # Try primary URL first, then fallbacks
        urls = [self._url] + [u for u in FALLBACK_OVERPASS_URLS if u != self._url]
        last_error = None
        for url in urls:
            try:
                return await self._fetch_from_url(url, query)
            except Exception as err:
                _LOGGER.warning("Overpass %s failed: %s, trying next", url, describe_error(err))
                last_error = err
        raise last_error

    async def _fetch_from_url(self, url: str, query: str) -> list[dict[str, Any]]:
        async with self._session.post(
            url,
            data={"data": query},
            headers={"User-Agent": USER_AGENT},
            timeout=aiohttp.ClientTimeout(total=30),
        ) as resp:
            resp.raise_for_status()
            try:
                data = await resp.json(content_type=None)
            except ValueError as err:
                # Some servers send an HTML error page with HTTP 200.
                raise OverpassError("answer is not JSON") from err
        elements = _extract_elements(data)
        shelters = []
        for element in elements:
            parsed = _parse_element(element, self._custom_tags)
            if parsed is not None:
                shelters.append(parsed)
        return shelters
