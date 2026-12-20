"""SPEC-069 amendment 28, revision 4 (AC-20 (ii-c) to (iv-d) and the automated tests): a form the second look stored is a hint.

A hint row never lets code merge, take a pick or exempt one; it still shows an object, holds a merge back and reserves its key. Invented text
only; injected answers; no network."""

import json

import pytest

from kos_graph import registry
from kos_graph.extraction import egress, index_check, matching, persist, secondlook
from kos_graph.extraction.index import ObjectIndex, hint_rows
from kos_graph.extraction.normalize import normalise
from kos_graph.inbox import fillpolicy
from kos_graph.inbox.memindex import MemIndex
from kos_graph.store import Store

from extraction_support import obj, registry_base
from helpers import lake_values
from test_second_look import CIDS, Stand, _label_of_object, by_id, events, pairs_answer, same, not_same


# ---- a store with hint rows seeded as revision 3 would have left them ---------------------------------------------------------------------


def seed_alias(index, object_id, form, run, layers=("second_look",), version="3.4", status="complete", draft=True):
    """An alias row of `object_id` whose run's draft holds one object item per layer into the object, each planning `form`."""
    store = index.store
    with store.tx():
        persist.start_run(store, run=run, run_id="r", trigger="cli", content_id="sha256:" + "a" * 64, note_content_id="sha256:" + "a" * 64,
                          epoch=0, extractor_version=version, prompt_digest="-", registry_version="0.1", model="none", injected=True)
        if draft:
            body = {"items": [{"kind": "object", "id": f"i{k}", "object_id": object_id, "alias_forms": [form], "layer": layer}
                              for k, layer in enumerate(layers)]}
            draft_id = store.conn.execute(
                "INSERT INTO draft_drafts (run, source_content_id, note_content_id, epoch, extractor_version, draft_version, registry_version, "
                "prompt_digest, eligible_sha256, reference_json, status, draft_json, created_at) VALUES (?,?,?,0,?,2,'0.1','-','-','{}',?,?,'t')",
                (run, "sha256:" + "a" * 64, "sha256:" + "a" * 64, version, status, json.dumps(body))).lastrowid
            for k, layer in enumerate(layers):
                store.conn.execute("INSERT INTO draft_items (draft_id, item_id, kind, type_key, name, quote, quote_found, decision, layer, object_id) "
                                   "VALUES (?,?,?,?,?,?,?,?,?,?)", (draft_id, f"i{k}", "object", "person", "n", "q", 1, "enriched", layer, object_id))
        index._add_form(object_id, "alias", form, run)
    index.read_hints()


@pytest.fixture
def index(tmp_path):
    s = Store.open(tmp_path / "d")
    ix = ObjectIndex(s)
    yield ix
    s.close()


def add(index, type_key, name, aliases=(), **more):
    return index.add_object(type_key, name, aliases, run=None, **more)


def item(ident, type_, name, quote="q", match="new", aliases=()):
    return {**obj(ident, type_, name, quote, match=match, aliases=aliases), "quote_found": True}


def block_of(index, *mentions):
    return matching.build_candidates(index, list(mentions), normalise(" ".join(m[0] for m in mentions)), None)


def label_of(block, known):
    return next(k for k, v in block.labels.items() if v == known.object_id)


def decide(index, items, block=None, compat=False, **more):
    block = block or matching.CandidateBlock()
    return matching.decide(items, block, index, has_meeting=False, registry=registry_base(), compat=compat, **more)


def bekzat(index):
    """The owner and Бекзат Омаров, who holds the hint form "Бекзат"."""
    add(index, "person", "Берик Нурланов", ["я"], owner=True)
    p = add(index, "person", "Бекзат Омаров")
    seed_alias(index, p.object_id, "Бекзат", "rh1")
    return index.get(p.object_id)


# ---- hint_rows ---------------------------------------------------------------------------------------------------------------------------


def test_a_row_whose_runs_only_item_for_the_object_is_second_look_is_a_hint_and_the_other_origins_are_strong(index):
    owner = add(index, "person", "Берик Нурланов", ["я"], owner=True)
    p = add(index, "person", "Бекзат Омаров")
    q = add(index, "person", "Айдос Кенжебаев", ["Айдос"])                       # a new object's aliases (run None here, a run below)
    seed_alias(index, p.object_id, "Бекзат", "rh1")
    seed_alias(index, p.object_id, "Омаров", "rh2", layers=("second_look", "model"))      # one run, a second_look item and a model item
    seed_alias(index, p.object_id, "Бек", "rh3", layers=("new",), draft=True)               # an item that is no merge
    seed_alias(index, p.object_id, "Бекзатик", "rh4", draft=False)                          # a run with no draft
    seed_alias(index, p.object_id, "Бекзатов", "rh5", status="schema_failed")               # a draft that is not complete
    hints = hint_rows(index.store)
    rows = {r["form"]: r["rid"] for r in index.store.q("SELECT rowid AS rid, form FROM idx_keys")}
    assert {f for f, rid in rows.items() if rid in hints} == {"Бекзат"}
    for form in ("Бекзат Омаров", "Омаров", "Бек", "Бекзатик", "Бекзатов", "Берик Нурланов", "я", "Айдос Кенжебаев", "Айдос"):
        assert rows[form] not in hints
    known = index.get(p.object_id)
    assert known.hints == ["Бекзат"] and "Бекзат" not in known.strong_forms() and known.name in known.strong_forms()
    assert index.get(owner.object_id).hints == [] and index.get(q.object_id).hints == []


def test_a_store_seeded_as_revision_3_left_it_reads_the_second_look_form_as_a_hint_with_no_migration(index):
    add(index, "person", "Берик Нурланов", owner=True)
    p = add(index, "person", "Бекзат Омаров")
    seed_alias(index, p.object_id, "Бекзат", "r3", version="3.4")                 # a 3.4 draft with a second_look item and its alias row
    assert index.store.schema_version == index.store.schema_version               # no store step was needed to read it
    assert index.get(p.object_id).hints == ["Бекзат"]
    assert index.read_hints() == (1, 1)


