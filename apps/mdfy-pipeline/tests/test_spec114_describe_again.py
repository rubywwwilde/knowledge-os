"""SPEC-114, the pipeline part: a failed or capped description is run again from the stored base, with no conversion.

AC-1 (the service describes a non-media item again from its stored base), AC-2 (a capped note keeps its base),
AC-3 (the refusals in their order, and a joined request) and AC-4 (the cap test setting). Offline: invented files, a
scripted Docling worker, and a stand-in for `harness_enrich.run` in place of the two models. No container, no model,
no network. The description's checks of the published note are the store's own tests (`test_fragment_metadata.py`)."""

import hashlib
import json
import logging
import sqlite3
from contextlib import closing, contextmanager
from hashlib import sha256
from pathlib import Path
from threading import get_ident
from uuid import uuid7

import pytest

from memory_os import door, door_steps, door_store, harness_enrich, harness_worker
from memory_os.converters import docling_comparison as cmp
from memory_os.converters import docling_office_trial as office
from memory_os.converters import docling_route
from memory_os.door import Door, DoorError, DoorHooks, Fault, parse_fault
from memory_os.door_store import DoorStore
from memory_os.model_roles import ModelRoles
from memory_os.notes import split_note
from memory_os.routes import read_source_text
from test_docling_default import isolated_route  # noqa: F401  (autouse: the route's state is process-wide)
from test_door import Hold
from test_harness_amendment10 import ALL_TEXT, EPOCH, VERSIONS, egress, files, models_text, roles_of, scripted

UNIT = "00000000-0000-7000-8000-0000000000a1"
OTHER = "e" * 64
DESCRIPTION = "\nA fictional description.\n"


@pytest.fixture(autouse=True)
def profile(isolated_route, monkeypatch):  # noqa: F811
    monkeypatch.setenv("MEMORY_OS_DSH_PROFILE", "synthetic")
    # A reversible failure rechecks the container runtime. Use the same offline endpoint as preflight.
    monkeypatch.setattr(harness_worker, "sandbox_rechecked", harness_worker.sandbox_checked)
    # The store's own check of a published description is `test_fragment_metadata.py`'s; here the note is taken as it is.
    monkeypatch.setattr(door_store, "prepare_accepted_harness_description", lambda markdown, content_id, **_: (
        {"sha256": sha256(markdown).hexdigest(), "markdown": markdown.decode(), "header": split_note(markdown.decode())[0]}, None))


class Harness:
    """Stands in for `harness_enrich.run`: it keeps what each call received and answers from a script
    (`fail`, `ok`, `capped`; `ok` once the script is empty). It describes by appending a line to the stored body."""

    def __init__(self, monkeypatch):
        self.calls, self.script, self.bases = [], [], {}
        monkeypatch.setattr(harness_enrich, "run", self)

    def __call__(self, body, spans, header, keys, trace, deadline, cancelled, current, **options):
        self.calls.append({"body": body, "spans": spans, "options": options})
        step = self.script.pop(0) if self.script else "ok"
        if step == "fail":
            raise harness_enrich.HarnessFailure("model_unreachable", "harness_no_description")
        return harness_enrich.Described(self.bases[header["sha256"]] + DESCRIPTION,
                                        "described_capped" if step == "capped" else "described")


@pytest.fixture
def harness(monkeypatch):
    return Harness(monkeypatch)


@pytest.fixture
def no_conversion(monkeypatch):
    """A conversion in a describe-only epoch is a defect: nothing may reach a converter."""
    def refuse(*_args, **_kwargs):
        raise AssertionError("a converter ran")
    monkeypatch.setattr(door_steps, "convert", refuse)


def quiet(*_args, **_facts):
    return None


def seed_text(tmp_path, harness, name="note.txt", data=b"The pilot boat is repaired, and the yard invoice was paid.\n"):
    """A text item as its first conversion leaves it: the base note, its provenance, the description waiting."""
    instance = tmp_path / "instance"
    instance.mkdir(parents=True, exist_ok=True)
    path = tmp_path / name
    path.write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    note = door_steps._note(read_source_text("text", str(path), digest).markdown)
    harness.bases[digest] = note["markdown"]
    return instance, digest, note, store_item(instance, "text", path, digest, note, {"epoch": 0, "note_sha256": note["sha256"]})


