# ruff: noqa: F811
"""The integration starts, and alerts work, whatever the state of Overpass."""

from __future__ import annotations

import asyncio
import json
import os
import re
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import CoreState
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components import shelter_finder
from custom_components.shelter_finder.const import CONF_PERSONS, DOMAIN
from custom_components.shelter_finder.coordinator import ListStatus
from custom_components.shelter_finder.overpass import OverpassError
from tests.fakes import FakeSession, geo, vigilance
from tests.test_alert_chain import ALICE, BOB, HOME, Phones, phones  # noqa: F401
from tests.test_setup_entry import PKG, SHELTERS, ha, overpass  # noqa: F401

NEAREST = "sensor.alice_shelter_nearest"
FAR = {"latitude": 43.6, "longitude": 1.44}


@pytest.fixture
def notices():
    """The successive texts of the installation notice."""
    texts: list[str] = []

    def _create(hass, message, title=None, notification_id=None):
        if notification_id == f"{DOMAIN}_onboarding":
            texts.append(message)

    with patch("homeassistant.components.persistent_notification.async_create", _create):
        yield texts


async def start(hass, **options) -> MockConfigEntry:
    """Set up without waiting for the background tasks."""
    entry = MockConfigEntry(
        domain=DOMAIN, data={CONF_PERSONS: [ALICE, BOB]}, options=options,
    )
    entry.add_to_hass(hass)
    async with asyncio.timeout(5):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    return entry


async def settle(hass) -> None:
    await hass.async_block_till_done(wait_background_tasks=True)


async def advance(hass, freezer, minutes: float) -> None:
    freezer.tick(timedelta(minutes=minutes))
    async_fire_time_changed(hass, dt_util.utcnow())
    await settle(hass)


def save_list(hass, age_hours: float, shelters=SHELTERS, persons=(ALICE, BOB)) -> Path:
    """Save a list as if downloaded around `persons`; None as version 0.7.0 did."""
    path = Path(hass.config.path(".storage", "shelter_finder_cache.json"))
    path.parent.mkdir(parents=True, exist_ok=True)
    content = {"version": 2, "shelters": shelters}
    if persons is not None:
        content["persons"] = list(persons)
    path.write_text(json.dumps(content), encoding="utf-8")
    then = dt_util.utcnow().timestamp() - age_hours * 3600
    os.utime(path, (then, then))
    return path


def hang(overpass) -> asyncio.Event:
    """Make Overpass answer only once the returned event is set."""
    gate = asyncio.Event()

    async def _fetch(*args):
        await gate.wait()
        return SHELTERS

    overpass.side_effect = _fetch
    return gate


async def called(overpass) -> None:
    """Wait for a request to Overpass, even with a frozen clock."""
    for _ in range(100_000):
        if overpass.await_count:
            return
        await asyncio.sleep(0)
    pytest.fail("Overpass was not called")


def alert(hass):
    return hass.states.get("binary_sensor.alert")


def status(hass) -> tuple:
    attributes = alert(hass).attributes
    return attributes["shelter_list"], attributes["shelter_count"]


async def trigger(hass) -> None:
    await hass.services.async_call(DOMAIN, "trigger_alert", {"threat_type": "storm"}, blocking=True)
    await hass.async_block_till_done()


async def test_everything_works_while_overpass_is_slow(ha, phones, overpass, notices) -> None:
    gate = hang(overpass)
    await start(ha)
    assert alert(ha).state == "off"
    assert status(ha) == ("searching", None)
    # "Unavailable", not "unknown": nothing can be said about the shelters.
    assert ha.states.get(NEAREST).state == "unavailable"
    assert len(notices) == 1
    assert "0 shelter" not in notices[0] and "still being searched" in notices[0]

    await trigger(ha)
    assert alert(ha).state == "on"
    assert {name for name, _ in phones.received} == {"alice", "bob"}
    assert "Aucun abri adapté connu" in phones.of("alice")[0]["message"]

    gate.set()
    await settle(ha)
    assert alert(ha).state == "on"
    assert status(ha) == ("up_to_date", 1)
    assert "1 shelter(s) found" in notices[-1]
    # The next reminders use the list.
    await ha.data[DOMAIN][entry_id(ha)]["dispatcher"]._announce([ALICE])
    assert "Abri: Abri\n" in phones.of("alice")[-1]["message"]


