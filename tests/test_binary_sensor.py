"""Tests for Shelter Finder binary sensor."""

from __future__ import annotations
from unittest.mock import MagicMock
import pytest
from custom_components.shelter_finder.alert_coordinator import AlertCoordinator
from custom_components.shelter_finder.binary_sensor import ShelterAlertBinarySensor
from custom_components.shelter_finder.const import THREAT_TYPES

@pytest.fixture
def mock_coordinator():
    return MagicMock(data=[])

@pytest.fixture
def mock_alert_coordinator():
    alert = MagicMock()
    alert.is_active = False
    alert.threat_type = None
    alert.triggered_at = None
    alert.triggered_by = None
    alert.persons_safe = []
    alert.is_drill = False
    alert.rated_threats = alert.enabled_threats = ["storm"]
    return alert

def test_binary_sensor_off(mock_coordinator, mock_alert_coordinator):
    sensor = ShelterAlertBinarySensor(mock_coordinator, mock_alert_coordinator)
    assert sensor.is_on is False
    assert sensor.unique_id == "shelter_finder_alert"

def test_binary_sensor_on(mock_coordinator, mock_alert_coordinator):
    mock_alert_coordinator.is_active = True
    mock_alert_coordinator.threat_type = "storm"
    sensor = ShelterAlertBinarySensor(mock_coordinator, mock_alert_coordinator)
    assert sensor.is_on is True

def test_binary_sensor_attributes(mock_coordinator, mock_alert_coordinator):
    mock_alert_coordinator.is_active = True
    mock_alert_coordinator.threat_type = "attack"
    mock_alert_coordinator.triggered_by = "manual"
    mock_alert_coordinator.persons_safe = ["person.alice"]
    sensor = ShelterAlertBinarySensor(mock_coordinator, mock_alert_coordinator)
    attrs = sensor.extra_state_attributes
    assert attrs["threat_type"] == "attack"
    assert attrs["triggered_by"] == "manual"
    assert attrs["persons_safe"] == ["person.alice"]


def test_binary_sensor_drill_attribute_false(mock_coordinator, mock_alert_coordinator):
    sensor = ShelterAlertBinarySensor(mock_coordinator, mock_alert_coordinator)
    attrs = sensor.extra_state_attributes
    assert attrs["drill"] is False


def test_binary_sensor_drill_attribute_true(mock_coordinator, mock_alert_coordinator):
    mock_alert_coordinator.is_drill = True
    sensor = ShelterAlertBinarySensor(mock_coordinator, mock_alert_coordinator)
    attrs = sensor.extra_state_attributes
    assert attrs["drill"] is True


def _rated(shelter_type, threat=None, enabled=None):
    """Return `rated_for` and the attributes of a single place."""
    coordinator = MagicMock(data=[
        {"name": "A", "latitude": 48.85, "longitude": 2.35, "shelter_type": shelter_type},
    ])
    alert = AlertCoordinator(MagicMock(), coordinator, [], enabled_threats=enabled)
    if threat:
        alert.trigger(threat)
    attributes = ShelterAlertBinarySensor(coordinator, alert).extra_state_attributes
    return attributes["rated_for"], attributes["shelters"][0]


def test_places_are_rated_without_an_alert():
    rated_for, place = _rated("civic")
    assert rated_for == THREAT_TYPES
    assert place["rating"] == 6.0
    assert place["good_for"] == ["storm", "attack", "armed_conflict", "flood"]
    assert _rated("bunker", enabled=["storm", "flood", "attack"])[1]["rating"] == 6.7


def test_places_are_rated_for_the_active_alert():
    rated_for, place = _rated("civic", threat="earthquake", enabled=["storm", "earthquake"])
    assert rated_for == ["earthquake"]
    assert place["rating"] == 3.0
    # Not limited to the alert, but to the threats of the user.
    assert place["good_for"] == ["storm"]


def test_an_unknown_type_is_good_for_nothing():
    _, place = _rated("zeppelin")
    assert (place["rating"], place["good_for"]) == (0, [])


def test_the_shelters_are_not_recorded(mock_coordinator, mock_alert_coordinator):
    assert "shelters" in ShelterAlertBinarySensor._unrecorded_attributes
