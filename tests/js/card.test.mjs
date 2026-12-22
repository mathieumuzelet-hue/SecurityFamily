// The map card, run by Node with a fake page and a fake Leaflet.
// No dependency: `node --test tests/js/card.test.mjs` (done by pytest).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { mock, test } from "node:test";

const source = readFileSync(
  new URL("../../custom_components/shelter_finder/www/shelter-map-card.js", import.meta.url), "utf8",
);
const MINUTE = 60 * 1000;
const HOME = [48.85, 2.35];
const NEARBY = [48.86, 2.36];
const FAR = [43.6, 1.44];
const EVIL = `<img src=x onerror="alert('1')">`;

class Emitter {
  handlers = {};
  on(name, handler) { (this.handlers[name] ??= []).push(handler); return this; }
  off(name, handler) { this.handlers[name] = (this.handlers[name] ?? []).filter((h) => h !== handler); return this; }
  fire(name, event) { (this.handlers[name] ?? []).forEach((h) => h(event)); }
}

class FakeElement {
  constructor() {
    this.children = []; this.style = {}; this.listeners = {}; this.active = false;
    this.classList = { toggle: (n, on) => { this.active = on; }, add: () => {}, remove: () => {} };
  }
  isConnected = false;
  setAttribute(name, value) { this[name] = value; }
  set textContent(text) { this.text = text; this.children = []; }
  get textContent() { return this.text ?? ""; }
  attachShadow() { this.shadowRoot = new FakeElement(); }
  appendChild(child) { this.children.push(child); return child; }
  addEventListener(name, handler) { this.listeners[name] = handler; }
  querySelector(selector) {
    for (const child of this.children) {
      if ("#" + child.id === selector) return child;
      const found = child.querySelector(selector);
      if (found) return found;
    }
    return null;
  }
}

/** Load the card in a new fake page. */
function page(prepare = () => {}) {
  const p = { maps: [], layers: [], popups: [], icons: [], fits: [], markers: [], lines: [], logs: [], defined: {}, scale: 40000, maxZoom: 20 };
  const L = {
    map() {
      const map = new Emitter();
      Object.assign(map, {
        box: { clientWidth: 600, clientHeight: 400 },
        getContainer: () => map.box,
        getZoom: () => 10,
        getMaxZoom: () => p.maxZoom,
        project: ([lat, lon]) => ({ x: (lon - 2.35) * p.scale + 50, y: (48.86 - lat) * p.scale + 50 }),
        getCenter: () => "center",
        // Exactly the tiles 0..1 x 0..1
        getPixelBounds: () => ({ min: { x: 1, y: 1 }, max: { x: 511, y: 511 } }),
        fitBounds: (points, options) => { p.fits.push({ points, options }); },
        setView: (center) => { p.view = center; },
        invalidateSize: () => {},
        removeLayer: (layer) => { p.lines = p.lines.filter((l) => l !== layer); },
        remove: () => { map.removed = true; },
      });
      p.maps.push(map);
      return map;
    },
    tileLayer(url, options) {
      const layer = new Emitter();
      Object.assign(layer, {
        url, options, setUrls: [],
        addTo: () => layer,
        setUrl: (next, noRedraw) => { layer.url = next; layer.setUrls.push([next, noRedraw]); },
        getTileUrl: (c) => layer.url.replace("{z}", c.z).replace("{x}", c.x).replace("{y}", c.y),
      });
      p.layers.push(layer);
      return layer;
    },
    divIcon: (options) => { p.icons.push(options.html); return options; },
    marker(at, options) {
      const popup = (html) => { p.popups.push(html); marker.popup = html; };
      const marker = {
        at, options,
        bindPopup: (html) => { popup(html); return marker; },
        getPopup: () => ({ setContent: popup, isOpen: () => false }),
        addTo: () => { p.markers.push(marker); return marker; },
        remove: () => { p.markers = p.markers.filter((m) => m !== marker); },
        setLatLng: () => {},
        setIcon: (icon) => { marker.options.icon = icon; }, setZIndexOffset: () => {},
      };
      return marker;
    },
    polyline(points) {
      const line = { points, addTo: () => { p.lines.push(line); return line; } };
      return line;
    },
  };
  p.registry = (defined) => ({
    get: (n) => defined[n],
    define: (n, c) => { defined[n] = c; (waiting[n] ?? []).forEach((resolve) => resolve()); },
    whenDefined: (n) => new Promise((resolve) => { (waiting[n] ??= []).push(resolve); }),
  });
  const waiting = {}; // shared: the polyfill also defines in the native registry
  p.window = { L, HTMLElement: FakeElement, customElements: p.registry(p.defined) };
  p.document = Object.assign(new Emitter(), {
    readyState: "complete", inHomeAssistant: false,
    createElement: () => new FakeElement(), head: new FakeElement(),
    querySelector: (n) => (n === "home-assistant" && p.document.inHomeAssistant ? {} : null),
    addEventListener: (n, h) => p.document.on(n, h),
  });
  p.console = { info: (...a) => p.logs.push(a.join(" ")), error: () => {} };
  p.load = () => new Function(
    "window", "document", "console",
    `"use strict";${source}; return { CARD_VERSION, IGN_SOURCE, SHELTER_KINDS, THREAT_NAMES, shelterDisplay, layoutMarkers, GOOD_RATING, MIN_SUITABLE_RATING };`,
  )(p.window, p.document, p.console);
  prepare(p);
  Object.assign(p, p.load());
  return p;
}