def entry_id(hass) -> str:
    return hass.config_entries.async_entries(DOMAIN)[0].entry_id


async def test_a_failure_is_visible_and_retried_less_and_less_often(
    ha, phones, overpass, notices, freezer,
) -> None:
    overpass.side_effect = OverpassError("down")
    await start(ha)
    await settle(ha)
    assert status(ha) == ("missing", None)
    assert ha.states.get(NEAREST).state == "unavailable"
    assert alert(ha).state == "off"
    assert "could not be downloaded" in notices[-1]
    assert not any("0 shelter" in text for text in notices)

    for attempt, delay in enumerate((5, 15, 30, 60, 60), start=2):
        await advance(ha, freezer, delay - 1)
        assert overpass.await_count == attempt - 1
        await advance(ha, freezer, 1.1)
        assert overpass.await_count == attempt

    overpass.side_effect = None
    await advance(ha, freezer, 61)
    assert status(ha) == ("up_to_date", 1)
    assert ha.states.get(NEAREST).state == "Abri"
    assert "1 shelter(s) found" in notices[-1]
    count = overpass.await_count
    await advance(ha, freezer, 23 * 60)
    assert overpass.await_count == count


async def test_an_alert_neither_hides_the_failure_nor_delays_the_retry(
    ha, phones, overpass, freezer,
) -> None:
    overpass.side_effect = OverpassError("down")
    await start(ha)
    await settle(ha)
    await advance(ha, freezer, 3)
    await trigger(ha)
    assert status(ha) == ("missing", None)
    overpass.side_effect = None
    await advance(ha, freezer, 2.1)
    assert status(ha) == ("up_to_date", 1)


async def test_an_old_list_is_used_at_once_and_kept_on_failure(
    ha, phones, overpass, freezer,
) -> None:
    save_list(ha, age_hours=100)
    gate = hang(overpass)
    await start(ha)
    assert status(ha) == ("outdated", 1)
    assert ha.states.get(NEAREST).state == "Abri"
    overpass.side_effect = OverpassError("down")
    gate.set()
    await settle(ha)
    await ha.services.async_call(DOMAIN, "refresh_shelters", blocking=True)
    assert status(ha) == ("outdated", 1)
    count = overpass.await_count
    overpass.side_effect = None
    await advance(ha, freezer, 61)
    assert overpass.await_count > count
    assert status(ha) == ("up_to_date", 1)


async def test_a_list_of_an_older_version_is_downloaded_again_at_once(
    ha, phones, overpass,
) -> None:
    path = save_list(ha, age_hours=1)
    school = {**SHELTERS[0], "osm_id": "node/2", "shelter_type": "school"}
    path.write_text(json.dumps([*SHELTERS, school]), encoding="utf-8")
    gate = hang(overpass)
    await start(ha)
    # Without the "shelter" entry, which cannot be checked.
    assert status(ha) == ("outdated", 1)
    gate.set()
    await settle(ha)
    overpass.assert_awaited()
    assert status(ha) == ("up_to_date", 1)


async def test_a_fresh_list_is_not_downloaded_again(ha, phones, overpass) -> None:
    save_list(ha, age_hours=1)
    await start(ha)
    await settle(ha)
    assert status(ha) == ("up_to_date", 1)
    overpass.assert_not_awaited()


async def test_an_unreadable_file_is_not_an_empty_list(ha, phones, overpass) -> None:
    save_list(ha, age_hours=1).write_text("{", encoding="utf-8")
    overpass.side_effect = OverpassError("down")
    await start(ha)
    await settle(ha)
    assert status(ha) == ("missing", None)
    overpass.assert_awaited()


async def test_no_shelter_at_all_is_a_result(ha, phones, overpass, notices) -> None:
    overpass.return_value = []
    await start(ha)
    await settle(ha)
    assert status(ha) == ("up_to_date", 0)
    assert "0 shelter(s) found" in notices[-1]


async def test_a_list_that_cannot_be_saved_is_used_anyway(ha, phones) -> None:
    with patch(f"{PKG}.ShelterCache.save", side_effect=OSError("disk full")):
        await start(ha)
        await settle(ha)
    assert status(ha) == ("up_to_date", 1)


