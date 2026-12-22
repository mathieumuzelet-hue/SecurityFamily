"""Voice announcements through Home Assistant's own tts.speak action."""

from __future__ import annotations

import importlib
import sys
from unittest.mock import AsyncMock, MagicMock, patch
from urllib.parse import parse_qs, urlsplit

import pytest

from custom_components.shelter_finder.tts_service import TTSService, resolve_voice

AUDIO_MODULES = ("mutagen", "mutagen.id3", "haffmpeg", "haffmpeg.core", "haffmpeg.tools")


@pytest.fixture
async def engines(hass, monkeypatch, tmp_path):
    """Set up the real tts component; only its audio libraries are faked."""
    for name in AUDIO_MODULES:
        try:
            importlib.import_module(name)
        except ImportError:
            monkeypatch.setitem(sys.modules, name, MagicMock())
    tts = importlib.import_module("homeassistant.components.tts")
    hass.config.config_dir = str(tmp_path)
    hass.http = MagicMock()
    assert await tts.async_setup(hass, {})

    async def add(name: str, default: str, *languages: str) -> str:
        entity = tts.TextToSpeechEntity()
        entity.entity_id = f"tts.{name}"
        entity._attr_default_language = default
        entity._attr_supported_languages = [default, *languages]
        await hass.data["tts"].async_add_entities([entity])
        return entity.entity_id

    return add


@pytest.fixture
def played(hass):
    calls = []

    async def _play(call) -> None:
        calls.append(call.data)

    hass.services.async_register("media_player", "play_media", _play)
    hass.services.async_register("media_player", "volume_set", AsyncMock())
    return calls


async def announce(hass, configured=None) -> None:
    service = TTSService(hass, True, configured, ["media_player.a", "media_player.b"], 0.8)
    with patch("custom_components.shelter_finder.tts_service.estimate_duration_seconds", return_value=-2):
        await service.async_announce("flood", {})
    await hass.async_block_till_done()


async def test_speak_reaches_every_speaker_in_french(hass, engines, played, caplog) -> None:
    await engines("a_english", "en-US")
    await engines("b_french", "en-US", "de-DE", "fr-FR")
    await announce(hass)
    assert sorted(p["entity_id"][0] for p in played) == ["media_player.a", "media_player.b"]
    for call in played:
        source = urlsplit(call["media_content_id"])
        assert source.path == "/tts.b_french"
        query = parse_qs(source.query)
        assert query["language"] == ["fr-FR"]
        assert query["message"][0].startswith("Alerte inondation.")
    assert "TTS call failed" not in caplog.text


async def test_first_engine_when_none_speaks_french(hass, engines) -> None:
    await engines("b", "en-US")
    await engines("a", "en-US")
    voice = resolve_voice(hass, None)
    assert (voice.service, voice.engine, voice.language) == ("speak", "tts.a", None)


async def test_default_french_variant_is_kept(hass, engines) -> None:
    await engines("a", "fr-CA", "fr-FR")
    assert resolve_voice(hass, None).language == "fr-CA"


async def test_unavailable_engine_is_skipped(hass, engines) -> None:
    hass.states.async_set("tts.a", "unavailable")
    assert resolve_voice(hass, None) is None
    await engines("b", "en-US")
    assert resolve_voice(hass, None).engine == "tts.b"


async def test_engine_chosen_in_the_options(hass, engines, played) -> None:
    await engines("a", "fr-FR")
    await engines("b", "en-US")
    await announce(hass, "tts.b")
    assert len(played) == 2
    assert all("tts/tts.b?" in p["media_content_id"] for p in played)


async def test_unknown_engine_falls_back_with_a_warning(hass, engines, caplog) -> None:
    await engines("a", "fr-FR")
    assert resolve_voice(hass, "tts.gone").engine == "tts.a"
    assert "tts.gone" in caplog.text


async def test_say_services_come_first(hass, engines) -> None:
    await engines("a", "fr-FR")
    hass.services.async_register("tts", "cloud_say", AsyncMock())
    voice = resolve_voice(hass, None)
    assert (voice.service, voice.engine) == ("cloud_say", None)
