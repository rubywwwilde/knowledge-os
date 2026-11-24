"""Media submissions qualify independently of a historical digest snapshot."""

from hashlib import sha256
from uuid import uuid7

import pytest

from memory_os import door_steps
from memory_os.door import DoorError, DoorHooks
from test_door import Hold, make_source, running
from test_door_http import call, running as running_http


def submit(door, source, digest):
    return door.submit(str(source), 120, "submit", format="media", expected_sha256=digest)


def poll(door, digest, submission, wait=5):
    return door.get(digest, wait, "poll", submission_id=submission)


def test_distinct_fifo_receipts_promote_verified_unknown(tmp_path, monkeypatch):
    instance = tmp_path / "instance"
    instance.mkdir()
    source, digest = make_source(tmp_path, "fictional.ogg", b"OggSfictional dummy bytes")
    hold = Hold()
    from memory_os.door import Door

    old_hash = Door._hash
    calls = []

    def hash_count(self, path, operation, phase, **arguments):
        calls.append((phase, arguments.get("media_deadline") is not None))
        return old_hash(self, path, operation, phase, **arguments)

    monkeypatch.setattr(Door, "_hash", hash_count)
    convert = door_steps.convert

    def convert_without_recognition(item, roles, trace, **kwargs):
        if item["kind"] == "media":
            return door_steps.StepResult("failed", "no_speech")
        return convert(item, roles, trace)

    monkeypatch.setattr(door_steps, "convert", convert_without_recognition)
    with running(instance, DoorHooks(pre_take=hold)) as door:
        legacy = door.submit(str(source), 0, "legacy")
        assert legacy["submission"] == {"sha256": digest, "outcome": "queued"}
        assert hold.entered.wait(5)
        queued = submit(door, source, digest)
        ticket = queued["submission"]["id"]
        assert submit(door, source, digest) == queued
        assert poll(door, digest, ticket, 0) == queued
        assert queued["item_id"] is None and queued["note"] is None
        assert calls == [("submit", False)]
        hold.released.set()
        outcome = poll(door, digest, ticket)
        receipt = outcome["submission"]["receipt"]
        assert outcome["final"] and outcome["reason"] == "no_speech"
        assert outcome["submission"]["outcome"] == "seen_again"
        assert receipt == {"item_id": outcome["item_id"], "kind": "media",
                           "epoch": outcome["epoch"], "event": outcome["epoch"] + 1}
        assert receipt["epoch"] > 0
        events = door.changes(0, 200, digest, "feed")["items"]
        assert events[0]["change"] == "received"
        assert next(row for row in events if row["seq"] == receipt["event"])["change"] == "submitted_again"
        assert calls == [("submit", False), ("take", False), ("take", True)]
        unhinted = door.submit(str(source), 5, "legacy_after")
        assert unhinted["kind"] == "media" and unhinted["epoch"] == receipt["epoch"]
        assert "submission" not in door.get(digest, 0, "digest_only")

    with running(instance) as door:
        with pytest.raises(DoorError, match="submission_not_found") as unavailable:
            poll(door, digest, ticket)
        assert unavailable.value.status == 404
        resent = submit(door, source, digest)
        resumed = poll(door, digest, resent["submission"]["id"])
        assert resumed["epoch"] == receipt["epoch"] and resumed["reason"] == "no_speech"
        assert resumed["submission"]["receipt"]["event"] > receipt["event"]


