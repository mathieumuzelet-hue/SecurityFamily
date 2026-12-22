"""Which phones belong to a person."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.shelter_finder.notify_targets import find_notify_services


@pytest.fixture
def phones(hass):
    """Register phones the way mobile_app does, without its web dependencies."""
    service = SimpleNamespace(registered_targets={})
    hass.data["mobile_app"] = {"notify": service}

    def add(name: str, tracker: str | None = None, push: bool = True) -> str:
        notify = f"mobile_app_{name}"
        webhook_id = f"webhook-{name}"
        entry = MockConfigEntry(
            domain="mobile_app", data={"webhook_id": webhook_id, "device_name": name},
        )
        entry.add_to_hass(hass)
        if push:
            service.registered_targets[notify] = webhook_id
            hass.services.async_register("notify", notify, lambda call: None)
        return er.async_get(hass).async_get_or_create(
            "device_tracker", "mobile_app", name, config_entry=entry,
            suggested_object_id=tracker or name,
        ).entity_id

    return add


def person(hass, name: str, *trackers: str) -> str:
    hass.states.async_set(f"person.{name}", "home", {"device_trackers": list(trackers)})
    return f"person.{name}"


async def test_linked_phone_wins_over_the_name(hass, phones) -> None:
    linked = phones("pixel_9", "renamed_tracker")
    phones("alice")
    assert find_notify_services(hass, person(hass, "alice", linked)) == ["mobile_app_pixel_9"]


async def test_every_linked_phone_is_used(hass, phones) -> None:
    alice = person(hass, "alice", phones("pixel_9"), phones("tablet"))
    assert find_notify_services(hass, alice) == ["mobile_app_pixel_9", "mobile_app_tablet"]


async def test_other_trackers_are_ignored(hass, phones) -> None:
    phones("alice")
    router = er.async_get(hass).async_get_or_create("device_tracker", "router", "x").entity_id
    alice = person(hass, "alice", router, "device_tracker.not_registered")
    assert find_notify_services(hass, alice) == ["mobile_app_alice"]


async def test_linked_phone_without_push_falls_back_to_the_name(hass, phones) -> None:
    linked = phones("pixel_9", push=False)
    phones("alice_iphone")
    assert find_notify_services(hass, person(hass, "alice", linked)) == ["mobile_app_alice_iphone"]


async def test_linked_phone_found_by_device_name_without_mobile_app_internals(hass, phones) -> None:
    linked = phones("pixel_9")
    del hass.data["mobile_app"]
    assert find_notify_services(hass, person(hass, "alice", linked)) == ["mobile_app_pixel_9"]


async def test_partial_name_matches_whole_words_only(hass, phones) -> None:
    phones("joanna")
    ann = person(hass, "ann")
    assert find_notify_services(hass, ann) == []
    phones("iphone_ann")
    assert find_notify_services(hass, ann) == ["mobile_app_iphone_ann"]


async def test_ambiguous_partial_name_is_refused(hass, phones) -> None:
    phones("alice_iphone")
    phones("alice_ipad")
    assert find_notify_services(hass, person(hass, "alice")) == []


async def test_phone_linked_to_someone_else_is_never_guessed(hass, phones) -> None:
    person(hass, "bob", phones("alice"), phones("old_alice_phone"))
    assert find_notify_services(hass, person(hass, "alice")) == []


async def test_only_phone_services_are_considered(hass) -> None:
    hass.services.async_register("notify", "alice_email", lambda call: None)
    assert find_notify_services(hass, person(hass, "alice")) == []


async def test_unknown_person_is_still_matched_by_name(hass, phones) -> None:
    phones("alice")
    assert find_notify_services(hass, "person.alice") == ["mobile_app_alice"]
