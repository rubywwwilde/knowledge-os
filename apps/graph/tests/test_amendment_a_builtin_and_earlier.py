"""SPEC-101 Amendment (a): the earlier readings' counts and quotes of an entry at zero, and the Lake's built-in types as the prompts, the
placement and the list see them (AC-12 to AC-15)."""

import json

import pytest

from kos_graph import fault
from kos_graph.extraction import EXTRACTOR_VERSION, HARNESS_STAGED_EXTRACTOR_VERSION, STAGED_EXTRACTOR_VERSION, persist, prompt as prompt_mod
from kos_graph.extraction.index import ObjectIndex
from kos_graph.harness import inputs as harness_inputs, passes
from kos_graph.extraction.registry_view import ModelView
from kos_graph.inbox import place, read, service
from kos_graph.inbox.keys import builtin_of

from extraction_support import StubReader, make_note, obj
from helpers import Env, work_ext
from staged_support import add_decision, add_entry, add_instances, hand_off, links, proposal, roots, staged_note

C1, C2 = ("sha256:" + c * 64 for c in "12")
SUFFIX = "(built into the app; never propose it)"
BUILTIN_LINES = [f"- {n} {SUFFIX}" for n in ("thing", "file", "folder", "text")]
COMMAND = "00000000-0000-7000-8000-000000000009"


@pytest.fixture
def env(tmp_path):
    e = Env(tmp_path, extra_registry=[work_ext(tmp_path)], level=4)
    with e.store.tx():
        ObjectIndex(e.store).add_object("person", "Берик Нурланов", ["я"], run=None, owner=True)
    return e


@pytest.fixture(autouse=True)
def _fault():
    fault.arm(None)


def add_run(store, run, content, result="done"):
    with store.tx():
        persist.start_run(store, run=run, run_id="r", trigger="cli", content_id=content, note_content_id="sha256:n", epoch=1,
                          extractor_version="3", prompt_digest="d", registry_version="0.1", model="m", injected=False, mode="staged")
        persist.finish_run(store, run, result, None, {})


def add_hits(store, entry, run, content, n, name="x"):
    with store.tx():
        for i in range(n):
            store.conn.execute(
                "INSERT INTO inbox_instances (entry_id, run, item_key, content_id, note_content_id, kind, level, name, quote, quote_found) "
                "VALUES (?,?,?,?,?,'object','root',?,?,1)", (entry, run, f"r.{i}", content, "sha256:n", name, f"quote of {run}"))


# ---- AC-12

def seeded(env):
    s = env.store
    for entry in ("P-0001", "P-0002", "P-0003"):
        add_entry(s, entry, {"P-0001": "Alpha", "P-0002": "Beta", "P-0003": "Gamma"}[entry], "root")
    for run in ("run-1", "run-2", "run-3"):
        add_run(s, run, C1)
    add_hits(s, "P-0001", "run-1", C1, 4)
    add_hits(s, "P-0002", "run-1", C1, 2)
    add_hits(s, "P-0002", "run-3", C1, 3)
    add_run(s, "run-4", C1, result="not_done")            # a run that did not finish counts nowhere
    add_hits(s, "P-0001", "run-4", C1, 7)
    return s


def test_ac12_an_entry_at_zero_keeps_its_earlier_counts_and_quotes_marked(env):
    s = seeded(env)
    shown = {e["entry"]: e for e in service.inbox_list(s, ["pending"])["entries"]}
    got = {k: (v["notes"], v["instances"], v["notes_ever"], v["instances_ever"]) for k, v in shown.items()}
    assert got == {"P-0001": (0, 0, 1, 4), "P-0002": (1, 3, 1, 3), "P-0003": (0, 0, 0, 0)}
    a = service.inbox_show(s, "P-0001", 10)
    assert a["notes"] == [C1] and "Notes (earlier readings): 1" in service.words_show(a)
    assert len(a["examples"]) == 4 and all(x["earlier"] and x["quote"] == "quote of run-1" for x in a["examples"])
    assert len(service.inbox_show(s, "P-0001", 2)["examples"]) == 2
    b = service.inbox_show(s, "P-0002", 10)
    assert len(b["examples"]) == 3 and all(not x["earlier"] and x["quote"] == "quote of run-3" for x in b["examples"])
    assert service.inbox_show(s, "P-0003")["examples"] == [] and service.inbox_show(s, "P-0003")["notes"] == []
    assert b["notes"] == [C1] and "Notes: 1" in service.words_show(b) and "earlier readings" not in service.words_show(b).split("\n")[2]
    assert "(earlier reading)" in service.words_show(a) and "(earlier reading)" not in service.words_show(b)


