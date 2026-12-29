"""One note run end to end with injected answers: reading, seeds, candidates, call frame, quotes, matching, the stored draft,
the claim batch accepted by SPEC-070's entry on a fake Lake, and the follow-up note (SPEC-069; AC-3, 6, 7, 8, 10, 11, 12)."""

import datetime as dt
import json

import pytest

from kos_graph import claims as claims_mod, store as store_mod
from kos_graph.extraction import model as model_mod, persist, prompt as prompt_mod, run as run_mod, schema
from kos_graph.extraction.index import ObjectIndex

from extraction_support import StubReader, answer, date, link, make_note, obj, params, value
from helpers import Env, lake_values

TODAY = dt.date(2026, 11, 12)
CID1, CID2 = "sha256:" + "1" * 64, "sha256:" + "2" * 64

BODY1 = ("# Планёрка по плану\n\nПланёрка 3 ноября 2026. Участники: Берик Нурланов, Камила Нурланова.\n\n"
         "Камила попросила Тимура отправить план до 6 ноября. Задача пока в работе.\n\nБюджет остаётся прежним.")
Q_ASK = "Камила попросила Тимура отправить план до 6 ноября."
BODY2 = ("# Планёрка, продолжение\n\nПланёрка 10 ноября. Kamila Nurlanova сообщила, что план отправлен.\n\n"
         "Задача «Отправить план» выполнена.")
Q_DONE = "Задача «Отправить план» выполнена."


@pytest.fixture
def env(tmp_path):
    e = Env(tmp_path)
    with e.store.tx():
        ObjectIndex(e.store).add_object("person", "Берик Нурланов", ["я"], run=None, owner=True)
    return e


def run_note(env, reader, raw, cid, epoch, answers, file="F", modified="2026-11-03T12:00:00.000Z", again=False):
    p = params(env.store, model_mod.InjectedSource(answers), reader)
    outcome = run_mod.process_note(p, content_id=cid, note=raw, epoch=epoch, file=file, modified_at=modified, again=again)
    return p, outcome


def hand_off(env, p, outcome):
    result = env.enter([outcome.batch], today=TODAY, run=outcome.run)
    run_mod.complete_handoff(p, outcome, result)
    return result


def first_note(env, reader):
    raw = make_note(reader, "one", BODY1, doc_type="meeting_notes", people=["Камила Нурланова", "Тимур"],
                    title="Планёрка по плану", date="3 ноября 2026", parties=[("Камила Нурланова", "участница"), ("Берик Нурланов", None)])
    answers = [answer(
        obj("p1", "person", "Камила Нурланова", Q_ASK, aliases=["Камила"]),
        obj("p2", "person", "Тимур", Q_ASK),
        obj("t1", "task", "Отправить план", Q_ASK),
        link("l1", "assigned_to", "t1", "p2", Q_ASK),
        date("d1", "l1", "до 6 ноября", "ends", Q_ASK),
        value("v1", "t1", "state", "in progress", "Задача пока в работе."),
        obj("m", "meeting", "Планёрка", "Планёрка 3 ноября 2026.", match="M-REC"),
        date("d2", "m", "3 ноября 2026", "holds_at", "Планёрка 3 ноября 2026."),
        obj("x", "person", "Призрак", "Этого в заметке нет."),
    )]
    p, outcome = run_note(env, reader, raw, CID1, 1, answers, file="FILE-1")
    return raw, p, outcome


