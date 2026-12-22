# ruff: noqa: F811
"""From each trigger to the phones, in a real Home Assistant core."""

from __future__ import annotations

import asyncio
import re
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.translation import async_get_translations
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.shelter_finder.const import (
    CONF_ENABLED_THREATS,
    CONF_PERSONS,
    DOMAIN,
    SHELTER_LABELS_FR,
    THREAT_TYPES,
)
from custom_components.shelter_finder.routing import RouteResult
from custom_components.shelter_finder.webhook import async_handle_webhook
from tests.fakes import FakeResponse, FakeSession, geo, vigilance
from tests.test_routing_table import Server, table
from tests.test_setup_entry import PKG, SHELTERS, ha, overpass, setup  # noqa: F401

ALICE, BOB = "person.alice", "person.bob"
NEAREST = "sensor.alice_shelter_nearest"
ACTION_EVENT = "mobile_app_notification_action"
HOME = {"latitude": 48.8566, "longitude": 2.3522}


class Phones:
    """Records what each phone receives, in order."""

    def __init__(self, hass) -> None:
        self.hass = hass
        self.received: list[tuple[str, dict]] = []
        self.errors: dict[str, Exception] = {}
        self.gates: dict[str, asyncio.Event] = {}
        for name in ("alice", "bob"):
            hass.services.async_register("notify", f"mobile_app_{name}", self._handle)

    async def _handle(self, call) -> None:
        name = call.service.removeprefix("mobile_app_")
        if name in self.gates:
            await self.gates[name].wait()
        if name in self.errors:
            raise self.errors[name]
        self.received.append((name, dict(call.data)))

    def of(self, name: str) -> list[dict]:
        return [data for who, data in self.received if who == name]


@pytest.fixture
def phones(ha):
    ha.states.async_set(ALICE, "not_home", HOME)
    ha.states.async_set(BOB, "unknown")  # no position
    return Phones(ha)


@pytest.fixture
def start(ha, phones):
    async def _start(**options):
        return await setup(ha, {CONF_PERSONS: [ALICE, BOB], **options})
    return _start


async def press(hass, key: str) -> None:
    entity_id = er.async_get(hass).async_get_entity_id("button", DOMAIN, f"{DOMAIN}_{key}")
    await hass.services.async_call("button", "press", {"entity_id": entity_id}, blocking=True)
    await hass.async_block_till_done()


async def service(hass, name: str, **data) -> None:
    await hass.services.async_call(DOMAIN, name, data, blocking=True)
    await hass.async_block_till_done()


async def webhook(hass, **payload):
    request = SimpleNamespace(json=AsyncMock(return_value=payload))
    return await async_handle_webhook(hass, "id", request)


async def advance(hass, freezer, minutes: float) -> None:
    freezer.tick(timedelta(minutes=minutes))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()


def tap(hass, notification: dict) -> None:
    hass.bus.async_fire(ACTION_EVENT, {"action": notification["data"]["actions"][0]["action"]})


def alert(hass):
    return hass.states.get("binary_sensor.alert")


async def _by_service(hass):
    await service(hass, "trigger_alert", threat_type="storm")


async def _by_button(hass):
    await press(hass, "trigger_alert")


async def _by_webhook(hass):
    assert (await webhook(hass, threat_type="storm", source="test")).status == 200
    await hass.async_block_till_done()


@pytest.mark.parametrize(("trigger", "origin"), [
    (_by_service, "service"), (_by_button, "button"), (_by_webhook, "webhook:test"),
])
async def test_every_trigger_notifies_everyone(ha, phones, start, trigger, origin) -> None:
    await start()
    await trigger(ha)
    assert alert(ha).state == "on"
    assert alert(ha).attributes["triggered_by"] == origin
    assert [name for name, _ in sorted(phones.received, key=lambda r: r[0])] == ["alice", "bob"]

    alice, bob = phones.of("alice")[0], phones.of("bob")[0]
    assert alice["title"] == bob["title"] == "Shelter Finder - storm"
    assert "Abri: Abri\n" in alice["message"]
    assert "48.85,2.35" in alice["data"]["url"] == alice["data"]["clickAction"]
    # No position: same alert, no made-up destination.
    assert "ALERTE STORM" in bob["message"]
    assert "Aucun abri adapté connu" in bob["message"]
    assert "consignes des autorités" in bob["message"]
    assert "url" not in bob["data"] and "clickAction" not in bob["data"]


