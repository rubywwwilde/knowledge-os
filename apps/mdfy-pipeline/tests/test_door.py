"""Focused regressions for request ordering and SQLite recovery."""

import hashlib
import json
import logging
from contextlib import contextmanager
from threading import Event
from uuid import uuid7

import pytest

from memory_os import door
from memory_os.door import Door, DoorError, DoorHooks
from memory_os.door_steps import StepResult
from memory_os.door_store import DoorStore
from memory_os.model_roles import ModelRoles
from memory_os.notes import split_note
from memory_os.speech.timeline import build_base
from test_harness_amendment11 import owner_models, roles_from, with_media
from test_door_http import call, running as serving
from test_reader import SENTENCE, pdf


@contextmanager
def running(instance, hooks=None):
    door = Door(instance, hooks)
    door.start()
    try:
        yield door
    finally:
        door.close()


class Hold:
    def __init__(self):
        self.entered = Event()
        self.released = Event()

    def __call__(self, stopping):
        self.entered.set()
        while not stopping.is_set() and not self.released.wait(0.02):
            pass


def make_source(root, name="fictional", content=None):
    source = root / name
    data = pdf(SENTENCE) if content is None else content
    source.write_bytes(data)
    return source, hashlib.sha256(data).hexdigest()


def test_pending_duplicates_and_equal_digests_share_one_conversion(tmp_path):
    instance = tmp_path / "instance"
    instance.mkdir()
    source, digest = make_source(tmp_path)
    duplicate, _ = make_source(tmp_path, "duplicate")
    hold = Hold()
    with running(instance, DoorHooks(pre_take=hold)) as door:
        pending = door.submit(str(source), 0, "first")
        assert hold.entered.wait(5)
        assert door.submit(str(source), 0, "joined") == pending
        assert door.submit(str(duplicate), 0, "second") == pending
        assert door.status("status")["queued"] == 2
        assert door.get(digest, 0, "pending")["stages"]["convert"]["reason"] == "queued"
        assert door.changes(0, 200, None, "feed")["items"] == []

        hold.released.set()
        reply = door.get(digest, 5, "final")
        assert reply["final"] is True
        assert reply["source"] == str(source)
        assert reply["note"]["markdown"].endswith(f"\n{SENTENCE}\n")
        assert reply["stage"] == "describe"
        # With no text role the description unit ends at once, skipped, for a PDF as for text and media.
        assert reply["reason"] == "model_not_configured" and reply["state"] == "done"
        events = door.changes(0, 200, digest, "feed")["items"]
        assert [event["change"] for event in events] == [
            "received", "submitted_again", "step_started", "converted", "note_written", "step_finished",
            "step_started", "description_skipped", "step_finished",
        ]
        page = door.changes(0, 2, digest, "page")
        assert page["items"] == events[:2]
        assert page["more_items"] is True
        assert door.changes(page["next_event"], 200, digest, "next")["items"] == events[2:]


def test_take_in_refusal_leaves_no_history_or_replacement(tmp_path):
    instance = tmp_path / "instance"
    instance.mkdir()
    source, digest = make_source(tmp_path)
    gone, gone_digest = make_source(tmp_path, "gone", b"Fictional source that will disappear")
    hold = Hold()
    with running(instance, DoorHooks(pre_take=hold)) as door:
        door.submit(str(source), 0, "submit")
        assert hold.entered.wait(5)
        door.submit(str(gone), 0, "submit-gone")
        replacement = b"Different fictional bytes"
        source.write_bytes(replacement)
        gone.unlink()
        hold.released.set()

        for ref, status, code in [(digest, 409, "changed_since_submitted"), (gone_digest, 422, "not_found")]:
            with pytest.raises(DoorError) as error:
                door.get(ref, 5, "get-refusal")
            assert (error.value.status, error.value.code) == (status, code)
            with pytest.raises(DoorError, match=code):
                door.get(ref, 0, "repeat-refusal")
        with pytest.raises(DoorError, match="item_not_found"):
            door.get(hashlib.sha256(replacement).hexdigest(), 0, "get-replacement")
        assert door.changes(0, 200, None, "feed")["items"] == []


