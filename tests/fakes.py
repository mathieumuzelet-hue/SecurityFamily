"""Fake HTTP session shared by the alert source tests.

Not aioresponses: aiohttp's resolver threads trip the strict teardown of
pytest-homeassistant-custom-component.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

FIXTURES = Path(__file__).parent / "fixtures"


def load_fixture(name: str) -> Any:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class FakeResponse:
    def __init__(self, status: int = 200, payload: Any = None, text: str | None = None) -> None:
        self.status = status
        self._payload = payload
        self._text = text

    async def json(self, content_type: str | None = "application/json") -> Any:
        return self._payload if self._text is None else json.loads(self._text)

    async def __aenter__(self) -> FakeResponse:
        return self

    async def __aexit__(self, *exc: Any) -> None:
        return None


class FakeSession:
    """Answers by URL substring. An answer is a FakeResponse or an exception."""

    def __init__(self, **answers: Any) -> None:
        self.answers = answers
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def get(self, url: str, **kwargs: Any) -> FakeResponse:
        self.calls.append((url, kwargs))
        for part, answer in self.answers.items():
            if part in url:
                if isinstance(answer, BaseException):
                    raise answer
                return answer
        raise AssertionError(f"Unexpected URL: {url}")

    def count(self, part: str) -> int:
        return sum(part in url for url, _ in self.calls)


def geo(name: str) -> FakeResponse:
    return FakeResponse(payload=load_fixture(f"geo_api_{name}.json"))


def vigilance(name: str) -> FakeResponse:
    return FakeResponse(payload=load_fixture(f"meteo_france_{name}.json"))
