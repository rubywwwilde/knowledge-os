"""SPEC-022: the five formats reach the Door by hint, and a file no converter reads becomes a skipped item."""

import hashlib
import logging
import os
import re
from pathlib import Path
from threading import Event
from uuid import uuid4

import pytest

import docx_fixtures
import pptx_fixtures
import sheet_fixtures
from memory_os import routes
from memory_os.door import Door, DoorError, DoorHooks
from memory_os.model_roles import ModelRoles, Role
from test_door import make_source, running
from test_door_http import call, running as serving

SAMPLES = Path(__file__).parent / "fixtures" / "trace_samples"
PLAIN = b"PK\x03\x04 these bytes are nobody's document"


def digest_of(data):
    return hashlib.sha256(data).hexdigest()


def place(root, name, data):
    path = root / name
    path.write_bytes(data)
    return path, digest_of(data)


def docx_bytes(root):
    path = root / "scratch.docx"
    docx_fixtures.structure(path)
    return path.read_bytes()


def settle(door, digest, seconds=60):
    reply = door.get(digest, seconds, "settle")
    assert reply["final"], reply
    return reply


def blocks(caplog, block):
    return [record.getMessage() for record in caplog.records if f"][{block}]" in record.getMessage()]


def test_the_registry_names_the_kinds_with_the_reason_of_their_description():
    assert set(routes.FORMATS) == {"image", "docx", "pptx", "xlsx", "csv", "html", "epub"}
    assert {routes.FORMATS[kind] for kind in ("image", "docx", "html", "epub")} == {None}
    assert {routes.FORMATS[kind] for kind in ("pptx", "xlsx", "csv")} == {"description_not_built"}
    assert routes.HINTS == {"text", "media", *routes.FORMATS}
    assert routes.PROMOTABLE == {"text", "pdf", "media", *routes.FORMATS}


@pytest.mark.parametrize(("kind", "data", "outcome", "reason"), [
    ("image", b"", "unsupported", "empty_source"),
    ("image", b"not a picture at all", "unsupported", "picture_unsupported"),
    ("docx", b"", "unsupported", "empty_source"),
    ("docx", pptx_fixtures.plain_zip(), "unsupported", "not_docx"),
    ("pptx", docx_fixtures.package("<w:p/>"), "unsupported", "pptx_not_presentation"),
    ("pptx", pptx_fixtures.cut_slide_deck(), "failed", "pptx_malformed"),
    ("pptx", b"", "unsupported", "empty_source"),
    ("xlsx", sheet_fixtures.cfb(False), "unsupported", "xlsx_legacy_binary"),
    ("xlsx", sheet_fixtures.docx_bytes(), "unsupported", "xlsx_not_workbook"),
    ("csv", b"\xff\xfe\x00\x00" + "a;b\n".encode("utf-32-le"), "unsupported", "csv_encoding_unsupported"),
])
def test_a_refusal_of_a_converter_is_unsupported_where_its_kind_says_so_and_failed_otherwise(
        tmp_path, kind, data, outcome, reason):
    path, digest = place(tmp_path, "blob", data)
    result = routes.convert_format(kind, str(path), digest, ModelRoles())
    assert (result["outcome"], result["reason"], result["markdown"], result["model"]) == (outcome, reason, None, None)
    assert re.fullmatch(r"[0-9a-f]{32}", result["operation_id"])


def test_a_source_that_is_not_a_regular_file_at_open_is_failed_as_source_changed(tmp_path):
    target, digest = place(tmp_path, "target", PLAIN)
    link = tmp_path / "link"
    link.symlink_to(target)
    for kind in routes.FORMATS.keys() - {"html", "epub"}:
        result = routes.convert_format(kind, str(link), digest, ModelRoles())
        assert (result["outcome"], result["reason"]) == ("failed", "source_changed"), kind


@pytest.mark.parametrize("kind", ["html", "epub"])
def test_local_document_names_do_not_fall_into_the_csv_adapter(kind):
    with pytest.raises(ValueError, match="no format adapter"):
        routes.convert_format(kind, "/fake/blob", "0" * 64, ModelRoles())


def test_a_converted_docx_has_a_note_and_no_model_without_pictures_read(tmp_path):
    data = docx_bytes(tmp_path)
    path, digest = place(tmp_path, "blob", data)
    result = routes.convert_format("docx", str(path), digest, ModelRoles())
    assert result["outcome"] == "done" and result["reason"] is None and result["model"] is None
    assert result["markdown"].startswith("---\nkind: docx\n") or "kind: docx" in result["markdown"][:200]
    assert result["provenance"] is not None