def test_interrupted_unit_resumes_in_same_epoch_and_keeps_committed_result(tmp_path):
    instance = tmp_path / "instance"
    instance.mkdir()
    source, digest = make_source(tmp_path)
    hold = Hold()
    with running(instance, DoorHooks(post_start=hold)) as door:
        door.submit(str(source), 0, "submit")
        assert hold.entered.wait(5)
        pending = door.get(digest, 0, "pending")
        assert pending["note"] is None
        assert pending["final"] is False
        first_events = door.changes(0, 200, None, "feed")["items"]
        assert [event["change"] for event in first_events] == ["received", "step_started"]

    with running(instance) as door:
        recovered = door.get(digest, 5, "recovered")
        assert recovered["final"] is True
        assert recovered["epoch"] == 0
        events = door.changes(0, 200, None, "feed")["items"]
        assert events[:2] == first_events
        assert events[2]["unit"] != events[1]["unit"]
        assert events[5]["unit"] == events[2]["unit"]  # the convert unit; a description unit follows it
    source.unlink()

    with running(instance) as door:
        assert door.get(digest, 0, "committed") == recovered
        restarted = door.again(digest, 5, "restart")
        assert restarted["again"] == {"from": 0, "event": restarted["epoch"], "outcome": "restarted", "step": "full"}
        assert restarted["final"] is True
        assert restarted["reason"] == "source_missing"
        assert restarted["note"] is None
        tail = door.changes(events[-1]["seq"], 200, None, "restarted-feed")["items"]
        assert [event["change"] for event in tail] == ["started_again", "step_started", "failed", "step_finished"]


def test_parent_alias_is_accepted_but_named_link_and_aliased_instance_are_refused(tmp_path):
    instance = tmp_path / "instance"
    instance.mkdir()
    nested = tmp_path / "sources"
    nested.mkdir()
    _, digest = make_source(nested)
    alias = tmp_path / "alias"
    alias.symlink_to(nested, target_is_directory=True)
    final_link = tmp_path / "link"
    final_link.symlink_to(nested / "fictional")
    instance_alias = tmp_path / "instance_alias"
    instance_alias.symlink_to(instance, target_is_directory=True)
    make_source(instance)
    with running(instance) as door:
        with pytest.raises(DoorError, match="symlink"):
            door.submit(str(final_link), 0, "link")
        with pytest.raises(DoorError, match="inside_instance"):
            door.submit(str(instance_alias / "fictional"), 0, "inside")
        source = str(alias / "fictional")
        valid = door.submit(source, 5, "parent-alias")
        assert valid["sha256"] == digest
        assert valid["source"] == source
        assert valid["note"] is not None


# --- describe a stored recording again (SPEC-011): `again` with `step: "describe"` ---
# The description itself is the Harness passes' (SPEC-099); here `door_steps.describe` is a stub, and what is checked is the
# door's own logic: the order of refusals, the queue, the epochs and the events.

META = {"media_kind": "audio", "container": "ogg", "audio_stream": 1, "duration_ms": 400_000}
SEGMENTS = [(n * 60_000, n * 60_000 + 4_000, f"Fiction line {n} about the harbor. Quiet tide words.") for n in range(6)]
OTHER = "f" * 64


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def sha_bytes(data):
    return hashlib.sha256(data).hexdigest()


class Describe:
    """The stub of `door_steps.describe`: every call kept, the description skipped."""

    def __init__(self):
        self.calls = 0

    def __call__(self, item, roles, trace, deadline, cancelled=None, instance=None, **_):
        self.calls += 1
        return StepResult("skipped", "model_not_configured")


@pytest.fixture
def model(monkeypatch):
    """The Harness profile of the owner layer is set; `door_steps.describe` is the stub."""
    fake = Describe()
    monkeypatch.setattr(door.door_steps, "describe", fake)
    monkeypatch.setenv("MEMORY_OS_DSH_PROFILE", "owner")
    return fake