def test_a_meeting_note_gives_a_batch_the_entry_accepts_without_refusing_a_claim(env):
    reader = StubReader()
    raw, p, outcome = first_note(env, reader)
    assert outcome.result == "handoff" and outcome.reason is None
    batch = outcome.batch
    claims_mod.parse_batch(batch, 1)                       # SPEC-070's own reading of the format
    assert batch["source"]["reference"] == {"document_date": "2026-11-03", "meeting_date": "2026-11-03",
                                            "modified_at": "2026-11-03T12:00:00Z"}
    assert batch["source"]["file"] == "FILE-1" and batch["source"]["complete"] is True
    refs = [d["ref"] for d in batch["objects"] if "ref" in d]
    assert f"content:{CID1}" in refs and f"meeting:{CID1}" in refs and sum(r.startswith("object:") for r in refs) == 4   # owner, 3
    relations = sorted((c["relation"], c["origin"]) for c in batch["claims"])
    assert ("records", "code") in relations and ("participant_of", "code") in relations
    assert ("state", "model") in relations and ("assigned_to", "model") in relations and ("due_date", "model") not in relations
    assert [c["rule"] for c in batch["claims"] if c["relation"] == "participant_of"] == ["identity_party"] * 2
    assigned = next(c for c in batch["claims"] if c["relation"] == "assigned_to")
    assert assigned["time"] == [{"as_written": "до 6 ноября", "kind": "ends"}] and assigned["quote"] == Q_ASK
    lo, hi = assigned["byte_range"]
    assert reader.notes[raw]["source"][lo:hi].decode() == Q_ASK and assigned["unit"] == "fragment:3"

    result = hand_off(env, p, outcome)
    assert all(c["outcome"] != "refused" for c in result["batches"][0]["claims"])
    row = env.store.one("SELECT * FROM run_runs WHERE run=?", (outcome.run,))
    assert row["result"] == "done" and row["claims"] == len(batch["claims"]) and row["injected"] == 1


def test_the_draft_keeps_every_item_its_quote_state_and_decision_and_the_blocks_hold_no_front_matter(env):
    reader = StubReader()
    raw, p, outcome = first_note(env, reader)
    store = env.store
    drafts = store.q("SELECT * FROM draft_drafts")
    assert len(drafts) == 1 and drafts[0]["status"] == "complete" and drafts[0]["draft_version"] == 2
    assert (drafts[0]["source_content_id"], drafts[0]["epoch"], drafts[0]["extractor_version"]) == ((CID1, 1, "2.14"))
    items = {r["item_id"]: r for r in store.q("SELECT * FROM draft_items")}
    assert items["x"]["quote_found"] == 0 and items["x"]["decision"] == "quote_not_found"
    assert items["p1"]["quote_found"] == 1 and items["p1"]["decision"] == "new" and items["p1"]["object_id"]
    assert items["m"]["decision"] == "recorded_meeting"
    draft = json.loads(drafts[0]["draft_json"])
    assert draft["reference"]["document_date"] == {"as_written": "3 ноября 2026", "resolved": "2026-11-03"}
    date_item = next(i for i in draft["items"] if i["id"] == "d1")
    assert date_item["as_written"] == "до 6 ноября" and date_item["date_kind"] == "ends" and "resolved" not in json.dumps(date_item)
    blocks = {r["block"]: r for r in store.q("SELECT * FROM draft_blocks")}
    assert set(blocks) == {"registry", "seeds", "recorded_meeting", "candidates", "eligible_text"}
    assert all("front-matter-only" not in b["text"] for b in blocks.values())
    assert blocks["eligible_text"]["sha256"] == drafts[0]["eligible_sha256"]
    assert "K-0000" in blocks["candidates"]["text"] and "M-REC" in blocks["recorded_meeting"]["text"]
    assert all(o.object_id not in b["text"] for o in ObjectIndex(store).all() for b in blocks.values())   # labels, never an ID
    calls = store.q("SELECT * FROM draft_calls")
    assert len(calls) == 1 and calls[0]["injected"] == 1


def test_a_note_that_records_no_meeting_has_no_recorded_meeting_block_and_attaches_to_its_content(env):
    reader = StubReader()
    raw = make_note(reader, "plain", "Заметка. Тимур купил ноутбук.", doc_type="note", people=["Тимур"], title=None)
    q = "Тимур купил ноутбук."
    p, outcome = run_note(env, reader, raw, CID1, 1, [answer(obj("a", "person", "Тимур", q))])
    assert {r["block"] for r in env.store.q("SELECT block FROM draft_blocks")} == {"registry", "seeds", "candidates", "eligible_text"}
    batch = outcome.batch
    assert not [c for c in batch["claims"] if c["relation"] in ("records", "participant_of")]
    mention = next(c for c in batch["claims"] if c["relation"] == "mentioned_in")
    assert mention["object"] == {"ref": f"content:{CID1}"} and mention["rule"] == "mentioned_in"
    assert next(d for d in batch["objects"] if d["ref"] == f"content:{CID1}")["type"] == "content"
    assert not any(d["ref"].startswith("meeting:") for d in batch["objects"] if "ref" in d)
    hand_off(env, p, outcome)


