"""Check the map card in a real Chromium, with the real Leaflet and Plan IGN.

Not run by pytest nor on GitHub: it needs a browser and the Internet.

    docker run --rm -v "$PWD":/r:ro -v /tmp/shots:/shots \
        mcr.microsoft.com/playwright/python:v1.66.0-noble \
        sh -c "pip install -q --break-system-packages playwright==1.66.0 &&
               python3 /r/tests/browser/check_card.py /shots"
"""

from __future__ import annotations

import base64
import json
import random
import sys
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

CARD = Path(__file__).parents[2] / "custom_components/shelter_finder/www/shelter-map-card.js"
SHOTS = Path(sys.argv[1]) if len(sys.argv) > 1 else None
ORIGIN = "http://ha.test"
PIXEL = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)
EVIL = "<img src=x onerror=\"window.hacked=1\">"
PARIS, LYON, BERLIN = (48.8566, 2.3522), (45.764, 4.8357), (52.52, 13.405)

# Fictitious: type, name, metres to the north and to the east of Alice, then
# the ratings without alert and for an earthquake.
PLACES = [
    ("subway", "Station Exemple", 250, 300, 6.7, 2),
    ("bunker", "Bunker Exemple", 800, -900, 7, 2),
    ("civic", "Mairie Exemple", 450, -350, 6, 3),
    ("school", "École Exemple", -300, 450, 5.2, 4),
    ("worship", "Église Exemple", -500, -500, 4.5, 3),
    ("shelter", "Refuge Exemple", 700, 500, 3.5, 5),
    ("sports", "Gymnase Exemple", -650, 150, 3.5, 7),
    ("hospital", "Hôpital Exemple", 100, -800, 4.2, 4),
    ("government", "Préfecture Exemple", -150, -1100, 4.7, 3),
    ("police", "Commissariat Exemple", 550, 900, 5.2, 3),
    ("open_space", "Parc Exemple", -100, 750, 2.7, 10),
    ("underground_parking", "Parking Exemple", 900, 0, 5.2, 1),
    # Close together, as in a town.
    ("school", "École Exemple 2", -320, 520, 5.2, 4),
    ("worship", "Chapelle Exemple", -270, 500, 4.5, 3),
    ("worship", "Temple Exemple", -340, 480, 4.5, 3),
]
GOOD_FOR = {"open_space": ["earthquake"], "subway": ["storm", "attack", "armed_conflict", "nuclear_chemical"]}

SETUP = """([states, components, config]) => {
  window.calls = 0;
  window.token = "t1";
  const card = document.createElement("shelter-map-card");
  card.setConfig(Object.assign({entities: ["person.alice", "person.bob"]}, config));
  card.hass = {
    states, config: {components},
    hassUrl: (path) => new URL(path, location.origin).toString(),
    callWS: async () => { window.calls++; return {token: window.token}; },
  };
  document.body.appendChild(card);
  window.card = card;
}"""


def person(name: str, place: tuple[float, float]) -> dict:
    return {"state": "home", "attributes": {
        "friendly_name": name, "latitude": place[0], "longitude": place[1],
    }}


def states(alice, bob, shelter=None) -> dict:
    result = {"person.alice": person("Alice", alice), "person.bob": person(EVIL, bob)}
    if shelter:
        result["binary_sensor.alert"] = {"state": "off", "attributes": {
            "shelter_list": "up_to_date", "shelters": [shelter],
        }}
    return result


