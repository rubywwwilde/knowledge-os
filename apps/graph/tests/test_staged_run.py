"""A staged note run with injected answers per pass: the passes, their requests and blocks, stored IDs, subtype decisions, the
range check, resolution to existing types, draft version 3 and its export (SPEC-074 slice 2; AC-3, AC-4, AC-5)."""

import json

import pytest

from kos_graph import fault
from kos_graph.extraction import draft as draft_mod, prompt as prompt_mod, run as run_mod
from kos_graph.extraction.index import ObjectIndex

from extraction_support import StubReader, link, make_note, obj
from helpers import Env, work_ext
from staged_support import hand_off, links, proposal, roots, staged_note, subtype, subtypes

CID = "sha256:" + "1" * 64
BODY = ("# Планёрка\n\nПланёрка 3 ноября. Камила Нурланова работает в компании Альфа Ресурс.\n\n"
        "Проект Запуск идёт по плану. Задача Отправить план у Тимура. Задача Собрать бюджет тоже у Тимура.\n\n"
        "Идея Медленный институт описана в книге Время медленных институтов.")
Q_WORK = "Камила Нурланова работает в компании Альфа Ресурс."
Q_MEET = "Планёрка 3 ноября."
Q_PROJECT = "Проект Запуск идёт по плану."
Q_TASK1 = "Задача Отправить план у Тимура."
Q_TASK2 = "Задача Собрать бюджет тоже у Тимура."
Q_IDEA = "Идея Медленный институт описана в книге Время медленных институтов."


@pytest.fixture
def env(tmp_path):
    e = Env(tmp_path, extra_registry=[work_ext(tmp_path)], level=4)
    with e.store.tx():
        ObjectIndex(e.store).add_object("person", "Берик Нурланов", ["я"], run=None, owner=True)
    return e


@pytest.fixture(autouse=True)
def _fault():
    fault.arm(None)
    yield
    fault.arm(None)


def note(reader, **more):
    return make_note(reader, "staged", BODY, doc_type=more.pop("doc_type", "meeting_notes"), title="Планёрка",
                     date="3 ноября", **more)


def blocks_of(env, run, stage=None):
    if stage is None:
        return {r["block"]: r["text"] for r in env.store.q("SELECT * FROM draft_blocks WHERE run=?", (run,))}
    return {r["block"]: r["text"] for r in env.store.q("SELECT * FROM draft_stage_blocks WHERE run=? AND stage=?", (run, stage))}


def test_a_staged_run_makes_a_roots_request_a_subtypes_request_for_work_and_a_links_request(env):
    reader = StubReader()
    raw = note(reader)
    answers = {
        "roots": roots(
            obj("p1", "person", "Камила Нурланова", Q_WORK), obj("o1", "organization", "Альфа Ресурс", Q_WORK),
            obj("w1", "work", "Запуск", Q_PROJECT), obj("w2", "work", "Отправить план", Q_TASK1),
            obj("m", "work", "Планёрка", Q_MEET, match="M-REC")),
        "subtypes:work": subtypes(subtype("s1", "w1", "Project"), subtype("s2", "w2", "Task")),
        "links": links(link("l1", "member_of", "p1", "o1", Q_WORK), link("l2", "part_of", "w2", "w1", Q_TASK1)),
    }
    p, outcome = staged_note(env, reader, raw, CID, answers)
    assert outcome.result == "handoff"
    run = outcome.run
    hand_off(env, p, outcome)
    calls = env.store.q("SELECT attempt, stage, rejection FROM draft_calls WHERE run=? ORDER BY attempt", (run,))
    assert [(c["attempt"], c["stage"]) for c in calls] == [(1, "roots"), (2, "subtypes:work"), (3, "links")]
    row = env.store.one("SELECT * FROM run_runs WHERE run=?", (run,))
    assert (row["mode"], row["extractor_version"], row["registry_release"], row["registry_version"]) == ("staged", "3.12", 0, "0.1")
    assert row["prompt_digest"] == prompt_mod.staged_digest()
    assert set(json.loads(row["stages_json"])) == {"passes", "total"}
    assert set(json.loads(row["stages_json"])["passes"]) == {"roots", "subtypes:work", "links"}
    draft = json.loads(env.store.one("SELECT draft_json FROM draft_drafts WHERE run=?", (run,))["draft_json"])
    assert draft["draft_version"] == 3 and draft["mode"] == "staged" and draft["given"]["c_note"] is True
    assert draft["prompt_digests"] == prompt_mod.staged_digests() and draft["registry_release"] == 0
    keys = [i["key"] for i in draft["items"]]
    assert keys == ["r.p1", "r.o1", "r.w1", "r.w2", "r.m", "s.work.s1", "s.work.s2", "l.l1", "l.l2"] and len(set(keys)) == 9
    stored = {r["item_id"]: r for r in env.store.q("SELECT * FROM draft_items WHERE draft_id=(SELECT draft_id FROM draft_drafts WHERE run=?)", (run,))}
    assert stored["s.work.s1"]["stage"] == "subtypes:work" and stored["r.p1"]["stage"] == "roots"
    types = {i["id"]: i["type"] for i in draft["items"] if i["kind"] == "object"}
    assert types == {"p1": "person", "o1": "organization", "w1": "project", "w2": "task", "m": "meeting"}
    by = {i["id"]: i["type_by"] for i in draft["items"] if i["kind"] == "object"}
    assert by == {"p1": "root", "o1": "root", "w1": "model", "w2": "model", "m": "meeting"}