def test_ac12_similar_of_an_entry_at_zero_reads_its_earlier_instances(env):
    s = seeded(env)
    add_hits(s, "P-0003", "run-1", C1, 1, name="Тихий совет")      # the entry's only instance is in an earlier run
    add_hits(s, "P-0002", "run-3", C1, 0)
    assert [i["name"] for i in read.ever_instances(s, "P-0003")] == ["Тихий совет"]
    assert read.counted_instances(s, "P-0003") == []
    assert service.inbox_show(s, "P-0003")["similar"] is not None


# ---- AC-13

def test_ac13_both_routes_name_the_builtin_types_first_and_nothing_that_decides_a_reread_changes(env):
    s = env.store
    add_entry(s, "P-0001", "Курс", "root", status="rejected")
    add_decision(s, "P-0001")
    add_entry(s, "P-0002", "Files", "root")                      # a pending entry of a built-in name is not shown as proposed earlier
    add_entry(s, "P-0003", "Идея", "root", definition="An idea.")
    assert read.do_not_propose_block(s, "root").split("\n") == [*BUILTIN_LINES, "- Курс"]
    assert read.do_not_propose_block(s, "subtype", "work").split("\n")[:4] == BUILTIN_LINES
    assert read.do_not_propose_block(s, "link") == "(none)"
    assert read.pending_block(s, "root") == "- Идея: An idea."
    text = harness_inputs.registry_text(ModelView(env.reg), s, None, False)
    block = text.split("# Do not propose\n\nObject types:\n")[1].split("\n\nLink types:")[0]
    assert block.split("\n") == [*BUILTIN_LINES, "- Курс"]
    assert text.endswith("Link types:\n(none)\n") and "Files" not in text.split("# Types proposed earlier")[1].split("# Do not")[0]
    assert "system:" not in block and "Lake" not in block
    assert prompt_mod.staged_digest() == "16f1923a5ca0fddf41f2150eb44ad3af24ae4a8421dd2059879adc76e870e3f3"
    assert passes.passes_digest() == "184c5e2c7c8622a86fda3e1bb3b2ac9382b8ebc2287f7cac64e259af1fac0f1e"
    assert (EXTRACTOR_VERSION, STAGED_EXTRACTOR_VERSION, HARNESS_STAGED_EXTRACTOR_VERSION) == ("2.12", "3.12", "3.12.8")


def test_ac13_a_hundred_rejected_entries_are_all_still_listed_and_forty_others_are_shown_past_a_builtin_one(env):
    s = env.store
    for i in range(100):
        add_entry(s, f"P-{i + 1:04d}", f"Rejected{chr(97 + i // 26)}{chr(97 + i % 26)}x", "root", status="rejected")
    assert len(read.do_not_propose_block(s, "root").split("\n")) == 104
    add_entry(env.store, "P-0200", "File", "root")
    for i in range(40):
        add_entry(s, f"P-{300 + i:04d}", f"Pending{chr(97 + i // 26)}{chr(97 + i % 26)}x", "root")
    block = read.pending_block(s, "root").split("\n")
    assert len(block) == 40 and not any(line.startswith("- File") for line in block)


# ---- AC-14

Q1 = "Тихий совет собрался в среду."
Q2 = "Другой совет собрался в четверг."


def staged_with(env, reader, seed, cid, quote, items):
    raw = make_note(reader, seed, "# Заметка\n\n" + quote, doc_type="note")
    p, outcome = staged_note(env, reader, raw, cid, {"roots": roots(*items), "links": links()})
    assert outcome.result == "handoff"
    hand_off(env, p, outcome)
    return outcome