const person = (name, [latitude, longitude], user_id) => (
  { state: "home", attributes: { friendly_name: name, latitude, longitude, user_id } }
);

function makeHass(states = {}, { token, user } = {}) {
  const hass = { states: { "person.alice": person("Alice", HOME), ...states }, user, calls: 0 };
  hass.config = { components: token ? ["map_tiles"] : [] };
  hass.callWS = async (message) => {
    assert.deepEqual(message, { type: "map_tiles/access_token" });
    hass.calls += 1;
    return { token: await token() };
  };
  hass.hassUrl = (path) => new URL(path, "http://ha.local:8123").toString();
  return hass;
}

/** Let the promises settle (setImmediate is not faked). */
const settle = async () => { for (let i = 0; i < 5; i++) await new Promise(setImmediate); };

async function show(hass, config = {}, p = page()) {
  const card = new p.defined["shelter-map-card"]();
  card.setConfig({ entities: ["person.alice", "person.bob"], ...config });
  card.hass = hass;
  card.isConnected = true;
  card.connectedCallback();
  await settle();
  return { ...p, p, card, notice: card.shadowRoot.querySelector("#tile-notice"), layer: p.layers.at(-1) };
}

function fakeTime(t) {
  mock.timers.enable({ apis: ["setTimeout", "Date"] });
  t.after(() => mock.timers.reset());
  return async (ms) => { mock.timers.tick(ms); await settle(); };
}

const tile = (x, y, z = 10) => ({ coords: { x, y, z }, tile: {} });

// --- background ----------------------------------------------------------------

test("tile_url wins, with its attribution as plain text", async () => {
  const hass = makeHass({}, { token: () => "t" });
  const url = "https://{s}.tiles.example/{z}/{x}/{y}.png";
  let { layer } = await show(hass, { tile_url: url, tile_attribution: EVIL });
  assert.equal(layer.url, url);
  assert.ok(!layer.options.attribution.includes("<img"));
  assert.equal(hass.calls, 0);
  ({ layer } = await show(hass, { tile_url: url }));
  assert.match(layer.options.attribution, /^tiles\.example \|/);
});

test("a tile_url without its placeholders is refused", async () => {
  await assert.rejects(show(makeHass(), { tile_url: "https://tiles.example/" }), /\{z\}/);
});

test("the proxy of Home Assistant is used when there is one", async (t) => {
  fakeTime(t);
  const { layer } = await show(makeHass({}, { token: () => "abc" }));
  assert.equal(layer.url, "http://ha.local:8123/api/map_tiles/raster/{z}/{x}/{y}.png?token=abc");
  assert.match(layer.options.attribution, /OpenStreetMap/);
  assert.doesNotMatch(layer.options.attribution, /IGN/);
});

test("Plan IGN otherwise, or if the command does not exist", async () => {
  const unknown = () => { throw { code: "unknown_command" }; };
  for (const hass of [makeHass(), makeHass({}, { token: unknown })]) {
    const { layer, layers } = await show(hass);
    assert.equal(layers.length, 1);
    assert.match(layer.url, /^https:\/\/data\.geopf\.fr\/wmts\?.*PLANIGNV2.*\{z\}.*\{y\}.*\{x\}/);
    assert.match(layer.options.attribution, /IGN.*OpenStreetMap/);
  }
});

test("nothing is asked from CARTO or directly from OpenStreetMap", () => {
  assert.doesNotMatch(source, /cartocdn|tile\.openstreetmap/);
});

test("the token is renewed without reloading the tiles", async (t) => {
  const wait = fakeTime(t);
  let n = 0;
  const hass = makeHass({}, { token: () => `t${++n}` });
  const { layer } = await show(hass);
  await wait(19 * MINUTE);
  assert.equal(hass.calls, 1);
  await wait(MINUTE);
  assert.deepEqual(layer.setUrls.map(([url, noRedraw]) => [url.split("=")[1], noRedraw]), [["t2", true]]);
  await wait(20 * MINUTE);
  assert.equal(hass.calls, 3);
});

