"""SPEC-324, Amendment 1, C3: the worker's health answer, as this module really produces it, is kept as a fixture that the server's
contract test (`apps/server/src/HealthContract.test.ts`) passes through its strict decoder. This test writes it when `WRITE_FIXTURES=1`
and otherwise checks that the module still produces the same shape, so that a drift fails on one side or the other."""

import json
import os
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid7

from memory_os import dependencies, later_reading
from memory_os import door as door_module
from memory_os.converters import docling_route
from memory_os.door import Door, Submission
from memory_os.door_health import summary
from memory_os.door_store import DoorStore

FIXTURE = Path(__file__).parent / "fixtures" / "worker_health.json"


def shape(value):
    if isinstance(value, dict):
        return {key: shape(item) for key, item in sorted(value.items())}
    if isinstance(value, list):
        return sorted({json.dumps(shape(item), sort_keys=True) for item in value})
    return "null" if value is None else type(value).__name__


def produced(tmp_path, monkeypatch):
    monkeypatch.setenv("MEMORY_OS_DSH_PROFILE", "synthetic")
    door = Door(tmp_path)
    door.store = store = DoorStore(tmp_path)
    try:
        marker = "invented-marker"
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
        # a description that ended skipped with the check that ended it
        _, kept, _, _ = store.receive(marker, "7" * 64, "text")
        item = store.item(kept)
        store.finish(item, "u7", "done", None, "text", {"sha256": "n" * 64, "markdown": "# x\n"}, 1, describe_due=True,
                     provenance={"note_sha256": "n" * 64, "epoch": item["epoch"]})
        store.finish_description(store.item(kept), "d7", "skipped", "model_not_configured", None, None, 1, check="image_missing")
        # SPEC-327: two files whose pictures an outage of the page model left, one that still waits to be described and one that is described
        lost = [{"job": "read_pages", "reason": "model_unreachable", "units": 2}]
        for digest, described in (("8", False), ("9", True)):
            _, kept, _, _ = store.receive(marker, digest * 64, "docx")
            item = store.item(kept)
            store.finish(item, "u8", "done", None, "docling", {"sha256": "n" * 64, "markdown": "# x\n"}, 1, describe_due=True,
                         provenance={"note_sha256": "n" * 64, "epoch": item["epoch"]}, jobs_not_run=lost)
            if described:
                store.finish_description(store.item(kept), "d8", "done", "described", "m-local", None, 1)
        # What a later reading needs is set up: the page model and Docling. Nothing of it is asked here.
        monkeypatch.setitem(docling_route._state, "directory", tmp_path)
        monkeypatch.setenv(docling_route.PYTHON_SETTING, "/invented/python")
        monkeypatch.setenv(docling_route.TOKENIZER_SETTING, "/invented/tokenizer.json")
        door._rows = [dependencies.container_row(True), dependencies.docling_row()]
        door._dep = {row.name: door_module._DependencyState() for row in door._rows}
        door._reading = later_reading.LaterReading(door, dependencies.pages_row("http://127.0.0.1:9/v1"))
        return summary(door)
    finally:
        store.close()


def test_the_worker_health_fixture_and_the_module_agree(tmp_path, monkeypatch):
    result = produced(tmp_path, monkeypatch)
    assert result["latestError"] is not None and any(group["state"] == "skipped" for group in result["groups"])
    assert {("describe", "held", "pages_waiting"), ("convert", "failed", "pages_unread")} <= {
        (group["stage"], group["state"], group["reason"]) for group in result["groups"]}
    if os.environ.get("WRITE_FIXTURES") == "1":
        FIXTURE.write_text(json.dumps(result, indent=1, sort_keys=True) + "\n")
    stored = json.loads(FIXTURE.read_text())
    assert shape(stored) == shape(result)