def test_each_pass_sees_its_part_of_the_registry_and_its_request_is_its_prompt_rendered_with_the_stored_blocks(env):
    reader = StubReader()
    raw = note(reader)
    answers = {
        "roots": roots(obj("p1", "person", "Камила Нурланова", Q_WORK), obj("w1", "work", "Запуск", Q_PROJECT)),
        "subtypes:work": subtypes(subtype("s1", "w1", "Project")),
        "links": links(),
    }
    _, outcome = staged_note(env, reader, raw, CID, answers)
    run = outcome.run
    roots_blocks = blocks_of(env, run)
    assert set(roots_blocks) == {"registry", "seeds", "candidates", "eligible_text", "recorded_meeting"}
    assert [line.split(":")[0] for line in roots_blocks["registry"].splitlines()] == [
        "- Person", "- Organization", "- Product", "- Work", "- Project", "- Task", "- Meeting"]          # the pass roots, never System work
    assert "- Work: Anything done or carried out that is not a project, a task or a meeting." in roots_blocks["registry"].splitlines()
    assert "K-0000 | Person | Берик Нурланов" in roots_blocks["candidates"]               # the type's own name, never `root (subtype)`
    assert set(blocks_of(env, run, "roots")) == {"pending", "do_not_propose"}
    assert blocks_of(env, run, "roots")["pending"] == "(none)"
    sub = blocks_of(env, run, "subtypes:work")
    assert set(sub) == {"subtree", "objects", "pending", "do_not_propose", "eligible_text"}
    assert [l.split(":")[0] for l in sub["subtree"].splitlines()] == ["- Work", "- Project", "- Task", "- Meeting", "- Milestone"]
    assert sub["subtree"].splitlines()[0] == "- Work: Anything done or carried out that is not a project, a task or a meeting."
    assert sub["objects"] == f'w1 | Запуск | "{Q_PROJECT}"'
    lk = blocks_of(env, run, "links")
    assert lk["objects"].splitlines() == ["p1 | person | Камила Нурланова", "w1 | project | Запуск",
                                         "K-0000 | person | Берик Нурланов", "M-REC | meeting | Планёрка", "C-NOTE | content | this note"]
    names = [l.split(" (")[0] for l in lk["link_types"].splitlines() if "->" in l]
    assert "- Participant of" in names and "- Member of" not in names and "- About" not in names
    assert not any(n in names for n in ("- Mentioned in", "- Records", "- Same as", "- Possibly same as"))
    # each request's body is its pass's system line and its prompt rendered with the stored blocks
    for call in env.store.q("SELECT stage FROM draft_calls WHERE run=? ORDER BY attempt", (run,)):
        assert call["stage"] in ("roots", "subtypes:work", "links")
    rendered = prompt_mod.render_stage("subtypes", {k: prompt_mod.stage_block(v) for k, v in sub.items()}, "0.1", "Work")
    assert "# Types under Work (registry 0.1)" in rendered and sub["objects"] in rendered and "# The note text" in rendered


# ---- AC-4: subtype decisions by code, then the subtypes pass

BODY4 = ("# Планёрка\n\nПланёрка 3 ноября. Отправить план уже у Тимура.\n\nВеха Запуск альфы наступила. "
         "Запуск идёт по плану.\n\nСвести отчёт нужно к пятнице. Подготовить площадку пока нечем.\n\n"
         "Заказать воду нужно сегодня. Оформить допуск до обеда.")
Q4 = {"m": "Планёрка 3 ноября.", "a": "Отправить план уже у Тимура.", "h": "Веха Запуск альфы наступила.", "r": "Запуск идёт по плану.",
      "x": "Свести отчёт нужно к пятнице.", "y": "Подготовить площадку пока нечем.", "z": "Заказать воду нужно сегодня.",
      "t": "Оформить допуск до обеда."}