def test_a_hint_form_whose_key_is_the_keys_of_the_objects_name_keeps_its_strength(index):
    add(index, "person", "Берик Нурланов", owner=True)
    p = add(index, "person", "Ilyas Galiev", ["Ilyas"])      # amendment 33: the one-word form is anchored in a fuller strong name
    seed_alias(index, p.object_id, "Ильяс", "rh1")
    assert index.get(p.object_id).hints == [] and index.strong_hits("person", "Ильяс") == [p.object_id]
    assert index.hint_hits("person", "Ильяс") == [] and index.read_hints() == (1, 0)
    out = decide(index, [item("a", "person", "Ильяс")])["a"]
    assert (out.decision, out.layer, out.object_id) == ("enriched", "rule", p.object_id)       # exempt by key: no question


def test_strong_hits_and_hint_hits_split_the_rule_hits_and_rule_hits_keeps_its_meaning(index):
    p = bekzat(index)
    assert index.rule_hits("person", "Бекзат") == [p.object_id]
    assert index.strong_hits("person", "Бекзат") == [] and index.hint_hits("person", "Бекзат") == [p.object_id]
    assert index.strong_hits("person", "Бекзат Омаров") == [p.object_id] and index.hint_hits("person", "Бекзат Омаров") == []


def test_has_strong_form_and_add_alias_back_a_hint_with_a_second_row_and_a_hint_item_adds_none(index):
    p = bekzat(index)
    assert index.has_form(p.object_id, "бекзат") and not index.has_strong_form(p.object_id, "бекзат")
    with index.store.tx():
        assert index.add_alias(p.object_id, "бекзат", "rn", hint=True) is False          # a second-look item skips a key held in any row
        assert index.add_alias(p.object_id, "бекзат", "rn") is True                        # any other backs it with a strong row
        assert index.add_alias(p.object_id, "бекзат", "rn2") is False                      # and no further row
    known = index.get(p.object_id)
    assert known.aliases == ["Бекзат"] and known.hints == []                                # listed once, in the first row's form, now strong
    assert "Бекзат" in known.strong_forms()


# ---- the causes ------------------------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("compat", [False, True])
def test_a_pick_is_refused_with_alias_hint_when_only_a_hint_form_is_the_evidence_and_merge_unquoted_when_no_form_is(index, compat):
    p = bekzat(index)
    block = block_of(index, ("Бекзат Омаров", "person"))
    label = label_of(block, p)
    refusals, causes = [], {}
    items = [item("a", "person", "Омаров Б", "Бекзат сказал", match=label),            # the quote holds only the hint form
             item("b", "person", "Бекзат", "хм", match=label),                          # the name has only the hint form's key
             item("c", "person", "Тимур", "Тимур сказал", match=label),                 # nothing names him
             item("d", "person", "Омаров Н", "Бекзат Омаров сказал", match=label)]      # the quote holds a strong form
    out = decide(index, items, block, compat=compat, refusals=refusals, causes=causes)
    assert [(out[k].decision, out[k].layer, out[k].cause) for k in "abc"] == [
        ("unsure", "none", "alias_hint"), ("unsure", "none", "alias_hint"), ("unsure", "none", "merge_unquoted")]
    assert out["a"].merge_refused == out["b"].merge_refused == out["c"].merge_refused == p.object_id
    assert causes == {("a", p.object_id): "alias_hint", ("b", p.object_id): "alias_hint", ("c", p.object_id): "merge_unquoted"}
    assert [r[0] for r in refusals] == ["a", "b", "c"]                                      # the pair of "b" is listed once
    assert (out["d"].decision, out["d"].layer, out["d"].cause) == ("enriched", "model", None)
    counts = matching.counts(out, items)
    assert (counts["merges_unquoted"], counts["merges_hint_only"]) == (3, 2)


def test_a_shape_2_item_with_no_pick_is_asked_never_enriched_by_the_rule_and_a_confirmed_one_is_second_look(index):
    p = bekzat(index)
    refusals, causes = [], {}
    out = decide(index, [item("a", "person", "Бекзат", "Бекзат: кабель заменил.")], refusals=refusals, causes=causes)["a"]
    assert (out.decision, out.layer, out.pairs, out.merge_refused, out.cause) == ("unsure", "none", [p.object_id], p.object_id, "alias_hint")
    assert refusals == [("a", p.object_id)] and causes == {("a", p.object_id): "alias_hint"}
    assert index.get(p.object_id).aliases == ["Бекзат"] and out.object_id != p.object_id
    done = decide(index, [item("a", "person", "Бекзат", "Бекзат: кабель заменил.")], confirmed=frozenset({("a", p.object_id)}))["a"]
    assert (done.decision, done.layer, done.object_id, done.pairs, done.merge_refused, done.restored, done.cause) == (
        "enriched", "second_look", p.object_id, [], None, p.object_id, "alias_hint")
    assert matching.counts({"a": done}, [])["merges_hint_only"] == 1 and matching.counts({"a": done}, [])["by_rule"] == 0
    plan = matching.alias_plan(index, item("a", "person", "Бекзат"), done, {}, registry_base(), [])
    assert plan == ([], [])                                                                  # a confirmed hint pair adds no row


def test_a_shape_2_item_after_a_script_guard_refusal_keeps_the_pair_to_the_refused_pick_and_a_shape_1_hint_pair_is_listed_once(index):
    add(index, "person", "Берик Нурланов", owner=True)
    a = add(index, "person", "Erlan Satpaev")
    b = add(index, "person", "Серик Жанов")
    seed_alias(index, b.object_id, "Ерлан Сатбаев", "rh1")
    block = block_of(index, ("Ерлан Сатбаев", "person"), ("Erlan Satpaev", "person"))
    refusals = []
    out = decide(index, [item("x", "person", "Ерлан Сатбаев", "Ерлан Сатбаев", match=label_of(block, a))], block, refusals=refusals)["x"]
    assert (out.decision, out.pairs, out.merge_refused, out.cause) == ("unsure", [a.object_id, b.object_id], b.object_id, "alias_hint")
    assert refusals == [("x", b.object_id)]
    p = add(index, "person", "Бекзат Омаров")                                                # shape 1 with the same hint as the only hit
    seed_alias(index, p.object_id, "Бекзат", "rh5")
    block = block_of(index, ("Бекзат Омаров", "person"))
    refusals = []
    out = decide(index, [item("y", "person", "Бекзат", "Бекзат: роутер", match=label_of(block, p))], block, refusals=refusals)["y"]
    assert refusals == [("y", p.object_id)] and out.pairs == [p.object_id] and out.cause == "alias_hint"
    assert matching.counts({"y": out}, [])["merges_unquoted"] == 1