test("a failed renewal is tried again, less and less often", async (t) => {
  const wait = fakeTime(t);
  let broken = false;
  const hass = makeHass({}, { token: () => { if (broken) throw new Error("lost"); return "t"; } });
  const { layer } = await show(hass);
  broken = true;
  await wait(20 * MINUTE);
  assert.equal(hass.calls, 2);
  await wait(2000);
  assert.equal(hass.calls, 3);
  await wait(2000);
  assert.equal(hass.calls, 3);
  await wait(2000);
  assert.equal(hass.calls, 4);
  broken = false;
  await wait(8000);
  assert.equal(layer.setUrls.length, 1);
});

test("without a first token, the card says so and tries again", async (t) => {
  const wait = fakeTime(t);
  let broken = true;
  const hass = makeHass({}, { token: () => { if (broken) throw new Error("lost"); return "t"; } });
  const { p, notice } = await show(hass);
  assert.equal(p.layers.length, 0);
  assert.match(notice.textContent, /Nouvel essai/);
  broken = false;
  await wait(2000);
  assert.equal(p.layers.length, 1);
  assert.equal(notice.textContent, "");
});

test("tiles refused for an expired token are loaded again with a new one", async (t) => {
  const wait = fakeTime(t);
  let n = 0;
  const hass = makeHass({}, { token: () => `t${++n}` });
  const { layer, notice } = await show(hass);
  const refused = tile(0, 0);
  layer.fire("tileerror", refused);
  layer.fire("tileerror", tile(1, 0));
  layer.fire("load");
  assert.match(notice.textContent, /indisponible/);
  await wait(2000);
  assert.equal(hass.calls, 2);
  assert.match(refused.tile.src, /raster\/10\/0\/0\.png\?token=t2$/);
  layer.fire("tileload", refused);
  layer.fire("tileload", tile(1, 0));
  layer.fire("load");
  assert.equal(notice.textContent, "");
  await wait(4000);
  assert.equal(hass.calls, 3);
  await wait(19 * MINUTE);
  assert.equal(hass.calls, 3); // back to the normal pace
});

test("tiles that keep failing do not flood Home Assistant", async (t) => {
  const wait = fakeTime(t);
  const hass = makeHass({}, { token: () => "t" });
  const { layer } = await show(hass);
  const bad = tile(0, 0);
  layer.fire("tileerror", bad);
  for (let i = 0; i < 60; i++) { await wait(MINUTE); layer.fire("tileerror", bad); }
  assert.ok(hass.calls < 18, `${hass.calls} calls in an hour`);
});

test("outside of France, the card explains the empty background", async () => {
  const { layer, notice, maps } = await show(makeHass());
  layer.fire("tileerror", tile(0, 0));
  layer.fire("tileload", tile(1, 0));
  layer.fire("tileload", tile(0, 1));
  layer.fire("load");
  assert.equal(notice.textContent, ""); // the edge of the country
  layer.fire("tileerror", tile(1, 1));
  layer.fire("load");
  assert.match(notice.textContent, /ne couvre que la France/);
  assert.ok(notice.active);
  // Back where there are tiles.
  layer.fire("tileunload", tile(1, 1));
  maps[0].fire("moveend");
  assert.equal(notice.textContent, "");
});

// --- detached and attached cards ---------------------------------------------------

test("a removed card stops, and starts again where it was", async (t) => {
  const wait = fakeTime(t);
  const hass = makeHass({}, { token: () => "t" });
  const { p, card } = await show(hass);
  card.isConnected = false;
  card.disconnectedCallback();
  await settle();
  assert.ok(p.maps[0].removed);
  await wait(5 * 60 * MINUTE);
  card.hass = hass;
  await settle();
  assert.equal(hass.calls, 1);
  assert.equal(p.maps.length, 1);

  card.isConnected = true;
  card.connectedCallback();
  await settle();
  assert.equal(p.maps.length, 2);
  assert.equal(hass.calls, 2);
  assert.equal(p.view, "center");
  assert.equal(p.fits.length, 1);
  await wait(20 * MINUTE);
  assert.equal(hass.calls, 3); // a single timer
});

test("a moved card goes on", async () => {
  const { p, card } = await show(makeHass());
  card.disconnectedCallback(); // attached again at once
  card.connectedCallback();
  await settle();
  assert.equal(p.maps.length, 1);
});

test("a card removed while the token is asked starts nothing", async (t) => {
  const wait = fakeTime(t);
  let answer;
  const hass = makeHass({}, { token: () => new Promise((resolve) => { answer = resolve; }) });
  const { p, card } = await show(hass);
  card.isConnected = false;
  card.disconnectedCallback();
  await settle();
  answer("t");
  await settle();
  await wait(60 * MINUTE);
  assert.equal(p.layers.length, 0);
  assert.equal(hass.calls, 1);
});

// --- first view -----------------------------------------------------------------------

const zone = ([latitude, longitude]) => ({ state: "0", attributes: { latitude, longitude } });

