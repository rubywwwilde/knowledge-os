"""Operational evidence stays separate from the worker's data and decisions."""

import json
from types import SimpleNamespace
from uuid import uuid7

from memory_os.door import Door, Submission
from memory_os.door_health import summary
from memory_os.door_store import DoorStore, MAX_ATTEMPTS
from test_door_http import call, running


def test_closed_loopback_summary(tmp_path):
    with running(tmp_path) as (port, _):
        assert call(port, "GET", "/v1/health", Authorization="Bearer refused")[0] == 401
        assert call(port, "GET", "/v1/health?workspace=other")[0] == 400
        status, result = call(port, "GET", "/v1/health")
        assert status == 200
        assert result["activity"] == "idle" and result["groups"] == [] and result["latestError"] is None


def test_unreleased_starts_holds_and_errors(tmp_path):
    door = Door(tmp_path)
    door.store = store = DoorStore(tmp_path)
    try:
        marker = "private-marker"
        door.queue.append(Submission(marker, "1" * 64, marker))
        ids = [store.receive(marker, str(n) * 64, "media" if n == 1 else "text")[1] for n in range(2, 6)]
        for count, item in enumerate(ids):
            for _ in range(count):
                store.started(store.item(item), str(uuid7()))
        _, media, _, _ = store.receive(marker, "6" * 64, "media")
        door._held_epochs[media] = 0
        door.roles = SimpleNamespace(effective=SimpleNamespace(text_only=True))
        door.worker_state = {"item": ids[2], "state": "working", "step": "convert"}
        unit = str(uuid7())
        row = store.item(ids[0])
        store.started(row, unit)
        store.finish(row, unit, "failed", marker, None, None, 50)
        before = store.db.total_changes
        result = summary(door)
        assert store.db.total_changes == before and door._held_epochs == {media: 0}
        assert marker not in json.dumps(result) and media not in json.dumps(result)
        assert result["latestError"]["reason"] == "step_failed"
        rows = {r["reason"]: r for r in result["groups"]}
        assert rows["attempts_exhausted"]["attempts"] == MAX_ATTEMPTS
        assert rows["retry"]["attempts"] == 1 and rows["retry"]["oldestWaitMs"] >= 0
        assert rows["working"]["attempts"] == 2 and rows["working"]["oldestWaitMs"] is None
        assert rows["speech_disabled"]["state"] == "held"
    finally:
        store.close()
