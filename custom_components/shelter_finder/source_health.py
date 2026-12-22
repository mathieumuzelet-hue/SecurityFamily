"""Make alert source failures visible: problem sensor and repair issues."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir

from .alert_providers.base import ProviderError
from .const import DOMAIN, METEO_FRANCE_PORTAL_URL

_LOGGER = logging.getLogger(__name__)

FAILURES_BEFORE_ISSUE = 3
KEY_EXPIRY_WARNING = timedelta(days=30)


@dataclass
class SourceStatus:
    """What is known about one source. Shown to the user: no secret here."""

    source: str
    consecutive_failures: int = 0
    last_success: datetime | None = None
    last_error: str | None = None
    last_error_at: datetime | None = None
    last_issue_key: str | None = None  # kind of the last error
    department: str | None = None


class SourceHealth:
    """Track the result of every poll of the alert sources of an entry."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        self._hass = hass
        self._entry_id = entry_id
        self._statuses: dict[str, SourceStatus] = {}
        self._listeners: list[Callable[[], None]] = []
        self._issues: set[str] = set()

    @property
    def worst(self) -> SourceStatus | None:
        """Return the source in the worst state, None before the first poll."""
        return max(
            self._statuses.values(), key=lambda s: s.consecutive_failures, default=None,
        )

    def async_add_listener(self, listener: Callable[[], None]) -> Callable[[], None]:
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    def record_success(
        self, source: str, at: datetime, department: str | None = None,
    ) -> None:
        status = self._status(source, department)
        if status.consecutive_failures:
            _LOGGER.info("Alert source %s works again", source)
        status.consecutive_failures = 0
        status.last_success = at
        self._delete_issue(f"alert_source_{source}")
        self._notify()

    def record_failure(
        self, source: str, err: BaseException, department: str | None = None,
    ) -> None:
        status = self._status(source, department)
        status.consecutive_failures += 1
        # Unexpected errors: type only, their text could hold a secret.
        status.last_error = (
            str(err) if isinstance(err, ProviderError) else type(err).__name__
        )
        status.last_error_at = datetime.now(timezone.utc)
        status.last_issue_key = getattr(err, "issue_key", ProviderError.issue_key)
        _LOGGER.log(
            logging.WARNING if status.consecutive_failures == 1 else logging.DEBUG,
            "Alert source %s failed: %s", source, status.last_error,
        )
        if (
            getattr(err, "immediate", False)
            or status.consecutive_failures >= FAILURES_BEFORE_ISSUE
        ):
            self._create_issue(
                f"alert_source_{source}",
                status.last_issue_key,
                ir.IssueSeverity.ERROR,
                {"error": status.last_error, "portal_url": METEO_FRANCE_PORTAL_URL},
            )
        self._notify()

    def check_key_expiry(
        self, source: str, expires_at: datetime | None, now: datetime,
    ) -> None:
        """Warn during the last 30 days of an API key.

        Once it has expired, the API refuses it: another issue takes over.
        """
        issue = f"alert_source_{source}_key_expiring"
        if expires_at is None or not timedelta(0) <= expires_at - now <= KEY_EXPIRY_WARNING:
            self._delete_issue(issue)
            return
        self._create_issue(
            issue,
            "alert_source_key_expiring",
            ir.IssueSeverity.WARNING,
            {"date": expires_at.date().isoformat(), "portal_url": METEO_FRANCE_PORTAL_URL},
        )

    def clear_issues(self) -> None:
        for issue in list(self._issues):
            self._delete_issue(issue)

    def _status(self, source: str, department: str | None) -> SourceStatus:
        status = self._statuses.setdefault(source, SourceStatus(source))
        status.department = department
        return status

    def _notify(self) -> None:
        for listener in list(self._listeners):
            listener()

    def _create_issue(
        self, issue: str, key: str, severity: ir.IssueSeverity, placeholders: dict[str, str],
    ) -> None:
        self._issues.add(issue)
        ir.async_create_issue(
            self._hass,
            DOMAIN,
            f"{issue}_{self._entry_id}",
            is_fixable=False,
            severity=severity,
            translation_key=key,
            translation_placeholders=placeholders,
        )

    def _delete_issue(self, issue: str) -> None:
        if issue in self._issues:
            self._issues.discard(issue)
            ir.async_delete_issue(self._hass, DOMAIN, f"{issue}_{self._entry_id}")