def test_a_second_run_of_the_same_content_makes_no_second_meeting_and_creates_nothing_twice(env):
    reader = StubReader()
    raw, p, outcome = first_note(env, reader)
    hand_off(env, p, outcome)
    answers = [outcome.draft and json.dumps({"items": [
        {k: v for k, v in i.items() if k in ("id", "kind", "type", "name", "aliases", "match", "quote", "from", "to", "about",
                                              "class", "value", "as_written", "date_kind")} | ({"type": i["type_as_given"]} if "type_as_given" in i else {})
        | ({"class": i["class_as_given"]} if "class_as_given" in i else {})
        for i in outcome.draft["items"]]}, ensure_ascii=False)]
    p2, again = run_note(env, reader, raw, CID1, 1, answers, file="FILE-1", again=True)
    assert again.result == "handoff"
    declared = [d["ref"] for d in again.batch["objects"] if "ref" in d]
    assert declared == []                                     # every object is known to the index with its Lake ID
    result = hand_off(env, p2, again)
    assert all(c["outcome"] == "unchanged" for c in result["batches"][0]["claims"])
    assert len(env.store.q("SELECT * FROM draft_drafts")) == 2
    assert len(env.store.q("SELECT * FROM idx_objects WHERE type_key='meeting'")) == 1
    first = env.store.q("SELECT * FROM draft_drafts ORDER BY draft_id")
    assert first[0]["run"] != first[1]["run"] and first[0]["source_content_id"] == first[1]["source_content_id"]


def test_the_shortcut_answers_unchanged_without_a_call_and_a_new_epoch_only_records_the_rendering(env):
    reader = StubReader()
    raw, p, outcome = first_note(env, reader)
    hand_off(env, p, outcome)
    p2 = params(env.store, None, reader)          # no source at all: a call would end `not_done`
    same = run_mod.process_note(p2, content_id=CID1, note=raw, epoch=1, file="FILE-1")
    assert (same.result, same.reason) == ("unchanged", "unchanged")
    later = run_mod.process_note(p2, content_id=CID1, note=raw, epoch=2, file="FILE-1")
    assert (later.result, later.reason) == ("unchanged", "epoch_updated")
    assert ObjectIndex(env.store).has_rendering(CID1, "sha256:" + __import__("hashlib").sha256(raw).hexdigest(), 2)
    forced = run_mod.process_note(p2, content_id=CID1, note=raw, epoch=1, file="FILE-1", again=True)
    assert (forced.result, forced.reason) == ("not_done", "model_not_configured")


def test_a_note_the_reader_refuses_is_skipped_and_a_run_with_no_model_is_not_done(env):
    reader = StubReader()
    p = params(env.store, None, reader)
    skipped = run_mod.process_note(p, content_id=CID1, note=b"unreadable", epoch=1)
    assert (skipped.result, skipped.reason) == ("skipped", "reader_not_supported")
    assert env.store.q("SELECT COUNT(*) AS n FROM draft_blocks")[0]["n"] == 0
    raw = make_note(reader, "a", "Тимур пришёл.")
    refused = run_mod.process_note(params(env.store, None, reader, config_refusal="prompt_not_filled"), content_id=CID2,
                                   note=raw, epoch=1)
    assert (refused.result, refused.reason) == ("not_done", "prompt_not_filled")
    assert env.store.q("SELECT COUNT(*) AS n FROM draft_blocks")[0]["n"] == 4   # the blocks are kept before the prompt is read


