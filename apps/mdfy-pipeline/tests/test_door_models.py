"""Durable description scheduling, results and restart against the real Door store."""

import json
import sqlite3
from contextlib import closing, contextmanager

import pytest

from memory_os.door import Door, DoorHooks
from memory_os.model_roles import ModelError
from test_door import Hold, make_source
from test_reader import SENTENCE


class TextRole:
    page = None
    text = "fictional.text"

    def __init__(self, refusal=None):
        self.refusal = refusal
        self.inputs = []
        self.reductions = []

    def authorized_text_role(self, digest):
        self.digest = digest
        return self

    def ask(self, _system, user, schema, _timeout, **_):
        rows = [json.loads(line) for line in user.splitlines()]
        if "sections" in schema["properties"]:
            text = "".join(entry["text"] for entry in rows)
            self.inputs.append((self.digest, text))
            if self.refusal:
                raise ModelError(self.refusal)
            return {"sections": [{"start": 1, "title": "Fictional archive", "summary": "A fictional item.",
                                  "keywords": [text.split()[0]], "credits": [], "claims": []}]}
        self.reductions.append((self.digest, rows))
        return {
            "doc_type": "note", "topic": "Fictional classifier---", "summary": "A fictional item.",
            "tags": ["example"], "people": [], "organizations": [], "places": [],
        }



@contextmanager
def running(instance, role=None, hooks=None):
    door = Door(instance, hooks, roles=role)
    door.start()
    try:
        yield door
    finally:
        door.close()


def describe_hold():
    hold = Hold()
    converted = False

    def after_start(stopping):
        nonlocal converted
        if converted:
            hold(stopping)
        converted = True

    return hold, DoorHooks(post_start=after_start)


@pytest.mark.parametrize(("role_present", "legacy_visuals"), [(True, False), (True, True), (False, False)])
def test_description_resume_keeps_base_and_uses_fresh_unit_in_same_epoch(tmp_path, role_present, legacy_visuals):
    instance = tmp_path / "instance"
    instance.mkdir()
    source, digest = make_source(tmp_path)
    roles = TextRole()
    hold, hooks = describe_hold()

    with running(instance, roles, hooks) as door:
        assert door.status("status")["models"] == {"text": True, "page": False, "flag": False}
        door.submit(str(source), 0, "submit")
        assert hold.entered.wait(3)
        base = door.get(digest, 0, "pending")
        assert not base["final"] and base["stages"]["describe"]["state"] == "waiting"
        assert base["stages"]["convert"]["state"] == "done"
        assert base["workers"][0]["step"] == "describe"
        assert door.status("status")["not_final"] == 1
        original_events = door.changes(0, 200, digest, "feed")["items"]
        assert original_events[-1]["step"] == "describe"
        assert roles.inputs == []

    if legacy_visuals:
        with closing(sqlite3.connect(instance / "door.sqlite3")) as db, db:
            provenance = json.loads(db.execute("SELECT provenance FROM items").fetchone()[0])
            del provenance["visual_evidence"]
            db.execute("UPDATE items SET provenance = ?", (json.dumps(provenance),))

    with running(instance, roles if role_present else None) as door:
        final = door.get(digest, 3, "complete")
        assert final["final"] and final["epoch"] == base["epoch"] == 0
        assert door.status("status")["not_final"] == 0
        events = door.changes(0, 200, digest, "feed")["items"]
        assert events[:len(original_events)] == original_events
        recovered = events[len(original_events):]
        assert recovered[0]["step"] == recovered[-1]["step"] == "describe"
        assert recovered[0]["unit"] == recovered[-1]["unit"] != original_events[-1]["unit"]
        if role_present:
            assert roles.inputs == [(digest, SENTENCE)]
            assert final["reason"] == "described"
            assert final["stages"]["describe"]["model"] == roles.text
            assert final["note"]["header"]["topic"] == "Fictional classifier---"
            assert f"\n{SENTENCE}\n" in final["note"]["markdown"]
            header = final["note"]["header"]
            assert header["section_map_version"] == 1
            assert list(header["section_toc"]) == ["mdfy-smap-0-1"]
            assert roles.reductions == [(digest, [{
                "id": "mdfy-smap-0-1", "title": "Fictional archive", "summary": "A fictional item.",
                "keywords": [SENTENCE.split()[0]], "eligible_bytes": len(SENTENCE), "local_bytes": 1,
            }])]
            assert recovered[-2]["note_sha256"] == final["note"]["sha256"]
            assert [event["change"] for event in recovered] == [
                "step_started", "described", "note_written", "step_finished",
            ]
        else:
            assert roles.inputs == []
            assert final["reason"] == "model_not_configured"
            assert final["note"] == base["note"]
            assert [event["change"] for event in recovered] == [
                "step_started", "description_skipped", "step_finished",
            ]

        restarted = door.again(digest, 3, "explicit")
        assert restarted["final"] and restarted["epoch"] > final["epoch"]
        assert restarted["again"]["event"] == restarted["epoch"]
        assert restarted["reason"] == ("described" if role_present else "model_not_configured")
        restarted_events = door.changes(events[-1]["seq"], 200, digest, "fresh")["items"]
        assert restarted_events[0]["change"] == "started_again"
        assert restarted_events[1]["step"] == "convert"
        assert restarted_events[1]["unit"] != original_events[1]["unit"]


