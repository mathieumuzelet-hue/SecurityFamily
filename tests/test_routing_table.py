"""Real routes: one request per person, shared, spaced, and never half used.

The server is simulated by a fake session: aiohttp's resolver thread would be
reported as a leak by the test framework.
"""

from __future__ import annotations

import asyncio
import re
import time
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from unittest.mock import MagicMock, patch

import aiohttp
import pytest

from custom_components.shelter_finder import alert_coordinator as alert_module
from custom_components.shelter_finder import routing
from custom_components.shelter_finder.alert_coordinator import AlertCoordinator
from custom_components.shelter_finder.const import USER_AGENT
from custom_components.shelter_finder.routing import RoutingService

PUBLIC = "https://routing.openstreetmap.de/routed-foot"
OWN = "http://osrm.local:5000"
PERSON = (48.8530, 2.3499)


def shelter(name: str, north: float, shelter_type: str = "civic") -> dict:
    """A shelter `north` thousandths of a degree (111 m each) from the person."""
    return {
        "id": name, "name": name, "shelter_type": shelter_type,
        "latitude": PERSON[0] + north / 1000, "longitude": PERSON[1],
    }


A, B, C = shelter("a", 1), shelter("b", 2), shelter("c", 3)


class Response:
    def __init__(self, status=200, payload=None, headers=None) -> None:
        self.status, self.payload, self.headers = status, payload, headers or {}

    async def json(self, content_type=None):
        if isinstance(self.payload, Exception):
            raise self.payload
        return self.payload


class Server:
    """Answers with a function of the URL; keeps the requests and their time."""

    def __init__(self, answer) -> None:
        self.answer = answer
        self.calls: list[str] = []
        self.times: list[float] = []
        self.headers: list[dict] = []
        self.delay = 0.0

    def get(self, url, *, headers=None, timeout=None):
        server = self

        class _Request:
            async def __aenter__(self):
                server.calls.append(url)
                server.times.append(time.monotonic())
                server.headers.append(headers)
                await asyncio.sleep(server.delay)
                result = server.answer(url)
                if isinstance(result, Exception):
                    raise result
                return result

            async def __aexit__(self, *_):
                return None

        return _Request()


def table(*distances) -> Response:
    """The person comes first, at 0 m, then each shelter; 1 m/s."""
    row = [0, *distances]
    return Response(payload={"code": "Ok", "distances": [row], "durations": [row]})


def service(server: Server, url: str = PUBLIC) -> RoutingService:
    return RoutingService(session=server, enabled=True, url=url)


@pytest.fixture(autouse=True)
def gates(monkeypatch):
    """Forget the previous test, and do not wait whole seconds."""
    monkeypatch.setattr(routing, "_PUBLIC_GATES", {})
    monkeypatch.setattr(routing, "PUBLIC_INTERVAL_S", 0.1)


def alerts(routing_service, shelters, threat: str | None = "attack") -> AlertCoordinator:
    hass = MagicMock()
    hass.states.get.return_value.attributes = {"latitude": PERSON[0], "longitude": PERSON[1]}
    result = AlertCoordinator(
        hass, MagicMock(data=shelters, search_radius=20000), ["person.alice"],
        routing_service=routing_service,
    )
    if threat:
        result.trigger(threat)
    return result


async def calm(routing_service, shelters) -> dict:
    """The recommendation without an alert."""
    return await alerts(routing_service, shelters, None).get_recommended_shelter("person.alice")


# --- one request -----------------------------------------------------------------


async def test_one_table_request_for_every_shelter() -> None:
    server = Server(lambda url: table(150, 260, 370))
    routes = await service(server).async_get_routes_batch(*PERSON, [A, B, C])
    assert server.calls == [
        f"{PUBLIC}/table/v1/foot/2.3499,48.853;2.3499,48.854;2.3499,48.855;2.3499,48.856"
        "?sources=0&annotations=duration,distance"
    ]
    assert server.headers == [{"User-Agent": USER_AGENT}]
    assert {k: (r.distance_m, r.eta_seconds, r.source) for k, r in routes.items()} == {
        "a": (150, 150, "osrm"), "b": (260, 260, "osrm"), "c": (370, 370, "osrm"),
    }


