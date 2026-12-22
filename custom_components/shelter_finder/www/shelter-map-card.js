// Shelter Finder Map Card — Lovelace custom card
// Vanilla HTMLElement approach — no Lit dependency

const CARD_VERSION = "0.6.9"; // must match manifest.json (checked by the tests)
const LEAFLET_CSS_URL = "https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.css";
const LEAFLET_JS_URL = "https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.js";
const PERSON_COLORS = ["#3182ce", "#e53e3e", "#38a169", "#d69e2e", "#805ad5", "#dd6b20", "#319795", "#b83280"];
const SHELTER_COLORS = {
  bunker: "#e53e3e", subway: "#3182ce", civic: "#38a169", school: "#d69e2e",
  worship: "#805ad5", shelter: "#718096", sports: "#dd6b20", hospital: "#e53e3e",
  government: "#2d3748", open_space: "#48bb78",
};
const SHELTER_LABELS = {
  bunker: "B", subway: "M", civic: "C", school: "E", worship: "W",
  shelter: "S", sports: "G", hospital: "H", government: "G", open_space: "O",
};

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

function createShelterIcon(L, shelterType, isRecommended) {
  var color = _own(SHELTER_COLORS, shelterType) || SHELTER_COLORS.shelter;
  var label = _own(SHELTER_LABELS, shelterType) || "S";
  if (isRecommended) {
    return L.divIcon({
      className: "shelter-poi-marker",
      html: '<div style="position:relative">' +
        '<div style="position:absolute;top:-4px;left:-4px;width:40px;height:40px;border-radius:8px;background:' + color + ';opacity:0.25;animation:shelter-pulse 2s ease-in-out infinite"></div>' +
        '<div style="background:' + color + ';color:white;width:32px;height:32px;border-radius:6px;display:flex;align-items:center;justify-content:center;font-size:16px;font-weight:bold;border:3px solid white;box-shadow:0 2px 8px rgba(0,0,0,0.4);position:relative;z-index:1">\u2605</div>' +
        '</div>',
      iconSize: [32, 32],
      iconAnchor: [16, 16],
      popupAnchor: [0, -18],
    });
  }
  return L.divIcon({
    className: "shelter-poi-marker",
    html: '<div style="background:' + color + ';color:white;width:24px;height:24px;border-radius:4px;display:flex;align-items:center;justify-content:center;font-size:11px;font-weight:bold;border:1px solid white;box-shadow:0 1px 4px rgba(0,0,0,0.3);opacity:0.7">' + label + '</div>',
    iconSize: [24, 24],
    iconAnchor: [12, 12],
    popupAnchor: [0, -14],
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
    this._shelterMarkers = new Map();
    this._routeLines = [];
    this._fitted = false;
    this._view = null; // kept while the card is detached
    this._background = null;
    this._starting = false;
  }

  connectedCallback() {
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
    var mapDiv = document.createElement("div");
    mapDiv.id = "map";
    mapDiv.style.height = this.config.height;
    card.appendChild(mapDiv);
    root.appendChild(card);

    if (this._hass) this._updateListNotice(this._hass);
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

  _getRecommendedShelters(hass) {
    var recommended = new Set();
    var entities = this.config.entities || [];
    for (var i = 0; i < entities.length; i++) {
      var personKey = entities[i].split(".").pop();
      var nearestState = hass.states["sensor." + personKey + "_shelter_nearest"];
      if (nearestState && nearestState.attributes) {
        var lat = nearestState.attributes.latitude;
        var lon = nearestState.attributes.longitude;
        if (lat != null && lon != null) {
          recommended.add(Number(lat).toFixed(6) + "," + Number(lon).toFixed(6));
        }
      }
    }
    return recommended;
  }

  _updateAlertBanner(hass) {
    var banner = this.shadowRoot ? this.shadowRoot.querySelector("#alert-banner") : null;
    if (!banner) return;
    var alertSensor = hass.states["binary_sensor.alert"];
    var isAlert = alertSensor && alertSensor.state === "on";
    if (isAlert) {
      var attrs = alertSensor.attributes || {};
      var threatType = (attrs.threat_type || "UNKNOWN").toString().toUpperCase();
      var isDrill = attrs.drill === true;
      if (isDrill) {
        banner.textContent = "EXERCICE: " + threatType;
        banner.classList.add("drill");
      } else {
        banner.textContent = "ALERTE: " + threatType;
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

  _updatePersonMarkers(hass, prevHass) {
    var L = this._L;
    if (!L || !this._map) return;
    var entities = this.config.entities || [];
    var self = this;

    entities.forEach(function(entityId, index) {
      var stateObj = hass.states[entityId];
      if (!stateObj) return;

      var lat = stateObj.attributes.latitude;
      var lon = stateObj.attributes.longitude;
      var friendly_name = stateObj.attributes.friendly_name;
      if (lat == null || lon == null) return;

      var latlng = [lat, lon];

      var prev = prevHass ? prevHass.states[entityId] : null;
      if (prev && prev.attributes.latitude === lat && prev.attributes.longitude === lon) {
        return;
      }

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

      // Update popup with nearest shelter info
      var personKey = entityId.split(".").pop();
      var nearestState = hass.states["sensor." + personKey + "_shelter_nearest"];
      var distState = hass.states["sensor." + personKey + "_shelter_distance"];
      var etaState = hass.states["sensor." + personKey + "_shelter_eta"];

      var popupHtml = "<b>" + _escape(name) + "</b>";
      if (nearestState && nearestState.state && nearestState.state !== "unknown" && nearestState.state !== "unavailable") {
        popupHtml += "<br>\u2605 Abri: <b>" + _escape(nearestState.state) + "</b>";
        if (distState && distState.state && distState.state !== "unknown") {
          popupHtml += "<br>Distance: " + _escape(distState.state) + "m";
        }
        if (etaState && etaState.state && etaState.state !== "unknown") {
          popupHtml += " (~" + _escape(etaState.state) + " min)";
        }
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
    if (!alertState || !alertState.attributes || !alertState.attributes.shelters) return;

    var shelters = alertState.attributes.shelters;
    var persons = this._getPersonPositions(hass);
    var recommended = this._getRecommendedShelters(hass);
    var seenIds = new Set();

    // Clear old route lines
    for (var r = 0; r < this._routeLines.length; r++) {
      this._map.removeLayer(this._routeLines[r]);
    }
    this._routeLines = [];

    // Clear old shelter markers (to handle recommended status changes)
    this._shelterMarkers.forEach(function(marker) {
      marker.remove();
    });
    this._shelterMarkers.clear();

    for (var i = 0; i < shelters.length; i++) {
      var s = shelters[i];
      if (s.lat == null || s.lon == null) continue;

      var markerId = s.lat.toFixed(6) + "," + s.lon.toFixed(6);
      if (seenIds.has(markerId)) continue;
      seenIds.add(markerId);

      var isReco = recommended.has(markerId);
      var icon = createShelterIcon(L, s.type || "shelter", isReco);

      // Build popup with distances to each person
      var popupHtml = (isReco ? "\u2605 " : "") + "<b>" + _escape(s.name || "Abri") + "</b><br>Type: " + _escape(s.type || "?");
      if (isReco) {
        popupHtml += "<br><span style='color:#38a169;font-weight:bold'>Abri recommand\u00e9</span>";
      }
      for (var j = 0; j < persons.length; j++) {
        var dist = Math.round(_haversine(persons[j].lat, persons[j].lon, s.lat, s.lon));
        var eta = Math.round(dist / 1.4 / 60);
        popupHtml += "<br>" + _escape(persons[j].name) + ": " + dist + "m (~" + eta + " min)";
      }

      var marker = L.marker([s.lat, s.lon], {
        icon: icon,
        zIndexOffset: isReco ? 500 : 0,
      }).bindPopup(popupHtml).addTo(this._map);
      this._shelterMarkers.set(markerId, marker);
    }

    // Draw dashed route lines from each person to their recommended shelter
    var entities = this.config.entities || [];
    for (var k = 0; k < entities.length; k++) {
      var personKey = entities[k].split(".").pop();
      var personPos = null;
      for (var p = 0; p < persons.length; p++) {
        if (persons[p].id === entities[k]) { personPos = persons[p]; break; }
      }
      if (!personPos) continue;

      var nearestState = hass.states["sensor." + personKey + "_shelter_nearest"];
      if (!nearestState || !nearestState.attributes) continue;
      var sLat = nearestState.attributes.latitude;
      var sLon = nearestState.attributes.longitude;
      if (sLat == null || sLon == null) continue;

      var personColor = PERSON_COLORS[k % PERSON_COLORS.length];
      var line = L.polyline(
        [[personPos.lat, personPos.lon], [sLat, sLon]],
        { color: personColor, weight: 2, dashArray: "8, 6", opacity: 0.7 }
      ).addTo(this._map);
      this._routeLines.push(line);
    }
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
