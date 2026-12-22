"""Shelter Finder integration."""

from __future__ import annotations

import logging
import uuid
from pathlib import Path
from typing import Any

import voluptuous as vol

from homeassistant.components import webhook as ha_webhook
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.start import async_at_started

from .alert_coordinator import AlertCoordinator
from .alert_dispatcher import AlertDispatcher
from .alert_provider_manager import AlertProviderManager
from .alert_providers.meteo_france import MeteoFranceProvider
from .cache import ShelterCache
from .const import (
    CONF_ADAPTIVE_RADIUS,
    CONF_ADAPTIVE_RADIUS_MAX,
    CONF_CACHE_TTL,
    CONF_CUSTOM_OSM_TAGS,
    CONF_DEFAULT_TRAVEL_MODE,
    CONF_DEPARTMENT,
    CONF_ENABLED_THREATS,
    CONF_MAX_RE_NOTIFICATIONS,
    CONF_METEO_FRANCE_API_KEY,
    CONF_OSRM_ENABLED,
    CONF_OSRM_MODE,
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
    CONF_OSRM_TRANSPORT_MODE,
    CONF_TTS_ENABLED,
    CONF_TTS_MEDIA_PLAYERS,
    CONF_TTS_SERVICE,
    CONF_TTS_VOLUME,
    CONF_WEBHOOK_ID,
    DEFAULT_ADAPTIVE_RADIUS_MAX,
    DEFAULT_CACHE_TTL,
    DEFAULT_MAX_RE_NOTIFICATIONS,
    DEFAULT_OSRM_ENABLED,
    DEFAULT_OSRM_MODE,
    DEFAULT_OSRM_URL,
    DEFAULT_OVERPASS_URL,
    DEFAULT_PROVIDER_AUTO_CANCEL,
    DEFAULT_PROVIDER_MIN_SEVERITY,
    DEFAULT_PROVIDER_POLL_INTERVAL,
    DEFAULT_RADIUS,
    DEFAULT_RE_NOTIFICATION_INTERVAL,
    DEFAULT_OSRM_TRANSPORT_MODE,
    DEFAULT_TRAVEL_MODE,
    DEFAULT_TTS_VOLUME,
    DOMAIN,
    PROVIDER_POLL_INTERVAL_MAX,
    PROVIDER_POLL_INTERVAL_MIN,
    SHELTER_TYPES,
    THREAT_TYPES,
    VERSION,
)
from .coordinator import ListStatus, ShelterUpdateCoordinator
from .department import DepartmentResolver
from .overpass import OverpassClient
from .routing import RoutingService, is_public_osrm_url, resolve_osrm_url
from .tts_service import TTSService
from .webhook import async_handle_webhook

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.SENSOR,
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
]


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Set up the Shelter Finder domain."""
    hass.data.setdefault(DOMAIN, {})
    return True


async def _register_frontend(hass: HomeAssistant) -> None:
    """Register the JS card as a Lovelace resource (once per HA instance)."""
    if hass.data.get(DOMAIN, {}).get("_frontend_registered"):
        return
    # Use the async API (HA 2024.7+)
    from homeassistant.components.http import StaticPathConfig
    await hass.http.async_register_static_paths(
        [StaticPathConfig("/shelter_finder", str(Path(__file__).parent / "www"), False)]
    )
    from homeassistant.components.frontend import add_extra_js_url
    # With the version, so that browsers do not keep the card of the previous one.
    add_extra_js_url(hass, f"/shelter_finder/shelter-map-card.js?v={VERSION}")
    hass.data.setdefault(DOMAIN, {})["_frontend_registered"] = True


def _build_alert_provider_manager(
    hass: HomeAssistant,
    session,
    config: dict,
    dispatcher: AlertDispatcher,
    entry_id: str = "",
) -> AlertProviderManager | None:
    """Build the FR-Alert manager from config; returns None if no provider is enabled."""
    if config.get(CONF_REMOVED_GEORISQUES):
        _LOGGER.warning(
            "The Georisques source was removed in v0.6.6 (it lists permanent "
            "risks, not alerts) and is ignored. Enable Meteo-France in the "
            "options to receive automatic alerts; saving the options clears "
            "this warning"
        )

    providers = []
    if config.get(CONF_PROVIDER_METEO_FRANCE, False):
        providers.append(MeteoFranceProvider(
            session=session,
            api_key=config.get(CONF_METEO_FRANCE_API_KEY),
            department_resolver=DepartmentResolver(session, config.get(CONF_DEPARTMENT)),
        ))
    if not providers:
        return None

    raw_interval = int(config.get(CONF_PROVIDER_POLL_INTERVAL, DEFAULT_PROVIDER_POLL_INTERVAL))
    polling_interval = max(PROVIDER_POLL_INTERVAL_MIN, min(PROVIDER_POLL_INTERVAL_MAX, raw_interval))

    return AlertProviderManager(
        hass=hass,
        providers=providers,
        dispatcher=dispatcher,
        entry_id=entry_id,
        polling_interval=polling_interval,
        auto_cancel=bool(config.get(CONF_PROVIDER_AUTO_CANCEL, DEFAULT_PROVIDER_AUTO_CANCEL)),
        min_severity=config.get(CONF_PROVIDER_MIN_SEVERITY, DEFAULT_PROVIDER_MIN_SEVERITY),
    )


def _correct_public_osrm_url(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Store the public OSRM server matching the transport mode.

    Up to v0.6.5 the car-only server was saved for walking too.
    """
    config = {**entry.data, **entry.options}
    stored = config.get(CONF_OSRM_URL)
    if not stored:
        return
    url = resolve_osrm_url(
        stored, config.get(CONF_OSRM_TRANSPORT_MODE, DEFAULT_OSRM_TRANSPORT_MODE),
    )
    if url != stored:
        _LOGGER.info("Public OSRM server changed from %s to %s", stored, url)
        hass.config_entries.async_update_entry(
            entry, options={**entry.options, CONF_OSRM_URL: url},
        )