def test_one_strong_hit_and_one_hint_hit_on_another_object_with_no_pick_is_unsure_with_both_pairs_in_a_single_run_and_in_the_fill(index):
    add(index, "person", "Берик Нурланов", owner=True)
    strong = add(index, "person", "Бекзат")
    other = add(index, "person", "Бекзат Нуров")
    seed_alias(index, other.object_id, "Бекзат", "rh1")
    out = decide(index, [item("a", "person", "Бекзат")])["a"]
    assert (out.decision, out.layer, out.pairs) == ("unsure", "none", [strong.object_id, other.object_id])
    assert out.merge_refused is None
    mem = MemIndex(index.store, registry_base())
    fill = fillpolicy.decide([{**item("a", "person", "Бекзат"), "key": "a"}], mem).decisions["a"]
    assert (fill.decision, fill.layer, fill.pairs) == ("unsure", "none", [strong.object_id, other.object_id])


def test_a_hint_hit_on_another_object_still_holds_a_pick_back_and_a_pick_whose_only_hit_is_a_hint_is_a_pick_outside_the_placeholder_group(index):
    add(index, "person", "Берик Нурланов", owner=True)
    pick = add(index, "person", "Бекзат Омаров")
    other = add(index, "person", "Бекзат Нуров")
    seed_alias(index, other.object_id, "Бекзат", "rh1")
    block = block_of(index, ("Бекзат Омаров", "person"), ("Бекзат Нуров", "person"))
    out = decide(index, [item("a", "person", "Бекзат", "Бекзат Омаров", match=label_of(block, pick))], block)["a"]
    assert (out.decision, out.pairs) == ("unsure", [pick.object_id, other.object_id]) and out.merge_refused is None
    # the placeholder path: strong hits only
    # (amendment 29, revision 2: a one-word placeholder is a weak hit, so the group is of a name of two words)
    ph = add(index, "person", "Айдар Сапаров")
    y = add(index, "person", "Айдар Сапарович", ["Айдар Сапаров"])
    index.add_pair(ph.object_id, y.object_id, "r0")
    x = add(index, "person", "Айдар Омаров")
    seed_alias(index, x.object_id, "Айдар Сапаров", "rh2")
    block = block_of(index, ("Айдар Омаров", "person"), ("Айдар Сапаров", "person"))
    out = decide(index, [item("p", "person", "Айдар Сапаров", "Айдар Сапаров", match=label_of(block, x))], block)["p"]
    assert (out.decision, out.layer, out.object_id, out.pairs) == ("enriched", "placeholder", ph.object_id, [x.object_id])


# ---- the owner -------------------------------------------------------------------------------------------------------------------------------


def owner_with_hint(index):
    owner = add(index, "person", "Берик Нурланов", ["я"], owner=True)
    seed_alias(index, owner.object_id, "Руководитель проекта", "rh1")
    return index.get(owner.object_id)


def test_the_owner_guard_meets_never_reads_a_hint_form_while_is_owner_form_reads_every_form(index):
    owner = owner_with_hint(index)
    guard = matching.OwnerGuard(owner)
    assert guard.meets("Руководитель проекта") is False and guard.is_alias_form("Руководитель проекта") is False
    assert guard.is_owner_form("Руководитель проекта") is True
    assert guard.meets("Берик Нурланов") and guard.meets("я") and guard.meets("мне") and guard.meets("берик нурланов")


def test_an_item_named_by_an_owner_hint_form_is_asked_whether_it_picks_the_owner_or_is_new_and_a_confirmed_one_is_second_look(index):
    owner = owner_with_hint(index)
    for match in ("K-0000", "new"):
        refusals = []
        out = decide(index, [item("a", "person", "Руководитель проекта", "Руководитель проекта утвердил", match=match)],
                     block_of(index), refusals=refusals)["a"]
        assert (out.decision, out.layer, out.pairs, out.merge_refused, out.cause) == (
            "unsure", "owner_guard" if match == "K-0000" else "none", [owner.object_id], owner.object_id, "alias_hint")
        assert refusals == [("a", owner.object_id)]
    block = block_of(index)
    out = decide(index, [item("a", "person", "Руководитель проекта", "Руководитель проекта утвердил", match="K-0000")], block,
                 confirmed=frozenset({("a", owner.object_id)}))
    assert (out["a"].decision, out["a"].layer, out["a"].cause) == ("enriched", "second_look", "alias_hint")
    assert matching.counts(out, [])["owner_guard"] == 0 and matching.counts(out, [])["merges_hint_only"] == 1


def test_the_owner_guard_still_admits_i_me_and_the_owners_name_by_name_and_an_item_with_his_hint_form_among_its_aliases_loses_it(index):
    owner = owner_with_hint(index)
    block = block_of(index)
    items = [item("a", "person", "я", match="K-0000"), item("b", "person", "Берик Нурланов", match="K-0000"),
             item("c", "person", "Айдар Жумабаев", aliases=["Руководитель проекта", "Айдар"])]
    out = decide(index, items, block)
    assert (out["a"].layer, out["b"].layer) == ("model", "model") and out["a"].object_id == out["b"].object_id == owner.object_id
    assert matching.strip_owner_aliases(items, out, index) == 1 and items[2]["aliases"] == ["Айдар"]
    assert items[2]["aliases_dropped"] == ["Руководитель проекта"]


# ---- the fill and the backfill on the in-memory index -----------------------------------------------------------------------------------


def test_the_in_memory_index_flags_each_form_keeps_one_form_per_key_strong_when_any_row_is_and_adds_strong_forms(index):
    p = bekzat(index)
    with index.store.tx():
        index._add_form(p.object_id, "alias", "бекзат", "rn")                      # a backing: a second, strong row of the key
        index._add_form(p.object_id, "alias", "Омаров", "rn")
    mem = MemIndex(index.store, registry_base())
    forms = mem.objs[p.object_id]["forms"]
    assert [f[0] for f in forms] == ["Бекзат Омаров", "Бекзат", "Омаров"] and [f[4] for f in forms] == [False, False, False]
    assert mem.strong_hits("person", "бекзат") == [p.object_id] and mem.hint_hits("person", "Бекзат") == []
    q = add(index, "person", "Айдос Кенжебаев")
    seed_alias(index, q.object_id, "Айдос", "rh8")
    mem = MemIndex(index.store, registry_base())
    assert mem.hint_hits("person", "Айдос") == [q.object_id] and mem.strong_hits("person", "Айдос") == []
    assert mem.strong_forms(q.object_id) == ["Айдос Кенжебаев"] and mem.hint_only_forms(q.object_id) == ["Айдос"]
    assert (mem.hint_forms, mem.hint_objects) == (2, 1)                     # the backed key of the first object is strong now
    mem.add_alias(q.object_id, "Кенжебаев")
    assert mem.objs[q.object_id]["forms"][-1][4] is False