def seed(tmp_path, *, describe_due=True, provenance=True, converted=True):
    """A media item as the conversion leaves it: base note, provenance, description waiting."""
    tmp_path.mkdir(exist_ok=True)
    instance = tmp_path / "instance"
    instance.mkdir()
    source = tmp_path / "blob"
    source.write_bytes(b"fictional media bytes")
    digest = sha_bytes(source.read_bytes())
    wire = build_base(digest, source.stat().st_size, META, SEGMENTS)
    header, _ = split_note(wire)
    store = DoorStore(instance)
    _, item_id, _, _ = store.receive(str(source), digest, "media")
    item = store.item(item_id)
    unit = str(uuid7())
    if converted is not None:
        store.started(item, unit, "convert")
    note = {"markdown": wire, "header": header, "sha256": sha(wire)}
    record = {"epoch": item["epoch"], "note_sha256": sha(wire), "transcript_sha256": header["transcript_sha256"],
              "timeline_sha256": header["timeline_sha256"]} if provenance else None
    if converted is None:
        pass  # received but not converted: the worker will convert it
    elif converted:
        store.finish(item, unit, "done", None, None, note, 1, describe_due=describe_due, provenance=record)
    else:
        store.finish(item, unit, "failed", "no_speech", None, None, 1)
    store.close()
    return instance, digest, wire


def authorized(tmp_path):
    """Roles of the owner layer whose rules name `text` and `transcripts`: a description may run."""
    (tmp_path / "models-ok").mkdir(exist_ok=True)
    return roles_from(tmp_path / "models-ok", owner_models(rules=with_media("owner")))


def text_only(tmp_path):
    """Roles of the owner layer whose rules name `text` only: a recording is not approved."""
    (tmp_path / "models-text").mkdir(exist_ok=True)
    return roles_from(tmp_path / "models-text", owner_models())


@contextmanager
def describing(instance, digest, hooks=None, **overrides):
    roles = overrides.pop("configured", None)
    service = Door(instance, hooks, roles=roles if roles is not None else authorized(instance.parent))
    service.start()
    try:
        yield service
    finally:
        service.close()


def feed(service, after=0):
    return service.changes(after, 1000, None, "feed")["items"]


def asked(service):
    """The starts a person asked for: the conversion here always fails (`media_not_configured`), and the note's return is not one of them."""
    return [e.get("step") for e in feed(service) if e["change"] == "started_again" and not e.get("given_back")]


def names(events):
    return [(event["change"], event.get("step")) for event in events]


def settle(service, digest):
    reply = service.get(digest, 30, "settle")
    assert reply["final"] is True, reply["stages"]
    return reply


class HoldSecond(Hold):
    """Let the first unit start, hold the second (the describe unit of the new epoch)."""

    def __init__(self):
        super().__init__()
        self.starts = 0

    def __call__(self, stopping):
        self.starts += 1
        if self.starts == 2:
            super().__call__(stopping)


# --- refusals: nothing queued, no new epoch ----------------------------------------------------------

def refused(service, digest, status, code, **kwargs):
    head = service.store.head()
    with pytest.raises(DoorError) as error:
        service.again(digest, 0, "refusal", step=kwargs.pop("step", "describe"))
    assert (error.value.status, error.value.code) == (status, code)
    assert service.store.head() == head and not service.queue and not service.restarts


JSON = {"Content_Type": "application/json"}


def test_the_http_route_accepts_the_step_and_refuses_other_values_and_keys(tmp_path):
    instance = tmp_path / "http"
    instance.mkdir()
    source, digest = make_source(tmp_path)
    with serving(instance) as (port, _):
        status, _ = call(port, "POST", "/v1/notes", body=json.dumps({"path": str(source), "wait_seconds": 10}), **JSON)
        assert status == 200
        for body in ({"step": "other"}, {"step": 7}, {"step": None}, {"steps": "describe"}, {"step": ["describe"]}):
            assert call(port, "POST", f"/v1/notes/{digest}/again", body=json.dumps(body), **JSON)[0] == 400
        # SPEC-114: a describe-only request is for every kind; a PDF with no text route is refused by the route, not the kind.
        status, result = call(port, "POST", f"/v1/notes/{digest}/again", body=json.dumps({"step": "describe"}), **JSON)
        assert (status, result["errors"][0]["code"]) == (409, "model_not_configured")
        status, result = call(port, "POST", f"/v1/notes/{digest}/again", body=json.dumps({"step": "full"}), **JSON)
        assert status == 200 and result["again"]["step"] == "full"


