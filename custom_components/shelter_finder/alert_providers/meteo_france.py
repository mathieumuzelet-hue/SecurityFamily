"""Meteo-France vigilance, official API (free key required)."""

from __future__ import annotations

import base64
import json
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

import aiohttp

from ..const import SEVERITY_RANK, USER_AGENT
from ..department import DepartmentResolver
from .base import (
    AlertProvider,
    ApiKeyMissingError,
    ApiKeyRejectedError,
    GouvAlert,
    ProviderError,
    parse_iso8601,
)

METEO_FRANCE_URL = (
    "https://public-api.meteofrance.fr/public/DPVigilance/v1/cartevigilance/encours"
)
HTTP_TIMEOUT_SECONDS = 10
# The user is waiting in front of the options form.
KEY_CHECK_TIMEOUT_SECONDS = 5

# The map weighs ~200 KB and changes a few times a day. The margin keeps a
# 5-minute polling from skipping every other download because of timer jitter.
MIN_FETCH_INTERVAL = timedelta(minutes=5)
FETCH_MARGIN = timedelta(seconds=2)

# phenomenon_id -> (French name, threat type).
#
# Snow/ice and heat wave are mapped to "storm": same response (stay inside)
# and closest shelter scoring. Not supported: 7 (extreme cold), 8 (avalanches)
# and 9 (coastal flooding). No public feed exposes "attack" and
# "armed_conflict", which stay manual / webhook / button only.
PHENOMENA: dict[str, tuple[str, str]] = {
    "1": ("vent", "storm"),
    "2": ("pluie-inondation", "flood"),
    "3": ("orages", "storm"),
    "4": ("crues", "flood"),
    "5": ("neige-verglas", "storm"),
    "6": ("canicule", "storm"),
}

# color_id -> (French name, severity). 1 is green: nothing to report.
COLORS: dict[int, tuple[str, str]] = {
    2: ("jaune", "minor"),
    3: ("orange", "severe"),
    4: ("rouge", "extreme"),
}


def normalize_api_key(value: str | None) -> str:
    """Remove the spaces and line breaks picked up when pasting the long key."""
    return "".join((value or "").split())


def key_expiry(api_key: str) -> datetime | None:
    """Read the `exp` date of the key, a JWT. None if it is anything else.

    The key is not checked here: only the API can tell whether it is valid.
    """
    try:
        body = api_key.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        return datetime.fromtimestamp(claims["exp"], timezone.utc)
    except (LookupError, TypeError, ValueError, OverflowError, OSError):
        return None


def _time(value: Any) -> datetime:
    parsed = parse_iso8601(value)
    if parsed is None:
        raise ValueError("invalid date")
    return parsed


def _slots(item: dict[str, Any], period: dict[str, Any]) -> list[tuple[datetime, datetime, int]]:
    """Return the (begin, end, color) slots of a phenomenon.

    Floods have no slots: their color holds for the whole period.
    """
    slots = item.get("timelaps_items") or [{
        "begin_time": period["begin_validity_time"],
        "end_time": period["end_validity_time"],
        "color_id": item["phenomenon_max_color_id"],
    }]
    return [(_time(s["begin_time"]), _time(s["end_time"]), int(s["color_id"])) for s in slots]