def seed_known(env):
    index = ObjectIndex(env.store)
    with env.store.tx():
        task = index.add_object("task", "Отправить план", [], run=None)
        project = index.add_object("project", "Запуск проекта", ["Запуск"], run=None)     # amendment 33: the one-word form is anchored in a fuller strong name
    return task, project


def test_subtypes_are_decided_by_code_then_the_pass_names_by_name_and_one_dropped_item_keeps_its_root(env, capsys):
    """SPEC-074 AC-4 (Amendment 2): a hidden subtype brings the subtypes pass back for Work items only."""
    task, project = seed_known(env)
    reader = StubReader()
    raw = make_note(reader, "four", BODY4, doc_type="meeting_notes", title="Планёрка", date="3 ноября")
    label = "K-0001"                                   # the known task: the first numbered candidate (rule hit by name)
    answers = {
        "roots": roots(obj("m", "work", "Планёрка", Q4["m"], match="M-REC"), obj("a", "work", "Отправить план", Q4["a"], match=label),
                       obj("h", "Milestone", "Запуск альфы", Q4["h"]), obj("r", "work", "Запуск", Q4["r"]),
                       obj("x", "work", "Свести отчёт", Q4["x"]), obj("y", "work", "Подготовить площадку", Q4["y"]),
                       obj("z", "work", "Заказать воду", Q4["z"]), obj("t", "Work (Task)", "Оформить допуск", Q4["t"])),
        "subtypes:work": subtypes(subtype("s1", "Свести отчёт", "Milestone"), subtype("s2", "y", "tp1"),
                                  subtype("s3", "Неизвестный объект", "Task"),
                                  proposal("tp1", "subtype", "Площадка", "A place where an event is held.", Q4["y"], parent="Work")),
        "links": links(link("lt", "assigned_to", "t", "K-0000", Q4["t"])),      # SPEC-103: a Task has a doer
    }
    p, outcome = staged_note(env, reader, raw, CID, answers)
    err = capsys.readouterr().err
    assert outcome.result == "handoff"
    line = next(l for l in err.splitlines() if "SUBTYPES_DECIDED" in l)
    for part in ("root=4", "by_meeting=1", "by_match=1", "by_hint=1", "by_rule=1", "by_model=2", "kept=1", "proposed=1"):
        assert part in line
    done = next(l for l in err.splitlines() if "STAGE_FINISHED" in l and "stage=subtypes" in l)
    assert "dropped=1" in done and "by_name=1" in done
    assert "ANSWER_REJECTED" not in err
    assert blocks_of(env, outcome.run, "subtypes:work")["objects"].splitlines() == [
        f'x | Свести отчёт | "{Q4["x"]}"', f'y | Подготовить площадку | "{Q4["y"]}"', f'z | Заказать воду | "{Q4["z"]}"']
    assert blocks_of(env, outcome.run, "subtypes:work")["subtree"].splitlines()[-1] == "- Milestone"
    draft = json.loads(env.store.one("SELECT draft_json FROM draft_drafts WHERE run=?", (outcome.run,))["draft_json"])
    objects = [i for i in draft["items"] if i["kind"] == "object"]
    assert [i["type"] for i in objects] == ["meeting", "task", "milestone", "project", "milestone", "work", "work", "task"]
    assert [i["type_by"] for i in objects] == ["meeting", "match", "hint", "rule", "model", "model", "kept", "root"]
    by_id = {i["id"]: i for i in objects}
    last = by_id["y"]
    assert last["instance"]["level"] == "subtype" and last["instance"]["proposal"] == "tp1"
    assert last["instance"]["proposal_key"] == "s.work.tp1" and last["decision"] in ("new", "unsure")
    subs = {i["id"]: i for i in draft["items"] if i["kind"] == "subtype"}
    assert subs["s1"]["object"] == "x" and subs["s1"]["object_as_given"] == "Свести отчёт" and subs["s1"]["ref_by"] == "name"
    assert subs["s3"]["dropped"] == "unknown_reference"
    calls = env.store.q("SELECT attempt, stage, rejection FROM draft_calls WHERE run=? ORDER BY attempt", (outcome.run,))
    assert [(c["attempt"], c["stage"], c["rejection"]) for c in calls] == [(1, "roots", None), (2, "subtypes:work", None), (3, "links", None)]
    assert by_id["t"]["type_as_given"] == "Work (Task)"
    decisions = {i["id"]: i["decision"] for i in objects}
    assert decisions["a"] == "enriched" and decisions["r"] == "enriched" and decisions["y"] == "new"
    assert by_id["a"]["object_id"] == task.object_id and by_id["r"]["object_id"] == project.object_id