async def test_meteo_france_notifies_and_ends(ha, phones, freezer) -> None:
    freezer.move_to("2026-07-14T21:30:00Z")
    session = FakeSession(geo=geo("paris"), DPVigilance=vigilance("2026-07-14_heat_red"))
    with patch(f"{PKG}.async_get_clientsession", return_value=session):
        entry = await setup(ha, {
            CONF_PERSONS: [ALICE, BOB], "provider_meteo_france": True,
            "meteo_france_api_key": "not-a-real-key", "department": "75",
            "max_re_notifications": 1,
        })
        await ha.async_block_till_done(wait_background_tasks=True)
    assert len(phones.of("alice")) == len(phones.of("bob")) == 1
    assert alert(ha).attributes["triggered_by"] == "provider:meteo_france"

    manager = ha.data[DOMAIN][entry.entry_id]["alert_provider_manager"]
    await manager.async_poll_once()  # same warning: nothing new
    await ha.async_block_till_done()
    assert len(phones.of("alice")) == 1

    session.answers["DPVigilance"] = FakeResponse(status=503)
    freezer.tick(timedelta(minutes=6))
    await manager.async_poll_once()  # an outage is not the end of the alert
    await ha.async_block_till_done()
    assert alert(ha).state == "on"

    for provider in manager._providers:
        provider.async_fetch_alerts = AsyncMock(return_value=[])
    await manager.async_poll_once()
    await ha.async_block_till_done()
    assert alert(ha).state == "off"
    assert "terminée" in phones.of("alice")[-1]["title"]


async def test_free_message_comes_first(ha, phones, start) -> None:
    await start()
    await service(ha, "trigger_alert", threat_type="flood", message="Montez à l'étage")
    for name in ("alice", "bob"):
        assert phones.of(name)[0]["message"].startswith("Montez à l'étage\n\nALERTE FLOOD")


async def test_webhook_answers_before_the_phones(ha, phones, start) -> None:
    await start()
    phones.gates["alice"] = gate = asyncio.Event()
    response = await asyncio.wait_for(webhook(ha, threat_type="attack"), 1)
    assert response.status == 200
    assert phones.of("alice") == []
    gate.set()
    await ha.async_block_till_done()
    assert len(phones.of("alice")) == 1


async def test_real_alert_bypasses_silent_mode(ha, phones, start) -> None:
    await start()
    await press(ha, "trigger_alert")
    assert_critical(phones.of("alice")[0])


def assert_critical(notification: dict) -> None:
    assert not notification["title"].startswith("[EXERCICE]")
    data = notification["data"]
    assert data["push"] == {"sound": {"name": "default", "critical": 1, "volume": 1.0}}
    assert (data["channel"], data["priority"], data["ttl"]) == ("alarm_stream", "high", 0)


def assert_quiet(notification: dict) -> None:
    data = notification["data"]
    assert "push" not in data and "channel" not in data and "ttl" not in data
    assert data["priority"] == "normal"


async def test_drill_stays_quiet_and_marked_to_the_end(ha, phones, start, freezer) -> None:
    await start(max_re_notifications=1)
    await press(ha, "drill_alert_flood")
    await advance(ha, freezer, 5)
    await press(ha, "cancel_alert")
    received = phones.of("alice")
    assert len(received) == 3
    for notification in received:
        assert notification["title"].startswith("[EXERCICE] ")
        assert_quiet(notification)


async def test_cancelling_replaces_the_alert_and_stops_reminders(ha, phones, start, freezer) -> None:
    await start()
    await press(ha, "trigger_alert")
    await service(ha, "cancel_alert")
    assert alert(ha).state == "off"
    for name in ("alice", "bob"):
        first, end = phones.of(name)
        assert "terminée" in end["title"] and "terminée" in end["message"]
        assert end["data"]["tag"] == first["data"]["tag"]
        assert "actions" not in end["data"]
        assert_quiet(end)
    await advance(ha, freezer, 60)
    await service(ha, "cancel_alert")  # nothing left to end
    assert len(phones.received) == 4


async def test_reminders_are_counted_after_the_first_notification(ha, phones, start, freezer) -> None:
    await start(re_notification_interval=10, max_re_notifications=2)
    await press(ha, "trigger_alert")
    await advance(ha, freezer, 9)
    assert len(phones.of("alice")) == 1
    await advance(ha, freezer, 1.1)
    assert len(phones.of("alice")) == 2
    for _ in range(4):
        await advance(ha, freezer, 10.1)
    for name in ("alice", "bob"):
        received = phones.of(name)
        assert len(received) == 3
        assert len({n["data"]["tag"] for n in received}) == 1
    assert received[-1]["data"]["channel"] == "alarm_stream"


async def test_zero_disables_reminders(ha, phones, start, freezer) -> None:
    await start(max_re_notifications=0)
    await press(ha, "trigger_alert")
    await advance(ha, freezer, 60)
    assert len(phones.of("alice")) == 1


async def test_reminder_uses_the_current_position(ha, phones, start, freezer, overpass) -> None:
    overpass.return_value = [
        *SHELTERS,
        {**SHELTERS[0], "osm_id": "node/2", "name": "Loin", "latitude": 48.95, "longitude": 2.35},
    ]
    await start()
    await press(ha, "trigger_alert")
    ha.states.async_set(ALICE, "not_home", {"latitude": 48.951, "longitude": 2.35})
    ha.states.async_set(BOB, "not_home", HOME)
    await advance(ha, freezer, 5)
    assert "Abri: Abri" in phones.of("alice")[0]["message"]
    assert "Abri: Loin" in phones.of("alice")[1]["message"]
    assert "Abri: Abri" in phones.of("bob")[1]["message"]