def test_an_unhinted_file_no_converter_reads_ends_skipped_with_no_read_and_is_final(tmp_path, caplog):
    caplog.set_level(logging.INFO)
    instance = tmp_path / "instance"
    instance.mkdir()
    path, digest = place(tmp_path, "notes.zip", PLAIN)
    with running(instance) as door:
        reply = door.submit(str(path), 30, "submit")
        assert reply["final"] is True and reply["kind"] == "unknown" and reply["epoch"] == 0
        assert (reply["state"], reply["stage"], reply["reason"], reply["review"], reply["note"]) == (
            "done", "convert", "unsupported_source", [], None)
        assert reply["stages"]["convert"]["state"] == "skipped"
        assert reply["stages"]["convert"]["reason"] == "unsupported_source"
        assert reply["stages"]["describe"] == {"state": "skipped", "reason": "not_converted"}
        feed = [(e["change"], e.get("outcome"), e.get("reason")) for e in door.changes(0, 200, digest, "feed")["items"]]
        assert [change for change, *_ in feed] == ["received", "step_started", "skipped", "step_finished"]
        assert feed[2][2] == "unsupported_source" and feed[3][1] == "skipped"
        # Reprocessing it ends the same way, in a new epoch.
        again = door.again(digest, 30, "again")
        assert again["final"] is True and again["epoch"] > 0
        assert again["stages"]["convert"]["reason"] == "unsupported_source"
    assert blocks(caplog, "CONVERSION_SKIPPED") and not blocks(caplog, "READER_RETURNED")
    assert all("reader_operation" not in message for message in blocks(caplog, "RESULT_COMMITTED"))
    assert any("outcome=skipped" in message and "reason=unsupported_source" in message for message in blocks(caplog, "RESULT_COMMITTED"))


@pytest.mark.parametrize("hint", [None, *sorted(routes.FORMATS)])
def test_a_non_media_source_over_two_gibibytes_is_refused_before_it_is_read(tmp_path, caplog, hint):
    caplog.set_level(logging.DEBUG)
    instance = tmp_path / "instance"
    instance.mkdir()
    path = tmp_path / "huge.bin"
    with path.open("wb") as handle:
        handle.truncate(2 * 1024**3 + 1)
    with running(instance) as door:
        arguments = {} if hint is None else {"format": hint, "expected_sha256": "0" * 64}
        with pytest.raises(DoorError) as error:
            door.submit(str(path), 0, "submit", **arguments)
        assert (error.value.status, error.value.code) == (422, "source_limit")
        assert door.changes(0, 200, None, "feed")["items"] == []
    assert not blocks(caplog, "SOURCE_READ") and not blocks(caplog, "SOURCE_OPENED")
    assert blocks(caplog, "SOURCE_REFUSED")


def test_the_hint_decides_the_kind_of_the_bytes_and_a_pdf_signature_outranks_it(tmp_path):
    instance = tmp_path / "instance"
    instance.mkdir()
    named, named_digest = place(tmp_path, "a.csv", b"a;b\n1;2\n")
    pdf, pdf_digest = make_source(tmp_path, "scan.csv")
    with running(instance) as door:
        reply = door.submit(str(named), 30, "csv", format="csv", expected_sha256=named_digest)
        assert reply["kind"] == "csv" and reply["final"] and reply["stages"]["convert"]["state"] == "done"
        # A description follows every done conversion (SPEC-031); with no text role it ends at once, skipped.
        describe = reply["stages"]["describe"]
        assert (describe["state"], describe["reason"]) == ("skipped", "model_not_configured")
        reply = door.submit(str(pdf), 30, "pdf", format="csv", expected_sha256=pdf_digest)
        assert reply["kind"] == "pdf" and reply["stages"]["convert"]["state"] == "done"


def test_a_hinted_submission_promotes_an_item_that_was_unsupported_and_keeps_its_history(tmp_path, caplog):
    caplog.set_level(logging.INFO)
    instance = tmp_path / "instance"
    instance.mkdir()
    data = docx_bytes(tmp_path)
    path, digest = place(tmp_path, "report.bak", data)
    with running(instance) as door:
        first = door.submit(str(path), 60, "plain")
        assert first["kind"] == "unknown" and first["final"] and first["epoch"] == 0
        old = door.changes(0, 200, digest, "feed")["items"]
        second = door.submit(str(path), 60, "named", format="docx", expected_sha256=digest)
        reply = settle(door, digest)
        assert reply["item_id"] == first["item_id"] and reply["kind"] == "docx" and reply["epoch"] > 0
        assert reply["stages"]["convert"]["state"] == "done" and reply["note"] is not None
        new = door.changes(0, 200, digest, "feed")["items"]
        assert new[:len(old)] == old and [e["change"] for e in new].count("started_again") == 1
        assert [e["change"] for e in new].count("received") == 1
        assert second["submission"]["sha256"] == digest
    assert any("kind=docx" in m and "promoted=True" in m for m in blocks(caplog, "RECEIPT_COMMITTED"))


