"""An entered link has managed Lake IDs, but no extraction index rows."""

import json

import pytest

from extraction_support import StubReader, answer, link, make_note, obj, params
from helpers import Env, batch, lake_id, person, sha
from kos_graph.extraction import model, run
from kos_graph.extraction.index import ObjectIndex
from kos_graph.store import Store
from test_extraction_cli import CID as FILE_CID, URL, process, run as command, stand  # noqa: F401
from test_extraction_run import hand_off

TASK = "submit the Aurora report"
QUOTE = f"Nora will {TASK} by 15 May 2027."
CID = sha(QUOTE)


@pytest.fixture
def env(tmp_path):
    e = Env(tmp_path)
    with e.store.tx():
        ObjectIndex(e.store).add_object("person", "Invented Owner", run=None, owner=True)
    return e


def enter(env, *, file="F", cid=CID, quote=QUOTE, people=("p",), relation="assigned_to", task=TASK):
    objects = [{"ref": "t", "type": "task", "name": task}, *(person(p, "Nora") for p in people)]
    claims = [{"origin": "code", "rule": "old_import", "subject": {"ref": "t"}, "relation": relation,
               "object": {"ref": p}, "quote": quote} for p in people]
    env.enter([batch(file=file, content_id=cid, objects=objects, claims=claims, complete=False, document_date="2026-11-03")])


def extract(env, *, epoch=2, body=QUOTE, current=None, task=TASK, quote=QUOTE):
    reader = StubReader()
    raw = make_note(reader, str(epoch), body)
    text = answer(obj("a", "person", "Nora", quote), obj("b", "task", task, quote),
                  link("c", "assigned_to", "b", "a", quote))
    p = params(env.store, model.InjectedSource([text]), reader)
    result = run.process_note(p, content_id=CID, note=raw, epoch=epoch, file="F", modified_at="2026-11-03T12:00:00Z",
                              get_object=env.client.get_object, current=current)
    if current is None:
        assert result.result == "handoff"
        hand_off(env, p, result)
    return result


def test_both_endpoints_and_existing_assertion_survive_repeated_extraction(env):
    enter(env)
    before = {ref: lake_id(env, ref) for ref in ("p", "t")}
    assert env.store.q("SELECT * FROM idx_objects WHERE owner=0") == []
    external = env.lake.t_create_object("External")
    prop = env.lake.t_create_property(external["id"], "Coordinator", "objects")["property"]["propertyId"]
    env.lake.t_add_value(external["id"], prop, {"objectId": before["p"]})
    original = env.lake.t_get_object(external["id"])
    for epoch in (2, 3):
        result = extract(env, epoch=epoch)
        assert {r["ref"]: r["lake_id"] for r in env.store.q("SELECT * FROM idx_objects WHERE owner=0")} == before
        assert not any(env.lake.objs[v]["trashed"] for v in before.values())
        assert env.lake.t_get_object(external["id"]) == original
        row, = env.store.q("SELECT * FROM asrt_assertions WHERE relation_key='assigned_to'")
        assert (row["subject_id"], row["value"], row["origin"], row["status"]) == (before["t"], before["p"], "code", "current")
        assert len(env.store.q("SELECT * FROM asrt_made_by WHERE key=?", (row["key"],))) == epoch
        fresh = json.loads(env.store.one("SELECT batch_json FROM run_writes WHERE run=?", (result.run,))["batch_json"])
        assignment, = [c for c in fresh["claims"] if c["relation"] == "assigned_to"]
        assert (assignment["origin"], assignment["quote"]) == ("model", QUOTE)
        assert (assignment["subject"], assignment["object"]) == ({"lake_id": before["t"]}, {"lake_id": before["p"]})


@pytest.mark.parametrize("case", ["other_file", "other_content", "other_quote", "other_role", "other_store", "manual",
                                  "retyped", "renamed", "trashed", "ambiguous", "repeated_passage"])
def test_no_adoption_by_name(env, case):
    enter(env, **{"other_file": {"file": "G"}, "other_content": {"cid": sha("unrelated")},
                 "other_quote": {"quote": "Nora was here."}, "other_role": {"relation": "participant_of"},
                 "ambiguous": {"people": ("p", "twin")}}.get(case, {}))
    old = lake_id(env, "p")
    if case == "other_store":
        env.store.conn.execute("UPDATE asrt_refs SET lake_marker='another' WHERE ref='p'")
    elif case == "manual":
        env.store.conn.execute("DELETE FROM asrt_refs WHERE ref='p'")
    elif case == "retyped":
        env.lake.t_set_type(old, env.lake.objs[lake_id(env, "t")]["typeIds"][0])
    elif case == "renamed":
        env.lake.t_rename(old, "Owner's label")
    elif case == "trashed":
        env.lake.t_trash(old)
    extract(env, body=QUOTE + "\n\n" + QUOTE if case == "repeated_passage" else QUOTE)
    assert not env.store.q("SELECT * FROM idx_objects WHERE ref IN ('p','twin')")
    assert env.store.one("SELECT lake_id FROM idx_objects WHERE type_key='person' AND owner=0")["lake_id"] != old
    if case == "trashed":
        assert env.lake.objs[old]["trashed"]


