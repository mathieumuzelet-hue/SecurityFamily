"""Base classes for FR-Alert / SAIP providers."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timezone

from ..const import SEVERITY_RANK


def parse_iso8601(value: str | None) -> datetime | None:
    """Parse an ISO-8601 timestamp, normalizing trailing Z and adding UTC.

    Returns None for falsy input or unparseable strings. Naive datetimes
    are forced to UTC so downstream comparisons are tz-aware.
    """
    if not value:
        return None
    normalized = value.replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(normalized)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


class ProviderError(Exception):
    """The source gave no usable answer. Never to be read as "no alert".

    The message is shown to the user: no secret and no home position in it.
    """

    issue_key = "alert_source_failing"
    # True when retrying cannot help: the user is told on the first failure.
    immediate = False


class ApiKeyMissingError(ProviderError):
    """No API key in the options."""

    issue_key = "alert_source_key_missing"
    immediate = True


class ApiKeyRejectedError(ProviderError):
    """The API refused the key."""

    issue_key = "alert_source_key_rejected"
    immediate = True


@dataclass
class GouvAlert:
    """A normalized government alert from a French source."""

    alert_id: str
    threat_type: str
    severity: str
    title: str
    message: str
    source: str
    starts_at: datetime
    expires_at: datetime | None
    # Same event at any severity, so that orange -> red is one alert getting
    # worse and not a new one. Defaults to alert_id.
    event_key: str = ""

    def __post_init__(self) -> None:
        self.event_key = self.event_key or self.alert_id


def meets_min_severity(severity: str, minimum: str) -> bool:
    """Return True if `severity` is >= `minimum` on the SEVERITY_LEVELS scale.

    Unknown severity strings are treated as the lowest rank (-1) so they cannot
    accidentally satisfy a threshold.
    """
    actual = SEVERITY_RANK.get(severity, -1)
    threshold = SEVERITY_RANK.get(minimum, -1)
    return actual >= threshold


class AlertProvider(ABC):
    """Abstract provider that fetches normalized GouvAlert objects."""

    source_name: str = "unknown"
    # When the service last gave a usable answer (None: use the poll time).
    last_contact: datetime | None = None
    # Department being watched, once known.
    department: str | None = None
    # When the API key expires, if known.
    key_expires_at: datetime | None = None

    @abstractmethod
    async def async_fetch_alerts(
        self, lat: float | None, lon: float | None
    ) -> list[GouvAlert]:
        """Return the alerts in force now at home.

        The position is None when zone.home has none. Raises ProviderError
        when the situation is unknown.
        """