async def test_the_answer_is_kept() -> None:
    server = Server(lambda url: table(150))
    svc = service(server)
    for _ in range(2):
        assert (await svc.async_get_routes_batch(*PERSON, [A]))["a"].source == "osrm"
    assert len(server.calls) == 1


async def test_simultaneous_identical_searches_share_one_request() -> None:
    server = Server(lambda url: table(150, 260))
    server.delay = 0.02
    svc = service(server)
    results = await asyncio.gather(
        *(calm(svc, [A, B]) for _ in range(3)),
        svc.async_get_routes_batch(*PERSON, [B, A]),
    )
    assert len(server.calls) == 1
    assert [r["distance_m"] for r in results[:3]] == [150] * 3
    assert results[3]["b"].distance_m == 260


async def test_a_failure_is_shared_too_then_tried_again(monkeypatch) -> None:
    server = Server(lambda url: Response(500))
    svc = service(server)
    for _ in range(3):
        assert (await svc.async_get_routes_batch(*PERSON, [A]))["a"].source == "haversine"
    assert len(server.calls) == 1
    monkeypatch.setattr(routing, "FAILURE_TTL_S", 0)
    svc = service(server)
    await svc.async_get_routes_batch(*PERSON, [A])
    await svc.async_get_routes_batch(*PERSON, [A])
    assert len(server.calls) == 3


async def test_who_gives_up_does_not_cancel_the_others() -> None:
    server = Server(lambda url: table(150))
    server.delay = 0.05
    svc = service(server)
    with pytest.raises(TimeoutError):
        async with asyncio.timeout(0.01):
            await svc.async_get_routes_batch(*PERSON, [A])
    assert (await svc.async_get_routes_batch(*PERSON, [A]))["a"].source == "osrm"
    assert len(server.calls) == 1


async def test_closing_stops_the_requests() -> None:
    server = Server(lambda url: table(150))
    server.delay = 60
    svc = service(server)
    waiting = asyncio.create_task(svc.async_get_routes_batch(*PERSON, [A]))
    await asyncio.sleep(0.01)
    svc.close()
    assert (await waiting)["a"].source == "haversine"


# --- real and straight-line distances are never compared ----------------------------


async def test_unreachable_shelters_are_left_out() -> None:
    server = Server(lambda url: table(None, 900))
    svc = service(server)
    assert set(await svc.async_get_routes_batch(*PERSON, [A, B])) == {"b"}
    best = await calm(svc, [A, B])
    assert (best["name"], best["route_source"]) == ("b", "osrm")
    best = await alerts(svc, [A, B]).get_best_shelter("person.alice")
    assert (best["name"], best["route_source"], best["distance_m"]) == ("b", "osrm", 900)


async def test_all_unreachable_still_gives_a_shelter() -> None:
    server = Server(lambda url: table(None, None))
    best = await alerts(service(server), [A, B]).get_best_shelter("person.alice")
    assert (best["name"], best["route_source"]) == ("a", "haversine")


@pytest.mark.parametrize("url", [PUBLIC, OWN])
@pytest.mark.parametrize("answer", [
    Response(500), Response(400, {"code": "NoSegment"}), TimeoutError(),
    aiohttp.ClientConnectionError(), Response(payload=ValueError("not JSON")),
    Response(payload={"code": "Ok"}), Response(payload=[]), Response(payload={"code": "Ok", "distances": [[0]], "durations": [[0]]}),
])
async def test_any_failure_uses_straight_lines_everywhere(url, answer) -> None:
    server = Server(lambda url: answer)
    routes = await service(server, url).async_get_routes_batch(*PERSON, [A, B, C])
    assert {k: r.source for k, r in routes.items()} == dict.fromkeys("abc", "haversine")
    assert routes["a"].distance_m == pytest.approx(111, abs=1)
    assert routes["a"].eta_seconds == pytest.approx(111 / 1.4, abs=1)