def test_the_fill_refuses_a_shape_2_item_at_once_with_the_pair_and_counts_it(index):
    p = bekzat(index)
    mem = MemIndex(index.store, registry_base())
    out = fillpolicy.decide([{**item("a", "person", "Бекзат"), "key": "a"}], mem)
    d = out.decisions["a"]
    assert (d.decision, d.layer, d.pairs, d.merge_refused, d.cause) == ("unsure", "none", [p.object_id], p.object_id, "alias_hint")
    assert (out.new, out.unsure, out.enriched, out.merges_unquoted, out.merges_hint_only) == (0, 1, 0, 1, 1)
    again = fillpolicy.decide([{**item("a", "person", "Бекзат Омаров"), "key": "a"}], MemIndex(index.store, registry_base()))
    assert (again.decisions["a"].decision, again.decisions["a"].layer, again.merges_unquoted) == ("enriched", "rule", 0)


def test_a_backfill_pick_with_only_a_hint_as_evidence_is_asked_and_a_confirmed_pair_is_second_look_with_no_alias(index):
    p = bekzat(index)
    mem = MemIndex(index.store, registry_base())
    items = [{**item("a", "person", "Бекзат", "Бекзат: один", match="K-0001"), "key": "b.a"}]
    out = fillpolicy.decide(items, mem.fork(), labels={"K-0001": p.object_id}, shown=frozenset({p.object_id}), model=True)
    d = out.decisions["b.a"]
    assert out.refusals == [("b.a", p.object_id)] and out.causes == {("b.a", p.object_id): "alias_hint"}
    assert (d.decision, d.pairs, d.merge_refused, d.cause) == ("unsure", [p.object_id], p.object_id, "alias_hint")
    assert (out.merges_unquoted, out.merges_hint_only) == (1, 1)
    out = fillpolicy.decide(items, mem.fork(), labels={"K-0001": p.object_id}, shown=frozenset({p.object_id}), model=True,
                            confirmed=frozenset({("b.a", p.object_id)}))
    d = out.decisions["b.a"]
    assert (d.decision, d.layer, d.object_id, d.merge_refused) == ("enriched", "second_look", p.object_id, None)
    assert (out.by_second_look, out.merges_unquoted, out.merges_hint_only) == (1, 1, 1) and out.alias_forms["b.a"] == []
    none = fillpolicy.decide([{**item("n", "person", "Бекзат"), "key": "b.n"}], mem.fork(), model=True)         # match new: shape 2 too
    assert none.refusals == [("b.n", p.object_id)]


# ---- one alias per key ---------------------------------------------------------------------------------------------------------------------


def test_an_index_check_judges_and_counts_an_alias_key_once(tmp_path):
    s = Store.open(tmp_path / "c")
    ix = ObjectIndex(s)
    with s.tx():
        p = ix.add_object("person", "Бекзат Омаров", [], run=None)
        ix._add_form(p.object_id, "alias", "Bekzat Omarov", "r1")
        ix._add_form(p.object_id, "alias", "bekzat omarov", "r2")                    # a backing's second row of the same key
    assert index_check.check(s, registry_base()) == {"aliases_checked": 1, "aliases_failing": 0, "failing": []}
    s.close()


# ---- the stand: histories A and B -------------------------------------------------------------------------------------------------------------

B0 = "Сетью в офисе занимается Бекзат Омаров."
B1 = "Бекзат Омаров прислал схему стойки. Бекзат Омаров — Бекзат: схему выложил в папку."
B2 = "Бекзат: роутер перезагрузил, всё работает."
B3 = "Бекзат Омаров приедет в субботу."
B4 = "Бекзат: кабель в серверной заменил."


def run_with_label(s, n, body, make, **more):
    """The note run with items built from the label the probe gives each object (the probe is an empty answer: no call, no write)."""
    probe = s.run(n, body, [], hand_off=False)
    return s.run(n, body, make(lambda object_id: _label_of_object(probe, object_id)), again=True, **more)


def history(tmp_path, name, *, second_look):
    """B0 makes Бекзат Омаров; B1 picks him as "Бекзат": in B by the second look (a hint row), in A by code (a strong row)."""
    s = Stand(tmp_path / name)
    s.run(1, B0, [obj("p", "person", "Бекзат Омаров", B0)])
    person = s.objects("person")[-1]
    quote = "Бекзат: схему выложил в папку." if second_look else "Бекзат Омаров прислал схему стойки."
    answer = pairs_answer(same(1, "Бекзат Омаров — Бекзат: схему выложил в папку.")) if second_look else None
    out = run_with_label(s, 2, B1, lambda lab: [obj("x", "person", "Бекзат", quote, match=lab(person.object_id))], second=answer)
    return s, person, out


def b2(s, person, n=3, body=B2, name="Бекзат", quote=None, match=True, second=None, ident="y"):
    items = lambda lab: [obj(ident, "person", name, quote or body, match=lab(person.object_id) if match else "new")]
    return run_with_label(s, n, body, items, second=second)


def hint_forms_line(err):
    return events(err, "HINT_FORMS_READ")[-1]