async def test_unloading_stops_the_search(ha, phones, overpass) -> None:
    started, cancelled = asyncio.Event(), asyncio.Event()

    async def _fetch(*args):
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cancelled.set()
            raise

    overpass.side_effect = _fetch
    entry = await start(ha)
    await started.wait()
    assert await ha.config_entries.async_unload(entry.entry_id)
    assert cancelled.is_set()


async def test_own_places_are_shown_while_overpass_is_down(ha, phones, overpass) -> None:
    overpass.side_effect = OverpassError("down")
    await start(ha)
    await settle(ha)
    await ha.services.async_call(DOMAIN, "add_custom_poi", {
        "name": "Cave", **HOME, "shelter_type": "bunker",
    }, blocking=True)
    await settle(ha)
    assert status(ha) == ("missing", 1)
    assert ha.states.get(NEAREST).state == "Cave"


async def test_a_forced_refresh_does_not_shorten_the_life_of_the_list(
    ha, phones, overpass, freezer,
) -> None:
    await start(ha)
    await settle(ha)
    await ha.services.async_call(DOMAIN, "refresh_shelters", blocking=True)
    assert overpass.await_count == 2 * 3  # adaptive radius: 3 requests each time
    await ha.data[DOMAIN][entry_id(ha)]["coordinator"].async_refresh()
    assert overpass.await_count == 2 * 3


def test_the_card_explains_every_state_but_the_normal_one() -> None:
    card = Path(shelter_finder.__file__).parent / "www" / "shelter-map-card.js"
    notices = re.search(r"LIST_NOTICES = {(.*?)};", card.read_text(encoding="utf-8"), re.S)[1]
    assert set(re.findall(r"^  (\w+):", notices, re.M)) == set(ListStatus) - {"up_to_date"}


# --- start of Home Assistant ----------------------------------------------------

async def test_the_search_waits_for_the_position_of_the_people(ha, overpass) -> None:
    ha.set_state(CoreState.starting)
    session = FakeSession(geo=geo("paris"), DPVigilance=vigilance("2026-07-14_heat_red"))
    with patch(f"{PKG}.async_get_clientsession", return_value=session):
        save_list(ha, age_hours=1, shelters=[{**SHELTERS[0], "name": "Cached"}])
        await start(ha, provider_meteo_france=True, meteo_france_api_key="not-a-real-key")
        assert status(ha) == ("up_to_date", 1)
        assert ha.states.get(NEAREST).state == "unknown"  # nobody is located yet
        # An alert now would find neither people nor phones.
        assert not session.calls

        ha.states.async_set(ALICE, "home", HOME)
        ha.set_state(CoreState.running)
        ha.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
        await settle(ha)
        assert ha.states.get(NEAREST).state == "Cached"
        assert session.count("DPVigilance") == 1


async def test_without_a_list_people_are_searched_once_located(ha, overpass) -> None:
    ha.set_state(CoreState.starting)
    await start(ha)
    await settle(ha)
    overpass.assert_not_awaited()
    ha.states.async_set(ALICE, "not_home", FAR)
    ha.set_state(CoreState.running)
    ha.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    await settle(ha)
    assert {call.args[:2] for call in overpass.await_args_list} == {(43.6, 1.44)}


async def test_someone_located_later_is_searched_once(ha, phones, overpass) -> None:
    await start(ha)
    await settle(ha)  # Bob has no position
    overpass.reset_mock()
    # The one in Paris is too far to be proposed.
    overpass.return_value = [{**SHELTERS[0], "osm_id": "node/2", "name": "Loin", **FAR}]
    ha.states.async_set(BOB, "not_home", FAR)
    await settle(ha)
    assert (43.6, 1.44) in {call.args[:2] for call in overpass.await_args_list}
    assert ha.states.get("sensor.bob_shelter_nearest").state == "Loin"
    overpass.reset_mock()
    ha.states.async_set(BOB, "unknown")
    ha.states.async_set(BOB, "not_home", {"latitude": 43.7, "longitude": 1.44})
    await settle(ha)
    overpass.assert_not_awaited()