for (const [name, states, user, expected] of [
  ["the people near the home", { "zone.home": zone(HOME), "person.bob": person("Bob", FAR) }, null, [HOME, HOME]],
  ["everybody when they are close", { "zone.home": zone(HOME), "person.bob": person("Bob", NEARBY) }, null, [HOME, HOME, NEARBY]],
  ["the person looking at the map", { "zone.home": zone(HOME), "person.bob": person("Bob", FAR, "u1") }, { id: "u1" }, [FAR, FAR]],
  ["the first person when the home is empty", { "zone.home": zone(FAR), "person.bob": person("Bob", [50, 3]) }, null, [HOME, HOME]],
]) {
  test(`the map opens on ${name}`, async () => {
    const { p } = await show(makeHass(states, { user }), { default_zoom: 12 });
    assert.deepEqual(p.fits.map((f) => f.points), [expected]);
    assert.equal(p.fits[0].options.maxZoom, 12);
  });
}

test("the view is set once, and not before the map has a size", async () => {
  const hass = makeHass({ "person.alice": { state: "unknown", attributes: {} }, "zone.home": zone(HOME) });
  const { p, card } = await show(hass);
  assert.deepEqual(p.view, HOME); // nobody located yet
  p.maps[0].box = { clientWidth: 0, clientHeight: 0 };
  card.hass = makeHass();
  assert.equal(p.fits.length, 0);
  p.maps[0].box = { clientWidth: 600, clientHeight: 400 };
  card.hass = makeHass();
  card.hass = makeHass({ "person.alice": person("Alice", FAR) });
  assert.equal(p.fits.length, 1);
});

test("buttons lead to each person and to everybody", async () => {
  const { p, card } = await show(makeHass({ "person.bob": person(EVIL, FAR) }));
  const bar = card.shadowRoot.querySelector("#people-bar");
  assert.ok(bar.active);
  assert.deepEqual(bar.children.map((b) => b.textContent), ["Alice", EVIL, "Tout le monde"]);
  bar.children[1].listeners.click();
  bar.children[2].listeners.click();
  assert.deepEqual(p.fits.slice(1).map((f) => f.points), [[FAR], [HOME, FAR]]);
  card.hass = makeHass();
  assert.ok(!bar.active); // alone: no button needed
});

// --- untrusted values --------------------------------------------------------------------