def test_ii_c_b2_is_asked_in_both_histories_with_different_causes(tmp_path, capsys):
    a, person_a, _ = history(tmp_path, "a", second_look=False)
    b, person_b, _ = history(tmp_path, "b", second_look=True)
    assert hint_rows(a.env.store) == frozenset() and len(hint_rows(b.env.store)) == 1
    capsys.readouterr()
    ya = by_id(b2(a, person_a))["y"]
    err_a = capsys.readouterr().err
    out_b = b2(b, person_b)
    err_b = capsys.readouterr().err
    yb = by_id(out_b)["y"]
    assert (ya["decision"], ya["layer"], ya["pairs"]) == ("unsure", "none", [person_a.object_id])
    assert ya["second_look"]["cause"] == "form_weak"
    assert "forms=0 objects=0" in hint_forms_line(err_a) and "forms=1 objects=1" in hint_forms_line(err_b)
    assert "pairs=1 not_asked=0" in events(err_b, "SECOND_LOOK_ASKED")[0] and "hint_pairs=1" in events(err_b, "SECOND_LOOK_ASKED")[0]
    block = b.env.store.one("SELECT text FROM draft_stage_blocks WHERE run=? AND stage='second_look' AND block='pairs'", (out_b.run,))["text"]
    assert "known: " in block and "| Бекзат Омаров | aliases: Бекзат" in block and "known from: " + B0 in block
    assert "known from: " + "Бекзат Омаров прислал схему стойки." not in block          # B1's item is of layer second_look: never shown
    assert (yb["decision"], yb["layer"], yb["pairs"]) == ("unsure", "none", [person_b.object_id])
    assert yb["merge_refused"] == {"object_id": person_b.object_id, "reason": "alias_hint"}
    assert yb["second_look"]["cause"] == "alias_hint" and yb["second_look"]["reason"] == "no_answer"
    assert "merges_hint_only=1" in events(err_b, "MATCHES_DECIDED")[-1] and "merges_hint_only=1" in events(err_b, "NOTE_RUN_FINISHED")[-1]
    assert "by_rule=0" in events(err_b, "MATCHES_DECIDED")[-1]
    assert len(a.objects("person")) == len(b.objects("person")) == 3
    assert ObjectIndex(b.env.store).get(person_b.object_id).aliases == ["Бекзат"]
    for line in err_b.splitlines():
        assert "Бекзат" not in line and "роутер" not in line and "Омаров" not in line


def test_ii_d_a_hint_asked_again_is_not_same_or_same_with_a_quote_found_in_this_note(tmp_path):
    b, person, _ = history(tmp_path, "b", second_look=True)
    no = by_id(b2(b, person, second=pairs_answer(not_same(1))))["y"]
    assert no["decision"] == "unsure" and no["second_look"]["reason"] == "not_same" and no["merge_refused"]["reason"] == "alias_hint"
    c, person_c, _ = history(tmp_path, "c", second_look=True)
    before = c.env.store.q("SELECT rowid, form FROM idx_keys WHERE object_id=? ORDER BY rowid", (person_c.object_id,))
    out = b2(c, person_c, second=pairs_answer(same(1, B2)))
    y = by_id(out)["y"]
    assert (y["decision"], y["layer"], y["pairs"]) == ("unsure", "none", [person_c.object_id]) and "merge_refused" in y
    sl = y["second_look"]
    assert (sl["cause"], sl["same"], sl["quote_found"], sl["inside_item_quote"], sl["outcome"]) == ("alias_hint", True, True, True, "refused")
    assert sl["reason"] == "identity_uncertain"
    assert y["alias_forms"] == [] and (out.counts["merges_unquoted"], out.counts["merges_hint_only"]) == (1, 1)
    assert out.counts["second_look_same"] == 0 and len(c.objects("person")) == 3
    assert c.env.store.q("SELECT rowid, form FROM idx_keys WHERE object_id=? ORDER BY rowid", (person_c.object_id,)) == before


def test_ii_e_a_backed_hint_is_listed_once_but_the_bare_name_remains_weak(tmp_path, capsys):
    b, person, _ = history(tmp_path, "b", second_look=True)
    capsys.readouterr()
    out3 = run_with_label(b, 4, B3, lambda lab: [obj("z", "person", "Бекзат", B3, match=lab(person.object_id))])
    err3 = capsys.readouterr().err
    z = by_id(out3)["z"]
    assert (z["decision"], z["layer"], z["alias_forms"]) == ("enriched", "model", ["Бекзат"]) and out3.counts["merges_unquoted"] == 0
    store = b.env.store
    rows = store.q("SELECT rowid AS rid, run FROM idx_keys WHERE object_id=? AND norm_key=?", (person.object_id, normalise("Бекзат")))
    assert len(rows) == 2 and sum(1 for r in rows if r["rid"] in hint_rows(store)) == 1 and rows[1]["run"] == out3.run
    assert "ALIAS_ADDED" not in err3 and out3.counts["aliases"] == 0
    lake_id = ObjectIndex(store).get(person.object_id).lake_id
    assert [v for v in lake_values(b.env, lake_id, "Aliases") if v != "Бекзат Омаров"] == ["Бекзат"]     # one value in the Lake
    out2 = b2(b, person)
    err2 = capsys.readouterr().err
    y = by_id(out2)["y"]
    assert (y["decision"], y["layer"]) == ("unsure", "none") and "SECOND_LOOK_ASKED" in err2
    assert y["second_look"]["cause"] == "form_weak"
    assert (out2.counts["merges_unquoted"], out2.counts["merges_hint_only"], out2.counts["second_look_asked"]) == (1, 0, 1)
    assert "forms=1 objects=0" in hint_forms_line(err2)
    cand = store.one("SELECT text FROM draft_blocks WHERE run=? AND block='candidates'", (out2.run,))["text"]
    line = next(l for l in cand.splitlines() if "Бекзат Омаров" in l)
    assert line.endswith("| aliases: Бекзат") and ";" not in line                                    # the alias is listed once


def test_a_hint_backed_by_a_direct_merge_whose_item_is_written_in_another_case_adds_no_lake_value_and_declares_no_alias(tmp_path, capsys):
    """B-2: "Бекзат" (a hint) backed by "бекзат": one strong index row, one Lake value, no ALIAS_ADDED, aliases=0."""
    b, person, _ = history(tmp_path, "b", second_look=True)
    capsys.readouterr()
    out = run_with_label(b, 4, B3, lambda lab: [obj("z", "person", "бекзат", B3, match=lab(person.object_id))])
    err = capsys.readouterr().err
    z = by_id(out)["z"]
    assert (z["decision"], z["layer"], z["alias_forms"]) == ("enriched", "model", ["бекзат"])
    store = b.env.store
    rows = store.q("SELECT rowid AS rid, form FROM idx_keys WHERE object_id=? AND norm_key=? ORDER BY rowid", (person.object_id, "бекзат"))
    hints = hint_rows(store)
    assert [r["form"] for r in rows] == ["Бекзат", "бекзат"] and [r["rid"] in hints for r in rows] == [True, False]
    lake_id = ObjectIndex(store).get(person.object_id).lake_id
    assert [v for v in lake_values(b.env, lake_id, "Aliases") if v != "Бекзат Омаров"] == ["Бекзат"]
    assert "ALIAS_ADDED" not in err and out.counts["aliases"] == 0 and not any(c["aliases"] for c in out.batch["objects"] if "aliases" in c)


