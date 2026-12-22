"""SPEC-074 Amendment 2, step 11: the owner's guard on a model pick of `K-0000`, and the owner's forms kept off other objects' aliases;
in the single, the staged and the backfill run (AC-17)."""

import json

import pytest

from kos_graph import log
from kos_graph.extraction import matching, model as model_mod, run as run_mod
from kos_graph.extraction.index import ObjectIndex
from kos_graph.extraction.normalize import normalise
from kos_graph.inbox import fillpolicy
from kos_graph.inbox.memindex import MemIndex
from kos_graph.store import Store

from extraction_support import StubReader, answer, make_note, obj, params, registry_base
from helpers import Env
from staged_support import hand_off as staged_hand_off, links, roots, staged_note

OWNER_ALIASES = ["я", "Берик"]


@pytest.fixture
def index(tmp_path):
    s = Store.open(tmp_path / "d")
    ix = ObjectIndex(s)
    yield ix
    s.close()


def add(index, type_key, name, aliases=(), **more):
    return index.add_object(type_key, name, aliases, run="r0", **more)


def item(ident, name, match="K-0000", aliases=(), type_="person", quote="q"):
    return {**obj(ident, type_, name, quote, match=match, aliases=aliases), "quote_found": True}


def decide(index, *items):
    block = matching.build_candidates(index, [], "", None)
    return block, matching.decide(list(items), block, index, has_meeting=False, registry=registry_base())


def test_a_pick_of_the_owner_is_taken_for_a_form_of_the_owner_by_key_stem_or_a_first_person_word(index):
    owner = add(index, "person", "Берик Нурланов", OWNER_ALIASES, owner=True)
    names = ["Берик Нурланов", "Berik Nurlanov", "Берику Нурланову", "Берик", "я", "Меня", "мой", "I", "myself", "маған"]
    for n, name in enumerate(names):
        _, out = decide(index, item(f"a{n}", name))
        d = out[f"a{n}"]
        assert (d.decision, d.layer, d.object_id) == ("enriched", "model", owner.object_id), name
    _, out = decide(index, item("b", "Тимур", aliases=["Тим", "Берик"], quote="Тимур, то есть Берик"))   # (b) an alias that is an owner form, no rule hit on another; amendment 28 judges it, so the quote names an owner form
    assert out["b"].decision == "enriched" and out["b"].object_id == owner.object_id
    _, out = decide(index, item("d", "Сауле Ким", aliases=["я"]))             # a first-person alias alone never admits the pick
    assert out["d"].decision == "unsure" and out["d"].layer == "owner_guard"
    _, out = decide(index, item("c", "Тимур", aliases=["Тим"]))
    assert out["c"].layer == "owner_guard"


def test_a_pick_of_the_owner_for_another_name_is_unsure_with_a_pair_to_the_owner_and_no_wrong_merge(index):
    owner = add(index, "person", "Берик Нурланов", OWNER_ALIASES, owner=True)
    block, out = decide(index, item("a", "Асхат Сулеев"))
    d = out["a"]
    assert (d.decision, d.layer, d.pairs) == ("unsure", "owner_guard", [owner.object_id]) and d.object_id != owner.object_id
    assert matching.counts(out, [])["owner_guard"] == 1


def test_a_guarded_pick_is_decided_as_new_so_a_single_rule_hit_on_another_object_enriches_it(index):
    add(index, "person", "Берик Нурланов", OWNER_ALIASES, owner=True)
    other = add(index, "person", "Асхат Сулеев")
    _, out = decide(index, item("a", "Асхат Сулеев"))
    d = out["a"]
    assert (d.decision, d.layer, d.object_id) == ("enriched", "rule", other.object_id)
    both = add(index, "person", "Другой", ["Асхат Сулеев"])
    _, out = decide(index, item("b", "Асхат Сулеев"))
    assert out["b"].decision == "unsure" and out["b"].layer == "owner_guard"
    assert set(out["b"].pairs) == {index.owner().object_id, other.object_id, both.object_id}      # two rule hits: a pair to each, the owner's too


def test_the_owners_forms_are_removed_from_every_other_objects_aliases_and_kept_beside_as_aliases_dropped(index):
    owner = add(index, "person", "Берик Нурланов", OWNER_ALIASES, owner=True)
    items = [item("a", "Асхат", match="new", aliases=["я", "Берик", "Berik Nurlanov", "МЕНЯ", "Аш", "my"]),
             item("b", "Берик Нурланов", aliases=["я", "Бек"])]
    block, out = decide(index, *items)
    assert out["b"].object_id == owner.object_id and out["b"].decision == "enriched"
    dropped = matching.strip_owner_aliases(items, out, index)
    assert dropped == 5 and items[0]["aliases"] == ["Аш"] and items[0]["aliases_dropped"] == ["я", "Берик", "Berik Nurlanov", "МЕНЯ", "my"]
    assert items[1]["aliases"] == ["я", "Бек"] and "aliases_dropped" not in items[1]         # decided as the owner: its aliases stay