def seed_docx(tmp_path, monkeypatch, harness):
    """A DOCX converted by the default Docling route in epoch 0: the base, and the receipt that epoch wrote."""
    instance = tmp_path / "instance"
    instance.mkdir(exist_ok=True)
    folder = instance / docling_route.FOLDER
    folder.mkdir(mode=0o700, exist_ok=True)
    data = files.docx(["First paragraph.", "Second paragraph."])
    path = tmp_path / "source.docx"
    path.write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    items = [{"id": "#/texts/0", "kind": "paragraph", "text": "First paragraph.", "location": {}},
             {"id": "#/texts/1", "kind": "paragraph", "text": "Second paragraph.", "location": {}}]
    scripted(monkeypatch, "docx", items)
    trial = cmp.Trial(folder, Path("/nonexistent/python"), Path("/nonexistent/tokenizer"), office.MODE, default=True)
    markdown, _, provenance = cmp.prepare_office(trial, path, "docx", digest, 0, UNIT, ModelRoles(), quiet)
    note = door_steps._note(markdown)
    harness.bases[digest] = markdown
    return instance, digest, note, store_item(instance, "docx", path, digest, note, provenance | {"reader": cmp.READER},
                                              route="docling")


def seed_pdf(tmp_path, monkeypatch, harness):
    """A one-page text PDF converted by the default Docling route in epoch 0: the base, and the receipt that epoch wrote."""
    from test_harness_amendment10_kinds import measure
    instance = tmp_path / "instance"
    instance.mkdir(exist_ok=True)
    folder = instance / docling_route.FOLDER
    folder.mkdir(mode=0o700, exist_ok=True)
    data = measure.build_pdf(1)
    path = tmp_path / "source.pdf"
    path.write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    items = [{"id": "#/texts/0", "kind": "paragraph", "text": "Lamps on the quay.",
              "location": {"page": 1, "bbox": {"l": 50, "t": 40, "r": 300, "b": 60, "coord_origin": "TOPLEFT"}}}]
    scripted(monkeypatch, "pdf", items)
    trial = cmp.Trial(folder, Path("/nonexistent/python"), Path("/nonexistent/tokenizer"), office.MODE, default=True)
    markdown, _, provenance = cmp.prepare_office(trial, path, "pdf", digest, 0, UNIT, ModelRoles(), quiet)
    note = door_steps._note(markdown)
    harness.bases[digest] = markdown
    return instance, digest, note, store_item(instance, "pdf", path, digest, note, provenance | {"reader": cmp.READER},
                                              route="docling")


def store_item(instance, kind, path, digest, note, provenance, route=None, **conversion):
    with closing(DoorStore(instance)) as store:
        _, item_id, _, _ = store.receive(str(path), digest, kind)
        item = store.item(item_id)
        unit = str(uuid7())
        store.started(item, unit, "convert")
        store.finish(item, unit, "done", None, route, note, 1, describe_due=True, provenance=provenance, **conversion)
    return item_id


def roles(tmp_path, rules=ALL_TEXT):
    folder = tmp_path / "models"
    folder.mkdir(parents=True, exist_ok=True)
    return roles_of(folder, models_text(rules=rules))


@contextmanager
def serving(instance, tmp_path, hooks=None, rules=ALL_TEXT, configured=None):
    service = Door(instance, hooks, roles=configured or roles(tmp_path, rules))
    service.start()
    try:
        yield service
    finally:
        service.close()


def settle(service, digest):
    reply = service.get(digest, 30, "settle")
    assert reply["final"] is True, reply["stages"]
    return reply


def feed(service, after=0):
    return service.changes(after, 1000, None, "feed")["items"]


def lines(caplog, block):
    return [r.getMessage() for r in caplog.records if f"[{block}]" in r.getMessage()]


def row(instance, digest):
    with closing(DoorStore(instance)) as store:
        return dict(store.item(digest))


def refused(service, digest, status, code):
    head = service.store.head()
    with pytest.raises(DoorError) as error:
        service.again(digest, 0, "refusal", step="describe")
    assert (error.value.status, error.value.code) == (status, code)
    assert service.store.head() == head and not service.queue and not service.restarts


# --- AC-1 · the service describes a non-media item again from its stored base, with no conversion ------------------------------

