"""Tests for the multi-step OptionsFlow of Shelter Finder v0.6."""

from __future__ import annotations

import asyncio

import pytest

from custom_components.shelter_finder.config_flow import ShelterFinderOptionsFlow
from custom_components.shelter_finder.const import (
    CONF_ADAPTIVE_RADIUS,
    CONF_CACHE_TTL,
    CONF_DEPARTMENT,
    CONF_METEO_FRANCE_API_KEY,
    CONF_PROVIDER_AUTO_CANCEL,
    CONF_PROVIDER_METEO_FRANCE,
    CONF_PROVIDER_MIN_SEVERITY,
    CONF_PROVIDER_POLL_INTERVAL,
    CONF_RE_NOTIFICATION_INTERVAL,
    CONF_SEARCH_RADIUS,
)
from tests.stubs.homeassistant.config_entries import ConfigEntry


def _run(coro):
    return asyncio.get_event_loop().run_until_complete(coro)


def _make_flow(data=None, options=None) -> ShelterFinderOptionsFlow:
    entry = ConfigEntry(data=data or {}, options=options or {})
    return ShelterFinderOptionsFlow(entry)


def test_step_init_renders_sources_and_radius_fields() -> None:
    flow = _make_flow()
    result = _run(flow.async_step_init())

    assert result["type"] == "form"
    assert result["step_id"] == "init"
    schema_keys = {str(k) for k in result["data_schema"].schema.keys()}
    for expected in (
        CONF_SEARCH_RADIUS,
        CONF_ADAPTIVE_RADIUS,
        CONF_CACHE_TTL,
        CONF_PROVIDER_METEO_FRANCE,
        CONF_PROVIDER_POLL_INTERVAL,
        CONF_PROVIDER_MIN_SEVERITY,
        CONF_PROVIDER_AUTO_CANCEL,
        CONF_METEO_FRANCE_API_KEY,
        CONF_DEPARTMENT,
    ):
        assert expected in schema_keys, f"missing field {expected}"


def test_step_init_submit_advances_to_routing() -> None:
    flow = _make_flow()
    # Prime the flow so _current() works (it does not need the first form render,
    # but we call it to mirror real HA behaviour).
    _run(flow.async_step_init())

    result = _run(flow.async_step_init(user_input={
        CONF_SEARCH_RADIUS: 3000,
        CONF_ADAPTIVE_RADIUS: True,
        CONF_CACHE_TTL: 12,
        CONF_PROVIDER_METEO_FRANCE: False,
        CONF_PROVIDER_POLL_INTERVAL: 90,
        CONF_PROVIDER_MIN_SEVERITY: "moderate",
        CONF_PROVIDER_AUTO_CANCEL: True,
    }))

    assert result["type"] == "form"
    assert result["step_id"] == "routing"
    # Submitted values must be persisted on the flow for the final create_entry.
    assert flow._options[CONF_PROVIDER_POLL_INTERVAL] == 90


from custom_components.shelter_finder.const import (
    CONF_OSRM_ENABLED,
    CONF_OSRM_MODE,
    CONF_OSRM_TRANSPORT_MODE,
    CONF_OSRM_URL,
)


def test_step_routing_renders_all_osrm_fields() -> None:
    flow = _make_flow()
    result = _run(flow.async_step_routing())

    assert result["type"] == "form"
    assert result["step_id"] == "routing"
    schema_keys = {str(k) for k in result["data_schema"].schema.keys()}
    for expected in (
        CONF_OSRM_ENABLED,
        CONF_OSRM_MODE,
        CONF_OSRM_URL,
        CONF_OSRM_TRANSPORT_MODE,
    ):
        assert expected in schema_keys, f"missing field {expected}"


def test_step_routing_submit_advances_to_notifications() -> None:
    flow = _make_flow()
    result = _run(flow.async_step_routing(user_input={
        CONF_OSRM_ENABLED: True,
        CONF_OSRM_MODE: "self_hosted",
        CONF_OSRM_URL: "http://osrm.local:5000",
        CONF_OSRM_TRANSPORT_MODE: "walking",
    }))

    assert result["type"] == "form"
    assert result["step_id"] == "notifications"
    assert flow._options[CONF_OSRM_ENABLED] is True
    assert flow._options[CONF_OSRM_MODE] == "self_hosted"
    assert flow._options[CONF_OSRM_URL] == "http://osrm.local:5000"


