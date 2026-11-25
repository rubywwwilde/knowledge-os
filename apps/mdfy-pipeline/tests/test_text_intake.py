"""Exercise typed submission and durable digest identity through the Door."""

import hashlib
import json

import pytest

from memory_os.door import DoorError, DoorHooks
from test_door import Hold, make_source, running
from test_door_http import call, running as running_http


def submit_text(door, path, digest, wait=5):
    return door.submit(str(path), wait, "candidate", format="text", expected_sha256=digest)


def test_http_validates_candidate_pair_and_pdf_takes_precedence(tmp_path):
    instance = tmp_path / "instance"
    instance.mkdir()
    source, digest = make_source(tmp_path)

    with running_http(instance) as (port, _):
        def submit(**fields):
            return call(port, "POST", "/v1/notes",
                        body=json.dumps({"path": str(source), "wait_seconds": 2, **fields}),
                        Content_Type="application/json")

        for fields in ({"format": "text"}, {"expected_sha256": digest}, {"format": None},
                       {"format": None, "expected_sha256": None},
                       {"format": "text", "expected_sha256": digest.upper()},
                       {"format": "text", "expected_sha256": 123}):
            status, reply = submit(**fields)
            assert (status, reply["errors"][0]["code"]) == (400, "usage")
        status, reply = submit(format="text", expected_sha256="0" * 64)
        assert (status, reply["errors"][0]["code"]) == (409, "changed_since_submitted")
        assert call(port, "GET", "/v1/changes")[1]["items"] == []
        status, reply = submit(format="text", expected_sha256=digest)
        assert status == 200 and reply["kind"] == "pdf" and reply["final"]


def test_pending_hinted_aliases_promote_once_and_keep_original_history(tmp_path):
    instance = tmp_path / "instance"
    instance.mkdir()
    raw = b"Fictional ordinary text.\r\n"
    original, digest = make_source(tmp_path, "original.txt", raw)
    alias, _ = make_source(tmp_path, "extensionless", raw)
    hold = Hold()

    with running(instance, DoorHooks(pre_take=hold)) as door:
        door.submit(str(original), 0, "unhinted")
        assert hold.entered.wait(5)
        submit_text(door, alias, digest, wait=0)
        submit_text(door, original, digest, wait=0)
        assert door.status("status")["queued"] == 3
        hold.released.set()

        reply = door.get(digest, 5, "completed")
        assert reply["final"] and reply["kind"] == "text"
        assert reply["source"] == str(alias)
        assert reply["note"]["markdown"].endswith("\nFictional ordinary text.\n")
        assert reply["stages"]["describe"]["reason"] == "model_not_configured"
        events = door.changes(0, 200, digest, "feed")["items"]
        assert [event["change"] for event in events[:4]] == [
            "received", "started_again", "submitted_again", "submitted_again",
        ]
        assert reply["epoch"] == events[1]["seq"]
        assert all(event["item_id"] == reply["item_id"] for event in events)

    with running(instance) as door:
        assert door.get(digest, 0, "committed") == reply
        unhinted = door.submit(str(alias), 5, "unhinted-alias")
        assert unhinted["item_id"] == reply["item_id"]
        assert unhinted["epoch"] == reply["epoch"]
        assert unhinted["kind"] == "text"
        again = door.again(digest, 5, "restart")
        assert again["epoch"] > reply["epoch"]
        assert again["kind"] == "text"
        assert again["note"] == reply["note"]


def test_refused_promotion_keeps_unknown_and_queued_change_leaves_no_receipt(tmp_path):
    instance = tmp_path / "instance"
    instance.mkdir()
    binary, digest = make_source(tmp_path, "binary", b"GIF89a")
    with running(instance) as door:
        unknown = door.submit(str(binary), 5, "legacy")
        assert unknown["kind"] == "unknown" and unknown["final"]
        rejected = submit_text(door, binary, digest)
        assert rejected["kind"] == "unknown"
        assert (rejected["item_id"], rejected["epoch"]) == (unknown["item_id"], unknown["epoch"])

    source, old_digest = make_source(tmp_path, "changed", b"Fictional original text")
    replacement = b"Fictional replacement text"
    hold = Hold()
    with running(instance, DoorHooks(pre_take=hold)) as door:
        queued = submit_text(door, source, old_digest, wait=0)
        assert queued["submission"]["outcome"] == "queued"
        assert hold.entered.wait(5)
        source.write_bytes(replacement)
        hold.released.set()
        with pytest.raises(DoorError, match="changed_since_submitted") as refusal:
            door.get(old_digest, 5, "take-refusal")
        assert refusal.value.status == 409
        with pytest.raises(DoorError, match="item_not_found"):
            door.get(hashlib.sha256(replacement).hexdigest(), 0, "replacement")


def test_queued_promotion_refusal_is_visible_by_digest_with_existing_receipt(tmp_path):
    instance = tmp_path / "instance"
    instance.mkdir()
    raw = b"Fictional original text"
    source, digest = make_source(tmp_path, "original", raw)
    with running(instance) as door:
        door.submit(str(source), 5, "legacy")
        original = door.get(digest, 0, "existing")
        history = door.changes(0, 200, digest, "original-history")

    hold = Hold()
    with running(instance, DoorHooks(pre_take=hold)) as door:
        queued = submit_text(door, source, digest, wait=0)
        assert queued["kind"] == "unknown" and not queued["final"]
        assert hold.entered.wait(5)
        source.write_bytes(b"Fictional replacement")
        hold.released.set()
        with pytest.raises(DoorError, match="changed_since_submitted") as refusal:
            door.get(digest, 5, "promotion-refused")
        assert refusal.value.status == 409
        assert door.get(original["item_id"], 0, "historical-item") == original
        assert door.changes(0, 200, digest, "unchanged-history") == history

        source.write_bytes(raw)
        promoted = submit_text(door, source, digest)
        assert promoted["item_id"] == original["item_id"]
        assert promoted["kind"] == "text"
        assert promoted["epoch"] > original["epoch"]
        assert door.get(digest, 0, "promoted")["epoch"] == promoted["epoch"]


def test_an_unknown_item_in_an_older_encoding_is_promoted_to_text_and_one_the_rule_cannot_read_is_not(tmp_path):
    """SPEC-023: promotion runs the same conversion, so a text the decoding rule reads is promoted."""
    instance = tmp_path / "instance"
    instance.mkdir()
    french = "Le café est très bon. Voilà, à bientôt, élève.\n".encode("cp1252")
    koi8 = ("Привет, мир. Это длинный русский текст о порте, лодках и тумане над водой. " * 3).encode("koi8_r")
    readable, readable_digest = make_source(tmp_path, "readable", french)
    unreadable, unreadable_digest = make_source(tmp_path, "unreadable", koi8)
    with running(instance) as door:
        for source, digest in ((readable, readable_digest), (unreadable, unreadable_digest)):
            assert door.submit(str(source), 5, "legacy")["kind"] == "unknown"
        promoted = submit_text(door, readable, readable_digest)
        assert promoted["kind"] == "text"
        reply = door.get(readable_digest, 5, "promoted")
        assert reply["kind"] == "text" and reply["note"]["header"]["source_encoding"] == "windows-1252"
        refused = submit_text(door, unreadable, unreadable_digest)
        assert refused["kind"] == "unknown" and refused["final"]