def test_a_later_rule_merge_backs_a_hint_the_same_way(tmp_path):
    b, person, _ = history(tmp_path, "b", second_look=True)
    out = run_with_label(b, 4, "Бекзат Омаров вернулся.", lambda lab: [
        obj("r", "person", "Бекзат Омаров", "Бекзат Омаров вернулся.", aliases=["Бекзат"])])
    r = by_id(out)["r"]
    assert (r["decision"], r["layer"], r["alias_forms"]) == ("enriched", "rule", ["Бекзат"])
    rows = b.env.store.q("SELECT rowid AS rid FROM idx_keys WHERE object_id=? AND norm_key=?", (person.object_id, "бекзат"))
    assert len(rows) == 2 and sum(1 for r_ in rows if r_["rid"] in hint_rows(b.env.store)) == 1


def test_ii_f_a_bare_rule_hit_with_no_pick_is_asked_in_both_histories(tmp_path):
    a, person_a, _ = history(tmp_path, "a", second_look=False)
    b, person_b, _ = history(tmp_path, "b", second_look=True)
    ya = by_id(b2(a, person_a, n=5, body=B4, match=False, ident="w"))["w"]
    out = b2(b, person_b, n=5, body=B4, match=False, ident="w")
    yb = by_id(out)["w"]
    assert (ya["decision"], ya["layer"], ya["pairs"]) == ("unsure", "none", [person_a.object_id])
    assert ya["second_look"]["cause"] == "form_weak"
    assert (yb["decision"], yb["layer"], yb["pairs"]) == ("unsure", "none", [person_b.object_id])
    assert yb["merge_refused"]["reason"] == "alias_hint" and yb["second_look"]["reason"] == "no_answer"
    assert (out.counts["merges_unquoted"], out.counts["merges_hint_only"], out.counts["second_look_asked"]) == (1, 1, 1)
    cand = b.env.store.one("SELECT text FROM draft_blocks WHERE run=? AND block='candidates'", (out.run,))["text"]
    assert "Бекзат Омаров" in cand                                                         # the block offers him by the hint form in the text


def test_ii_f_2_positive_hint_only_reply_is_withheld_without_backing_the_hint(tmp_path):
    b, person, _ = history(tmp_path, "b", second_look=True)
    store = b.env.store
    before, hints = store.q("SELECT rowid FROM idx_keys ORDER BY rowid"), hint_rows(store)
    out = b2(b, person, n=5, body=B4, match=False, ident="w", second=pairs_answer(same(1, B4)))
    w = by_id(out)["w"]
    assert (w["decision"], w["layer"], w["pairs"]) == ("unsure", "none", [person.object_id])
    assert w["second_look"]["cause"] == "alias_hint" and w["second_look"]["outcome"] == "refused"
    assert w["second_look"]["reason"] == "identity_uncertain" and w["alias_forms"] == []
    assert len(store.q("SELECT rowid FROM idx_keys")) == len(before) + 1 and hint_rows(store) == hints
    assert len(b.objects("person")) == 3 and out.counts["merges_hint_only"] == 1 and out.counts["second_look_same"] == 0


def test_the_bound_is_20_pairs_with_19_refused_picks_and_two_shape_2_items_the_21st_is_over_bound(tmp_path, capsys):
    s = Stand(tmp_path)
    names = ["Агат", "Борей", "Вектор", "Гелий", "Дозор", "Ермак", "Жасмин", "Зенит", "Иней", "Кварц", "Лотос", "Маяк", "Нептун", "Орион",
             "Пилот", "Ракета", "Сокол", "Титан", "Улей"]
    s.run(1, "\n\n".join(f"{n} описан." for n in names + ["Бекзат Омаров"]),
          [obj(f"e{k}", "product", n, f"{n} описан.") for k, n in enumerate(names, 1)] + [obj("p", "person", "Бекзат Омаров", "Бекзат Омаров описан.")])
    person = s.objects("person")[-1]
    seed_alias(ObjectIndex(s.env.store), person.object_id, "Бекзат", "rh1")
    seed_alias(ObjectIndex(s.env.store), person.object_id, "Омаров", "rh2")
    body = "\n\n".join(f"{n} и Предмет {k}." for k, n in enumerate(names, 1)) + "\n\nБекзат Омаров был: Бекзат, Омаров."
    probe = s.run(2, body, [], hand_off=False)
    labels = {ObjectIndex(s.env.store).get(v).name: k for k, v in probe.draft["given"]["labels"].items() if k != "K-0000"}
    items = [obj(f"i{k}", "product", f"Предмет {k}", f"Предмет {k}.", match=labels[n]) for k, n in enumerate(names, 1)]
    items += [obj("s1", "person", "Бекзат", "Бекзат Омаров был: Бекзат, Омаров."), obj("s2", "person", "Омаров", "Бекзат Омаров был: Бекзат, Омаров.")]
    capsys.readouterr()
    out = s.run(2, body, items, second=pairs_answer(*[not_same(k) for k in range(1, 21)]), again=True)
    err = capsys.readouterr().err
    by = by_id(out)
    assert out.counts["merges_unquoted"] == 21 and out.counts["merges_hint_only"] == 2 and out.counts["second_look_asked"] == 20
    assert by["s1"]["second_look"]["pair"] == "P20" and by["s1"]["second_look"]["cause"] == "alias_hint"
    last = by["s2"]["second_look"]
    assert (last["pair"], last["outcome"], last["reason"], last["cause"]) == (None, "not_asked", "over_bound", "alias_hint")
    assert by["s2"]["decision"] == "unsure" and by["s2"]["pairs"] == [person.object_id] and "merge_refused" in by["s2"]
    assert "pairs=20 not_asked=1" in events(err, "SECOND_LOOK_ASKED")[0] and "hint_pairs=1" in events(err, "SECOND_LOOK_ASKED")[0]