def test_a_too_long_note_is_not_done(env):
    reader = StubReader()
    raw = make_note(reader, "long", "слово " * 9000)
    out = run_mod.process_note(params(env.store, model_mod.InjectedSource(["{}"]), reader), content_id=CID1, note=raw, epoch=1)
    assert (out.result, out.reason) == ("not_done", "note_too_long")


def test_two_malformed_answers_keep_the_draft_as_schema_failed_and_hand_nothing_over(env):
    reader = StubReader()
    raw = make_note(reader, "bad", "Тимур пришёл.")
    out = run_mod.process_note(params(env.store, model_mod.InjectedSource(["no", "no"]), reader), content_id=CID1, note=raw, epoch=1)
    assert (out.result, out.reason, out.batch) == ("not_done", "schema_failed", None)
    draft = env.store.one("SELECT * FROM draft_drafts")
    assert draft["status"] == "schema_failed" and json.loads(draft["draft_json"])["failures"][0]["reason"] == "not_json"
    assert [c["rejection"] for c in env.store.q("SELECT * FROM draft_calls ORDER BY attempt")] == ["not_json", "not_json"]
    assert env.store.q("SELECT COUNT(*) AS n FROM idx_objects WHERE owner=0")[0]["n"] == 0
    assert env.store.one("SELECT result, reason FROM run_runs") == {"result": "not_done", "reason": "schema_failed"}


def test_the_follow_up_note_enriches_the_known_person_and_changes_the_tasks_state(env):
    reader = StubReader()
    raw1, p1, out1 = first_note(env, reader)
    hand_off(env, p1, out1)
    index = ObjectIndex(env.store)
    persons_before = len(index.all("person"))
    kamila = next(k for k in index.all("person") if k.name == "Камила Нурланова")
    task = index.all("task")[0]

    raw2 = make_note(reader, "two", BODY2, doc_type="meeting_notes", people=["Kamila Nurlanova"], title="Планёрка, продолжение",
                     date="10 ноября", parties=[("Kamila Nurlanova", None)])
    answers = [answer(
        obj("p", "person", "Kamila Nurlanova", "Kamila Nurlanova сообщила, что план отправлен."),
        obj("t", "task", "Отправить план", Q_DONE, match="K-0002"),
        value("v", "t", "state", "done", Q_DONE),
        obj("m", "meeting", "Планёрка", "Планёрка 10 ноября.", match="M-REC"),
        date("d", "m", "10 ноября", "holds_at", "Планёрка 10 ноября."))]
    p2, out2 = run_note(env, reader, raw2, CID2, 1, answers, file="FILE-2", modified="2026-11-10T12:00:00.000Z")
    labels = out2.draft["given"]["labels"]
    assert labels["K-0000"] and labels["K-0002"] == task.object_id and kamila.object_id in labels.values()
    by_id = {i["id"]: i for i in out2.draft["items"]}
    assert (by_id["p"]["decision"], by_id["p"]["layer"], by_id["p"]["object_id"]) == ("enriched", "rule", kamila.object_id)
    assert (by_id["t"]["decision"], by_id["t"]["layer"], by_id["t"]["object_id"]) == ("enriched", "model", task.object_id)
    batch = out2.batch
    alias_decl = [d for d in batch["objects"] if d.get("lake_id") == kamila.lake_id]
    assert alias_decl == [{"lake_id": kamila.lake_id, "aliases": ["Kamila Nurlanova"]}]
    state = next(c for c in batch["claims"] if c["relation"] == "state")
    assert state["object"] == {"member": "state.done"} and state["subject"] == {"lake_id": task.lake_id}
    assert state["quote"] == Q_DONE and state["unit"] == "fragment:3"

    result = hand_off(env, p2, out2)
    assert all(c["outcome"] != "refused" for c in result["batches"][0]["claims"])
    assert len(index.all("person")) == persons_before and len(index.all("task")) == 1
    assert index.get(kamila.object_id).aliases == ["Камила", "Kamila Nurlanova"]
    assert lake_values(env, task.lake_id, "State") == ["done"]
    rows = env.store.q("SELECT status, value, valid_from FROM asrt_assertions WHERE relation_key='state' ORDER BY entry_order")
    assert [(r["status"], r["valid_from"]) for r in rows] == [("superseded", "2026-11-03"), ("current", "2026-11-10")]
    assert len(index.all("meeting")) == 2 and len(env.store.q("SELECT * FROM idx_contents")) == 2
    assert env.store.q("SELECT COUNT(*) AS n FROM idx_pairs")[0]["n"] == 0