@pytest.mark.parametrize("kind", ["text", "docx"])
def test_a_failed_description_is_run_again_from_the_stored_base_with_no_conversion(
        tmp_path, monkeypatch, harness, no_conversion, caplog, kind):
    instance, digest, base, _ = (seed_text(tmp_path, harness) if kind == "text" else seed_docx(tmp_path, monkeypatch, harness))
    harness.script = ["fail"] * 3 + ["ok"]   # SPEC-324: three starts per failed run
    with serving(instance, tmp_path) as service, caplog.at_level(logging.INFO, logger=door.logger.name):
        first = settle(service, digest)
        assert first["stages"]["describe"] == {**first["stages"]["describe"], "state": "failed", "reason": "attempts_exhausted"}
        assert first["note"] == base and "model" not in first["stages"]["describe"]
        caplog.clear()
        head = service.store.head()
        reply = service.again(digest, 30, "again", step="describe")
        assert reply["again"]["step"] == "describe"          # today: 422 step_not_supported
        done = settle(service, digest)
        events = feed(service, head)
        assert [(e["change"], e.get("step")) for e in events] == [
            ("started_again", "describe"), ("step_started", "convert"), ("converted", None), ("note_written", None),
            ("step_finished", "convert"), ("step_started", "describe"), ("described", "describe"),
            ("note_written", "describe"), ("step_finished", "describe")]
        assert [e["route"] for e in events if e["change"] == "step_finished" and e["step"] == "convert"] == ["reused"]
    # the describe step got the stored base; the DOCX also the receipt of the epoch that wrote the base (epoch 0)
    again = harness.calls[1]
    assert again["body"] == split_note(base["markdown"])[1]
    assert (again["options"]["reader"], again["spans"] is not None) == ("text" if kind == "text" else "docling", True)
    assert done["stages"]["describe"]["state"] == "done" and done["note"]["markdown"].endswith(DESCRIPTION)
    assert done["epoch"] > first["epoch"]
    assert not lines(caplog, "CONVERT_ROUTE_SELECTED")
    (reused,) = lines(caplog, "BASE_REUSED")
    assert f"base_epoch=0 " in reused and f"note_sha256={base['sha256']} " in reused
    assert f"base_note_sha256={base['sha256']}" in reused and f"from_epoch={first['epoch']}" in reused
    assert any("[RESULT_COMMITTED]" in line and "step=describe" in line and "base_kept=0" in line for line in
               [r.getMessage() for r in caplog.records])
    stored = row(instance, digest)
    assert json.loads(stored["provenance"])["base_epoch"] == 0 and json.loads(stored["provenance"])["epoch"] == done["epoch"]


@pytest.mark.parametrize("kind", ["text", "docx"])
def test_a_second_failure_leaves_the_base_as_the_note_with_no_model(tmp_path, monkeypatch, harness, no_conversion, kind):
    instance, digest, base, _ = (seed_text(tmp_path, harness) if kind == "text" else seed_docx(tmp_path, monkeypatch, harness))
    harness.script = ["fail"] * 6 + ["ok"]
    with serving(instance, tmp_path) as service:
        settle(service, digest)
        service.again(digest, 30, "again", step="describe")
        second = settle(service, digest)
        assert second["note"] == base and second["stages"]["describe"]["reason"] == "attempts_exhausted"
        assert "model" not in second["stages"]["describe"]
        # a describe-only epoch of a describe-only epoch keeps the conversion's epoch as the base's
        service.again(digest, 30, "again", step="describe")
        third = settle(service, digest)
        assert third["stages"]["describe"]["state"] == "done"
        assert json.loads(row(instance, digest)["provenance"])["base_epoch"] == 0


def test_every_receipt_reader_is_bound_to_the_epoch_that_wrote_the_base(tmp_path, monkeypatch):
    """The four receipt readers (office, web, delimited, image) accept the provenance of a describe-only epoch, whose own
    `epoch` is the new one and whose `base_epoch` is the conversion's, and refuse it when `base_epoch` is not the receipt's."""
    from memory_os import harness_structured
    from test_harness_amendment10_kinds import csv_base, html_base, image_base, pdf_base

    builders = {"csv": csv_base, "html": html_base, "image": image_base, "pdf": pdf_base}
    for kind, build in builders.items():
        folder = tmp_path / kind
        folder.mkdir()
        row, _ = build(folder, monkeypatch)
        stored = json.loads(row["provenance"])
        later = {**row, "epoch": EPOCH + 6}
        moved = {**stored, "epoch": EPOCH + 6, "base_epoch": EPOCH}
        report = harness_structured.load_receipt(later, json.loads(row["note"])["markdown"], moved)
        assert report["epoch"] == EPOCH and report.get("kind", kind) == kind
        # the same provenance, moved without `base_epoch`, names an epoch that has no receipt
        with pytest.raises(Exception):
            harness_structured.load_receipt(later, json.loads(row["note"])["markdown"], {**stored, "epoch": EPOCH + 6})
        with pytest.raises(Exception):
            harness_structured.load_receipt(later, json.loads(row["note"])["markdown"], {**moved, "base_epoch": EPOCH + 1})
        # the conversion's own provenance still reads as before
        assert harness_structured.load_receipt(row, json.loads(row["note"])["markdown"], stored)["epoch"] == EPOCH


