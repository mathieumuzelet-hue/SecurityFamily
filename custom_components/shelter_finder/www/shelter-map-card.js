// Shelter Finder Map Card — Lovelace custom card
// Vanilla HTMLElement approach — no Lit dependency

const CARD_VERSION = "0.7.0"; // must match manifest.json (checked by the tests)
const LEAFLET_CSS_URL = "https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.css";
const LEAFLET_JS_URL = "https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.js";
const PERSON_COLORS = ["#3182ce", "#e53e3e", "#38a169", "#d69e2e", "#805ad5", "#dd6b20", "#319795", "#b83280"];
// Same types and names as SHELTER_LABELS_FR in const.py (checked by the tests).
// Pictograms: Material Design Icons 7.4.47, https://pictogrammers.com, Apache 2.0.
const SHELTER_KINDS = {
  subway: {
    label: "Station de m\u00e9tro", color: "#2b6cb0",
    icon: "M18,11H13V6H18M16.5,17A1.5,1.5 0 0,1 15,15.5A1.5,1.5 0 0,1 16.5,14A1.5,1.5 0 0,1 18,15.5A1.5,1.5 0 0,1 16.5,17M11,11H6V6H11M7.5,17A1.5,1.5 0 0,1 6,15.5A1.5,1.5 0 0,1 7.5,14A1.5,1.5 0 0,1 9,15.5A1.5,1.5 0 0,1 7.5,17M12,2C7.58,2 4,2.5 4,6V15.5A3.5,3.5 0 0,0 7.5,19L6,20.5V21H18V20.5L16.5,19A3.5,3.5 0 0,0 20,15.5V6C20,2.5 16.42,2 12,2Z",
  },
  bunker: {
    label: "Bunker", color: "#c53030",
    icon: "M11,13H13V16H16V11H18L12,6L6,11H8V16H11V13M12,1L21,5V11C21,16.55 17.16,21.74 12,23C6.84,21.74 3,16.55 3,11V5L12,1Z",
  },
  civic: {
    label: "Mairie ou b\u00e2timent public", color: "#2c7a7b",
    icon: "M21 10H17V8L12.5 6.2V4H15V2H11.5V6.2L7 8V10H3C2.45 10 2 10.45 2 11V22H10V17H14V22H22V11C22 10.45 21.55 10 21 10M8 20H4V17H8V20M8 15H4V12H8V15M12 8C12.55 8 13 8.45 13 9S12.55 10 12 10 11 9.55 11 9 11.45 8 12 8M14 15H10V12H14V15M20 20H16V17H20V20M20 15H16V12H20V15Z",
  },
  school: {
    label: "\u00c9cole", color: "#b7791f",
    icon: "M12,3L1,9L12,15L21,10.09V17H23V9M5,13.18V17.18L12,21L19,17.18V13.18L12,17L5,13.18Z",
  },
  worship: {
    label: "Lieu de culte", color: "#6b46c1",
    icon: "M11.43 9.67C11.47 9.78 11.5 9.88 11.5 10V15.22C11.5 15.72 11.31 16.2 10.97 16.57L8.18 19.62L4.78 16.22L6 15L8.8 2.86C8.92 2.36 9.37 2 9.89 2C10.5 2 11 2.5 11 3.11V8.07C10.84 8.03 10.67 8 10.5 8C9.4 8 8.5 8.9 8.5 10V13C8.5 13.28 8.72 13.5 9 13.5S9.5 13.28 9.5 13V10C9.5 9.45 9.95 9 10.5 9C10.69 9 10.85 9.07 11 9.16C11.12 9.23 11.21 9.32 11.3 9.42C11.33 9.46 11.36 9.5 11.38 9.55C11.4 9.59 11.42 9.63 11.43 9.67M2 19L6 22L7.17 20.73L3.72 17.28L2 19M18 15L15.2 2.86C15.08 2.36 14.63 2 14.11 2C13.5 2 13 2.5 13 3.11V8.07C13.16 8.03 13.33 8 13.5 8C14.6 8 15.5 8.9 15.5 10V13C15.5 13.28 15.28 13.5 15 13.5S14.5 13.28 14.5 13V10C14.5 9.45 14.05 9 13.5 9C13.31 9 13.15 9.07 13 9.16C12.88 9.23 12.79 9.32 12.71 9.42C12.68 9.46 12.64 9.5 12.62 9.55C12.6 9.59 12.58 9.63 12.57 9.67C12.53 9.78 12.5 9.88 12.5 10V15.22C12.5 15.72 12.69 16.2 13.03 16.57L15.82 19.62L19.22 16.22L18 15M20.28 17.28L16.83 20.73L18 22L22 19L20.28 17.28Z",
  },
  shelter: {
    label: "Abri", color: "#4a5568",
    icon: "M19 16H22L12 7L2 16H5L12 9.69L19 16M7 8.81V7H4V11.5L7 8.81Z",
  },
  sports: {
    label: "Gymnase", color: "#c05621",
    icon: "M2.34,14.63C2.94,14.41 3.56,14.3 4.22,14.3C5.56,14.3 6.73,14.72 7.73,15.56L4.59,18.7C3.53,17.5 2.78,16.13 2.34,14.63M15.56,9.8C17.53,11.27 19.66,11.63 21.94,10.88C21.97,11.09 22,11.47 22,12C22,13.03 21.75,14.18 21.28,15.45C20.81,16.71 20.23,17.73 19.55,18.5L13.22,12.19L15.56,9.8M8.77,16.64C9.83,18.17 10.05,19.84 9.42,21.66C8,21.25 6.73,20.61 5.67,19.73L8.77,16.64M12.19,13.22L18.5,19.55C16.33,21.45 13.78,22.25 10.88,21.94C11.09,21.28 11.2,20.56 11.2,19.78C11.2,19.16 11.06,18.43 10.78,17.6C10.5,16.77 10.17,16.09 9.8,15.56L12.19,13.22M8.81,14.5C7.88,13.67 6.8,13.15 5.58,12.91C4.36,12.68 3.19,12.75 2.06,13.13C2.03,12.91 2,12.53 2,12C2,10.97 2.25,9.82 2.72,8.55C3.19,7.29 3.77,6.27 4.45,5.5L11.11,12.19L8.81,14.5M15.56,7.73C14.22,6.08 13.91,4.28 14.63,2.34C15.25,2.5 15.96,2.8 16.76,3.26C17.55,3.71 18.2,4.16 18.7,4.59L15.56,7.73M21.66,9.38C21.06,9.59 20.44,9.7 19.78,9.7C18.69,9.7 17.64,9.38 16.64,8.72L19.73,5.67C20.61,6.77 21.25,8 21.66,9.38M12.19,11.11L5.5,4.45C7.67,2.55 10.22,1.75 13.13,2.06C12.91,2.72 12.8,3.44 12.8,4.22C12.8,4.94 12.96,5.75 13.29,6.66C13.62,7.56 14,8.28 14.5,8.81L12.19,11.11Z",
  },
  hospital: {
    label: "H\u00f4pital", color: "#b83280",
    icon: "M2,22V7A1,1 0 0,1 3,6H7V2H17V6H21A1,1 0 0,1 22,7V22H14V17H10V22H2M9,4V10H11V8H13V10H15V4H13V6H11V4H9M4,20H8V17H4V20M4,15H8V12H4V15M16,20H20V17H16V20M16,15H20V12H16V15M10,15H14V12H10V15Z",
  },
  government: {
    label: "B\u00e2timent officiel", color: "#744210",
    icon: "M18,15H16V17H18M18,11H16V13H18M20,19H12V17H14V15H12V13H14V11H12V9H20M10,7H8V5H10M10,11H8V9H10M10,15H8V13H10M10,19H8V17H10M6,7H4V5H6M6,11H4V9H6M6,15H4V13H6M6,19H4V17H6M12,7V3H2V21H22V7H12Z",
  },
  police: {
    label: "Commissariat", color: "#2a4365",
    icon: "M22 4L20 2C18.85 2.64 17.4 3 16 3C14.6 3 13.14 2.63 12 2C10.86 2.63 9.4 3 8 3C6.6 3 5.15 2.64 4 2L2 4C2 4 4 6 4 8S2 14 2 16C2 20 12 22 12 22S22 20 22 16C22 14 20 10 20 8S22 4 22 4M15.05 16.45L11.97 14.59L8.9 16.45L9.72 12.95L7 10.61L10.58 10.3L11.97 7L13.37 10.29L16.95 10.6L14.23 12.94L15.05 16.45Z",
  },
  open_space: {
    label: "Espace d\u00e9gag\u00e9", color: "#2f855a",
    icon: "M11,21V16.74C10.53,16.91 10.03,17 9.5,17C7,17 5,15 5,12.5C5,11.23 5.5,10.09 6.36,9.27C6.13,8.73 6,8.13 6,7.5C6,5 8,3 10.5,3C12.06,3 13.44,3.8 14.25,5C14.33,5 14.41,5 14.5,5A5.5,5.5 0 0,1 20,10.5A5.5,5.5 0 0,1 14.5,16C14,16 13.5,15.93 13,15.79V21H11Z",
  },
  underground_parking: {
    label: "Parking souterrain", color: "#0987a0",
    icon: "M13.2,11H10V7H13.2A2,2 0 0,1 15.2,9A2,2 0 0,1 13.2,11M13,3H6V21H10V15H13A6,6 0 0,0 19,9C19,5.68 16.31,3 13,3Z",
  },
};
// Types added since, or by hand.
const OTHER_KIND = { label: "Lieu", color: "#4a5568", icon: SHELTER_KINDS.shelter.icon };
const STAR_ICON = "M12,17.27L18.18,21L16.54,13.97L22,9.24L14.81,8.62L12,2L9.19,8.62L2,9.24L7.45,13.97L5.82,21L12,17.27Z";