async def test_someone_located_later_does_not_hammer_a_failing_server(
    ha, phones, overpass,
) -> None:
    overpass.side_effect = OverpassError("down")
    await start(ha)
    await settle(ha)
    count = overpass.await_count
    for _ in range(3):
        ha.states.async_set(BOB, "not_home", FAR)
        ha.states.async_set(BOB, "unknown")
        await settle(ha)
    assert overpass.await_count == count


async def test_a_failed_download_is_logged_without_any_position(ha, overpass, caplog) -> None:
    overpass.side_effect = ValueError("http://x/?data=48.8530,2.3499")
    await start(ha)
    await settle(ha)
    assert "Shelter list not updated (ValueError)" in caplog.text
    # Both numbers: one alone may be found in the time of an event.
    assert "48.8530,2.3499" not in caplog.text


# --- people the list does not cover ----------------------------------------------

AROUND_HOME, AROUND_FAR = tuple(HOME.values()), tuple(FAR.values())
ONE_ROUND = 3  # requests per located person: adaptive radius


def searched(overpass) -> list[tuple[float, float]]:
    """Where the shelters were searched, once per request."""
    return sorted(call.args[:2] for call in overpass.await_args_list)


async def follow(hass, entry, *persons: str) -> None:
    """Choose the people in the options page."""
    options = hass.config_entries.options
    menu = await options.async_init(entry.entry_id)
    form = await options.async_configure(menu["flow_id"], {"next_step_id": "persons"})
    await options.async_configure(form["flow_id"], {CONF_PERSONS: list(persons)})
    await hass.async_block_till_done()


async def reload(hass, entry) -> None:
    assert await hass.config_entries.async_reload(entry.entry_id)
    await settle(hass)


async def test_adding_someone_downloads_the_list_around_them_once(
    ha, phones, overpass, freezer,
) -> None:
    save_list(ha, age_hours=1, persons=[ALICE])
    ha.states.async_set(BOB, "not_home", FAR)
    entry = await start(ha, persons=[ALICE])
    await settle(ha)
    overpass.assert_not_awaited()
    assert status(ha) == ("up_to_date", 1)

    gate = hang(overpass)
    await follow(ha, entry, ALICE, BOB)
    # The previous list stays in use meanwhile, and the alerts work.
    assert status(ha) == ("outdated", 1)
    assert ha.states.get(NEAREST).state == "Abri"
    await trigger(ha)
    assert {name for name, _ in phones.received} == {"alice", "bob"}
    assert "Abri: Abri\n" in phones.of("alice")[0]["message"]

    gate.set()
    await settle(ha)
    assert status(ha) == ("up_to_date", 1)
    assert alert(ha).state == "on"
    once = sorted([AROUND_HOME] * ONE_ROUND + [AROUND_FAR] * ONE_ROUND)
    assert searched(overpass) == once
    # Nothing more later, nor after a restart.
    await ha.data[DOMAIN][entry_id(ha)]["coordinator"].async_refresh()
    await advance(ha, freezer, 60)
    await reload(ha, entry)
    assert searched(overpass) == once


async def test_the_list_of_the_previous_version_is_used_and_replaced_once(
    ha, phones, overpass,
) -> None:
    save_list(ha, age_hours=1, persons=None)
    gate = hang(overpass)
    entry = await start(ha)
    assert status(ha) == ("outdated", 1)
    assert ha.states.get(NEAREST).state == "Abri"
    gate.set()
    await settle(ha)
    assert status(ha) == ("up_to_date", 1)
    await reload(ha, entry)
    assert searched(overpass) == [AROUND_HOME] * ONE_ROUND


async def test_someone_without_a_position_waits_for_one(ha, phones, overpass) -> None:
    save_list(ha, age_hours=1, persons=[ALICE])
    entry = await start(ha)  # Bob has no position
    await settle(ha)
    for _ in range(2):
        await reload(ha, entry)
    ha.states.async_set(BOB, "home")  # still none
    await settle(ha)
    overpass.assert_not_awaited()
    assert status(ha) == ("up_to_date", 1)

    gate = hang(overpass)
    ha.states.async_set(BOB, "not_home", FAR)
    await called(overpass)
    assert status(ha) == ("outdated", 1)
    assert ha.states.get(NEAREST).state == "Abri"
    gate.set()
    await settle(ha)
    once = sorted([AROUND_HOME] * ONE_ROUND + [AROUND_FAR] * ONE_ROUND)
    assert searched(overpass) == once
    assert status(ha) == ("up_to_date", 1)
    await reload(ha, entry)
    # Lost then found again, moving: the list still covers Bob.
    ha.states.async_set(BOB, "unknown")
    await reload(ha, entry)
    ha.states.async_set(BOB, "not_home", HOME)
    await settle(ha)
    assert searched(overpass) == once
    assert ha.states.get("sensor.bob_shelter_nearest").state == "Abri"