# --- AC-2 · a capped note keeps its base, and the base comes back for the next description -----------------------------------

@pytest.mark.parametrize("kind", ["text", "docx"])
def test_a_capped_description_keeps_the_base_and_the_next_description_starts_from_it(
        tmp_path, monkeypatch, harness, no_conversion, caplog, kind):
    instance, digest, base, _ = (seed_text(tmp_path, harness) if kind == "text" else seed_docx(tmp_path, monkeypatch, harness))
    harness.script = ["capped", "ok"]
    with serving(instance, tmp_path) as service, caplog.at_level(logging.INFO, logger=door.logger.name):
        capped = settle(service, digest)
        assert capped["stages"]["describe"]["reason"] == "described_capped" and capped["note"] != base
        stored = row(instance, digest)
        # Today the column does not exist. It holds the base, whose digest is the provenance's `note_sha256`.
        assert json.loads(stored["base_note"]) == base
        assert json.loads(stored["base_note"])["sha256"] == json.loads(stored["provenance"])["note_sha256"]
        assert any("[RESULT_COMMITTED]" in m and "step=describe" in m and "base_kept=1" in m for m in caplog.messages)
        # While the repeat runs, the base is the current note and the column is empty.
        during = {}

        def probe(body, *args, **options):
            now = row(instance, digest)
            during.update(note=json.loads(now["note"]), kept=now["base_note"], note_sha256=now["note_sha256"])
            return real(body, *args, **options)

        real = harness_enrich.run
        monkeypatch.setattr(harness_enrich, "run", probe)
        service.again(digest, 30, "again", step="describe")
        again = settle(service, digest)
        assert during["note"] == base and during["kept"] is None and during["note_sha256"] == base["sha256"]
        # A published `described` keeps nothing.
        assert again["stages"]["describe"]["reason"] == "described" and row(instance, digest)["base_note"] is None


def test_a_full_request_clears_the_kept_base_and_logs_it(tmp_path, harness, caplog):
    instance, digest, base, _ = seed_text(tmp_path, harness)
    harness.script = ["capped"]
    with serving(instance, tmp_path) as service, caplog.at_level(logging.INFO, logger=door.logger.name):
        settle(service, digest)
        assert row(instance, digest)["base_note"] is not None
        caplog.clear()
        service.again(digest, 30, "full")
        settle(service, digest)
        assert row(instance, digest)["base_note"] is None
        (dropped,) = lines(caplog, "BASE_DROPPED")
        assert f"base_note_sha256={base['sha256']}" in dropped and f"sha256={digest}" in dropped
        assert f"epoch={row(instance, digest)['epoch']} " in dropped


def schema_eight_capped(tmp_path, harness):
    """A store as the build before this one left it: a non-media note capped, with no column to keep its base."""
    instance, digest, base, _ = seed_text(tmp_path, harness)
    described = door_steps._note(base["markdown"] + DESCRIPTION)
    with closing(DoorStore(instance)) as store:
        item = store.item(digest)
        store.db.execute("UPDATE items SET describe = 'waiting' WHERE item_id = ?", (item["item_id"],))
        store.db.commit()
        unit = str(uuid7())
        store.started(store.item(digest), unit, "describe")
        store.finish_description(store.item(digest), unit, "done", "described_capped", "invented/model", described, 1)
        store.db.execute("ALTER TABLE items DROP COLUMN base_note")
        store.db.execute("PRAGMA user_version = 8")
        store.db.commit()
    return instance, digest, described


def test_a_capped_note_of_a_schema_8_store_has_no_base_and_is_refused_without_an_epoch(tmp_path, harness, caplog):
    instance, digest, described = schema_eight_capped(tmp_path, harness)
    with caplog.at_level(logging.INFO), serving(instance, tmp_path) as service:
        assert any("[MIGRATION_FINISHED]" in m and "to_version=11" in m for m in caplog.messages)
        assert row(instance, digest)["base_note"] is None and json.loads(row(instance, digest)["note"]) == described
        refused(service, digest, 409, "base_unavailable")
        assert service.store.db.execute("SELECT COUNT(*) FROM events WHERE change = 'restarted'").fetchone()[0] == 0