def test_an_unsure_match_writes_a_new_object_and_one_possibly_same_claim_per_candidate(env):
    reader = StubReader()
    with env.store.tx():
        idx = ObjectIndex(env.store)
        idx.add_object("person", "Асем Тулеева", ["Асем"], run="r0")
        idx.add_object("person", "Асем Нурланова", ["Асем"], run="r0")
    raw = make_note(reader, "u", "Асем прислала файл.", doc_type="note", people=["Асем"])
    q = "Асем прислала файл."
    p, out = run_note(env, reader, raw, CID1, 1, [answer(obj("a", "person", "Асем", q))])
    pairs = [c for c in out.batch["claims"] if c["relation"] == "possibly_same_as"]
    assert len(pairs) == 2 and {c["rule"] for c in pairs} == {"match_unsure"} and all(c["quote"] is None for c in pairs)
    result = hand_off(env, p, out)
    assert all(c["outcome"] != "refused" for c in result["batches"][0]["claims"])
    stored = ObjectIndex(env.store).pairs()
    assert len(stored) == 2 and all(r["claim_lake_id"] for r in stored)
    assert len(ObjectIndex(env.store).all("person")) == 4        # owner, two known, one new: nothing merged


def test_a_due_date_not_in_its_quote_is_kept_in_the_draft_and_not_handed(env):
    reader = StubReader()
    raw = make_note(reader, "dd", "Тимур пришлёт файл. Срок обсудим.", doc_type="note", people=["Тимур"])
    items = [obj("t", "task", "Прислать файл", "Тимур пришлёт файл."), obj("p", "person", "Тимур", "Тимур пришлёт файл."),
             link("a", "assigned_to", "t", "p", "Тимур пришлёт файл."),            # SPEC-103: a Task has a doer
             value("v", "t", "due_date", "до 9 ноября", "Тимур пришлёт файл."),
             value("w", "t", "due_date", "9 ноября", "Тимур пришлёт файл. Срок обсудим.")]
    p, out = run_note(env, reader, raw, CID1, 1, [answer(*items)])
    assert [c["relation"] for c in out.batch["claims"] if c["relation"] == "due_date"] == []
    assert out.built.stats["dates_kept"] == 2        # both values are absent from their quotes


def test_require_owner_exposes_what_process_needs(env, tmp_path):
    from kos_graph.errors import UsageError
    assert run_mod.require_owner(ObjectIndex(env.store)).name == "Берик Нурланов"
    empty = store_mod.Store.open(tmp_path / "empty")
    with pytest.raises(UsageError) as caught:
        run_mod.require_owner(ObjectIndex(empty))
    assert caught.value.reason == "owner_missing" and caught.value.exit_code == 2


def test_a_date_the_grammar_cannot_read_is_kept_as_written_and_marked_and_the_link_goes_without_a_time(env):
    reader = StubReader()
    raw = make_note(reader, "ug", "Заметка 3 ноября. Тимур пришлёт файл на этой неделе.", doc_type="note", people=["Тимур"],
                    date="3 ноября")
    q = "Тимур пришлёт файл на этой неделе."
    items = [obj("a", "person", "Тимур", q), obj("t", "task", "Прислать файл", q), link("l", "assigned_to", "t", "a", q),
             date("d", "l", "на этой неделе", "ends", q), value("v", "t", "due_date", "на этой неделе", q)]
    p, out = run_note(env, reader, raw, CID1, 1, [answer(*items)])
    assigned = next(c for c in out.batch["claims"] if c["relation"] == "assigned_to")
    assert "time" not in assigned
    due = [c for c in out.batch["claims"] if c["relation"] == "due_date"]
    assert len(due) == 1 and due[0]["unresolved"] is True and due[0]["value"] == {"date": "на этой неделе"}      # SPEC-326 A1
    assert out.built.stats["dates_kept"] == 1          # the date item about the link stays in the draft only
    result = hand_off(env, p, out)
    assert all(c["outcome"] != "refused" for c in result["batches"][0]["claims"])