async def test_removing_someone_downloads_nothing(ha, phones, overpass) -> None:
    save_list(ha, age_hours=1)
    ha.states.async_set(BOB, "not_home", FAR)
    entry = await start(ha)
    await follow(ha, entry, ALICE)
    await settle(ha)
    overpass.assert_not_awaited()
    assert status(ha) == ("up_to_date", 1)


async def test_a_failure_for_someone_added_is_retried_at_the_usual_pace(
    ha, phones, overpass, freezer,
) -> None:
    path = save_list(ha, age_hours=1, persons=[ALICE])
    before = path.read_text(encoding="utf-8")
    entry = await start(ha)
    await settle(ha)
    overpass.side_effect = OverpassError("down")
    ha.states.async_set(BOB, "not_home", FAR)
    await settle(ha)
    assert overpass.await_count == 1
    assert status(ha) == ("outdated", 1)
    assert ha.states.get(NEAREST).state == "Abri"
    for _ in range(3):
        ha.states.async_set(BOB, "unknown")
        ha.states.async_set(BOB, "not_home", FAR)
        await settle(ha)
    await advance(ha, freezer, 4)
    assert overpass.await_count == 1
    await advance(ha, freezer, 1.1)
    assert overpass.await_count == 2
    await advance(ha, freezer, 14)
    assert overpass.await_count == 2

    # The need survives a restart.
    assert path.read_text(encoding="utf-8") == before
    await reload(ha, entry)
    assert overpass.await_count == 3
    assert status(ha) == ("outdated", 1)
    overpass.reset_mock(side_effect=True)
    await advance(ha, freezer, 5.1)
    assert set(searched(overpass)) == {AROUND_HOME, AROUND_FAR}
    assert status(ha) == ("up_to_date", 1)


async def test_someone_located_during_a_download_is_searched_next(ha, phones, overpass) -> None:
    gate = hang(overpass)
    await start(ha)
    await called(overpass)  # the positions are read just before
    ha.states.async_set(BOB, "not_home", FAR)
    await ha.async_block_till_done()
    gate.set()
    await settle(ha)
    assert searched(overpass) == sorted(
        [AROUND_HOME] * 2 * ONE_ROUND + [AROUND_FAR] * ONE_ROUND,
    )
    assert status(ha) == ("up_to_date", 1)


async def test_someone_located_during_a_failing_download_waits_for_the_retry(
    ha, phones, overpass, freezer,
) -> None:
    gate = asyncio.Event()

    async def _fail(*args):
        await gate.wait()
        raise OverpassError("down")

    overpass.side_effect = _fail
    await start(ha)
    await called(overpass)  # the positions are read just before
    ha.states.async_set(BOB, "not_home", FAR)
    await ha.async_block_till_done()
    gate.set()
    await settle(ha)
    assert overpass.await_count == 1
    overpass.reset_mock(side_effect=True)
    await advance(ha, freezer, 5.1)
    assert searched(overpass) == sorted([AROUND_HOME] * ONE_ROUND + [AROUND_FAR] * ONE_ROUND)


async def test_at_startup_the_uncovered_are_searched_once_all_is_started(ha, overpass) -> None:
    ha.set_state(CoreState.starting)
    save_list(ha, age_hours=1, persons=[ALICE])
    await start(ha)
    ha.states.async_set(ALICE, "home", HOME)
    ha.states.async_set(BOB, "not_home", FAR)
    await settle(ha)
    overpass.assert_not_awaited()
    ha.set_state(CoreState.running)
    ha.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    await settle(ha)
    assert searched(overpass) == sorted([AROUND_HOME] * ONE_ROUND + [AROUND_FAR] * ONE_ROUND)
