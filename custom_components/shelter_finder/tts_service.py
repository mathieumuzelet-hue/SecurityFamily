"""TTS announcement service for Shelter Finder."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Any

from .const import DEFAULT_TTS_BUFFER_SECONDS, DEFAULT_TTS_SERVICE, THREAT_LABELS_FR, TTS_SERVICE_CANDIDATES

_LOGGER = logging.getLogger(__name__)


def build_message(
    threat_type: str,
    shelter_name: str,
    distance_m: int,
    eta_minutes: int | None,
    is_drill: bool,
) -> str:
    """Build the French TTS message for a single shelter assignment.

    ASCII-only (no accents) for broad TTS engine compatibility.
    """
    label = THREAT_LABELS_FR.get(threat_type, threat_type)
    eta_str = "?" if eta_minutes is None else str(eta_minutes)
    body = (
        f"Alerte {label}. Dirigez-vous vers {shelter_name}, "
        f"a {int(distance_m)} metres, environ {eta_str} minutes a pied."
    )
    if is_drill:
        return f"Ceci est un exercice. {body}"
    return body


def build_no_shelter_message(threat_type: str, is_drill: bool) -> str:
    """Build the French TTS message when no suitable shelter is known (ASCII-only)."""
    label = THREAT_LABELS_FR.get(threat_type, threat_type)
    prefix = "Ceci est un exercice. " if is_drill else ""
    return (
        f"{prefix}Alerte {label}. Aucun abri adapte connu. "
        "Suivez les consignes des autorites."
    )


@dataclass(frozen=True)
class Voice:
    """How to speak: a legacy `*_say` service, or `speak` with an engine."""

    service: str
    engine: str | None = None  # tts.* entity, for `speak` only
    language: str | None = None

    def payload(self, media_player: str, message: str) -> dict[str, Any]:
        if self.engine is None:
            return {"entity_id": media_player, "message": message}
        data = {
            "entity_id": self.engine,
            "media_player_entity_id": media_player,
            "message": message,
        }
        if self.language:
            data["language"] = self.language
        return data


def _french_of(hass: Any, engine: str) -> str | None:
    """Return the French language tag of an engine, its default one if French."""
    try:
        entity = hass.data["tts"].get_entity(engine)
        languages = [entity.default_language, *entity.supported_languages]
    except (AttributeError, KeyError, TypeError):
        return None  # internal to Home Assistant: do without it
    french = [lang for lang in languages if lang.lower().replace("_", "-").split("-")[0] == "fr"]
    if not french or french[0] == languages[0]:
        return french[0] if french else None
    return next((lang for lang in french if lang.lower() in ("fr", "fr-fr", "fr_fr")), french[0])


def _speak_voice(hass: Any, wanted: str | None = None) -> Voice | None:
    """Return the `speak` voice of `wanted`, or of the best engine."""
    engines = sorted(
        state.entity_id for state in hass.states.async_all()
        if state.entity_id.startswith("tts.") and state.state != "unavailable"
    )
    if wanted is not None:
        engines = [engine for engine in engines if engine == wanted]
    voices = [Voice("speak", engine, _french_of(hass, engine)) for engine in engines]
    return next((v for v in voices if v.language), voices[0] if voices else None)


def resolve_voice(hass: Any, configured: str | None) -> Voice | None:
    """Return the voice to use, or None if none is available.

    Lookup order:
    1. `configured` (from options): a `tts.*` engine, or a service of the
       `tts` domain.
    2. First usable service of TTS_SERVICE_CANDIDATES.
    3. None — caller should log and skip TTS.
    """
    tts_services = hass.services.async_services().get("tts", {}) or {}

    def _of_service(name: str) -> Voice | None:
        if name not in tts_services:
            return None
        return _speak_voice(hass) if name == "speak" else Voice(name)

    if configured and configured != DEFAULT_TTS_SERVICE:
        voice = None
        if configured.startswith("tts.") and "speak" in tts_services:
            voice = _speak_voice(hass, configured)
        voice = voice or _of_service(configured.removeprefix("tts."))
        if voice:
            return voice
        _LOGGER.warning(
            "Configured voice %s not found or unusable; falling back to auto-detect",
            configured,
        )
    for candidate in TTS_SERVICE_CANDIDATES:
        if voice := _of_service(candidate):
            return voice
    return None


_AVAILABLE_MEDIA_STATES = {"on", "idle", "playing", "paused"}


def resolve_targets(hass: Any, configured: list[str] | None) -> list[str]:
    """Return the list of media_player entity_ids to announce on.

    - If `configured` is non-empty, use it as-is (user's explicit choice).
    - Otherwise, scan all states and pick media_player entities whose state
      is in {on, idle, playing, paused}. "off" and "unavailable" are skipped.
    """
    if configured:
        return list(configured)
    targets: list[str] = []
    for state in hass.states.async_all():
        entity_id = getattr(state, "entity_id", "")
        if not entity_id.startswith("media_player."):
            continue
        if state.state in _AVAILABLE_MEDIA_STATES:
            targets.append(entity_id)
    return targets


import math

_CHARS_PER_SECOND = 15
_MIN_DURATION_SECONDS = 3
_VOLUME_TIMEOUT_SECONDS = 5


def estimate_duration_seconds(message: str) -> int:
    """Estimate TTS playback time in seconds, with a 3s floor."""
    raw = math.ceil(len(message) / _CHARS_PER_SECOND)
    return max(raw, _MIN_DURATION_SECONDS)


class TTSService:
    """Encapsulates the alert voice-announcement flow."""

    def __init__(
        self,
        hass: Any,
        enabled: bool,
        configured_service: str | None,
        configured_players: list[str] | None,
        volume: float,
    ) -> None:
        self.hass = hass
        self.enabled = enabled
        self.configured_service = configured_service
        self.configured_players = list(configured_players or [])
        self.volume = volume
        self._lock = asyncio.Lock()

    async def async_announce(
        self,
        threat_type: str,
        shelters_by_person: dict[str, dict[str, Any]],
        is_drill: bool = False,
    ) -> None:
        """Announce the alert on configured (or auto-detected) media_players.

        `shelters_by_person` maps person_entity_id -> best-shelter dict with
        keys "name", "distance_m", "eta_minutes". It may be empty.
        """
        if not self.enabled:
            return
        # One at a time: an overlapping announcement would take the alert
        # volume for the normal one and restore it at the end.
        async with self._lock:
            await self._announce(threat_type, shelters_by_person, is_drill)

    async def _set_volume(self, entity_id: str, volume: float) -> None:
        # Bounded: a speaker that hangs must not block the next alert.
        async with asyncio.timeout(_VOLUME_TIMEOUT_SECONDS):
            await self.hass.services.async_call(
                "media_player", "volume_set",
                {"entity_id": entity_id, "volume_level": volume},
                blocking=True,
            )

    async def _announce(
        self,
        threat_type: str,
        shelters_by_person: dict[str, dict[str, Any]],
        is_drill: bool,
    ) -> None:
        voice = resolve_voice(self.hass, self.configured_service)
        if voice is None:
            _LOGGER.warning(
                "No TTS service available (tts.*_say, or tts.speak with a tts.* engine); skipping voice announcement"
            )
            return
        targets = resolve_targets(self.hass, self.configured_players)
        if not targets:
            _LOGGER.warning("No media_player targets available; skipping voice announcement")
            return

        # Pick the closest person's shelter to build the message.
        # (Per-speaker personalization is out of scope for v0.6; spec says
        # "closest person's shelter, or one message per person if multiple
        # speakers" — we implement the "closest person" variant as the
        # single-message flow; per-person routing can be added later.)
        first_person: str | None = None
        if shelters_by_person:
            first_person, best = min(
                shelters_by_person.items(),
                key=lambda kv: kv[1].get("distance_m", math.inf),
            )
            message = build_message(
                threat_type=threat_type,
                shelter_name=best.get("name", "abri"),
                distance_m=int(best.get("distance_m", 0)),
                eta_minutes=best.get("eta_minutes"),
                is_drill=is_drill,
            )
        else:
            message = build_no_shelter_message(threat_type, is_drill)

        # 1. Save current volumes (None when unavailable -> skip restore).
        saved: dict[str, float | None] = {}
        for eid in targets:
            state = self.hass.states.get(eid)
            if state is None:
                saved[eid] = None
                continue
            saved[eid] = state.attributes.get("volume_level")

        # 2. Set alert volume on each target (blocking so speak happens after).
        for eid in targets:
            try:
                await self._set_volume(eid, self.volume)
            except Exception:
                _LOGGER.exception("Failed to set volume on %s", eid)

        # 3. Speak on each target (non-blocking so they start in parallel).
        for eid in targets:
            try:
                await self.hass.services.async_call(
                    "tts", voice.service,
                    voice.payload(eid, message),
                    blocking=False,
                )
            except Exception:
                _LOGGER.exception("TTS call failed on %s", eid)

        # 4. Wait for playback to finish + buffer.
        wait_s = estimate_duration_seconds(message) + DEFAULT_TTS_BUFFER_SECONDS
        await asyncio.sleep(wait_s)

        # 5. Restore volumes (only where we captured a baseline).
        for eid, prev in saved.items():
            if prev is None:
                continue
            try:
                await self._set_volume(eid, prev)
            except Exception:
                _LOGGER.exception("Failed to restore volume on %s", eid)

        _LOGGER.debug(
            "TTS announce done: threat=%s drill=%s targets=%s person=%s",
            threat_type, is_drill, targets, first_person,
        )
