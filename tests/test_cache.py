"""Tests for Shelter Finder cache module."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from custom_components.shelter_finder.cache import ShelterCache


@pytest.fixture
def cache_dir(tmp_path: Path) -> Path:
    return tmp_path

@pytest.fixture
def cache(cache_dir: Path) -> ShelterCache:
    return ShelterCache(cache_dir, ttl_hours=1)


def test_save_and_load(cache: ShelterCache) -> None:
    shelters = [
        {"id": "1", "name": "Abri A", "latitude": 48.85, "longitude": 2.35, "shelter_type": "bunker"},
        {"id": "2", "name": "Abri B", "latitude": 48.86, "longitude": 2.36, "shelter_type": "subway"},
    ]
    cache.save(shelters)
    loaded = cache.load()
    assert loaded == shelters

def test_load_empty_cache(cache: ShelterCache) -> None:
    assert cache.load() == []

def test_cache_expired(cache_dir: Path) -> None:
    cache = ShelterCache(cache_dir, ttl_hours=0)
    shelters = [{"id": "1", "name": "Test", "latitude": 0, "longitude": 0, "shelter_type": "shelter"}]
    cache.save(shelters)
    cache_file = cache_dir / "shelter_finder_cache.json"
    old_time = time.time() - 7200
    import os
    os.utime(cache_file, (old_time, old_time))
    assert cache.load() == []

def test_cache_not_expired(cache: ShelterCache) -> None:
    shelters = [{"id": "1", "name": "Test", "latitude": 0, "longitude": 0, "shelter_type": "shelter"}]
    cache.save(shelters)
    loaded = cache.load()
    assert loaded == shelters

def test_is_valid_method(cache: ShelterCache) -> None:
    assert cache.is_valid() is False
    cache.save([{"id": "1", "name": "Test", "latitude": 0, "longitude": 0, "shelter_type": "shelter"}])
    assert cache.is_valid() is True

def test_corrupted_cache_returns_empty(cache: ShelterCache, cache_dir: Path) -> None:
    cache_file = cache_dir / "shelter_finder_cache.json"
    cache_file.write_text("not valid json{{{")
    assert cache.load() == []

def test_save_pois_and_load(cache: ShelterCache) -> None:
    pois = [{"id": "poi1", "name": "Cave maison", "latitude": 48.85, "longitude": 2.35, "shelter_type": "bunker"}]
    cache.save_pois(pois)
    loaded = cache.load_pois()
    assert loaded == pois

def test_load_pois_empty(cache: ShelterCache) -> None:
    assert cache.load_pois() == []

def test_load_stale(cache_dir: Path) -> None:
    cache = ShelterCache(cache_dir, ttl_hours=0)
    shelters = [{"id": "1", "name": "Stale", "latitude": 0, "longitude": 0, "shelter_type": "shelter"}]
    cache.save(shelters)
    cache_file = cache_dir / "shelter_finder_cache.json"
    old_time = time.time() - 7200
    import os
    os.utime(cache_file, (old_time, old_time))
    # load() should return empty (expired)
    assert cache.load() == []
    # load_stale() should return data regardless of TTL
    assert cache.load_stale() == shelters


# --- v0.7.0: versioned file -------------------------------------------------

OLD_LIST = [
    {"name": "Gare", "shelter_type": "subway"},
    {"name": "Abribus", "shelter_type": "shelter"},
    {"name": "Fort en ruine", "shelter_type": "bunker"},
    {"name": "École", "shelter_type": "school"},
]


def test_saved_file_has_a_version(cache: ShelterCache, cache_dir: Path) -> None:
    cache.save(OLD_LIST)
    content = (cache_dir / "shelter_finder_cache.json").read_text(encoding="utf-8")
    assert json.loads(content) == {"version": 2, "shelters": OLD_LIST, "persons": []}


def test_old_file_is_outdated_and_loses_what_cannot_be_checked(
    cache: ShelterCache, cache_dir: Path,
) -> None:
    (cache_dir / "shelter_finder_cache.json").write_text(json.dumps(OLD_LIST), encoding="utf-8")
    assert cache.is_valid() is False
    assert cache.load() == []
    assert cache.load_stale() == [OLD_LIST[3]]


def test_an_unnamed_place_of_an_old_file_gets_a_french_name(
    cache: ShelterCache, cache_dir: Path,
) -> None:
    old = [
        {"name": "school", "shelter_type": "school"}, {"name": "school", "shelter_type": "police"},
        {"shelter_type": "civic"}, {"name": "castle", "shelter_type": "castle"},
    ]
    (cache_dir / "shelter_finder_cache.json").write_text(json.dumps(old), encoding="utf-8")
    assert cache.load_stale() == [{"name": "École", "shelter_type": "school"}, *old[1:]]


@pytest.mark.parametrize(("old", "expected"), [(OLD_LIST[:3], None), ([], [])])
def test_old_file_with_nothing_left_is_no_list(
    cache: ShelterCache, cache_dir: Path, old, expected,
) -> None:
    (cache_dir / "shelter_finder_cache.json").write_text(json.dumps(old), encoding="utf-8")
    assert cache.load_stale() == expected
    assert cache.load() == []


@pytest.mark.parametrize("content", [
    "{", "3", '{"shelters": []}', '{"version": 3, "shelters": []}', '{"version": 2}',
])
def test_unreadable_or_unknown_content_is_no_list(
    cache: ShelterCache, cache_dir: Path, content: str,
) -> None:
    (cache_dir / "shelter_finder_cache.json").write_text(content, encoding="utf-8")
    assert cache.load() == []
    assert cache.load_stale() is None


# --- people covered by the list ---------------------------------------------

def test_the_people_covered_are_saved_with_the_list(cache: ShelterCache) -> None:
    assert cache.load_covered() == set()
    cache.save(OLD_LIST, {"person.bob", "person.alice"})
    assert cache.load_covered() == {"person.alice", "person.bob"}
    assert cache.load() == OLD_LIST


@pytest.mark.parametrize("persons", [
    "", ', "persons": null', ', "persons": "person.alice"', ', "persons": {"person.alice": 1}',
    ', "persons": ["person.alice", 3]', ', "persons": [["person.alice"]]',
])
def test_a_file_without_usable_people_covers_nobody_but_is_used(
    cache: ShelterCache, cache_dir: Path, persons: str,
) -> None:
    (cache_dir / "shelter_finder_cache.json").write_text(
        f'{{"version": 2, "shelters": [{{"name": "A"}}]{persons}}}', encoding="utf-8")
    assert cache.load_covered() == set()
    assert cache.is_valid() is True
    assert cache.load_stale() == [{"name": "A"}]


@pytest.mark.parametrize("content", ["{", "[]", '{"version": 3, "persons": ["person.alice"]}'])
def test_an_unusable_file_covers_nobody(cache: ShelterCache, cache_dir: Path, content) -> None:
    (cache_dir / "shelter_finder_cache.json").write_text(content, encoding="utf-8")
    assert cache.load_covered() == set()