def test_a_shape_2_item_is_refused_not_merged_with_no_answer_and_with_a_failed_pair_count(tmp_path):
    b, person, _ = history(tmp_path, "b", second_look=True)
    out = b2(b, person, second=pairs_answer({"id": "P1", "same": True}))              # no quote
    y = by_id(out)["y"]
    assert y["decision"] == "unsure" and y["second_look"]["reason"] == "no_quote" and y["second_look"]["cause"] == "alias_hint"


def test_a_recorded_meetings_party_named_only_by_a_hint_form_is_unresolved(tmp_path):
    from extraction_support import make_note
    from kos_graph.extraction import model as model_mod, run as run_mod
    from extraction_support import answer, params
    s = Stand(tmp_path)
    s.run(1, B0, [obj("p", "person", "Бекзат Омаров", B0)])
    person = s.objects("person")[-1]
    seed_alias(ObjectIndex(s.env.store), person.object_id, "Бекзат", "rh1")
    raw = make_note(s.reader, "rec", "Встреча по сети.", doc_type="meeting_notes", title="Сеть", date="2 декабря", parties=[("Бекзат", None)])
    p = params(s.env.store, model_mod.InjectedSource([answer(obj("m", "meeting", "Сеть", "Встреча по сети.", match="M-REC"))]), s.reader)
    out = run_mod.process_note(p, content_id=CIDS[6], note=raw, epoch=0, file="F6", modified_at="2026-12-01T10:00:00Z")
    assert out.result == "handoff" and out.built.stats["parties_unresolved"] == 1


# ---- the owner on the stand and the owner command -------------------------------------------------------------------------------------------


Q1 = "Напишите мне до пятницы, что решили.\n\nРуководитель проекта утвердил план."
Q2 = "Руководитель проекта согласовал бюджет."


def owner_stand(tmp_path, name):
    s = Stand(tmp_path / name)
    item = obj("b", "person", "Руководитель проекта", "Руководитель проекта утвердил план.", match="K-0000", aliases=["Берик Нурланов"])
    s.run(2, Q1, [item], second=pairs_answer(same(1, "Руководитель проекта утвердил план.")))
    return s


def test_iv_b_the_owners_role_form_a_second_look_stored_is_a_hint_row(tmp_path):
    s = owner_stand(tmp_path, "o")
    owner = ObjectIndex(s.env.store).owner()
    assert owner.aliases == ["я", "Руководитель проекта"] and owner.hints == ["Руководитель проекта"]
    assert owner.strong_forms() == ["Берик Нурланов", "я"]


def test_iv_c_the_owners_hint_form_is_asked_again_and_the_owner_guard_counts_it(tmp_path, capsys):
    s = owner_stand(tmp_path, "o")
    capsys.readouterr()
    out = s.run(3, Q2, [obj("q", "person", "Руководитель проекта", Q2, match="K-0000")])
    err = capsys.readouterr().err
    owner = ObjectIndex(s.env.store).owner()
    q = by_id(out)["q"]
    assert (q["decision"], q["layer"], q["pairs"]) == ("unsure", "owner_guard", [owner.object_id])
    assert q["merge_refused"] == {"object_id": owner.object_id, "reason": "alias_hint"} and q["second_look"]["reason"] == "no_answer"
    c = out.counts
    assert (c["merges_unquoted"], c["merges_hint_only"], c["second_look_asked"], c["second_look_refused"]) == (1, 1, 1, 1)
    assert "owner_guard=1" in events(err, "MATCHES_DECIDED")[0] and ObjectIndex(s.env.store).owner().aliases == ["я", "Руководитель проекта"]
    assert len(s.objects("person")) == 2


def test_iv_d_a_confirmed_owner_hint_pair_is_second_look_and_not_an_owner_guard_decision(tmp_path, capsys):
    s = owner_stand(tmp_path, "o")
    capsys.readouterr()
    out = s.run(3, Q2, [obj("q", "person", "Руководитель проекта", Q2, match="K-0000")], second=pairs_answer(same(1, Q2)))
    err = capsys.readouterr().err
    q = by_id(out)["q"]
    assert (q["decision"], q["layer"], q["second_look"]["cause"], q["second_look"]["outcome"]) == ("enriched", "second_look", "alias_hint", "merged")
    assert "owner_guard=0" in events(err, "MATCHES_DECIDED")[0] and "merges_hint_only=1" in events(err, "MATCHES_DECIDED")[0]
    assert len(s.objects("person")) == 1 and ObjectIndex(s.env.store).owner().aliases == ["я", "Руководитель проекта"]


def test_the_owner_command_writes_a_strong_row_for_a_form_he_holds_only_as_a_hint_and_it_then_admits_by_name(tmp_path, capsys):
    s = owner_stand(tmp_path, "o")
    from kos_graph.extraction.commands import owner as owner_command
    from types import SimpleNamespace
    store = s.env.store
    run = SimpleNamespace(args=SimpleNamespace(data=str(tmp_path / "o" / "store"), name="Берик Нурланов", alias=["Руководитель проекта"]),
                          run_id="00000000-0000-7000-8000-000000000002", result=None, store=None)
    store.close()
    assert owner_command(run) == 0 and run.result == {"owner_created": 0, "owner_aliases_added": 1}
    s.env.store = run.store
    owner = ObjectIndex(run.store).owner()
    assert owner.hints == [] and "Руководитель проекта" in owner.strong_forms()
    assert matching.OwnerGuard(owner).meets("Руководитель проекта")


# ---- one alias per key, in the blocks and the egress filter ------------------------------------------------------------------------------------


def backed(tmp_path):
    b, person, _ = history(tmp_path, "b", second_look=True)
    run_with_label(b, 4, B3, lambda lab: [obj("z", "person", "Бекзат", B3, match=lab(person.object_id))])
    return b, person


def test_after_a_backing_the_pairs_blocks_known_line_lists_the_alias_once(tmp_path):
    b, person = backed(tmp_path)
    body = "Бекзат Омаров был: Омаров сказал."
    out = run_with_label(b, 5, body, lambda lab: [obj("m", "person", "Омаров", "Омаров сказал.", match=lab(person.object_id))],
                         second=pairs_answer(not_same(1)))
    known = next(l for l in b.env.store.one("SELECT text FROM draft_stage_blocks WHERE run=? AND stage='second_look' AND block='pairs'",
                                            (out.run,))["text"].splitlines() if l.startswith("known:"))
    assert known.endswith("| Бекзат Омаров | aliases: Бекзат") and known.count("Бекзат") == 2