def test_a_second_subtype_item_for_one_object_is_dropped_and_an_object_without_one_keeps_its_pass_root(env, capsys):
    reader = StubReader()
    raw = make_note(reader, "four2", BODY4, doc_type="meeting_notes", title="Планёрка", date="3 ноября")
    answers = {"roots": roots(obj("x", "work", "Свести отчёт", Q4["x"]), obj("z", "work", "Заказать воду", Q4["z"])),
               "subtypes:work": subtypes(subtype("s1", "x", "Task"), subtype("s2", "x", "Milestone")), "links": links()}
    p, outcome = staged_note(env, reader, raw, CID, answers)
    err = capsys.readouterr().err
    assert outcome.result == "handoff" and "ANSWER_REJECTED" not in err
    draft = json.loads(env.store.one("SELECT draft_json FROM draft_drafts WHERE run=?", (outcome.run,))["draft_json"])
    subs = {i["id"]: i for i in draft["items"] if i["kind"] == "subtype"}
    assert "dropped" not in subs["s1"] and subs["s2"]["dropped"] == "subtype_repeated"
    assert {i["id"]: (i["type"], i["type_by"]) for i in draft["items"] if i["kind"] == "object"} == {
        "x": ("task", "model"), "z": ("work", "kept")}
    assert "kept=1" in next(l for l in err.splitlines() if "SUBTYPES_DECIDED" in l)


def test_with_the_base_registry_no_subtypes_pass_runs_and_a_staged_run_makes_two_requests(tmp_path):
    e = Env(tmp_path, level=4)
    with e.store.tx():
        ObjectIndex(e.store).add_object("person", "Берик Нурланов", ["я"], run=None, owner=True)
    reader = StubReader()
    raw = make_note(reader, "four3", BODY4, doc_type="meeting_notes", title="Планёрка", date="3 ноября")
    answers = {"roots": roots(obj("a", "work", "Отправить план", Q4["a"]), obj("b", "Task", "Заказать воду", Q4["z"]),
                              obj("s", "System work", "Деплой", Q4["r"])),
               "links": links()}
    p, outcome = staged_note(e, reader, raw, CID, answers)
    assert outcome.result == "handoff"
    assert [c["stage"] for c in e.store.q("SELECT stage FROM draft_calls WHERE run=? ORDER BY attempt", (outcome.run,))] == ["roots", "links"]
    draft = json.loads(e.store.one("SELECT draft_json FROM draft_drafts WHERE run=?", (outcome.run,))["draft_json"])
    by_id = {i["id"]: i for i in draft["items"] if i["kind"] == "object"}
    assert (by_id["a"]["type"], by_id["a"]["type_by"]) == ("work", "root") and (by_id["b"]["type"], by_id["b"]["type_by"]) == ("task", "root")
    assert by_id["s"]["reserved"] is True and by_id["s"]["decision"] == "reserved_type"        # System work is made by code
    assert not [o for o in outcome.batch["objects"] if o.get("name") == "Деплой"]


# ---- AC-5: the range check

BODY5 = ("# Заметка\n\nЛейла Аманова работает в компании Бета Ресурс. Проект Альфа идёт.\n\n"
         "Понятие Тихий совет обсуждали на встрече. Лейла вступила в клуб по интересам.")
Q5 = {"p": "Лейла Аманова работает в компании Бета Ресурс.", "pr": "Проект Альфа идёт.",
      "x": "Понятие Тихий совет обсуждали на встрече.", "l": "Лейла вступила в клуб по интересам."}