class Gate:
    def __init__(self):
        self.entered = Event()
        self.open = Event()
        self.open.set()

    def __call__(self, stopping):
        self.entered.set()
        while not stopping.is_set() and not self.open.wait(0.02):
            pass


def test_a_hinted_refusal_is_not_hidden_behind_an_unsupported_item_of_the_same_bytes(tmp_path):
    instance = tmp_path / "instance"
    instance.mkdir()
    path, digest = place(tmp_path, "report.bak", PLAIN)
    gate = Gate()
    with running(instance, DoorHooks(pre_take=gate)) as door:
        assert door.submit(str(path), 30, "plain")["kind"] == "unknown"
        gate.open.clear()
        gate.entered.clear()
        door.submit(str(path), 0, "named", format="docx", expected_sha256=digest)
        assert gate.entered.wait(5)
        path.write_bytes(PLAIN + b"changed after the submission")
        gate.open.set()
        with pytest.raises(DoorError) as error:
            door.get(digest, 10, "read")
        assert (error.value.status, error.value.code) == (409, "changed_since_submitted")


def test_receipted_document_acknowledges_without_reading_and_replays_one_intent(tmp_path, caplog):
    caplog.set_level(logging.INFO)
    instance = tmp_path / "instance"
    instance.mkdir()
    path, digest = place(tmp_path, "blob", PLAIN)
    gate = Gate()
    gate.open.clear()
    ticket = str(uuid4())

    with running(instance, DoorHooks(pre_take=gate)) as door:
        first = door.submit(str(path), 0, "first", expected_sha256=digest, submission_id=ticket)
        assert gate.entered.wait(5)
        assert first["item_id"] is None and first["submission"] == {"id": ticket, "sha256": digest, "outcome": "queued"}
        assert door.submit(str(path), 0, "replay", expected_sha256=digest, submission_id=ticket) == first
        assert not blocks(caplog, "SOURCE_READ") and not door.store.has_item(digest)
        with pytest.raises(DoorError) as error:
            door.submit(str(path), 0, "reuse", format="text", expected_sha256=digest, submission_id=ticket)
        assert (error.value.status, error.value.code) == (400, "usage")

        gate.open.set()
        settled = door.get(digest, 10, "read", submission_id=ticket)
        result = settled["submission"]
        assert settled["final"] and result["outcome"] == "accepted" and result["receipt"]["kind"] == "unknown"
        assert len(blocks(caplog, "SOURCE_READ")) == 1
        assert door.submit(str(path), 0, "replay_ended", expected_sha256=digest, submission_id=ticket) == first
        assert door.get(digest, 0, "read_again", submission_id=ticket)["submission"] == result
        assert len(blocks(caplog, "RECEIPT_COMMITTED")) == 1


def test_receipts_keep_a_refused_submission_and_a_seen_again_txt_distinct(tmp_path, caplog):
    caplog.set_level(logging.INFO)
    instance = tmp_path / "instance"
    instance.mkdir()
    valid, digest = place(tmp_path, "old", PLAIN)
    changed, changed_digest = place(tmp_path, "other", b"bytes with a different digest")
    first, second = str(uuid4()), str(uuid4())

    with running(instance) as door:
        prior = door.submit(str(valid), 10, "legacy")
        assert prior["kind"] == "unknown" and prior["final"]
        door.submit(str(changed), 0, "refused", format="text", expected_sha256=digest, submission_id=first)
        with pytest.raises(DoorError) as error:
            door.get(digest, 10, "first_read", submission_id=first)
        assert (error.value.status, error.value.code) == (409, "changed_since_submitted")
        with pytest.raises(DoorError) as error:
            door.get(digest, 0, "digest_read")
        assert (error.value.status, error.value.code) == (409, "changed_since_submitted")
        assert door.lookup([digest], "status")["rows"][0]["refusal"]["submission_id"] == first
        assert door.get(prior["item_id"], 0, "item_read")["kind"] == "unknown"
        assert not door.store.has_item(changed_digest)

        door.submit(str(valid), 0, "accepted", format="text", expected_sha256=digest, submission_id=second)
        accepted = door.get(digest, 10, "second_read", submission_id=second)
        assert accepted["final"] and accepted["item_id"] == prior["item_id"] and accepted["epoch"] == prior["epoch"]
        assert accepted["submission"]["id"] == second and accepted["submission"]["outcome"] == "seen_again"
        assert accepted["submission"]["receipt"]["kind"] == "unknown"
        assert len(blocks(caplog, "RECEIPT_COMMITTED")) == 2
        with pytest.raises(DoorError) as error:
            door.get(digest, 0, "old_read", submission_id=first)
        assert (error.value.status, error.value.code) == (409, "changed_since_submitted")
        assert door.get(digest, 0, "general_read")["kind"] == "unknown"


