"""Constants for Shelter Finder."""

from __future__ import annotations

DOMAIN = "shelter_finder"

# Must match manifest.json (checked by the tests).
VERSION = "0.7.0"
# Sent to every external service. No personal data in here.
USER_AGENT = f"ShelterFinder-HomeAssistant/{VERSION}"

# ---------------------------------------------------------------------------
# Core config keys
# ---------------------------------------------------------------------------
CONF_PERSONS = "persons"
CONF_SEARCH_RADIUS = "search_radius"
CONF_LANGUAGE = "language"
CONF_ENABLED_THREATS = "enabled_threats"
CONF_DEFAULT_TRAVEL_MODE = "default_travel_mode"
CONF_OVERPASS_URL = "overpass_url"
CONF_CACHE_TTL = "cache_ttl"
CONF_CUSTOM_OSM_TAGS = "custom_osm_tags"
CONF_WEBHOOK_ID = "webhook_id"
CONF_RE_NOTIFICATION_INTERVAL = "re_notification_interval"
CONF_MAX_RE_NOTIFICATIONS = "max_re_notifications"
CONF_ADAPTIVE_RADIUS = "adaptive_radius"
CONF_ADAPTIVE_RADIUS_MAX = "adaptive_radius_max"

# Defaults
DEFAULT_RADIUS = 2000
DEFAULT_LANGUAGE = "fr"
DEFAULT_TRAVEL_MODE = "walking"
DEFAULT_OVERPASS_URL = "https://overpass.kumi.systems/api/interpreter"
DEFAULT_CACHE_TTL = 24  # hours
DEFAULT_RE_NOTIFICATION_INTERVAL = 5  # minutes
DEFAULT_MAX_RE_NOTIFICATIONS = 3
DEFAULT_ADAPTIVE_RADIUS_MAX = 15000  # meters
ADAPTIVE_RADIUS_MIN_RESULTS = 3
# Parks and pitches are everywhere in town: only the nearest of each person.
MAX_OPEN_SPACES = 20
# A smaller one is too close to buildings to protect from their fall.
MIN_OPEN_SPACE_M = 50

# Per-person distance cutoff applied before ranking shelters, to prevent
# recommending a far-away shelter (pulled into the global pool by another
# person's zone) just because its type-score is high. See v0.6.3.
SHELTER_DISTANCE_CUTOFF_MULTIPLIER = 1.5   # initial cutoff = search_radius * 1.5
SHELTER_DISTANCE_CUTOFF_WIDEN = 3.0        # widen to search_radius * 3.0 if < 3 candidates
SHELTER_DISTANCE_CUTOFF_MIN_CANDIDATES = 3
SHELTER_DISTANCE_CUTOFF_FALLBACK_M = 5000  # fallback radius when search_radius unavailable

# Threat types.
# Note: "attack" and "armed_conflict" are deliberately not mapped by any
# FR-Alert provider — no public government source currently exposes those
# categories. They remain available for manual / webhook / button triggers.
THREAT_TYPES = [
    "storm",
    "earthquake",
    "attack",
    "armed_conflict",
    "flood",
    "nuclear_chemical",
]

# Shelter types
SHELTER_TYPES = [
    "subway",
    "bunker",
    "civic",
    "school",
    "worship",
    "shelter",
    "sports",
    "hospital",
    "government",
    "police",
    "open_space",
    "underground_parking",
]

# Shown to the user; also names the places that have none in OpenStreetMap.
SHELTER_LABELS_FR: dict[str, str] = {
    "subway": "Station de métro",
    "bunker": "Bunker",
    "civic": "Mairie ou bâtiment public",
    "school": "École",
    "worship": "Lieu de culte",
    "shelter": "Abri",
    "sports": "Gymnase",
    "hospital": "Hôpital",
    "government": "Bâtiment officiel",
    "police": "Commissariat",
    "open_space": "Espace dégagé",
    "underground_parking": "Parking souterrain",
}

# Threat → shelter scoring matrix
THREAT_SHELTER_SCORES: dict[str, dict[str, int]] = {
    "storm": {"subway": 10, "bunker": 9, "civic": 8, "school": 7, "worship": 6, "shelter": 5, "sports": 4, "hospital": 3, "government": 3, "police": 5, "open_space": 1, "underground_parking": 6},
    "earthquake": {"open_space": 10, "sports": 7, "shelter": 5, "school": 4, "subway": 2, "bunker": 2, "civic": 3, "worship": 3, "hospital": 4, "government": 3, "police": 3, "underground_parking": 1},
    "attack": {"bunker": 10, "subway": 9, "police": 9, "civic": 7, "worship": 6, "school": 5, "hospital": 4, "government": 6, "shelter": 3, "sports": 2, "open_space": 1, "underground_parking": 7},
    "armed_conflict": {"bunker": 10, "subway": 10, "police": 6, "civic": 6, "school": 5, "hospital": 4, "government": 5, "worship": 4, "shelter": 3, "sports": 2, "open_space": 1, "underground_parking": 9},
    "flood": {"civic": 8, "school": 7, "worship": 6, "sports": 5, "hospital": 7, "government": 7, "police": 5, "shelter": 4, "open_space": 3, "subway": 1, "bunker": 1, "underground_parking": 0},
    "nuclear_chemical": {"bunker": 10, "subway": 8, "civic": 4, "government": 4, "police": 3, "hospital": 3, "school": 3, "worship": 2, "shelter": 1, "sports": 1, "open_space": 0, "underground_parking": 8},
}