def test_a_link_out_of_range_proposed_or_to_an_unknown_endpoint_makes_no_claim_and_stays_in_the_draft(env, capsys):
    reader = StubReader()
    raw = make_note(reader, "five", BODY5, doc_type="note")
    answers = {
        "roots": roots(
            obj("p", "person", "Лейла Аманова", Q5["p"]), obj("o", "organization", "Бета Ресурс", Q5["p"]),
            obj("pr", "Project", "Альфа", Q5["pr"]), obj("x", "tp1", "Тихий совет", Q5["x"]),
            obj("q", "person", "Призрак", "Этого в заметке нет."),
            proposal("tp1", "root", "Понятие", "An idea treated as a thing.", Q5["x"])),
        "links": links(
            link("l1", "member_of", "p", "pr", Q5["pr"]), link("l2", "member_of", "C-NOTE", "o", Q5["p"]),
            link("l3", "tpl", "p", "o", Q5["l"]), link("l4", "member_of", "x", "o", Q5["x"]),
            link("l5", "member_of", "p", "q", Q5["p"]), link("l6", "mentioned_in", "p", "C-NOTE", Q5["p"]),
            link("l7", "tpm", "p", "o", Q5["p"]), link("l8", "member_of", "p", "o", Q5["p"]),
            proposal("tpl", "link", "Вступил в", "A person joined a club.", Q5["l"]),
            proposal("tpm", "link", "Member of", "A person belongs to an organization.", Q5["p"])),
    }
    p, outcome = staged_note(env, reader, raw, CID, answers)
    err = capsys.readouterr().err
    assert outcome.result == "handoff"
    line = next(l for l in err.splitlines() if "LINKS_CHECKED" in l)
    for part in ("links=8", "ok=3", "out_of_range=3", "proposed=1", "endpoint_unknown=1", "outside_backfill=0"):
        assert part in line
    assert "PROPOSALS_FOUND" in err and "existing_type=1" in next(l for l in err.splitlines() if "PROPOSALS_FOUND" in l)
    draft = json.loads(env.store.one("SELECT draft_json FROM draft_drafts WHERE run=?", (outcome.run,))["draft_json"])
    ranges = {i["id"]: i["range"] for i in draft["items"] if i["kind"] == "link"}
    assert ranges == {"l1": "out_of_range", "l2": "out_of_range", "l3": "proposed", "l4": "out_of_range", "l5": "endpoint_unknown",
                      "l6": "ok", "l7": "ok", "l8": "ok"}
    items = {i["id"]: i for i in draft["items"]}
    assert items["l7"]["type"] == "member_of" and items["l7"]["via_proposal"] == "tpm"
    assert items["tpm"]["outcome"] == "existing_type" and items["tpm"]["resolved_type"] == "member_of"
    assert items["x"]["type"] is None and items["x"]["decision"] == "proposed" and items["x"]["instance"]["proposal_key"] == "r.tp1"
    assert items["l3"]["instance"] == {"level": "link", "proposal": "tpl", "proposal_key": "l.tpl"}
    rows = {r["key"]: r for r in draft["proposals"]}
    assert rows["l.tpm"]["outcome"] == "existing_type" and rows["l.tpm"]["resolved_type"] == "member_of"
    assert rows["r.tp1"]["outcome"] == "new" and rows["r.tp1"]["entry"] == "P-0001"
    model_claims = [c for c in outcome.batch["claims"] if c["origin"] == "model"]
    assert sorted(c["relation"] for c in model_claims) == ["member_of", "member_of", "mentioned_in"]
    assert not any(o.get("name") == "Тихий совет" for o in outcome.batch["objects"])      # a root-level instance makes no object
    # the export leaves out the proposals, the instance, the links that are not in range and what they carry
    v1 = draft_mod.export_v1(draft, object_names={"person": "Person"}, link_names={"member_of": "member of"})
    assert {i["id"] for i in v1["items"] if i["kind"] == "link"} == {"l6", "l7", "l8"}
    assert {i["id"] for i in v1["items"] if i["kind"] == "object"} == {"p", "o", "pr"} and not any(
        i["kind"] in ("subtype", "type_proposal") for i in v1["items"])


# ---- ids across passes, failures, the shortcut and the versions

def basic_answers(**more):
    return {"roots": roots(obj("p1", "person", "Камила Нурланова", Q_WORK), obj("o1", "organization", "Альфа Ресурс", Q_WORK)),
            "links": links(link("l1", "member_of", "p1", "o1", Q_WORK)), **more}


def test_a_links_answer_that_reuses_a_roots_id_is_refused_and_the_retry_is_taken(env, capsys):
    reader = StubReader()
    raw = note(reader)
    answers = basic_answers()
    answers["links"] = [links(link("p1", "member_of", "p1", "o1", Q_WORK)), answers["links"]]
    p, outcome = staged_note(env, reader, raw, CID, answers)
    err = capsys.readouterr().err
    assert outcome.result == "handoff" and "reason=id_repeated" in err
    draft = json.loads(env.store.one("SELECT draft_json FROM draft_drafts WHERE run=?", (outcome.run,))["draft_json"])
    assert draft["failures"] == [{"stage": "links", "attempt": 1, "reason": "id_repeated"}]
    assert [i["key"] for i in draft["items"] if i["kind"] == "link"] == ["l.l1"]
    assert draft["items"][-1]["from"] == "p1" and draft["items"][-1]["from_key"] == "r.p1"


