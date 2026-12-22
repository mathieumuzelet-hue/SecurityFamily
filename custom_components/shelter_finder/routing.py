"""Routing calculations for Shelter Finder."""

from __future__ import annotations

import asyncio
import logging
import math
import time
from collections import OrderedDict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urlsplit

import aiohttp

from .const import DEFAULT_OSRM_URL, OSRM_PUBLIC_URLS, TRAVEL_SPEEDS, USER_AGENT

_LOGGER = logging.getLogger(__name__)

# Shelters in one request. The usual limit of a server is 100 places.
MAX_DESTINATIONS = 50

# The public servers allow one request per second.
PUBLIC_INTERVAL_S = 1.1
DEFAULT_PAUSE_S = 60.0
MAX_PAUSE_S = 3600.0

# After a failure, straight lines are used for this long: the sensors of a
# person then agree, and do not each wait for a broken server.
FAILURE_TTL_S = 30.0

Point = tuple[float, float]


def haversine_distance(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    R = 6_371_000
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = math.sin(dphi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2) ** 2
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def calculate_eta_minutes(distance_m: float, travel_mode: str) -> float:
    if distance_m <= 0:
        return 0.0
    speed_ms = TRAVEL_SPEEDS.get(travel_mode, TRAVEL_SPEEDS["walking"])
    return round(distance_m / speed_ms / 60, 1)


def _server_key(url: str) -> tuple[str | None, str]:
    """Identify a server regardless of scheme, case and trailing slash."""
    try:
        parts = urlsplit(url.strip())
    except ValueError:  # malformed address typed by the user
        return None, url
    return parts.hostname, parts.path.rstrip("/")


def is_public_osrm_url(url: str) -> bool:
    """Return True if `url` is one of the public servers we pick ourselves."""
    return _server_key(url) in {_server_key(u) for u in OSRM_PUBLIC_URLS.values()}


def resolve_osrm_url(url: str, transport_mode: str) -> str:
    """Return the public server matching the transport mode.

    Any other address (self-hosted server) is returned unchanged.
    """
    if not is_public_osrm_url(url):
        return url
    return OSRM_PUBLIC_URLS.get(transport_mode, DEFAULT_OSRM_URL)


@dataclass
class RouteResult:
    distance_m: float
    eta_seconds: float
    source: str  # "osrm" or "haversine"


# Real routes by destination. Without the unreachable ones, and empty if the
# server gave nothing usable.
Routes = dict[Point, RouteResult]


class _RoutingError(Exception):
    """No usable answer. The text never holds a position: it is logged."""


class _NoTableError(_RoutingError):
    """The server does not seem to offer the `table` service."""


class _Paused(_RoutingError):
    """A public server asked us to wait."""


@dataclass(eq=False)
class _Job:
    """One search, shared by everyone who asks for the same."""

    urgent: bool
    task: asyncio.Task[Routes] | None = None


class _PublicGate:
    """Spaces the requests to a public server, alerts first."""

    def __init__(self) -> None:
        self._next_at = 0.0
        self._paused_until = 0.0
        self._waiting: set[_Job] = set()

    async def wait_turn(self, job: _Job) -> None:
        self._waiting.add(job)
        try:
            while True:
                now = time.monotonic()
                if now < self._paused_until:
                    raise _Paused
                if now >= self._next_at and (
                    job.urgent or not any(other.urgent for other in self._waiting)
                ):
                    self._next_at = now + PUBLIC_INTERVAL_S
                    return
                await asyncio.sleep(max(self._next_at - now, 0.01))
        finally:
            self._waiting.discard(job)

    def pause(self, seconds: float) -> None:
        self._paused_until = time.monotonic() + seconds


# By host name. Not in the service: it is created again when an option changes.
_PUBLIC_GATES: dict[str, _PublicGate] = {}


def _public_gate(url: str) -> _PublicGate | None:
    host = _server_key(url)[0]
    if host is None or host not in {_server_key(u)[0] for u in OSRM_PUBLIC_URLS.values()}:
        return None
    return _PUBLIC_GATES.setdefault(host, _PublicGate())


def _pause_seconds(retry_after: str | None) -> float:
    """Read a Retry-After header: seconds or a date."""
    value = (retry_after or "").strip()
    try:
        if value.isdecimal():
            seconds = float(value)
        else:
            date = parsedate_to_datetime(value)
            seconds = (date - datetime.now(timezone.utc)).total_seconds()
    except (TypeError, ValueError):
        return DEFAULT_PAUSE_S
    return min(max(seconds, 1.0), MAX_PAUSE_S)


class RoutingService:
    """Real routes from an OSRM server, else straight lines.

    The answers never mix both: a straight line is always shorter, and would
    unduly favour the shelters the server said nothing about.
    """

    def __init__(
        self,
        session: Any,
        enabled: bool = False,
        url: str = DEFAULT_OSRM_URL,
        transport_mode: str = "foot",
        timeout_s: float = 5.0,
        cache_ttl_s: float = 300.0,
        cache_max: int = 100,
        warn_throttle_s: float = 600.0,
    ) -> None:
        self.session = session
        self.enabled = enabled
        self.url = url.rstrip("/")
        self.transport_mode = transport_mode
        self.timeout_s = timeout_s
        self.cache_ttl_s = cache_ttl_s
        self.cache_max = cache_max
        self.warn_throttle_s = warn_throttle_s
        self._last_warn_at: float | None = None
        self._jobs: dict[tuple, _Job] = {}

    def close(self) -> None:
        """Stop the requests, when the integration is unloaded."""
        for job in list(self._jobs.values()):
            if job.task is not None:
                job.task.cancel()

    async def async_get_routes_batch(
        self,
        person_lat: float,
        person_lon: float,
        candidates: list[dict[str, Any]],
        urgent: bool = False,
    ) -> dict[str, RouteResult]:
        """Return {candidate_id: RouteResult}, all from the same source.

        Give at most MAX_DESTINATIONS candidates, the others are ignored; each
        needs an `id`. The unreachable ones are left out, unless they all are.
        """
        person = (person_lat, person_lon)
        places = {c["id"]: (c["latitude"], c["longitude"]) for c in candidates[:MAX_DESTINATIONS]}
        routes = await self._shared_routes(person, places.values(), urgent) if places else {}
        if routes:
            return {
                cid: routes[key] for cid, place in places.items()
                if (key := self._point_key(place)) in routes
            }
        return {cid: self._haversine_result(*person, *place) for cid, place in places.items()}

    async def _shared_routes(
        self, person: Point, places: Iterable[Point], urgent: bool,
    ) -> Routes:
        if not self.enabled or self.session is None:
            return {}
        destinations = {self._point_key(place): place for place in places}
        key = (self._point_key(person), frozenset(destinations))
        cached = self._cache_get(key, now=time.monotonic())
        if cached is not None:
            return cached
        job = self._jobs.get(key)
        if job is None:
            job = self._jobs[key] = _Job(urgent)
            job.task = asyncio.create_task(self._run(job, key, person, destinations))
        job.urgent = job.urgent or urgent
        # An alert may stop waiting; the answer is still useful to the others.
        await asyncio.wait([job.task])
        return {} if job.task.cancelled() else job.task.result()

    async def _run(
        self, job: _Job, key: tuple, person: Point, destinations: dict[Point, Point],
    ) -> Routes:
        try:
            ttl = self.cache_ttl_s
            try:
                routes = await self._fetch(job, person, destinations)
            except Exception as err:  # noqa: BLE001 - whatever the server sent
                self._maybe_log_warning(err)
                routes, ttl = {}, min(FAILURE_TTL_S, ttl)
            now = time.monotonic()
            self._cache_put(key, routes, now=now - self.cache_ttl_s + ttl)
            return routes
        finally:
            self._jobs.pop(key, None)

    async def _fetch(
        self, job: _Job, person: Point, destinations: dict[Point, Point],
    ) -> Routes:
        gate = _public_gate(self.url)
        if gate is not None:
            await gate.wait_turn(job)
            return await self._fetch_table(person, destinations, gate)
        try:
            return await self._fetch_table(person, destinations, None)
        except _NoTableError:
            # One request per shelter: only for the user's own server.
            keys = list(destinations)
            found = await asyncio.gather(
                *(self._fetch_route(person, destinations[k]) for k in keys),
                return_exceptions=True,
            )
            for result in found:
                if isinstance(result, BaseException):
                    raise result  # some routes and not others: unusable
            return {k: route for k, route in zip(keys, found) if route is not None}

    async def _fetch_table(
        self, person: Point, destinations: dict[Point, Point], gate: _PublicGate | None,
    ) -> Routes:
        """Ask for every shelter at once."""
        status, data = await self._get_json(
            "table", [person, *destinations.values()],
            "sources=0&annotations=duration,distance", gate,
        )
        if status != 200:
            raise _NoTableError(f"HTTP {status}")
        if data.get("code") != "Ok" or not data.get("distances") or not data.get("durations"):
            raise _NoTableError("no distances in the answer")
        # The person comes first, then the shelters.
        distances, durations = data["distances"][0][1:], data["durations"][0][1:]
        if not len(distances) == len(durations) == len(destinations):
            raise _RoutingError("incomplete answer")
        return {
            key: RouteResult(float(distance), float(duration), "osrm")
            for key, distance, duration in zip(destinations, distances, durations)
            if distance is not None and duration is not None
        }

    async def _fetch_route(self, person: Point, place: Point) -> RouteResult | None:
        """Ask for one shelter; None if it cannot be reached."""
        status, data = await self._get_json("route", [person, place], "overview=false", None)
        if data.get("code") in ("NoRoute", "NoSegment"):
            return None
        if status != 200:
            raise _RoutingError(f"HTTP {status}")
        route = data["routes"][0]
        return RouteResult(float(route["distance"]), float(route["duration"]), "osrm")

    async def _get_json(
        self, service: str, places: list[Point], options: str, gate: _PublicGate | None,
    ) -> tuple[int, dict[str, Any]]:
        """Return the status and the answer, empty if it is a refusal in plain text."""
        points = ";".join(f"{round(lon, 6)},{round(lat, 6)}" for lat, lon in places)
        async with self.session.get(
            f"{self.url}/{service}/v1/{self.transport_mode}/{points}?{options}",
            timeout=aiohttp.ClientTimeout(total=self.timeout_s),
            headers={"User-Agent": USER_AGENT},
        ) as resp:
            if resp.status in (429, 503) and gate is not None:
                gate.pause(_pause_seconds(resp.headers.get("Retry-After")))
            if resp.status == 429 or (resp.status >= 500 and resp.status != 501):
                raise _RoutingError(f"HTTP {resp.status}")
            try:
                data = await resp.json(content_type=None)
            except ValueError:
                if resp.status == 200:
                    raise
                data = None
        if not isinstance(data, dict):
            if resp.status == 200:
                raise _RoutingError("unexpected answer")
            data = {}
        return resp.status, data

    def _should_log_warning(self, now: float) -> bool:
        if self._last_warn_at is None or now - self._last_warn_at >= self.warn_throttle_s:
            self._last_warn_at = now
            return True
        return False

    def _maybe_log_warning(self, err: Exception) -> None:
        if isinstance(err, _Paused):
            return  # its cause was already logged
        if self._should_log_warning(time.monotonic()):
            # Never the text of other errors: it often holds the address of the
            # request, so where the person is.
            _LOGGER.warning(
                "No real routes (%s), using straight-line distances",
                err if isinstance(err, _RoutingError) else type(err).__name__,
            )

    def _haversine_result(
        self, lat1: float, lon1: float, lat2: float, lon2: float,
    ) -> RouteResult:
        distance = haversine_distance(lat1, lon1, lat2, lon2)
        mode_key = "driving" if self.transport_mode == "driving" else "walking"
        speed = TRAVEL_SPEEDS.get(mode_key, TRAVEL_SPEEDS["walking"])
        return RouteResult(distance_m=distance, eta_seconds=distance / speed, source="haversine")

    # --- cache internals ---

    def _cache(self) -> "OrderedDict[tuple, tuple[float, Any]]":
        if not hasattr(self, "_cache_store"):
            self._cache_store: OrderedDict[tuple, tuple[float, Any]] = OrderedDict()
        return self._cache_store

    @staticmethod
    def _point_key(place: Point) -> Point:
        """About ten metres: a phone that does not move needs no new request."""
        return (round(place[0], 4), round(place[1], 4))

    def _cache_get(self, key: tuple, now: float) -> Any:
        cache = self._cache()
        entry = cache.get(key)
        if entry is None:
            return None
        inserted_at, result = entry
        if now - inserted_at > self.cache_ttl_s:
            cache.pop(key, None)
            return None
        cache.move_to_end(key)
        return result

    def _cache_put(self, key: tuple, result: Any, now: float) -> None:
        cache = self._cache()
        cache[key] = (now, result)
        cache.move_to_end(key)
        while len(cache) > self.cache_max:
            cache.popitem(last=False)
