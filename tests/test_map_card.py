"""The Lovelace card: its address, and its own tests, run by Node."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from custom_components.shelter_finder import _register_frontend
from custom_components.shelter_finder.const import VERSION

NODE = shutil.which("node")


# Skipped on a computer without Node, but never on GitHub, which provides it.
@pytest.mark.skipif(NODE is None and not os.environ.get("CI"), reason="Node is not installed")
def test_card_in_node() -> None:
    assert NODE, "Node is needed to test the map card"
    result = subprocess.run(
        [NODE, "--test", str(Path(__file__).parent / "js" / "card.test.mjs")],
        capture_output=True, text=True, timeout=60, check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


async def test_the_address_of_the_card_changes_with_the_version() -> None:
    hass = MagicMock(data={})
    hass.http.async_register_static_paths = AsyncMock()
    with patch("homeassistant.components.frontend.add_extra_js_url") as add:
        await _register_frontend(hass)
        await _register_frontend(hass)
    add.assert_called_once_with(hass, f"/shelter_finder/shelter-map-card.js?v={VERSION}")