def town(threat: str | None, best: str | None) -> dict:
    """Alice and Bob among the places, and the recommendation for Alice."""
    shelters = [{
        "type": kind, "name": name, "source": "osm",
        "lat": PARIS[0] + north / 111_000, "lon": PARIS[1] + east / 73_000,
        "rating": quake if threat else usual, "good_for": GOOD_FOR.get(kind, ["storm", "flood"]),
    } for kind, name, north, east, usual, quake in PLACES]
    result = states(PARIS, (PARIS[0] - 0.006, PARIS[1] - 0.012))
    result["person.bob"]["attributes"]["friendly_name"] = "Bob"
    result["binary_sensor.alert"] = {"state": "on" if threat else "off", "attributes": {
        "shelter_list": "up_to_date", "shelters": shelters, "threat_type": threat,
        "rated_for": [threat] if threat else ["storm", "earthquake"],
    }}
    place = next((s for s in shelters if s["name"] == best), None)
    result["sensor.alice_shelter_nearest"] = {
        "state": best or "unknown",
        "attributes": {"latitude": place["lat"], "longitude": place["lon"], "shelter_type": place["type"]}
        if place else {},
    }
    result["sensor.alice_shelter_distance"] = {"state": "980" if place else "unknown", "attributes": {}}
    result["sensor.alice_shelter_eta"] = {"state": "11.7" if place else "unknown", "attributes": {}}
    return result


class Proxy:
    """The tile proxy of Home Assistant: only accepts the current token."""

    def __init__(self, page: Page) -> None:
        self.token = "t1"
        self.served = self.refused = 0
        page.route(f"{ORIGIN}/**", self.answer)

    def answer(self, route) -> None:
        if "/api/map_tiles/raster/" not in route.request.url:
            route.fulfill(
                body="<!doctype html><style>ha-card{display:block}</style><body>",
                content_type="text/html",
                headers={"Referrer-Policy": "no-referrer"},  # like Home Assistant
            )
        elif route.request.url.endswith(f"?token={self.token}"):
            self.served += 1
            route.fulfill(body=PIXEL, content_type="image/png")
        else:
            self.refused += 1
            route.fulfill(status=403)


def open_card(browser, values, components=(), config=None):
    page = browser.new_page(viewport={"width": 700, "height": 600})
    errors: list[str] = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    proxy = Proxy(page)
    page.goto(ORIGIN)
    page.add_script_tag(path=str(CARD), type="module")
    page.wait_for_function("!!customElements.get('shelter-map-card')")
    page.evaluate(SETUP, [json.loads(json.dumps(values)), list(components), config or {}])
    page.wait_for_selector(".leaflet-tile-pane", state="attached")
    page.wait_for_load_state("networkidle")
    page.wait_for_timeout(500)
    return page, proxy, errors


def shot(page: Page, name: str) -> None:
    if SHOTS:
        page.screenshot(path=str(SHOTS / f"{name}.png"))


def tiles(page: Page) -> int:
    """Tiles that really show a picture."""
    return page.evaluate(
        "[...card.shadowRoot.querySelectorAll('.leaflet-tile-loaded')]"
        ".filter(t => t.naturalWidth && !t.src.includes('undefined')).length"
    )


def notice(page: Page) -> str:
    return page.locator("#tile-notice").inner_text()


def titles(page: Page) -> list[str]:
    return page.evaluate(
        "[...card.shadowRoot.querySelectorAll('.shelter-poi-marker')].map(m => m.title)"
    )


def check_town(browser) -> None:
    """Which places show, without an alert and during one."""
    for name, threat, best, line, types in (
        ("5-no-alert", None, "Station Exemple", "Abris polyvalents", 12),
        ("7-earthquake", "earthquake", "Parc Exemple", "Lieux adaptés : séisme", 9),
    ):
        page, _, errors = open_card(browser, town(threat, best), config={"default_zoom": 14})
        # The group of places on the right has no room for all its markers.
        assert page.locator("#places-line").inner_text() == f"{line} · zoomez pour voir plus de lieux"
        shown = {title.split(" : ")[-1] for title in titles(page)}
        assert len(shown) == types, shown
        assert ("Bunker" in shown) == (threat is None)
        # The line stays whole, above the map.
        box, map_box = page.locator("#places-line").bounding_box(), page.locator("#map").bounding_box()
        assert box["height"] > 20 and box["y"] + box["height"] <= map_box["y"]
        shot(page, name)
        page.locator("[title^='Lieu recommandé']").click()
        page.wait_for_timeout(500)
        page.wait_for_load_state("networkidle")
        popup = page.locator(".leaflet-popup-content").inner_text()
        assert best in popup and "980 m (~12 min)" in popup and "Adapté : " in popup, popup
        shot(page, f"{int(name[0]) + 1}-popup-{name[2:]}")
        assert not errors, errors

    nothing = town("earthquake", None)
    places = nothing["binary_sensor.alert"]["attributes"]["shelters"]
    places[:] = [s for s in places if s["rating"] < 3]
    page, _, _ = open_card(browser, nothing, config={"default_zoom": 14})
    page.wait_for_timeout(5000)
    assert page.locator("#places-line").inner_text() == (
        "Aucun lieu adapté connu : suivez les consignes des autorités"
    )
    assert titles(page) == []
    shot(page, "9-nothing-suited")
    print("ok  places without an alert, for an earthquake, and none suited")


