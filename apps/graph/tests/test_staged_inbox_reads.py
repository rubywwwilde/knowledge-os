"""What a staged run reads of the inbox: the blocks of proposed and rejected types, the forms by which a name typed in an answer is
an entry's or a registry type's, and an instance of an open entry (SPEC-074 slice 2)."""

import json

import pytest

from kos_graph import fault
from kos_graph.extraction import model as model_mod
from kos_graph.extraction.index import ObjectIndex
from kos_graph.inbox import read

from extraction_support import StubReader, link, obj
from helpers import Env, work_ext
from staged_support import add_decision, add_entry, add_instances, hand_off, links, proposal, roots, staged_note, subtype, subtypes
from test_staged_run import CID, Q_IDEA, Q_PROJECT, Q_WORK, blocks_of, note

BUILTIN = "\n".join(f"- {n} (built into the app; never propose it)" for n in ("thing", "file", "folder", "text"))


@pytest.fixture
def env(tmp_path):
    e = Env(tmp_path, extra_registry=[work_ext(tmp_path)], level=4)
    with e.store.tx():
        ObjectIndex(e.store).add_object("person", "Берик Нурланов", ["я"], run=None, owner=True)
    return e


@pytest.fixture(autouse=True)
def _fault():
    fault.arm(None)


def test_the_pending_block_lists_open_entries_of_the_level_most_notes_first_then_entry_id_and_at_most_forty(env):
    s = env.store
    add_entry(s, "P-0001", "Идея", "root", definition="An idea.")
    add_entry(s, "P-0002", "Книга", "root", status="deferred", definition="A book.")
    add_entry(s, "P-0003", "Тема", "root", status="accepted", definition="A topic.")
    add_entry(s, "P-0004", "Курс", "root", status="rejected")
    add_entry(s, "P-0005", "Встреча подряд", "subtype", parent="work", definition="A series.")
    add_entry(s, "P-0006", "Подписан", "link", definition="Who signed.")
    add_entry(s, "P-0007", "Старая", "root", status="applied")
    add_entry(s, "P-0008", "Слитая", "root", status="merged", merged_into="P-0001")
    add_instances(s, "P-0002", "sha256:a", "sha256:b")
    add_instances(s, "P-0003", "sha256:a")
    assert read.pending_block(s, "root") == "- Книга: A book.\n- Тема: A topic.\n- Идея: An idea."
    assert read.pending_block(s, "subtype", "work") == "- Встреча подряд: A series." and read.pending_block(s, "subtype", "person") == "(none)"
    assert read.pending_block(s, "link") == "- Подписан: Who signed."
    for i in range(10, 60):
        add_entry(s, f"P-{i:04d}", f"Тип{i}", "root", definition="x")
    assert len(read.pending_block(s, "root").splitlines()) == 40


def test_the_do_not_propose_block_lists_rejected_entries_with_their_other_forms_latest_decision_first(env):
    s = env.store
    add_entry(s, "P-0001", "Идея", "root", status="rejected", forms=["Идеи", "Idea"])
    add_entry(s, "P-0002", "Курс", "root", status="rejected")
    add_entry(s, "P-0003", "Тема", "root")
    add_decision(s, "P-0001")
    add_decision(s, "P-0002")
    assert read.do_not_propose_block(s, "root") == BUILTIN + "\n- Курс\n- Идея; Idea; Идеи"          # the latest form first
    assert read.do_not_propose_block(s, "link") == "(none)"


def test_the_do_not_propose_line_shows_the_name_and_at_most_four_other_forms_the_latest_run_first(env):
    s = env.store
    add_entry(s, "P-0001", "Ритуал", "root", status="rejected")
    with s.tx():
        for n, (form, run) in enumerate([("ритуалы", "00000001"), ("Ритуалов", "00000003"), ("ритуалу", "00000002"),
                                        ("ритуале", None), ("ритуалом", "00000002"), ("ритуальный", "00000001")]):
            s.conn.execute("INSERT INTO inbox_forms (entry_id, form, normalised, latin_key, stem_key, run) VALUES ('P-0001',?,?,?,?,?)",
                           (form, form.casefold(), form.casefold(), form.casefold(), run))
    add_decision(s, "P-0001")
    # by run, latest first; one run's forms by the later row first; a form with no run is the oldest; five others, four shown
    assert read.do_not_propose_block(s, "root") == BUILTIN + "\n- Ритуал; Ритуалов; ритуалом; ритуалу; ритуальный"


