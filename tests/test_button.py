"""Tests for Shelter Finder button entities."""

from __future__ import annotations
from unittest.mock import MagicMock
import pytest
from custom_components.shelter_finder.button import ShelterTriggerAlertButton, ShelterCancelAlertButton

@pytest.fixture
def mock_dispatcher():
    alert = MagicMock()
    alert.trigger = MagicMock()
    alert.cancel = MagicMock()
    alert.is_active = False
    return alert

def test_trigger_button_attributes(mock_dispatcher):
    button = ShelterTriggerAlertButton(mock_dispatcher)
    assert button.unique_id == "shelter_finder_trigger_alert"
    assert "alert" in button.icon

def test_cancel_button_attributes(mock_dispatcher):
    button = ShelterCancelAlertButton(mock_dispatcher)
    assert button.unique_id == "shelter_finder_cancel_alert"

@pytest.mark.asyncio
async def test_trigger_button_press(mock_dispatcher):
    button = ShelterTriggerAlertButton(mock_dispatcher)
    await button.async_press()
    mock_dispatcher.trigger.assert_called_once_with("storm", triggered_by="button")

@pytest.mark.asyncio
async def test_cancel_button_press(mock_dispatcher):
    button = ShelterCancelAlertButton(mock_dispatcher)
    await button.async_press()
    mock_dispatcher.cancel.assert_called_once()


from custom_components.shelter_finder.button import ShelterDrillButton


def test_drill_button_attributes(mock_dispatcher):
    button = ShelterDrillButton(mock_dispatcher)
    assert button.unique_id == "shelter_finder_drill_alert"
    assert "alert" in button.icon or "practice" in button.icon or "school" in button.icon


@pytest.mark.asyncio
async def test_drill_button_press(mock_dispatcher):
    button = ShelterDrillButton(mock_dispatcher)
    await button.async_press()
    mock_dispatcher.trigger.assert_called_once_with(
        "storm", triggered_by="button", drill=True
    )


@pytest.mark.asyncio
async def test_drill_button_per_threat_press(mock_dispatcher):
    """v0.6.5 — drill buttons accept a threat_type kwarg (one per THREAT_TYPES)."""
    button = ShelterDrillButton(mock_dispatcher, threat_type="flood")
    assert button.unique_id == "shelter_finder_drill_alert_flood"
    await button.async_press()
    mock_dispatcher.trigger.assert_called_once_with(
        "flood", triggered_by="button", drill=True
    )


def test_drill_button_default_has_legacy_unique_id(mock_dispatcher):
    """The default (storm) drill button keeps the legacy unique_id."""
    button = ShelterDrillButton(mock_dispatcher)
    assert button.unique_id == "shelter_finder_drill_alert"
