"""Set up the integration in a real Home Assistant core, network faked."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
    mock_component,
)

from custom_components.shelter_finder.const import (
    CONF_OSRM_ENABLED,
    CONF_OSRM_MODE,
    CONF_OSRM_TRANSPORT_MODE,
    CONF_OSRM_URL,
    CONF_PERSONS,
    DOMAIN,
    OSRM_PUBLIC_URLS,
)
from tests.fakes import FakeSession, geo, vigilance

PKG = "custom_components.shelter_finder"
SHELTERS = [{
    "osm_id": "node/1", "name": "Abri", "latitude": 48.85, "longitude": 2.35,
    "shelter_type": "shelter", "source": "osm", "address": "",
}]


@pytest.fixture
def overpass():
    with patch(f"{PKG}.OverpassClient.fetch_shelters", AsyncMock(return_value=SHELTERS)) as mock:
        yield mock


@pytest.fixture
def ha(hass, enable_custom_integrations, overpass, tmp_path):
    """A core with zone.home and the web dependencies faked."""
    hass.config.config_dir = str(tmp_path)
    for component in ("http", "webhook", "frontend"):
        mock_component(hass, component)
    hass.states.async_set("zone.home", "0", {"latitude": 48.8566, "longitude": 2.3522})
    with (
        patch(f"{PKG}._register_frontend", AsyncMock()),
        patch(f"{PKG}.ha_webhook"),
        patch(f"{PKG}.async_get_clientsession"),
    ):
        yield hass


async def setup(hass, options=None, data=None) -> MockConfigEntry:
    options = dict(options or {})
    if data is None:
        # As after the first setup: the people are not in the options yet.
        data = {CONF_PERSONS: options.pop(CONF_PERSONS, [])}
    entry = MockConfigEntry(domain=DOMAIN, data=data, options=options)
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    # The shelter list is downloaded in the background.
    await hass.async_block_till_done(wait_background_tasks=True)
    return entry


@pytest.mark.asyncio
@pytest.mark.parametrize(("stored", "transport", "expected"), [
    ("https://router.project-osrm.org", "walking", OSRM_PUBLIC_URLS["walking"]),
    ("https://router.project-osrm.org/", "walking", OSRM_PUBLIC_URLS["walking"]),
    ("https://router.project-osrm.org", "driving", OSRM_PUBLIC_URLS["driving"]),
    (OSRM_PUBLIC_URLS["walking"], "driving", OSRM_PUBLIC_URLS["driving"]),
    ("http://osrm.local:5000", "walking", "http://osrm.local:5000"),
    ("http://osrm.local:5000/", "driving", "http://osrm.local:5000/"),
])
async def test_stored_public_osrm_url_is_corrected(ha, stored, transport, expected) -> None:
    entry = await setup(ha, {
        CONF_OSRM_ENABLED: True,
        CONF_OSRM_MODE: "public",
        CONF_OSRM_URL: stored,
        CONF_OSRM_TRANSPORT_MODE: transport,
    })
    assert entry.state is ConfigEntryState.LOADED
    assert entry.options[CONF_OSRM_URL] == expected
    routing = ha.data[DOMAIN][entry.entry_id]["routing_service"]
    assert routing.url == expected.rstrip("/")


@pytest.mark.asyncio
async def test_default_routing_is_pedestrian(ha) -> None:
    entry = await setup(ha, {CONF_OSRM_ENABLED: True})
    routing = ha.data[DOMAIN][entry.entry_id]["routing_service"]
    assert routing.url == OSRM_PUBLIC_URLS["walking"]
    assert routing.transport_mode == "foot"


@pytest.mark.asyncio
async def test_saved_georisques_option_is_ignored_with_a_warning(ha, caplog) -> None:
    entry = await setup(ha, {"provider_georisques": True, "provider_alert_radius_km": 10})
    assert entry.state is ConfigEntryState.LOADED
    assert ha.data[DOMAIN][entry.entry_id]["alert_provider_manager"] is None
    assert "Georisques" in caplog.text


@pytest.mark.asyncio
async def test_no_georisques_warning_when_it_was_off(ha, caplog) -> None:
    await setup(ha, {"provider_georisques": False})
    assert "Georisques" not in caplog.text


@pytest.mark.asyncio
async def test_changed_options_apply_without_a_restart(ha) -> None:
    entry = await setup(ha)
    assert ha.data[DOMAIN][entry.entry_id]["alert_provider_manager"] is None
    ha.config_entries.async_update_entry(entry, options={"provider_meteo_france": True})
    await ha.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert ha.data[DOMAIN][entry.entry_id]["alert_provider_manager"] is not None
    assert await ha.config_entries.async_unload(entry.entry_id)


@pytest.mark.asyncio
async def test_meteo_france_without_a_key_shows_a_problem(ha) -> None:
    entry = await setup(ha, {"provider_meteo_france": True})
    await ha.async_block_till_done(wait_background_tasks=True)
    assert entry.state is ConfigEntryState.LOADED
    state = ha.states.get("binary_sensor.alert_source_problem")
    assert state.state == "on"
    assert state.attributes["last_error"] == "no Meteo-France API key in the options"
    issues = ir.async_get(ha).issues
    assert [i.translation_key for i in issues.values()] == ["alert_source_key_missing"]

    # Turning the source off clears the issue; the sensor no longer judges.
    ha.config_entries.async_update_entry(entry, options={"provider_meteo_france": False})
    await ha.async_block_till_done(wait_background_tasks=True)
    assert not issues
    assert ha.states.get("binary_sensor.alert_source_problem").state == "unknown"


@pytest.mark.asyncio
async def test_red_vigilance_reaches_the_entities(ha, freezer) -> None:
    freezer.move_to("2026-07-14T21:30:00Z")
    session = FakeSession(geo=geo("paris"), DPVigilance=vigilance("2026-07-14_heat_red"))
    with patch(f"{PKG}.async_get_clientsession", return_value=session):
        await setup(ha, {"provider_meteo_france": True, "meteo_france_api_key": "not-a-real-key"})
        await ha.async_block_till_done(wait_background_tasks=True)
    assert ha.states.get("binary_sensor.alert").state == "on"
    problem = ha.states.get("binary_sensor.alert_source_problem")
    assert problem.state == "off"
    assert problem.attributes["department"] == "75"
    assert "not-a-real-key" not in str([s.as_dict() for s in ha.states.async_all()])


# --- options saved while the setup is running ----------------------------------

@pytest.fixture
def slow_setup(ha):
    """Hold the setups until `gate` is set; `count` tells how many started."""
    slow = SimpleNamespace(gate=asyncio.Event(), started=asyncio.Event(), count=0)
    forward = ha.config_entries.async_forward_entry_setups

    async def _forward(*args):
        slow.count += 1
        slow.started.set()
        await slow.gate.wait()
        await forward(*args)

    with patch.object(ha.config_entries, "async_forward_entry_setups", _forward):
        yield slow


async def test_options_saved_during_the_setup_are_applied(ha, slow_setup) -> None:
    entry = MockConfigEntry(domain=DOMAIN, data={CONF_PERSONS: []}, options={
        # Corrected by the setup itself: must not cause a reload.
        CONF_OSRM_URL: OSRM_PUBLIC_URLS["driving"],
    })
    entry.add_to_hass(ha)
    task = ha.async_create_task(ha.config_entries.async_setup(entry.entry_id))
    await slow_setup.started.wait()
    ha.config_entries.async_update_entry(
        entry, options={**entry.options, "provider_meteo_france": True},
    )
    slow_setup.gate.set()
    await task
    await ha.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert ha.data[DOMAIN][entry.entry_id]["alert_provider_manager"] is not None
    assert slow_setup.count == 2
    assert len(entry.update_listeners) == 1


async def test_the_address_correction_does_not_reload(ha, slow_setup) -> None:
    slow_setup.gate.set()
    entry = await setup(ha, {CONF_OSRM_URL: OSRM_PUBLIC_URLS["driving"]})
    assert entry.options[CONF_OSRM_URL] == OSRM_PUBLIC_URLS["walking"]
    assert slow_setup.count == 1


async def test_a_failed_setup_leaves_no_listener(ha) -> None:
    with patch(f"{PKG}.ShelterCache", side_effect=ConfigEntryNotReady):
        entry = await setup(ha)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert not entry.update_listeners
    await ha.config_entries.async_reload(entry.entry_id)
    await ha.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert len(entry.update_listeners) == 1


# --- followed people -----------------------------------------------------------

def person_sensors(name: str) -> set[str]:
    return {f"{DOMAIN}_{name}_{kind}" for kind in ("nearest", "distance", "eta")}


def registered(hass, entry) -> dict[str, str]:
    """The entity ids of the entry, by unique id."""
    entities = er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
    return {e.unique_id: e.entity_id for e in entities}


async def test_people_of_the_options_win_over_the_first_setup(ha) -> None:
    entry = await setup(
        ha, {CONF_PERSONS: ["person.bob"]}, data={CONF_PERSONS: ["person.alice"]},
    )
    ids = set(registered(ha, entry))
    assert person_sensors("bob") <= ids
    assert not person_sensors("alice") & ids
    data = ha.data[DOMAIN][entry.entry_id]
    assert data["coordinator"].persons == data["alert_coordinator"].persons == ["person.bob"]


async def test_changing_the_people_only_touches_their_sensors(ha) -> None:
    # Names that contain one another, or look like the end of a unique id.
    kept = ["person.anna", "person.bob_shelter", "person.ann_nearest"]
    entry = await setup(ha, data={CONF_PERSONS: ["person.ann", "person.bob", *kept]})
    registry = er.async_get(ha)
    renamed = {
        f"{DOMAIN}_anna_eta": "sensor.my_own_name", f"{DOMAIN}_alert_type": "sensor.my_alert",
    }
    for unique_id, entity_id in renamed.items():
        registry.async_update_entity(registered(ha, entry)[unique_id], new_entity_id=entity_id)
    other = registry.async_get_or_create("sensor", "other", f"{DOMAIN}_ann_eta")
    await ha.async_block_till_done()
    before = registered(ha, entry)
    removed = person_sensors("ann") | person_sensors("bob")
    assert removed <= set(before)
    # Home Assistant gives its name back to an entity deleted then created again:
    # only the events tell that nothing else was deleted, even for a moment.
    events = async_capture_events(ha, er.EVENT_ENTITY_REGISTRY_UPDATED)

    options = ha.config_entries.options
    menu = await options.async_init(entry.entry_id)
    form = await options.async_configure(menu["flow_id"], {"next_step_id": "persons"})
    await options.async_configure(form["flow_id"], {CONF_PERSONS: [*kept, "person.carl"]})
    await ha.async_block_till_done(wait_background_tasks=True)

    deleted = {e.data["entity_id"] for e in events if e.data["action"] == "remove"}
    assert deleted == {before[unique_id] for unique_id in removed}
    after = registered(ha, entry)
    assert set(after) == set(before) - removed | person_sensors("carl")
    assert {k: v for k, v in after.items() if k in before} == {
        k: v for k, v in before.items() if k not in removed
    }
    assert renamed.items() <= after.items()
    assert all(ha.states.get(before[unique_id]) is None for unique_id in removed)
    # Really provided by the integration, not left over from the last run.
    for entity_id in after.values():
        assert "restored" not in ha.states.get(entity_id).attributes
    assert registry.async_get(other.entity_id) is not None


async def test_a_followed_person_missing_from_home_assistant_keeps_the_sensors(ha) -> None:
    ha.states.async_set("person.alice", "home")
    entry = await setup(ha, {CONF_PERSONS: ["person.alice"]})
    before = registered(ha, entry)
    assert person_sensors("alice") <= set(before)
    ha.states.async_remove("person.alice")
    await ha.config_entries.async_reload(entry.entry_id)
    await ha.async_block_till_done(wait_background_tasks=True)
    assert registered(ha, entry) == before
