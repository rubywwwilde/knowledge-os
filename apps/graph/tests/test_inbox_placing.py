"""Proposals reach the inbox: keys, clustering across notes, suppression of rejected entries, joins through merges, instances with
their level, and the run summary naming them (SPEC-074 slice 3; AC-6 and AC-8, injected halves, the store read with SQL)."""

import json

import pytest

from kos_graph import fault
from kos_graph.extraction.index import ObjectIndex
from kos_graph.inbox import place, read

from extraction_support import StubReader, link, make_note, obj
from helpers import Env, work_ext
from staged_support import add_decision, add_entry, hand_off, links, proposal, roots, staged_note, subtype, subtypes

C1, C2, C3, C4 = ("sha256:" + c * 64 for c in "1234")


@pytest.fixture
def env(tmp_path):
    e = Env(tmp_path, extra_registry=[work_ext(tmp_path)], level=4)
    with e.store.tx():
        ObjectIndex(e.store).add_object("person", "Берик Нурланов", ["я"], run=None, owner=True)
    return e


@pytest.fixture(autouse=True)
def _fault():
    fault.arm(None)


def note_with(reader, seed, *sentences):
    return make_note(reader, seed, "# Заметка\n\n" + "\n\n".join(sentences), doc_type="note")


def run_with(env, reader, cid, seed, sentence, type_name, proposal_name, *, level="root", extra=(), items=(), definition="d",
             handoff=True):
    raw = note_with(reader, seed, sentence)
    answers = {"roots": roots(obj("i", type_name, "Тихий совет", sentence), proposal("tp", level, proposal_name, definition, sentence),
                              *items),
               "links": links(*extra)}
    p, outcome = staged_note(env, reader, raw, cid, answers)
    assert outcome.result == "handoff"
    if handoff:
        hand_off(env, p, outcome)
    return p, outcome


def entries(env):
    return env.store.q("SELECT * FROM inbox_entries ORDER BY entry_id")


def test_a_proposal_that_fits_no_type_makes_a_pending_entry_with_its_instance_quote_unit_range_and_anchor(env):
    reader = StubReader()
    q = "Тихий совет собрался в среду."
    p, outcome = run_with(env, reader, C1, "a", q, "tp", "Понятие")
    [e] = entries(env)
    assert (e["entry_id"], e["kind"], e["level"], e["parent"], e["name"], e["status"], e["origin"]) == (
        "P-0001", "object_type", "root", None, "Понятие", "pending", "model")
    assert (e["normalised"], e["latin_key"]) == ("понятие", "poniatie") and e["stem_key"] and e["created_run"] == outcome.run
    assert [f["form"] for f in env.store.q("SELECT form FROM inbox_forms")] == ["Понятие"]
    [i] = env.store.q("SELECT * FROM inbox_instances")
    assert (i["entry_id"], i["kind"], i["level"], i["written"], i["quote"], i["quote_found"], i["unit"], i["anchor"]) == (
        "P-0001", "object", "root", 0, q, 1, "fragment:2", "f2")
    assert i["note_content_id"].startswith("sha256:") and i["content_id"] == C1 and i["item_key"] == "r.i" and i["name"] == "Тихий совет"
    assert (i["byte_start"], i["byte_end"]) == tuple(json.loads(env.store.one("SELECT draft_json FROM draft_drafts")["draft_json"])
                                                     ["items"][0]["byte_range"])
    [pr] = env.store.q("SELECT * FROM inbox_proposals")
    assert (pr["entry_id"], pr["outcome"], pr["item_key"], pr["content_id"], pr["resolved_to"]) == ("P-0001", "new", "r.tp", C1, None)
    draft = json.loads(env.store.one("SELECT draft_json FROM draft_drafts")["draft_json"])
    assert draft["proposals"][0]["entry"] == "P-0001" and draft["proposals"][0]["outcome"] == "new"
    assert {i["id"]: i.get("entry") for i in draft["items"] if i["kind"] in ("object", "type_proposal")}["i"] == "P-0001"
    assert env.store.one("SELECT entry FROM draft_items WHERE item_id='r.i'")["entry"] == "P-0001"
    assert not [o for o in outcome.batch["objects"] if o.get("name") == "Тихий совет"]       # no object, no claim