# --- AC-3 · the refusals in their order, and a joined request ----------------------------------------------------------------

def seed_unknown(tmp_path):
    instance = tmp_path / "instance"
    instance.mkdir(parents=True)
    path = tmp_path / "archive.zip"
    path.write_bytes(b"PK invented archive")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    with closing(DoorStore(instance)) as store:
        _, item_id, _, _ = store.receive(str(path), digest, "unknown")
        item = store.item(item_id)
        unit = str(uuid7())
        store.started(item, unit, "convert")
        store.finish(item, unit, "unsupported", "unsupported_source", None, None, 1)
    return instance, digest


def test_an_unknown_item_is_refused_by_its_kind_with_or_without_a_pending_restart(tmp_path, caplog):
    instance, digest = seed_unknown(tmp_path)
    hold = Hold()
    with serving(instance, tmp_path, DoorHooks(pre_take=hold)) as service, caplog.at_level(logging.INFO, logger=door.logger.name):
        hold.released.set()
        settle(service, digest)
        refused(service, digest, 422, "step_not_supported")
        hold.released.clear()
        hold.entered.clear()
        service.again(digest, 0, "full")                       # a restart now waits for the worker
        assert hold.entered.wait(5) and digest and len(service.queue) == 1
        with pytest.raises(DoorError) as error:                # the kind is checked before a pending restart is joined
            service.again(digest, 0, "describe", step="describe")
        assert (error.value.status, error.value.code) == (422, "step_not_supported") and len(service.queue) == 1
        hold.released.set()
    refusals = lines(caplog, "REFUSED")
    assert len(refusals) == 2 and all("reason=step_not_supported" in line and "step=describe" in line for line in refusals)


def test_the_other_refusals_come_in_their_order_and_open_no_epoch(tmp_path, harness, caplog, monkeypatch):
    harness.script = ["fail"] * 40          # every description fails, so the base is the note each item keeps
    # not final: the description is still waiting while the worker is held
    instance, digest, _, _ = seed_text(tmp_path / "a", harness)
    hold = Hold()
    with serving(instance, tmp_path / "a", DoorHooks(post_start=hold)) as service:
        assert hold.entered.wait(5)
        refused(service, digest, 409, "epoch_not_final")
        hold.released.set()
        settle(service, digest)
    # the conversion failed: no base, whatever the route says
    instance, digest, _, item_id = seed_text(tmp_path / "b", harness, data=b"A fictional failed conversion.\n")
    with closing(DoorStore(instance)) as store:
        store.db.execute("UPDATE items SET convert = 'failed', describe = NULL WHERE item_id = ?", (item_id,))
        store.db.commit()
    with serving(instance, tmp_path / "b") as service:
        refused(service, digest, 409, "base_unavailable")
    # a description already published over the base, with no kept base (a note capped by an earlier build)
    instance, digest, _ = schema_eight_capped(tmp_path / "c", harness)
    with serving(instance, tmp_path / "c") as service:
        refused(service, digest, 409, "base_unavailable")
    # the text route is not the Harness's
    instance, digest, _, _ = seed_text(tmp_path / "d", harness)
    with serving(instance, tmp_path / "d") as service:
        settle(service, digest)
        monkeypatch.delenv("MEMORY_OS_DSH_PROFILE")
        refused(service, digest, 409, "model_not_configured")
        monkeypatch.setenv("MEMORY_OS_DSH_PROFILE", "synthetic")
    # the authorization refuses this digest: a rule that lists another source only
    instance, digest, _, _ = seed_text(tmp_path / "e", harness)
    with serving(instance, tmp_path / "e", rules=egress(["text"], "listed", [OTHER])) as service:
        settle(service, digest)
        refused(service, digest, 409, "egress_not_allowed")
    # and the job missing from the models file: the authorization's other refusal
    instance, digest, _, _ = seed_text(tmp_path / "f", harness)
    (tmp_path / "f" / "models").mkdir()
    one_job = roles_of(tmp_path / "f" / "models", models_text(rules=ALL_TEXT, review=False))
    with serving(instance, tmp_path / "f", configured=one_job) as service:
        settle(service, digest)
        refused(service, digest, 409, "model_not_configured")