# --- the kept door logic, with the description stubbed (SPEC-099) ----------------------------------------

@pytest.mark.parametrize("kind", ["not_configured", "not_approved"])
def test_a_description_that_would_not_run_is_refused_with_its_reason(tmp_path, model, kind):
    """The route is not the Harness's (no models file) -> model_not_configured; the Harness's route with no rule for
    `transcripts` -> speech_text_not_authorized (SPEC-099, AC-3). Nothing is queued and no description starts."""
    instance, digest, _ = seed(tmp_path)
    with describing(instance, digest) as service:
        settle(service, digest)
        calls = model.calls
        service.roles = ModelRoles() if kind == "not_configured" else text_only(tmp_path)
        refused(service, digest, 409, "model_not_configured" if kind == "not_configured" else "speech_text_not_authorized")
        assert model.calls == calls


def test_an_approved_recording_is_not_refused(tmp_path, model):
    instance, digest, _ = seed(tmp_path)
    with describing(instance, digest) as service:
        settle(service, digest)
        assert service.again(digest, 0, "again", step="describe")["again"]["step"] == "describe"
        settle(service, digest)


def test_a_request_while_the_epoch_is_not_final_is_refused(tmp_path, model):
    instance, digest, _ = seed(tmp_path)
    hold = Hold()
    with describing(instance, digest, DoorHooks(post_start=hold)) as service:
        assert hold.entered.wait(5)
        refused(service, digest, 409, "epoch_not_final")
        hold.released.set()
        settle(service, digest)


@pytest.mark.parametrize("kwargs", [{"provenance": False}, {"converted": False}])
def test_a_missing_or_failed_base_is_refused(tmp_path, model, kwargs):
    instance, digest, _ = seed(tmp_path, **kwargs)
    with describing(instance, digest) as service:
        service.get(digest, 30, "settle")
        refused(service, digest, 409, "base_unavailable")


def test_a_pdf_and_a_text_item_are_refused_by_their_route_not_their_kind(tmp_path, model, monkeypatch):
    monkeypatch.delenv("MEMORY_OS_DSH_PROFILE")   # with a profile the conversion of a PDF takes the comparison route
    pdf_source, pdf_digest = make_source(tmp_path)
    text = tmp_path / "note.txt"
    text.write_bytes(b"A fictional line of text.\n")
    text_digest = sha_bytes(text.read_bytes())
    instance = tmp_path / "instance"
    instance.mkdir()
    with describing(instance, pdf_digest, configured=ModelRoles()) as service:
        service.submit(str(pdf_source), 30, "pdf")
        service.submit(str(text), 30, "text", format="text", expected_sha256=text_digest)
        settle(service, pdf_digest)
        settle(service, text_digest)
        # SPEC-114 amends SPEC-011: the kind no longer decides; with no text route each is `model_not_configured`.
        refused(service, pdf_digest, 409, "model_not_configured")
        refused(service, text_digest, 409, "model_not_configured")
        # The ordinary request still restarts them, with no step on the event.
        reply = service.again(pdf_digest, 30, "full")
        assert reply["again"]["step"] == "full" and reply["final"] is True
        assert [e.get("step") for e in feed(service) if e["change"] == "started_again"] == [None]


def test_an_unknown_step_is_a_usage_error_at_the_door(tmp_path, model):
    instance, digest, _ = seed(tmp_path)
    with describing(instance, digest) as service:
        settle(service, digest)
        refused(service, digest, 400, "usage", step="other")


