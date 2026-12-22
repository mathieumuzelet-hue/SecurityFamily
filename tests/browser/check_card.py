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