def test_a_pass_that_fails_the_schema_twice_ends_the_run_and_the_draft_names_the_pass(env):
    reader = StubReader()
    raw = note(reader)
    answers = basic_answers()
    answers["links"] = [links({"id": "l1", "kind": "link"}), "not json"]
    p, outcome = staged_note(env, reader, raw, CID, answers)
    assert (outcome.result, outcome.reason) == ("not_done", "schema_failed")
    row = env.store.one("SELECT * FROM run_runs WHERE run=?", (outcome.run,))
    assert row["result"] == "not_done" and row["reason"] == "schema_failed" and row["mode"] == "staged"
    draft = env.store.one("SELECT * FROM draft_drafts WHERE run=?", (outcome.run,))
    assert draft["status"] == "schema_failed" and draft["draft_version"] == 3
    assert json.loads(draft["draft_json"])["failures"] == [{"stage": "links", "attempt": 1, "reason": "field_missing"},
                                                          {"stage": "links", "attempt": 2, "reason": "not_json"}]
    assert [c["stage"] for c in env.store.q("SELECT stage FROM draft_calls WHERE run=? ORDER BY attempt", (outcome.run,))] == [
        "roots", "links", "links"]
    assert env.store.q("SELECT * FROM idx_objects WHERE run=?", (outcome.run,)) == []        # nothing is written


def test_a_pass_whose_answer_is_not_given_has_an_empty_answer(env):
    reader = StubReader()
    raw = note(reader)
    p, outcome = staged_note(env, reader, raw, CID, {"roots": roots(obj("w", "work", "Дело", Q_PROJECT))})
    assert outcome.reason == "schema_failed"
    draft = json.loads(env.store.one("SELECT draft_json FROM draft_drafts WHERE run=?", (outcome.run,))["draft_json"])
    assert draft["failures"][0] == {"stage": "subtypes:work", "attempt": 1, "reason": "not_json"}


def test_a_link_to_the_note_and_to_a_roots_item_reaches_the_batch_by_its_stored_id(env):
    reader = StubReader()
    raw = note(reader)
    p, outcome = staged_note(env, reader, raw, CID, basic_answers())
    claims = [c for c in outcome.batch["claims"] if c["relation"] == "member_of"]
    assert len(claims) == 1 and claims[0]["subject"]["ref"].startswith("object:") and claims[0]["object"]["ref"].startswith("object:")
    assert claims[0]["quote"] == Q_WORK and claims[0]["unit"] == "fragment:2"
    draft = json.loads(env.store.one("SELECT draft_json FROM draft_drafts WHERE run=?", (outcome.run,))["draft_json"])
    assert all(i["anchor"] == "f2" for i in draft["items"] if i.get("quote_found"))        # the reader's anchor of the fragment
    mentioned = [c for c in outcome.batch["claims"] if c["relation"] == "mentioned_in" and c["origin"] == "code"]
    assert len(mentioned) >= 2


def test_a_new_registry_version_leaves_a_read_note_unchanged_and_the_run_records_the_versions(env):
    reader = StubReader()
    raw = note(reader)
    p, first = staged_note(env, reader, raw, CID, basic_answers())
    hand_off(env, p, first)
    assert env.store.one("SELECT registry_version, registry_release, mode FROM run_runs WHERE run=?", (first.run,)) == {
        "registry_version": "0.1", "registry_release": 0, "mode": "staged"}
    p2, again = staged_note(env, reader, raw, CID, {})
    assert (again.result, again.reason) == ("unchanged", "unchanged")
    # a registry of another version (a file the store records is composed by the commands; here the object is swapped)
    p3, other = staged_note(env, reader, raw, CID, {})
    p3.registry.version = "0.1.1"
    p3.registry.release_count = 1
    from kos_graph.extraction import run as run_mod
    out = run_mod.process_note(p3, content_id=CID, note=raw, epoch=1, file="F", modified_at="2026-11-03T12:00:00.000Z")
    assert out.result == "unchanged"                                          # the registry version is no part of the shortcut
    # a single run of the same note is a new extraction: another extractor version and digest
    from extraction_support import params
    from kos_graph.extraction import model as model_mod
    single = params(env.store, model_mod.InjectedSource(["{\"items\": []}"]), reader)
    s_out = run_mod.process_note(single, content_id=CID, note=raw, epoch=1, file="F", modified_at="2026-11-03T12:00:00.000Z")
    assert s_out.result == "handoff"
    assert env.store.one("SELECT mode, extractor_version FROM run_runs WHERE run=?", (s_out.run,)) == {
        "mode": "single", "extractor_version": "2.12"}


def test_a_fill_or_a_backfill_run_is_never_the_run_the_shortcut_compares(env):
    reader = StubReader()
    raw = note(reader)
    p, first = staged_note(env, reader, raw, CID, basic_answers())
    hand_off(env, p, first)
    from kos_graph.extraction import persist
    with env.store.tx():
        persist.start_run(env.store, run="fill-run", run_id="r", trigger="fill", content_id=CID, note_content_id="sha256:x",
                          epoch=1, extractor_version="3", prompt_digest="-", registry_version="0.1.1", model="none",
                          injected=False, mode="fill", registry_release=1, from_run=first.run)
        persist.finish_run(env.store, "fill-run", "done", None, {})
    assert persist.latest_done(env.store, CID)["run"] == first.run