// Same order as THREAT_TYPES in const.py.
const THREAT_NAMES = {
  storm: "temp\u00eate",
  earthquake: "s\u00e9isme",
  attack: "attaque",
  armed_conflict: "conflit arm\u00e9",
  flood: "inondation",
  nuclear_chemical: "nucl\u00e9aire ou chimique",
};

// Same limits as GOOD_RATING and MIN_SUITABLE_RATING in const.py.
const GOOD_RATING = 5;
const MIN_SUITABLE_RATING = 3;

// The sensors say "unknown" both while they search (about 3 seconds) and when
// there is nothing: wait before saying that there is nothing.
const SEARCH_MS = 5000;

// Width of the markers, in pixels.
const MARKER_PX = { star: 44, normal: 28, small: 20, person: 36 };
const MARKER_LEVEL = { star: 2000, normal: 0, small: -500 }; // people are at 1000
// From the centre of a star to a person or another star: both can be read.
const STAR_GAP_PX = 36;

// By value of the shelter_list attribute of binary_sensor.alert
const LIST_NOTICES = {
  searching: "Recherche des abris en cours\u2026",
  missing: "Liste des abris indisponible pour l'instant. Nouvel essai automatique.",
  outdated: "Liste des abris ancienne, mise \u00e0 jour en attente.",
};

const OSM_LINK = '<a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>';
// The shelters come from OpenStreetMap, whatever the background.
const SHELTERS_ATTRIBUTION = " | Abris : &copy; " + OSM_LINK;

// Plan IGN: free, no key, France only (404 elsewhere).
const IGN_SOURCE = {
  url: "https://data.geopf.fr/wmts?SERVICE=WMTS&REQUEST=GetTile&VERSION=1.0.0" +
    "&LAYER=GEOGRAPHICALGRIDSYSTEMS.PLANIGNV2&STYLE=normal&TILEMATRIXSET=PM" +
    "&FORMAT=image/png&TILEMATRIX={z}&TILEROW={y}&TILECOL={x}",
  attribution: '&copy; <a href="https://geoservices.ign.fr/">IGN</a> Plan IGN' + SHELTERS_ATTRIBUTION,
  failure: "Pas de fond de carte ici : Plan IGN ne couvre que la France, ou ne r\u00e9pond pas. " +
    "Hors de France, utilisez Home Assistant 2026.10 ou plus r\u00e9cent, ou l'option tile_url.",
};
const PROXY_FAILURE = "Fond de carte indisponible pour l'instant. Nouvel essai automatique.";

// Home Assistant changes its token every 30 minutes and accepts the last two.
const TOKEN_RENEWAL_MS = 20 * 60 * 1000;
const RETRY_MIN_MS = 2000;
const RETRY_MAX_MS = 10 * 60 * 1000;

// At the start, people further than this from the centre are left out.
const NEAR_M = 10000;

let _leafletPromise = null;

function _loadLeafletScript() {
  if (window.L) return Promise.resolve(window.L);
  if (!_leafletPromise) {
    _leafletPromise = new Promise(function(resolve, reject) {
      var script = document.createElement("script");
      script.src = LEAFLET_JS_URL;
      script.onload = function() { resolve(window.L); };
      script.onerror = function() {
        _leafletPromise = null; // the next try starts again
        script.remove();
        reject(new Error("Leaflet could not be downloaded"));
      };
      document.head.appendChild(script);
    });
  }
  return _leafletPromise;
}