def test_ac14_a_proposal_of_a_builtin_name_is_not_placed_and_its_items_are_dropped_and_counted(env, capsys):
    reader = StubReader()
    add_entry(env.store, "P-0001", "File", "root", forms=("Files",))
    add_instances(env.store, "P-0001", C2)
    staged_with(env, reader, "a", C1, Q1, [
        proposal("p1", "root", "Files", "d", Q1), obj("i", "p1", "Тихий совет", Q1), obj("j", "file", "Тихий совет", Q1),
        proposal("p2", "root", "Filing", "d", Q1), obj("k", "p2", "Тихий совет", Q1),
        proposal("p3", "root", "Content", "d", Q1)])
    staged_with(env, reader, "b", "sha256:" + "3" * 64, Q2, [
        proposal("p1", "root", "Папки", "d", Q2), obj("i", "p1", "Другой совет", Q2)])
    err = capsys.readouterr().err
    assert "PROPOSALS_FOUND" in err and "builtin=1 builtin_items=2" in err and "builtin=1 builtin_items=1" in err
    assert "reserved=2" in err
    names = [e["name"] for e in env.store.q("SELECT * FROM inbox_entries ORDER BY entry_id")]
    assert names == ["File", "Filing"]
    e1 = env.store.one("SELECT * FROM inbox_entries WHERE entry_id='P-0001'")
    assert e1["status"] == "pending" and read.forms_of(env.store, "P-0001") == ["File", "Files"]
    assert len(env.store.q("SELECT * FROM inbox_instances WHERE entry_id='P-0001'")) == 1       # only the fixture's own
    rows = [(r["entry_id"], r["outcome"], r["resolved_to"]) for r in env.store.q("SELECT * FROM inbox_proposals ORDER BY proposal_id")]
    assert [v[2] for v in rows if v[1] == "existing_type"] == ["system:file", "content", "system:folder"]
    drafts = [json.loads(r["draft_json"]) for r in env.store.q("SELECT draft_json FROM draft_drafts ORDER BY draft_id")]
    assert [p["outcome"] for d in drafts[:1] for p in d["proposals"]] == ["builtin", "new", "existing_type"]
    reserved = {i["id"]: i for d in drafts[:1] for i in d["items"] if i["kind"] == "object"}
    assert reserved["i"]["reserved"] and reserved["j"]["reserved"] and not reserved["k"].get("reserved")
    assert reserved["i"]["builtin"] == reserved["j"]["builtin"] == "file"


def test_ac14_the_command_summary_splits_builtin_rows_from_existing_type_rows(env):
    s = env.store
    add_run(s, "run-1", C1)
    with s.tx():
        s.conn.execute("UPDATE run_runs SET run_id=? WHERE run='run-1'", (COMMAND,))
        for key, to in (("a", "system:file"), ("b", "system:folder"), ("c", "content")):
            s.conn.execute("INSERT INTO inbox_proposals (entry_id, run, draft_id, item_key, content_id, outcome, resolved_to) "
                           "VALUES (NULL,'run-1',1,?,?,'existing_type',?)", (key, C1, to))
    summary = place.command_summary(s, COMMAND)
    assert (summary["proposals_builtin"], summary["proposals_existing_type"]) == (2, 1)


def test_ac14_a_subtype_typed_by_a_builtin_name_is_dropped_and_its_object_keeps_its_root(env):
    from staged_support import subtype, subtypes
    reader = StubReader()
    raw = make_note(reader, "s", "# Заметка\n\n" + Q1, doc_type="note")
    answers = {"roots": roots(obj("w", "work", "Запуск", Q1)), "subtypes:work": subtypes(subtype("s", "w", "File")), "links": links()}
    p, outcome = staged_note(env, reader, raw, C1, answers)
    assert outcome.result == "handoff"
    item = next(i for i in outcome.draft["items"] if i["kind"] == "subtype")
    assert item["dropped"] == "builtin" and item["builtin"] == "file"
    assert next(i for i in outcome.draft["items"] if i["kind"] == "object")["type"] == "work"