# ---- the real call: system lines, bodies, faults

def real_source(tmp_path, *replies):
    from test_extraction_model import ok, source
    src, transport, sleeps = source(tmp_path, *[ok(r) for r in replies])
    return src, transport


def run_real(env, reader, raw, src, tmp):
    from kos_graph.extraction import run as run_mod
    from extraction_support import params
    p = params(env.store, src, reader, passes="staged")
    return run_mod.process_note(p, content_id=CID, note=raw, epoch=1, file="F", modified_at="2026-11-03T12:00:00.000Z")


def test_each_request_carries_its_passes_system_line_and_its_prompt_rendered_with_the_stored_blocks(env, tmp_path):
    reader = StubReader()
    raw = note(reader)
    a = basic_answers()
    src, transport = real_source(tmp_path, a["roots"], a["links"])
    outcome = run_real(env, reader, raw, src, tmp_path)
    assert outcome.result == "handoff" and len(transport.calls) == 2
    bodies = [json.loads(c[2]) for c in transport.calls]
    assert [b["messages"][0]["content"] for b in bodies] == [prompt_mod.SYSTEM_LINES["roots"], prompt_mod.SYSTEM_LINES["links"]]
    stored = blocks_of(env, outcome.run)
    stored_roots = {**{k: prompt_mod.stage_block(v) for k, v in stored.items()},
                    **{k: prompt_mod.stage_block(v) for k, v in blocks_of(env, outcome.run, "roots").items()}}
    assert bodies[0]["messages"][1]["content"] == prompt_mod.render_stage("roots", stored_roots, "0.1")
    links_blocks = {k: prompt_mod.stage_block(v) for k, v in blocks_of(env, outcome.run, "links").items()}
    assert bodies[1]["messages"][1]["content"] == prompt_mod.render_stage("links", links_blocks, "0.1")
    import hashlib
    for call, row in zip(transport.calls, env.store.q("SELECT * FROM draft_calls WHERE run=? ORDER BY attempt", (outcome.run,))):
        assert row["request_sha256"] == hashlib.sha256(call[2]).hexdigest() and row["request_body"] == call[2].decode()


def test_malformed_stage_makes_the_first_real_answer_of_that_pass_malformed_and_the_retry_carries_the_reason(env, tmp_path, capsys):
    fault.arm("malformed_stage:links")
    reader = StubReader()
    raw = note(reader)
    a = basic_answers()
    src, transport = real_source(tmp_path, a["roots"], a["links"], a["links"])
    outcome = run_real(env, reader, raw, src, tmp_path)
    err = capsys.readouterr().err
    assert outcome.result == "handoff" and len(transport.calls) == 3
    first, second = (json.loads(transport.calls[1][2]), json.loads(transport.calls[2][2]))
    assert second["messages"][:2] == first["messages"] and len(second["messages"]) == 3        # the first body with one more message
    assert second["messages"][2] == {"role": "user", "content": (
        "Your previous answer was refused: not_json at $. Write the whole JSON object again and follow the rules above.")}
    assert transport.calls[1][2] != transport.calls[2][2]                       # so its digest differs
    assert err.count("FAULT_FIRED") == 1 and "fault=malformed_stage:links" in err
    rows = env.store.q("SELECT attempt, stage, rejection FROM draft_calls WHERE run=? ORDER BY attempt", (outcome.run,))
    assert [(r["attempt"], r["stage"], r["rejection"]) for r in rows] == [(1, "roots", None), (2, "links", "not_json"), (3, "links", None)]


def test_a_links_pass_with_two_length_answers_ends_schema_failed_with_its_draft_kept_and_nothing_handed_over(env, tmp_path):
    """Amendment 31: a truncated answer is rejected `answer_truncated` before the schema check, whatever its text."""
    import json as _json
    from test_extraction_model import ok, source
    reader = StubReader()
    raw = note(reader)
    a = basic_answers()

    def cut(text):
        reply = ok(text)
        body = _json.loads(reply.body)
        body["choices"][0]["finish_reason"] = "length"
        reply.body = _json.dumps(body).encode()
        return reply

    src, transport, _ = source(tmp_path, ok(a["roots"]), cut(a["links"]), cut(a["links"]))
    outcome = run_real(env, reader, raw, src, tmp_path)
    assert (outcome.result, outcome.reason) == ("not_done", "schema_failed") and len(transport.calls) == 3
    draft = env.store.one("SELECT * FROM draft_drafts WHERE run=?", (outcome.run,))
    assert draft["status"] == "schema_failed"
    assert _json.loads(draft["draft_json"])["failures"] == [{"stage": "links", "attempt": 1, "reason": "answer_truncated"},
                                                          {"stage": "links", "attempt": 2, "reason": "answer_truncated"}]
    rows = env.store.q("SELECT stage, rejection FROM draft_calls WHERE run=? ORDER BY attempt", (outcome.run,))
    assert [(r["stage"], r["rejection"]) for r in rows] == [("roots", None), ("links", "answer_truncated"), ("links", "answer_truncated")]
    assert env.store.q("SELECT * FROM idx_objects WHERE run=?", (outcome.run,)) == []
    second = _json.loads(transport.calls[2][2])
    assert len(second["messages"]) == 3 and "answer_truncated at $." in second["messages"][2]["content"]