async def test_safe_button_confirms_only_that_person(ha, phones, start, freezer) -> None:
    await start()
    await press(ha, "trigger_alert")
    assert alert(ha).attributes["persons_total"] == [ALICE, BOB]
    tap(ha, phones.of("alice")[0])
    await ha.async_block_till_done()
    assert alert(ha).attributes["persons_safe"] == [ALICE]
    await advance(ha, freezer, 5)
    assert (len(phones.of("alice")), len(phones.of("bob"))) == (1, 2)

    tap(ha, phones.of("bob")[1])
    await ha.async_block_till_done()
    assert alert(ha).attributes["persons_safe"] == [ALICE, BOB]
    await advance(ha, freezer, 5)
    assert len(phones.of("bob")) == 2


async def test_old_notification_does_not_confirm_a_new_alert(ha, phones, start) -> None:
    await start()
    await press(ha, "trigger_alert")
    await press(ha, "trigger_alert")
    old, new = phones.of("alice")
    tap(ha, old)
    ha.bus.async_fire(ACTION_EVENT, {"action": "CONFIRM_SAFE"})
    ha.bus.async_fire(ACTION_EVENT, {})
    await ha.async_block_till_done()
    assert alert(ha).attributes["persons_safe"] == []
    tap(ha, new)
    await ha.async_block_till_done()
    assert alert(ha).attributes["persons_safe"] == [ALICE]


async def test_new_alert_restarts_everything(ha, phones, start, freezer) -> None:
    await start(max_re_notifications=1)
    await press(ha, "trigger_alert")
    await service(ha, "confirm_safe", person=ALICE)
    await advance(ha, freezer, 4)
    await service(ha, "trigger_alert", threat_type="flood")
    assert alert(ha).attributes["persons_safe"] == []
    assert len(phones.of("alice")) == 2
    await advance(ha, freezer, 2)  # the first alert's reminder must be gone
    assert len(phones.of("alice")) == 2
    await advance(ha, freezer, 3.1)
    await advance(ha, freezer, 5.1)
    assert [n["title"].split()[-1] for n in phones.of("alice")] == ["storm", "flood", "flood"]


async def test_unload_stops_reminders_and_the_listener(ha, phones, start, freezer) -> None:
    entry = await start()
    await press(ha, "trigger_alert")
    assert ha.bus.async_listeners()[ACTION_EVENT] == 1
    assert await ha.config_entries.async_unload(entry.entry_id)
    await ha.async_block_till_done()
    assert ACTION_EVENT not in ha.bus.async_listeners()
    await advance(ha, freezer, 60)
    assert len(phones.of("alice")) == 1


async def test_a_broken_phone_does_not_stop_the_others(ha, phones, start, caplog) -> None:
    await start()
    phones.errors["alice"] = HomeAssistantError("offline")
    await press(ha, "trigger_alert")
    assert len(phones.of("bob")) == 1
    assert "mobile_app_alice" in caplog.text


@pytest.mark.parametrize("failure", ["hang", "raise"])
async def test_broken_routing_still_gives_a_shelter(ha, phones, start, failure) -> None:
    entry = await start()

    async def _routes(*_args, **_kwargs):
        if failure == "raise":
            raise RuntimeError("boom")
        await asyncio.Event().wait()

    routing = ha.data[DOMAIN][entry.entry_id]["routing_service"]
    with (
        patch.object(routing, "async_get_routes_batch", _routes),
        patch(f"{PKG}.alert_dispatcher.SHELTER_LOOKUP_TIMEOUT_S", 0.01),
        # The sensors would wait for it longer; not the subject here.
        patch(f"{PKG}.sensor._RoutingBackedSensorMixin.async_update", AsyncMock()),
    ):
        await press(ha, "trigger_alert")
    assert "Abri: Abri" in phones.of("alice")[0]["message"]
    assert len(phones.of("bob")) == 1


async def test_one_route_request_per_person(ha, phones, start) -> None:
    """Three sensors and a notification each, but a single search."""
    ha.states.async_set(BOB, "not_home", {"latitude": 48.87, "longitude": 2.34})
    entry = await start()
    server = Server(lambda url: table(*[777] * url.count(";")))
    routing = ha.data[DOMAIN][entry.entry_id]["routing_service"]
    coordinator = ha.data[DOMAIN][entry.entry_id]["coordinator"]
    routing.enabled, routing.session = True, server
    with (
        patch(f"{PKG}.routing._PUBLIC_GATES", {}),
        patch(f"{PKG}.routing.PUBLIC_INTERVAL_S", 0.01),
    ):
        coordinator.async_set_updated_data(list(coordinator.data))
        await ha.async_block_till_done()
        await press(ha, "trigger_alert")
    people = {url.split("/foot/")[1].split(";")[0] for url in server.calls}
    assert len(server.calls) == len(people) == 2
    assert "Distance: 777m" in phones.of("alice")[0]["message"]


async def test_shelter_search_failure_still_alerts(ha, phones, start) -> None:
    entry = await start()
    coordinator = ha.data[DOMAIN][entry.entry_id]["alert_coordinator"]
    with (
        patch.object(coordinator, "get_best_shelter", AsyncMock(side_effect=KeyError("x"))),
        patch(f"{PKG}.sensor._RoutingBackedSensorMixin.async_update", AsyncMock()),
    ):
        await press(ha, "trigger_alert")
    assert "Aucun abri adapté connu" in phones.of("alice")[0]["message"]


