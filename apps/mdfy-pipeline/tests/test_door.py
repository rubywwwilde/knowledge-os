"""Focused regressions for request ordering and SQLite recovery."""

import hashlib
import json
import logging
from contextlib import contextmanager
from threading import Event
from uuid import uuid7

import pytest

from earlier_notes import as_version_3
from memory_os import door
from memory_os.door import Door, DoorError, DoorHooks
from memory_os.door_store import DoorStore
from memory_os.model_roles import ModelRoles, Role
from memory_os.notes import split_note
from memory_os.speech import guide
from memory_os.speech.guide_wire import read_note
from memory_os.speech.timeline import build_base
from speech_golden_cases import CASES, DURATION
from speech_guide_harness import ROLE, FakeModel, head_of, roles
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


@pytest.mark.parametrize("case", [
    "resume", "changed_source", "replaced_between_reads", "altered_base", "altered_spans", "wrong_epoch",
    "model_refused",
])
def test_old_pdf_hyphens_resume_only_after_the_stored_conversion_is_verified(tmp_path, monkeypatch, case):
    from memory_os.converters import pdf_text
    from test_door_models import TextRole, describe_hold, running as run_pdf
    from test_pdf_routes import IMAGE, fixture_pdf, text

    class PdfRoles(TextRole):
        page = "fictional.page"

        def page_reader(self, digest):
            def read(number, png, mode):
                page_calls.append((number, mode))
                return {"text": "The diagram shows a bench.", "credits": [],
                        "claims": [{"subject": "diagram", "relation": "shows", "object": "a bench",
                                    "attribution": "illustration", "quote": "shows a bench"}]}
            return read

    instance = tmp_path / "instance"
    instance.mkdir()
    data = fixture_pdf([text(b"work-) Tj 0 -16 Td (shop", y=250) + b" " + IMAGE])
    source, digest = make_source(tmp_path, content=data)
    roles, page_calls = PdfRoles(), []
    hold, hooks = describe_hold()
    with monkeypatch.context() as previous:
        previous.setattr(pdf_text.raw, "FPDFText_IsHyphen", lambda *args, **_: 0)
        with run_pdf(instance, roles, hooks) as old:
            old.submit(str(source), 0, "submit")
            assert hold.entered.wait(3)
            pending = old.get(digest, 0, "pending")
            base = pending["note"]
            assert "work\x02shop" in base["markdown"] and not pending["final"]
            assert page_calls == [(1, "mixed")] and roles.inputs == []
            row = old.store.item(digest)
            provenance = json.loads(row["provenance"])
            if case == "altered_base":
                # Recompute the hashes too: only a reconstruction of the actual base can expose this edit.
                base = door.door_steps._note(base["markdown"].replace("kind: pdf", "extra: field\nkind: pdf"))
                provenance["note_sha256"] = base["sha256"]
                old.store.db.execute("UPDATE items SET note=?, note_sha256=? WHERE sha256=?",
                                     (json.dumps(base), base["sha256"], digest))
            elif case == "altered_spans":
                provenance["spans"][0]["eligible"] = False
            elif case == "wrong_epoch":
                provenance["epoch"] += 1
            old.store.db.execute("UPDATE items SET provenance=? WHERE sha256=?", (json.dumps(provenance), digest))
            old.store.db.commit()
    if case == "changed_source":
        source.write_bytes(pdf("A different file."))
    elif case == "replaced_between_reads":
        read_legacy = door.door_steps.read_eligible_text

        def replace_then_read(*args, **options):
            replacement = source.with_suffix(".new")
            replacement.write_bytes(data)
            replacement.replace(source)
            return read_legacy(*args, **options)

        monkeypatch.setattr(door.door_steps, "read_eligible_text", replace_then_read)
    elif case == "model_refused":
        roles.refusal = "model_refused"
    with run_pdf(instance, roles) as resumed:
        final = resumed.get(digest, 5, "complete")
        assert final["final"] and final["epoch"] == pending["epoch"]
        assert page_calls == [(1, "mixed")]
        events = resumed.changes(0, 200, digest, "feed")["items"]
        assert [e["change"] for e in events].count("converted") == 1
        writes = [e["note_sha256"] for e in events if e["change"] == "note_written"]
        if case == "resume":
            assert final["reason"] == "described" and roles.inputs == [(digest, "work-shop")]
            assert "work-shop" in final["note"]["markdown"] and "\x02" not in final["note"]["markdown"]
            assert "The diagram shows a bench." in final["note"]["markdown"]
            section, = final["note"]["header"]["section_toc"].values()
            evidence = section["claims"][0]["evidence"]
            assert evidence["source"] == "page_model" and evidence["quote"] == "shows a bench"
            current_body = split_note(base["markdown"])[1].replace("work\x02shop", "work-shop").encode()
            assert current_body[evidence["start_byte"]:evidence["end_byte"]].decode() == evidence["quote"]
            assert writes == [base["sha256"], final["note"]["sha256"]]
        else:
            expected = {"changed_source": "source_changed", "replaced_between_reads": "source_changed",
                        "model_refused": "model_refused"}.get(case, "section_map_invalid")
            assert final["reason"] == expected and final["note"] == base and len(writes) == 1
            assert roles.inputs == ([(digest, "work-shop")] if case == "model_refused" else [])
            assert roles.reductions == []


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