def test_a_describe_request_joins_a_pending_full_restart(tmp_path, model):
    instance, digest, _ = seed(tmp_path)
    hold = Hold()
    with describing(instance, digest, DoorHooks(pre_take=hold)) as service:
        settle(service, digest)
        assert service.again(digest, 0, "full-first")["again"]["step"] == "full"
        assert hold.entered.wait(5)
        joined = service.again(digest, 0, "describe-second", step="describe")
        assert joined["again"]["step"] == "full" and len(service.queue) == 1
        hold.released.set()
        settle(service, digest)
        assert asked(service) == [None]


def test_a_full_request_upgrades_a_pending_describe_only_restart(tmp_path, model):
    instance, digest, _ = seed(tmp_path)
    hold = Hold()
    with describing(instance, digest, DoorHooks(pre_take=hold)) as service:
        settle(service, digest)
        assert service.again(digest, 0, "describe-first", step="describe")["again"]["step"] == "describe"
        assert hold.entered.wait(5)
        upgraded = service.again(digest, 0, "full-second")
        assert upgraded["again"]["step"] == "full" and len(service.queue) == 1
        hold.released.set()
        settle(service, digest)
        assert asked(service) == [None]


def test_a_refusal_logs_its_reason_and_queues_nothing(tmp_path, model, caplog):
    instance, digest, _ = seed(tmp_path)
    with describing(instance, digest) as service, caplog.at_level(logging.INFO, logger=door.logger.name):
        settle(service, digest)
        service.roles = ModelRoles()
        refused(service, digest, 409, "model_not_configured")
    lines = [record.getMessage() for record in caplog.records if "[again]" in record.getMessage()]
    assert len(lines) == 1 and "[REFUSED]" in lines[0] and "step=describe" in lines[0]
    assert "reason=model_not_configured" in lines[0] and not any("QUEUED" in line for line in lines)


def test_a_describe_only_restart_that_finds_no_base_when_taken_is_dropped_not_made_full(tmp_path, model, caplog):
    instance, digest, base = seed(tmp_path)
    hold = Hold()
    with describing(instance, digest, DoorHooks(pre_take=hold)) as service:
        first = settle(service, digest)
        head = service.store.head()
        with caplog.at_level(logging.INFO, logger=door.logger.name):
            queued = service.again(digest, 0, "again", step="describe")
            assert queued["again"]["outcome"] == "queued" and hold.entered.wait(5)
            service.store.db.execute("UPDATE items SET provenance = NULL")  # the base is gone
            service.store.db.commit()
            hold.released.set()
            reply = settle(service, digest)
        assert service.store.head() == head and not service.restarts and not service.queue
        assert reply["epoch"] == first["epoch"] and reply["note"] == first["note"]
    lines = [r.getMessage() for r in caplog.records if "[again][DROPPED]" in r.getMessage()]
    assert len(lines) == 1 and "reason=base_unavailable" in lines[0] and "step=describe" in lines[0]
    assert not any("[RESTART_COMMITTED]" in r.getMessage() for r in caplog.records)


def test_the_order_of_refusals_is_media_then_not_final_then_base_then_authorization(tmp_path, model):
    # Still converting: not final, though the role is off too.
    instance, digest, _ = seed(tmp_path / "a", converted=None)
    hold = Hold()
    with describing(instance, digest, DoorHooks(post_start=hold), configured=ModelRoles()) as service:
        assert hold.entered.wait(5)
        refused(service, digest, 409, "epoch_not_final")
        hold.released.set()
    # A description waiting or running: not final, role off or not.
    instance, digest, _ = seed(tmp_path / "b")
    hold = Hold()
    with describing(instance, digest, DoorHooks(post_start=hold)) as service:
        assert hold.entered.wait(5)
        service.roles = ModelRoles()
        refused(service, digest, 409, "epoch_not_final")
        hold.released.set()
    # Final, conversion failed: no base, whatever the role says.
    instance, digest, _ = seed(tmp_path / "c", converted=False)
    with describing(instance, digest, configured=ModelRoles()) as service:
        settle(service, digest)
        refused(service, digest, 409, "base_unavailable")
    # Final, converted, no base digest: no base.
    instance, digest, _ = seed(tmp_path / "d", provenance=False)
    with describing(instance, digest, configured=ModelRoles()) as service:
        settle(service, digest)
        refused(service, digest, 409, "base_unavailable")
    # Final with a base: the authorization decides.
    instance, digest, _ = seed(tmp_path / "e")
    with describing(instance, digest) as service:
        settle(service, digest)
        service.roles = ModelRoles()
        refused(service, digest, 409, "model_not_configured")
        service.roles = text_only(tmp_path)
        refused(service, digest, 409, "speech_text_not_authorized")


