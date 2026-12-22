"""Find the French department of the home."""

from __future__ import annotations

from typing import Any

import aiohttp

from .alert_providers.base import ProviderError
from .const import USER_AGENT

GEO_API_URL = "https://geo.api.gouv.fr/communes"
HTTP_TIMEOUT_SECONDS = 10

# Mainland France and Corsica, the area covered by the vigilance map.
DEPARTMENTS = frozenset(
    {f"{number:02d}" for number in range(1, 96) if number != 20} | {"2A", "2B"}
)


def normalize_department(value: str | None) -> str | None:
    """Return the department code ("1" -> "01", "2a" -> "2A"), None if invalid."""
    code = (value or "").strip().upper().zfill(2)
    return code if code in DEPARTMENTS else None


class DepartmentResolver:
    """Home department: the option if filled in, else geo.api.gouv.fr.

    The answer is remembered until the home position changes.
    """

    def __init__(self, session: Any, override: str | None = None) -> None:
        self._session = session
        self._override = normalize_department(override)
        self._position: tuple[float, float] | None = None
        self._department: str | None = None

    @property
    def department(self) -> str | None:
        return self._override or self._department

    async def async_resolve(self, lat: float | None, lon: float | None) -> str:
        if self._override:
            return self._override
        if lat is None or lon is None:
            raise ProviderError("zone.home has no position")
        if self._department is None or self._position != (lat, lon):
            self._department = None
            self._department = await self._async_lookup(lat, lon)
            self._position = (lat, lon)
        return self._department

    async def _async_lookup(self, lat: float, lon: float) -> str:
        try:
            async with self._session.get(
                GEO_API_URL,
                params={
                    "lat": str(lat),
                    "lon": str(lon),
                    "fields": "code,nom,codeDepartement",
                },
                headers={"User-Agent": USER_AGENT},
                timeout=aiohttp.ClientTimeout(total=HTTP_TIMEOUT_SECONDS),
            ) as resp:
                if resp.status != 200:
                    raise ProviderError(f"geo.api.gouv.fr: HTTP {resp.status}")
                towns = await resp.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, OSError, ValueError) as err:
            # Type only: the full message may contain the home position.
            raise ProviderError(f"geo.api.gouv.fr: {type(err).__name__}") from None

        try:
            code = str(towns[0]["codeDepartement"])
        except (LookupError, TypeError):
            raise ProviderError(
                "geo.api.gouv.fr: no French department at the zone.home position"
            ) from None
        if code not in DEPARTMENTS:
            raise ProviderError(f"department {code} is not on the mainland vigilance map")
        return code