def test_with_no_owner_nothing_is_guarded_or_removed(index):
    items = [item("a", "Асхат", match="new", aliases=["я"])]
    out = matching.decide(items, matching.build_candidates(index, [], "", None), index, has_meeting=False, registry=registry_base())
    assert matching.strip_owner_aliases(items, out, index) == 0 and items[0]["aliases"] == ["я"]


# ---- in every note run ------------------------------------------------------------------------------------------------------

Q = "Асхат сказал, что он пришлёт файл."
NOTE = Q + " Ас кивнул."          # the note writes the alias "Ас" (SPEC-326: an alias the note does not hold is dropped)


def test_the_single_run_applies_the_guard_and_the_alias_rule_too(tmp_path, capsys):
    env = Env(tmp_path, level=4)
    log.setup("00000000-0000-7000-8000-000000000001", 4, "test")
    with env.store.tx():
        ObjectIndex(env.store).add_object("person", "Берик Нурланов", OWNER_ALIASES, run=None, owner=True)
    reader = StubReader()
    raw = make_note(reader, "g1", Q, doc_type="note", people=["Асхат"])
    capsys.readouterr()
    p = params(env.store, model_mod.InjectedSource([answer(obj("a", "person", "Асхат", Q, match="K-0000", aliases=["Ас"]))]), reader)
    outcome = run_mod.process_note(p, content_id="sha256:" + "1" * 64, note=raw, epoch=0, file="F", modified_at="2026-11-03T12:00:00.000Z")
    err = capsys.readouterr().err
    item = next(i for i in outcome.draft["items"] if i["id"] == "a")
    assert (item["decision"], item["layer"]) == ("unsure", "owner_guard") and item["aliases"] == ["Ас"] and "aliases_dropped" not in item
    owner_id = ObjectIndex(env.store).owner().object_id
    assert item["pairs"] == [owner_id] and index_has_pair(env.store, item["object_id"], owner_id)
    line = err.split("MATCHES_DECIDED")[1].split("\n")[0]
    assert "owner_guard=1" in line and "owner_aliases_dropped=0" in line
    assert outcome.draft["extractor_version"] == "2.14"


def test_the_single_run_removes_the_owners_forms_from_another_objects_aliases(tmp_path, capsys):
    env = Env(tmp_path, level=4)
    log.setup("00000000-0000-7000-8000-000000000001", 4, "test")
    with env.store.tx():
        ObjectIndex(env.store).add_object("person", "Берик Нурланов", OWNER_ALIASES, run=None, owner=True)
    reader = StubReader()
    raw = make_note(reader, "g1b", NOTE, doc_type="note", people=["Асхат"])
    capsys.readouterr()
    p = params(env.store, model_mod.InjectedSource([answer(obj("a", "person", "Асхат", Q, aliases=["я", "Ас", "Берик"]))]), reader)
    outcome = run_mod.process_note(p, content_id="sha256:" + "1" * 64, note=raw, epoch=0, file="F", modified_at="2026-11-03T12:00:00.000Z")
    err = capsys.readouterr().err
    item = next(i for i in outcome.draft["items"] if i["id"] == "a")
    assert item["aliases"] == ["Ас"] and item["aliases_dropped"] == ["я", "Берик"] and item["decision"] == "new"
    assert "owner_aliases_dropped=2" in err.split("MATCHES_DECIDED")[1].split("\n")[0]
    assert outcome.counts["owner_aliases_dropped"] == 2
    declared = [d for d in outcome.batch["objects"] if d.get("name") == "Асхат"]
    assert declared and declared[0]["aliases"] == ["Ас"]


def index_has_pair(store, a, b):
    return bool(store.q("SELECT 1 FROM idx_pairs WHERE (object_a=? AND object_b=?) OR (object_a=? AND object_b=?)", (a, b, b, a)))


def test_a_staged_run_applies_the_guard_and_the_alias_rule(tmp_path, capsys):
    env = Env(tmp_path, level=4)
    log.setup("00000000-0000-7000-8000-000000000001", 4, "test")
    with env.store.tx():
        ObjectIndex(env.store).add_object("person", "Берик Нурланов", OWNER_ALIASES, run=None, owner=True)
    reader = StubReader()
    raw = make_note(reader, "g2", NOTE, doc_type="note", people=["Асхат"])
    capsys.readouterr()
    answers = {"roots": roots(obj("a", "person", "Асхат", Q, match="K-0000", aliases=["Ас"]),
                              obj("b", "person", "я", Q, match="K-0000"), obj("c", "person", "Тимур", Q, aliases=["я", "Тим"])),
               "links": links()}
    p, outcome = staged_note(env, reader, raw, "sha256:" + "2" * 64, answers)
    err = capsys.readouterr().err
    by = {i["id"]: i for i in outcome.draft["items"] if i["kind"] == "object"}
    assert (by["a"]["decision"], by["a"]["layer"]) == ("unsure", "owner_guard") and "aliases_dropped" not in by["a"]
    assert by["c"]["aliases_dropped"] == ["я"] and by["c"]["aliases"] == ["Тим"]
    assert (by["b"]["decision"], by["b"]["layer"]) == ("enriched", "model")                    # a first-person word is the owner
    assert "owner_guard=1" in err.split("MATCHES_DECIDED")[1].split("\n")[0]
    assert "owner_aliases_dropped=1" in err.split("MATCHES_DECIDED")[1].split("\n")[0]
    assert outcome.counts["owner_aliases_dropped"] == 1 and outcome.draft["extractor_version"] == "3.14"
    staged_hand_off(env, p, outcome)
    # nothing the Lake holds gives another person the owner's forms
    assert env.store.q("SELECT form FROM idx_keys WHERE object_id=? AND form_kind='alias'", (by["a"]["object_id"],)) == [{"form": "Ас"}]