META = {"media_kind": "audio", "container": "ogg", "audio_stream": 1, "duration_ms": DURATION}
OTHER = "f" * 64


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


class Model:
    """The fake provider: a swappable controlled answer, and every request kept."""

    def __init__(self, name):
        self.segments, self.plan, self.final = CASES[name]
        self.requests = 0

    def use(self, name):
        self.final = CASES[name][2]

    def ask(self, system, user, schema, timeout, **_):
        self.requests += 1
        fake = FakeModel([head_of(t) for _, _, t in self.segments], self.plan, self.final, None,
                         [t for _, _, t in self.segments])
        return fake.ask(system, user, schema, timeout)


@pytest.fixture
def model(monkeypatch):
    fake = Model("brief_typed")
    monkeypatch.setattr(guide._Dispatch, "ask", lambda self, system, user, schema, timeout, **_:
                        fake.ask(system, user, schema, timeout))
    return fake


def seed(tmp_path, *, describe_due=True, provenance=True, converted=True, name="brief_typed"):
    """A media item as the conversion leaves it: base note, provenance, description waiting."""
    tmp_path.mkdir(exist_ok=True)
    instance = tmp_path / "instance"
    instance.mkdir()
    source = tmp_path / "blob"
    source.write_bytes(b"fictional media bytes")
    digest = sha_bytes(source.read_bytes())
    wire = build_base(digest, source.stat().st_size, META, CASES[name][0])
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


def sha_bytes(data):
    return hashlib.sha256(data).hexdigest()


@contextmanager
def describing(instance, digest, hooks=None, **overrides):
    service = Door(instance, hooks, roles=overrides.pop("configured", None) or roles(digest, **overrides))
    service.start()
    try:
        yield service
    finally:
        service.close()


def feed(service, after=0):
    return service.changes(after, 1000, None, "feed")["items"]


def names(events):
    return [(event["change"], event.get("step")) for event in events]


def settle(service, digest):
    reply = service.get(digest, 30, "settle")
    assert reply["final"] is True, reply["stages"]
    return reply