from custom_components.shelter_finder.const import (
    CONF_MAX_RE_NOTIFICATIONS,
    CONF_TTS_ENABLED,
    CONF_TTS_MEDIA_PLAYERS,
    CONF_TTS_SERVICE,
    CONF_TTS_VOLUME,
)


def test_step_notifications_renders_renotif_and_tts_fields() -> None:
    flow = _make_flow()
    result = _run(flow.async_step_notifications())

    assert result["type"] == "form"
    assert result["step_id"] == "notifications"
    schema_keys = {str(k) for k in result["data_schema"].schema.keys()}
    for expected in (
        CONF_RE_NOTIFICATION_INTERVAL,
        CONF_MAX_RE_NOTIFICATIONS,
        CONF_TTS_ENABLED,
        CONF_TTS_SERVICE,
        CONF_TTS_MEDIA_PLAYERS,
        CONF_TTS_VOLUME,
    ):
        assert expected in schema_keys, f"missing field {expected}"


def test_step_notifications_submit_advances_to_advanced() -> None:
    flow = _make_flow()
    result = _run(flow.async_step_notifications(user_input={
        CONF_RE_NOTIFICATION_INTERVAL: 10,
        CONF_MAX_RE_NOTIFICATIONS: 5,
        CONF_TTS_ENABLED: True,
        CONF_TTS_SERVICE: "tts.google_translate_say",
        CONF_TTS_MEDIA_PLAYERS: ["media_player.living_room", "media_player.kitchen"],
        CONF_TTS_VOLUME: 70,
    }))

    assert result["type"] == "form"
    assert result["step_id"] == "advanced"
    assert flow._options[CONF_TTS_ENABLED] is True
    assert flow._options[CONF_TTS_VOLUME] == 70
    assert flow._options[CONF_TTS_MEDIA_PLAYERS] == [
        "media_player.living_room",
        "media_player.kitchen",
    ]


from custom_components.shelter_finder.const import CONF_CUSTOM_OSM_TAGS, CONF_OVERPASS_URL


def test_step_advanced_renders_advanced_fields() -> None:
    flow = _make_flow()
    result = _run(flow.async_step_advanced())

    assert result["type"] == "form"
    assert result["step_id"] == "advanced"
    schema_keys = {str(k) for k in result["data_schema"].schema.keys()}
    for expected in (CONF_OVERPASS_URL, CONF_CUSTOM_OSM_TAGS):
        assert expected in schema_keys, f"missing field {expected}"


def test_step_advanced_submit_creates_entry_with_all_options() -> None:
    flow = _make_flow()

    # Walk through all four steps to accumulate options.
    _run(flow.async_step_init(user_input={
        CONF_SEARCH_RADIUS: 3000,
        CONF_ADAPTIVE_RADIUS: False,
        CONF_CACHE_TTL: 48,
        CONF_PROVIDER_METEO_FRANCE: True,
        CONF_PROVIDER_POLL_INTERVAL: 60,
        CONF_PROVIDER_MIN_SEVERITY: "severe",
        CONF_PROVIDER_AUTO_CANCEL: True,
    }))
    _run(flow.async_step_routing(user_input={
        CONF_OSRM_ENABLED: True,
        CONF_OSRM_MODE: "public",
        CONF_OSRM_URL: "https://router.project-osrm.org",
        CONF_OSRM_TRANSPORT_MODE: "walking",
    }))
    _run(flow.async_step_notifications(user_input={
        CONF_RE_NOTIFICATION_INTERVAL: 5,
        CONF_MAX_RE_NOTIFICATIONS: 3,
        CONF_TTS_ENABLED: False,
        CONF_TTS_SERVICE: "auto",
        CONF_TTS_MEDIA_PLAYERS: [],
        CONF_TTS_VOLUME: 80,
    }))
    result = _run(flow.async_step_advanced(user_input={
        CONF_OVERPASS_URL: "https://overpass.example.org/api/interpreter",
        CONF_CUSTOM_OSM_TAGS: "amenity=shelter,building=bunker",
    }))

    assert result["type"] == "create_entry"
    data = result["data"]
    # Spot-check one key from each step.
    assert data[CONF_SEARCH_RADIUS] == 3000
    assert data[CONF_PROVIDER_METEO_FRANCE] is True
    assert data[CONF_OSRM_ENABLED] is True
    assert data[CONF_TTS_VOLUME] == 80
    assert data[CONF_OVERPASS_URL] == "https://overpass.example.org/api/interpreter"
    assert data[CONF_CUSTOM_OSM_TAGS] == "amenity=shelter,building=bunker"


