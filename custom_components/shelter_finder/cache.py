"""Local file cache for shelter data."""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from .const import SHELTER_LABELS_FR

_LOGGER = logging.getLogger(__name__)

CACHE_FILENAME = "shelter_finder_cache.json"
POI_FILENAME = "shelter_finder_pois.json"

# Version 1 was a bare list, with stations, shelters and bunkers of any kind,
# war ruins included. A place without a name was called by its type.
CACHE_VERSION = 2
UNCHECKABLE_V1_TYPES = ("subway", "shelter", "bunker")


class ShelterCache:
    """File-based JSON cache with TTL for shelter data.

    All public methods perform blocking I/O — callers MUST wrap them
    with ``await asyncio.to_thread(...)`` when running inside the event loop.
    """

    def __init__(self, storage_dir: Path, ttl_hours: int = 24) -> None:
        self._storage_dir = storage_dir
        self._ttl_seconds = ttl_hours * 3600
        self._cache_file = storage_dir / CACHE_FILENAME
        self._poi_file = storage_dir / POI_FILENAME

    def is_valid(self) -> bool:
        """Check if the cache is fresh and of this version (blocking I/O)."""
        if not self._cache_file.exists():
            return False
        age = time.time() - self._cache_file.stat().st_mtime
        if age >= self._ttl_seconds:
            return False
        try:
            data = json.loads(self._cache_file.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            return True  # load_stale reports it, and it is downloaded again
        return not isinstance(data, list)  # an old file is replaced at once

    def save(self, shelters: list[dict[str, Any]], persons: Iterable[str] = ()) -> None:
        """Save the list, and the people it was downloaded around."""
        self._storage_dir.mkdir(parents=True, exist_ok=True)
        content = {
            "version": CACHE_VERSION, "shelters": shelters, "persons": sorted(persons),
        }
        self._cache_file.write_text(json.dumps(content, ensure_ascii=False), encoding="utf-8")

    def load(self) -> list[dict[str, Any]]:
        if not self.is_valid():
            return []
        return self.load_stale() or []

    def load_stale(self) -> list[dict[str, Any]] | None:
        """Load cache data regardless of TTL, None if there is none."""
        if not self._cache_file.exists():
            return None
        try:
            data = json.loads(self._cache_file.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            _LOGGER.warning("Cache file unreadable, ignoring it")
            return None
        if isinstance(data, list):
            kept = [
                {**s, "name": SHELTER_LABELS_FR[s["name"]]}
                if s.get("name") in SHELTER_LABELS_FR and s["name"] == s.get("shelter_type")
                else s
                for s in data
                if isinstance(s, dict) and s.get("shelter_type") not in UNCHECKABLE_V1_TYPES
            ]
            # Nothing left says nothing about the places around: no list yet.
            return None if data and not kept else kept
        if not isinstance(data, dict) or data.get("version") != CACHE_VERSION:
            return None
        shelters = data.get("shelters")
        return shelters if isinstance(shelters, list) else None

    def load_covered(self) -> set[str]:
        """Return the people the list was downloaded around, if it says so.

        Version 0.7.0 did not: its list is used, but covers nobody.
        """
        try:
            data = json.loads(self._cache_file.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            return set()
        if not isinstance(data, dict) or data.get("version") != CACHE_VERSION:
            return set()
        persons = data.get("persons")
        if not isinstance(persons, list) or not all(isinstance(p, str) for p in persons):
            return set()
        return set(persons)

    def save_pois(self, pois: list[dict[str, Any]]) -> None:
        self._storage_dir.mkdir(parents=True, exist_ok=True)
        self._poi_file.write_text(json.dumps(pois, ensure_ascii=False), encoding="utf-8")

    def load_pois(self) -> list[dict[str, Any]]:
        if not self._poi_file.exists():
            return []
        try:
            data = json.loads(self._poi_file.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except (json.JSONDecodeError, OSError):
            _LOGGER.warning("POI file corrupted, returning empty")
            return []
