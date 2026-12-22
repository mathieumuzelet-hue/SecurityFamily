"""Tests for the visibility of alert source failures."""

from __future__ import annotations

import base64
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from homeassistant.components.binary_sensor import BinarySensorDeviceClass
from homeassistant.helpers import issue_registry as ir

from custom_components.shelter_finder import source_health
from custom_components.shelter_finder.alert_providers.base import (
    ApiKeyMissingError,
    ApiKeyRejectedError,
    ProviderError,
)
from custom_components.shelter_finder.alert_providers.meteo_france import key_expiry
from custom_components.shelter_finder.binary_sensor import AlertSourceProblemBinarySensor
from custom_components.shelter_finder.const import DOMAIN
from custom_components.shelter_finder.source_health import SourceHealth

NOW = datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc)


def issues(hass) -> dict[str, ir.IssueEntry]:
    return {
        issue.translation_key: issue
        for (domain, _), issue in ir.async_get(hass).issues.items()
        if domain == DOMAIN
    }


@pytest.mark.asyncio
async def test_repair_issue_after_three_failures_in_a_row(hass) -> None:
    health = SourceHealth(hass, "entry")
    for _ in range(2):
        health.record_failure("meteo_france", ProviderError("HTTP 500"))
    health.record_success("meteo_france", NOW)
    for _ in range(2):
        health.record_failure("meteo_france", ProviderError("HTTP 500"))
    assert issues(hass) == {}
    health.record_failure("meteo_france", ProviderError("HTTP 500"))
    assert issues(hass)["alert_source_failing"].translation_placeholders["error"] == "HTTP 500"
    health.record_success("meteo_france", NOW)
    assert issues(hass) == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [ApiKeyMissingError("k"), ApiKeyRejectedError("k")])
async def test_key_problem_is_reported_at_once(hass, error) -> None:
    SourceHealth(hass, "entry").record_failure("meteo_france", error)
    assert list(issues(hass)) == [error.issue_key]


@pytest.mark.asyncio
async def test_clear_removes_the_issues(hass) -> None:
    health = SourceHealth(hass, "entry")
    health.record_failure("meteo_france", ApiKeyMissingError("k"))
    health.check_key_expiry("meteo_france", NOW, NOW - timedelta(days=1))
    assert len(issues(hass)) == 2
    health.clear_issues()
    assert issues(hass) == {}


@pytest.mark.asyncio
async def test_unexpected_error_text_is_not_exposed(hass, caplog) -> None:
    health = SourceHealth(hass, "entry")
    health.record_failure("meteo_france", RuntimeError("secret"))
    assert health.worst.last_error == "RuntimeError"
    assert "secret" not in caplog.text


@pytest.mark.asyncio
async def test_problem_sensor(hass) -> None:
    health = SourceHealth(hass, "entry")
    sensor = AlertSourceProblemBinarySensor("entry", health)
    assert sensor.device_class is BinarySensorDeviceClass.PROBLEM
    assert sensor.is_on is None  # nothing known yet, not "all is well"

    health.record_success("meteo_france", NOW, "75")
    assert sensor.is_on is False

    changes: list[int] = []
    unsubscribe = health.async_add_listener(lambda: changes.append(1))
    health.record_failure("meteo_france", ProviderError("HTTP 500"), "75")
    assert changes == [1]
    assert sensor.is_on is True
    attributes = sensor.extra_state_attributes
    assert attributes["last_success"] == NOW.isoformat()
    assert attributes["last_error"] == "HTTP 500"
    assert attributes["last_error_at"]
    assert attributes["consecutive_failures"] == 1
    assert attributes["department"] == "75"

    unsubscribe()
    health.record_success("meteo_france", NOW)
    assert changes == [1]


def test_problem_sensor_without_any_source() -> None:
    sensor = AlertSourceProblemBinarySensor("entry", None)
    assert sensor.is_on is None
    assert sensor.extra_state_attributes["source"] is None


def jwt(claims) -> str:
    body = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
    return f"eyJhbGciOiJub25lIn0.{body}.signature"


def test_key_expiry_is_read_from_the_key() -> None:
    assert key_expiry(jwt({"exp": NOW.timestamp()})) == NOW


@pytest.mark.parametrize("key", [
    "", "not-a-jwt", "a.b.c", "a.é.c", jwt({}), jwt([]), jwt({"exp": "soon"}),
    jwt({"exp": None}), jwt({"exp": 1e30}), jwt({"exp": float("nan")}),
])
def test_unreadable_key_expiry_is_ignored(key) -> None:
    assert key_expiry(key) is None


@pytest.mark.asyncio
async def test_expiry_warning_in_the_last_thirty_days(hass) -> None:
    health = SourceHealth(hass, "entry")
    health.check_key_expiry("meteo_france", None, NOW)
    health.check_key_expiry("meteo_france", NOW + timedelta(days=31), NOW)
    assert issues(hass) == {}
    health.check_key_expiry("meteo_france", NOW + timedelta(days=29), NOW)
    issue = issues(hass)["alert_source_key_expiring"]
    assert issue.translation_placeholders["date"] == "2027-01-20"
    # A success must not hide it.
    health.record_success("meteo_france", NOW)
    assert "alert_source_key_expiring" in issues(hass)
    # Once expired, the refusal by the API is what gets reported.
    health.check_key_expiry("meteo_france", NOW, NOW + timedelta(seconds=1))
    assert issues(hass) == {}


@pytest.mark.parametrize("name", ["strings.json", "translations/en.json", "translations/fr.json"])
def test_every_text_is_translated(name) -> None:
    folder = Path(source_health.__file__).parent
    texts = json.loads((folder / name).read_text(encoding="utf-8"))
    keys = {
        ProviderError.issue_key, ApiKeyMissingError.issue_key,
        ApiKeyRejectedError.issue_key, "alert_source_key_expiring",
    }
    assert set(texts["issues"]) == keys
    assert all({"title", "description"} == set(issue) for issue in texts["issues"].values())
    assert "invalid_department" in texts["options"]["error"]
    fields = texts["options"]["step"]["init"]["data"]
    assert {"provider_meteo_france", "meteo_france_api_key", "department"} <= set(fields)
    assert "provider_georisques" not in fields