# A place rated less for the threat is never recommended during an alert.
MIN_SUITABLE_RATING = 3
# From this rating on, a place is said to be good for a threat.
GOOD_RATING = 5
# Travel time that costs one point of rating.
MINUTES_PER_POINT = 5
# Someone who moves this far may need another place (m).
MOVED_M = 100

# Default OSM tags for Overpass queries. "&" joins conditions that must all hold.
# What is really usable is decided afterwards, by overpass.classify.
DEFAULT_OSM_TAGS = [
    "building=bunker",
    "military=bunker",
    "railway=station",
    "station=subway",
    "amenity=parking&parking=underground",
    "amenity=hospital",
    "building=hospital",
    "amenity=school",
    "building=school",
    "amenity=police",
    "amenity=townhall",
    "building=civic",
    "building=government",
    "leisure=sports_centre",
    "amenity=place_of_worship",
    "amenity=shelter",
    "leisure=park",
    "leisure=pitch",
]

# Travel modes
TRAVEL_MODES = ["walking", "driving"]

# Walking/driving speed estimates (m/s) for ETA calculation
TRAVEL_SPEEDS = {
    "walking": 1.4,   # ~5 km/h
    "driving": 8.3,   # ~30 km/h (urban average)
}

# ---------------------------------------------------------------------------
# v0.6 — FR-Alert providers (Sources & Rayon)
# ---------------------------------------------------------------------------
CONF_PROVIDER_METEO_FRANCE = "provider_meteo_france"
CONF_PROVIDER_POLL_INTERVAL = "provider_poll_interval"
CONF_PROVIDER_MIN_SEVERITY = "provider_min_severity"
CONF_PROVIDER_AUTO_CANCEL = "provider_auto_cancel"
CONF_METEO_FRANCE_API_KEY = "meteo_france_api_key"
METEO_FRANCE_PORTAL_URL = "https://portail-api.meteofrance.fr/"
CONF_DEPARTMENT = "department"  # optional, wins over the zone.home lookup

DEFAULT_PROVIDER_METEO_FRANCE = False
DEFAULT_PROVIDER_POLL_INTERVAL = 60  # seconds
PROVIDER_POLL_INTERVAL_MIN = 30
PROVIDER_POLL_INTERVAL_MAX = 300
DEFAULT_PROVIDER_MIN_SEVERITY = "severe"
DEFAULT_PROVIDER_AUTO_CANCEL = True

# Removed in v0.6.6 (it lists permanent risks, not alerts). May still be
# present in the options of older installs: ignored with a warning.
CONF_REMOVED_GEORISQUES = "provider_georisques"

SEVERITY_LEVELS = ["minor", "moderate", "severe", "extreme"]
SEVERITY_RANK: dict[str, int] = {level: idx for idx, level in enumerate(SEVERITY_LEVELS)}

# ---------------------------------------------------------------------------
# v0.6 — OSRM routing (Routage)
# ---------------------------------------------------------------------------
CONF_OSRM_ENABLED = "osrm_enabled"
CONF_OSRM_URL = "osrm_url"
CONF_OSRM_MODE = "osrm_mode"
CONF_OSRM_TRANSPORT_MODE = "osrm_transport_mode"

DEFAULT_OSRM_ENABLED = False
DEFAULT_OSRM_MODE = "public"
DEFAULT_OSRM_TRANSPORT_MODE = "walking"

# Public servers. router.project-osrm.org only knows cars: it answers "foot"
# requests with a driving route, so walking needs its own server.
OSRM_PUBLIC_URLS = {
    "walking": "https://routing.openstreetmap.de/routed-foot",
    "driving": "https://router.project-osrm.org",
}
DEFAULT_OSRM_URL = OSRM_PUBLIC_URLS[DEFAULT_OSRM_TRANSPORT_MODE]

OSRM_MODES = ["public", "self_hosted"]
OSRM_TRANSPORT_MODES = ["walking", "driving"]

# ---------------------------------------------------------------------------
# v0.6 — TTS announcements (Notifications)
# ---------------------------------------------------------------------------
CONF_TTS_ENABLED = "tts_enabled"
CONF_TTS_SERVICE = "tts_service"
CONF_TTS_MEDIA_PLAYERS = "tts_media_players"
CONF_TTS_VOLUME = "tts_volume"

DEFAULT_TTS_ENABLED = False
DEFAULT_TTS_SERVICE = "auto"
DEFAULT_TTS_MEDIA_PLAYERS: list[str] = []

# TTS defaults
DEFAULT_TTS_VOLUME = 0.8  # 0.0-1.0, applied to media_player before speaking
DEFAULT_TTS_BUFFER_SECONDS = 2  # extra seconds after estimated duration

# Auto-detection order: first match wins (service name only, domain is "tts").
TTS_SERVICE_CANDIDATES: list[str] = [
    "google_translate_say",
    "cloud_say",
    "speak",
]

# ---------------------------------------------------------------------------
# v0.6 — Drill mode (service parameter, scaffolded here for shared use)
# ---------------------------------------------------------------------------
CONF_DRILL = "drill"
DEFAULT_DRILL = False

# French labels for threat types (used in voice announcements and UI;
# ASCII-only to maximize TTS engine compatibility — no accents).
THREAT_LABELS_FR: dict[str, str] = {
    "storm": "tempete",
    "earthquake": "seisme",
    "attack": "attaque",
    "armed_conflict": "conflit arme",
    "flood": "inondation",
    "nuclear_chemical": "nucleaire chimique",
}