def test_epoch_zero_goes_through_the_entry_into_every_assertions_source(env):
    reader = StubReader()
    raw = make_note(reader, "e0", "Заметка. Тимур купил ноутбук.", doc_type="note", people=["Тимур"])
    q = "Тимур купил ноутбук."
    p, out = run_note(env, reader, raw, CID1, 0, [answer(obj("a", "person", "Тимур", q))])
    assert out.batch["source"]["note_epoch"] == 0
    result = hand_off(env, p, out)
    assert all(c["outcome"] != "refused" for c in result["batches"][0]["claims"])
    assert {r["note_epoch"] for r in env.store.q("SELECT note_epoch FROM asrt_assertions")} == {0}
    assert env.store.one("SELECT epoch FROM run_runs")["epoch"] == 0
    sources = [v for oid in env.lake.objs for v in lake_values(env, oid, "Source")]
    assert sources and all(" epoch=0 " in v for v in sources)


def test_a_form_that_belongs_to_another_known_object_is_never_written_as_an_alias(env, capsys):
    from kos_graph import log
    log.setup("00000000-0000-7000-8000-000000000001", 4, "test")
    reader = StubReader()
    index = ObjectIndex(env.store)
    with env.store.tx():
        index.add_object("person", "Камила Нурланова", ["Камила"], run="r0")
    q = "Тимур сказал, что он пришлёт файл."
    raw = make_note(reader, "d4", q + " Тим кивнул.", doc_type="note", people=["Тимур"])
    capsys.readouterr()
    p, out = run_note(env, reader, raw, CID1, 0, [answer(obj("a", "person", "Тимур", q, aliases=["я", "Камила Нурланова", "Тим"]))])
    hand_off(env, p, out)
    err = capsys.readouterr().err
    item = next(i for i in out.draft["items"] if i["id"] == "a")
    assert item["decision"] == "new" and item["aliases_kept"] == ["Камила Нурланова"] and item["alias_forms"] == ["Тим"]
    assert item["aliases_dropped"] == ["я"] and item["aliases"] == ["Камила Нурланова", "Тим"]       # the owner's form is no one else's alias
    assert "pairs" not in item and not [c for c in out.batch["claims"] if c["relation"] == "possibly_same_as"]
    new = index.get(item["object_id"])
    assert new.aliases == ["Тим"] and len(index.all("person")) == 3 and index.pairs() == []
    declared = next(d for d in out.batch["objects"] if d.get("ref") == new.ref)
    assert declared["aliases"] == ["Тим"]
    assert "aliases_kept=1" in err.split("MATCHES_DECIDED")[1].split("\n")[0]
    assert "aliases_kept=1" in err.split("NOTE_RUN_FINISHED")[1].split("\n")[0]
    assert "owner_aliases_dropped=1" in err.split("MATCHES_DECIDED")[1].split("\n")[0]
    assert "owner_aliases_dropped=1" in err.split("NOTE_RUN_FINISHED")[1].split("\n")[0]
    assert out.counts["aliases_kept"] == 1 and out.counts["owner_aliases_dropped"] == 1