def test_proposals_of_other_case_number_and_script_form_cluster_into_one_entry_across_notes(env, capsys):
    reader = StubReader()
    run_with(env, reader, C1, "a", "Тихий совет собрался в среду.", "tp", "Понятия")
    run_with(env, reader, C2, "b", "Тихий совет собрался в четверг.", "tp", "понятие")
    run_with(env, reader, C3, "c", "Тихий совет собрался в пятницу.", "tp", "Concepts")
    run_with(env, reader, C4, "d", "Тихий совет собрался в субботу.", "tp", "Concept")
    rows = entries(env)
    assert [r["name"] for r in rows] == ["Понятия", "Concepts"]
    assert [f["form"] for f in env.store.q("SELECT form FROM inbox_forms WHERE entry_id='P-0001' ORDER BY rowid")] == ["Понятия", "понятие"]
    assert [f["form"] for f in env.store.q("SELECT form FROM inbox_forms WHERE entry_id='P-0002' ORDER BY rowid")] == ["Concepts", "Concept"]
    assert [(p["entry_id"], p["outcome"]) for p in env.store.q("SELECT * FROM inbox_proposals ORDER BY proposal_id")] == [
        ("P-0001", "new"), ("P-0001", "joined"), ("P-0002", "new"), ("P-0002", "joined")]
    assert read.counts(env.store) == {"P-0001": (2, 2), "P-0002": (2, 2)}
    assert "PROPOSALS_FOUND" in capsys.readouterr().err


def test_an_object_typed_by_a_pending_name_joins_that_entry_without_a_proposal_item(env):
    reader = StubReader()
    run_with(env, reader, C1, "a", "Тихий совет собрался в среду.", "tp", "Понятие")
    raw = note_with(reader, "b", "Тихий совет собрался в четверг.")
    answers = {"roots": roots(obj("i", "понятие", "Тихий совет", "Тихий совет собрался в четверг.")), "links": links()}
    p, outcome = staged_note(env, reader, raw, C2, answers)
    hand_off(env, p, outcome)
    assert len(entries(env)) == 1 and read.counts(env.store) == {"P-0001": (2, 2)}
    assert [r["item_key"] for r in env.store.q("SELECT * FROM inbox_instances ORDER BY instance_id")] == ["r.i", "r.i"]
    assert len(env.store.q("SELECT * FROM inbox_proposals")) == 1


def test_a_run_makes_one_instance_row_only_when_its_quote_was_found(env):
    reader = StubReader()
    raw = note_with(reader, "a", "Тихий совет собрался в среду.")
    answers = {"roots": roots(obj("i", "tp", "Тихий совет", "Тихий совет собрался в среду."),
                              obj("j", "tp", "Другой", "Этого нет в заметке."), proposal("tp", "root", "Понятие", "d", "Тихий совет собрался в среду.")),
               "links": links()}
    p, outcome = staged_note(env, reader, raw, C1, answers)
    assert len(env.store.q("SELECT * FROM inbox_instances")) == 1


def test_a_rejected_entry_suppresses_the_proposal_and_its_instances_in_every_later_run(env, capsys):
    reader = StubReader()
    run_with(env, reader, C1, "a", "Тихий совет собрался в среду.", "tp", "Идея")
    env.store.conn.execute("UPDATE inbox_entries SET status='rejected'")
    add_decision(env.store, "P-0001")
    p, outcome = run_with(env, reader, C2, "b", "Тихий совет собрался в четверг.", "tp", "Идеи")
    assert len(entries(env)) == 1 and entries(env)[0]["status"] == "rejected"
    assert "- Идея" in env.store.one("SELECT text FROM draft_stage_blocks WHERE run=? AND stage='roots' AND block='do_not_propose'",
                                     (outcome.run,))["text"]
    assert [(p["outcome"], p["entry_id"]) for p in env.store.q("SELECT * FROM inbox_proposals ORDER BY proposal_id")] == [
        ("new", "P-0001"), ("suppressed", "P-0001")]
    assert len(env.store.q("SELECT * FROM inbox_instances")) == 1                     # only the first run's
    draft = json.loads(env.store.one("SELECT draft_json FROM draft_drafts WHERE run=?", (outcome.run,))["draft_json"])
    item = next(i for i in draft["items"] if i["id"] == "i")
    assert item["suppressed"] is True and item["decision"] == "proposed" and not [o for o in outcome.batch["objects"] if o.get("name") == "Тихий совет"]
    assert [r["outcome"] for r in draft["proposals"]] == ["suppressed"]
    summary = place.command_summary(env.store, "00000000-0000-7000-8000-000000000009")
    assert summary["proposals_suppressed"] == 1 and summary["proposals_existing_type"] == 0
    assert "suppressed=1" in next(l for l in capsys.readouterr().err.splitlines() if "NOTE_RUN_FINISHED" in l and outcome.run in l)


