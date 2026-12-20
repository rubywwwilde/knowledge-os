"""Claim evidence follows the selected rendering, independent of the extraction answer."""

import hashlib
import json

import pytest

from extraction_support import StubReader, answer, link, make_note, obj, value
from test_extraction_run import CID1, CID2, env, hand_off, run_note  # noqa: F401


def extract(env, text, *, actor="Nora", quote=None, written=None, cid=CID1, file="F", epoch=1, modified="2030-04-01T01:02:03Z"):
    reader = StubReader()
    source = make_note(reader, f"{file}.{epoch}", text, people=[actor])
    words = quote or text
    items = [obj("a", "person", actor, words), obj("t", "task", "Submit report", words),
             link("l", "assigned_to", "t", "a", words)]
    if written:
        items.append(value("v", "t", "due_date", written, words))
    params, outcome = run_note(env, reader, source, cid, epoch, [answer(*items)], file=file, modified=modified)
    assert outcome.result == "handoff"
    hand_off(env, params, outcome)
    record = json.loads(env.store.one("SELECT draft_json FROM draft_drafts WHERE run=?", (outcome.run,))["draft_json"])
    return record["claimEvidence"], reader.notes[source]["source"], source


def test_same_name_is_local_to_a_source_and_does_not_assign_another_files_task(env):
    text = "Nora will submit report."
    first, _, _ = extract(env, text)
    assert any(f["relation"] == "assigned_to" for f in first["facts"])
    second, _, _ = extract(env, text, cid=CID2, file="other")
    assert not any(f["relation"] == "assigned_to" for f in second["facts"])
    assert any(r["reason"] == "identity_uncertain" and r["alternatives"] for r in second["review"])
    people = env.store.q("SELECT lake_id FROM idx_objects WHERE name='Nora'")
    assert len({p["lake_id"] for p in people}) == 2
    assert len(env.store.q("SELECT key FROM asrt_assertions WHERE relation_key='assigned_to'")) == 1


@pytest.mark.parametrize("year", ["", " 2029"])
def test_actor_speaker_and_literal_date(env, year):
    written = "15 May" + year
    words = f"Nora will submit report by {written}."
    data, raw, note = extract(env, "Встреча\n\nEvan: " + words, quote=words, written=written)
    claims = {f["relation"]: f for f in data["facts"]}
    due = claims["due_date"]
    assert claims["assigned_to"]["evidence"]["actor"] == "Nora"
    for fact in claims.values():
        ev = fact["evidence"]
        row = env.store.one("SELECT * FROM asrt_assertions WHERE key=?", (fact["key"],))
        assert row["unit"] == ev["unit"] == "fragment:2"
        assert row["quote"] == ev["quote"] == raw[ev["start"]:ev["end"]].decode() == words
        assert ev["fileId"] == row["file"] == "F" and ev["epoch"] == row["note_epoch"] == 1
        assert ev["contentId"] == CID1 and ev["noteContentId"] == "sha256:" + hashlib.sha256(note).hexdigest()
        assert ev["speaker"] == "Evan" and ev["byteSpace"] == "body"
    date = due["evidence"]["dates"][0]
    assert date["written"] == written and date["inferred"] is (not year)
    assert date["reference"] == "2030-04-01" and date["rule"] == "modified_time_weak"
    assert date["resolved"] == ("2029-05-15" if year else "2030-05-15")


@pytest.mark.parametrize("text, actor, quote", [
    ("Nora will submit report.\n\nNora will submit report.", "Nora", "Nora will submit report."),
    ("Evan: Nora will submit report.", "Evan", None),
    ("Evan: We will submit report.", "Evan", None),
    ("Nora: I suggest we submit report.", "Nora", None),
    ("Nora refused to submit report.", "Nora", None),
    ("Nora said: “I will submit report.”", "Nora", "I will submit report."),
    ("Nora may submit report.", "Nora", None),
])
def test_ambiguous_or_unsupported_assignments_are_withheld(env, text, actor, quote):
    data, _, _ = extract(env, text, actor=actor, quote=quote)
    assert not any(f["relation"] == "assigned_to" for f in data["facts"])
    assert not env.store.q("SELECT key FROM asrt_assertions WHERE relation_key='assigned_to'")
    assert data["review"]


@pytest.mark.parametrize("actor,expected", [("Nora", False), ("Evan", True)])
@pytest.mark.parametrize("words", [
    "Nora refused to submit report, but Evan accepted the task.",
    "Evan accepted the task, but Nora refused to submit report.",
    "Nora asked Evan to submit report.",
])
def test_one_proposed_link_cannot_borrow_another_actors_acceptance(env, actor, expected, words):
    data, _, _ = extract(env, words, actor=actor)
    assert any(f["relation"] == "assigned_to" for f in data["facts"]) is expected


def test_corrected_date_keeps_literal_history_and_same_year_inference_changes_only_its_reference(env):
    first, _, _ = extract(env, "Nora will submit report by 15 May.", written="15 May")
    second, _, _ = extract(env, "Nora will submit report by 18 May.", written="18 May", epoch=2, modified="2032-03-01T00:00:00Z")
    days = [next(f["evidence"]["dates"][0] for f in data["facts"] if f["relation"] == "due_date")
            for data in (first, second)]
    assert [(d["written"], d["resolved"], d["uncertain"]) for d in days] == [
        ("15 May", "2030-05-15", True), ("18 May", "2032-05-18", True)]
    assert len(env.store.q("SELECT * FROM draft_drafts WHERE status='complete'")) == 2


def test_conflicting_deadlines_are_visible_for_review_while_assignment_survives(env):
    reader = StubReader()
    one = "Nora will submit report by 16 June."
    two = "The other deadline for the report is 19 June."
    raw = make_note(reader, "draft", one + "\n\n" + two)
    payload = answer(obj("p", "person", "Nora", one), obj("t", "task", "Submit report", one),
                     link("a", "assigned_to", "t", "p", one), value("d", "t", "due_date", "16 June", one),
                     value("e", "t", "due_date", "19 June", two))
    params, outcome = run_note(env, reader, raw, CID1, 1, [payload])
    hand_off(env, params, outcome)
    doc = json.loads(env.store.one("SELECT draft_json FROM draft_drafts")["draft_json"])["claimEvidence"]
    assert [f["relation"] for f in doc["facts"]] == ["assigned_to"]
    assert [r["reason"] for r in doc["review"]] == ["date_conflict", "date_conflict"]
    assert all(r["alternatives"] == ["16 June", "19 June"] for r in doc["review"])


def test_new_epoch_does_not_refresh_the_previous_keys_evidence(env):
    text = "Nora will submit report."
    before, _, _ = extract(env, text)
    old = next(f for f in before["facts"] if f["relation"] == "assigned_to")
    current, _, _ = extract(env, text, epoch=2)
    assert not any(f["key"] == old["key"] for f in current["facts"])
    assert env.store.one("SELECT note_epoch FROM asrt_assertions WHERE key=?", (old["key"],))["note_epoch"] == 1
