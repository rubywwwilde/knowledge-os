"""SPEC-104 C10.3 and C11 (AC-38 placing half, AC-39): a proposal no item of the run uses makes no entry, no form and no row, and joins
and suppresses nothing; an item that names its own run's proposal by its name becomes that proposal's instance, after every other
resolution and the built-in check, and never when two proposals share the name's keys. Injected answers on the staged route; the
store is read with SQL. Invented data."""
import json

import pytest

from kos_graph import fault
from kos_graph.extraction import EXTRACTOR_VERSION, HARNESS_STAGED_EXTRACTOR_VERSION, STAGED_EXTRACTOR_VERSION
from kos_graph.extraction.index import ObjectIndex
from kos_graph.inbox import read

from extraction_support import StubReader, link, make_note, obj
from helpers import Env, work_ext
from staged_support import add_entry, links, proposal, roots, staged_note, subtype, subtypes

C1, C2 = ("sha256:" + c * 64 for c in "12")
Q1, Q2, Q3 = "The quiet council met on Wednesday.", "Mara Venn wrote to the guild.", "The guild kept a ledger of letters."


@pytest.fixture
def env(tmp_path):
    e = Env(tmp_path, extra_registry=[work_ext(tmp_path)], level=4)
    with e.store.tx():
        ObjectIndex(e.store).add_object("person", "Beric Nurlan", ["me"], run=None, owner=True)
    return e


@pytest.fixture(autouse=True)
def _fault():
    fault.arm(None)


def run(env, root_items, link_items=(), *, extra=None, cid=C1, seed="a", capsys=None):
    reader = StubReader()
    raw = make_note(reader, seed, "# Note\n\n" + "\n\n".join((Q1, Q2, Q3)), doc_type="note")
    answers = {"roots": roots(*root_items), "links": links(*link_items), **(extra or {})}
    p, outcome = staged_note(env, reader, raw, cid, answers)
    assert outcome.result == "handoff"
    return outcome


def entries(env):
    return env.store.q("SELECT * FROM inbox_entries ORDER BY entry_id")


def item(outcome, ident):
    return next(i for i in outcome.draft["items"] if i["id"] == ident)


def placed_line(capsys):
    return [line for line in capsys.readouterr().err.splitlines() if "PROPOSALS_FOUND" in line][-1]


# ---- AC-38: placing

def test_38_placing_with_uses_by_id_and_by_name_makes_three_entries_and_leaves_the_two_unused_proposals_out(env, capsys):
    outcome = run(env, [
        obj("a", "tp1", "The council", Q1), proposal("tp1", "root", "Council", "A body that meets.", Q1),
        obj("b", "Gathering", "The guild", Q3), proposal("tp2", "root", "Gathering", "People who meet.", Q3),
        proposal("tp3", "root", "Ledger", "A book of accounts.", Q3), proposal("tp4", "root", "Rite", "A fixed ceremony.", Q1)],
        [link("l", "tl", "a", "b", Q1), proposal("tl", "link", "Meets with", "One body meets another.", Q1),
         proposal("tl2", "link", "Reads", "One party reads another.", Q2)])
    line = placed_line(capsys)
    fields = dict(part.split("=", 1) for part in line.split() if "=" in part)
    assert (fields["no_instance"], fields["new"], fields["instances"]) == ("3", "3", "3")
    assert [e["name"] for e in entries(env)] == ["Council", "Gathering", "Meets with"]
    assert sorted(r["item_key"] for r in env.store.q("SELECT * FROM inbox_proposals")) == ["l.tl", "r.tp1", "r.tp2"]
    rows = {p["id"]: p["outcome"] for p in outcome.draft["proposals"]}
    assert rows == {"tp1": "new", "tp2": "new", "tp3": "no_instance", "tp4": "no_instance", "tl": "new", "tl2": "no_instance"}
    assert [f["form"] for f in env.store.q("SELECT form FROM inbox_forms ORDER BY entry_id")] == ["Council", "Gathering", "Meets with"]
    assert {i["entry_id"] for i in env.store.q("SELECT entry_id FROM inbox_instances")} == {"P-0001", "P-0002", "P-0003"}


