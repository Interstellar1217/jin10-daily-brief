from __future__ import annotations

import json

import pytest

from brief.render import StateError, StateStore


def test_state_store_tracks_hashes_per_key(tmp_path):
    store = StateStore(tmp_path / "nested" / "sent.json")
    assert not store.seen("2026-12-25:morning", "消息")
    store.mark("2026-12-25:morning", "消息")
    assert store.seen("2026-12-25:morning", "消息")
    assert not store.seen("2026-12-25:morning", "另一条")
    assert not store.seen("2026-12-25:evening", "消息")
    assert store.path.exists()
    assert not store.path.with_name("sent.json.tmp").exists()


def test_state_store_does_not_duplicate_hashes(tmp_path):
    store = StateStore(tmp_path / "sent.json")
    store.mark("key", "消息")
    store.mark("key", "消息")
    payload = json.loads(store.path.read_text(encoding="utf-8"))
    assert payload["sent"]["key"] == [StateStore.digest("消息")]


def test_state_store_raises_on_corrupt_file(tmp_path):
    path = tmp_path / "sent.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(StateError):
        StateStore(path)._load()


def test_state_store_raises_on_bad_structure(tmp_path):
    path = tmp_path / "sent.json"
    path.write_text(json.dumps({"sent": []}), encoding="utf-8")
    with pytest.raises(StateError):
        StateStore(path)._load()
