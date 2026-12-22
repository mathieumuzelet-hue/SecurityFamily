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
  const p = { maps: [], layers: [], popups: [], icons: [], fits: [], logs: [], defined: {} };
  const L = {
    map() {
      const map = new Emitter();
      Object.assign(map, {
        box: { clientWidth: 600, clientHeight: 400 },
        getContainer: () => map.box,
        getZoom: () => 10,
        getCenter: () => "center",
        // Exactly the tiles 0..1 x 0..1
        getPixelBounds: () => ({ min: { x: 1, y: 1 }, max: { x: 511, y: 511 } }),
        fitBounds: (points, options) => { p.fits.push({ points, options }); },
        setView: (center) => { p.view = center; },
        invalidateSize: () => {}, removeLayer: () => {},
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
    marker() {
      const marker = {
        bindPopup: (html) => { p.popups.push(html); return marker; },
        getPopup: () => ({ setContent: (html) => p.popups.push(html) }),
        addTo: () => marker, remove: () => {}, setLatLng: () => {},
      };
      return marker;
    },
    polyline: () => ({ addTo: () => ({}) }),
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
    `"use strict";${source}; return { CARD_VERSION, IGN_SOURCE };`,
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
