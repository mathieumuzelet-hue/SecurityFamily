# ruff: noqa: F811
"""The setup and options forms, in a real Home Assistant core."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any
from unittest.mock import patch

import aiohttp
import pytest
import voluptuous as vol
import voluptuous_serialize
from homeassistant.config_entries import SOURCE_USER
from homeassistant.data_entry_flow import FlowResultType, InvalidData
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.selector import SelectSelector

from custom_components.shelter_finder.const import (
    DOMAIN,
    OSRM_PUBLIC_URLS,
    SEVERITY_LEVELS,
    THREAT_TYPES,
)
from tests.fakes import FakeResponse, FakeSession, geo, vigilance
from tests.test_setup_entry import PKG, ha, overpass, setup  # noqa: F401

KEY = "not-a-real-key"
PAGES = ["persons", "alerts", "devices", "search", "advanced"]
PEOPLE = ["person.alice", "person.gone"]
FOLDER = Path(__file__).parents[1] / "custom_components" / DOMAIN
OWN_OSRM = "http://osrm.local:5000/"

# Every option, with values that the friendlier units could damage.
SAVED = {
    "provider_meteo_france": False,
    "meteo_france_api_key": KEY,
    "provider_min_severity": "extreme",
    "provider_auto_cancel": False,
    "re_notification_interval": 7,
    "max_re_notifications": 0,
    "tts_enabled": True,
    "tts_media_players": ["media_player.gone", "group.speakers"],
    "tts_volume": 1 / 3,
    "search_radius": 1234,
    "adaptive_radius": False,
    "osrm_enabled": True,
    "osrm_transport_mode": "driving",
    "enabled_threats": ["storm", "flood"],
    "department": "2A",
    "provider_poll_interval": 91,
    "cache_ttl": 13,
    "tts_service": "tts.google_translate_say",
    "osrm_mode": "self_hosted",
    "osrm_url": OWN_OSRM,
    "overpass_url": "https://overpass.example.org/api/interpreter",
    "custom_osm_tags": "amenity=shelter,building=bunker",
    "adaptive_radius_max": 9000,  # in no page
    "from_the_future": None,
}


@pytest.fixture
def meteo():
    """The Meteo-France answer to the key check, changeable by the test."""
    session = FakeSession(DPVigilance=vigilance("2026-07-14_heat_red"))
    with patch(f"{PKG}.config_flow.async_get_clientsession", return_value=session):
        yield session


def fields(result) -> list[dict[str, Any]]:
    """The form as sent to the browser."""
    return json.loads(json.dumps(voluptuous_serialize.convert(
        result["data_schema"], custom_serializer=cv.custom_serializer,
    )))


def shown(result) -> dict[str, Any]:
    """What the browser sends back when nothing is touched."""
    values = {}
    for field in fields(result):
        value = field.get("default", (field.get("description") or {}).get("suggested_value"))
        if value is not None:
            values[field["name"]] = value
    return values


async def open_page(hass, entry, page: str):
    menu = await hass.config_entries.options.async_init(entry.entry_id)
    assert menu["type"] is FlowResultType.MENU
    assert menu["menu_options"] == PAGES
    result = await hass.config_entries.options.async_configure(
        menu["flow_id"], {"next_step_id": page},
    )
    assert (result["type"], result["step_id"]) == (FlowResultType.FORM, page)
    return result


async def submit(hass, form, clear: tuple[str, ...] = (), **changes):
    values = {k: v for k, v in {**shown(form), **changes}.items() if k not in clear}
    result = await hass.config_entries.options.async_configure(form["flow_id"], values)
    await hass.async_block_till_done()
    return result


async def edit(hass, entry, page: str, clear: tuple[str, ...] = (), **changes):
    return await submit(hass, await open_page(hass, entry, page), clear, **changes)


# --- every page -------------------------------------------------------------

@pytest.mark.parametrize("page", PAGES)
@pytest.mark.parametrize("severity", SEVERITY_LEVELS)
async def test_saving_an_untouched_page_changes_nothing(ha, meteo, page, severity) -> None:
    saved = {**SAVED, "provider_min_severity": severity, "persons": PEOPLE}
    entry = await setup(ha, saved, data={})
    result = await edit(ha, entry, page)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert dict(entry.options) == saved


@pytest.mark.parametrize("page", PAGES)
async def test_values_outside_of_the_range_do_not_block_the_page(ha, meteo, page) -> None:
    saved = {
        **SAVED, "search_radius": 100, "cache_ttl": 500, "provider_poll_interval": 5,
        "re_notification_interval": 90, "max_re_notifications": 40, "persons": PEOPLE,
    }
    entry = await setup(ha, saved, data={})
    await edit(ha, entry, page)
    assert dict(entry.options) == saved


@pytest.mark.parametrize("page", PAGES)
async def test_every_page_works_without_any_option(ha, meteo, page) -> None:
    entry = await setup(ha, data={"persons": PEOPLE})
    assert (await edit(ha, entry, page))["type"] is FlowResultType.CREATE_ENTRY
    assert None not in entry.options.values()
    assert ha.data[DOMAIN][entry.entry_id]["coordinator"].search_radius == 2000


async def test_a_page_keeps_what_was_saved_since_it_was_opened(ha) -> None:
    entry = await setup(ha)
    form = await open_page(ha, entry, "search")
    await edit(ha, entry, "devices", max_re_notifications=9)
    await submit(ha, form, search_radius=3)
    assert entry.options["max_re_notifications"] == 9
    assert entry.options["search_radius"] == 3000


async def test_saving_clears_the_removed_georisques_source(ha) -> None:
    entry = await setup(ha, {"provider_georisques": True, "unknown": 1})
    await edit(ha, entry, "search")
    assert "provider_georisques" not in entry.options
    assert entry.options["unknown"] == 1


# --- menu -------------------------------------------------------------------

async def status(hass, entry) -> str:
    menu = await hass.config_entries.options.async_init(entry.entry_id)
    return menu["description_placeholders"]["status"]


@pytest.mark.parametrize(("options", "expected"), [
    ({}, "désactivées"),
    ({"meteo_france_api_key": KEY}, "désactivées"),
    ({"provider_meteo_france": True}, "clé Météo-France absente"),
    ({"provider_meteo_france": True, "meteo_france_api_key": " "}, "clé Météo-France absente"),
])
async def test_menu_tells_the_state_of_the_alerts(ha, options, expected) -> None:
    ha.config.language = "fr"
    assert expected in await status(ha, await setup(ha, options))


@pytest.mark.parametrize(("answer", "expected"), [
    (vigilance("2026-07-14_heat_red"), "la dernière vérification a réussi"),
    (FakeResponse(status=401), "clé refusée"),
    (FakeResponse(status=500), "en panne"),
])
async def test_menu_uses_what_the_source_answered(ha, freezer, answer, expected) -> None:
    freezer.move_to("2026-07-14T21:30:00Z")
    ha.config.language = "fr"
    session = FakeSession(geo=geo("paris"), DPVigilance=answer)
    with patch(f"{PKG}.async_get_clientsession", return_value=session):
        entry = await setup(ha, {"provider_meteo_france": True, "meteo_france_api_key": KEY})
        await ha.async_block_till_done(wait_background_tasks=True)
        assert expected in await status(ha, entry)
        # Not running: nothing is known any more.
        await ha.config_entries.async_unload(entry.entry_id)
        assert "pas encore de réponse" in await status(ha, entry)


# --- followed people ----------------------------------------------------------

async def test_the_people_are_those_of_the_first_setup_then_of_the_options(ha) -> None:
    ha.states.async_set("person.new", "home")  # not followed: must not be suggested
    entry = await setup(ha, {"cache_ttl": 5}, data={"persons": PEOPLE, "language": "fr"})
    form = await open_page(ha, entry, "persons")
    assert shown(form) == {"persons": PEOPLE}
    result = await submit(ha, form, persons=["person.new"])
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert dict(entry.options) == {"cache_ttl": 5, "persons": ["person.new"]}
    assert dict(entry.data) == {"persons": PEOPLE, "language": "fr"}
    assert shown(await open_page(ha, entry, "persons")) == {"persons": ["person.new"]}


@pytest.mark.parametrize("typed", [{}, {"persons": []}])
async def test_at_least_one_person_is_needed(ha, typed) -> None:
    entry = await setup(ha, {"cache_ttl": 5}, data={"persons": PEOPLE})
    form = await open_page(ha, entry, "persons")
    for _ in range(2):  # insisting changes nothing
        form = await ha.config_entries.options.async_configure(form["flow_id"], typed)
        assert (form["type"], form["step_id"]) == (FlowResultType.FORM, "persons")
        assert form["errors"] == {"persons": "persons_required"}
        assert shown(form) == {"persons": []}  # the old choice does not come back
        assert dict(entry.options) == {"cache_ttl": 5}
    # The same form can then be corrected.
    await submit(ha, form, persons=["person.alice"])
    assert dict(entry.options) == {"cache_ttl": 5, "persons": ["person.alice"]}


# --- automatic alerts ---------------------------------------------------------

async def test_a_good_key_is_checked_cleaned_and_saved(ha, meteo) -> None:
    entry = await setup(ha, {"cache_ttl": 5})
    key = "x" * 1500
    result = await edit(
        ha, entry, "alerts",
        provider_meteo_france=True, meteo_france_api_key=f"  {key[:700]}\r\n {key[700:]} \n",
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert dict(entry.options) == {
        "cache_ttl": 5, "provider_meteo_france": True, "meteo_france_api_key": key,
        "provider_min_severity": "severe", "provider_auto_cancel": True,
    }
    [(_, request)] = meteo.calls
    assert request["headers"]["apikey"] == key
    assert request["timeout"].total <= 5


@pytest.mark.parametrize("code", [401, 403])
async def test_a_refused_key_is_not_saved_and_stays_in_the_form(ha, meteo, caplog, code) -> None:
    meteo.answers["DPVigilance"] = FakeResponse(status=code)
    entry = await setup(ha, {"meteo_france_api_key": "old"})
    result = await edit(
        ha, entry, "alerts", provider_meteo_france=True, meteo_france_api_key=KEY,
        provider_min_severity="extreme", provider_auto_cancel=False,
    )
    assert result["errors"] == {"meteo_france_api_key": "api_key_rejected"}
    assert shown(result) == {
        "provider_meteo_france": True, "meteo_france_api_key": KEY,
        "provider_min_severity": "extreme", "provider_auto_cancel": False,
    }
    assert dict(entry.options) == {"meteo_france_api_key": "old"}
    assert KEY not in caplog.text

    # The same form can then be corrected.
    meteo.answers["DPVigilance"] = vigilance("2026-07-14_heat_red")
    assert (await submit(ha, result))["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["meteo_france_api_key"] == KEY


@pytest.mark.parametrize("answer", [
    FakeResponse(status=503), FakeResponse(status=429), FakeResponse(text="<html>"),
    TimeoutError(), aiohttp.ClientError(f"apikey: {KEY}"), OSError(),
])
async def test_an_unchecked_key_is_saved_with_a_warning(ha, meteo, caplog, answer) -> None:
    meteo.answers["DPVigilance"] = answer
    entry = await setup(ha, {"cache_ttl": 5})
    result = await edit(
        ha, entry, "alerts", provider_meteo_france=True, meteo_france_api_key=KEY,
    )
    assert (result["type"], result["step_id"]) == (FlowResultType.FORM, "key_unchecked")
    # Already saved, even if the window is closed now.
    saved = dict(entry.options)
    assert saved["meteo_france_api_key"] == KEY
    assert saved["cache_ttl"] == 5
    assert (await submit(ha, result))["type"] is FlowResultType.CREATE_ENTRY
    assert dict(entry.options) == saved
    assert KEY not in caplog.text


@pytest.mark.parametrize("typed", [None, "", "  \n"])
async def test_alerts_without_a_key_are_refused(ha, meteo, typed) -> None:
    entry = await setup(ha, {"meteo_france_api_key": KEY})
    form = await open_page(ha, entry, "alerts")
    if typed is None:
        result = await submit(ha, form, ("meteo_france_api_key",), provider_meteo_france=True)
    else:
        result = await submit(
            ha, form, provider_meteo_france=True, meteo_france_api_key=typed,
        )
    assert result["errors"] == {"meteo_france_api_key": "api_key_required"}
    assert "meteo_france_api_key" not in shown(result)  # the old key does not come back
    assert dict(entry.options) == {"meteo_france_api_key": KEY}
    assert not meteo.calls


async def test_key_is_erased_and_never_checked_when_alerts_are_off(ha, meteo) -> None:
    entry = await setup(ha, {"provider_meteo_france": True, "meteo_france_api_key": KEY})
    await edit(ha, entry, "alerts", ("meteo_france_api_key",), provider_meteo_france=False)
    assert "meteo_france_api_key" not in entry.options
    await edit(ha, entry, "alerts", meteo_france_api_key="new")
    assert entry.options["meteo_france_api_key"] == "new"
    assert not meteo.calls


def choices(result, name: str) -> list[str]:
    field = next(f for f in fields(result) if f["name"] == name)
    return field["selector"]["select"]["options"]


@pytest.mark.parametrize(("saved", "expected"), [
    ({}, ["severe", "extreme"]),
    ({"provider_min_severity": "extreme"}, ["severe", "extreme"]),
    ({"provider_min_severity": "moderate"}, ["severe", "extreme", "moderate"]),
    ({"provider_min_severity": "minor"}, ["severe", "extreme", "minor"]),
])
async def test_old_severities_are_only_shown_to_those_who_have_them(
    ha, meteo, saved, expected,
) -> None:
    form = await open_page(ha, await setup(ha, saved), "alerts")
    assert choices(form, "provider_min_severity") == expected
    # Still there after an error on another field.
    form = await submit(
        ha, form, provider_meteo_france=True, provider_min_severity="severe",
    )
    assert form["errors"]
    assert choices(form, "provider_min_severity") == expected


# --- phones and speakers --------------------------------------------------------

async def test_volume_is_a_percentage_and_speakers_can_be_emptied(ha) -> None:
    entry = await setup(ha, SAVED)
    form = await open_page(ha, entry, "devices")
    assert shown(form)["tts_volume"] == 33.333333
    await submit(ha, form, ("tts_media_players",), tts_volume=29, max_re_notifications=4.0)
    assert entry.options["tts_volume"] == 0.29
    assert repr(entry.options["max_re_notifications"]) == "4"
    assert "tts_media_players" not in entry.options
    await edit(ha, entry, "devices", tts_media_players=["media_player.kitchen"])
    assert entry.options["tts_media_players"] == ["media_player.kitchen"]


# --- shelter search ---------------------------------------------------------------

@pytest.mark.parametrize(("options", "data", "expected"), [
    ({"enabled_threats": ["flood"]}, {"enabled_threats": ["storm"]}, ["flood"]),
    ({}, {"enabled_threats": ["storm"]}, ["storm"]),
    ({}, {}, THREAT_TYPES),
])
async def test_search_page_shows_the_current_threats(ha, options, data, expected) -> None:
    entry = await setup(ha, options)
    ha.config_entries.async_update_entry(entry, data={**entry.data, **data})
    await ha.async_block_till_done()
    form = await open_page(ha, entry, "search")
    assert shown(form)["enabled_threats"] == expected
    assert choices(form, "enabled_threats") == THREAT_TYPES


@pytest.mark.parametrize(("saved", "expected"), [
    (["flood", "zombies", "storm"], ["storm", "flood"]), (["zombies"], THREAT_TYPES),
])
async def test_an_unknown_saved_threat_does_not_block_the_page(ha, saved, expected) -> None:
    entry = await setup(ha, {"enabled_threats": saved})
    await edit(ha, entry, "search", search_radius=3)
    assert entry.options["enabled_threats"] == expected


async def test_chosen_threats_are_saved_and_used_at_once(ha) -> None:
    entry = await setup(ha, {"max_re_notifications": 9})
    await edit(ha, entry, "search", enabled_threats=["earthquake", "flood"])
    assert entry.options["enabled_threats"] == ["earthquake", "flood"]
    assert entry.options["max_re_notifications"] == 9
    alerts = ha.data[DOMAIN][entry.entry_id]["alert_coordinator"]
    assert alerts.enabled_threats == ["earthquake", "flood"]


@pytest.mark.parametrize("url", [None, OSRM_PUBLIC_URLS["walking"]])
@pytest.mark.parametrize("mode", ["walking", "driving"])
async def test_the_travel_mode_of_the_first_setup_is_kept(ha, mode, url) -> None:
    entry = await setup(ha, {"osrm_url": url} if url else {})
    ha.config_entries.async_update_entry(
        entry, data={**entry.data, "default_travel_mode": mode},
    )
    await ha.async_block_till_done()
    form = await open_page(ha, entry, "search")
    assert shown(form)["osrm_transport_mode"] == mode
    await submit(ha, form)
    data = ha.data[DOMAIN][entry.entry_id]
    assert data["alert_coordinator"].travel_mode == mode
    # The public servers only know one way of travelling each.
    assert data["routing_service"].url == OSRM_PUBLIC_URLS[mode]
    assert data["routing_service"].transport_mode == {"walking": "foot"}.get(mode, mode)


async def test_the_travel_mode_of_the_options_wins(ha) -> None:
    entry = await setup(ha, {"default_travel_mode": "driving", "osrm_transport_mode": "walking"})
    form = await open_page(ha, entry, "search")
    assert shown(form)["osrm_transport_mode"] == "walking"


async def test_at_least_one_threat_is_needed(ha) -> None:
    entry = await setup(ha, {"enabled_threats": ["flood"]})
    result = await edit(ha, entry, "search", enabled_threats=[], search_radius=3)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"enabled_threats": "threats_required"}
    # What was typed stays in the form, nothing is saved.
    assert shown(result)["enabled_threats"] == []
    assert shown(result)["search_radius"] == 3
    assert dict(entry.options) == {"enabled_threats": ["flood"]}


async def test_distance_is_in_kilometers_and_stored_in_meters(ha) -> None:
    entry = await setup(ha)
    form = await open_page(ha, entry, "search")
    assert shown(form)["search_radius"] == 2
    await submit(ha, form, search_radius=2.3)
    assert repr(entry.options["search_radius"]) == "2300"
    with pytest.raises(InvalidData):
        await edit(ha, entry, "search", search_radius=0.4)


@pytest.mark.parametrize(("url", "expected"), [
    (None, OSRM_PUBLIC_URLS["driving"]),
    (OSRM_PUBLIC_URLS["walking"], OSRM_PUBLIC_URLS["driving"]),
    (OWN_OSRM, OWN_OSRM.rstrip("/")),
])
async def test_travel_mode_leads_to_the_right_server(ha, url, expected) -> None:
    entry = await setup(ha, {"osrm_url": url} if url else {})
    await edit(ha, entry, "search", osrm_enabled=True, osrm_transport_mode="driving")
    routing = ha.data[DOMAIN][entry.entry_id]["routing_service"]
    assert (routing.enabled, routing.url, routing.transport_mode) == (True, expected, "driving")
    if url == OWN_OSRM:
        assert entry.options["osrm_url"] == OWN_OSRM


# --- advanced -----------------------------------------------------------------------

async def test_emptied_advanced_fields_disappear(ha) -> None:
    entry = await setup(ha, SAVED)
    cleared = ("department", "tts_service", "overpass_url", "custom_osm_tags")
    await edit(ha, entry, "advanced", cleared)
    assert dict(entry.options) == {k: v for k, v in SAVED.items() if k not in cleared}


async def test_department_is_normalized_or_refused(ha) -> None:
    entry = await setup(ha)
    form = await edit(ha, entry, "advanced", department="Paris", cache_ttl=48)
    assert form["errors"] == {"department": "invalid_department"}
    assert (shown(form)["department"], shown(form)["cache_ttl"]) == ("Paris", 48)
    assert not entry.options
    await submit(ha, form, department=" 2a")
    assert (entry.options["department"], entry.options["cache_ttl"]) == ("2A", 48)


async def test_own_route_server_then_back_to_the_public_one(ha) -> None:
    entry = await setup(ha, {"osrm_transport_mode": "driving"})
    await edit(ha, entry, "advanced", osrm_mode="self_hosted", osrm_url=f" {OWN_OSRM} ")
    assert (entry.options["osrm_mode"], entry.options["osrm_url"]) == ("self_hosted", OWN_OSRM)
    await edit(ha, entry, "advanced", osrm_mode="public")
    assert entry.options["osrm_mode"] == "public"
    assert entry.options["osrm_url"] == OSRM_PUBLIC_URLS["driving"]


@pytest.mark.parametrize(("changes", "errors"), [
    ({"osrm_mode": "self_hosted"}, {"osrm_url": "osrm_url_required"}),
    ({"osrm_mode": "self_hosted", "osrm_url": "osrm.local:5000"}, {"osrm_url": "osrm_url_required"}),
    ({"osrm_mode": "self_hosted", "osrm_url": "http://[bad"}, {"osrm_url": "osrm_url_required"}),
    ({"osrm_mode": "self_hosted", "osrm_url": OSRM_PUBLIC_URLS["walking"]},
     {"osrm_url": "osrm_url_required"}),
    ({"osrm_mode": "public", "osrm_url": OWN_OSRM}, {"osrm_url": "osrm_url_unused"}),
    ({"overpass_url": "overpass"}, {"overpass_url": "invalid_url"}),
])
async def test_wrong_addresses_are_refused(ha, changes, errors) -> None:
    entry = await setup(ha)
    form = await edit(ha, entry, "advanced", **changes)
    assert form["errors"] == errors
    assert {k: shown(form).get(k) for k in changes} == changes
    assert not entry.options


@pytest.mark.parametrize(("mode", "url", "expected"), [
    ("public", OWN_OSRM, "self_hosted"),
    ("self_hosted", OSRM_PUBLIC_URLS["walking"], "public"),
])
async def test_the_route_server_really_used_is_shown(ha, mode, url, expected) -> None:
    entry = await setup(ha, {"osrm_mode": mode, "osrm_url": url})
    await edit(ha, entry, "advanced")
    assert (entry.options["osrm_mode"], entry.options["osrm_url"]) == (expected, url)


async def test_voices_are_listed_by_name(ha) -> None:
    ha.states.async_set("tts.piper", "idle", {"friendly_name": "Piper"})
    for service in ("google_translate_say", "speak", "clear_cache"):
        ha.services.async_register("tts", service, lambda call: None)
    entry = await setup(ha, {"tts_service": "cloud_say"})
    form = await open_page(ha, entry, "advanced")
    assert choices(form, "tts_service") == [
        {"value": "auto", "label": "auto"},  # translated by the frontend
        {"value": "tts.piper", "label": "Piper"},
        {"value": "tts.google_translate_say", "label": "tts.google_translate_say"},
        {"value": "cloud_say", "label": "cloud_say"},  # saved, but gone
    ]
    await submit(ha, form, tts_service="tts.piper")
    assert entry.options["tts_service"] == "tts.piper"


# --- first setup ----------------------------------------------------------------------

async def test_first_setup(ha) -> None:
    ha.states.async_set("person.alice", "home")
    flow = ha.config_entries.flow
    user = await flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert shown(user) == {"persons": ["person.alice"], "search_radius": 2, "language": "fr"}
    threats = await flow.async_configure(user["flow_id"], {**shown(user), "search_radius": 1.5})
    result = await flow.async_configure(threats["flow_id"], shown(threats))
    await ha.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"]["persons"] == ["person.alice"]
    assert repr(result["data"]["search_radius"]) == "1500"
    assert result["data"]["default_travel_mode"] == "walking"
    assert result["data"]["webhook_id"].startswith("sf_")


# --- texts ------------------------------------------------------------------------------

FILES = ["strings.json", "translations/en.json", "translations/fr.json"]


def load(name: str) -> dict[str, Any]:
    return json.loads((FOLDER / name).read_text(encoding="utf-8"))


def flat(texts: Any, path: str = "") -> dict[str, str]:
    if isinstance(texts, str):
        return {path: texts}
    return {k: v for key, sub in texts.items() for k, v in flat(sub, f"{path}.{key}").items()}


def placeholders(text: str) -> set[str]:
    return set(re.findall(r"{(\w+)}", text))


async def all_forms(hass) -> dict[str, list[Any]]:
    """Every form, shown with the options that reveal every choice."""
    flow = hass.config_entries.flow
    user = await flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    config = [user, await flow.async_configure(user["flow_id"], shown(user))]
    options = []
    for severity in SEVERITY_LEVELS:
        entry = await setup(hass, {"provider_min_severity": severity})
        options += [await open_page(hass, entry, page) for page in PAGES]
    session = FakeSession(DPVigilance=TimeoutError())
    with patch(f"{PKG}.config_flow.async_get_clientsession", return_value=session):
        options.append(await edit(
            hass, entry, "alerts", provider_meteo_france=True, meteo_france_api_key=KEY,
        ))
    return {"config": config, "options": options}


@pytest.mark.parametrize("name", FILES)
async def test_every_form_text_exists(ha, name) -> None:
    texts = load(name)
    used: dict[str, set[str]] = {}
    for kind, results in (await all_forms(ha)).items():
        steps = {result["step_id"]: result for result in results}
        assert set(texts[kind]["step"]) == set(steps) | ({"init"} if kind == "options" else set())
        for result in results:
            step = texts[kind]["step"][result["step_id"]]
            assert step["title"] and step["description"]
            names = {field["name"] for field in fields(result)}
            assert set(step.get("data", {})) == set(step.get("data_description", {})) == names
            given = set(result["description_placeholders"] or {})
            assert set().union(*map(placeholders, flat(step).values())) <= given
            for selector in result["data_schema"].schema.values():
                assert not isinstance(selector, (vol.In, type))  # would show raw values
                if isinstance(selector, SelectSelector):
                    # With free text, the frontend (seen in 2026.2) shows the raw
                    # value of the current choice, whatever its label.
                    assert not selector.config["custom_value"]
                    used.setdefault(selector.config["translation_key"], set()).update(
                        o for o in selector.config["options"] if isinstance(o, str)
                    )
    used["tts_service"].add("auto")
    assert {key: set(s["options"]) for key, s in texts["selector"].items()} == used

    menu = texts["options"]["step"]["init"]
    assert set(menu["menu_options"]) == set(menu["menu_option_descriptions"]) == set(PAGES)
    assert placeholders(menu["description"]) == {"status"}
    source = (FOLDER / "config_flow.py").read_text(encoding="utf-8")
    assert set(texts["options"]["error"]) == set(re.findall(r'errors\[\w+\] = "(\w+)"', source))
    assert set(texts["common"]) == set(re.findall(r'return "(alerts_\w+)"', source))


def test_languages_have_the_same_texts() -> None:
    strings, english, french = (flat(load(name)) for name in FILES)
    assert strings == english
    assert set(french) == set(english)
    for path, text in french.items():
        assert text.strip()
        assert placeholders(text) == placeholders(english[path]), path
        for value in (text, english[path]):
            assert "http://" not in value and "https://" not in value  # refused by hassfest
            assert "'{" not in value and "<" not in value  # special for the frontend