// Shelter names come from OpenStreetMap, which anyone can edit: every value
// put in HTML goes through this.
function _escape(value) {
  return String(value == null ? "" : value).replace(/[&<>"'`]/g, function(c) {
    return "&#" + c.charCodeAt(0) + ";";
  });
}

function _own(table, key) {
  return Object.prototype.hasOwnProperty.call(table, key) ? table[key] : undefined;
}

// The map background: picks the source, keeps its token valid, and says when
// there is nothing to show.
class TileBackground {
  constructor(L, map, config, getHass, onNotice) {
    this._L = L;
    this._map = map;
    this._config = config;
    this._getHass = getHass;
    this._onNotice = onNotice;
    this._layer = null;
    this._timer = null;
    this._renewing = false;
    this._stopped = false;
    this._retryMs = RETRY_MIN_MS;
    this._loaded = new Set();
    this._failed = new Map();
    this._evaluate = this._evaluate.bind(this);
  }

  start() {
    this._map.on("moveend", this._evaluate);
    if (this._config.tile_url) {
      var url = this._config.tile_url;
      var host = url.replace(/^https?:\/\//, "").replace("{s}.", "").split("/")[0];
      this._show({
        url: url,
        attribution: _escape(this._config.tile_attribution || host) + SHELTERS_ATTRIBUTION,
        failure: "Le fond de carte choisi (tile_url) ne r\u00e9pond pas ici.",
      });
      return Promise.resolve();
    }
    var components = (this._getHass().config || {}).components || [];
    if (components.indexOf("map_tiles") >= 0) return this._renewToken();
    this._show(IGN_SOURCE);
    return Promise.resolve();
  }

  stop() {
    this._stopped = true;
    clearTimeout(this._timer);
    this._timer = null;
    this._map.off("moveend", this._evaluate);
  }

  _show(source) {
    var self = this;
    this._source = source;
    this._layer = this._L.tileLayer(source.url, {
      attribution: source.attribution, maxNativeZoom: 19, maxZoom: 20,
    });
    function key(e) { return e.coords.z + ":" + e.coords.x + ":" + e.coords.y; }
    this._layer.on("tileload", function(e) {
      self._failed.delete(key(e));
      self._loaded.add(key(e));
    });
    this._layer.on("tileerror", function(e) {
      self._loaded.delete(key(e));
      self._failed.set(key(e), { tile: e.tile, coords: e.coords });
      // Most likely an expired token, for example after a sleep.
      if (source.token && !self._renewing) self._schedule(self._retryMs, true);
    });
    this._layer.on("tileunload", function(e) {
      self._failed.delete(key(e));
      self._loaded.delete(key(e));
    });
    this._layer.on("load", function() {
      if (!self._failed.size) self._retryMs = RETRY_MIN_MS;
      self._evaluate();
    });
    this._layer.addTo(this._map);
  }

  // Tell when most of what is on the screen is missing.
  _evaluate() {
    if (this._stopped || !this._layer) return;
    var zoom = Math.min(this._map.getZoom(), 19);
    var scale = 256 * Math.pow(2, this._map.getZoom() - zoom);
    var view = this._map.getPixelBounds();
    function visible(key) {
      var c = key.split(":").map(Number);
      return c[0] === zoom &&
        (c[1] + 1) * scale > view.min.x && c[1] * scale < view.max.x &&
        (c[2] + 1) * scale > view.min.y && c[2] * scale < view.max.y;
    }
    var failed = Array.from(this._failed.keys()).filter(visible).length;
    var loaded = Array.from(this._loaded).filter(visible).length;
    this._onNotice(failed && failed >= loaded ? this._source.failure : "");
  }

  // With `sooner`, never puts off a call that is already closer.
  _schedule(delay, sooner) {
    if (this._stopped) return;
    var at = Date.now() + delay;
    if (sooner && this._timer !== null && this._timerAt <= at) return;
    clearTimeout(this._timer);
    this._timerAt = at;
    var self = this;
    this._timer = setTimeout(function() { self._timer = null; self._renewToken(); }, delay);
  }

  async _renewToken() {
    if (this._renewing || this._stopped) return;
    this._renewing = true;
    var token = null;
    var unsupported = false;
    try {
      token = (await this._getHass().callWS({ type: "map_tiles/access_token" })).token;
    } catch (err) {
      unsupported = !!err && err.code === "unknown_command";
    }
    this._renewing = false;
    if (this._stopped) return;

    if (unsupported && !this._layer) {
      this._show(IGN_SOURCE);
      return;
    }
    if (!token) {
      if (!this._layer) this._onNotice(PROXY_FAILURE);
      this._schedule(this._nextRetry());
      return;
    }
    var url = this._proxyUrl(token);
    if (!this._layer) {
      this._onNotice("");
      this._schedule(TOKEN_RENEWAL_MS);
      this._show({ url: url, token: true, attribution: "&copy; " + OSM_LINK, failure: PROXY_FAILURE });
      return;
    }
    // The tiles already there stay: only the next ones, and those that
    // failed, use the new address.
    var hadFailures = this._failed.size > 0;
    this._layer.setUrl(url, true);
    this._schedule(hadFailures ? this._nextRetry() : TOKEN_RENEWAL_MS);
    if (hadFailures) this._reloadFailed();
  }

  _nextRetry() {
    var delay = this._retryMs;
    this._retryMs = Math.min(delay * 2, RETRY_MAX_MS);
    return delay;
  }

  _reloadFailed() {
    var self = this;
    var zoom = Math.min(this._map.getZoom(), 19);
    Array.from(this._failed.values()).forEach(function(failed) {
      if (failed.coords.z === zoom) failed.tile.src = self._layer.getTileUrl(failed.coords);
    });
  }

  _proxyUrl(token) {
    var hass = this._getHass();
    var base = "/api/map_tiles/raster/";
    // Not on the whole template: hassUrl would encode the braces.
    if (hass.hassUrl) base = hass.hassUrl(base);
    return base + "{z}/{x}/{y}.png?token=" + encodeURIComponent(token);
  }
}

function _haversine(lat1, lon1, lat2, lon2) {
  var R = 6371000;
  var dLat = (lat2 - lat1) * Math.PI / 180;
  var dLon = (lon2 - lon1) * Math.PI / 180;
  var a = Math.sin(dLat/2) * Math.sin(dLat/2) +
    Math.cos(lat1 * Math.PI / 180) * Math.cos(lat2 * Math.PI / 180) *
    Math.sin(dLon/2) * Math.sin(dLon/2);
  return R * 2 * Math.atan2(Math.sqrt(a), Math.sqrt(1-a));
}

function _isNear(a, b) {
  return _haversine(a.lat, a.lon, b.lat, b.lon) <= NEAR_M;
}

function createPersonIcon(L, name, colorIndex) {
  var color = PERSON_COLORS[colorIndex % PERSON_COLORS.length];
  var initial = _escape(Array.from(name || "?")[0].toUpperCase());
  return L.divIcon({
    className: "shelter-person-marker",
    html: '<div style="background:' + color + ';color:white;width:32px;height:32px;border-radius:50%;display:flex;align-items:center;justify-content:center;font-weight:bold;font-size:14px;border:2px solid white;box-shadow:0 2px 6px rgba(0,0,0,0.3)">' + initial + '</div>',
    iconSize: [32, 32],
    iconAnchor: [16, 16],
    popupAnchor: [0, -18],
  });
}

function _kind(type) {
  return _own(SHELTER_KINDS, type) || OTHER_KIND;
}

// Plain text, to be escaped.
function _threatNames(threats) {
  return (Array.isArray(threats) ? threats : []).map(function(t) {
    return _own(THREAT_NAMES, t) || String(t);
  }).join(", ");
}

function _placeKey(lat, lon) {
  return Number(lat).toFixed(6) + "," + Number(lon).toFixed(6);
}

// "420 m (~6 min)", without what is not known.
function _journey(meters, minutes) {
  if (!isFinite(meters)) return "";
  var text = meters < 1000 ? Math.round(meters) + " m"
    : (meters / 1000).toFixed(meters < 10000 ? 1 : 0).replace(".", ",") + " km";
  return isFinite(minutes) ? text + " (~" + Math.max(1, Math.round(minutes)) + " min)" : text;
}

function _isAlert(alertState) {
  return !!alertState && alertState.state === "on";
}

// "star", "normal", "small" or "hidden".
function shelterDisplay(shelter, alertActive, isRecommended) {
  if (isRecommended) return "star";
  var rating = shelter.rating;
  if (rating == null || rating >= GOOD_RATING) return "normal"; // null: older integration
  if (rating >= MIN_SUITABLE_RATING || !alertActive || shelter.source === "manual") return "small";
  return "hidden";
}

// Like the labels of a map: the most useful markers first, the others if there
// is room. Pixels in, pixels out: places are { x, y, display, manual, rating,
// distance }, persons { x, y }. Returns { display, dx, dy } for each place,
// where dx and dy move only the drawing.
function layoutMarkers(places, persons) {
  var cells = new Map(); // so that each marker is compared with its neighbours only
  var CELL = 48;

  function eachCell(x, y, half, visit) {
    for (var i = Math.floor((x - half) / CELL); i <= Math.floor((x + half) / CELL); i++) {
      for (var j = Math.floor((y - half) / CELL); j <= Math.floor((y + half) / CELL); j++) visit(i + ":" + j);
    }
  }
  function add(x, y, size) {
    eachCell(x, y, size / 2, function(key) {
      if (!cells.has(key)) cells.set(key, []);
      cells.get(key).push({ x: x, y: y, half: size / 2 });
    });
  }
  function isFree(place, display) {
    var half = MARKER_PX[display] / 2;
    var free = true;
    eachCell(place.x, place.y, half, function(key) {
      free = free && !(cells.get(key) || []).some(function(other) {
        return Math.abs(other.x - place.x) < half + other.half && Math.abs(other.y - place.y) < half + other.half;
      });
    });
    return free;
  }

  var result = places.map(function(p) { return { display: p.display, dx: 0, dy: 0 }; });
  var taken = persons.slice(); // what a star must not cover
  persons.forEach(function(p) { add(p.x, p.y, MARKER_PX.person); });
  places.forEach(function(place, i) {
    if (place.display !== "star") return;
    var shift = _starShift(place, taken);
    result[i].dx = shift.dx;
    result[i].dy = shift.dy;
    var drawn = { x: place.x + shift.dx, y: place.y + shift.dy };
    taken.push(drawn);
    add(drawn.x, drawn.y, MARKER_PX.star);
  });

  function rating(place) { return place.rating == null ? GOOD_RATING : place.rating; }
  places.map(function(_, i) { return i; }).filter(function(i) {
    return places[i].display !== "star";
  }).sort(function(i, j) {
    var a = places[i], b = places[j];
    return (b.manual ? 1 : 0) - (a.manual ? 1 : 0) || rating(b) - rating(a) || a.distance - b.distance;
  }).forEach(function(i) {
    var place = places[i];
    var display = place.display;
    if (!isFree(place, display)) {
      display = place.manual || (display === "normal" && isFree(place, "small")) ? "small" : "hidden";
    }
    result[i].display = display;
    if (display !== "hidden") add(place.x, place.y, MARKER_PX[display]);
  });
  return result;
}

// The shortest move that takes a star off the people and the other stars.
function _starShift(star, taken) {
  function gap(dx, dy) {
    return taken.reduce(function(min, t) {
      return Math.min(min, Math.hypot(star.x + dx - t.x, star.y + dy - t.y));
    }, Infinity);
  }
  if (gap(0, 0) >= STAR_GAP_PX) return { dx: 0, dy: 0 };
  var nearest = taken.reduce(function(a, b) {
    return Math.hypot(star.x - b.x, star.y - b.y) < Math.hypot(star.x - a.x, star.y - a.y) ? b : a;
  });
  // Away from the nearest one first, upwards if it is at the same point.
  var away = star.x === nearest.x && star.y === nearest.y
    ? -Math.PI / 2 : Math.atan2(star.y - nearest.y, star.x - nearest.x);
  for (var radius = 4; radius <= 80; radius += 4) {
    for (var k = 0; k < 16; k++) {
      var angle = away + (k % 2 ? 1 : -1) * Math.ceil(k / 2) * Math.PI / 8;
      var dx = radius * Math.cos(angle), dy = radius * Math.sin(angle);
      if (gap(dx, dy) >= STAR_GAP_PX - 0.01) return { dx: dx, dy: dy }; // 0.01: rounding
    }
  }
  return { dx: 0, dy: 0 };
}

function _svg(path, size, style) {
  return '<svg aria-hidden="true" viewBox="0 0 24 24" width="' + size + '" height="' + size +
    '" style="display:block;' + style + '"><path d="' + path + '"/></svg>';
}

function createShelterIcon(L, shelterType, display, dx, dy) {
  var kind = _kind(shelterType);
  var size = MARKER_PX[display];
  var html;
  if (display === "star") {
    html = '<div style="position:relative">' +
      '<div style="position:absolute;inset:0;border-radius:50%;background:#d69e2e;opacity:0.25;animation:shelter-pulse 2s ease-in-out infinite"></div>' +
      _svg(STAR_ICON, size, "position:relative;overflow:visible;fill:#f6ad15;stroke:#5f370e;stroke-width:1.2;stroke-linejoin:round;filter:drop-shadow(0 0 2px white) drop-shadow(0 2px 3px rgba(0,0,0,0.4))") +
      '</div>';
  } else {
    var small = display === "small";
    html = '<div style="box-sizing:border-box;width:' + size + 'px;height:' + size + 'px;display:flex;align-items:center;justify-content:center;background:' + kind.color +
      ';border:' + (small ? "2px solid white;border-radius:50%;opacity:0.85;box-shadow:0 1px 2px rgba(0,0,0,0.3)" : "1px solid white;border-radius:6px;box-shadow:0 1px 4px rgba(0,0,0,0.4)") + '">' +
      _svg(kind.icon, small ? 12 : 20, "fill:white") + '</div>';
  }
  return L.divIcon({
    className: "shelter-poi-marker",
    html: html,
    iconSize: [size, size],
    iconAnchor: [size / 2 - dx, size / 2 - dy],
    popupAnchor: [dx, dy - size / 2],
  });
}

// Created late, see _register().
const _createCardClass = (Base) => class ShelterMapCard extends Base {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._hass = null;
    this._map = null;
    this._L = null;
    this._personMarkers = new Map();
    this._shelterMarkers = new Map(); // also those without room at this zoom
    this._crowded = false; // some of them would show closer
    this._routeLines = [];
    this._shown = null; // the states behind the markers of the places
    this._noPlaceKey = null;
    this._noPlaceTimer = null;
    this._fitted = false;
    this._view = null; // kept while the card is detached
    this._background = null;
    this._starting = false;
  }