test("names and states are never taken for HTML", async () => {
  const sensor = { state: EVIL, attributes: {} };
  const { popups, icons } = await show(makeHass({
    "person.alice": person(EVIL, HOME),
    "sensor.alice_shelter_nearest": sensor,
    "sensor.alice_shelter_distance": sensor,
    "sensor.alice_shelter_eta": sensor,
    "binary_sensor.alert": { state: "off", attributes: { shelters: [
      { name: EVIL, type: EVIL, lat: 48.8, lon: 2.3 },
      { name: "Abri", type: "constructor", lat: 48.7, lon: 2.3 },
    ] } },
  }));
  assert.ok(popups.length >= 3);
  for (const html of [...popups, ...icons]) assert.doesNotMatch(html, /<img|onerror="|function/);
  assert.ok(popups.some((html) => html.includes("&#60;img")));
  assert.ok(icons.some((html) => html.includes("&#60;")));
});

// --- how suited each place is ------------------------------------------------------------

test("a place is shown according to its rating", () => {
  const { shelterDisplay } = page();
  for (const [rating, source, alert, recommended, expected] of [
    [1, "osm", true, true, "star"],
    [9, "osm", false, true, "star"],
    [5, "osm", false, false, "normal"],
    [5, "osm", true, false, "normal"],
    [4.9, "osm", false, false, "small"],
    [3, "osm", true, false, "small"],
    [2.9, "osm", true, false, "hidden"],
    [0, "osm", true, false, "hidden"],
    [2.9, "osm", false, false, "small"],
    [0, "manual", true, false, "small"],
    [8, "manual", true, false, "normal"],
    [undefined, "osm", true, false, "normal"], // older integration
    [null, "osm", false, false, "normal"],
  ]) {
    assert.equal(
      shelterDisplay({ rating, source }, alert, recommended), expected,
      JSON.stringify({ rating, source, alert, recommended }),
    );
  }
});

test("types and threats are the ones of the integration", () => {
  const python = readFileSync(
    new URL("../../custom_components/shelter_finder/const.py", import.meta.url), "utf8",
  );
  const labels = python.match(/SHELTER_LABELS_FR[^{]*\{([^}]*)\}/)[1];
  const { SHELTER_KINDS, THREAT_NAMES } = page();
  assert.deepEqual(
    Object.entries(SHELTER_KINDS).map(([type, kind]) => [type, kind.label]).sort(),
    [...labels.matchAll(/"(\w+)": "([^"]+)"/g)].map((m) => [m[1], m[2]]).sort(),
  );
  for (const kind of Object.values(SHELTER_KINDS)) {
    assert.match(kind.color, /^#[0-9a-f]{6}$/);
    assert.match(kind.icon, /^M/);
  }
  const { GOOD_RATING, MIN_SUITABLE_RATING } = page();
  assert.equal(GOOD_RATING, Number(python.match(/^GOOD_RATING = (\d+)$/m)[1]));
  assert.equal(MIN_SUITABLE_RATING, Number(python.match(/^MIN_SUITABLE_RATING = (\d+)$/m)[1]));
  const threats = python.match(/THREAT_TYPES = \[([^\]]*)\]/)[1];
  assert.deepEqual(Object.keys(THREAT_NAMES), [...threats.matchAll(/"(\w+)"/g)].map((m) => m[1]));
});

const SCHOOL = {
  name: "École Exemple", type: "school", source: "osm", lat: 48.853, lon: 2.35,
  rating: 7, good_for: ["storm", "flood"],
};
const PARK = {
  name: "Parc Exemple", type: "open_space", source: "osm", lat: 48.856, lon: 2.35,
  rating: 1, good_for: [],
};
const alert = (state, shelters, attributes = {}) => ({ "binary_sensor.alert": { state, attributes: {
  shelter_list: "up_to_date", rated_for: ["storm", "earthquake"], shelters, ...attributes,
} } });
const EARTHQUAKE = { threat_type: "earthquake", rated_for: ["earthquake"], triggered_at: "2026-12-22" };
/** The three sensors of a person whose recommended place is this one. */
const recommend = (who, place, distance = 420, eta = 6.4) => ({
  [`sensor.${who}_shelter_nearest`]: { state: place.name, attributes: {
    latitude: place.lat, longitude: place.lon, shelter_type: place.type, distance_m: distance,
  } },
  [`sensor.${who}_shelter_distance`]: { state: String(distance), attributes: {} },
  [`sensor.${who}_shelter_eta`]: { state: String(eta), attributes: {} },
});
const nothingFor = (who) => ({ [`sensor.${who}_shelter_nearest`]: { state: "unknown", attributes: {} } });
const at = (p, place) => p.markers.find((m) => m.at[0] === place.lat && m.at[1] === place.lon);
const placesLine = (card) => card.shadowRoot.querySelector("#places-line").textContent;

test("the popup of a place tells its type, the way there and the threats", async () => {
  const { p } = await show(makeHass(alert("off", [SCHOOL, PARK])));
  const { popup, options } = at(p, SCHOOL);
  assert.equal(options.title, "École");
  assert.match(popup, /<b>École Exemple<\/b><br>École<br>/);
  assert.match(popup, /Alice : 334 m \(~4 min à pied\)/);
  assert.match(popup, /Adapté : tempête, inondation/);
  assert.doesNotMatch(popup, /Lieu recommandé/);
  assert.doesNotMatch(at(p, PARK).popup, /Adapté/);
});

test("the recommended place shows the time of the sensor only", async () => {
  const { p } = await show(makeHass({
    "person.bob": person("Bob", NEARBY),
    ...alert("off", [SCHOOL, PARK]), ...recommend("alice", SCHOOL),
  }));
  const { popup, options } = at(p, SCHOOL);
  assert.equal(options.title, "Lieu recommandé : École");
  assert.match(popup, /Lieu recommandé pour Alice</);
  assert.match(popup, /Alice : 420 m \(~6 min\)/);
  assert.match(popup, /Bob : \d+ m|Bob : 1,\d km/);
  assert.doesNotMatch(popup, /334 m/);
});

test("the time is left out when the sensor does not know it", async () => {
  const states = { ...alert("off", [SCHOOL]), ...recommend("alice", SCHOOL) };
  states["sensor.alice_shelter_eta"] = { state: "unknown", attributes: {} };
  const { p } = await show(makeHass(states));
  assert.match(at(p, SCHOOL).popup, /Alice : 420 m(<|$)/);
});

test("nobody walks from another city", async () => {
  const { p } = await show(makeHass({ "person.bob": person("Bob", FAR), ...alert("off", [SCHOOL]) }));
  assert.match(at(p, SCHOOL).popup, /Bob : 5\d\d km(<|$)/);
});

test("unsuited places leave the map during an alert, except those added by hand", async () => {
  const mine = { ...PARK, source: "manual", lat: 48.857 };
  const { p, card } = await show(makeHass(alert("off", [SCHOOL, PARK, mine])));
  assert.ok(at(p, SCHOOL) && at(p, PARK) && at(p, mine));
  card.hass = makeHass(alert("on", [SCHOOL, PARK, mine], { ...EARTHQUAKE }));
  assert.ok(at(p, SCHOOL) && at(p, mine));
  assert.equal(at(p, PARK), undefined);
});

test("a recommended place missing from the list is shown all the same", async () => {
  const { p } = await show(makeHass({ ...alert("on", [], EARTHQUAKE), ...recommend("alice", PARK) }));
  assert.equal(at(p, PARK).options.title, "Lieu recommandé : Espace dégagé");
  assert.match(at(p, PARK).popup, /Parc Exemple/);
});

test("an unknown type is still a place", async () => {
  const { p } = await show(makeHass(alert("off", [{ ...SCHOOL, type: "castle", name: "" }])));
  assert.equal(at(p, SCHOOL).options.title, "Lieu");
  assert.match(at(p, SCHOOL).popup, /^<b>Lieu<\/b><br>Alice/);
  assert.match(at(p, SCHOOL).options.icon.html, /<svg/);
});

test("HTML in a place and in its threats is shown as text", async () => {
  const { p, popups } = await show(makeHass({
    ...alert("on", [{ ...SCHOOL, name: EVIL, good_for: [EVIL, "constructor"] }],
      { threat_type: EVIL, rated_for: [EVIL] }),
    ...recommend("alice", SCHOOL, EVIL, EVIL),
  }));
  assert.match(at(p, SCHOOL).popup, /Adapté : &#60;img/);
  for (const html of popups) assert.doesNotMatch(html, /<img|onerror="|function/);
});

test("a state that has nothing to do with the map leaves the places alone", async () => {
  const hass = makeHass(alert("off", [SCHOOL]));
  const { p, card } = await show(hass);
  const before = at(p, SCHOOL);
  card.hass = { ...hass, states: { ...hass.states, "light.kitchen": { state: "on", attributes: {} } } };
  assert.equal(at(p, SCHOOL), before); // else its open popup would close
});

for (const [name, gone] of [
  ["is missing", {}],
  ["is not available", { "binary_sensor.alert": { state: "unavailable", attributes: {} } }],
]) {
  test(`the places leave the map while the alert sensor ${name}`, async () => {
    const states = { ...alert("off", [SCHOOL, PARK]), ...recommend("alice", SCHOOL) };
    const { p, card } = await show(makeHass(states));
    assert.equal(p.markers.length, 3); // Alice and two places
    assert.equal(p.lines.length, 1);
    card.hass = makeHass({ ...recommend("alice", SCHOOL), ...gone });
    assert.deepEqual(p.markers.map((m) => m.options.title), ["Alice"]);
    assert.equal(p.lines.length, 0);
    card.hass = makeHass(states);
    assert.equal(p.markers.length, 3);
    assert.equal(at(p, SCHOOL).options.title, "Lieu recommandé : École");
    assert.equal(p.lines.length, 1);
  });
}

test("the popup of a person follows the recommendation without a move", async () => {
  const hass = makeHass({ ...alert("off", [SCHOOL, PARK]), ...recommend("alice", SCHOOL) });
  const { p, card } = await show(hass);
  const alice = p.markers.find((m) => m.options.title === "Alice");
  assert.match(alice.popup, /École Exemple.*420 m \(~6 min\)/);
  card.hass = { ...hass, states: { ...hass.states, ...recommend("alice", PARK, 1240, 18) } };
  assert.match(alice.popup, /Parc Exemple.*1,2 km \(~18 min\)/);
});

test("the distances of a place follow a person who moves", async () => {
  const { p, card } = await show(makeHass(alert("off", [SCHOOL])));
  assert.match(at(p, SCHOOL).popup, /Alice : 334 m/);
  card.hass = makeHass({ ...alert("off", [SCHOOL]), "person.alice": person("Alice", [48.852, 2.35]) });
  assert.match(at(p, SCHOOL).popup, /Alice : 111 m/);
});

test("the places are drawn again after a detach", async () => {
  const { p, card } = await show(makeHass({ ...alert("off", [SCHOOL, PARK]), ...recommend("alice", PARK) }));
  card.isConnected = false;
  card.disconnectedCallback();
  await settle();
  p.markers = []; // gone with the old map
  card.isConnected = true;
  card.connectedCallback();
  await settle();
  assert.ok(at(p, SCHOOL));
  assert.equal(at(p, PARK).options.title, "Lieu recommandé : Espace dégagé");
});

// --- too many places for the screen ----------------------------------------------------------

const spot = (x, y, display = "normal", more = {}) => (
  { x, y, display, rating: display === "small" ? 4 : 7, distance: 100, manual: false, ...more }
);
const layout = (places, persons = []) => page().layoutMarkers(places, persons);
const displays = (...args) => layout(...args).map((m) => m.display);

test("markers that do not touch are left as they are", () => {
  assert.deepEqual(
    layout([spot(0, 0), spot(60, 0, "small"), spot(0, 60, "star")], [{ x: 60, y: 60 }]),
    ["normal", "small", "star"].map((display) => ({ display, dx: 0, dy: 0 })),
  );
});

test("a normal marker on another one becomes small, or waits for a zoom", () => {
  assert.deepEqual(displays([spot(0, 0), spot(26, 0), spot(10, 0)]), ["normal", "small", "hidden"]);
  assert.deepEqual(displays([spot(0, 0), spot(20, 0, "small")]), ["normal", "hidden"]);
  assert.deepEqual(displays([spot(0, 0), spot(36, 0, "small")], [{ x: 40, y: 5 }]), ["normal", "hidden"]);
  assert.deepEqual(displays([spot(0, 0), spot(10, 0, "star")]), ["hidden", "star"]);
});

test("the best place wins, then the closest one", () => {
  assert.deepEqual(displays([spot(0, 0, "normal", { rating: 6 }), spot(5, 0, "normal", { rating: 9 })]), ["hidden", "normal"]);
  assert.deepEqual(displays([spot(0, 0), spot(5, 0, "normal", { distance: 50 })]), ["hidden", "normal"]);
});

test("a place added by hand comes first and is never hidden", () => {
  const mine = { manual: true, rating: 1 };
  assert.deepEqual(displays([spot(0, 0, "normal", { rating: 9 }), spot(5, 0, "small", mine)]), ["hidden", "small"]);
  assert.deepEqual(
    displays([spot(0, 0, "small", mine), spot(2, 0, "normal", mine)], [{ x: 0, y: 0 }]), ["small", "small"],
  );
});

test("a star moves off the people and the other stars, no more than needed", () => {
  const people = [{ x: 100, y: 100 }, { x: 130, y: 100 }];
  const places = [spot(100, 100, "star"), spot(104, 98, "star"), spot(75, 100, "star")];
  const drawn = layout(places, people).map((m, i) => {
    assert.equal(m.display, "star");
    assert.ok(Math.hypot(m.dx, m.dy) <= 80);
    return { x: places[i].x + m.dx, y: places[i].y + m.dy };
  });
  drawn.forEach((star, i) => {
    for (const other of [...people, ...drawn.slice(0, i)]) {
      assert.ok(Math.hypot(star.x - other.x, star.y - other.y) >= 35.9);
    }
  });
  const [near] = layout([spot(130, 100, "star")], [{ x: 100, y: 100 }]);
  assert.ok(near.dx > 0 && near.dx <= 10 && Math.abs(near.dy) < 1); // straight away
});

test("a thousand places are arranged at once", () => {
  const places = Array.from({ length: 1000 }, (_, i) => spot((i * 37) % 900, (i * 91) % 700));
  const { layoutMarkers } = page();
  const start = performance.now();
  const result = layoutMarkers(places, []);
  assert.ok(performance.now() - start < 100);
  assert.ok(result.some((m) => m.display === "hidden") && result.some((m) => m.display === "normal"));
});

const NEXT_DOOR = { ...SCHOOL, name: "École voisine", lat: 48.8531, rating: 6 };

test("zooming in shows the places that had no room, and keeps the others", async () => {
  const { p, card, maps } = await show(makeHass(alert("off", [SCHOOL, NEXT_DOOR])));
  const kept = at(p, SCHOOL);
  assert.equal(at(p, NEXT_DOOR), undefined);
  assert.equal(placesLine(card), "Abris polyvalents · zoomez pour voir plus de lieux");
  p.scale *= 10;
  maps[0].fire("zoomend");
  maps[0].fire("moveend");
  assert.ok(at(p, NEXT_DOOR));
  assert.equal(at(p, SCHOOL), kept); // the same marker: an open popup stays
  assert.equal(placesLine(card), "Abris polyvalents");
  p.scale /= 10;
  maps[0].fire("zoomend");
  assert.equal(at(p, NEXT_DOOR), undefined);
});

test("zooming is not suggested for nothing", async () => {
  // Out of the screen.
  const far = [SCHOOL, NEXT_DOOR].map((s) => ({ ...s, lat: s.lat - 0.1 }));
  let { card } = await show(makeHass(alert("off", far)));
  assert.equal(placesLine(card), "Abris polyvalents");
  // Already as close as possible.
  ({ card } = await show(makeHass(alert("off", [SCHOOL, NEXT_DOOR])), {}, page((q) => { q.maxZoom = 10; })));
  assert.equal(placesLine(card), "Abris polyvalents");
});

// --- line above the map --------------------------------------------------------------------

test("the line says what the places are chosen for", async () => {
  const { card } = await show(makeHass({ ...alert("off", [SCHOOL]), ...recommend("alice", SCHOOL) }));
  assert.equal(placesLine(card), "Abris polyvalents");
  card.hass = makeHass({ ...alert("on", [SCHOOL], EARTHQUAKE), ...recommend("alice", SCHOOL) });
  assert.equal(placesLine(card), "Lieux adaptés : séisme");
  const banner = card.shadowRoot.querySelector("#alert-banner");
  assert.equal(banner.textContent, "ALERTE : SÉISME");
  card.hass = makeHass(alert("on", [], { threat_type: "nuclear_chemical", drill: true }));
  assert.equal(banner.textContent, "EXERCICE : NUCLÉAIRE OU CHIMIQUE");
});

test("no suited place is only announced once the search has had time", async (t) => {
  const wait = fakeTime(t);
  const nothing = { ...alert("on", [SCHOOL], EARTHQUAKE), ...nothingFor("alice") };
  const { card } = await show(makeHass(nothing));
  assert.equal(placesLine(card), "Lieux adaptés : séisme");
  await wait(3000);
  card.hass = makeHass(nothing);
  assert.equal(placesLine(card), "Lieux adaptés : séisme");
  await wait(2000);
  assert.equal(placesLine(card), "Aucun lieu adapté connu : suivez les consignes des autorités");
  card.hass = makeHass({ ...nothing, ...recommend("alice", PARK) });
  assert.equal(placesLine(card), "Lieux adaptés : séisme");
  // Another alert: another search.
  card.hass = makeHass(nothing);
  await wait(5000);
  assert.match(placesLine(card), /^Aucun/);
  card.hass = makeHass({ ...nothing, ...alert("on", [], { threat_type: "flood", rated_for: ["flood"] }) });
  assert.equal(placesLine(card), "Lieux adaptés : inondation");
});

test("a card attached again waits for the search again", async (t) => {
  const wait = fakeTime(t);
  const { card } = await show(makeHass({ ...alert("on", [SCHOOL], EARTHQUAKE), ...nothingFor("alice") }));
  await wait(5000);
  assert.match(placesLine(card), /^Aucun/);
  card.isConnected = false;
  card.disconnectedCallback();
  await settle();
  await wait(MINUTE);
  card.isConnected = true;
  card.connectedCallback();
  await settle();
  assert.equal(placesLine(card), "Lieux adaptés : séisme");
  await wait(5000);
  assert.match(placesLine(card), /^Aucun/);
});

test("the line above the map is read aloud when it changes", async () => {
  const { card } = await show(makeHass());
  assert.equal(card.shadowRoot.querySelector("#places-line").role, "status");
});

test("nothing is concluded from people who were not located", async (t) => {
  const wait = fakeTime(t);
  const { card } = await show(makeHass({
    ...alert("on", [SCHOOL], EARTHQUAKE), ...nothingFor("alice"),
    "person.alice": { state: "unknown", attributes: {} },
  }));
  await wait(MINUTE);
  assert.equal(placesLine(card), "Lieux adaptés : séisme");
});

test("without a list, only its own notice speaks", async (t) => {
  const wait = fakeTime(t);
  for (const shelter_list of ["searching", "missing"]) {
    const states = { ...alert("on", [], { ...EARTHQUAKE, shelter_list }), ...nothingFor("alice") };
    const { card } = await show(makeHass(states));
    await wait(MINUTE);
    assert.equal(placesLine(card), "");
    // A place added by hand can still be recommended.
    card.hass = makeHass({ ...states, ...recommend("alice", PARK) });
    assert.equal(placesLine(card), "Lieux adaptés : séisme");
  }
});

// --- registration ---------------------------------------------------------------------------

test("in Home Assistant, the card waits for the final registry", async () => {
  // Its frontend replaces window.customElements and window.HTMLElement while
  // it starts, sometimes after this script has run.
  const p = page((q) => { q.document.inHomeAssistant = true; });
  p.load(); // twice, as after an update
  await settle();
  assert.deepEqual(p.defined, {});
  assert.equal(p.logs.length, 0);

  const final = {};
  class PatchedElement extends FakeElement {}
  p.window.customElements = p.registry(final);
  p.window.HTMLElement = PatchedElement;
  p.window.customElements.define("home-assistant", class {});
  await settle();
  assert.deepEqual(p.defined, {});
  assert.ok(final["shelter-map-card"].prototype instanceof PatchedElement);
  assert.equal(p.window.customCards.length, 1);
  assert.equal(p.logs.length, 1);
});

test("a page still loading is read to its end before deciding", async () => {
  for (const inHomeAssistant of [true, false]) {
    const p = page((q) => { q.document.readyState = "loading"; });
    assert.deepEqual(p.defined, {});
    p.document.inHomeAssistant = inHomeAssistant;
    p.document.fire("DOMContentLoaded");
    await settle();
    assert.equal("shelter-map-card" in p.defined, !inHomeAssistant);
  }
});

// --- version --------------------------------------------------------------------------------

test("the version is the one of the manifest, and a second load is harmless", () => {
  const manifest = JSON.parse(readFileSync(
    new URL("../../custom_components/shelter_finder/manifest.json", import.meta.url), "utf8",
  ));
  const p = page();
  assert.equal(p.CARD_VERSION, manifest.version);
  assert.ok(p.logs[0].includes(`v${manifest.version}`));
  p.load();
  assert.equal(p.window.customCards.length, 1);
});