def test_describe_only_replaces_the_guide_without_recognition_and_in_the_listed_events(tmp_path, model, caplog):
    instance, digest, base = seed(tmp_path)
    with describing(instance, digest) as service, caplog.at_level(logging.INFO, logger=door.logger.name):
        first = settle(service, digest)
        kept = first["note"]
        assert first["stages"]["describe"]["state"] == "done" and kept["header"]["speech_guide_version"] == 5
        before = feed(service)
        model.use("brief_untyped")
        reply = service.again(digest, 30, "again", step="describe")
        assert reply["again"] == {"from": first["epoch"], "outcome": "restarted", "step": "describe",
                                  "event": reply["epoch"]}
        assert reply["epoch"] > first["epoch"] and reply["final"] is True
        assert reply["stages"]["convert"]["state"] == "done" and "route" not in reply["stages"]["convert"]
        assert reply["stages"]["describe"]["state"] == "done"
        opening = feed(service, before[-1]["seq"])
        assert [(e["change"], e.get("step"), e.get("route"), e.get("outcome")) for e in opening] == [
            ("started_again", "describe", None, None), ("step_started", "convert", None, None),
            ("converted", None, None, None), ("note_written", None, None, None),
            ("step_finished", "convert", "reused", "done"),
            ("step_started", "describe", None, None), ("described", "describe", None, None),
            ("note_written", "describe", None, None), ("step_finished", "describe", None, "done")]
        assert opening[3]["note_sha256"] == kept["sha256"] and opening[0]["seq"] == reply["epoch"]
        assert opening[1]["unit"] == opening[4]["unit"] != opening[5]["unit"]
        assert all(e["epoch"] == reply["epoch"] for e in opening[1:])
        # The new guide replaced the kept one; the transcript did not change.
        assert reply["note"]["markdown"] != kept["markdown"]
        old, new = split_note(kept["markdown"])[0], reply["note"]["header"]
        assert (old["transcript_sha256"], old["timeline_sha256"]) == (new["transcript_sha256"], new["timeline_sha256"])
    text = [record.getMessage() for record in caplog.records]
    reused = [line for line in text if "[SPEECH_BASE_REUSED]" in line]
    assert len(reused) == 1 and f"from_epoch={first['epoch']}" in reused[0] and f"epoch={reply['epoch']}" in reused[0]
    assert f"unit={opening[1]['unit']}" in reused[0] and f"note_sha256={sha(base)}" in reused[0]
    assert any("[again][QUEUED]" in line and "step=describe" in line for line in text)
    assert not any("SPEECH_CORE_READY" in line or "SPEECH_RECOGNITION" in line for line in text)


def test_a_failed_description_keeps_the_earlier_note_byte_for_byte_with_the_reason(tmp_path, model):
    instance, digest, _ = seed(tmp_path)
    with describing(instance, digest) as service:
        first = settle(service, digest)
        model.final = lambda rows: {}  # an invalid answer: the description fails
        reply = service.again(digest, 30, "again", step="describe")
        assert reply["final"] is True and reply["note"] == first["note"]
        assert reply["stages"]["describe"]["state"] == "failed"
        assert reply["stages"]["describe"]["reason"] == "section_map_invalid"
        assert reply["stages"]["describe"]["model"] == first["note"]["header"]["enriched_by"]
        assert reply["stages"]["convert"]["state"] == "done"


class HoldSecond(Hold):
    """Let the first unit start, hold the second (the describe unit of the new epoch)."""

    def __init__(self):
        super().__init__()
        self.starts = 0

    def __call__(self, stopping):
        self.starts += 1
        if self.starts == 2:
            super().__call__(stopping)


def test_a_skip_after_the_epoch_opened_keeps_the_earlier_note_and_its_model(tmp_path, model):
    instance, digest, _ = seed(tmp_path)
    hold = HoldSecond()
    with describing(instance, digest, DoorHooks(post_start=hold)) as service:
        first = settle(service, digest)
        assert service.again(digest, 0, "again", step="describe")["again"]["step"] == "describe"
        assert hold.entered.wait(5)
        reply = service.get(digest, 0, "view")
        assert reply["final"] is False and reply["epoch"] > first["epoch"]
        # While the epoch runs: the new epoch, convert done, describe waiting, the earlier note.
        assert reply["stages"]["convert"]["state"] == "done" and reply["stages"]["describe"]["state"] == "waiting"
        assert reply["note"] == first["note"] and "model" not in reply["stages"]["describe"]
        service.roles = ModelRoles()  # the role goes off before the unit runs
        hold.released.set()
        done = settle(service, digest)
        assert done["stages"]["describe"] == {**done["stages"]["describe"], "state": "skipped",
                                              "reason": "model_not_configured",
                                              "model": first["note"]["header"]["enriched_by"]}
        assert done["note"] == first["note"]


def test_a_base_digest_that_no_longer_matches_fails_the_description_and_keeps_the_note(tmp_path, model):
    instance, digest, base = seed(tmp_path)
    store = DoorStore(instance)
    row = store.item(digest)
    wrong = json.loads(row["provenance"]) | {"note_sha256": OTHER}
    store.db.execute("UPDATE items SET provenance=?", (json.dumps(wrong),))
    store.db.commit()
    store.close()
    with describing(instance, digest) as service:
        # The first (ordinary) description already fails on the same check.
        failed = settle(service, digest)
        assert failed["stages"]["describe"]["reason"] == "media_timeline_invalid"
        assert failed["note"]["markdown"] == base
        reply = service.again(digest, 30, "again", step="describe")
        assert reply["stages"]["describe"]["reason"] == "media_timeline_invalid"
        assert reply["note"]["markdown"] == base and reply["stages"]["describe"].get("model") is None