def test_38_an_unused_proposal_neither_joins_an_open_entry_nor_is_suppressed_by_a_rejected_one(env, capsys):
    add_entry(env.store, "P-0001", "Ledger", "root", forms=("Account book",))
    add_entry(env.store, "P-0002", "Rite", "root", status="rejected", forms=("Ritual",))
    outcome = run(env, [obj("a", "tp1", "The council", Q1), proposal("tp1", "root", "Council", "A body that meets.", Q1),
                        proposal("tp2", "root", "Ledgers", "A book.", Q3), proposal("tp3", "root", "Rituals", "A ceremony.", Q1),
                        proposal("tp4", "root", "Account books", "A book.", Q3)])
    assert [p["outcome"] for p in outcome.draft["proposals"]] == ["new", "no_instance", "no_instance", "no_instance"]
    assert [(e["entry_id"], e["status"]) for e in entries(env)] == [("P-0001", "pending"), ("P-0002", "rejected"), ("P-0003", "pending")]
    assert read.forms_of(env.store, "P-0001") == ["Ledger", "Account book"] and read.forms_of(env.store, "P-0002") == ["Rite", "Ritual"]
    assert [r["outcome"] for r in env.store.q("SELECT * FROM inbox_proposals")] == ["new"]
    fields = dict(part.split("=", 1) for part in placed_line(capsys).split() if "=" in part)
    assert (fields["no_instance"], fields["joined"], fields["suppressed"], fields["new"]) == ("3", "0", "0", "1")


def test_38_a_used_proposal_still_joins_and_suppresses_as_today(env, capsys):
    add_entry(env.store, "P-0001", "Ledger", "root", forms=("Account book",))
    outcome = run(env, [obj("a", "tp1", "The guild book", Q3), proposal("tp1", "root", "Account books", "A book.", Q3)])
    assert [p["outcome"] for p in outcome.draft["proposals"]] == ["joined"] and len(entries(env)) == 1
    assert read.forms_of(env.store, "P-0001") == ["Ledger", "Account book", "Account books"]
    assert env.store.one("SELECT entry_id FROM inbox_instances")["entry_id"] == "P-0001"


def test_38_built_in_and_existing_type_proposals_are_handled_first_as_today_used_or_not(env, capsys):
    outcome = run(env, [proposal("tp1", "root", "Files", "d", Q1), proposal("tp2", "root", "Content", "d", Q2),
                        obj("a", "tp3", "The guild book", Q3), proposal("tp3", "root", "Ledger", "d", Q3)])
    assert [p["outcome"] for p in outcome.draft["proposals"]] == ["builtin", "existing_type", "new"]
    fields = dict(part.split("=", 1) for part in placed_line(capsys).split() if "=" in part)
    assert (fields["builtin"], fields["existing_type"], fields["no_instance"], fields["new"]) == ("1", "1", "0", "1")
    assert sorted(r["outcome"] for r in env.store.q("SELECT * FROM inbox_proposals")) == ["existing_type", "existing_type", "new"]


# ---- AC-39

def test_39_two_objects_naming_the_proposal_by_its_name_are_its_instances_and_make_one_entry_with_two_instances(env):
    outcome = run(env, [proposal("tp_practice", "root", "Practice", "A habit kept.", Q1),
                        obj("a", "Practice", "Weekly meeting", Q1), obj("b", "practices", "Letter writing", Q2)])
    for ident in ("a", "b"):
        i = item(outcome, ident)
        assert not i.get("dropped") and i["instance"]["proposal"] == "tp_practice" and i["instance"]["proposal_key"] == "r.tp_practice"
        assert i["type_as_given"] in ("Practice", "practices")
    [e] = entries(env)
    assert e["name"] == "Practice" and [i["item_key"] for i in env.store.q("SELECT * FROM inbox_instances ORDER BY instance_id")] == ["r.a", "r.b"]
    assert [p["outcome"] for p in outcome.draft["proposals"]] == ["new"]


def test_39_a_link_classed_by_the_name_of_its_link_proposal_is_its_instance_and_is_placed_with_it(env):
    outcome = run(env, [obj("p", "person", "Mara Venn", Q2), obj("g", "organization", "The guild", Q2)],
                  [link("l", "Author of", "p", "g", Q2), proposal("tp_author_of", "link", "author of", "One wrote the other.", Q2)])
    l = item(outcome, "l")
    assert not l.get("dropped") and l["instance"] == {"level": "link", "proposal": "tp_author_of", "proposal_key": "l.tp_author_of"}
    [e] = entries(env)
    assert (e["kind"], e["name"]) == ("link_type", "author of")
    [i] = env.store.q("SELECT * FROM inbox_instances")
    assert (i["entry_id"], i["kind"], i["level"], i["item_key"]) == ("P-0001", "link", "link", "l.l")


def test_39_a_proposal_resolved_to_an_existing_type_types_an_item_that_names_it_by_name(env):
    add_entry(env.store, "P-0001", "Gathering", "root", status="merged", merged_into="organization")   # a form merged into a registry type
    outcome = run(env, [obj("a", "Gatherings", "The guild", Q3), proposal("tp1", "root", "Gatherings", "A group.", Q3)])
    a = item(outcome, "a")
    assert not a.get("dropped") and a["type"] == "organization" and a["via_proposal"] == "tp1" and not a.get("instance")
    assert [e["entry_id"] for e in entries(env)] == ["P-0001"] and [p["outcome"] for p in outcome.draft["proposals"]] == ["existing_type"]


