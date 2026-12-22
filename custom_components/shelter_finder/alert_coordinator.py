"""Alert coordinator for Shelter Finder."""

from __future__ import annotations

import asyncio
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from .const import (
    DEFAULT_ADAPTIVE_RADIUS_MAX,
    MIN_SUITABLE_RATING,
    SHELTER_DISTANCE_CUTOFF_FALLBACK_M,
    SHELTER_DISTANCE_CUTOFF_MIN_CANDIDATES,
    SHELTER_DISTANCE_CUTOFF_MULTIPLIER,
    SHELTER_DISTANCE_CUTOFF_WIDEN,
    THREAT_TYPES,
)
from .routing import MAX_DESTINATIONS, RouteResult, RoutingService, haversine_distance
from .shelter_logic import rank_shelters, rate_type

_LOGGER = logging.getLogger(__name__)

# Beyond this, an alert uses straight-line distances. Less than
# SHELTER_LOOKUP_TIMEOUT_S, which covers the whole search.
ROUTING_TIMEOUT_S = 2.5


@dataclass(frozen=True, eq=False)
class FoundPlace:
    """The place a person was told about, and what it was chosen from."""

    place: dict[str, Any]
    position: tuple[float, float] | None
    shelters: list[dict[str, Any]] | None


class AlertCoordinator:
    def __init__(
        self,
        hass: Any,
        shelter_coordinator: Any,
        persons: list[str],
        travel_mode: str = "walking",
        re_notification_interval: int = 5,
        max_re_notifications: int = 3,
        routing_service: "RoutingService | None" = None,
        enabled_threats: list[str] | None = None,
    ) -> None:
        self.hass = hass
        self.shelter_coordinator = shelter_coordinator
        self.persons = persons
        self.travel_mode = travel_mode
        self.re_notification_interval = re_notification_interval
        self.max_re_notifications = max_re_notifications
        self.routing_service = routing_service
        # None left means all of them.
        self._enabled_threats = [
            t for t in THREAT_TYPES if t in (enabled_threats or [])
        ] or list(THREAT_TYPES)
        self._is_active = False
        self._alert_id: str | None = None
        self._threat_type: str | None = None
        self._triggered_by: str | None = None
        self._triggered_at: datetime | None = None
        self._persons_safe: list[str] = []
        self._notification_counts: dict[str, int] = {}
        self._is_drill: bool = False
        # The place last found for each person, for the active alert.
        self._places: dict[str, FoundPlace] = {}

    @property
    def is_active(self) -> bool:
        return self._is_active

    @property
    def alert_id(self) -> str | None:
        """Identify the active alert; every trigger starts a new one."""
        return self._alert_id

    @property
    def threat_type(self) -> str | None:
        return self._threat_type

    @property
    def enabled_threats(self) -> list[str]:
        """The threats chosen in the settings, or all of them."""
        return list(self._enabled_threats)

    @property
    def rated_threats(self) -> list[str]:
        """The threats that places are rated for now."""
        if self._is_active and self._threat_type is not None:
            return [self._threat_type]
        return self.enabled_threats

    @property
    def triggered_by(self) -> str | None:
        return self._triggered_by

    @property
    def triggered_at(self) -> datetime | None:
        return self._triggered_at

    @property
    def is_drill(self) -> bool:
        return self._is_drill

    @property
    def persons_safe(self) -> list[str]:
        return list(self._persons_safe)

    @property
    def all_safe(self) -> bool:
        if not self._is_active:
            return False
        return all(p in self._persons_safe for p in self.persons)

    def trigger(self, threat_type: str, triggered_by: str = "manual", drill: bool = False) -> None:
        if threat_type not in THREAT_TYPES:
            raise ValueError(f"Unknown threat type: {threat_type}")
        self._is_active = True
        self._alert_id = uuid.uuid4().hex
        self._threat_type = threat_type
        self._triggered_by = triggered_by
        self._triggered_at = datetime.now(timezone.utc)
        self._persons_safe = []
        self._notification_counts = {p: 0 for p in self.persons}
        self._is_drill = drill
        self._places = {}

    def cancel(self) -> None:
        self._is_active = False
        self._alert_id = None
        self._threat_type = None
        self._triggered_by = None
        self._triggered_at = None
        self._persons_safe = []
        self._notification_counts = {}
        self._is_drill = False
        self._places = {}

    def confirm_safe(self, person_entity_id: str) -> None:
        if not self._is_active:
            return
        if person_entity_id not in self._persons_safe:
            self._persons_safe.append(person_entity_id)

    def store_place(
        self,
        alert_id: str | None,
        person_entity_id: str,
        place: dict[str, Any] | None,
        position: tuple[float, float] | None,
        shelters: list[dict[str, Any]] | None,
    ) -> None:
        """Keep the place a person is told about in this alert.

        Not for an older alert, nor for someone safe: they are told nothing.
        """
        if (
            not self._is_active
            or alert_id != self._alert_id
            or person_entity_id in self._persons_safe
        ):
            return
        if place is None:
            self._places.pop(person_entity_id, None)
        else:
            self._places[person_entity_id] = FoundPlace(place, position, shelters)

    def found_place(self, person_entity_id: str) -> FoundPlace | None:
        """Return the place this person was last told about in the active alert."""
        return self._places.get(person_entity_id)

    def position_of(self, person_entity_id: str) -> tuple[float, float] | None:
        state = self.hass.states.get(person_entity_id)
        if state is None:
            return None
        lat = state.attributes.get("latitude")
        lon = state.attributes.get("longitude")
        return None if lat is None or lon is None else (lat, lon)

    async def get_best_shelter(
        self, person_entity_id: str, use_routing: bool = True,
    ) -> dict[str, Any] | None:
        """Return the recommended shelter during an alert, None without one."""
        if not self._is_active:
            return None
        return await self.get_recommended_shelter(person_entity_id, use_routing)

    async def get_recommended_shelter(
        self, person_entity_id: str, use_routing: bool = True,
    ) -> dict[str, Any] | None:
        """Return the best shelter for the threat, or the most versatile one.

        The alert may change during the search: it goes on with the threat it
        started with, and the caller must check.
        """
        in_alert, threats = self._is_active, self.rated_threats
        position = self.position_of(person_entity_id)
        if position is None:
            return None
        lat, lon = position
        shelters = self.shelter_coordinator.data or []
        if not shelters:
            return None

        # Ensure every shelter has an id (OSM ones usually do; synthesize otherwise)
        normalized = []
        for s in shelters:
            if "id" not in s:
                s = {**s, "id": f"{s.get('latitude')}_{s.get('longitude')}"}
            normalized.append(s)
        if in_alert:
            # Before anything else: nobody is sent to a dangerous place, even
            # if it is the only one.
            normalized = [
                s for s in normalized
                if rate_type(s.get("shelter_type", ""), threats) >= MIN_SUITABLE_RATING
            ]

        # --- v0.6.3 safety fix ---------------------------------------------
        # Strict per-person distance cutoff BEFORE ranking: the pool also holds
        # the shelters around the other persons, sometimes very far away.
        search_radius_m = getattr(
            self.shelter_coordinator, "search_radius", None
        ) or SHELTER_DISTANCE_CUTOFF_FALLBACK_M
        initial_cutoff_m = search_radius_m * SHELTER_DISTANCE_CUTOFF_MULTIPLIER
        widen_cutoff_m = search_radius_m * SHELTER_DISTANCE_CUTOFF_WIDEN

        def _within(cutoff_m: float) -> list[dict[str, Any]]:
            kept: list[dict[str, Any]] = []
            for s in normalized:
                slat = s.get("latitude")
                slon = s.get("longitude")
                if slat is None or slon is None:
                    continue
                if haversine_distance(lat, lon, slat, slon) <= cutoff_m:
                    kept.append(s)
            return kept

        filtered = _within(initial_cutoff_m)
        if len(filtered) < SHELTER_DISTANCE_CUTOFF_MIN_CANDIDATES:
            widened = _within(widen_cutoff_m)
            if len(widened) > len(filtered):
                _LOGGER.debug(
                    "shelter cutoff widened for %s: %d within %.0fm -> %d within %.0fm",
                    person_entity_id,
                    len(filtered),
                    initial_cutoff_m,
                    len(widened),
                    widen_cutoff_m,
                )
                filtered = widened
        if not filtered and not in_alert:
            # In the countryside: better a far place than nothing, but not one
            # further than any search goes, around someone else.
            filtered = _within(getattr(
                self.shelter_coordinator, "adaptive_radius_max", DEFAULT_ADAPTIVE_RADIUS_MAX,
            ))
        if not filtered:
            return None

        ranked = rank_shelters(filtered, threats, lat, lon, self.travel_mode)
        routes: dict[str, RouteResult] = {}
        if use_routing and self.routing_service is not None:
            # A real route is rarely faster than the straight line, so the best
            # shelters are among the first ones.
            # Approximate if OSRM is set to another travel mode than `travel_mode`.
            candidates = ranked[:MAX_DESTINATIONS]
            try:
                async with asyncio.timeout(ROUTING_TIMEOUT_S if in_alert else None):
                    routes = await self.routing_service.async_get_routes_batch(
                        lat, lon, candidates, urgent=in_alert,
                    )
            except TimeoutError:
                _LOGGER.warning("Routing is too slow, using straight-line distances")
            except Exception as err:  # noqa: BLE001 - a place matters more than a route
                # Not its text, which may hold a position.
                _LOGGER.warning(
                    "Routing failed (%s), using straight-line distances", type(err).__name__,
                )
        if routes:
            # Without those that cannot be reached.
            ranked = rank_shelters(
                [s for s in candidates if s["id"] in routes],
                threats, lat, lon, self.travel_mode, routes,
            )
        return ranked[0]

    def should_re_notify(self, person_entity_id: str) -> bool:
        if not self._is_active:
            return False
        if person_entity_id in self._persons_safe:
            return False
        # The first notification is not a reminder.
        count = self._notification_counts.get(person_entity_id, 0)
        return max(count, 1) <= self.max_re_notifications

    def record_notification(self, person_entity_id: str) -> None:
        """Count a notification: the first one, then each reminder."""
        self._notification_counts[person_entity_id] = self._notification_counts.get(person_entity_id, 0) + 1