  connectedCallback() {
    if (this.config && this._hass) this._updatePlacesLine(this._hass);
    this._start();
  }

  disconnectedCallback() {
    // Home Assistant sometimes only moves the card: wait to know.
    var self = this;
    Promise.resolve().then(function() { if (!self.isConnected) self._stop(); });
  }

  setConfig(config) {
    if (!config.entities || !config.entities.length) {
      throw new Error("shelter-map-card: define at least one entity in 'entities'");
    }
    var tileUrl = config.tile_url;
    if (tileUrl && !["{z}", "{x}", "{y}"].every(function(p) { return String(tileUrl).includes(p); })) {
      throw new Error("shelter-map-card: tile_url must contain {z}, {x} and {y}");
    }
    this._stop();
    this._fitted = false;
    this._view = null;
    this.config = Object.assign({
      title: "Shelter Finder",
      default_zoom: 13,
      alert_zoom: 15,
      height: "400px",
    }, config);
    this._buildDOM();
    this._start();
  }

  set hass(hass) {
    var old = this._hass;
    this._hass = hass;
    this._updateListNotice(hass);
    this._updatePlacesLine(hass);
    if (!this._map) {
      this._start();
    } else {
      this._updatePersonMarkers(hass, old);
      this._updateShelterMarkers(hass);
      this._updateAlertBanner(hass);
      this._updatePeopleBar(hass);
    }
  }