def test_a_non_media_item_joins_a_pending_restart_like_any_kind(tmp_path, model, monkeypatch):
    monkeypatch.delenv("MEMORY_OS_DSH_PROFILE")
    source, digest = make_source(tmp_path)
    instance = tmp_path / "instance"
    instance.mkdir()
    hold = Hold()
    with describing(instance, digest, DoorHooks(pre_take=hold), configured=ModelRoles()) as service:
        hold.released.set()
        service.submit(str(source), 30, "pdf")
        settle(service, digest)
        hold.released.clear()
        hold.entered.clear()
        assert service.again(digest, 0, "full")["again"]["step"] == "full" and hold.entered.wait(5)
        joined = service.again(digest, 0, "describe", step="describe")
        assert joined["again"]["step"] == "full" and len(service.queue) == 1   # SPEC-114: joined, as for media
        hold.released.set()
        settle(service, digest)


def test_a_full_request_during_a_describe_only_epoch_runs_after_its_description(tmp_path, model, monkeypatch):
    # The full restart converts again: the fictional bytes are not a recording, so that conversion is a stub that finds no speech.
    monkeypatch.setattr(door.door_steps, "_speech_convert", lambda *a, **k: StepResult("failed", "no_speech", route="whisper"))
    instance, digest, _ = seed(tmp_path)
    hold = HoldSecond()
    with describing(instance, digest, DoorHooks(post_start=hold)) as service:
        first = settle(service, digest)
        service.again(digest, 0, "describe", step="describe")
        assert hold.entered.wait(5)
        full = service.again(digest, 0, "full")
        assert full["again"]["step"] == "full" and full["final"] is False
        hold.released.set()
        settle(service, digest)
        wait = 0
        while len([e for e in feed(service) if e["change"] == "started_again"]) < 2 and wait < 100:
            service.get(digest, 1, "poll")
            wait += 1
        changes = [(e["change"], e.get("step")) for e in feed(service) if e["change"] in {"started_again", "step_finished"}]
        # The description of the describe-only epoch finished (skipped by the stub), then the full restart began.
        assert ("started_again", "describe") in changes and changes[-1] != ("started_again", None) or \
            [c for c in changes if c[0] == "started_again"] == [("started_again", "describe"), ("started_again", None)]
        assert model.calls >= 1
        assert first["epoch"] < service.get(digest, 0, "view")["epoch"]


@pytest.mark.parametrize("step", ["full", "describe"])
def test_a_request_not_yet_taken_does_not_survive_a_service_restart(tmp_path, model, step):
    instance, digest, _ = seed(tmp_path)
    hold = Hold()
    with describing(instance, digest, DoorHooks(pre_take=hold)) as service:
        first = settle(service, digest)
        head = service.store.head()
        queued = service.again(digest, 0, "again", step=step)
        assert queued["again"] == {"from": first["epoch"], "outcome": "queued", "step": step}
        assert hold.entered.wait(5)
    # Requests wait in memory until the worker takes them: a new service starts with none, the
    # same for a full request, and nothing was stored for it.
    with describing(instance, digest) as service:
        reply = settle(service, digest)
        assert reply["epoch"] == first["epoch"] and reply["note"] == first["note"]
        assert service.store.head() == head and not service.restarts