# ---- AC-15

def test_ac15_the_list_names_the_builtin_type_of_an_entry_by_its_own_name(env):
    s = env.store
    names = [("File", "file"), ("files", "file"), ("Файлы", "file"), ("Файлов", "file"), ("Folder", "folder"), ("Папок", "folder"),
             ("Мәтін", "text"), ("Fail", None), ("Fails", None), ("Fille", None), ("Филе", None), ("Filing", None), ("Document", None)]
    for n, (name, _) in enumerate(names, 1):
        add_entry(s, f"P-{n:04d}", name, "root")
    add_entry(s, "P-0100", "File", "link")
    got = {e["name"]: e["builtin"] for e in service.inbox_list(s, ["pending"])["entries"] if e["kind"] == "object_type"}
    assert got == dict(names)
    assert [e["builtin"] for e in service.inbox_list(s, ["pending"])["entries"] if e["kind"] == "link_type"] == [None]
    assert service.inbox_show(s, "P-0001")["entry"]["builtin"] == "file"
    reg = service.compose_for_store(s, [], False, writing=False).registry
    assert not {"file", "folder", "text"} & set(reg.object_types)


def test_ac15_a_merge_into_another_entry_keeps_its_builtin_null_and_its_form_types_nothing(env):
    s = env.store
    add_entry(s, "P-0001", "File", "root")
    add_entry(s, "P-0002", "Документ", "root", definition="A document.")
    add_decision_row = service.inbox_merge(s, "r", "P-0001", "P-0002", by="tester", basis="invented")
    assert add_decision_row["status"] == "merged"
    target = next(e for e in service.inbox_list(s, ["pending"])["entries"] if e["entry"] == "P-0002")
    assert target["builtin"] is None and "File" in target["forms"]
    assert read.pending_block(s, "root") == "- Документ: A document."
    assert "file" not in read.form_index(s, "root")
    assert all(form != "file" for keys, _key, _inv in read.merged_type_forms(s, "root") for form in keys[:1])


def test_a_builtin_form_of_an_entry_never_types_an_item(env):
    s = env.store
    add_entry(s, "P-0001", "Документ", "root", forms=("File", "Договор"))
    add_entry(s, "P-0002", "Папка", "root", status="merged", merged_into="person")
    index = read.form_index(s, "root")
    assert "договор" in index and "документ" in index and "file" not in index and "папка" not in index
    assert read.merged_type_forms(s, "root") == []


def test_the_forms_table_matches_by_the_script_of_the_name_and_the_id_rule_holds_for_subtypes(env):
    from staged_support import subtype, subtypes
    meets = {"FILE": "file", "Files": "file", "Файлы": "file", "Файлов": "file", "Файлдар": "file", "Папки": "folder", "Папок": "folder",
             "Папкалар": "folder", "Тексты": "text", "Мәтіндер": "text", "Мәтін": "text", "Things": "thing"}
    nothing = ["Fail", "Fails", "Fille", "Филе", "Filing", "Textile", "Text message", "File system", "Document", "Gadget (File)", "Work (Thing)"]
    assert {n: builtin_of(n) for n in meets} == meets and [builtin_of(n) for n in nothing] == [None] * len(nothing)
    reader = StubReader()
    raw = make_note(reader, "s", "# Заметка\n\n" + Q1, doc_type="note")
    answers = {"roots": roots(obj("w", "work", "Запуск", Q1)),
               "subtypes:work": roots(proposal("sp", "subtype", "Folder", "d", Q1, parent="work"), subtype("s", "w", "sp")),
               "links": links()}
    p, outcome = staged_note(env, reader, raw, C1, answers)
    assert outcome.result == "handoff"
    item = next(i for i in outcome.draft["items"] if i["kind"] == "subtype")
    assert item["dropped"] == "builtin" and item["builtin"] == "folder"
    assert next(i for i in outcome.draft["items"] if i["kind"] == "object")["type"] == "work"