def test_repaired_docx_promotes_the_same_item_after_a_scoped_refusal(tmp_path):
    instance = tmp_path / "instance"
    instance.mkdir()
    data = docx_bytes(tmp_path)
    path, digest = place(tmp_path, "blob", data)
    first, repaired = str(uuid4()), str(uuid4())
    with running(instance) as door:
        old = door.submit(str(path), 10, "legacy")
        path.write_bytes(b"this blob no longer matches")
        door.submit(str(path), 0, "bad", format="docx", expected_sha256=digest, submission_id=first)
        with pytest.raises(DoorError) as error:
            door.get(digest, 10, "receipt", submission_id=first)
        assert error.value.code == "changed_since_submitted"
        assert door.get(old["item_id"], 0, "old_item")["kind"] == "unknown"

        path.write_bytes(data)
        door.submit(str(path), 0, "repaired", format="docx", expected_sha256=digest, submission_id=repaired)
        result = door.get(digest, 10, "receipt", submission_id=repaired)
        assert result["final"] and result["item_id"] == old["item_id"] and result["epoch"] > old["epoch"]
        assert result["kind"] == "docx" and result["note"] is not None
        assert result["submission"]["outcome"] == "seen_again"


def test_the_http_door_accepts_every_hint_and_refuses_another(tmp_path):
    instance = tmp_path / "instance"
    instance.mkdir()
    path, digest = place(tmp_path, "t.csv", b"a;b\n1;2\n")
    with serving(instance) as (port, _):
        status, result = call(port, "POST", "/v1/notes", body=f'{{"path":"{path}","format":"rtf","expected_sha256":"{digest}"}}'.encode(),
                              Content_Type="application/json")
        assert status == 400 and result["errors"][0]["code"] == "usage"
        status, result = call(port, "POST", "/v1/notes", body=f'{{"path":"{path}","format":"csv","expected_sha256":"{digest}","wait_seconds":30}}'.encode(),
                              Content_Type="application/json")
        assert status == 200 and result["kind"] == "csv"


def test_the_four_events_of_a_format_carry_the_keys_of_their_sample(tmp_path, caplog):
    caplog.set_level(logging.INFO)
    instance = tmp_path / "instance"
    instance.mkdir()
    path, digest = place(tmp_path, "a.csv", b"Name,Count\nBeacon,3\n")
    plain, plain_digest = place(tmp_path, "b.zip", PLAIN)
    roles = ModelRoles(text_role=Role("fictional.text", "http://127.0.0.1:9", ""))
    with running(instance) as door:
        door.roles = roles
        settle(door, door.submit(str(path), 60, "csv", format="csv", expected_sha256=digest)["sha256"])
        settle(door, door.submit(str(plain), 60, "zip")["sha256"])
    sample = {}
    for line in (SAMPLES / "door_formats.txt").read_text().splitlines():
        match = re.match(r"\S+ \S+ \[IMP:\d+\]\[[a-z_]+\]\[([A-Z_]+)\] (.*)", line)
        sample[match.group(1)] = [fact.split("=")[0] for fact in match.group(2).split()]
    assert set(sample) == {"ROUTE_SELECTED", "READER_RETURNED", "CONVERSION_SKIPPED", "DESCRIPTION_SKIPPED"}
    for block, keys in sample.items():
        emitted = [message for message in blocks(caplog, block)]
        assert emitted, block
        seen = [[fact.split("=")[0] for fact in message.split("] ", 1)[1].split()] for message in emitted]
        assert keys in seen, (block, seen)
    description = " ".join(blocks(caplog, "DESCRIPTION_SKIPPED"))
    assert "reason=description_not_built" in description