def test_a_fill_or_backfill_policy_applies_the_guard_to_the_models_pick(tmp_path):
    s = Store.open(tmp_path / "d")
    ix = ObjectIndex(s)
    with s.tx():
        owner = ix.add_object("person", "Берик Нурланов", OWNER_ALIASES, run=None, owner=True)
    from kos_graph import registry
    mem = MemIndex(s, registry.compose([registry.BASE_PATH], []))
    owner_known = ix.owner()
    items = [{"id": "a", "key": "b.a", "kind": "object", "type": "person", "name": "Асхат", "aliases": [], "match": "K-0000",
              "quote": "q", "quote_found": True},
             {"id": "b", "key": "b.b", "kind": "object", "type": "person", "name": "Я", "aliases": [], "match": "K-0000",
              "quote": "q", "quote_found": True}]
    out = fillpolicy.decide(items, mem, labels={"K-0000": owner.object_id}, shown=frozenset({owner.object_id}), model=True,
                            owner=owner_known)
    a, b = out.decisions["b.a"], out.decisions["b.b"]
    assert (a.decision, a.layer, a.pairs) == ("unsure", "owner_guard", [owner.object_id]) and out.owner_guard == 1
    assert (b.decision, b.object_id) == ("enriched", owner.object_id)
    s.close()


def test_rule_b_admits_the_alias_only_when_the_name_has_no_rule_hit_on_another_object_over_compatible_types(index):
    owner = add(index, "person", "Берик Нурланов", OWNER_ALIASES, owner=True)
    other = add(index, "person", "Тимур Ахметов", ["Тимур"])      # amendment 33: the one-word form is anchored in a fuller strong name
    _, out = decide(index, item("a", "Тимур", aliases=["Берик"]))
    assert (out["a"].decision, out["a"].layer, out["a"].object_id) == ("enriched", "rule", other.object_id)   # guarded, then the rule hit enriches
    guard = matching.OwnerGuard(owner)
    candidate = item("w", "Запуск", aliases=["Берик"])
    assert guard.allows(candidate, []) and not guard.allows(candidate, ["another-object"])     # rule (b) needs no hit on another object
    assert not guard.allows(item("x", "Запуск", aliases=["я", "мой"]), []) and guard.allows(item("y", "Я"), ["another-object"])   # (a) needs none


def test_the_staged_rule_layer_counts_compatible_types_both_ways_and_siblings_stay_apart(index):
    add(index, "person", "Берик Нурланов", OWNER_ALIASES, owner=True)
    task = add(index, "task", "Отправить план")
    work = add(index, "work", "Собрать бюджет")
    project = add(index, "project", "Запуск")
    registry = registry_base()
    block = matching.build_candidates(index, [], "", None)
    run = lambda *items, compat=True: matching.decide(list(items), block, index, has_meeting=False, registry=registry, compat=compat)   # noqa: E731
    out = run(item("a", "Отправить план", match="new", type_="work"))                            # a Work item, a known Task: enriched
    assert (out["a"].decision, out["a"].layer, out["a"].object_id) == ("enriched", "rule", task.object_id)
    out = run(item("b", "Собрать бюджет", match="new", type_="task"))                            # the reverse: a known Work object
    assert (out["b"].decision, out["b"].object_id) == ("enriched", work.object_id)
    out = run(item("c", "Запуск", match="new", type_="task"))                                    # siblings Project and Task stay apart
    assert out["c"].decision == "new" and out["c"].object_id != project.object_id
    other = add(index, "project", "Отправить план")
    out = run(item("d", "Отправить план", match="new", type_="work"))                            # two such hits: unsure with a pair to each
    assert out["d"].decision == "unsure" and set(out["d"].pairs) == {task.object_id, other.object_id}
    out = run(item("e", "Отправить план", match="new", type_="work"), compat=False)              # the single run: the item's own type only
    assert out["e"].decision != "enriched" and out["e"].object_id not in (task.object_id, other.object_id)