def test_39_two_proposals_whose_names_share_keys_make_the_name_ambiguous_and_the_item_is_dropped_as_today(env):
    outcome = run(env, [obj("a", "teaching", "Reading circle", Q1), proposal("tp1", "root", "Teaching", "d", Q1),
                        proposal("tp2", "root", "teachings", "d", Q1)])
    a = item(outcome, "a")
    assert a["dropped"] == "unknown_type" and not a.get("instance")
    assert entries(env) == [] and [p["outcome"] for p in outcome.draft["proposals"]] == ["no_instance", "no_instance"]


def test_39_what_resolved_before_still_resolves_the_same_way(env):
    add_entry(env.store, "P-0001", "Ritual", "root", forms=("Rites",))
    outcome = run(env, [obj("a", "tp1", "The council", Q1), proposal("tp1", "root", "Council", "d", Q1),
                        obj("b", "organization", "The guild", Q3), obj("c", "rites", "Wednesday meeting", Q1)])
    assert item(outcome, "a")["instance"]["proposal"] == "tp1"
    assert item(outcome, "b")["type"] == "organization" and not item(outcome, "b").get("instance")
    assert item(outcome, "c")["instance"] == {"level": "root", "entry": "P-0001"}


def test_39_a_link_naming_a_root_proposal_s_name_is_not_matched_and_an_object_naming_a_link_proposal_is_not_either(env):
    outcome = run(env, [obj("p", "person", "Mara Venn", Q2), obj("g", "organization", "The guild", Q2),
                        obj("x", "Meets with", "Wednesday meeting", Q1), proposal("tp1", "root", "Gathering", "d", Q1)],
                  [link("l", "Gathering", "p", "g", Q2), proposal("tl", "link", "Meets with", "d", Q1)])
    assert item(outcome, "l")["dropped"] == "unknown_type" and item(outcome, "x")["dropped"] == "unknown_type"
    assert entries(env) == []


def test_39_n_88_an_object_meets_root_proposals_and_a_subtype_item_meets_the_subtype_proposals_of_its_own_root(env):
    q = "Setting up the hall is not done."
    outcome = run(env, [obj("w", "work", "Hall setup", Q1), obj("z", "Event", "Wednesday meeting", Q1),
                        proposal("tr", "root", "Council", "d", Q1)],
                  extra={"subtypes:work": subtypes(subtype("s", "w", "event"),
                                                   proposal("tp", "subtype", "Event", "An event.", Q1, parent="Work"))})
    assert item(outcome, "z")["dropped"] == "unknown_type"                     # an object's type does not meet subtype proposals
    s = item(outcome, "s")
    assert not s.get("dropped") and s["instance"]["level"] == "subtype" and s["instance"]["proposal"] == "tp"
    assert [(e["name"], e["level"], e["parent"]) for e in entries(env)] == [("Event", "subtype", "work")]
    assert [p["outcome"] for p in outcome.draft["proposals"] if p["id"] == "tr"] == ["no_instance"]


def test_39_n_86_a_built_in_name_in_one_script_resolves_to_the_built_in_and_never_attaches_to_a_proposal_of_the_other_script(env):
    # "Файл" is the built-in `file`; "Fail" shares only its Latin key with it and is no built-in (`builtin_of` never uses the Latin key)
    outcome = run(env, [proposal("tp1", "root", "Fail", "d", Q1), obj("a", "Файл", "Wednesday meeting", Q1)])
    a = item(outcome, "a")
    assert a["builtin"] == "file" and a["reserved"] and not a.get("instance") and a["type"] is None
    assert entries(env) == [] and [p["outcome"] for p in outcome.draft["proposals"]] == ["no_instance"]


def test_39_n_86_the_same_holds_for_a_subtype_item(env):
    outcome = run(env, [obj("w", "work", "Hall setup", Q1)],
                  extra={"subtypes:work": subtypes(subtype("s", "w", "Папка"),
                                                   proposal("tp", "subtype", "Papka", "d", Q1, parent="Work"))})
    s = item(outcome, "s")
    assert s["dropped"] == "builtin" and s["builtin"] == "folder" and not s.get("instance") and entries(env) == []


def test_39_the_versions_and_the_prompt_digest_do_not_change(env):
    assert (EXTRACTOR_VERSION, STAGED_EXTRACTOR_VERSION, HARNESS_STAGED_EXTRACTOR_VERSION) == PINNED_VERSIONS
    outcome = run(env, [obj("a", "tp1", "The council", Q1), proposal("tp1", "root", "Council", "d", Q1)])
    assert outcome.draft["prompt_digest"] == PINNED_DIGEST and outcome.draft["extractor_version"] == PINNED_VERSIONS[1]


PINNED_VERSIONS = ("2.14", "3.14", "3.14.9")
PINNED_DIGEST = "4264b270da55810c07a0c96153712188ebe4027227ed23f3ed11c69c1b3a7d54"