async def test_person_without_a_phone_is_reported(ha, phones, start, caplog) -> None:
    await start()
    ha.services.async_remove("notify", "mobile_app_bob")
    await press(ha, "trigger_alert")
    assert len(phones.of("alice")) == 1
    assert BOB in caplog.text
    notifications = ha.data["persistent_notification"]
    assert f"{DOMAIN}_no_phone_bob" in notifications
    assert f"{DOMAIN}_no_phone_alice" not in notifications


async def test_end_never_overtakes_the_alert(ha, phones, start) -> None:
    await start()
    phones.gates["alice"] = gate = asyncio.Event()
    await webhook(ha, threat_type="storm")
    for _ in range(10):
        await asyncio.sleep(0)
    dispatcher = next(iter(ha.data[DOMAIN].values()))["dispatcher"]
    dispatcher.cancel()
    gate.set()
    await ha.async_block_till_done()
    assert "terminée" in phones.of("alice")[-1]["title"]
    assert sum("terminée" in n["title"] for n in phones.of("alice")) == 1


async def test_voice_from_a_button_without_any_shelter(ha, phones, start, overpass) -> None:
    overpass.return_value = []
    spoken = []
    ha.services.async_register("tts", "google_translate_say", lambda call: spoken.append(call.data["message"]))
    ha.services.async_register("media_player", "volume_set", lambda call: None)
    await start(tts_enabled=True, tts_media_players=["media_player.a"])
    with patch(f"{PKG}.tts_service.estimate_duration_seconds", return_value=-2):
        await press(ha, "drill_alert")
    assert spoken == [
        "Ceci est un exercice. Alerte tempete. Aucun abri adapte connu. "
        "Suivez les consignes des autorites."
    ]


async def test_voice_failure_is_only_logged(ha, phones, start, caplog) -> None:
    await start()
    with patch(f"{PKG}.TTSService.async_announce", AsyncMock(side_effect=RuntimeError("boom"))):
        await press(ha, "trigger_alert")
    assert len(phones.received) == 2
    assert "Voice announcement failed" in caplog.text


async def _drill_by_service(hass):
    await service(hass, "trigger_alert", threat_type="flood", drill=True)


async def _drill_by_button(hass):
    await press(hass, "drill_alert_flood")


@pytest.mark.parametrize("drill", [_drill_by_service, _drill_by_button])
async def test_drill_never_replaces_a_real_alert(ha, phones, start, freezer, caplog, drill) -> None:
    await start(max_re_notifications=1)
    await press(ha, "trigger_alert")
    tap(ha, phones.of("alice")[0])
    await ha.async_block_till_done()
    with pytest.raises(ServiceValidationError) as err:
        await drill(ha)
    assert err.value.translation_domain == DOMAIN
    for language in ("en", "fr"):
        texts = await async_get_translations(ha, language, "exceptions", [DOMAIN])
        assert f"component.{DOMAIN}.exceptions.{err.value.translation_key}.message" in texts
    assert "Drill refused" in caplog.text
    attributes = alert(ha).attributes
    assert (attributes["threat_type"], attributes["drill"]) == ("storm", False)
    assert attributes["persons_safe"] == [ALICE]
    await advance(ha, freezer, 5)  # the reminders of the real alert go on
    assert [n["title"] for n in phones.of("bob")] == ["Shelter Finder - storm"] * 2


async def test_drill_can_replace_a_drill(ha, phones, start) -> None:
    await start()
    await press(ha, "drill_alert")
    await press(ha, "drill_alert_flood")
    assert alert(ha).attributes["threat_type"] == "flood"


@pytest.mark.parametrize("trigger", [_by_service, _by_button, _by_webhook])
async def test_real_alert_replaces_a_drill(ha, phones, start, freezer, trigger) -> None:
    await start(max_re_notifications=1)
    await press(ha, "drill_alert_flood")
    await advance(ha, freezer, 4)
    await trigger(ha)
    assert alert(ha).attributes["drill"] is False
    await advance(ha, freezer, 2)  # the drill's reminder must be gone
    await advance(ha, freezer, 3.1)
    await advance(ha, freezer, 10)
    drill, first, reminder = phones.of("alice")
    assert_quiet(drill)
    assert drill["data"]["tag"] == first["data"]["tag"]
    assert_critical(first)
    assert_critical(reminder)