def test_a_staged_run_shows_the_pass_the_open_and_the_rejected_entries_of_its_level(env):
    add_entry(env.store, "P-0001", "Идея", "root", definition="An idea.")
    add_entry(env.store, "P-0002", "Курс", "root", status="rejected", forms=["Курсы"])
    add_entry(env.store, "P-0003", "Сессия", "subtype", parent="work", definition="One session.")
    add_entry(env.store, "P-0004", "Подписан", "link", definition="Who signed.")
    add_decision(env.store, "P-0002")
    reader = StubReader()
    raw = note(reader)
    answers = {"roots": roots(obj("w", "work", "Запуск", Q_PROJECT)), "subtypes:work": subtypes(subtype("s", "w", "Project")), "links": links()}
    _, outcome = staged_note(env, reader, raw, CID, answers)
    assert blocks_of(env, outcome.run, "roots") == {"pending": "- Идея: An idea.", "do_not_propose": BUILTIN + "\n- Курс; Курсы"}
    assert blocks_of(env, outcome.run, "subtypes:work")["pending"] == "- Сессия: One session."
    assert blocks_of(env, outcome.run, "subtypes:work")["do_not_propose"] == BUILTIN
    assert blocks_of(env, outcome.run, "links")["pending"] == "- Подписан: Who signed."


def test_a_form_typed_in_an_answer_is_an_open_entrys_a_merged_entrys_or_a_registry_types(env):
    s = env.store
    add_entry(s, "P-0001", "Идея", "root", forms=["Идеи"])
    add_entry(s, "P-0002", "Концепция", "root", status="merged", merged_into="P-0001")
    add_entry(s, "P-0003", "Книга", "root", status="merged", merged_into="work")
    add_entry(s, "P-0004", "Курс", "root", status="rejected")
    add_entry(s, "P-0005", "Сборник", "root", status="merged", merged_into="P-0002")
    add_entry(s, "P-0006", "Применён", "root", status="applied")
    forms = read.form_index(s, "root")
    assert forms["идея"] == ("entry", "P-0001") and forms["идеи"] == ("entry", "P-0001")
    assert forms["концепция"] == ("entry", "P-0001") and forms["сборник"] == ("entry", "P-0001")     # through the merges
    assert forms["книга"] == ("type", "work") and "курс" not in forms and "применён" not in forms
    assert read.form_index(s, "link") == {}


def test_an_object_typed_by_an_open_entrys_name_is_an_instance_of_that_entry_with_no_proposal_item(env):
    add_entry(env.store, "P-0001", "Идея", "root", definition="An idea.")
    reader = StubReader()
    raw = note(reader)
    answers = {"roots": roots(obj("i", "идея", "Медленный институт", Q_IDEA), obj("p", "person", "Камила Нурланова", Q_WORK)),
               "links": links(link("l", "mentioned_in", "i", "C-NOTE", Q_IDEA))}
    p, outcome = staged_note(env, reader, raw, CID, answers)
    draft = json.loads(env.store.one("SELECT draft_json FROM draft_drafts WHERE run=?", (outcome.run,))["draft_json"])
    items = {i["id"]: i for i in draft["items"]}
    assert items["i"]["type"] is None and items["i"]["entry"] == "P-0001" and items["i"]["decision"] == "proposed"
    assert items["i"]["instance"] == {"level": "root", "entry": "P-0001"} and draft["proposals"] == []
    assert items["l"]["range"] == "out_of_range"                       # a root-level instance is out of range for every class
    assert blocks_of(env, outcome.run, "links")["objects"].splitlines()[0] == "i | proposed: Идея | Медленный институт"
    row = env.store.one("SELECT entry, stage FROM draft_items WHERE item_id='r.i'")
    assert row == {"entry": "P-0001", "stage": "roots"}
    assert not [i for i in outcome.batch["objects"] if i.get("name") == "Медленный институт"]


def test_a_made_by_code_type_is_kept_and_not_listed_to_the_links_pass(env):
    reader = StubReader()
    raw = note(reader)
    answers = {"roots": roots(obj("c", "Content", "Этот файл", Q_WORK), obj("p", "person", "Камила Нурланова", Q_WORK),
                              obj("s", "System work", "Ночной запуск", Q_WORK)),
               "links": links(link("l", "member_of", "c", "p", Q_WORK))}
    # `c` is not listed, so the link naming it is dropped (`unknown_reference`), not the answer
    p, outcome = staged_note(env, reader, raw, CID, answers)
    assert outcome.result == "handoff"
    draft = json.loads(env.store.one("SELECT draft_json FROM draft_drafts WHERE run=?", (outcome.run,))["draft_json"])
    assert draft["failures"] == []
    assert next(i for i in draft["items"] if i["id"] == "l")["dropped"] == "unknown_reference"
    assert "c |" not in blocks_of(env, outcome.run, "links")["objects"] and "s |" not in blocks_of(env, outcome.run, "links")["objects"]
    assert {i["id"]: i["decision"] for i in draft["items"] if i["kind"] == "object"} == {"c": "reserved_type", "p": "new", "s": "reserved_type"}
    assert not [o for o in outcome.batch["objects"] if o.get("name") in ("Этот файл", "Ночной запуск")]


