"""services.yaml must offer what the code accepts."""

from pathlib import Path

import yaml

from custom_components.shelter_finder.const import SHELTER_TYPES, THREAT_TYPES

SERVICES = yaml.safe_load(
    (Path(__file__).parents[1] / "custom_components/shelter_finder/services.yaml")
    .read_text(encoding="utf-8")
)


def _options(service: str, field: str) -> set[str]:
    return set(SERVICES[service]["fields"][field]["selector"]["select"]["options"])


def test_trigger_alert_fields() -> None:
    fields = SERVICES["trigger_alert"]["fields"]
    assert set(fields) == {"threat_type", "message", "drill"}
    assert fields["drill"]["selector"] == {"boolean": None}
    assert _options("trigger_alert", "threat_type") == set(THREAT_TYPES)


def test_every_shelter_type_is_offered() -> None:
    assert _options("add_custom_poi", "shelter_type") == set(SHELTER_TYPES)