def test_a_pending_request_is_joined_and_one_epoch_opens(tmp_path, harness, caplog):
    instance, digest, base, _ = seed_text(tmp_path, harness)
    harness.script = ["fail"] * 3
    hold = Hold()
    with serving(instance, tmp_path, DoorHooks(pre_take=hold)) as service, caplog.at_level(logging.INFO, logger=door.logger.name):
        hold.released.set()
        settle(service, digest)
        hold.released.clear()
        hold.entered.clear()
        assert service.again(digest, 0, "first", step="describe")["again"]["outcome"] == "queued"
        assert hold.entered.wait(5)
        joined = service.again(digest, 0, "second", step="describe")
        assert joined["again"]["step"] == "describe" and len(service.queue) == 1
        hold.released.set()
        settle(service, digest)
        assert [e.get("step") for e in feed(service) if e["change"] == "started_again"] == ["describe"]
    assert len(lines(caplog, "QUEUED")) == 1 and len(lines(caplog, "JOINED")) == 1


# --- AC-4 · the cap test setting reaches the capped path after one pass ------------------------------------------------------

DIGEST = "a" * 64


def test_the_cap_setting_is_read_for_the_description_only():
    assert parse_fault({"MEMORY_OS_FAULT": f"cap:{DIGEST}:describe"}) == Fault(DIGEST, "describe", "cap")
    for value in (f"cap:{DIGEST}:convert", f"cap:{DIGEST}", f"cap:short:describe", f"slow:{DIGEST}:describe"):
        with pytest.raises(ValueError, match="invalid_fault_config"):
            parse_fault({"MEMORY_OS_FAULT": value})
    assert parse_fault({"MEMORY_OS_FAULT": f"raise:{DIGEST}:convert"}) == Fault(DIGEST, "convert", "raise")


def test_the_cap_setting_is_armed_and_does_not_fire_at_the_start_of_the_unit(tmp_path, harness, caplog):
    instance, digest, base, _ = seed_text(tmp_path, harness)
    fault = Fault(digest, "describe", "cap")
    seen = []
    with caplog.at_level(logging.INFO, logger=door.logger.name):
        service = Door(instance, roles=roles(tmp_path))
        service.fault = fault
        service.start()
        try:
            settle(service, digest)
            service._inject({"sha256": digest}, "describe")        # nothing fires, nothing is raised
            with pytest.raises(RuntimeError):
                service.fault = Fault(digest, "describe", "raise")
                service._inject({"sha256": digest}, "describe")
        finally:
            service.close()
    (armed,) = lines(caplog, "FAULT_ARMED")
    assert "mode=cap" in armed and "step=describe" in armed
    assert harness.calls and not [m for m in caplog.messages if "[FAULT_FIRED]" in m and "mode=cap" in m]


def test_the_description_of_the_armed_digest_gets_fault_cap_and_another_does_not(tmp_path, harness, monkeypatch):
    first, digest, _, _ = seed_text(tmp_path, harness)
    taken = []

    def describe(item, roles, trace, deadline, cancelled=None, instance=None, **options):
        taken.append((item["sha256"], options))
        return door_steps.StepResult("skipped", "model_not_configured")

    monkeypatch.setattr(door.door_steps, "describe", describe)
    other = tmp_path / "second.txt"
    other.write_bytes(b"Another fictional line.\n")
    other_digest = hashlib.sha256(other.read_bytes()).hexdigest()
    store_item(first, "text", other, other_digest,
               door_steps._note(read_source_text("text", str(other), other_digest).markdown), {"epoch": 0, "note_sha256": "0" * 64})
    service = Door(first, roles=roles(tmp_path), fault=Fault(digest, "describe", "cap"))
    service.start()
    try:
        settle(service, digest)
        settle(service, other_digest)
    finally:
        service.close()
    assert sorted(taken) == sorted([(digest, {"fault_cap": True}), (other_digest, {})])


def cap_run(monkeypatch, answers, fault_cap):
    from memory_os import harness_worker
    from test_harness_spec095 import KEYS, BASE, Run

    monkeypatch.delenv(harness_enrich.ROUTE_VARIABLE, raising=False)
    monkeypatch.delenv(harness_worker.PROFILE_ENV, raising=False)
    monkeypatch.setenv(harness_worker.PILOT_CAP_ENV, "2.00")
    monkeypatch.setattr(harness_worker, "PILOT_CHARGED", 0.)
    run = Run(monkeypatch, BASE, answers)
    raw = BASE.encode()
    spans = [{"start_byte": 0, "end_byte": len(raw), "eligible": True}]
    trace = lambda importance, name, **facts: run.events.append((name, {"importance": importance, **facts}))  # noqa: E731
    kwargs = {"fault_cap": True} if fault_cap else {}
    try:
        return run, harness_enrich.run(BASE, spans, dict(run.header), KEYS, trace, run.deadline, None, lambda: None,
                                       reader="text", **kwargs)
    except harness_enrich.HarnessFailure as failure:
        return run, failure


