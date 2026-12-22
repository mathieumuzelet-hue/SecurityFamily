"""Alert coordinator for Shelter Finder."""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import datetime, timezone
from typing import Any

from .const import (
    SHELTER_DISTANCE_CUTOFF_FALLBACK_M,
    SHELTER_DISTANCE_CUTOFF_MIN_CANDIDATES,
    SHELTER_DISTANCE_CUTOFF_MULTIPLIER,
    SHELTER_DISTANCE_CUTOFF_WIDEN,
    THREAT_TYPES,
)
from .routing import MAX_DESTINATIONS, RouteResult, RoutingService, calculate_eta_minutes, haversine_distance
from .shelter_logic import rank_shelters

_LOGGER = logging.getLogger(__name__)

# Beyond this, an alert uses straight-line distances. Less than
# SHELTER_LOOKUP_TIMEOUT_S, which covers the whole search.
ROUTING_TIMEOUT_S = 2.5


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
    ) -> None:
        self.hass = hass
        self.shelter_coordinator = shelter_coordinator
        self.persons = persons
        self.travel_mode = travel_mode
        self.re_notification_interval = re_notification_interval
        self.max_re_notifications = max_re_notifications
        self.routing_service = routing_service
        self._is_active = False
        self._alert_id: str | None = None
        self._threat_type: str | None = None
        self._triggered_by: str | None = None
        self._triggered_at: datetime | None = None
        self._persons_safe: list[str] = []
        self._notification_counts: dict[str, int] = {}
        self._is_drill: bool = False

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

    def cancel(self) -> None:
        self._is_active = False
        self._alert_id = None
        self._threat_type = None
        self._triggered_by = None
        self._triggered_at = None
        self._persons_safe = []
        self._notification_counts = {}
        self._is_drill = False

    def confirm_safe(self, person_entity_id: str) -> None:
        if not self._is_active:
            return
        if person_entity_id not in self._persons_safe:
            self._persons_safe.append(person_entity_id)

    async def get_best_shelter(
        self, person_entity_id: str, use_routing: bool = True,
    ) -> dict[str, Any] | None:
        if not self._is_active or self._threat_type is None:
            return None
        state = self.hass.states.get(person_entity_id)
        if state is None:
            return None
        lat = state.attributes.get("latitude")
        lon = state.attributes.get("longitude")
        if lat is None or lon is None:
            return None
        shelters = self.shelter_coordinator.data or []
        if not shelters:
            return None

        # Ensure every shelter has an id (OSM ones usually do; synthesize otherwise)
        normalized = []
        for s in shelters:
            if "id" not in s:
                s = {**s, "id": f"{s.get('latitude')}_{s.get('longitude')}"}
            normalized.append(s)

        # --- v0.6.3 safety fix ---------------------------------------------
        # Strict per-person distance cutoff BEFORE ranking. Without this,
        # a high type-score shelter 20+ km away (pulled into the pool by
        # another person's zone) can outrank a closer, slightly lower-type
        # one, because `rank_shelters` weights type 10x over distance.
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
        if not filtered:
            return None
        normalized = filtered

        ranked = rank_shelters(normalized, self._threat_type, lat, lon)
        routes: dict[str, RouteResult] = {}
        if use_routing and self.routing_service is not None:
            # A real route is longer than the straight line, so it can only
            # lower a score: the best shelters are among the first ones.
            candidates = ranked[:MAX_DESTINATIONS]
            try:
                async with asyncio.timeout(ROUTING_TIMEOUT_S):
                    routes = await self.routing_service.async_get_routes_batch(
                        lat, lon, candidates, urgent=True,
                    )
            except TimeoutError:
                _LOGGER.warning("Routing is too slow, using straight-line distances")
        if routes:
            # Without those that cannot be reached.
            ranked = rank_shelters(
                [s for s in candidates if s["id"] in routes], self._threat_type, lat, lon,
                extra_distances={sid: r.distance_m for sid, r in routes.items()},
            )
        best = dict(ranked[0])
        route = routes.get(best["id"])
        if route is not None:
            best["eta_minutes"] = round(route.eta_seconds / 60.0, 1)
        else:
            best["eta_minutes"] = calculate_eta_minutes(best["distance_m"], self.travel_mode)
        best["route_source"] = route.source if route is not None else "haversine"
        return best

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
