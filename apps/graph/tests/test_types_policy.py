"""The fill's matching policy on the in-memory index (SPEC-074 "Filling from the draft"; AC-10, AC-17): rule, two hits, stems, near
candidates, no alias to an earlier object, aliases of a new object, and the policy a backfill adds (the model's pick)."""

import pytest

from kos_graph import registry
from kos_graph.extraction.index import ObjectIndex
from kos_graph.inbox import fillpolicy
from kos_graph.inbox.memindex import MemIndex
from kos_graph.store import Store

REL = {"number": 1, "version": "0.1.1", "files_version": "0.1", "applied_at": "t", "entries": [
    {"kind": "object_type", "key": "concept", "decision": "1",
     "entry": {"key": "concept", "name": "Concept", "parent": "thing", "aliases": [], "definition": "d"}},
    {"kind": "object_type", "key": "idea", "decision": "1",
     "entry": {"key": "idea", "name": "Idea", "parent": "concept", "aliases": [], "definition": "d"}}]}


@pytest.fixture
def mem(tmp_path):
    store = Store.open(tmp_path / "s")
    reg = registry.compose([registry.BASE_PATH], [REL])
    with store.tx():
        ix = ObjectIndex(store)
        ix.add_object("concept", "Кольцо доверия", ["Ring"], run=None, object_id="c1")
        ix.add_object("concept", "Resilience Ring", [], run=None, object_id="c2")
        ix.add_object("person", "Кольцо доверия", [], run=None, object_id="p1")     # another type: never a candidate
    yield MemIndex(store, reg)
    store.close()


def item(key, type_, name, aliases=(), match="new", quote="q"):
    return {"id": key, "key": key, "kind": "object", "type": type_, "name": name, "aliases": list(aliases), "match": match,
            "quote": quote, "quote_found": True}


def test_one_rule_hit_enriches_and_gives_no_alias(mem):
    out = fillpolicy.decide([item("a", "concept", "кольцо  доверия", ["Новая форма"])], mem)
    d = out.decisions["a"]
    assert (d.decision, d.layer, d.object_id) == ("enriched", "rule", "c1")
    assert out.alias_forms["a"] == [] and out.aliases_not_added == 1 and (out.enriched, out.new) == (1, 0)
    assert not mem.has_form("c1", "Новая форма")


def test_a_hit_on_an_alias_counts_and_a_compatible_subtype_finds_its_root_objects(mem):
    mem.add_alias("c1", "Trust Circle")                         # amendment 29, revision 2: "Ring" is a one-word form that "Resilience Ring" shares
    assert fillpolicy.decide([item("a", "concept", "Trust Circle")], mem).decisions["a"].object_id == "c1"
    weak = fillpolicy.decide([item("w", "concept", "Ring")], mem)
    assert (weak.decisions["w"].decision, weak.decisions["w"].cause, weak.decisions["w"].pairs) == ("unsure", "form_weak", ["c1"])
    d = fillpolicy.decide([item("b", "idea", "Кольцо доверия")], mem).decisions["b"]       # an Idea may be a known Concept
    assert (d.decision, d.object_id) == ("enriched", "c1")


def test_two_rule_hits_make_a_new_object_with_a_pair_to_each(mem):
    mem.add_object("concept", "Другой", "c3", ["Кольцо доверия"])
    d = fillpolicy.decide([item("a", "concept", "Кольцо доверия")], mem).decisions["a"]
    assert d.decision == "unsure" and d.pairs == ["c1", "c3"] and d.object_id not in ("c1", "c3")


def test_a_stem_match_without_a_rule_hit_is_unsure_with_that_pair(mem):
    out = fillpolicy.decide([item("a", "concept", "Кольца доверия")], mem)
    d = out.decisions["a"]
    assert d.decision == "unsure" and d.pairs == ["c1"] and out.unsure == 1


def test_near_candidates_at_least_point_six_are_paired_at_most_three(mem):
    for n in (3, 4, 5):
        mem.add_object("concept", f"Resilience Rings {n}", f"n{n}")
    out = fillpolicy.decide([item("a", "concept", "Resilience Rings")], mem)
    d = out.decisions["a"]
    assert d.decision == "unsure" and len(d.pairs) == 3 and set(d.pairs) <= {"c2", "n3", "n4", "n5"}
    far = fillpolicy.decide([item("b", "concept", "Completely different words")], mem).decisions["b"]
    assert far.decision == "new" and far.pairs == []


def test_the_same_new_form_twice_in_one_draft_is_one_object_and_a_new_object_keeps_the_aliases_nobody_holds(mem):
    out = fillpolicy.decide([item("a", "concept", "Новое понятие", ["Ring", "Свободная форма"]),
                             item("b", "concept", "Новое понятие")], mem)
    a, b = out.decisions["a"], out.decisions["b"]
    assert a.decision == "new" and (b.decision, b.object_id, b.layer) == ("enriched", a.object_id, "rule")
    assert out.alias_forms["a"] == ["Свободная форма"] and out.kept["a"] == ["Ring"] and out.aliases_kept == 1
    assert mem.has_form(a.object_id, "Свободная форма") and not mem.has_form(a.object_id, "Ring")
    assert (out.new, out.enriched) == (1, 1)


def test_an_earlier_stopped_fills_decision_is_taken_as_it_was(mem):
    mem.add_object("concept", "Остаток", "kept")
    again = item("a", "concept", "Остаток")
    again["from_item"] = "r.x"
    earlier = {"r.x": {"decision": "unsure", "layer": "none", "object_id": "kept", "pairs": ["c1"], "alias_forms": []}}
    out = fillpolicy.decide([again], mem, reuse=earlier)
    d = out.decisions["a"]
    assert (d.decision, d.object_id, d.pairs) == ("unsure", "kept", ["c1"]) and out.unsure == 1


def test_a_backfill_honours_the_models_pick_among_the_shown_labels(mem):
    labels = {"K-0001": "c1", "K-0002": "p1"}
    out = fillpolicy.decide([item("a", "concept", "Кольцо о доверии", match="K-0001", quote="Кольцо доверия держится"),
                             item("b", "concept", "Иное", match="K-0002")], mem, labels=labels,
                            shown=frozenset(labels.values()), model=True)
    assert (out.decisions["a"].decision, out.decisions["a"].layer, out.decisions["a"].object_id) == ("enriched", "model", "c1")
    b = out.decisions["b"]                                  # a pick of an object of an incompatible type is unsure
    assert b.decision == "unsure" and b.pairs == ["p1"]