  _buildDOM() {
    var root = this.shadowRoot;
    root.textContent = "";

    var style = document.createElement("style");
    style.textContent =
      ":host { display: block; }" +
      "#map { width: 100%; border-radius: 0 0 12px 12px; }" +
      ".alert-banner { background: #e53e3e; color: white; text-align: center; padding: 8px; font-weight: bold; font-size: 14px; letter-spacing: 1px; border-radius: 12px 12px 0 0; display: none; }" +
      ".alert-banner.active { display: block; }" +
      ".alert-banner.drill { background: #d69e2e; }" +
      ".list-notice { padding: 8px 16px; font-size: 14px; background: #fefcbf; color: #744210; display: none; }" +
      ".list-notice.active { display: block; }" +
      ".places-line { padding: 8px 16px; font-size: 14px; font-weight: 500; color: var(--primary-text-color, #2d3748); }" +
      ".places-line:empty { display: none; }" +
      ".people-bar { padding: 8px 16px; gap: 8px; flex-wrap: wrap; display: none; }" +
      ".people-bar.active { display: flex; }" +
      ".people-bar button { font: inherit; font-size: 14px; min-height: 36px; padding: 4px 12px; border-radius: 18px; border: 2px solid var(--divider-color, #cbd5e0); background: none; color: var(--primary-text-color, #2d3748); cursor: pointer; }" +
      ".shelter-person-marker, .shelter-poi-marker { background: transparent !important; border: none !important; }" +
      "ha-card { overflow: hidden; }" +
      "@keyframes shelter-pulse { 0%,100% { transform:scale(1); opacity:0.25; } 50% { transform:scale(1.4); opacity:0.08; } }";
    root.appendChild(style);

    var link = document.createElement("link");
    link.rel = "stylesheet";
    link.href = LEAFLET_CSS_URL;
    root.appendChild(link);

    var banner = document.createElement("div");
    banner.className = "alert-banner";
    banner.id = "alert-banner";
    root.appendChild(banner);

    var card = document.createElement("ha-card");
    card.header = this.config.title;
    var notice = document.createElement("div");
    notice.className = "list-notice";
    notice.id = "list-notice";
    card.appendChild(notice);
    var tileNotice = document.createElement("div");
    tileNotice.className = "list-notice";
    tileNotice.id = "tile-notice";
    card.appendChild(tileNotice);
    var people = document.createElement("div");
    people.className = "people-bar";
    people.id = "people-bar";
    card.appendChild(people);
    this._peopleKey = null;
    var places = document.createElement("div");
    places.className = "places-line";
    places.id = "places-line";
    places.setAttribute("role", "status");
    card.appendChild(places);
    var mapDiv = document.createElement("div");
    mapDiv.id = "map";
    mapDiv.style.height = this.config.height;
    card.appendChild(mapDiv);
    root.appendChild(card);

    if (this._hass) {
      this._updateListNotice(this._hass);
      this._updatePlacesLine(this._hass);
    }
  }