def test_the_passes_stop_after_one_pass_and_the_kept_draft_is_published_capped(monkeypatch):
    from test_harness_spec095 import good
    run, markdown = cap_run(monkeypatch, [good(), good(), good()], fault_cap=True)
    assert markdown.reason == "described_capped" and len(run.calls) == 1
    names = [name for name, _ in run.events]
    fired = [facts for name, facts in run.events if name == "FAULT_FIRED"]
    assert len(fired) == 1 and fired[0]["importance"] == 10 and (fired[0]["step"], fired[0]["mode"]) == ("describe", "cap")
    assert names.index("HARNESS_PASS_ENDED") < names.index("FAULT_FIRED") < names.index("HARNESS_PASSES_DECIDED")
    assert [f for n, f in run.events if n == "HARNESS_PASSES_DECIDED"][0]["reason"] == "description_cap"
    # without the setting the same answers run to the end of the passes: the test is the setting's
    other, plain = cap_run(monkeypatch, [good(), {"fields": {}, "changed": False}], fault_cap=False)
    assert len(other.calls) == 2 and plain.reason == "described" and not [n for n, _ in other.events if n == "FAULT_FIRED"]


def test_a_first_pass_that_keeps_nothing_fails_the_description_with_description_cap(monkeypatch):
    run, failure = cap_run(monkeypatch, ["harness_timeout", "harness_timeout"], fault_cap=True)
    assert isinstance(failure, harness_enrich.HarnessFailure) and failure.reason == "description_cap"
    assert len(run.calls) == 1 and len([n for n, _ in run.events if n == "FAULT_FIRED"]) == 1


# --- AC-12 · the store migrates from 8 to 9 and from 9 as current ------------------------------------------------------------

def schema_eight(tmp_path, harness):
    """A store at schema 8 with a text row, a DOCX-like row and a media row, as the build before this one leaves it."""
    instance, digest, _, _ = seed_text(tmp_path, harness)
    media = tmp_path / "talk.ogg"
    media.write_bytes(b"invented media bytes")
    with closing(DoorStore(instance)) as store:
        store.receive(str(media), hashlib.sha256(media.read_bytes()).hexdigest(), "media")
        store.db.execute("ALTER TABLE items DROP COLUMN base_note")
        store.db.execute("PRAGMA user_version = 8")
        store.db.commit()
    return instance


def all_rows(instance):
    with closing(sqlite3.connect(instance / "door.sqlite3")) as db:
        db.row_factory = sqlite3.Row
        return [dict(r) for r in db.execute("SELECT * FROM items ORDER BY receipt")], \
            db.execute("PRAGMA user_version").fetchone()[0]


def test_schema_8_becomes_current_with_every_row_unchanged_and_the_column_empty(tmp_path, harness, caplog):
    instance = schema_eight(tmp_path, harness)
    before, version = all_rows(instance)
    assert version == 8 and len(before) == 2 and "base_note" not in before[0]
    with caplog.at_level(logging.INFO):
        DoorStore(instance, "migration-test").close()
    after, version = all_rows(instance)
    assert version == 11 == door_store.SCHEMA_VERSION
    assert [{k: v for k, v in r.items() if k != "base_note"} for r in after] == before
    assert [r["base_note"] for r in after] == [None, None]
    started, = [m for m in caplog.messages if "[MIGRATION_STARTED]" in m]
    finished, = [m for m in caplog.messages if "[MIGRATION_FINISHED]" in m]
    assert "from_version=8" in started and "to_version=11" in finished and "items=2" in finished