def test_failed_description_preserves_base_and_damaged_source_never_dispatches(tmp_path):
    instance = tmp_path / "instance"
    instance.mkdir()
    source, digest = make_source(tmp_path)
    damaged, _ = make_source(tmp_path, "bad", b"%PDF-1.4\nfictional malformed input")
    role = TextRole("model_refused")
    with running(instance, role) as door:
        item = door.submit(str(source), 3, "submit")
        assert item["final"] and item["state"] == "failed" and item["stage"] == "describe"
        assert item["stages"]["describe"]["model"] == role.text
        assert item["review"] == ["model_refused"]
        assert "enriched_by" not in item["note"]["header"]
        events = door.changes(0, 200, digest, "feed")["items"]
        assert [event["change"] for event in events[-3:]] == [
            "step_started", "description_failed", "step_finished",
        ]
        assert events[-1]["reason"] == "model_refused"
        malformed = door.submit(str(damaged), 3, "damaged")
        assert malformed["reason"] == "malformed_pdf" and malformed["note"] is None
        assert role.inputs == [(digest, SENTENCE)]


def test_description_reverifies_source_before_dispatch(tmp_path):
    instance = tmp_path / "instance"
    instance.mkdir()
    source, digest = make_source(tmp_path)
    hold, hooks = describe_hold()
    role = TextRole()
    with running(instance, role, hooks) as door:
        door.submit(str(source), 0, "submit")
        assert hold.entered.wait(3)
        base = door.get(digest, 0, "pending")["note"]
        source.unlink()
        hold.released.set()
        final = door.get(digest, 3, "complete")
        assert final["final"] and final["reason"] == "source_missing"
        assert final["note"] == base and role.inputs == []
        assert "model" not in final["stages"]["describe"]


def test_upgrade_schema_one_preserves_final_no_model_note(tmp_path):
    instance = tmp_path / "instance"
    instance.mkdir()
    source, digest = make_source(tmp_path)
    with running(instance) as door:
        legacy = door.submit(str(source), 3, "submit")
        events = door.changes(0, 200, digest, "feed")["items"]
    with closing(sqlite3.connect(instance / "door.sqlite3")) as db, db:
        for index in ("due_convert", "due_describe", "failed_convert", "failed_describe"):
            db.execute(f"DROP INDEX {index}")  # the status indexes of this version, which an old file lacks
        for column in ("note_sha256", "note_bytes", "previous_note_sha256", "convert_pages", "convert_model", "describe",
                       "describe_reason", "describe_at", "describe_model", "provenance", "legacy_description"):
            db.execute(f"ALTER TABLE items DROP COLUMN {column}")
        db.execute("PRAGMA user_version = 1")

    role = TextRole()
    with running(instance, role) as door:
        upgraded = door.get(digest, 0, "legacy")
        assert upgraded["final"] and upgraded["reason"] == "not_described"
        assert upgraded["note"] == legacy["note"]
        assert door.changes(0, 200, digest, "feed")["items"] == events
        assert door.status("status")["schema_version"] == 7
        assert role.inputs == []