def test_a_run_whose_request_times_out_ends_model_unavailable_and_keeps_the_failed_request_row(env, tmp_path):
    from test_extraction_model import ok, source
    reader = StubReader()
    raw = note(reader)
    src, transport, sleeps = source(tmp_path, ok(basic_answers()["roots"]), TimeoutError(), ok("{}"))
    outcome = run_real(env, reader, raw, src, tmp_path)
    assert (outcome.result, outcome.reason) == ("not_done", "model_unavailable") and len(transport.calls) == 2 and sleeps == []
    rows = env.store.q("SELECT stage, rejection, answer_body FROM draft_calls WHERE run=? ORDER BY attempt", (outcome.run,))
    assert [(r["stage"], r["rejection"]) for r in rows] == [("roots", None), ("links", "timeout")] and not rows[1]["answer_body"]


def test_malformed_first_fires_on_the_roots_pass_of_a_staged_run(env, tmp_path):
    fault.arm("malformed_first")
    reader = StubReader()
    raw = note(reader)
    a = basic_answers()
    src, transport = real_source(tmp_path, a["roots"], a["roots"], a["links"])
    outcome = run_real(env, reader, raw, src, tmp_path)
    assert outcome.result == "handoff"
    assert [r["stage"] for r in env.store.q("SELECT stage FROM draft_calls WHERE run=? ORDER BY attempt", (outcome.run,))] == [
        "roots", "roots", "links"]


def test_every_fault_value_is_valid_and_another_is_not():
    for good in ("exit:after_object:1", "exit:after_value:3", "malformed_first", "exit:after_fill:2", "malformed_stage:roots",
                 "malformed_stage:subtypes", "malformed_stage:links", "malformed_stage:backfill"):
        assert fault.valid(good)
    for bad in ("malformed_stage:other", "malformed_stage:", "exit:after_fill:0", "exit:after_fill", "malformed"):
        assert not fault.valid(bad)
    fault.arm("exit:after_fill:2")
    fault.after_fill()                       # the first fill does not fire it
    fault.arm("malformed_stage:links")
    assert fault.malformed_stage("links") and not fault.malformed_stage("links") and not fault.malformed_stage("roots")
    fault.new_note_run()
    assert fault.malformed_stage("links")


def test_the_single_run_is_kept_exactly_one_request_its_system_line_its_digest_and_a_version_two_draft(env, tmp_path):
    from kos_graph.extraction import model as model_mod, run as run_mod
    from extraction_support import params
    reader = StubReader()
    raw = note(reader)
    src, transport = real_source(tmp_path, json.dumps({"items": [obj("p1", "person", "Камила Нурланова", Q_WORK)]}))
    p = params(env.store, src, reader)                       # the helper's default is `single`
    assert p.passes == "single"
    outcome = run_mod.process_note(p, content_id=CID, note=raw, epoch=1, file="F", modified_at="2026-11-03T12:00:00.000Z")
    assert outcome.result == "handoff" and len(transport.calls) == 1
    body = json.loads(transport.calls[0][2])
    assert body["messages"][0]["content"] == model_mod.SYSTEM_LINE == "You extract objects and links from one note. Reply with JSON only."
    row = env.store.one("SELECT * FROM run_runs WHERE run=?", (outcome.run,))
    assert (row["mode"], row["extractor_version"], row["registry_release"]) == ("single", "2.12", 0)
    assert row["prompt_digest"].startswith("027756e1") and row["prompt_digest"] == prompt_mod.digest()
    draft = env.store.one("SELECT * FROM draft_drafts WHERE run=?", (outcome.run,))
    assert draft["draft_version"] == 2 and "key" not in json.loads(draft["draft_json"])["items"][0]
    assert env.store.q("SELECT * FROM draft_stage_blocks") == [] and env.store.q("SELECT stage FROM draft_calls") == [{"stage": None}]
    assert env.store.q("SELECT * FROM inbox_entries") == []
    assert body["messages"][1]["content"] == prompt_mod.render(
        {k: prompt_mod.stage_block(v) for k, v in blocks_of(env, outcome.run).items()}, "0.1")