def test_the_pronoun_of_the_owner_given_as_an_alias_of_a_known_person_changes_nothing(env):
    reader = StubReader()
    index = ObjectIndex(env.store)
    with env.store.tx():
        known = index.add_object("person", "Камила Нурланова", [], run="r0", lake_id="LK-1")
    q = "Камила Нурланова написала: я пришлю файл."          # amendment 28: the quote names the picked person
    raw = make_note(reader, "d4b", q, doc_type="note", people=["Камила Нурланова"])
    block_label = "K-0001"
    p, out = run_note(env, reader, raw, CID1, 0, [answer(obj("a", "person", "Камила", q, match=block_label, aliases=["я"]))])
    item = next(i for i in out.draft["items"] if i["id"] == "a")
    assert item["decision"] == "enriched" and item["aliases_dropped"] == ["я"] and "aliases_kept" not in item and "я" not in item["alias_forms"]
    assert [d for d in out.batch["objects"] if d.get("lake_id") == "LK-1"][0]["aliases"] == ["Камила"]
    hand_off(env, p, out)
    assert index.rule_hits("person", "я") == [index.owner().object_id]       # no second object ever shares the owner's key
    assert index.get(known.object_id).aliases == ["Камила"]


def test_two_new_objects_of_one_answer_never_share_an_alias(env, capsys):
    from kos_graph import log
    log.setup("00000000-0000-7000-8000-000000000001", 4, "test")
    reader = StubReader()
    q1, q2 = "Тимур пришёл первым.", "Асем пришла следом."
    raw = make_note(reader, "f12", q1 + " " + q2 + " Тим и Аська смеются.", doc_type="note", people=["Тимур", "Асем"])
    capsys.readouterr()
    p, out = run_note(env, reader, raw, CID1, 0, [answer(
        obj("a", "person", "Тимур", q1, aliases=["Тим"]),
        obj("b", "person", "Асем", q2, aliases=["Тим", "Тимур", "Аська"]))])
    hand_off(env, p, out)
    err = capsys.readouterr().err
    by = {i["id"]: i for i in out.draft["items"]}
    assert by["a"]["alias_forms"] == ["Тим"] and "aliases_kept" not in by["a"]
    assert by["b"]["alias_forms"] == ["Аська"] and by["b"]["aliases_kept"] == ["Тим", "Тимур"]
    index = ObjectIndex(env.store)
    assert index.get(by["a"]["object_id"]).aliases == ["Тим"] and index.get(by["b"]["object_id"]).aliases == ["Аська"]
    assert "aliases_kept=2" in err.split("MATCHES_DECIDED")[1].split("\n")[0]
    assert out.counts["aliases_kept"] == 2


def test_a_name_the_target_already_has_is_not_a_refused_alias(env):
    reader = StubReader()
    index = ObjectIndex(env.store)
    with env.store.tx():
        index.add_object("person", "Камила Ахметова", ["Камила", "Кам"], run="r0")    # amendment 33: the one-word form is held in a fuller strong name
        index.add_object("person", "Асем", ["Кам"], run="r0")        # "Кам" is a form of two objects
    q = "Камила Ахметова пришла."
    raw = make_note(reader, "f13", q, doc_type="note", people=["Камила"])
    p, out = run_note(env, reader, raw, CID1, 0, [answer(obj("a", "person", "Камила", q, aliases=["Кам"]))])
    item = out.draft["items"][0]
    assert item["decision"] == "enriched" and item["alias_forms"] == [] and "aliases_kept" not in item
    assert out.counts["aliases_kept"] == 0


def test_the_same_alias_in_two_new_persons_goes_to_the_first_and_a_repeated_own_name_counts_nothing(env):
    reader = StubReader()
    q1, q2 = "Тимур пришёл первым.", "Асем пришла следом."
    raw = make_note(reader, "f12b", q1 + " " + q2 + " Тим смеётся.", doc_type="note", people=["Тимур", "Асем"])
    p, out = run_note(env, reader, raw, CID1, 0, [answer(
        obj("a", "person", "Тимур", q1, aliases=["Тимур", "Тим"]),
        obj("b", "person", "Асем", q2, aliases=["Асем", "Тим"]))])
    by = {i["id"]: i for i in out.draft["items"]}
    assert by["a"]["alias_forms"] == ["Тим"] and "aliases_kept" not in by["a"]
    assert by["b"]["alias_forms"] == [] and by["b"]["aliases_kept"] == ["Тим"]
    assert out.counts["aliases_kept"] == 1