# --- refusals: nothing queued, no new epoch ----------------------------------------------------------

def refused(service, digest, status, code, **kwargs):
    head = service.store.head()
    with pytest.raises(DoorError) as error:
        service.again(digest, 0, "refusal", step=kwargs.pop("step", "describe"))
    assert (error.value.status, error.value.code) == (status, code)
    assert service.store.head() == head and not service.queue and not service.restarts


@pytest.mark.parametrize(("overrides", "code"), [
    ({"configured": ModelRoles()}, "model_not_configured"),
    ({"MEMORY_OS_SPEECH_TEXT_ALLOWED_SHA256": OTHER}, "speech_text_not_authorized"),
    ({"MEMORY_OS_SPEECH_TEXT_ALLOWED_SHA256": OTHER + ",INVALID"}, "speech_authorization_invalid"),
    ({"MEMORY_OS_SPEECH_TEXT_ENDPOINT": "http://127.0.0.1:8167/other"}, "speech_recipient_mismatch"),
])
def test_a_description_that_would_not_run_is_refused_with_its_reason(tmp_path, model, overrides, code):
    instance, digest, _ = seed(tmp_path)
    with describing(instance, digest) as service:
        settle(service, digest)
        service.roles = running_roles(digest, overrides)
        refused(service, digest, 409, code)


def running_roles(digest, overrides):
    overrides = dict(overrides)
    return overrides.pop("configured", None) or roles(digest, **overrides)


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


def test_a_pdf_and_a_text_item_answer_that_the_step_is_not_supported(tmp_path, model):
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
        refused(service, pdf_digest, 422, "step_not_supported")
        refused(service, text_digest, 422, "step_not_supported")
        # The ordinary request still restarts them, with no step on the event.
        reply = service.again(pdf_digest, 30, "full")
        assert reply["again"]["step"] == "full" and reply["final"] is True
        assert [e.get("step") for e in feed(service) if e["change"] == "started_again"] == [None]


def test_an_unknown_step_is_a_usage_error_at_the_door(tmp_path, model):
    instance, digest, _ = seed(tmp_path)
    with describing(instance, digest) as service:
        settle(service, digest)
        refused(service, digest, 400, "usage", step="other")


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
        status, result = call(port, "POST", f"/v1/notes/{digest}/again", body=json.dumps({"step": "describe"}), **JSON)
        assert (status, result["errors"][0]["code"]) == (422, "step_not_supported")
        status, result = call(port, "POST", f"/v1/notes/{digest}/again", body=json.dumps({"step": "full"}), **JSON)
        assert status == 200 and result["again"]["step"] == "full"


# --- joining ----------------------------------------------------------------------------------------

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
        assert [e.get("step") for e in feed(service) if e["change"] == "started_again"] == [None]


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
        assert [e.get("step") for e in feed(service) if e["change"] == "started_again"] == [None]


def test_a_refusal_logs_its_reason_and_queues_nothing(tmp_path, model, caplog):
    instance, digest, _ = seed(tmp_path)
    with describing(instance, digest) as service, caplog.at_level(logging.INFO, logger=door.logger.name):
        settle(service, digest)
        service.roles = ModelRoles()
        refused(service, digest, 409, "model_not_configured")
    lines = [record.getMessage() for record in caplog.records if "[again]" in record.getMessage()]
    assert len(lines) == 1 and "[REFUSED]" in lines[0] and "step=describe" in lines[0]
    assert "reason=model_not_configured" in lines[0] and not any("QUEUED" in line for line in lines)


