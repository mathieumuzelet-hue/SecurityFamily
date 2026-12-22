"""Tests for Shelter Finder sensor entities."""

from __future__ import annotations
from unittest.mock import AsyncMock, MagicMock
import pytest
from custom_components.shelter_finder.alert_coordinator import AlertCoordinator
from custom_components.shelter_finder.sensor import (
    ShelterAlertTypeSensor, ShelterDistanceSensor, ShelterETASensor, ShelterNearestSensor,
)

@pytest.fixture
def mock_coordinator():
    coord = MagicMock()
    coord.data = [{"osm_id": "node/1", "name": "Abri Test", "latitude": 48.85, "longitude": 2.35, "shelter_type": "bunker", "source": "osm"}]
    return coord

@pytest.fixture
def mock_alert_coordinator():
    alert = MagicMock()
    alert.is_active = False
    alert.threat_type = None
    alert.rated_threats = ["storm"]
    alert.found_place.return_value = None
    alert.get_recommended_shelter = AsyncMock(return_value=None)
    return alert

def test_nearest_sensor_attributes(mock_coordinator, mock_alert_coordinator):
    sensor = ShelterNearestSensor(mock_coordinator, mock_alert_coordinator, "person.alice", "alice")
    assert sensor.unique_id == "shelter_finder_alice_nearest"
    assert sensor.name == "alice shelter nearest"

def test_distance_sensor_unit(mock_coordinator, mock_alert_coordinator):
    sensor = ShelterDistanceSensor(mock_coordinator, mock_alert_coordinator, "person.alice", "alice")
    assert sensor.native_unit_of_measurement == "m"

def test_eta_sensor_unit(mock_coordinator, mock_alert_coordinator):
    sensor = ShelterETASensor(mock_coordinator, mock_alert_coordinator, "person.alice", "alice")
    assert sensor.native_unit_of_measurement == "min"

def test_alert_type_sensor_no_alert(mock_coordinator, mock_alert_coordinator):
    sensor = ShelterAlertTypeSensor(mock_coordinator, mock_alert_coordinator)
    assert sensor.native_value == "none"

def test_alert_type_sensor_active(mock_coordinator, mock_alert_coordinator):
    mock_alert_coordinator.is_active = True
    mock_alert_coordinator.threat_type = "storm"
    sensor = ShelterAlertTypeSensor(mock_coordinator, mock_alert_coordinator)
    assert sensor.native_value == "storm"

@pytest.mark.asyncio
async def test_nearest_sensor_with_alert(mock_coordinator, mock_alert_coordinator):
    mock_alert_coordinator.is_active = True
    mock_alert_coordinator.get_recommended_shelter = AsyncMock(return_value={
        "name": "Best Bunker", "latitude": 48.856, "longitude": 2.352,
        "shelter_type": "bunker", "distance_m": 450, "eta_minutes": 5.4, "source": "osm", "score": 95.0,
    })
    sensor = ShelterNearestSensor(mock_coordinator, mock_alert_coordinator, "person.alice", "alice")
    await sensor.async_update()
    assert sensor.native_value == "Best Bunker"
    attrs = sensor.extra_state_attributes
    assert attrs["shelter_type"] == "bunker"
    assert attrs["distance_m"] == 450


@pytest.mark.asyncio
async def test_sensors_use_the_recommendation_and_its_real_route(fake_routing_service) -> None:
    hass = MagicMock()
    hass.states.get.return_value.attributes = {"latitude": 48.853, "longitude": 2.3499}
    coordinator = MagicMock(search_radius=2000, data=[
        {"id": "s1", "name": "A", "latitude": 48.854, "longitude": 2.350, "shelter_type": "open_space"},
        {"id": "s2", "name": "B", "latitude": 48.858, "longitude": 2.340, "shelter_type": "bunker"},
    ])
    alert = AlertCoordinator(
        hass, coordinator, ["person.alice"], routing_service=fake_routing_service,
    )
    nearest, distance, eta = (
        cls(coordinator, alert, "person.alice", "alice")
        for cls in (ShelterNearestSensor, ShelterDistanceSensor, ShelterETASensor)
    )
    for sensor in (nearest, distance, eta):
        await sensor.async_update()
    # Not the nearest one, but the most versatile.
    assert (nearest.native_value, distance.native_value, eta.native_value) == ("B", 500, 6.0)
    assert nearest.extra_state_attributes["route_source"] == "osrm"


@pytest.mark.asyncio
async def test_an_answer_for_a_previous_alert_is_not_used(mock_coordinator, mock_alert_coordinator):
    async def _search(_person):
        name = str(mock_alert_coordinator.alert_id)
        if mock_alert_coordinator.alert_id == 1:
            mock_alert_coordinator.alert_id = 2  # changes during the search
        return {"name": name}

    mock_alert_coordinator.alert_id = 1
    mock_alert_coordinator.get_recommended_shelter = _search
    sensor = ShelterNearestSensor(mock_coordinator, mock_alert_coordinator, "person.alice", "alice")
    await sensor.async_update()
    assert sensor.native_value == "2"