async def test_far_shelters_do_not_win_with_a_straight_line() -> None:
    # The 11th and next used to be compared by straight line with real routes.
    shelters = [shelter(f"s{i}", i) for i in range(1, 13)]
    server = Server(lambda url: table(*(5000 + i for i in range(12))))
    best = await calm(service(server), shelters)
    assert (best["name"], best["distance_m"], best["route_source"]) == ("s1", 5000, "osrm")


async def test_a_long_list_keeps_the_best_types_for_an_alert() -> None:
    near = [shelter(f"s{i}", i / 10) for i in range(1, 120)]
    bunker = shelter("bunker", 12, "bunker")

    def answer(url):
        count = url.count(";")
        assert count == routing.MAX_DESTINATIONS
        return table(*range(100, 100 + count))

    server = Server(answer)
    svc = service(server)
    best = await alerts(svc, [*near, bunker], "attack").get_best_shelter("person.alice")
    assert (best["name"], best["route_source"]) == ("bunker", "osrm")
    best = await calm(svc, [*near, bunker])
    assert best["name"] == "s1"


# --- a server without `table` -----------------------------------------------------------


@pytest.mark.parametrize("refusal", [
    Response(404, ValueError()), Response(501), Response(400, {"code": "InvalidService"}),
    Response(payload={"code": "Ok", "durations": [[0, 1, 2]]}),  # OSRM before 5.18
])
async def test_own_server_without_table(refusal) -> None:
    def answer(url):
        if "/table/" in url:
            return refusal
        if ",48.854?" in url:
            return Response(400, {"code": "NoRoute"})
        return Response(payload={"code": "Ok", "routes": [{"distance": 700, "duration": 600}]})

    server = Server(answer)
    routes = await service(server, OWN).async_get_routes_batch(*PERSON, [A, B])
    assert {k: (r.distance_m, r.source) for k, r in routes.items()} == {"b": (700, "osrm")}
    assert len(server.calls) == 3


async def test_own_server_without_table_and_a_partial_failure() -> None:
    def answer(url):
        if "/table/" in url:
            return Response(404)
        if ",48.854?" in url:
            return Response(500)
        return Response(payload={"code": "Ok", "routes": [{"distance": 700, "duration": 600}]})

    routes = await service(Server(answer), OWN).async_get_routes_batch(*PERSON, [A, B])
    assert {r.source for r in routes.values()} == {"haversine"}


async def test_a_public_server_never_gets_one_request_per_shelter() -> None:
    server = Server(lambda url: Response(404))
    await service(server).async_get_routes_batch(*PERSON, [A, B, C])
    assert len(server.calls) == 1


# --- limits of the public servers --------------------------------------------------------


def people(count: int) -> list[tuple[float, float]]:
    return [(PERSON[0] + i / 100, PERSON[1]) for i in range(count)]


async def search_all(svcs, positions, **kwargs):
    return await asyncio.gather(*(
        svcs[i % len(svcs)].async_get_routes_batch(*p, [A], **kwargs)
        for i, p in enumerate(positions)
    ))


@pytest.mark.parametrize("url", [PUBLIC, "https://routing.openstreetmap.de/routed-car/"])
async def test_public_requests_are_spaced(url) -> None:
    server = Server(lambda url: table(150))
    # Two services: the integration is loaded again when an option changes.
    await search_all([service(server, url), service(server, url)], people(4))
    gaps = [b - a for a, b in zip(server.times, server.times[1:])]
    assert len(gaps) == 3
    assert min(gaps) >= 0.095


def test_the_real_interval_is_one_second() -> None:
    import importlib.util

    spec = importlib.util.find_spec("custom_components.shelter_finder.routing")
    source = open(spec.origin, encoding="utf-8").read()
    assert float(re.search(r"^PUBLIC_INTERVAL_S = (\S+)", source, re.M)[1]) >= 1