async def test_meteo_france_replaces_a_forgotten_drill(ha, phones, freezer) -> None:
    freezer.move_to("2026-07-14T21:30:00Z")
    session = FakeSession(geo=geo("paris"), DPVigilance=vigilance("2026-07-14_heat_red"))
    session.answers["DPVigilance"], red = FakeResponse(status=503), session.answers["DPVigilance"]
    with patch(f"{PKG}.async_get_clientsession", return_value=session):
        entry = await setup(ha, {
            CONF_PERSONS: [ALICE, BOB], "provider_meteo_france": True,
            "meteo_france_api_key": "not-a-real-key", "department": "75",
            "max_re_notifications": 1, "re_notification_interval": 5,
        })
        await ha.async_block_till_done(wait_background_tasks=True)
    await press(ha, "drill_alert_flood")
    session.answers["DPVigilance"] = red
    await ha.data[DOMAIN][entry.entry_id]["alert_provider_manager"].async_poll_once()
    await ha.async_block_till_done()
    await advance(ha, freezer, 5.1)
    drill, first, reminder = phones.of("alice")
    assert_quiet(drill)
    for notification in (first, reminder):
        assert_critical(notification)
        assert notification["message"].startswith("Vigilance rouge canicule (75)\n\nALERTE STORM")


async def test_readme_names_the_real_entities(ha, phones, start) -> None:
    await start()
    readme = (Path(__file__).parents[1] / "README.md").read_text(encoding="utf-8")
    documented = set(re.findall(r"button\.[a-z_{}]+", readme))
    assert documented == set(ha.states.async_entity_ids("button"))


# --- the entities and the phones follow the same rule -----------------------------------

def around(*types: str) -> list[dict]:
    """One place of each type, all at the same spot."""
    return [
        {**SHELTERS[0], "osm_id": f"node/{t}", "name": t, "shelter_type": t} for t in types
    ]


def recommended(hass) -> tuple[str, list[str]]:
    return hass.states.get(NEAREST).state, alert(hass).attributes["rated_for"]


async def test_entities_and_phones_agree_before_during_and_after(ha, phones, start, overpass) -> None:
    overpass.return_value = around("civic", "bunker", "open_space")
    await start()
    assert recommended(ha) == ("bunker", THREAT_TYPES)
    # The list never changes: only the alert does.
    for threat, best in (("earthquake", "open_space"), ("flood", "civic"), ("attack", "bunker")):
        await service(ha, "trigger_alert", threat_type=threat)
        assert recommended(ha) == (best, [threat])
        assert f"Abri: {best} ({SHELTER_LABELS_FR[best]})\n" in phones.of("alice")[-1]["message"]
        distance = ha.states.get("sensor.alice_shelter_distance").state
        eta = ha.states.get("sensor.alice_shelter_eta").state
        assert f"Distance: {distance}m - ETA: {eta} min" in phones.of("alice")[-1]["message"]
    await service(ha, "trigger_alert", threat_type="earthquake")
    await service(ha, "cancel_alert")
    assert recommended(ha) == ("bunker", THREAT_TYPES)


async def test_flood_with_only_underground_places(ha, phones, start, overpass) -> None:
    overpass.return_value = around("subway", "bunker", "underground_parking")
    await start()
    assert ha.states.get(NEAREST).state == "bunker"
    await service(ha, "trigger_alert", threat_type="flood")
    assert phones.of("alice")[0]["message"] == (
        "ALERTE FLOOD\nAucun abri adapté connu pour votre position.\n"
        "Suivez les consignes des autorités."
    )
    assert "url" not in phones.of("alice")[0]["data"]
    assert ha.states.get(NEAREST).state == "unknown"
    assert ha.states.get("sensor.alice_shelter_distance").state == "unknown"


@pytest.mark.parametrize(("where", "enabled", "best"), [
    ("data", ["earthquake"], "open_space"),
    ("options", ["earthquake"], "open_space"),
    ("data", [], "bunker"),
])
async def test_the_enabled_threats_are_read_from_the_entry(
    ha, phones, overpass, where, enabled, best,
) -> None:
    overpass.return_value = around("civic", "bunker", "open_space")
    saved = {"data": {CONF_PERSONS: [ALICE]}, "options": {}}
    saved[where][CONF_ENABLED_THREATS] = enabled
    entry = MockConfigEntry(domain=DOMAIN, **saved)
    entry.add_to_hass(ha)
    await ha.config_entries.async_setup(entry.entry_id)
    await ha.async_block_till_done(wait_background_tasks=True)
    assert recommended(ha) == (best, enabled or THREAT_TYPES)


async def test_an_alert_does_not_wait_for_an_ordinary_search(ha, phones, start, overpass) -> None:
    overpass.return_value = around("bunker", "open_space")
    entry = await start()
    data = ha.data[DOMAIN][entry.entry_id]
    stuck = asyncio.Event()

    async def _routes(lat, lon, candidates, urgent=False):
        if not urgent:
            await stuck.wait()
        return {c["id"]: RouteResult(100, 60, "osrm") for c in candidates}

    with patch.object(data["routing_service"], "async_get_routes_batch", _routes):
        data["coordinator"].async_set_updated_data(list(data["coordinator"].data))
        data["dispatcher"].trigger("earthquake")
        for _ in range(20):
            await asyncio.sleep(0)
        assert ha.states.get(NEAREST).state == "open_space"
        # The end of the ordinary search must not bring its answer back.
        stuck.set()
        await ha.async_block_till_done()
        assert ha.states.get(NEAREST).state == "open_space"