  async _start() {
    if (this._map || this._starting || !this.config || !this._hass || !this.isConnected) return;
    this._starting = true;
    try {
      this._L = await _loadLeafletScript();
    } catch (e) {
      console.error("SHELTER-MAP-CARD:", e);
      this._setTileNotice("La carte n'a pas pu \u00eatre t\u00e9l\u00e9charg\u00e9e. V\u00e9rifiez l'acc\u00e8s \u00e0 Internet, puis rechargez la page.");
      return; // `_starting` stays true: not tried again at every state change
    }
    this._starting = false;
    // The card may have been removed meanwhile.
    if (this._map || !this.isConnected) return;

    var self = this;
    var L = this._L;
    var container = this.shadowRoot.querySelector("#map");
    this._map = L.map(container, { zoomControl: true, attributionControl: true });
    this._map.on("zoomend", function() { self._arrangeShelters(); });
    this._map.on("moveend", function() { self._updateCrowded(); });
    if (this._view) this._map.setView(this._view.center, this._view.zoom, { animate: false });
    this._background = new TileBackground(
      L, this._map, this.config,
      function() { return self._hass; },
      function(text) { self._setTileNotice(text); }
    );
    if (window.ResizeObserver) {
      // The card may have no size yet, or change size without the window.
      this._resizeObserver = new ResizeObserver(function() {
        if (!self._map) return;
        self._map.invalidateSize({ animate: false });
        self._setFirstView(self._hass);
      });
      this._resizeObserver.observe(container);
    }

    this._updatePersonMarkers(this._hass, null);
    this._updateShelterMarkers(this._hass);
    this._updateAlertBanner(this._hass);
    this._updatePeopleBar(this._hass);
    this._background.start();
  }

  _stop() {
    this._starting = false;
    this._atHome = false;
    this._waitForSearch(null);
    this._crowded = false;
    if (!this._map) return;
    this._background.stop();
    this._background = null;
    if (this._resizeObserver) this._resizeObserver.disconnect();
    this._resizeObserver = null;
    if (this._fitted) this._view = { center: this._map.getCenter(), zoom: this._map.getZoom() };
    this._map.remove();
    this._map = null;
    this._personMarkers.clear();
    this._shelterMarkers.clear();
    this._routeLines = [];
    this._shown = null;
    this._setTileNotice("");
  }

  _setTileNotice(text) {
    var notice = this.shadowRoot.querySelector("#tile-notice");
    if (!notice) return;
    notice.textContent = text;
    notice.classList.toggle("active", !!text);
  }

  // Around whom the map opens: the person looking at it, else the home if
  // someone is near it, else the first person located.
  _getFocus(hass, persons) {
    var userId = hass.user && hass.user.id;
    var me = userId && persons.find(function(p) {
      return hass.states[p.id].attributes.user_id === userId;
    });
    if (me) return me;
    var home = this._getHome(hass);
    if (home && persons.some(function(p) { return _isNear(home, p); })) return home;
    return persons[0];
  }

  _getHome(hass) {
    var home = hass.states["zone.home"];
    if (!home || home.attributes.latitude == null || home.attributes.longitude == null) return null;
    return { lat: home.attributes.latitude, lon: home.attributes.longitude };
  }

  // Once, as soon as someone is located: then the view belongs to the user.
  _setFirstView(hass) {
    if (this._fitted || !this._map) return;
    // Not map.getSize(), which would remember an empty size for good.
    var box = this._map.getContainer();
    if (!box.clientWidth || !box.clientHeight) return; // the ResizeObserver will call again
    var persons = this._getPersonPositions(hass);
    if (!persons.length) {
      // Nobody yet: show the home meanwhile rather than nothing.
      var home = this._getHome(hass);
      if (home && !this._atHome) {
        this._atHome = true;
        this._map.setView([home.lat, home.lon], Number(this.config.default_zoom));
      }
      return;
    }
    var focus = this._getFocus(hass, persons);
    this._fitted = true;
    this._fit([focus].concat(persons.filter(function(p) { return _isNear(focus, p); })));
  }

  _fit(places) {
    this._map.fitBounds(
      places.map(function(p) { return [p.lat, p.lon]; }),
      { padding: [40, 40], maxZoom: Number(this.config.default_zoom) }
    );
  }

  // One button per person and one for everybody: the way to those who are
  // too far to be on the first view.
  _updatePeopleBar(hass) {
    var bar = this.shadowRoot.querySelector("#people-bar");
    var persons = this._getPersonPositions(hass);
    var key = JSON.stringify(persons.map(function(p) { return [p.id, p.name]; }));
    if (!bar || key === this._peopleKey) return;
    this._peopleKey = key;
    bar.textContent = "";
    bar.classList.toggle("active", persons.length > 1);
    if (persons.length < 2) return;
    var self = this;
    function add(label, color, choose) {
      var button = document.createElement("button");
      button.type = "button";
      button.textContent = label;
      if (color) button.style.borderColor = color;
      button.addEventListener("click", function() {
        var places = self._getPersonPositions(self._hass).filter(choose);
        if (self._map && places.length) self._fit(places);
      });
      bar.appendChild(button);
    }
    persons.forEach(function(p) {
      var index = self.config.entities.indexOf(p.id);
      add(p.name, PERSON_COLORS[index % PERSON_COLORS.length], function(q) { return q.id === p.id; });
    });
    add("Tout le monde", null, function() { return true; });
  }

  _getPersonPositions(hass) {
    var positions = [];
    var entities = this.config.entities || [];
    for (var i = 0; i < entities.length; i++) {
      var s = hass.states[entities[i]];
      if (s && s.attributes.latitude != null && s.attributes.longitude != null) {
        positions.push({ id: entities[i], lat: s.attributes.latitude, lon: s.attributes.longitude, name: s.attributes.friendly_name || entities[i].split(".").pop() });
      }
    }
    return positions;
  }

  // The three sensors of a person: place, distance and time.
  _sensorIds(personId) {
    var prefix = "sensor." + personId.split(".").pop() + "_shelter_";
    return [prefix + "nearest", prefix + "distance", prefix + "eta"];
  }

  // By person: where to go and how far it is, from the sensors.
  _getRecommendations(hass) {
    var self = this;
    var found = new Map();
    (this.config.entities || []).forEach(function(id) {
      var sensors = self._sensorIds(id).map(function(s) { return hass.states[s]; });
      var attrs = (sensors[0] && sensors[0].attributes) || {};
      if (attrs.latitude == null || attrs.longitude == null) return;
      function number(s) { return s ? parseFloat(s.state) : NaN; }
      found.set(id, {
        name: sensors[0].state, type: attrs.shelter_type, lat: attrs.latitude, lon: attrs.longitude,
        key: _placeKey(attrs.latitude, attrs.longitude),
        journey: _journey(number(sensors[1]), number(sensors[2])),
      });
    });
    return found;
  }