def test_a_root_with_subtypes_in_an_extension_gets_its_own_pass_in_registry_order(tmp_path):
    ext = tmp_path / "ext.toml"
    ext.write_text('format = "kos-graph.registry/1"\nversion = "0.1"\n[[object_type]]\nkey = "student"\nname = "Student"\n'
                   'parent = "person"\nsince = "0.1"\n[[object_type]]\nkey = "milestone"\nname = "Milestone"\nparent = "work"\n'
                   'since = "0.1"\n')
    from kos_graph import registry
    reg = registry.load_with_base([ext])
    e = Env(tmp_path, extra_registry=[ext], level=4)
    with e.store.tx():
        ObjectIndex(e.store).add_object("person", "Берик Нурланов", ["я"], run=None, owner=True)
    reader = StubReader()
    raw = note(reader)
    answers = {"roots": roots(obj("p", "person", "Камила Нурланова", Q_WORK), obj("w", "work", "Запуск", Q_PROJECT)),
               "subtypes:person": subtypes(subtype("s1", "p", "Student")), "subtypes:work": subtypes(subtype("s2", "w", "Project")),
               "links": links()}
    p, outcome = staged_note(e, reader, raw, CID, answers, registry=reg)
    assert outcome.result == "handoff"
    assert [c["stage"] for c in e.store.q("SELECT stage FROM draft_calls WHERE run=? ORDER BY attempt", (outcome.run,))] == [
        "roots", "subtypes:person", "subtypes:work", "links"]
    draft = json.loads(e.store.one("SELECT draft_json FROM draft_drafts WHERE run=?", (outcome.run,))["draft_json"])
    assert {i["id"]: i["type"] for i in draft["items"] if i["kind"] == "object"} == {"p": "student", "w": "project"}
    assert [i["key"] for i in draft["items"] if i["kind"] == "subtype"] == ["s.person.s1", "s.work.s2"]


def test_a_model_that_is_unavailable_ends_the_run_with_no_draft(env, tmp_path):
    from test_extraction_model import source
    src, transport, _ = source(tmp_path, model_mod.Response(500, {}, b"{}"), model_mod.Response(500, {}, b"{}"),
                               model_mod.Response(500, {}, b"{}"), model_mod.Response(500, {}, b"{}"))
    reader = StubReader()
    raw = note(reader)
    from extraction_support import params
    from kos_graph.extraction import run as run_mod
    p = params(env.store, src, reader, passes="staged")
    src.sleep = lambda s: None
    outcome = run_mod.process_note(p, content_id=CID, note=raw, epoch=1, file="F", modified_at="2026-11-03T12:00:00.000Z")
    assert (outcome.result, outcome.reason) == ("not_done", "model_unavailable")
    assert env.store.one("SELECT result, reason, mode FROM run_runs WHERE run=?", (outcome.run,)) == {
        "result": "not_done", "reason": "model_unavailable", "mode": "staged"}
    assert env.store.q("SELECT * FROM draft_drafts WHERE run=?", (outcome.run,)) == []


def test_the_summary_events_count_proposals_and_instances_and_name_no_type(env, capsys):
    reader = StubReader()
    raw = note(reader)
    answers = {"roots": roots(obj("i", "tp", "Медленный институт", Q_IDEA), proposal("tp", "root", "Идея", "An idea.", Q_IDEA),
                              obj("p", "person", "Камила Нурланова", Q_WORK)), "links": links()}
    p, outcome = staged_note(env, reader, raw, CID, answers)
    hand_off(env, p, outcome)
    err = capsys.readouterr().err
    finished = next(l for l in err.splitlines() if "NOTE_RUN_FINISHED" in l)
    assert "proposals=1" in finished and "instances=1" in finished and "suppressed=0" in finished
    stage_lines = [l for l in err.splitlines() if "[stage]" in l or "STAGE_" in l]
    assert stage_lines and not any(w in err for w in ("Идея", "subtypes:work", "Медленный"))
    assert "stage=roots" in next(l for l in err.splitlines() if "STAGE_STARTED" in l)


def test_a_matched_item_is_listed_with_the_label_it_is_the_same_as_and_an_instances_match_is_not_used(env):
    index = ObjectIndex(env.store)
    with env.store.tx():
        index.add_object("person", "Камила Нурланова", [], run=None)
    reader = StubReader()
    raw = note(reader)
    answers = {"roots": roots(obj("p", "person", "Камила", Q_WORK, match="K-0001"),
                              obj("i", "tp", "Тихий совет", Q_IDEA, match="K-0001"), proposal("tp", "root", "Идея", "d", Q_IDEA)),
               "links": links()}
    p, outcome = staged_note(env, reader, raw, CID, answers)
    lines = blocks_of(env, outcome.run, "links")["objects"].splitlines()
    assert lines[0] == "p | person | Камила | same as K-0001" and lines[1] == "i | proposed: Идея | Тихий совет"
    assert "K-0001 | person | Камила Нурланова" in lines