async def test_the_previous_place_disappears_while_routes_are_awaited(
    ha, phones, start, overpass,
) -> None:
    overpass.return_value = around("bunker", "open_space")
    entry = await start()
    data = ha.data[DOMAIN][entry.entry_id]
    answer = asyncio.Event()

    async def _routes(lat, lon, candidates, urgent=False):
        await answer.wait()
        return {c["id"]: RouteResult(100, 60, "osrm") for c in candidates}

    assert ha.states.get(NEAREST).state == "bunker"
    with patch.object(data["routing_service"], "async_get_routes_batch", _routes):
        data["dispatcher"].trigger("earthquake")
        assert ha.states.get(NEAREST).state == "unknown"
        answer.set()
        await ha.async_block_till_done()
    assert ha.states.get(NEAREST).state == "open_space"


async def test_a_confirmation_does_not_start_the_search_again(ha, phones, start) -> None:
    entry = await start()
    await press(ha, "trigger_alert")
    coordinator = ha.data[DOMAIN][entry.entry_id]["alert_coordinator"]
    with patch.object(coordinator, "get_recommended_shelter", AsyncMock()) as search:
        await service(ha, "confirm_safe", person=ALICE)
    search.assert_not_called()
    assert ha.states.get(NEAREST).state == "Abri"


def north(metres: float) -> dict:
    return {**HOME, "latitude": HOME["latitude"] + metres / 111_195}


def spot(name: str, metres: float, shelter_type: str = "civic") -> dict:
    return {**SHELTERS[0], "osm_id": f"node/{name}", "name": name, **north(metres),
            "shelter_type": shelter_type}


def assert_same_place(hass, phones, name: str) -> None:
    """The map and the last notification of Alice both show this place."""
    message = phones.of("alice")[-1]["message"]
    values = [
        hass.states.get(f"sensor.alice_shelter_{key}").state
        for key in ("nearest", "distance", "eta")
    ]
    assert values[0] == name
    assert f"Abri: {name} (" in message
    assert f"Distance: {values[1]}m - ETA: {values[2]} min" in message


async def test_same_place_after_a_move_before_the_reminder(
    ha, phones, start, overpass, freezer,
) -> None:
    overpass.return_value = [spot("sud", 0), spot("nord", 2000)]
    await start()
    await press(ha, "trigger_alert")
    assert_same_place(ha, phones, "sud")
    await move(ha, north(2000))
    await advance(ha, freezer, 4)
    assert_same_place(ha, phones, "sud")  # like the phone, until the reminder
    await advance(ha, freezer, 1.1)
    assert len(phones.of("alice")) == 2
    assert_same_place(ha, phones, "nord")


async def test_same_place_when_the_routes_come_with_the_reminder(
    ha, phones, start, overpass, freezer,
) -> None:
    overpass.return_value = [spot("rive", 200), spot("pont", 400)]
    entry = await start()
    answering = False

    async def _routes(lat, lon, candidates, urgent=False):
        if not answering:
            freezer.tick(2.6)  # over ROUTING_TIMEOUT_S
            await asyncio.Event().wait()
        return {
            c["id"]: RouteResult(*((3000, 2400) if c["name"] == "rive" else (450, 330)), "osrm")
            for c in candidates
        }

    routing = ha.data[DOMAIN][entry.entry_id]["routing_service"]
    with patch.object(routing, "async_get_routes_batch", _routes):
        await press(ha, "trigger_alert")
        assert_same_place(ha, phones, "rive")
        answering = True
        await advance(ha, freezer, 5.1)
        assert len(phones.of("alice")) == 2
        assert_same_place(ha, phones, "pont")


async def test_same_place_when_routing_raises(ha, phones, start, overpass, freezer, caplog) -> None:
    overpass.return_value = [spot("sud", 0), spot("nord", 2000)]
    entry = await start()
    routing = ha.data[DOMAIN][entry.entry_id]["routing_service"]
    failure = AsyncMock(side_effect=RuntimeError("somewhere"))
    with patch.object(routing, "async_get_routes_batch", failure):
        await press(ha, "trigger_alert")
        assert_same_place(ha, phones, "sud")
        ha.states.async_set(ALICE, "not_home", north(2000))
        await advance(ha, freezer, 5.1)
        assert len(phones.of("alice")) == 2
        assert_same_place(ha, phones, "nord")
    assert "RuntimeError" in caplog.text and "somewhere" not in caplog.text


async def test_the_map_does_not_wait_for_the_phones(ha, phones, start, overpass, freezer) -> None:
    overpass.return_value = [spot("sud", 0), spot("nord", 2000)]
    await start()
    await press(ha, "trigger_alert")
    ha.services.async_remove("notify", "mobile_app_alice")  # a place even without a phone
    phones.gates["bob"] = gate = asyncio.Event()
    ha.states.async_set(ALICE, "not_home", north(2000))
    freezer.tick(timedelta(minutes=5.1))
    async_fire_time_changed(ha, dt_util.utcnow())
    for _ in range(20):
        await asyncio.sleep(0)
    shown, received = ha.states.get(NEAREST).state, len(phones.of("bob"))
    gate.set()
    await ha.async_block_till_done()
    assert (shown, received) == ("nord", 1)