  _updateAlertBanner(hass) {
    var banner = this.shadowRoot ? this.shadowRoot.querySelector("#alert-banner") : null;
    if (!banner) return;
    var alertSensor = hass.states["binary_sensor.alert"];
    var isAlert = alertSensor && alertSensor.state === "on";
    if (isAlert) {
      var attrs = alertSensor.attributes || {};
      var threat = attrs.threat_type ? " : " + _threatNames([attrs.threat_type]).toUpperCase() : "";
      var isDrill = attrs.drill === true;
      if (isDrill) {
        banner.textContent = "EXERCICE" + threat;
        banner.classList.add("drill");
      } else {
        banner.textContent = "ALERTE" + threat;
        banner.classList.remove("drill");
      }
      banner.classList.add("active");
    } else {
      banner.classList.remove("active");
      banner.classList.remove("drill");
    }
  }

  // Says why the map has no shelters. Does not need the map itself.
  _updateListNotice(hass) {
    var notice = this.shadowRoot ? this.shadowRoot.querySelector("#list-notice") : null;
    if (!notice) return;
    var alertState = hass.states["binary_sensor.alert"];
    var text = alertState && LIST_NOTICES[alertState.attributes.shelter_list];
    notice.textContent = text || "";
    notice.classList.toggle("active", !!text);
  }

  // Says what the places are chosen for. Does not need the map itself.
  _updatePlacesLine(hass) {
    var line = this.shadowRoot.querySelector("#places-line");
    if (!line) return;
    var alertState = hass.states["binary_sensor.alert"];
    var attrs = (alertState && alertState.attributes) || {};
    var someone = this._getRecommendations(hass).size > 0;
    var noList = attrs.shelter_list === "searching" || attrs.shelter_list === "missing";
    var nothing = this.isConnected && _isAlert(alertState) && !noList && !someone && this._hasSearched(hass);
    var known = this._waitForSearch(nothing ? attrs.threat_type + " " + attrs.triggered_at : null);

    var text = "";
    if (!alertState || alertState.state === "unavailable" || (noList && !someone)) {
      text = ""; // the notice about the list is enough
    } else if (!_isAlert(alertState)) {
      text = "Abris polyvalents";
    } else if (nothing && known) {
      text = "Aucun lieu adapt\u00e9 connu : suivez les consignes des autorit\u00e9s";
    } else {
      var threats = _threatNames(attrs.rated_for || (attrs.threat_type ? [attrs.threat_type] : []));
      text = "Lieux adapt\u00e9s" + (threats ? " : " + threats : "");
    }
    // Not after the warning, which must stay plain.
    if (text && this._crowded && !(nothing && known)) text += " \u00b7 zoomez pour voir plus de lieux";
    if (line.textContent !== text) line.textContent = text;
    line.style.fontWeight = nothing && known ? "bold" : "";
  }

  // Without a position or a sensor, no recommendation means nothing.
  _hasSearched(hass) {
    var self = this;
    return this._getPersonPositions(hass).some(function(p) {
      var nearest = hass.states[self._sensorIds(p.id)[0]];
      return !!nearest && nearest.state !== "unavailable";
    });
  }

  // True once the same alert (`key`) has been without a place for long enough.
  _waitForSearch(key) {
    if (key !== this._noPlaceKey) {
      clearTimeout(this._noPlaceTimer);
      this._noPlaceKey = key;
      this._noPlaceTimer = null;
      var self = this;
      if (key !== null) {
        this._noPlaceTimer = setTimeout(function() {
          self._noPlaceTimer = null;
          self._updatePlacesLine(self._hass);
        }, SEARCH_MS);
      }
    }
    return key !== null && this._noPlaceTimer === null;
  }

  _updatePersonMarkers(hass, prevHass) {
    var L = this._L;
    if (!L || !this._map) return;
    var entities = this.config.entities || [];
    var self = this;
    var recommendations = this._getRecommendations(hass);

    entities.forEach(function(entityId, index) {
      var stateObj = hass.states[entityId];
      if (!stateObj) return;

      var lat = stateObj.attributes.latitude;
      var lon = stateObj.attributes.longitude;
      var friendly_name = stateObj.attributes.friendly_name;
      if (lat == null || lon == null) return;

      var latlng = [lat, lon];

      // The place can change while the person does not move.
      var ids = [entityId].concat(self._sensorIds(entityId));
      if (prevHass && ids.every(function(id) { return prevHass.states[id] === hass.states[id]; })) return;

      var name = friendly_name || entityId.split(".").pop();

      if (self._personMarkers.has(entityId)) {
        self._personMarkers.get(entityId).setLatLng(latlng);
      } else {
        var icon = createPersonIcon(L, name, index);
        var marker = L.marker(latlng, { icon: icon, title: name, zIndexOffset: 1000 })
          .bindPopup("<b>" + _escape(name) + "</b>")
          .addTo(self._map);
        self._personMarkers.set(entityId, marker);
      }

      var popupHtml = "<b>" + _escape(name) + "</b>";
      var place = recommendations.get(entityId);
      if (place) {
        popupHtml += "<br>\u2605 Lieu recommand\u00e9 : <b>" + _escape(place.name) + "</b>";
        if (place.journey) popupHtml += "<br>" + _escape(place.journey);
      }
      var mk = self._personMarkers.get(entityId);
      if (mk && mk.getPopup()) mk.getPopup().setContent(popupHtml);
    });

    this._setFirstView(hass);
  }

