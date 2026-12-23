"""Config flow for Shelter Finder."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, OptionsFlow
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
from homeassistant.helpers.translation import async_get_translations

from .alert_providers.base import ApiKeyRejectedError, ProviderError
from .alert_providers.meteo_france import async_check_api_key, normalize_api_key
from .const import (
    CONF_ADAPTIVE_RADIUS,
    CONF_CACHE_TTL,
    CONF_CUSTOM_OSM_TAGS,
    CONF_DEFAULT_TRAVEL_MODE,
    CONF_DEPARTMENT,
    CONF_ENABLED_THREATS,
    CONF_LANGUAGE,
    CONF_MAX_RE_NOTIFICATIONS,
    CONF_METEO_FRANCE_API_KEY,
    CONF_OSRM_ENABLED,
    CONF_OSRM_MODE,
    CONF_OSRM_TRANSPORT_MODE,
    CONF_OSRM_URL,
    CONF_OVERPASS_URL,
    CONF_PERSONS,
    CONF_PROVIDER_AUTO_CANCEL,
    CONF_PROVIDER_METEO_FRANCE,
    CONF_PROVIDER_MIN_SEVERITY,
    CONF_PROVIDER_POLL_INTERVAL,
    CONF_RE_NOTIFICATION_INTERVAL,
    CONF_REMOVED_GEORISQUES,
    CONF_SEARCH_RADIUS,
    CONF_TTS_ENABLED,
    CONF_TTS_MEDIA_PLAYERS,
    CONF_TTS_SERVICE,
    CONF_TTS_VOLUME,
    CONF_WEBHOOK_ID,
    DEFAULT_CACHE_TTL,
    DEFAULT_LANGUAGE,
    DEFAULT_MAX_RE_NOTIFICATIONS,
    DEFAULT_OSRM_ENABLED,
    DEFAULT_OSRM_TRANSPORT_MODE,
    DEFAULT_OSRM_URL,
    DEFAULT_OVERPASS_URL,
    DEFAULT_PROVIDER_AUTO_CANCEL,
    DEFAULT_PROVIDER_METEO_FRANCE,
    DEFAULT_PROVIDER_MIN_SEVERITY,
    DEFAULT_PROVIDER_POLL_INTERVAL,
    DEFAULT_RADIUS,
    DEFAULT_RE_NOTIFICATION_INTERVAL,
    DEFAULT_TRAVEL_MODE,
    DEFAULT_TTS_ENABLED,
    DEFAULT_TTS_SERVICE,
    DEFAULT_TTS_VOLUME,
    DOMAIN,
    METEO_FRANCE_PORTAL_URL,
    OSRM_MODES,
    OSRM_TRANSPORT_MODES,
    PROVIDER_POLL_INTERVAL_MAX,
    PROVIDER_POLL_INTERVAL_MIN,
    SEVERITY_LEVELS,
    THREAT_TYPES,
    TRAVEL_MODES,
)
from .department import normalize_department
from .routing import is_public_osrm_url, resolve_osrm_url

# "minor" (yellow) and "moderate" (same effect as "severe": no vigilance color
# has that level) are only shown to those who already have them.
SEVERITY_CHOICES = ["severe", "extreme"]


@dataclass(frozen=True)
class _Number:
    """A number option, shown in a friendlier unit than the stored one."""

    key: str
    default: float  # stored unit; an int means that ints are stored
    minimum: float  # shown unit, like all that follows
    maximum: float
    unit: str | None = None
    factor: float = 1  # shown = stored * factor
    step: float | str = 1
    mode: NumberSelectorMode = NumberSelectorMode.BOX

    def shown(self, options: dict[str, Any]) -> float:
        value = round(options.get(self.key, self.default) * self.factor, 6)
        return int(value) if value == int(value) else value

    def field(self, options: dict[str, Any], shown: float | None = None) -> dict[Any, Any]:
        """Return the form field, filled with `shown` or the current value."""
        current = self.shown(options)
        config = NumberSelectorConfig(
            # A value saved outside of the range must not block the page.
            min=min(self.minimum, current),
            max=max(self.maximum, current),
            step=self.step,
            mode=self.mode,
        )
        if self.unit:
            config["unit_of_measurement"] = self.unit
        marker = vol.Required(self.key, default=current if shown is None else shown)
        return {marker: NumberSelector(config)}

    def stored(self, shown: float, options: dict[str, Any]) -> float:
        """Convert back. A value left untouched is returned exactly as it was."""
        if shown == self.shown(options):
            return options.get(self.key, self.default)
        value = shown / self.factor
        return round(value) if isinstance(self.default, int) else value


RADIUS = _Number(CONF_SEARCH_RADIUS, DEFAULT_RADIUS, 0.5, 50, "km", 0.001, "any")
CACHE_TTL = _Number(CONF_CACHE_TTL, DEFAULT_CACHE_TTL, 1, 168, "h")
POLL_INTERVAL = _Number(
    CONF_PROVIDER_POLL_INTERVAL, DEFAULT_PROVIDER_POLL_INTERVAL,
    PROVIDER_POLL_INTERVAL_MIN, PROVIDER_POLL_INTERVAL_MAX, "s",
)
REMINDER_INTERVAL = _Number(
    CONF_RE_NOTIFICATION_INTERVAL, DEFAULT_RE_NOTIFICATION_INTERVAL, 1, 60, "min",
)
REMINDER_COUNT = _Number(CONF_MAX_RE_NOTIFICATIONS, DEFAULT_MAX_RE_NOTIFICATIONS, 0, 20)
VOLUME = _Number(
    CONF_TTS_VOLUME, DEFAULT_TTS_VOLUME, 0, 100, "%", 100, mode=NumberSelectorMode.SLIDER,
)


def _choice(options: list[str], translation_key: str, multiple: bool = False) -> SelectSelector:
    """All the choices visible at once, with translated names."""
    return SelectSelector(SelectSelectorConfig(
        options=options,
        multiple=multiple,
        translation_key=translation_key,
        mode=SelectSelectorMode.LIST,
    ))


def _entities(domain: str) -> EntitySelector:
    return EntitySelector(EntitySelectorConfig(filter=[{"domain": domain}], multiple=True))


def _optional(key: str, value: Any) -> vol.Optional:
    """A field that can be emptied: a default would come back when cleared."""
    return vol.Optional(key, description={"suggested_value": value})


def _is_web_address(url: str) -> bool:
    try:
        parts = urlsplit(url)
        return parts.scheme in ("http", "https") and bool(parts.hostname)
    except ValueError:
        return False


class ShelterFinderConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._user_input: dict[str, Any] = {}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()

        if user_input is not None:
            self._user_input.update(user_input)
            self._user_input[CONF_SEARCH_RADIUS] = RADIUS.stored(
                user_input[CONF_SEARCH_RADIUS], {},
            )
            return await self.async_step_threats()

        person_entities = [state.entity_id for state in self.hass.states.async_all("person")]

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({
                vol.Required(CONF_PERSONS, default=person_entities): _entities("person"),
                **RADIUS.field({}),
                vol.Required(CONF_LANGUAGE, default=DEFAULT_LANGUAGE): _choice(
                    ["fr", "en"], "language",
                ),
            }),
        )

    async def async_step_threats(self, user_input: dict[str, Any] | None = None) -> FlowResult:
        if user_input is not None:
            self._user_input.update(user_input)
            self._user_input[CONF_WEBHOOK_ID] = f"sf_{uuid.uuid4().hex[:12]}"
            return self.async_create_entry(title="Shelter Finder", data=self._user_input)

        return self.async_show_form(
            step_id="threats",
            data_schema=vol.Schema({
                vol.Required(CONF_ENABLED_THREATS, default=THREAT_TYPES): _choice(
                    THREAT_TYPES, "threat_type", multiple=True,
                ),
                vol.Required(CONF_DEFAULT_TRAVEL_MODE, default=DEFAULT_TRAVEL_MODE): _choice(
                    TRAVEL_MODES, "travel_mode",
                ),
            }),
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return ShelterFinderOptionsFlow(config_entry)


class ShelterFinderOptionsFlow(OptionsFlow):
    """A menu of independent pages, each one saved on its own."""

    def __init__(self, config_entry: ConfigEntry) -> None:
        self._config_entry = config_entry

    # ------------------------------------------------------------------ utils
    def _current(self) -> dict[str, Any]:
        """Return merged view of existing options over data (options wins)."""
        return {**self._config_entry.data, **self._config_entry.options}

    def _merged(self, values: dict[str, Any]) -> dict[str, Any]:
        """Return the saved options updated with `values`; None removes one."""
        options = {**self._config_entry.options, **values}
        for key, value in values.items():
            if value is None:
                del options[key]
        # Source removed in v0.6.6: its warning promises that saving clears it.
        options.pop(CONF_REMOVED_GEORISQUES, None)
        return options

    def _save(self, values: dict[str, Any]) -> FlowResult:
        return self.async_create_entry(title="", data=self._merged(values))

    # ------------------------------------------------------------------- menu
    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        return self.async_show_menu(
            step_id="init",
            menu_options=["persons", "alerts", "devices", "search", "advanced"],
            description_placeholders={"status": await self._async_alert_status()},
        )

    async def _async_alert_status(self) -> str:
        """Describe the automatic alerts, in the language of Home Assistant.

        Placeholders are not translated by the frontend.
        """
        texts = await async_get_translations(
            self.hass, self.hass.config.language, "common", [DOMAIN],
        )
        return texts.get(f"component.{DOMAIN}.common.{self._alert_status()}", "")

    def _alert_status(self) -> str:
        options = self._current()
        if not options.get(CONF_PROVIDER_METEO_FRANCE, DEFAULT_PROVIDER_METEO_FRANCE):
            return "alerts_off"
        if not normalize_api_key(options.get(CONF_METEO_FRANCE_API_KEY)):
            return "alerts_key_missing"
        running = self.hass.data.get(DOMAIN, {}).get(self._config_entry.entry_id, {})
        manager = running.get("alert_provider_manager")
        source = manager.health.worst if manager else None
        if source is None:
            return "alerts_key_saved"
        if not source.consecutive_failures:
            return "alerts_answering"
        if source.last_issue_key == ApiKeyRejectedError.issue_key:
            return "alerts_key_rejected"
        return "alerts_failing"

    # -------------------------------------------------------- followed people
    async def async_step_persons(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        errors: dict[str, str] = {}
        persons = self._current().get(CONF_PERSONS) or []
        if user_input is not None:
            # An emptied field may be missing.
            persons = user_input.get(CONF_PERSONS) or []
            if persons:
                return self._save({CONF_PERSONS: persons})
            errors[CONF_PERSONS] = "persons_required"

        return self.async_show_form(
            step_id="persons",
            data_schema=vol.Schema({_optional(CONF_PERSONS, persons): _entities("person")}),
            errors=errors,
        )

    # ------------------------------------------------------- automatic alerts
    async def async_step_alerts(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        errors: dict[str, str] = {}
        cur = self._current()
        saved_severity = cur.get(CONF_PROVIDER_MIN_SEVERITY, DEFAULT_PROVIDER_MIN_SEVERITY)
        if user_input is not None:
            api_key = normalize_api_key(user_input.get(CONF_METEO_FRANCE_API_KEY))
            values = {**user_input, CONF_METEO_FRANCE_API_KEY: api_key or None}
            if not user_input[CONF_PROVIDER_METEO_FRANCE]:
                return self._save(values)
            if not api_key:
                errors[CONF_METEO_FRANCE_API_KEY] = "api_key_required"
            else:
                try:
                    await async_check_api_key(async_get_clientsession(self.hass), api_key)
                except ApiKeyRejectedError:
                    errors[CONF_METEO_FRANCE_API_KEY] = "api_key_rejected"
                except ProviderError:
                    # Saved at once: closing the warning must not lose the key.
                    self.hass.config_entries.async_update_entry(
                        self._config_entry, options=self._merged(values),
                    )
                    return await self.async_step_key_unchecked()
                else:
                    return self._save(values)
            cur = {**cur, **values}

        severities = list(SEVERITY_CHOICES)
        if saved_severity in SEVERITY_LEVELS and saved_severity not in severities:
            severities.append(saved_severity)
        return self.async_show_form(
            step_id="alerts",
            data_schema=vol.Schema({
                vol.Required(
                    CONF_PROVIDER_METEO_FRANCE,
                    default=cur.get(CONF_PROVIDER_METEO_FRANCE, DEFAULT_PROVIDER_METEO_FRANCE),
                ): BooleanSelector(),
                _optional(
                    CONF_METEO_FRANCE_API_KEY, cur.get(CONF_METEO_FRANCE_API_KEY),
                ): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
                vol.Required(
                    CONF_PROVIDER_MIN_SEVERITY,
                    default=cur.get(CONF_PROVIDER_MIN_SEVERITY, DEFAULT_PROVIDER_MIN_SEVERITY),
                ): _choice(severities, "min_severity"),
                vol.Required(
                    CONF_PROVIDER_AUTO_CANCEL,
                    default=cur.get(CONF_PROVIDER_AUTO_CANCEL, DEFAULT_PROVIDER_AUTO_CANCEL),
                ): BooleanSelector(),
            }),
            errors=errors,
            description_placeholders={"portal_url": METEO_FRANCE_PORTAL_URL},
        )

    async def async_step_key_unchecked(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Warn that the key, already saved, could not be checked."""
        if user_input is not None:
            return self._save({})
        return self.async_show_form(step_id="key_unchecked", data_schema=vol.Schema({}))

    # ----------------------------------------------------- phones and speakers
    async def async_step_devices(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        cur = self._current()
        numbers = (REMINDER_INTERVAL, REMINDER_COUNT, VOLUME)
        if user_input is not None:
            return self._save({
                **user_input,
                CONF_TTS_MEDIA_PLAYERS: user_input.get(CONF_TTS_MEDIA_PLAYERS) or None,
                **{n.key: n.stored(user_input[n.key], cur) for n in numbers},
            })

        return self.async_show_form(
            step_id="devices",
            data_schema=vol.Schema({
                **REMINDER_INTERVAL.field(cur),
                **REMINDER_COUNT.field(cur),
                vol.Required(
                    CONF_TTS_ENABLED, default=cur.get(CONF_TTS_ENABLED, DEFAULT_TTS_ENABLED),
                ): BooleanSelector(),
                _optional(
                    CONF_TTS_MEDIA_PLAYERS, cur.get(CONF_TTS_MEDIA_PLAYERS) or [],
                ): _entities("media_player"),
                **VOLUME.field(cur),
            }),
        )

    # --------------------------------------------------------- shelter search
    async def async_step_search(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        errors: dict[str, str] = {}
        cur = self._current()
        # An unknown one would be refused by the form.
        saved = cur.get(CONF_ENABLED_THREATS) or []
        threats = [t for t in THREAT_TYPES if t in saved] or THREAT_TYPES
        radius: float | None = None
        if user_input is not None and not user_input[CONF_ENABLED_THREATS]:
            errors[CONF_ENABLED_THREATS] = "threats_required"
            # What was typed stays in the form.
            threats = []
            radius = user_input[CONF_SEARCH_RADIUS]
            cur = {**cur, **user_input, CONF_SEARCH_RADIUS: cur.get(CONF_SEARCH_RADIUS, DEFAULT_RADIUS)}
        elif user_input is not None:
            values = {
                **user_input,
                CONF_SEARCH_RADIUS: RADIUS.stored(user_input[CONF_SEARCH_RADIUS], cur),
            }
            if url := cur.get(CONF_OSRM_URL):
                # The public servers only know one way of travelling each.
                values[CONF_OSRM_URL] = resolve_osrm_url(
                    url, user_input[CONF_OSRM_TRANSPORT_MODE],
                )
            return self._save(values)

        return self.async_show_form(
            step_id="search",
            data_schema=vol.Schema({
                vol.Required(CONF_ENABLED_THREATS, default=threats): _choice(
                    THREAT_TYPES, "threat_type", multiple=True,
                ),
                **RADIUS.field(cur, radius),
                vol.Required(
                    CONF_ADAPTIVE_RADIUS, default=cur.get(CONF_ADAPTIVE_RADIUS, True),
                ): BooleanSelector(),
                vol.Required(
                    CONF_OSRM_ENABLED, default=cur.get(CONF_OSRM_ENABLED, DEFAULT_OSRM_ENABLED),
                ): BooleanSelector(),
                vol.Required(
                    CONF_OSRM_TRANSPORT_MODE,
                    # Until this page is saved, the choice of the first setup counts.
                    default=cur.get(CONF_OSRM_TRANSPORT_MODE)
                    or cur.get(CONF_DEFAULT_TRAVEL_MODE, DEFAULT_TRAVEL_MODE),
                ): _choice(OSRM_TRANSPORT_MODES, "travel_mode"),
            }),
            errors=errors,
        )

    # --------------------------------------------------------------- advanced
    def _voice_selector(self, saved: str) -> SelectSelector:
        """List the voices: engines, then the older `tts.*_say` services."""
        names = {DEFAULT_TTS_SERVICE: DEFAULT_TTS_SERVICE}  # translated
        for state in sorted(self.hass.states.async_all("tts"), key=lambda s: s.entity_id):
            names[state.entity_id] = state.name
        for service in sorted(self.hass.services.async_services().get("tts", {})):
            if service.endswith("_say"):
                names[f"tts.{service}"] = f"tts.{service}"
        names.setdefault(saved, saved)
        return SelectSelector(SelectSelectorConfig(
            options=[SelectOptionDict(value=v, label=n) for v, n in names.items()],
            # No `custom_value`: the frontend would show the raw value.
            translation_key="tts_service",
            mode=SelectSelectorMode.DROPDOWN,
        ))

    async def async_step_advanced(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        errors: dict[str, str] = {}
        cur = self._current()
        numbers = (POLL_INTERVAL, CACHE_TTL)

        # The routing follows the address, whatever the saved mode says.
        saved_url = cur.get(CONF_OSRM_URL) or ""
        own_url = "" if not saved_url or is_public_osrm_url(saved_url) else saved_url
        texts = {
            CONF_DEPARTMENT: cur.get(CONF_DEPARTMENT),
            CONF_TTS_SERVICE: cur.get(CONF_TTS_SERVICE) or DEFAULT_TTS_SERVICE,
            CONF_OSRM_URL: own_url,
            CONF_OVERPASS_URL: cur.get(CONF_OVERPASS_URL) or DEFAULT_OVERPASS_URL,
            CONF_CUSTOM_OSM_TAGS: cur.get(CONF_CUSTOM_OSM_TAGS),
        }
        voice = self._voice_selector(texts[CONF_TTS_SERVICE])
        osrm_mode = "self_hosted" if own_url else "public"
        shown: dict[str, float] = {}

        if user_input is not None:
            texts = {key: (user_input.get(key) or "").strip() for key in texts}
            osrm_mode = user_input[CONF_OSRM_MODE]
            shown = {n.key: user_input[n.key] for n in numbers}

            department = normalize_department(texts[CONF_DEPARTMENT])
            if texts[CONF_DEPARTMENT] and not department:
                errors[CONF_DEPARTMENT] = "invalid_department"
            if texts[CONF_OVERPASS_URL] and not _is_web_address(texts[CONF_OVERPASS_URL]):
                errors[CONF_OVERPASS_URL] = "invalid_url"
            url = texts[CONF_OSRM_URL]
            if osrm_mode == "public":
                # An address just typed in would be ignored without a word.
                if url and url != own_url.strip() and not is_public_osrm_url(url):
                    errors[CONF_OSRM_URL] = "osrm_url_unused"
                url = resolve_osrm_url(
                    DEFAULT_OSRM_URL,
                    cur.get(CONF_OSRM_TRANSPORT_MODE, DEFAULT_OSRM_TRANSPORT_MODE),
                )
            elif not _is_web_address(url) or is_public_osrm_url(url):
                errors[CONF_OSRM_URL] = "osrm_url_required"

            if not errors:
                return self._save({
                    **{key: value or None for key, value in texts.items()},
                    CONF_DEPARTMENT: department,
                    CONF_OSRM_MODE: osrm_mode,
                    CONF_OSRM_URL: url,
                    **{n.key: n.stored(shown[n.key], cur) for n in numbers},
                })

        return self.async_show_form(
            step_id="advanced",
            data_schema=vol.Schema({
                _optional(CONF_DEPARTMENT, texts[CONF_DEPARTMENT]): TextSelector(),
                **POLL_INTERVAL.field(cur, shown.get(POLL_INTERVAL.key)),
                **CACHE_TTL.field(cur, shown.get(CACHE_TTL.key)),
                _optional(CONF_TTS_SERVICE, texts[CONF_TTS_SERVICE]): voice,
                vol.Required(CONF_OSRM_MODE, default=osrm_mode): _choice(OSRM_MODES, "osrm_mode"),
                _optional(CONF_OSRM_URL, texts[CONF_OSRM_URL]): TextSelector(),
                _optional(CONF_OVERPASS_URL, texts[CONF_OVERPASS_URL]): TextSelector(),
                _optional(CONF_CUSTOM_OSM_TAGS, texts[CONF_CUSTOM_OSM_TAGS]): TextSelector(),
            }),
            errors=errors,
        )