def check_dense(browser) -> None:
    """A big town, with the recommended place 30 m from Alice."""
    values = town(None, "Station Exemple")
    alert = values["binary_sensor.alert"]["attributes"]
    draw = random.Random(1)
    for i in range(300):
        kind, _, _, _, usual, _ = draw.choice(PLACES)
        alert["shelters"].append({
            "type": kind, "name": f"Lieu Exemple {i}", "source": "osm", "rating": usual, "good_for": ["storm"],
            "lat": PARIS[0] + draw.gauss(0, 0.009), "lon": PARIS[1] + draw.gauss(0, 0.013),
        })
    best = next(s for s in alert["shelters"] if s["name"] == "Station Exemple")
    best["lat"], best["lon"] = PARIS[0] + 30 / 111_000, PARIS[1]
    values["sensor.alice_shelter_nearest"]["attributes"].update(latitude=best["lat"], longitude=best["lon"])
    page, _, errors = open_card(browser, values)

    def check(name: str) -> int:
        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(500)
        shot(page, name)
        found = page.evaluate("""() => {
          const box = m => { const r = m.getBoundingClientRect(); return {x: r.x + r.width / 2, y: r.y + r.height / 2, w: r.width}; };
          const all = [...card.shadowRoot.querySelectorAll('.shelter-poi-marker')];
          const star = all.find(m => m.title.startsWith('Lieu recommandé'));
          const at = box(star), people = [...card.shadowRoot.querySelectorAll('.shelter-person-marker')].map(box);
          const others = all.filter(m => m !== star).map(box);
          return {
            count: all.length,
            onTop: star.contains(card.shadowRoot.elementFromPoint(at.x, at.y)),
            gap: Math.min(...people.map(p => Math.hypot(p.x - at.x, p.y - at.y))),
            overlaps: others.filter((a, i) => [at, ...others.slice(0, i)].some(b =>
              Math.max(Math.abs(a.x - b.x), Math.abs(a.y - b.y)) < (a.w + b.w) / 2 - 2)).length,
          };
        }""")
        assert found["onTop"] and found["gap"] > 33 and not found["overlaps"], found
        return found["count"]

    first = check("10-dense")
    assert page.locator("#places-line").inner_text() == "Abris polyvalents · zoomez pour voir plus de lieux"
    page.locator("[title^='Lieu recommandé']").click()
    page.wait_for_timeout(500)
    page.evaluate("card._map.setZoomAround([48.8566, 2.3522], card._map.getZoom() + 2)")
    page.wait_for_timeout(1000)
    assert "Station Exemple" in page.locator(".leaflet-popup-content").inner_text()
    shot(page, "11-dense-popup-after-zoom")
    page.evaluate("card._map.closePopup()")
    page.evaluate("card._map.setView([48.8566, 2.3522], card._map.getZoom(), {animate: false})")
    closer = check("12-dense-closer")
    assert first < closer, (first, closer)
    print(f"ok  dense town: {first} markers, then {closer} two levels closer, in", page.evaluate(
        "(() => { const t = performance.now(); card._arrangeShelters(); return Math.round(performance.now() - t); })()"
    ), "ms")
    assert not errors, errors