def test_a_subtype_level_instance_is_written_as_its_root_and_clusters_by_root(env):
    reader = StubReader()
    q = "Подготовить площадку пока нечем."
    for cid, seed, root in ((C1, "a", "work"),):
        raw = note_with(reader, seed, q)
        answers = {"roots": roots(obj("w", "work", "Площадка", q)),
                   "subtypes:work": subtypes(subtype("s", "w", "tp"), proposal("tp", "subtype", "Мероприятие", "An event.", q, parent="Work")),
                   "links": links()}
        p, outcome = staged_note(env, reader, raw, cid, answers)
        hand_off(env, p, outcome)
    [e] = entries(env)
    assert (e["level"], e["parent"], e["kind"]) == ("subtype", "work", "object_type")
    [i] = env.store.q("SELECT * FROM inbox_instances")
    assert (i["level"], i["written"], i["item_key"]) == ("subtype", 1, "r.w")
    draft = json.loads(env.store.one("SELECT draft_json FROM draft_drafts")["draft_json"])
    w = next(i for i in draft["items"] if i["id"] == "w")
    assert w["type"] == "work" and w["decision"] == "new" and w["entry"] == "P-0001"
    # the same name proposed under another root is another entry
    add_entry(env.store, "P-0009", "Событие", "subtype", parent="person", definition="x")
    assert place.next_entry_id(env.store) == "P-0010"


def test_a_link_proposal_makes_a_link_entry_with_its_instance(env):
    reader = StubReader()
    q = "Лейла Аманова вступила в клуб."
    raw = note_with(reader, "a", q)
    answers = {"roots": roots(obj("p", "person", "Лейла Аманова", q), obj("o", "organization", "Клуб", q)),
               "links": links(link("l", "tl", "p", "o", q), proposal("tl", "link", "Вступил в", "Joined.", q))}
    p, outcome = staged_note(env, reader, raw, C1, answers)
    hand_off(env, p, outcome)
    [e] = entries(env)
    assert (e["kind"], e["level"], e["name"]) == ("link_type", "link", "Вступил в")
    [i] = env.store.q("SELECT * FROM inbox_instances")
    assert (i["kind"], i["level"], i["written"], i["item_key"], i["name"]) == ("link", "link", 0, "l.l", "tl")


def test_a_form_of_an_entry_merged_into_another_entry_joins_that_one_and_one_merged_into_a_type_is_that_type(env):
    reader = StubReader()
    add_entry(env.store, "P-0001", "Концепция", "root", status="merged", merged_into="P-0002")
    add_entry(env.store, "P-0002", "Concept", "root")
    add_entry(env.store, "P-0003", "Тетрадь", "root", status="merged", merged_into="person")
    run_with(env, reader, C1, "a", "Тихий совет собрался в среду.", "tp", "Концепции")
    assert [(p["entry_id"], p["outcome"]) for p in env.store.q("SELECT * FROM inbox_proposals")] == [("P-0002", "joined")]
    run_with(env, reader, C2, "b", "Тихий совет собрался в четверг.", "tp", "тетради")
    [_, second] = env.store.q("SELECT * FROM inbox_proposals ORDER BY proposal_id")
    assert (second["entry_id"], second["outcome"], second["resolved_to"]) == (None, "existing_type", "person")
    assert len(entries(env)) == 3


def test_the_run_summary_names_each_entry_touched_with_its_counts(env):
    reader = StubReader()
    run_with(env, reader, C1, "a", "Тихий совет собрался в среду.", "tp", "Понятие")
    run_with(env, reader, C2, "b", "Тихий совет собрался в четверг.", "tp", "Понятия")
    summary = place.command_summary(env.store, "00000000-0000-7000-8000-000000000009")
    assert summary["proposals"] == [{"entry": "P-0001", "name": "Понятие", "kind": "object_type", "level": "root", "parent": None,
                                     "status": "pending", "new": True, "instances": 2, "notes": 2, "notes_total": 2}]
    assert place.command_summary(env.store, "another-command") == {"proposals": [], "proposals_suppressed": 0,
                                                                   "proposals_existing_type": 0, "proposals_builtin": 0}


def test_a_run_that_ends_not_done_places_nothing(env):
    reader = StubReader()
    raw = note_with(reader, "a", "Тихий совет собрался в среду.")
    answers = {"roots": roots(obj("i", "tp", "Тихий совет", "Тихий совет собрался в среду."),
                              proposal("tp", "root", "Понятие", "d", "Тихий совет собрался в среду.")), "links": "not json"}
    p, outcome = staged_note(env, reader, raw, C1, answers)
    assert outcome.reason == "schema_failed" and entries(env) == [] and env.store.q("SELECT * FROM inbox_instances") == []