def test_scan_describes_the_recovered_text_without_repeating_page_reading(tmp_path):
    from memory_os.notes import split_note
    from test_pdf_routes import HIDDEN, IMAGE, fixture_pdf, text

    transcription = "Échelle du scan : 683."

    class PageAndText(TextRole):
        page = "fictional.page"
        allowed_digest = None

        def __init__(self):
            super().__init__()
            self.page_calls = []

        def page_reader(self, digest):
            def read(number, png, mode):
                assert png.startswith(b"\x89PNG\r\n\x1a\n")
                self.page_calls.append((digest, number, mode))
                return transcription

            return read

    instance = tmp_path / "instance"
    instance.mkdir()
    source, digest = make_source(tmp_path, content=fixture_pdf([text(HIDDEN, mode=3) + b" " + IMAGE]))
    role = PageAndText()
    with running(instance, role) as door:
        item = door.submit(str(source), 3, "submit-scan")
        assert item["final"] and item["state"] == "done" and item["reason"] == "described"
        assert item["stages"]["convert"]["model"] == role.page
        assert item["stages"]["convert"]["pages"]["scan"] == 1
        assert item["stages"]["convert"]["pages"]["model_read"] == 1
        assert item["stages"]["describe"]["model"] == role.text
        assert role.page_calls == [(digest, 1, "scan")]
        assert role.inputs == [(digest, transcription)]
        assert len(role.reductions) == 1
        header, marked = split_note(item["note"]["markdown"])
        section, = header["section_toc"].values()
        assert section["eligible_bytes"] == len(transcription.encode())
        assert section["local_bytes"] == 1
        assert section["keywords"] == ["Échelle"]
        assert section["claims"] == [] and "facts" not in section
        assert "\n## Contents\n" in marked and f"\n{transcription}\n" in marked
        events = door.changes(0, 200, digest, "feed")["items"]
        assert [event["change"] for event in events[-4:]] == [
            "step_started", "described", "note_written", "step_finished",
        ]


@pytest.mark.parametrize("preupgrade", [False, True])
def test_pending_description_without_provenance(tmp_path, preupgrade):
    instance = tmp_path / "instance"
    instance.mkdir()
    source, digest = make_source(tmp_path)
    hold, hooks = describe_hold()
    role = TextRole()
    with running(instance, role, hooks) as door:
        door.submit(str(source), 0, "submit")
        assert hold.entered.wait(3)
        base = door.get(digest, 0, "pending")["note"]

    with closing(sqlite3.connect(instance / "door.sqlite3")) as db, db:
        if preupgrade:
            db.execute("ALTER TABLE items DROP COLUMN provenance")
            db.execute("ALTER TABLE items DROP COLUMN legacy_description")
            db.execute("PRAGMA user_version = 2")
        else:
            db.execute("UPDATE items SET provenance = NULL")

    with running(instance, role) as door:
        result = door.get(digest, 3, "final")
        assert result["reason"] == ("section_map_unavailable" if preupgrade else "section_map_invalid")
        assert result["note"] == base
        assert role.inputs == role.reductions == []
        restarted = door.again(digest, 3, "again")
        assert restarted["reason"] == "described"
        assert restarted["epoch"] != result["epoch"]


def test_visual_phrase_matching_native_phrase_cannot_become_eligible(tmp_path):
    from test_pdf_routes import IMAGE, fixture_pdf, text

    class MixedRole(TextRole):
        page = "fictional.page"

        def page_reader(self, _digest):
            return lambda *_: "One native term is mentioned by the drawing."

    instance = tmp_path / "instance"
    instance.mkdir()
    source, digest = make_source(tmp_path, content=fixture_pdf([text(b"native term") + b" " + IMAGE]))
    hold, hooks = describe_hold()
    role = MixedRole()
    with running(instance, role, hooks) as door:
        door.submit(str(source), 0, "submit")
        assert hold.entered.wait(3)
        base = door.get(digest, 0, "pending")["note"]

    with closing(sqlite3.connect(instance / "door.sqlite3")) as db, db:
        provenance = json.loads(db.execute("SELECT provenance FROM items").fetchone()[0])
        body = base["markdown"].split("\n---\n\n", 1)[1].encode()
        start = body.rindex(b"native term")
        end = start + len(b"native term")
        provenance["spans"] = [
            {"start_byte": 0, "end_byte": start, "page": 1, "eligible": False},
            {"start_byte": start, "end_byte": end, "page": 1, "eligible": True},
            {"start_byte": end, "end_byte": len(body), "page": 1, "eligible": False},
        ]
        db.execute("UPDATE items SET provenance = ?", (json.dumps(provenance),))

    with running(instance, role) as door:
        result = door.get(digest, 3, "final")
        assert result["reason"] == "section_map_invalid"
        assert result["note"] == base
        assert role.inputs == role.reductions == []