def test_a_current_store_is_current_for_migrate_and_for_serve_and_a_newer_one_is_refused(tmp_path, harness, caplog):
    from memory_os import cli

    instance = schema_eight(tmp_path, harness)
    assert cli.main(["migrate", "--instance", str(instance)]) == 0
    caplog.clear()
    with caplog.at_level(logging.INFO):
        assert cli.main(["migrate", "--instance", str(instance)]) == 0
    assert [m for m in caplog.messages if "[MIGRATION_NOT_NEEDED]" in m and "version=11" in m]
    assert not [m for m in caplog.messages if "[MIGRATION_STARTED]" in m or "[MIGRATION_FINISHED]" in m]
    caplog.clear()
    with caplog.at_level(logging.INFO), serving(instance, tmp_path):
        pass
    assert not [m for m in caplog.messages if "MIGRATION_" in m]
    with closing(sqlite3.connect(instance / "door.sqlite3")) as db, db:
        db.execute("PRAGMA user_version = 12")
    with pytest.raises(ValueError, match="unsupported schema version"):
        DoorStore(instance)
    assert cli.main(["migrate", "--instance", str(instance)]) == 5


# --- P1 · a description past its deadline leaves the base with no model, whatever the kind ---------------------------------------

@pytest.mark.parametrize("kind", ["pdf", "docx", "text"])
def test_a_description_past_its_deadline_fails_model_budget_with_no_model(
        tmp_path, monkeypatch, harness, no_conversion, kind):
    seed = {"pdf": lambda: seed_pdf(tmp_path, monkeypatch, harness), "docx": lambda: seed_docx(tmp_path, monkeypatch, harness),
            "text": lambda: seed_text(tmp_path, harness)}[kind]
    instance, digest, base, _ = seed()
    clock = {"worker": None}
    real = door.monotonic
    # Only the worker's clock jumps: the caller waiting on `get` keeps true time.
    monkeypatch.setattr(door, "monotonic", lambda: real() + (10_000_000 if get_ident() == clock["worker"] else 0))
    original = harness.__call__

    def slow(*args, **kwargs):
        described = original(*args, **kwargs)
        clock["worker"] = get_ident()  # the description came back after the deadline
        return described
    monkeypatch.setattr(harness_enrich, "run", slow)
    with serving(instance, tmp_path) as service:
        done = settle(service, digest)
        describe = done["stages"]["describe"]
        assert (describe["state"], describe["reason"]) == ("failed", "model_budget")
        assert "model" not in describe and done["note"] == base


def test_counted_description_starts_stop_at_three_and_restart_only_on_request(
        tmp_path, harness, no_conversion, caplog):
    instance, digest, base, item = seed_text(tmp_path, harness)
    caplog.set_level(logging.INFO, logger=door.logger.name)

    def counted():
        with closing(sqlite3.connect(f"file:{instance / door_store.DATABASE_NAME}?mode=ro", uri=True)) as db:
            return db.execute("SELECT epoch, released FROM attempts WHERE item_id=? AND step='describe' ORDER BY rowid",
                              (item,)).fetchall()

    for stop in (True, False, False, False):
        hold = Hold()
        with serving(instance, tmp_path, DoorHooks(post_start=hold)) as service:
            assert hold.entered.wait(5)
            if stop:
                service.request_stop()
                assert counted() == [(0, 1)]
                assert lines(caplog, "ATTEMPT_RELEASED")
    assert counted() == [(0, 1)] + [(0, 0)] * 3
    with serving(instance, tmp_path) as service:
        result = settle(service, digest)
        assert result["stages"]["describe"]["reason"] == "attempts_exhausted"
        assert result["note"] == base
        head = service.store.head()
        status, = service.lookup([digest], "read")["rows"]
        assert status["epoch"] == 0 and status["attempts"] == {"convert": 1, "describe": 3}
        assert service.store.head() == head
    with serving(instance, tmp_path) as service:
        assert settle(service, digest)["epoch"] == 0
        assert service.store.head() == head and harness.calls == []
        assert counted() == [(0, 1)] + [(0, 0)] * 3
        service.again(digest, 30, "request", step="describe")
        final = settle(service, digest)
        epoch = final["epoch"]
        assert final["stages"]["describe"]["state"] == "done" and epoch > 0
        assert len(harness.calls) == 1 and len(lines(caplog, "BASE_REUSED")) == 1
        assert sum(event["change"] == "started_again" for event in feed(service)) == 1
        assert counted() == [(0, 1)] + [(0, 0)] * 3 + [(epoch, 0)]
        status, = service.lookup([digest], "read")["rows"]
        assert status["epoch"] == epoch and status["attempts"] == {"convert": 0, "describe": 1}
        assert sha256((tmp_path / "note.txt").read_bytes()).hexdigest() == digest
        assert json.loads(row(instance, digest)["provenance"])["note_sha256"] == base["sha256"]