def test_an_interrupted_describe_unit_recovers_from_the_same_kept_note(tmp_path, model):
    instance, digest, _ = seed(tmp_path)
    hold = HoldSecond()
    with describing(instance, digest, DoorHooks(post_start=hold)) as service:
        first = settle(service, digest)
        service.again(digest, 0, "again", step="describe")
        assert hold.entered.wait(5)
    # The service stopped inside the new epoch's description unit; a fresh one resumes it.
    model.use("brief_untyped")
    with describing(instance, digest) as service:
        reply = settle(service, digest)
        assert reply["epoch"] > first["epoch"] and reply["stages"]["describe"]["state"] == "done"
        assert reply["note"]["markdown"] != first["note"]["markdown"]
        assert [e["change"] for e in feed(service)].count("started_again") == 1


# --- the kept note, the dropped restart, the order of refusals ----------------------------------------

def put_note(service, markdown):
    """Make `markdown` the current note, as an earlier description would have left it."""
    note = {"markdown": markdown, "header": split_note(markdown)[0], "sha256": sha(markdown)}
    service.store.db.execute(
        "UPDATE items SET note = ?, note_sha256 = ?, note_bytes = ?",
        (json.dumps(note, ensure_ascii=False), note["sha256"], len(markdown.encode())))
    service.store.db.commit()


def as_version_1(markdown):
    """The same guide written the way version 1 did: visible segment links, no Brief kinds."""
    note = read_note(markdown)
    lines = markdown.replace("speech_guide_version: 3", "speech_guide_version: 1").split("\n")
    for row in note.rows:
        marker = f"<!--mdfy-speech-{row.row_id}-->"
        links = " ".join(f"[§{o}](#speech-s{o})" for o in row.reached)
        for n, line in enumerate(lines):
            if line.endswith(marker):
                line = line.replace(f" {row.links} {marker}", f" {links} {marker}")
                lines[n] = line.replace(f"- **{row.kind}** ", "- ", 1) if row.row_id[0] == "b" else line
            if row.row_id[0] == "b" and row.kind and line.startswith(f'["guide","{row.row_id}","{row.kind}"'):
                lines[n] = line.replace(f'"{row.kind}"', "null", 1)
    return "\n".join(lines)


@pytest.mark.parametrize("version", [1, 2])
def test_a_kept_note_of_either_version_is_rebuilt_to_its_base_and_described_again(tmp_path, model, version):
    instance, digest, base = seed(tmp_path)
    with describing(instance, digest) as service:
        first = settle(service, digest)
        kept = first["note"]["markdown"]
        if version == 1:
            kept = as_version_1(as_version_3(kept))
            assert read_note(kept).version == 1
            put_note(service, kept)
        else:
            # A guide without fact rows is the same bytes under version 2, which stays a readable note.
            kept = as_version_3(kept).replace("speech_guide_version: 3", "speech_guide_version: 2")
            assert read_note(kept).version == 2
            put_note(service, kept)
        model.use("brief_untyped")
        before = feed(service)[-1]["seq"]
        reply = service.again(digest, 30, "again", step="describe")
        assert reply["stages"]["describe"]["state"] == "done" and reply["note"]["markdown"] != kept
        assert reply["note"]["header"]["speech_guide_version"] == 5
        assert [e for e in feed(service, before) if e["change"] == "note_written"][0]["note_sha256"] == sha(kept)


def test_a_failed_describe_only_restart_keeps_a_version_2_note_byte_for_byte(tmp_path, model):
    instance, digest, base = seed(tmp_path)
    with describing(instance, digest) as service:
        kept = as_version_3(settle(service, digest)["note"]["markdown"]).replace(
            "speech_guide_version: 3", "speech_guide_version: 2")
        put_note(service, kept)
        model.final = lambda rows: {}  # an invalid final answer: the description fails
        reply = service.again(digest, 30, "again", step="describe")
        assert reply["stages"]["describe"]["state"] == "failed"
        assert reply["stages"]["describe"]["reason"] == "section_map_invalid"
        assert reply["note"]["markdown"] == kept and "speech_guide_version: 2" in kept


@pytest.mark.parametrize("version", [1, 2])
def test_a_kept_note_whose_rebuilt_base_does_not_match_its_provenance_fails_closed(tmp_path, model, version):
    instance, digest, base = seed(tmp_path)
    with describing(instance, digest) as service:
        first = settle(service, digest)
        kept = as_version_3(first["note"]["markdown"])
        kept = as_version_1(kept) if version == 1 else kept.replace("speech_guide_version: 3", "speech_guide_version: 2")
        put_note(service, kept)
        row = service.store.item(digest)
        wrong = json.loads(row["provenance"]) | {"note_sha256": OTHER}
        service.store.db.execute("UPDATE items SET provenance = ?", (json.dumps(wrong),))
        service.store.db.commit()
        requests = model.requests
        reply = service.again(digest, 30, "again", step="describe")
        assert reply["stages"]["describe"]["state"] == "failed"
        assert reply["stages"]["describe"]["reason"] == "media_timeline_invalid"
        assert reply["note"]["markdown"] == kept and model.requests == requests  # nothing was dispatched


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