async def test_one_search_per_person_when_an_alert_starts(ha, phones, start) -> None:
    entry = await start()
    coordinator = ha.data[DOMAIN][entry.entry_id]["alert_coordinator"]
    search = AsyncMock(wraps=coordinator.get_recommended_shelter)
    with patch.object(coordinator, "get_recommended_shelter", search):
        await press(ha, "trigger_alert")
    assert [c.args[0] for c in search.await_args_list].count(ALICE) == 1


async def test_a_list_that_comes_during_an_alert_gives_a_place(ha, phones, start, overpass) -> None:
    overpass.return_value = []
    entry = await start()
    await press(ha, "trigger_alert")
    assert ha.states.get(NEAREST).state == "unknown"
    ha.data[DOMAIN][entry.entry_id]["coordinator"].async_set_updated_data([spot("sud", 0)])
    await ha.async_block_till_done()
    assert ha.states.get(NEAREST).state == "sud"


async def test_someone_located_during_an_alert_gets_a_place(ha, phones, start) -> None:
    entry = await start()
    await press(ha, "trigger_alert")
    # Not through the shelter list, which has its own listener.
    ha.data[DOMAIN][entry.entry_id]["coordinator"]._unlocated.clear()
    ha.states.async_set(BOB, "not_home", HOME)
    await ha.async_block_till_done()
    assert ha.states.get("sensor.bob_shelter_nearest").state == "Abri"


async def move(hass, position: dict) -> None:
    hass.states.async_set(ALICE, "not_home", position)
    await hass.async_block_till_done()


async def test_the_sensors_follow_someone_who_moves(ha, phones, start, overpass, freezer) -> None:
    overpass.return_value = [spot("sud", 0), spot("nord", 2000)]
    entry = await start()
    server = Server(lambda url: table(*[777] * url.count(";")))
    routing = ha.data[DOMAIN][entry.entry_id]["routing_service"]
    routing.enabled, routing.session = True, server
    with (
        patch(f"{PKG}.routing._PUBLIC_GATES", {}),
        patch(f"{PKG}.routing.PUBLIC_INTERVAL_S", 0.01),
    ):
        await move(ha, north(50))
        await advance(ha, freezer, 1)
        assert server.calls == []
        await move(ha, north(150))
        await advance(ha, freezer, 1)
        assert len(server.calls) == 1  # for the three sensors
        # A phone on the move: one search, from the last position.
        for metres in range(300, 2100, 100):
            await move(ha, north(metres))
        assert len(server.calls) == 1
        await advance(ha, freezer, 1)
        assert len(server.calls) == 2
        assert f"/{HOME['longitude']},{round(north(2000)['latitude'], 6)};" in server.calls[1]
        # Coming back at once needs nothing.
        await move(ha, north(1000))
        await move(ha, north(2000))
        # Without a position, the last place stays.
        ha.states.async_set(ALICE, "unknown")
        await advance(ha, freezer, 1)
        assert len(server.calls) == 2
        assert ha.states.get(NEAREST).state != "unknown"


async def test_the_star_moves_to_the_new_town(ha, phones, start, overpass, freezer) -> None:
    overpass.return_value = [spot("sud", 0), spot("nord", 90_000)]
    entry = await start()
    assert ha.states.get(NEAREST).state == "sud"
    await move(ha, north(90_000))
    await advance(ha, freezer, 1)
    assert ha.states.get(NEAREST).state == "nord"
    await move(ha, HOME)  # a search is planned
    assert await ha.config_entries.async_unload(entry.entry_id)
    await advance(ha, freezer, 1)
    assert ha.states.get(NEAREST).state == "unavailable"


def shown(hass) -> list[str]:
    return [
        hass.states.get(f"sensor.alice_shelter_{key}").state
        for key in ("nearest", "distance", "eta")
    ]


@pytest.mark.parametrize("reminders", [0, 1])
async def test_the_map_follows_a_move_after_the_last_reminder(
    ha, phones, start, overpass, freezer, reminders,
) -> None:
    overpass.return_value = [spot("sud", 0), spot("nord", 2000)]
    await start(max_re_notifications=reminders)
    await press(ha, "trigger_alert")
    await advance(ha, freezer, 5.1)
    assert len(phones.of("alice")) == 1 + reminders
    assert shown(ha) == ["sud", "0", "0.0"]
    await move(ha, north(50))
    await advance(ha, freezer, 1)
    assert shown(ha) == ["sud", "0", "0.0"]
    await move(ha, north(1916))
    assert shown(ha)[0] == "sud"  # not at every step of a moving phone
    await advance(ha, freezer, 1)
    assert shown(ha) == ["nord", "84", "1.0"]
    await move(ha, HOME)
    await advance(ha, freezer, 1)
    assert shown(ha) == ["sud", "0", "0.0"]
    assert len(phones.of("alice")) == 1 + reminders


async def test_the_map_follows_someone_safe_who_had_moved(ha, phones, start, overpass, freezer) -> None:
    overpass.return_value = [spot("sud", 0), spot("nord", 2000)]
    await start()
    await press(ha, "trigger_alert")
    await move(ha, north(2000))
    await advance(ha, freezer, 1)
    assert shown(ha)[0] == "sud"  # a reminder will tell the phone
    await service(ha, "confirm_safe", person=ALICE)
    await advance(ha, freezer, 1)
    assert shown(ha)[0] == "nord"
    assert len(phones.of("alice")) == 1