async def test_own_server_is_not_limited() -> None:
    server = Server(lambda url: table(150))
    await search_all([service(server, OWN)], people(5))
    assert server.times[-1] - server.times[0] < 0.3


async def test_an_alert_goes_first(monkeypatch) -> None:
    monkeypatch.setattr(routing, "PUBLIC_INTERVAL_S", 0.3)
    server = Server(lambda url: table(150))
    svc = service(server)
    positions = people(6)
    waiting = asyncio.create_task(search_all([svc], positions[:5]))
    await asyncio.sleep(0.02)
    await svc.async_get_routes_batch(*positions[5], [A], urgent=True)
    assert len(server.calls) == 2
    assert ",48.903;" in server.calls[1]
    assert (await alerts(svc, [B]).get_best_shelter("person.alice"))["name"] == "b"
    assert len(server.calls) == 3
    # The same search, already waiting as a normal one, moves forward too.
    await svc.async_get_routes_batch(*positions[4], [A], urgent=True)
    assert len(server.calls) == 4
    await waiting


async def test_an_alert_does_not_wait_for_a_slow_server(monkeypatch) -> None:
    monkeypatch.setattr(alert_module, "ROUTING_TIMEOUT_S", 0.05)
    server = Server(lambda url: table(900, 150))
    server.delay = 0.5
    svc = service(server)
    alert = alerts(svc, [A, B])
    started = time.monotonic()
    best = await alert.get_best_shelter("person.alice")
    assert time.monotonic() - started < 0.4
    assert (best["name"], best["route_source"]) == ("a", "haversine")
    # The answer still serves the next search.
    await svc.async_get_routes_batch(*PERSON, [A, B])
    best = await alert.get_best_shelter("person.alice")
    assert (best["name"], best["route_source"]) == ("b", "osrm")
    assert len(server.calls) == 1


@pytest.mark.parametrize(("headers", "expected"), [
    ({}, 60), ({"Retry-After": "120"}, 120), ({"Retry-After": "soon"}, 60),
    ({"Retry-After": "-5"}, 60), ({"Retry-After": "nan"}, 60),
    ({"Retry-After": "999999"}, 3600),
    ({"Retry-After": lambda: format_datetime(datetime.now(timezone.utc) + timedelta(seconds=300), usegmt=True)}, 300),
])
@pytest.mark.parametrize("status", [429, 503])
async def test_pause_when_the_server_says_too_many(headers, expected, status) -> None:
    headers = {k: v() if callable(v) else v for k, v in headers.items()}
    server = Server(lambda url: Response(status, headers=headers))
    svc = service(server)
    results = await search_all([svc], people(3))  # two are waiting for their turn
    assert {r["a"].source for r in results} == {"haversine"}
    assert len(server.calls) == 1
    clock = time.monotonic
    server.answer = lambda url: table(150)
    for later, calls in ((expected - 5, 1), (expected + 5, 2)):
        with patch.object(routing.time, "monotonic", lambda: clock() + later):
            await service(server).async_get_routes_batch(*PERSON, [A])
        assert len(server.calls) == calls


# --- privacy ----------------------------------------------------------------------------------


@pytest.mark.parametrize("url", [PUBLIC, OWN])
@pytest.mark.parametrize("answer", [
    Response(429), Response(404), Response(500), TimeoutError(),
    aiohttp.InvalidURL("http://x/2.3499,48.853"), KeyError("2.3499,48.853"),
    RuntimeError("2.3499,48.853"), Response(payload=ValueError("2.3499,48.853")),
])
async def test_the_position_is_never_logged(caplog, url, answer) -> None:
    caplog.set_level("DEBUG")
    await service(Server(lambda url: answer), url).async_get_routes_batch(*PERSON, [A])
    ours = [r for r in caplog.records if r.name.startswith("custom_components")]
    assert ours
    assert "48.85" not in caplog.text and "2.349" not in caplog.text
    if isinstance(answer, Response) and answer.status >= 400:
        assert f"HTTP {answer.status}" in caplog.text