  _updateShelterMarkers(hass) {
    var L = this._L;
    if (!L || !this._map) return;

    // Read all shelters from binary_sensor.alert attributes
    var alertState = hass.states["binary_sensor.alert"];
    if (!alertState || !alertState.attributes || !alertState.attributes.shelters) {
      // Reloading or removed: what is drawn may no longer be true.
      this._shown = null;
      this._clearShelters();
      this._updateCrowded();
      return;
    }

    // Drawing again closes the open popup: not for a state of something else.
    var entities = this.config.entities || [];
    var self = this;
    var shown = [alertState];
    entities.forEach(function(id) {
      [id].concat(self._sensorIds(id)).forEach(function(i) { shown.push(hass.states[i]); });
    });
    if (this._shown && shown.every(function(state, i) { return state === self._shown[i]; })) return;
    this._shown = shown;

    var alertActive = _isAlert(alertState);
    var persons = this._getPersonPositions(hass);
    var recommendations = this._getRecommendations(hass);
    var recommended = new Set();
    // Last in the list: used only for places that are no longer in it.
    var shelters = alertState.attributes.shelters.slice();
    recommendations.forEach(function(place) {
      recommended.add(place.key);
      shelters.push(place);
    });
    var seenIds = new Set();

    this._clearShelters();

    for (var i = 0; i < shelters.length; i++) {
      var s = shelters[i];
      if (s.lat == null || s.lon == null) continue;

      var markerId = _placeKey(s.lat, s.lon);
      if (seenIds.has(markerId)) continue;
      var isReco = recommended.has(markerId);
      var display = shelterDisplay(s, alertActive, isReco);
      if (display === "hidden") continue;
      seenIds.add(markerId);

      var label = _kind(s.type).label;
      var meters = persons.map(function(p) { return _haversine(p.lat, p.lon, s.lat, s.lon); });
      this._shelterMarkers.set(markerId, {
        lat: s.lat, lon: s.lon, type: s.type, display: display,
        manual: s.source === "manual", rating: s.rating, distance: Math.min.apply(null, meters),
        drawn: null, // on the map as this, or not on the map
        marker: L.marker([s.lat, s.lon], {
          title: (isReco ? "Lieu recommand\u00e9 : " : "") + label,
        }).bindPopup(this._placePopup(s, markerId, persons, recommendations)),
      });
    }
    this._arrangeShelters();

    // Draw dashed route lines from each person to their recommended shelter
    persons.forEach(function(person) {
      var place = recommendations.get(person.id);
      if (!place) return;
      var line = L.polyline(
        [[person.lat, person.lon], [place.lat, place.lon]],
        { color: PERSON_COLORS[entities.indexOf(person.id) % PERSON_COLORS.length], weight: 2, dashArray: "8, 6", opacity: 0.7 }
      ).addTo(self._map);
      self._routeLines.push(line);
    });
  }

  // The places, the star and the lines.
  _clearShelters() {
    for (var i = 0; i < this._routeLines.length; i++) {
      this._map.removeLayer(this._routeLines[i]);
    }
    this._routeLines = [];
    this._shelterMarkers.forEach(function(entry) { entry.marker.remove(); });
    this._shelterMarkers.clear();
  }

  // Which places have room at this zoom, and how they are drawn.
  _arrangeShelters() {
    if (!this._map || this._map.getZoom() === undefined) return; // no view yet: zoomend will come
    var self = this;
    var entries = Array.from(this._shelterMarkers.values());
    // Pixels of the whole world: moving the map changes nothing.
    function pixels(place) { return self._map.project([place.lat, place.lon]); }
    var layout = layoutMarkers(entries.map(function(entry) {
      return Object.assign({}, entry, pixels(entry));
    }), this._getPersonPositions(this._hass).map(pixels));
    entries.forEach(function(entry, i) { self._draw(entry, layout[i]); });
    this._updateCrowded();
  }

  // The marker itself is kept, and its open popup with it.
  _draw(entry, wanted) {
    var marker = entry.marker;
    if (wanted.display === "hidden") {
      if (entry.drawn) marker.remove();
      entry.drawn = null;
      return;
    }
    var drawn = [wanted.display, Math.round(wanted.dx), Math.round(wanted.dy)];
    if (entry.drawn && String(entry.drawn) === String(drawn)) return;
    marker.setIcon(createShelterIcon(this._L, entry.type, drawn[0], drawn[1], drawn[2]));
    marker.setZIndexOffset(MARKER_LEVEL[drawn[0]]);
    if (!entry.drawn) marker.addTo(this._map);
    entry.drawn = drawn;
    var popup = marker.getPopup();
    if (popup.isOpen()) {
      // Put its tip on the new drawing, without moving the map.
      popup.options.autoPan = false;
      popup.setLatLng(marker.getLatLng());
      popup.options.autoPan = true;
    }
  }

  // Whether zooming would show more places here.
  _updateCrowded() {
    if (!this._map || this._map.getZoom() === undefined) return;
    var map = this._map;
    var view = map.getPixelBounds();
    var crowded = map.getZoom() < map.getMaxZoom() &&
      Array.from(this._shelterMarkers.values()).some(function(entry) {
        if (entry.drawn) return false;
        var at = map.project([entry.lat, entry.lon]);
        return at.x > view.min.x && at.x < view.max.x && at.y > view.min.y && at.y < view.max.y;
      });
    if (crowded === this._crowded) return;
    this._crowded = crowded;
    this._updatePlacesLine(this._hass);
  }

  _placePopup(shelter, key, persons, recommendations) {
    var label = _kind(shelter.type).label;
    var name = shelter.name || label;
    var forWhom = [];
    var journeys = persons.map(function(person) {
      var place = recommendations.get(person.id);
      var journey;
      if (place && place.key === key) {
        forWhom.push(person.name);
        journey = place.journey; // not a second estimate next to the real one
      } else {
        var meters = _haversine(person.lat, person.lon, shelter.lat, shelter.lon);
        journey = _journey(meters, NaN);
        if (meters <= NEAR_M) journey = _journey(meters, meters / 1.4 / 60).replace(" min)", " min \u00e0 pied)");
      }
      return journey && person.name + " : " + journey;
    });
    var lines = ["<b>" + _escape(name) + "</b>"];
    if (name !== label) lines.push(_escape(label)); // places without a name have the one of their type
    if (forWhom.length) {
      lines.push("<b style='color:#975a16'>\u2605 Lieu recommand\u00e9 pour " + _escape(forWhom.join(", ")) + "</b>");
    }
    journeys.filter(Boolean).forEach(function(journey) { lines.push(_escape(journey)); });
    var threats = _threatNames(shelter.good_for);
    if (threats) lines.push("Adapt\u00e9 : " + _escape(threats));
    return lines.join("<br>");
  }

  getCardSize() { return 5; }
};

function _define() {
  // The file may be loaded twice, at two addresses, after an update.
  if (window.customElements.get("shelter-map-card")) return;
  window.customElements.define("shelter-map-card", _createCardClass(window.HTMLElement));

  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "shelter-map-card",
    name: "Shelter Finder Map",
    description: "Carte des abris et membres du foyer",
    preview: false,
  });

  console.info(
    "%c SHELTER-MAP-CARD %c v" + CARD_VERSION + " ",
    "background:#3182ce;color:white;font-weight:bold;padding:2px 6px;border-radius:3px 0 0 3px",
    "background:#e2e8f0;padding:2px 6px;border-radius:0 3px 3px 0"
  );
}

// While it starts, the frontend of Home Assistant replaces
// window.customElements and window.HTMLElement (scoped registry polyfill). A
// card defined before that is lost, so wait for <home-assistant>, defined
// afterwards. The polyfill also defines it in the first registry: waiting on
// either works. Other pages have nothing to wait for.
function _register() {
  if (document.querySelector("home-assistant")) {
    window.customElements.whenDefined("home-assistant").then(_define);
  } else {
    _define();
  }
}

if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", _register, { once: true });
} else {
  _register();
}