def _show_onboarding(
    hass: HomeAssistant,
    entry: ConfigEntry,
    coordinator: ShelterUpdateCoordinator,
    webhook_id: str,
) -> None:
    """Tell what is set up, and keep it true until there is a shelter list."""
    from homeassistant.components.persistent_notification import async_create as pn_create

    shown: ListStatus | None = None

    @callback
    def _show() -> None:
        nonlocal shown
        if coordinator.list_status == shown or shown == ListStatus.UP_TO_DATE:
            return
        shown = coordinator.list_status
        if coordinator.has_list:
            shelters = (
                f"{len(coordinator.data)} shelter(s) found within {coordinator.search_radius}m"
            )
        elif shown == ListStatus.MISSING:
            shelters = (
                "The shelter list could not be downloaded yet, new tries are automatic. "
                "Alerts work, without a shelter to go to"
            )
        else:
            shelters = "Shelters are still being searched"
        pn_create(
            hass,
            (
                f"Shelter Finder installed!\n\n"
                f"- {len(coordinator.persons)} person(s) tracked\n"
                f"- {shelters}\n"
                f"- Webhook: `/api/webhook/{webhook_id}`\n\n"
                f"Add the map card: Edit dashboard > + > Shelter Finder Map\n"
                f"Test: Services > shelter_finder.trigger_alert"
            ),
            title="Shelter Finder",
            notification_id=f"{DOMAIN}_onboarding",
        )

    _show()
    entry.async_on_unload(coordinator.async_add_listener(_show))


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up Shelter Finder from a config entry."""
    hass.data.setdefault(DOMAIN, {})
    await _register_frontend(hass)

    # Before listening: this change must not cause a reload.
    _correct_public_osrm_url(hass, entry)
    # Before reading the options: any later change, even while the setup is
    # still running, reloads the entry once the setup is over.
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    config = {**entry.data, **entry.options}
    persons = config.get(CONF_PERSONS, [])
    search_radius = config.get(CONF_SEARCH_RADIUS, DEFAULT_RADIUS)
    # The first setup saves one, the options the other, which is then newer.
    travel_mode = (
        config.get(CONF_OSRM_TRANSPORT_MODE)
        or config.get(CONF_DEFAULT_TRAVEL_MODE, DEFAULT_TRAVEL_MODE)
    )
    overpass_url = config.get(CONF_OVERPASS_URL, DEFAULT_OVERPASS_URL)
    cache_ttl = config.get(CONF_CACHE_TTL, DEFAULT_CACHE_TTL)
    adaptive_radius = config.get(CONF_ADAPTIVE_RADIUS, True)
    adaptive_radius_max = config.get(CONF_ADAPTIVE_RADIUS_MAX, DEFAULT_ADAPTIVE_RADIUS_MAX)
    re_notif_interval = config.get(CONF_RE_NOTIFICATION_INTERVAL, DEFAULT_RE_NOTIFICATION_INTERVAL)
    max_re_notif = config.get(CONF_MAX_RE_NOTIFICATIONS, DEFAULT_MAX_RE_NOTIFICATIONS)

    custom_tags_str = config.get(CONF_CUSTOM_OSM_TAGS, "")
    custom_tags = [t.strip() for t in custom_tags_str.split(",") if t.strip()] if custom_tags_str else None

    session = async_get_clientsession(hass)

    osrm_enabled = config.get(CONF_OSRM_ENABLED, DEFAULT_OSRM_ENABLED)
    osrm_mode = config.get(CONF_OSRM_MODE, DEFAULT_OSRM_MODE)
    osrm_transport = config.get(CONF_OSRM_TRANSPORT_MODE, DEFAULT_OSRM_TRANSPORT_MODE)
    osrm_url = resolve_osrm_url(config.get(CONF_OSRM_URL) or DEFAULT_OSRM_URL, osrm_transport)

    # Safety net: warn if the declared OSRM mode doesn't match the URL shape.
    # The mode is informational (selected in OptionsFlow "Routage") but the
    # actual routing is driven by the URL. A mismatch usually means the user
    # switched mode without updating the URL (or vice versa).
    if osrm_enabled:
        url_is_public_default = is_public_osrm_url(osrm_url)
        if osrm_mode == "self_hosted" and url_is_public_default:
            _LOGGER.warning(
                "Shelter Finder: OSRM mode is 'self_hosted' but URL is still the "
                "public default (%s). Update the OSRM URL in options or switch "
                "the mode back to 'public'. Falling through with the configured URL.",
                osrm_url,
            )
        elif osrm_mode == "public" and not url_is_public_default:
            _LOGGER.warning(
                "Shelter Finder: OSRM mode is 'public' but URL (%s) is not the "
                "public default. If this is a self-hosted instance, switch the "
                "mode to 'self_hosted' in options.",
                osrm_url,
            )
    transport_mode = "driving" if osrm_transport == "driving" else "foot"
    routing_service = RoutingService(
        session=session,
        enabled=osrm_enabled,
        url=osrm_url,
        transport_mode=transport_mode,
    )

    entry.async_on_unload(routing_service.close)

    storage_dir = Path(hass.config.path(".storage"))
    cache = ShelterCache(storage_dir, ttl_hours=cache_ttl)
    overpass_client = OverpassClient(session=session, url=overpass_url, tags=custom_tags)

    coordinator = ShelterUpdateCoordinator(
        hass=hass,
        cache=cache,
        overpass_client=overpass_client,
        persons=persons,
        search_radius=search_radius,
        adaptive_radius=adaptive_radius,
        adaptive_radius_max=adaptive_radius_max,
    )

    # The download comes last, in the background: Overpass is often slow or
    # down, and the alerts work without the list.
    await coordinator.async_load_saved()

    alert_coordinator = AlertCoordinator(
        hass=hass,
        shelter_coordinator=coordinator,
        persons=persons,
        travel_mode=travel_mode,
        re_notification_interval=re_notif_interval,
        max_re_notifications=max_re_notif,
        routing_service=routing_service,
        enabled_threats=config.get(CONF_ENABLED_THREATS),
    )

    tts_service = TTSService(
        hass=hass,
        enabled=config.get(CONF_TTS_ENABLED, False),
        configured_service=config.get(CONF_TTS_SERVICE) or None,
        configured_players=config.get(CONF_TTS_MEDIA_PLAYERS, []) or [],
        volume=config.get(CONF_TTS_VOLUME, DEFAULT_TTS_VOLUME),
    )

    dispatcher = AlertDispatcher(hass, coordinator, alert_coordinator, tts_service)
    dispatcher.async_start()
    entry.async_on_unload(dispatcher.async_stop)

    hass.data[DOMAIN][entry.entry_id] = {
        "coordinator": coordinator,
        "alert_coordinator": alert_coordinator,
        "dispatcher": dispatcher,
        "cache": cache,
        "routing_service": routing_service,
        "tts_service": tts_service,
    }

    provider_manager = _build_alert_provider_manager(
        hass=hass,
        session=session,
        config=config,
        dispatcher=dispatcher,
        entry_id=entry.entry_id,
    )
    hass.data[DOMAIN][entry.entry_id]["alert_provider_manager"] = provider_manager

    if not hass.services.has_service(DOMAIN, "trigger_alert"):
        _register_services(hass)

    webhook_id = config.get(CONF_WEBHOOK_ID, entry.entry_id)
    try:
        ha_webhook.async_register(hass, DOMAIN, "Shelter Finder Alert", webhook_id, async_handle_webhook)
    except ValueError:
        _LOGGER.debug("Webhook %s already registered, skipping", webhook_id)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    if provider_manager is not None:
        # Once started: before that, an alert would find neither the phones nor
        # the position of the people.
        async def _start_alerts(_hass: HomeAssistant) -> None:
            await provider_manager.async_start()

        entry.async_on_unload(async_at_started(hass, _start_alerts))

    _show_onboarding(hass, entry, coordinator, webhook_id)
    coordinator.async_start(entry)

    return True


async def _async_options_updated(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Apply new options at once instead of at the next restart."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    config = {**entry.data, **entry.options}
    webhook_id = config.get(CONF_WEBHOOK_ID, entry.entry_id)
    ha_webhook.async_unregister(hass, webhook_id)

    entry_data = hass.data.get(DOMAIN, {}).get(entry.entry_id, {})
    provider_manager = entry_data.get("alert_provider_manager")
    if provider_manager is not None:
        await provider_manager.async_stop()

    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id, None)

    return unload_ok


def _iter_entry_data(hass: HomeAssistant):
    """Yield per-entry data dicts stored under hass.data[DOMAIN].

    Skips non-dict sentinel values (e.g. `_frontend_registered: True`) and
    dicts that don't look like config-entry payloads.
    """
    for value in hass.data.get(DOMAIN, {}).values():
        if isinstance(value, dict) and "coordinator" in value:
            yield value


def _register_services(hass: HomeAssistant) -> None:
    """Register Shelter Finder services."""

    async def handle_trigger_alert(call: ServiceCall) -> None:
        for entry_data in _iter_entry_data(hass):
            entry_data["dispatcher"].trigger(
                call.data["threat_type"],
                triggered_by="service",
                drill=call.data["drill"],
                message=call.data["message"],
            )

    async def handle_cancel_alert(call: ServiceCall) -> None:
        for entry_data in _iter_entry_data(hass):
            entry_data["dispatcher"].cancel()

    async def handle_refresh_shelters(call: ServiceCall) -> None:
        for entry_data in _iter_entry_data(hass):
            await entry_data["coordinator"].async_force_refresh()

    async def handle_add_custom_poi(call: ServiceCall) -> None:
        name = call.data["name"]
        lat = call.data["latitude"]
        lon = call.data["longitude"]
        shelter_type = call.data["shelter_type"]
        notes = call.data.get("notes", "")

        for entry_data in _iter_entry_data(hass):
            if "cache" in entry_data:
                cache = entry_data["cache"]
                pois = await hass.async_add_executor_job(cache.load_pois)
                pois.append({
                    "id": uuid.uuid4().hex,
                    "name": name,
                    "latitude": lat,
                    "longitude": lon,
                    "shelter_type": shelter_type,
                    "notes": notes,
                    "source": "manual",
                })
                await hass.async_add_executor_job(cache.save_pois, pois)
                if "coordinator" in entry_data:
                    await entry_data["coordinator"].async_force_refresh()

    async def handle_confirm_safe(call: ServiceCall) -> None:
        for entry_data in _iter_entry_data(hass):
            entry_data["dispatcher"].confirm_safe(call.data["person"])

    hass.services.async_register(
        DOMAIN, "trigger_alert", handle_trigger_alert,
        schema=vol.Schema({
            vol.Required("threat_type"): vol.In(THREAT_TYPES),
            vol.Optional("message", default=""): cv.string,
            vol.Optional("drill", default=False): cv.boolean,
        }),
    )
    hass.services.async_register(DOMAIN, "cancel_alert", handle_cancel_alert)
    hass.services.async_register(DOMAIN, "refresh_shelters", handle_refresh_shelters)
    hass.services.async_register(
        DOMAIN, "add_custom_poi", handle_add_custom_poi,
        schema=vol.Schema({
            vol.Required("name"): cv.string,
            vol.Required("latitude"): vol.Coerce(float),
            vol.Required("longitude"): vol.Coerce(float),
            vol.Required("shelter_type"): vol.In(SHELTER_TYPES),
            vol.Optional("notes", default=""): cv.string,
        }),
    )
    hass.services.async_register(
        DOMAIN, "confirm_safe", handle_confirm_safe,
        schema=vol.Schema({vol.Required("person"): cv.string}),
    )
