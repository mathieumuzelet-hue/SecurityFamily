"""DataUpdateCoordinator for Shelter Finder."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Coroutine
from datetime import timedelta
from enum import StrEnum
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .cache import ShelterCache
from .const import ADAPTIVE_RADIUS_MIN_RESULTS, MAX_OPEN_SPACES
from .overpass import OverpassClient, describe_error
from .routing import haversine_distance
from .shelter_logic import compute_adaptive_radii, merge_shelters_and_pois

_LOGGER = logging.getLogger(__name__)

UPDATE_INTERVAL = timedelta(hours=24)
# After a failure; the last delay is repeated. The public servers are shared
# and often overloaded, and each try may call three of them.
RETRY_DELAYS = [timedelta(minutes=minutes) for minutes in (5, 15, 30, 60)]


class ListStatus(StrEnum):
    """What is known about the list of shelters."""

    SEARCHING = "searching"  # no list yet, first download not over
    MISSING = "missing"  # no list, the download failed
    OUTDATED = "outdated"  # a list to replace: too old, or without someone
    UP_TO_DATE = "up_to_date"


class ShelterUpdateCoordinator(DataUpdateCoordinator[list[dict[str, Any]]]):
    """Coordinator that fetches shelter data from Overpass and merges with POIs."""

    def __init__(
        self,
        hass: HomeAssistant,
        cache: ShelterCache,
        overpass_client: OverpassClient,
        persons: list[str],
        search_radius: int,
        adaptive_radius: bool = True,
        adaptive_radius_max: int = 15000,
    ) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name="shelter_finder",
            update_interval=UPDATE_INTERVAL,
        )
        self.cache = cache
        self.overpass_client = overpass_client
        self.persons = persons
        self.search_radius = search_radius
        self.adaptive_radius = adaptive_radius
        self.adaptive_radius_max = adaptive_radius_max

        self.list_status = ListStatus.SEARCHING
        self._failures = 0
        # Download even if the cache is still valid; kept until it succeeds.
        self._force = False
        self._lock = asyncio.Lock()
        # People without a position at the last update.
        self._unlocated: set[str] = set()
        # People the list was downloaded around.
        self._covered: set[str] = set()
        self._cover_task: asyncio.Task[None] | None = None

    @property
    def has_list(self) -> bool:
        """False when the absence of shelters means nothing."""
        return self.list_status not in (ListStatus.SEARCHING, ListStatus.MISSING)

    async def async_load_saved(self) -> None:
        """Use the saved list at once, however old. No network."""
        saved, valid = await self._read_list()
        if saved is not None:
            self.list_status = self._status_of_list() if valid else ListStatus.OUTDATED
        self.data = await self._with_pois(saved or [])

    async def _read_list(self) -> tuple[list[dict[str, Any]] | None, bool]:
        """Return the saved list and whether it is recent."""
        def _read() -> tuple[list[dict[str, Any]] | None, set[str], bool]:
            return self.cache.load_stale(), self.cache.load_covered(), self.cache.is_valid()

        saved, self._covered, valid = await self.hass.async_add_executor_job(_read)
        return saved, valid

    def _uncovered(self) -> set[str]:
        """Return the located people the list was not downloaded around."""
        return {
            p for p in self.persons
            if p not in self._covered and self._position(p) is not None
        }

    def _status_of_list(self) -> ListStatus:
        return ListStatus.OUTDATED if self._uncovered() else ListStatus.UP_TO_DATE

    @callback
    def async_start(self, entry: ConfigEntry) -> None:
        """Update the list in the background, until the entry is unloaded.

        Not before Home Assistant has started: the position of the people is
        only known then.
        """
        def _run(coro: Coroutine[Any, Any, None]) -> asyncio.Task[None]:
            return entry.async_create_background_task(
                self.hass, coro, "shelter_finder shelter list",
            )

        @callback
        def _person_changed(event: Event) -> None:
            person_id = event.data["entity_id"]
            if self._position(person_id) is None:
                return
            if person_id in self._unlocated:
                self._unlocated.discard(person_id)
                # Same list (or no server), but a new distance to compute.
                self.data = list(self.data)
                self.async_update_listeners()
            if person_id not in self._covered and (
                self._cover_task is None or self._cover_task.done()
            ):
                self._cover_task = _run(self._async_cover())

        @callback
        def _start(_hass: HomeAssistant) -> None:
            entry.async_on_unload(
                async_track_state_change_event(self.hass, self.persons, _person_changed)
            )
            _run(self.async_refresh())

        entry.async_on_unload(async_at_started(self.hass, _start))

    async def _async_cover(self) -> None:
        """Update the list for people who were just located.

        After a failure, they wait for the next try like everybody else.
        """
        for _ in self.persons:  # one more may be located during each download
            async with self._lock:
                pass  # the update already running may be enough
            if self._failures or not self._uncovered():
                return
            await self.async_refresh()

    async def _async_update_data(self) -> list[dict[str, Any]]:
        """Return the shelters, downloaded if needed, and the user's places.

        A failed download is not an error here: the alerts do without the list.
        `list_status` tells about it, and the next try comes sooner.
        """
        async with self._lock:
            self._unlocated = {p for p in self.persons if self._position(p) is None}
            saved, valid = await self._read_list()
            if saved is None or not valid or self._force or self._uncovered():
                if saved is not None and self.list_status != ListStatus.OUTDATED:
                    self.list_status = ListStatus.OUTDATED
                    self.async_update_listeners()
                try:
                    saved = await self._fetch_from_overpass()
                except Exception as err:  # noqa: BLE001 - whatever the server sent
                    delay = RETRY_DELAYS[min(self._failures, len(RETRY_DELAYS) - 1)]
                    self._failures += 1
                    self.update_interval = delay
                    self.list_status = (
                        ListStatus.MISSING if saved is None else ListStatus.OUTDATED
                    )
                    _LOGGER.warning(
                        "Shelter list not updated (%s), %s; next try in %d min",
                        describe_error(err),
                        "no list yet" if saved is None else "keeping the previous one",
                        delay.total_seconds() / 60,
                    )
                    return await self._with_pois(saved or [])
                self._force = False
            self._failures = 0
            self.update_interval = UPDATE_INTERVAL
            self.list_status = self._status_of_list()
            return await self._with_pois(saved)

    async def _with_pois(self, shelters: list[dict[str, Any]]) -> list[dict[str, Any]]:
        pois = await self.hass.async_add_executor_job(self.cache.load_pois)
        return merge_shelters_and_pois(shelters, pois)

    def _position(self, person_id: str) -> tuple[float, float] | None:
        state = self.hass.states.get(person_id)
        if state is None:
            return None
        lat, lon = state.attributes.get("latitude"), state.attributes.get("longitude")
        return None if lat is None or lon is None else (float(lat), float(lon))

    def _collect_person_positions(self) -> list[tuple[str, float, float]]:
        """Return (person_id, lat, lon) for each person that has a known location."""
        positions: list[tuple[str, float, float]] = []
        for person_id in self.persons:
            position = self._position(person_id)
            if position is None:
                _LOGGER.debug("Person %s has no location, skipping", person_id)
                continue
            positions.append((person_id, *position))
        return positions

    async def _fetch_around(
        self, lat: float, lon: float,
    ) -> list[dict[str, Any]]:
        """Run an Overpass query at (lat, lon) with adaptive widening.

        A park or a pitch is no roof: they do not count as results, and only
        the nearest ones are kept.
        """
        found: dict[Any, dict[str, Any]] = {}

        async def _search(radius: int) -> int:
            """Add what is within the radius, return the number of roofs."""
            for shelter in await self.overpass_client.fetch_shelters(lat, lon, radius):
                found.setdefault(self._dedup_key(shelter), shelter)
            return sum(s.get("shelter_type") != "open_space" for s in found.values())

        count = await _search(self.search_radius)
        if self.adaptive_radius:
            radii = compute_adaptive_radii(
                self.search_radius, self.adaptive_radius_max, count,
            )
            for radius in radii:
                if await _search(radius) >= ADAPTIVE_RADIUS_MIN_RESULTS:
                    break

        open_spaces = sorted(
            (s for s in found.values() if s.get("shelter_type") == "open_space"),
            key=lambda s: haversine_distance(lat, lon, s["latitude"], s["longitude"]),
        )
        roofs = [s for s in found.values() if s.get("shelter_type") != "open_space"]
        return roofs + open_spaces[:MAX_OPEN_SPACES]

    @staticmethod
    def _dedup_key(shelter: dict[str, Any]) -> Any:
        """Stable key to dedupe shelters across per-person queries."""
        osm_id = shelter.get("id") or shelter.get("osm_id")
        if osm_id:
            return ("id", osm_id)
        lat = shelter.get("latitude")
        lon = shelter.get("longitude")
        return ("coord", round(float(lat), 5), round(float(lon), 5))

    async def _fetch_from_overpass(self) -> list[dict[str, Any]]:
        """Fetch shelters around each person's current location with adaptive radius.

        Runs one Overpass query per person that has a known position, merges
        and deduplicates results. Falls back to ``zone.home`` only if no
        person has a location. Raises if any of the queries fails.
        """
        positions = self._collect_person_positions()
        covered = {person_id for person_id, _, _ in positions}

        if not positions:
            home = self.hass.states.get("zone.home")
            if home is None:
                raise UpdateFailed(
                    "No person has a known location and zone.home is missing",
                )
            home_lat = home.attributes.get("latitude")
            home_lon = home.attributes.get("longitude")
            if home_lat is None or home_lon is None:
                raise UpdateFailed(
                    "No person has a known location and zone.home has no coordinates",
                )
            _LOGGER.debug(
                "No person location available, falling back to zone.home",
            )
            positions = [("zone.home", float(home_lat), float(home_lon))]

        merged: dict[Any, dict[str, Any]] = {}
        for person_id, lat, lon in positions:
            per_person = await self._fetch_around(lat, lon)
            _LOGGER.debug(
                "Overpass returned %d shelters around %s", len(per_person), person_id,
            )
            for shelter in per_person:
                merged.setdefault(self._dedup_key(shelter), shelter)

        shelters = list(merged.values())
        self._covered = covered
        try:
            await self.hass.async_add_executor_job(self.cache.save, shelters, covered)
        except OSError as err:
            _LOGGER.warning("Shelter list used but not saved: %s", err)
        return shelters

    async def async_force_refresh(self) -> None:
        """Download the list again, even if the saved one is recent."""
        self._force = True
        await self.async_refresh()