def test_the_listed_filter_keeps_an_alias_once_when_any_row_of_its_key_is_allowed_and_counts_forms_withheld_per_key(tmp_path, capsys):
    b, person = backed(tmp_path)
    store = b.env.store
    known = ObjectIndex(store).get(person.object_id)
    digest = lambda n: CIDS[n].split(":", 1)[1]
    keep = egress.Allowance(store, CIDS[5], {digest(1): True, digest(4): True})            # B1's row is withheld, B3's is allowed
    shown = keep.known(known)
    assert shown.aliases == ["Бекзат"] and keep.forms_withheld == 0
    none = egress.Allowance(store, CIDS[5], {digest(1): True})                             # both rows of the key are withheld
    assert none.known(known).aliases == [] and none.forms_withheld == 1
    capsys.readouterr()
    none.log("r")
    assert "forms_withheld=1" in capsys.readouterr().err


def test_a_second_row_of_a_key_is_one_form_in_the_memory_index_strong_when_any_row_is(tmp_path):
    b, person = backed(tmp_path)
    mem = MemIndex(b.env.store, registry_base())
    forms = mem.objs[person.object_id]["forms"]
    assert [f[0] for f in forms] == ["Бекзат Омаров", "Бекзат"] and forms[1][4] is False


# ---- the passage gate, the backfill end to end --------------------------------------------------------------------------------------------------


def test_the_version_floor_is_2_5_and_3_5(tmp_path):
    assert secondlook.VERSION_FLOOR == {2: (2, 5), 3: (3, 5)}
    assert [secondlook.version_passes(v) for v in ("2.4", "2.5", "3.4", "3.5", "3.10")] == [False, True, False, True, True]


# ---- a failed call on a shape-2 pair, and the backfill through the entry point --------------------------------------------------------------


from test_second_look_cli import first_note, real_models, real_run, scripted, draft_of, run_rows  # noqa: E402,F401
from test_amendment4 import stand3  # noqa: E402,F401
from test_extraction_cli import QUOTE  # noqa: E402
from test_openrouter import priced, refusal  # noqa: E402
from extraction_support import answer  # noqa: E402


def hint_on(data, name, form, run):
    store = Store.open(data)
    try:
        ix = ObjectIndex(store)
        object_id = next(k.object_id for k in ix.all() if k.name == name)
        seed_alias(ix, object_id, form, run)
    finally:
        store.close()


def test_a_403_on_a_shape_2_pair_makes_it_call_failed_and_never_merges_it(stand3, scripted, capsys, monkeypatch, tmp_path):
    lake, data, tmp = first_note(stand3, capsys)
    hint_on(data, "Kestrel Shelving Ltd", "Kestrel", "rh1")
    real_models(monkeypatch, tmp_path)
    scripted.replies = [priced(answer(obj("p", "organization", "Kestrel", '(the "Client")'))), refusal(403)]
    code, out, err = real_run(lake, data, capsys, "sha256:" + "2" * 64)
    assert code == 0
    item = next(i for i in draft_of(data, "sha256:" + "2" * 64)["items"] if i["id"] == "p")
    assert (item["second_look"]["outcome"], item["second_look"]["reason"], item["second_look"]["cause"]) == ("refused", "call_failed", "alias_hint")
    assert item["decision"] == "unsure" and item["merge_refused"]["reason"] == "alias_hint"


from test_second_look_backfill import with_vendor  # noqa: E402
from test_extraction_cli import stand  # noqa: E402,F401
from test_types_backfill import HEX, answers_dir, apply, preview, rows  # noqa: E402


def hint_backfill(stand, capsys, second=None):
    lake, data, tmp = with_vendor(stand, capsys)
    hint_on(data, "Kestrel Shelving Ltd", "Kestrel", "rh1")
    d = answers_dir(tmp, answer(obj("o1", "vendor", "Kestrel", '(the "Client")')))
    if second is not None:
        (tmp / "ans" / f"{HEX}.second_look.json").write_text(second)
    p = preview(lake, data, capsys)
    out, err = apply(lake, data, capsys, p["digest"], "--answer-dir", d)
    run_row = rows(data, "SELECT * FROM run_runs WHERE mode='backfill'")[0]
    draft = json.loads(rows(data, "SELECT draft_json FROM draft_drafts WHERE run=?", (run_row["run"],))[0]["draft_json"])
    kestrel = rows(data, "SELECT object_id FROM idx_objects WHERE name='Kestrel Shelving Ltd'")[0]["object_id"]
    return data, err, {i["id"]: i for i in draft["items"] if i["kind"] == "object"}, kestrel


def test_a_backfill_shape_2_item_with_no_second_look_file_is_no_answer_and_with_a_same_it_is_second_look_with_no_alias(stand, capsys):
    data, err, items, kestrel = hint_backfill(stand, capsys)
    o = items["o1"]
    assert (o["decision"], o["layer"], o["pairs"]) == ("unsure", "none", [kestrel])
    assert o["merge_refused"] == {"object_id": kestrel, "reason": "alias_hint"}
    assert (o["second_look"]["reason"], o["second_look"]["cause"], o["second_look"]["pair"]) == ("no_answer", "alias_hint", "P1")
    finished = next(l for l in err.splitlines() if "NOTE_RUN_FINISHED" in l and "merges_unquoted=1" in l)
    assert "merges_hint_only=1" in finished and "second_look_asked=1" in finished
    assert "hint_pairs=1" in next(l for l in err.splitlines() if "SECOND_LOOK_ASKED" in l) and "HINT_FORMS_READ" in err


def test_a_backfill_shape_2_item_with_a_same_is_enriched_second_look_with_empty_alias_forms(stand, capsys):
    data, err, items, kestrel = hint_backfill(stand, capsys, second=json.dumps({"pairs": [{"id": "P1", "same": True, "quote": QUOTE}]}))
    o = items["o1"]
    assert (o["decision"], o["layer"], o["object_id"]) == ("enriched", "second_look", kestrel) and "merge_refused" not in o
    assert o["alias_forms"] == [] and o["second_look"]["outcome"] == "merged"
    assert rows(data, "SELECT COUNT(*) AS n FROM idx_keys WHERE object_id=?", (kestrel,))[0]["n"] == 2          # its name and the hint row
