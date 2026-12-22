"""Overpass API client for fetching shelter data from OpenStreetMap."""

from __future__ import annotations

import logging
import re
from typing import Any

import aiohttp

from .const import DEFAULT_OSM_TAGS, DEFAULT_OVERPASS_URL, OSM_TAG_TO_SHELTER_TYPE, USER_AGENT

_LOGGER = logging.getLogger(__name__)


def build_overpass_query(lat: float, lon: float, radius: int, tags: list[str]) -> str:
    union_parts = []
    for tag in tags:
        key, _, value = tag.partition("=")
        if value == "*" or value == "":
            filter_str = f'["{key}"]'
        else:
            filter_str = f'["{key}"="{value}"]'
        around = f"(around:{radius},{lat},{lon})"
        union_parts.append(f"  node{filter_str}{around};")
        union_parts.append(f"  way{filter_str}{around};")
    union_body = "\n".join(union_parts)
    return f"[out:json][timeout:25];\n(\n{union_body}\n);\nout center;"


def _determine_shelter_type(tags: dict[str, str]) -> str:
    for osm_tag, shelter_type in OSM_TAG_TO_SHELTER_TYPE.items():
        key, _, value = osm_tag.partition("=")
        if key in tags and (value == "*" or tags[key] == value):
            return shelter_type
    return "shelter"


def _parse_element(element: dict[str, Any]) -> dict[str, Any] | None:
    tags = element.get("tags", {})
    element_type = element.get("type", "node")
    element_id = element.get("id", 0)
    if element_type == "node":
        lat = element.get("lat")
        lon = element.get("lon")
    elif element_type == "way" and "center" in element:
        lat = element["center"].get("lat")
        lon = element["center"].get("lon")
    else:
        return None
    if lat is None or lon is None:
        return None
    shelter_type = _determine_shelter_type(tags)
    name = tags.get("name", shelter_type)
    return {
        "osm_id": f"{element_type}/{element_id}",
        "name": name,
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
            parsed = _parse_element(element)
            if parsed is not None:
                shelters.append(parsed)
        return shelters