def _alerts_in_force(payload: Any, department: str, now: datetime) -> list[GouvAlert]:
    """Return the alerts of a department whose time slot includes `now`."""
    # "J1" is tomorrow's map, but becomes the current one at midnight when no
    # newer map was published: only the dates matter.
    periods = [
        p for p in payload["product"]["periods"]
        if _time(p["begin_validity_time"]) <= now < _time(p["end_validity_time"])
    ]
    if not periods:
        raise ProviderError("the vigilance map is out of date")

    alerts: dict[str, GouvAlert] = {}
    for period in periods:
        domains = [
            d for d in period["timelaps"]["domain_ids"] if str(d["domain_id"]) == department
        ]
        if not domains:
            raise ProviderError(f"department {department} is not on the vigilance map")
        for item in (i for d in domains for i in d["phenomenon_items"]):
            phenomenon_id = str(item["phenomenon_id"])
            if phenomenon_id not in PHENOMENA:
                continue
            name, threat = PHENOMENA[phenomenon_id]
            for begin, end, color_id in _slots(item, period):
                if not begin <= now < end or color_id not in COLORS:
                    continue
                color, severity = COLORS[color_id]
                key = f"meteo_france:{department}:{phenomenon_id}"
                known = alerts.get(key)
                if known and SEVERITY_RANK[known.severity] >= SEVERITY_RANK[severity]:
                    continue
                alerts[key] = GouvAlert(
                    # No start time: it changes with every published map.
                    alert_id=f"{key}:{color_id}",
                    event_key=key,
                    threat_type=threat,
                    severity=severity,
                    title=f"Vigilance {color} {name} ({department})",
                    message=(
                        f"Vigilance Meteo-France {color} pour {name} "
                        f"sur le departement {department}"
                    ),
                    source="meteo_france",
                    starts_at=begin,
                    expires_at=end,
                )
    return list(alerts.values())


async def _async_download_map(session: Any, api_key: str, timeout: float) -> Any:
    """Download the vigilance map. Raises ProviderError without a usable answer.

    Only exception types and HTTP codes are reported: aiohttp errors may carry
    the request headers, hence the key.
    """
    try:
        async with session.get(
            METEO_FRANCE_URL,
            headers={"apikey": api_key, "User-Agent": USER_AGENT},
            timeout=aiohttp.ClientTimeout(total=timeout),
        ) as resp:
            if resp.status in (401, 403):
                raise ApiKeyRejectedError("Meteo-France refused the API key")
            if resp.status != 200:
                raise ProviderError(f"Meteo-France: HTTP {resp.status}")
            return await resp.json(content_type=None)
    except (aiohttp.ClientError, TimeoutError, OSError, ValueError) as err:
        raise ProviderError(f"Meteo-France: {type(err).__name__}") from None


async def async_check_api_key(session: Any, api_key: str) -> None:
    """Try the key with a real call.

    Raises ApiKeyRejectedError if it is refused, any other ProviderError if the
    service gave no usable answer: the key may then be good or not.
    """
    await _async_download_map(session, api_key, KEY_CHECK_TIMEOUT_SECONDS)


class MeteoFranceProvider(AlertProvider):
    """Vigilance map of the official Meteo-France API."""

    source_name = "meteo_france"

    def __init__(
        self,
        session: Any,
        api_key: str | None,
        department_resolver: DepartmentResolver,
        utcnow: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        self._session = session
        self._api_key = normalize_api_key(api_key)
        self.key_expires_at = key_expiry(self._api_key)
        self._resolver = department_resolver
        self._utcnow = utcnow
        self._payload: Any = None
        self._rejected_at: datetime | None = None

    @property
    def department(self) -> str | None:
        return self._resolver.department

    async def async_fetch_alerts(
        self, lat: float | None, lon: float | None
    ) -> list[GouvAlert]:
        if not self._api_key:
            raise ApiKeyMissingError("no Meteo-France API key in the options")
        department = await self._resolver.async_resolve(lat, lon)
        payload = await self._async_get_map()
        try:
            return _alerts_in_force(payload, department, self._utcnow())
        except (LookupError, TypeError, ValueError, AttributeError):
            raise ProviderError("Meteo-France: unexpected answer format") from None

    def _is_recent(self, moment: datetime | None) -> bool:
        if moment is None:
            return False
        age = self._utcnow() - moment
        # A negative age means the clock was set back: do not trust it.
        return timedelta(0) <= age < MIN_FETCH_INTERVAL - FETCH_MARGIN

    async def _async_get_map(self) -> Any:
        """Return the current map, downloaded at most once every 5 minutes."""
        if self._is_recent(self.last_contact):
            return self._payload
        if self._is_recent(self._rejected_at):
            raise ApiKeyRejectedError("Meteo-France refused the API key")

        started_at = self._utcnow()
        try:
            payload = await _async_download_map(
                self._session, self._api_key, HTTP_TIMEOUT_SECONDS,
            )
        except ApiKeyRejectedError:
            self._rejected_at = started_at
            raise
        self._payload = payload
        self.last_contact = started_at
        return payload