def test_stale_source_cannot_publish_identity(env):
    enter(env)
    outcome = extract(env, current=lambda stage, run: False)
    assert outcome.reason == "version_changed"
    assert not env.store.q("SELECT * FROM idx_objects WHERE owner=0")


@pytest.mark.parametrize("quote,target", [
    ("Nora from sales owns Atlas, Nora from legal owns Beacon.", "Beacon"),
    ("Nora from sales owns Atlas, Nora from legal owns Beacon.", "Atlas"),
    ("Nora owns Atlas and Beacon.", "Beacon"),
])
def test_one_passage_does_not_prove_same_person_or_counterparty(env, quote, target):
    enter(env, quote=quote, task="Atlas")
    before = {lake_id(env, "t"), lake_id(env, "p")}
    extract(env, body=quote, quote=quote, task=target)
    fresh, = env.store.q("SELECT * FROM asrt_assertions WHERE relation_key='assigned_to' AND status='current'")
    assert before.isdisjoint({fresh["subject_id"], fresh["value"]})
    assert not env.store.q("SELECT * FROM idx_objects WHERE ref IN ('t','p')")


def test_matching_indexed_counterparty_can_confirm_the_missing_endpoint(env):
    enter(env)
    before = {ref: lake_id(env, ref) for ref in ("p", "t")}
    with env.store.tx():
        ObjectIndex(env.store).add_object("task", TASK, run=None, ref="t", lake_id=before["t"])
    extract(env)
    assert {r["ref"]: r["lake_id"] for r in env.store.q("SELECT * FROM idx_objects WHERE owner=0")} == before


def test_two_different_people_collapsed_to_one_draft_object_cannot_inherit_either_id(env):
    reader = StubReader()
    objects, claims, items, lines = [], [], [], []
    for n, task in enumerate((TASK, "review Delta")):
        quote = f"Nora will {task}."
        lines.append(quote)
        p, t = f"p{n}", f"t{n}"
        objects.extend((person(p, "Nora"), {"ref": t, "type": "task", "name": task}))
        claims.append({"origin": "code", "rule": "old_import", "subject": {"ref": t}, "relation": "assigned_to",
                       "object": {"ref": p}, "quote": quote})
        items.extend((obj(p, "person", "Nora", quote), obj(t, "task", task, quote),
                      link(f"assigned{n}", "assigned_to", t, p, quote)))
    env.enter([batch(file="F", content_id=CID, objects=objects, claims=claims, complete=False)])
    previous = {lake_id(env, ref) for ref in ("p0", "p1")}
    raw = make_note(reader, "two", "\n\n".join(lines))
    params_ = params(env.store, model.InjectedSource([answer(*items)]), reader)
    outcome = run.process_note(params_, content_id=CID, note=raw, epoch=2, file="F", modified_at="2026-11-03T12:00:00Z",
                               get_object=env.client.get_object)
    assert outcome.result == "handoff"
    hand_off(env, params_, outcome)
    current = env.store.q("SELECT value FROM asrt_assertions WHERE relation_key='assigned_to' AND status='current'")
    assert len(current) == 2
    assert previous.isdisjoint(r["value"] for r in current)


def test_enter_then_staged_process_recovers_a_different_relation(stand, capsys):
    lake, data, _, tmp = stand
    work, author = "Harbour Works Agreement", "Wen Okafor"
    quote = f"{work}\nBy {author}"
    objects = [person("writer", author), {"ref": "book", "name": work, "type": "work"}]
    claim = {"origin": "code", "rule": "import", "subject": {"ref": "writer"}, "relation": "participant_of",
             "object": {"ref": "book"}, "quote": quote}
    prior = batch(file="F1", content_id=FILE_CID, objects=objects, claims=[claim], complete=False, document_date="2027-01-15")
    path = tmp / "entries.jsonl"
    path.write_text(json.dumps(prior) + "\n")
    code, out, err = command(["enter", "--url", URL, "--data", data, "--test-lake", "--claims", str(path),
                              "--today", "2027-02-01"], lake, capsys)
    assert code == 0, (out, err)
    (tmp / "roots").write_text(answer(obj("a", "person", author, author), obj("b", "work", work, work)))
    (tmp / "links").write_text(answer(link("c", "participant_of", "a", "b", quote)))
    code, out, err = process(lake, data, capsys, "--passes", "staged", "--content-id", FILE_CID,
                             "--answer-file", f"roots:{tmp}/roots", "--answer-file", f"links:{tmp}/links",
                             "--today", "2027-02-01")
    assert code == 0, (out, err)
    assert err.count("reason=unique_endpoint") == 2
    store = Store.open(data, write=False)
    for ref in ("writer", "book"):
        indexed = ObjectIndex(store).by_ref(ref)
        assert indexed.lake_id == store.get_ref(store.marker, ref)["lake_id"]
        assert not lake.objs[indexed.lake_id]["trashed"]
