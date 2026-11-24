"""Durable stage rows stay private and mutable only by the active conversion unit."""
import threading

import pytest

from memory_os.door_store import DoorStore


def test_fresh_unit_can_reuse_only_its_epoch(tmp_path):
    store = DoorStore(tmp_path)
    try:
        _, item_id, _, _ = store.receive("/source", "1"*64, "media")
        item = store.item(item_id)
        lock = threading.Condition()
        store.started(item, "old")
        old = store.fenced_checkpoints(item, "old", lock)
        record = {"core": 0, "segments": [], "recipe": "test"}
        old.commit(record)
        assert not any("segments" in event for event in store.changes(0,100,item_id)["items"])
        assert store.item(item_id)["note"] is None
        store.close()
        store = DoorStore(tmp_path)
        store.started(item, "new")
        new = store.fenced_checkpoints(item, "new", lock)
        assert new.load() == [record]
        with pytest.raises(RuntimeError, match="obsolete"):
            store.fenced_checkpoints(item,"old",lock).invalidate()
        with pytest.raises(RuntimeError, match="obsolete"):
            store.finish(item,"old","failed","no_speech",None,None,7)
        assert new.load() == [record]
        store.finish(item,"new","failed","no_speech",None,None,7)
        assert store.db.execute("SELECT count(*) FROM speech_checkpoints").fetchone()[0] == 0
        store.restart(item_id)
        with pytest.raises(RuntimeError, match="obsolete"):
            new.commit(record)
    finally:
        store.close()