def test_existing_options_are_used_as_defaults() -> None:
    existing = {
        CONF_SEARCH_RADIUS: 4500,
        CONF_PROVIDER_METEO_FRANCE: True,
        CONF_OSRM_ENABLED: True,
        CONF_OSRM_URL: "http://osrm.local:5000",
        CONF_TTS_ENABLED: True,
        CONF_TTS_VOLUME: 55,
        CONF_OVERPASS_URL: "https://overpass.example.org/api/interpreter",
    }
    flow = _make_flow(options=existing)

    init_schema = _run(flow.async_step_init())["data_schema"].schema
    routing_schema = _run(flow.async_step_routing())["data_schema"].schema
    notif_schema = _run(flow.async_step_notifications())["data_schema"].schema
    adv_schema = _run(flow.async_step_advanced())["data_schema"].schema

    def _default_for(schema, key):
        for marker in schema.keys():
            if str(marker) == key:
                return marker.default() if callable(marker.default) else marker.default
        raise KeyError(key)

    assert _default_for(init_schema, CONF_SEARCH_RADIUS) == 4500
    assert _default_for(init_schema, CONF_PROVIDER_METEO_FRANCE) is True
    assert _default_for(routing_schema, CONF_OSRM_ENABLED) is True
    assert _default_for(routing_schema, CONF_OSRM_URL) == "http://osrm.local:5000"
    assert _default_for(notif_schema, CONF_TTS_ENABLED) is True
    assert _default_for(notif_schema, CONF_TTS_VOLUME) == 55
    assert _default_for(adv_schema, CONF_OVERPASS_URL) == "https://overpass.example.org/api/interpreter"


# --- v0.6.6: Meteo-France key and department --------------------------------

SOURCES = {
    CONF_SEARCH_RADIUS: 2000,
    CONF_ADAPTIVE_RADIUS: True,
    CONF_CACHE_TTL: 24,
    CONF_PROVIDER_METEO_FRANCE: True,
    CONF_PROVIDER_POLL_INTERVAL: 60,
    CONF_PROVIDER_MIN_SEVERITY: "severe",
    CONF_PROVIDER_AUTO_CANCEL: True,
}


def test_pasted_key_is_cleaned_and_can_be_very_long() -> None:
    flow = _make_flow()
    schema = _run(flow.async_step_init())["data_schema"]
    key = "x" * 1500
    user_input = schema({
        **SOURCES,
        CONF_METEO_FRANCE_API_KEY: f"  {key[:700]}\r\n {key[700:]} \n",
        CONF_DEPARTMENT: " 2a",
    })
    result = _run(flow.async_step_init(user_input))
    assert result["step_id"] == "routing"
    assert flow._options[CONF_METEO_FRANCE_API_KEY] == key
    assert flow._options[CONF_DEPARTMENT] == "2A"


def test_blank_key_and_department_are_not_saved() -> None:
    flow = _make_flow(options={CONF_METEO_FRANCE_API_KEY: "old", CONF_DEPARTMENT: "75"})
    result = _run(flow.async_step_init({**SOURCES, CONF_METEO_FRANCE_API_KEY: " "}))
    assert result["step_id"] == "routing"  # Meteo-France without a key is accepted
    assert CONF_METEO_FRANCE_API_KEY not in flow._options
    assert CONF_DEPARTMENT not in flow._options


def test_unknown_department_is_refused_and_the_form_keeps_the_input() -> None:
    flow = _make_flow()
    result = _run(flow.async_step_init({
        **SOURCES, CONF_SEARCH_RADIUS: 3210, CONF_DEPARTMENT: "Paris",
    }))
    assert result["step_id"] == "init"
    assert result["errors"] == {CONF_DEPARTMENT: "invalid_department"}
    default = next(k for k in result["data_schema"].schema if k == CONF_SEARCH_RADIUS)
    assert default.default() == 3210


def test_saved_key_and_department_are_suggested_not_forced() -> None:
    flow = _make_flow(options={CONF_METEO_FRANCE_API_KEY: "old", CONF_DEPARTMENT: "75"})
    schema = _run(flow.async_step_init())["data_schema"]
    suggested = {str(k): k.description for k in schema.schema if k.description}
    assert suggested[CONF_METEO_FRANCE_API_KEY] == {"suggested_value": "old"}
    assert suggested[CONF_DEPARTMENT] == {"suggested_value": "75"}
    # A cleared field is absent from the submitted data: it must stay absent.
    assert CONF_METEO_FRANCE_API_KEY not in schema(SOURCES)