def test_a_non_media_item_is_refused_even_while_a_restart_is_pending(tmp_path, model):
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
        with pytest.raises(DoorError) as error:
            service.again(digest, 0, "describe", step="describe")
        assert (error.value.status, error.value.code) == (422, "step_not_supported")
        hold.released.set()
        settle(service, digest)


def test_a_full_request_during_a_describe_only_epoch_runs_after_its_description(tmp_path, model):
    instance, digest, _ = seed(tmp_path)
    hold = HoldSecond()
    with describing(instance, digest, DoorHooks(post_start=hold)) as service:
        first = settle(service, digest)
        service.again(digest, 0, "describe", step="describe")
        assert hold.entered.wait(5)
        full = service.again(digest, 0, "full")
        assert full["again"]["step"] == "full" and full["final"] is False
        model.use("brief_untyped")
        hold.released.set()
        settle(service, digest)
        wait = 0
        while len([e for e in feed(service) if e["change"] == "started_again"]) < 2 and wait < 100:
            service.get(digest, 1, "poll")
            wait += 1
        changes = [(e["change"], e.get("step")) for e in feed(service) if e["change"] in {"started_again", "described"}]
        # The description of the describe-only epoch finished, then the full restart began.
        assert changes[-3:] == [("started_again", "describe"), ("described", "describe"), ("started_again", None)] \
            or changes[-2:] == [("described", "describe"), ("started_again", None)]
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


def budget_clock(monkeypatch, describe, *, check):
    """Make the worker's `check`-th clock reading after `describe` returns land past the description budget."""
    import threading

    real_clock = door.monotonic
    state = {"calls": 0, "armed": False}

    def armed(*args):
        result = describe(*args)
        state["armed"] = True
        return result

    def clock():
        if state["armed"] and threading.current_thread().name == "door-worker":
            state["calls"] += 1
            if state["calls"] == check:
                return real_clock() + door.door_steps.DESCRIBE_SECONDS + 1
        return real_clock()

    monkeypatch.setattr(door.door_steps, "describe", armed)
    monkeypatch.setattr(door, "monotonic", clock)


def test_a_model_budget_failure_after_the_model_answered_names_no_model_for_media_in_an_ordinary_epoch(
        tmp_path, model, monkeypatch):
    instance, digest, base = seed(tmp_path)
    # The fourth reading is the budget check that follows the commit-time checks of a media unit.
    budget_clock(monkeypatch, door.door_steps.describe, check=4)
    with describing(instance, digest) as service:
        reply = settle(service, digest)
    assert (reply["stages"]["describe"]["state"], reply["stages"]["describe"]["reason"]) == ("failed", "model_budget")
    assert "model" not in reply["stages"]["describe"]  # the base is the note returned
    assert reply["note"]["markdown"] == base


def test_a_model_budget_failure_after_the_model_answered_still_names_its_model_for_a_pdf(tmp_path, monkeypatch):
    source, digest = make_source(tmp_path)
    instance = tmp_path / "instance"
    instance.mkdir()

    def answered(item, *_):
        return door.door_steps.StepResult("done", "described", {"markdown": "---\n---\n\nx", "header": {},
                                                               "sha256": "0" * 64}, model="text-fixture")

    budget_clock(monkeypatch, answered, check=2)  # after the duration reading, the budget check
    configured = ModelRoles(text_role=Role("text-fixture", "http://127.0.0.1:1", ""))
    with describing(instance, digest, configured=configured) as service:
        service.submit(str(source), 30, "pdf")
        reply = settle(service, digest)
    assert (reply["stages"]["describe"]["state"], reply["stages"]["describe"]["reason"]) == ("failed", "model_budget")
    assert reply["stages"]["describe"]["model"] == "text-fixture"