def test_hinted_pdf_reuses_durable_note_and_refusal_shadows_only_the_receipt(tmp_path):
    instance = tmp_path / "instance"
    instance.mkdir()
    source, digest = make_source(tmp_path, "fictional.MP4")
    replacement = tmp_path / "changed.MP4"
    replacement.write_bytes(source.read_bytes())
    with running(instance) as door:
        pdf_ticket = submit(door, source, digest)["submission"]["id"]
        result = poll(door, digest, pdf_ticket)
        assert result["submission"]["receipt"]["kind"] == "pdf"
        assert result["final"] and result["stages"]["convert"]["state"] == "done"
    hold = Hold()
    with running(instance, DoorHooks(pre_take=hold)) as door:
        queued = submit(door, replacement, digest)
        ticket = queued["submission"]["id"]
        assert hold.entered.wait(5)
        assert poll(door, digest, ticket, 0)["item_id"] is None
        assert door.get(digest, 0, "historical")["note"] == result["note"]
        replacement.write_bytes(b"new bytes")
        hold.released.set()
        with pytest.raises(DoorError, match="changed_since_submitted") as refusal:
            poll(door, digest, ticket)
        assert refusal.value.status == 409
        assert door.get(digest, 0, "historical")["note"] == result["note"]
        with pytest.raises(DoorError, match="submission_not_found") as unknown:
            poll(door, digest, str(uuid7()))
        assert unknown.value.status == 404


def test_media_admission_reports_size_and_timeout(tmp_path, monkeypatch):
    instance = tmp_path / "instance"
    instance.mkdir()
    source, digest = make_source(tmp_path)
    from memory_os import door as module
    from memory_os import door_source

    with running(instance) as door:
        monkeypatch.setattr(door_source, "MAX_MEDIA_BYTES", 1)
        with pytest.raises(DoorError, match="media_limit") as large:
            submit(door, source, digest)
        assert large.value.status == 422
        monkeypatch.setattr(door_source, "MAX_MEDIA_BYTES", 2 * 1024**3)
        monkeypatch.setattr(module, "TAKE_MEDIA_SECONDS", 0)
        queued = submit(door, source, digest)
        with pytest.raises(DoorError, match="media_timeout") as elapsed:
            poll(door, digest, queued["submission"]["id"])
        assert elapsed.value.status == 422
        assert door.changes(0, 200, None, "feed")["items"] == []


def test_media_receipt_http_wire(tmp_path):
    import json

    instance = tmp_path / "instance"
    instance.mkdir()
    source, digest = make_source(tmp_path, "fictional.ogg")
    with running_http(instance) as (port, _):
        payload = json.dumps({"path": str(source), "format": "media", "expected_sha256": digest})
        status, queued = call(port, "POST", "/v1/notes", body=payload, Content_Type="application/json")
        assert status == 200 and queued["item_id"] is None
        assert queued["submission"]["outcome"] == "queued"
        ticket = queued["submission"]["id"]
        status, final = call(port, "GET", f"/v1/notes/{digest}?submission_id={ticket}&wait_seconds=2")
        assert status == 200 and final["final"]
        assert final["submission"]["receipt"]["kind"] == "pdf"
        assert final["sha256"] == digest
        status, unknown = call(port, "GET", f"/v1/notes/{sha256(b'unknown').hexdigest()}?submission_id={ticket}")
        assert status == 404 and unknown["errors"][0]["code"] == "submission_not_found"


def test_stalled_media_read_expires_and_leaves_worker_available(tmp_path, monkeypatch):
    from time import monotonic
    from memory_os import door as module
    from memory_os import door_source

    instance = tmp_path / "instance"
    instance.mkdir()
    source, digest = make_source(tmp_path)
    child = door_source.Popen
    children = []

    def record_child(*args, **kwargs):
        process = child(*args, **kwargs)
        children.append(process)
        return process

    monkeypatch.setattr(door_source, "Popen", record_child)
    monkeypatch.setattr(door_source, "_MEDIA_HASH_PROGRAM", "import time; time.sleep(30)")
    monkeypatch.setattr(module, "TAKE_MEDIA_SECONDS", 0.3)
    with running(instance) as door:
        started = monotonic()
        queued = submit(door, source, digest)
        with pytest.raises(DoorError, match="media_timeout") as timeout:
            poll(door, digest, queued["submission"]["id"], 2)
        assert timeout.value.status == 422
        assert monotonic() - started < 2
        assert len(children) == 1 and children[0].wait(timeout=1) != 0
        assert door.submit(str(source), 5, "document")["final"]