def people_in_view(page: Page) -> int:
    return page.evaluate("""() => {
      const map = card.shadowRoot.querySelector('#map').getBoundingClientRect();
      return [...card.shadowRoot.querySelectorAll('.shelter-person-marker')].filter(m => {
        const r = m.getBoundingClientRect();
        return r.x > map.x && r.right < map.right && r.y > map.y && r.bottom < map.bottom;
      }).length;
    }""")


def main() -> None:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()

        shelter = {"name": EVIL, "type": EVIL, "lat": PARIS[0] + 0.005, "lon": PARIS[1]}
        page, _, errors = open_card(browser, states(PARIS, LYON, shelter))
        assert tiles(page) > 4, "Plan IGN does not show"
        assert notice(page) == ""
        assert "IGN" in page.locator(".leaflet-control-attribution").inner_text()
        assert people_in_view(page) == 1
        shot(page, "1-ign")
        page.locator(".shelter-poi-marker").first.click()
        page.wait_for_timeout(500)
        assert "<img" in page.locator(".leaflet-popup-content").inner_text()
        shot(page, "2-popup")
        page.get_by_role("button", name="Tout le monde").click()
        page.wait_for_timeout(1500)
        page.wait_for_load_state("networkidle")
        assert people_in_view(page) == 2
        shot(page, "3-everybody")
        assert not page.evaluate("window.hacked")
        assert not errors, errors
        print("ok  Plan IGN, first view, buttons, HTML in names")

        check_town(browser)
        check_dense(browser)

        page, _, _ = open_card(browser, states(BERLIN, BERLIN))
        assert "ne couvre que la France" in notice(page)
        shot(page, "4-berlin")
        page.evaluate("card._map.setView([48.8566, 2.3522], 13, {animate: false})")
        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(1000)
        assert notice(page) == "" and tiles(page) > 4
        print("ok  message outside of France, gone once back")

        page, proxy, errors = open_card(browser, states(PARIS, LYON), ["map_tiles"])
        assert proxy.served and not proxy.refused and tiles(page) > 4
        assert "IGN" not in page.locator(".leaflet-control-attribution").inner_text()
        # The computer slept: the token of the page is no longer valid.
        proxy.token = "t2"
        page.evaluate("window.token = 't2'")
        page.get_by_role("button", name="Tout le monde").click()
        page.wait_for_timeout(1500)
        assert proxy.refused and "indisponible" in notice(page)
        page.wait_for_timeout(3500)
        assert notice(page) == "" and tiles(page) > 4
        assert page.locator(".leaflet-tile[src*='token=t1']").count() == 0
        print("ok  proxy of Home Assistant, expired token")

        # Detached then attached, now and later.
        view = "[card._map.getCenter().lat, card._map.getCenter().lng, card._map.getZoom()]"
        before = page.evaluate(view)
        page.evaluate("card._map.marked = true; card.remove(); document.body.append(card)")
        page.wait_for_timeout(300)
        assert page.evaluate("card._map.marked")
        calls = page.evaluate("card.remove(), calls")
        page.wait_for_timeout(300)
        assert page.evaluate("card._map === null && calls") == calls
        page.evaluate("document.body.append(card)")
        page.wait_for_timeout(1000)
        after = page.evaluate(view)
        # Leaflet rounds to the pixel (0.02 degree at this zoom).
        assert all(abs(a - b) < 0.03 for a, b in zip(before, after)), (before, after)
        assert tiles(page) > 4, (tiles(page), proxy.served, proxy.refused)
        assert not errors, errors
        print("ok  card detached and attached")

        # Hidden at first, as in a tab.
        page, _, errors = open_card(browser, states(PARIS, LYON))
        page.evaluate("""() => {
          const old = card, box = document.createElement('div');
          window.card = document.createElement('shelter-map-card');
          card.setConfig(old.config); card.hass = old._hass; old.remove();
          box.style.display = 'none'; box.append(card); document.body.append(box);
          setTimeout(() => { box.style.display = ''; }, 500);
        }""")
        page.wait_for_timeout(2500)
        assert people_in_view(page) == 1 and tiles(page) > 4
        assert not errors, errors
        print("ok  card hidden at first")
        browser.close()


if __name__ == "__main__":
    main()