@pytest.mark.parametrize(("reminders", "expected"), [(0, "nouveau"), (1, "sud")])
async def test_a_new_list_during_an_alert(ha, phones, start, overpass, reminders, expected) -> None:
    overpass.return_value = [spot("sud", 200)]
    entry = await start(max_re_notifications=reminders)
    await press(ha, "trigger_alert")
    ha.data[DOMAIN][entry.entry_id]["coordinator"].async_set_updated_data([spot("nouveau", 0)])
    await ha.async_block_till_done()
    assert shown(ha)[0] == expected
    assert len(phones.of("alice")) == 1


async def test_a_new_list_does_not_remove_the_place_of_someone_no_longer_located(
    ha, phones, start, overpass,
) -> None:
    overpass.return_value = [spot("sud", 200)]
    entry = await start(max_re_notifications=0)
    await press(ha, "trigger_alert")
    ha.states.async_set(ALICE, "unknown")
    ha.data[DOMAIN][entry.entry_id]["coordinator"].async_set_updated_data([spot("nouveau", 0)])
    await ha.async_block_till_done()
    assert shown(ha)[0] == "sud"
    await move(ha, HOME)  # located again, at the same place
    assert shown(ha)[0] == "nouveau"


async def test_a_new_list_keeps_a_place_found_by_the_sensors_too(
    ha, phones, start, overpass, freezer,
) -> None:
    overpass.return_value = [spot("sud", 0), spot("nord", 2000)]
    entry = await start(max_re_notifications=0)
    coordinator = ha.data[DOMAIN][entry.entry_id]["coordinator"]
    await press(ha, "trigger_alert")
    await move(ha, north(2000))
    await advance(ha, freezer, 1)
    assert shown(ha)[0] == "nord"
    ha.states.async_set(ALICE, "unknown")
    coordinator.async_set_updated_data([spot("nouveau", 0)])
    await ha.async_block_till_done()
    assert shown(ha)[0] == "nord"
    # It was chosen for that alert only.
    await service(ha, "trigger_alert", threat_type="flood")
    assert shown(ha)[0] == "unknown"


@pytest.mark.parametrize(("options", "mode"), [
    ({}, "walking"),
    ({"default_travel_mode": "driving"}, "driving"),
    ({"default_travel_mode": "driving", "osrm_transport_mode": "walking"}, "walking"),
    ({"osrm_transport_mode": "driving"}, "driving"),
])
async def test_the_estimate_uses_the_travel_mode_of_the_options(
    ha, phones, start, overpass, options, mode,
) -> None:
    overpass.return_value = [spot("nord", 2490)]
    await start(**options)
    assert shown(ha) == ["nord", "2490", {"walking": "29.6", "driving": "5.0"}[mode]]


async def test_nothing_is_stored_for_someone_safe_during_the_search(
    ha, phones, start, overpass, freezer,
) -> None:
    overpass.return_value = [spot("sud", 0), spot("nord", 2000)]
    entry = await start()
    await press(ha, "trigger_alert")
    data = ha.data[DOMAIN][entry.entry_id]
    first = data["alert_coordinator"].found_place(ALICE)
    await move(ha, north(2000))
    answer, asked = asyncio.Event(), asyncio.Event()

    async def _routes(lat, lon, candidates, urgent=False):
        asked.set()
        await answer.wait()
        return {c["id"]: RouteResult(100, 60, "osrm") for c in candidates}

    with patch.object(data["routing_service"], "async_get_routes_batch", _routes):
        freezer.tick(timedelta(minutes=5.1))
        async_fire_time_changed(ha, dt_util.utcnow())
        await asked.wait()
        data["dispatcher"].confirm_safe(ALICE)
        answer.set()
        await ha.async_block_till_done()
    assert first is not None
    assert data["alert_coordinator"].found_place(ALICE) is first
    assert len(phones.of("alice")) == 1


async def test_a_move_during_an_alert_without_any_place(ha, phones, start, overpass, freezer) -> None:
    overpass.return_value = [spot("cave", 0, "bunker"), spot("nord", 90_000, "school")]
    await start()
    await service(ha, "trigger_alert", threat_type="flood")
    assert shown(ha) == ["unknown"] * 3
    await move(ha, north(90_000))
    await advance(ha, freezer, 1)
    assert shown(ha)[0] == "nord"
    assert len(phones.of("alice")) == 1


async def test_a_failed_search_does_not_keep_the_previous_place(ha, phones, start, caplog) -> None:
    entry = await start()
    assert ha.states.get(NEAREST).state == "Abri"
    coordinator = ha.data[DOMAIN][entry.entry_id]["alert_coordinator"]
    with patch.object(coordinator, "get_recommended_shelter", AsyncMock(side_effect=KeyError("x"))):
        await press(ha, "trigger_alert")
    assert ha.states.get(NEAREST).state == "unknown"