def test_source_disappearing_after_discovery_prevents_reduction(tmp_path):
    instance = tmp_path / "instance"
    instance.mkdir()
    source, digest = make_source(tmp_path)

    class VanishingSource(TextRole):
        def ask(self, system, user, schema, timeout, **_):
            result = super().ask(system, user, schema, timeout)
            source.unlink()
            return result

    role = VanishingSource()
    with running(instance, role) as door:
        result = door.submit(str(source), 3, "submit")
        assert result["reason"] == "source_missing"
        assert result["note"]["markdown"].endswith(f"\n{SENTENCE}\n")
        assert role.inputs == [(digest, SENTENCE)]
        assert role.reductions == []


def test_failed_reduction_leaves_verified_conversion(tmp_path):
    instance = tmp_path / "instance"
    instance.mkdir()
    source, digest = make_source(tmp_path)

    class InvalidReduction(TextRole):
        def ask(self, system, user, schema, timeout, **_):
            result = super().ask(system, user, schema, timeout)
            if "sections" not in schema["properties"]:
                del result["summary"]
            return result

    role = InvalidReduction()
    with running(instance, role) as door:
        result = door.submit(str(source), 3, "submit")
        assert result["reason"] == "section_map_invalid"
        events = door.changes(0, 200, digest, "feed")["items"]
        writes = [event for event in events if event["change"] == "note_written"]
        assert len(writes) == 1 and writes[0]["note_sha256"] == result["note"]["sha256"]
        assert "section_toc" not in result["note"]["header"]
        assert role.inputs and role.reductions


def test_oversized_compact_tuple_preserves_base_note_and_reprocesses(tmp_path, monkeypatch):
    from memory_os.description import TYPE_SCHEMA
    from memory_os.model_roles import Role
    from memory_os.text_fragments import FRAGMENT_SCHEMA
    from memory_os.text_synthesis import FINAL_SCHEMA
    from test_text_route import TEXT_ROLE, discovered, synthesized

    instance = tmp_path / "instance"
    instance.mkdir()
    sentence = "The charter preserves both agreed routes."
    source, digest = make_source(tmp_path, name="fictional.txt", content=sentence.encode())
    oversized = True

    def ask(role, system, user, schema, timeout, **_):
        if schema == FRAGMENT_SCHEMA:
            claim = {
                "subject": "松" * 150, "relation": "山" * 150, "object": "岩" * 390,
                "quote": sentence, "attribution": "The charter",
            }
            return discovered("Charter", "Two routes.", sentence, claims=[claim] if oversized else [])
        if schema == TYPE_SCHEMA:  # the type request (SPEC-071)
            return {"meeting_record": {"gathering": [], "people": [], "date": []}, "doc_type": "article"}
        if schema == FINAL_SCHEMA:
            return synthesized([json.loads(line) for line in user.splitlines()])
        assert "overview" in schema["properties"] and "concepts" in schema["properties"]
        return {"chapters": [], "overview": [], "outcomes": [], "concepts": [], "catalog": None}

    monkeypatch.setattr(Role, "ask", ask)
    hold, hooks = describe_hold()
    with running(instance, TEXT_ROLE, hooks) as door:
        door.submit(str(source), 0, "submit", format="text", expected_sha256=digest)
        assert hold.entered.wait(3)
        base = door.get(digest, 0, "base")
        hold.released.set()
        failed = door.get(digest, 3, "oversized")
        assert failed["final"] and failed["reason"] == "section_map_limit"
        assert failed["stages"]["describe"]["state"] == "failed"
        assert failed["note"] == base["note"]
        events = door.changes(0, 200, digest, "feed")["items"]
        assert sum(event["change"] == "note_written" for event in events) == 1

        oversized = False
        recovered = door.again(digest, 3, "reprocess")
        assert recovered["final"] and recovered["epoch"] > failed["epoch"]
        assert recovered["note"]["header"]["section_map_version"] == 6
        assert recovered["note"]["sha256"] != base["note"]["sha256"]
