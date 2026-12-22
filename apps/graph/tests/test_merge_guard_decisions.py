"""SPEC-069 amendment 28 (AC-20, unit level): a model's pick of a known object is taken only when the item's quote names that object.

The Grok case, the persons that stay merged, the rule layer's evidence, the owner, the counts, the draft's `merge_refused`, a backfill's
picks and the end-to-end single run with its log lines. Invented data only."""

import pytest

from kos_graph import log, registry
from kos_graph.extraction import matching, mergeguard, model as model_mod, run as run_mod
from kos_graph.extraction.index import ObjectIndex
from kos_graph.extraction.normalize import normalise
from kos_graph.inbox import fillpolicy
from kos_graph.inbox.memindex import MemIndex
from kos_graph.store import Store

from extraction_support import StubReader, answer, make_note, obj, params, registry_base
from helpers import Env

GROK = "Grok-бот дайджеста рынка"
CHAT1 = "Grok: у этого ноутбука нет вентилятора, он тихий."
CHAT2 = "Grok: держи его на подставке."


@pytest.fixture
def index(tmp_path):
    s = Store.open(tmp_path / "d")
    ix = ObjectIndex(s)
    yield ix
    s.close()


def add(index, type_key, name, aliases=(), **more):
    return index.add_object(type_key, name, aliases, run="r0", **more)


def item(ident, type_, name, quote, match="new", aliases=()):
    return {**obj(ident, type_, name, quote, match=match, aliases=aliases), "quote_found": True}


def block_of(index, *mentions):
    return matching.build_candidates(index, list(mentions), normalise(" ".join(m[0] for m in mentions)), None)


def label_of(block, known):
    return next(k for k, v in block.labels.items() if v == known.object_id)


def decide(index, block, *items, compat=False):
    return matching.decide(list(items), block, index, has_meeting=False, registry=registry_base(), compat=compat)


# ---- AC-20 (i): the Grok case ---------------------------------------------------------------------------------------------------

def test_the_grok_pick_is_unsure_with_one_pair_and_the_second_grok_item_is_enriched_by_rule_into_the_new_object(index):
    add(index, "person", "Берик Нурланов", ["я"], owner=True)
    product = add(index, "product", GROK)
    block = block_of(index, (GROK, "product"))
    label = label_of(block, product)
    out = decide(index, block, item("a", "product", "Grok", CHAT1, match=label), item("b", "product", "Grok", CHAT2, match=label))
    a, b = out["a"], out["b"]
    assert (a.decision, a.layer, a.pairs, a.merge_refused) == ("unsure", "none", [product.object_id], product.object_id)
    assert a.object_id != product.object_id
    assert (b.decision, b.layer, b.object_id, b.pairs, b.merge_refused) == ("enriched", "rule", a.object_id, [], product.object_id)
    assert matching.counts(out, [])["merges_unquoted"] == 2
    assert matching.counts(out, [])["by_model"] == 0 and matching.counts(out, [])["owner_guard"] == 0


def test_no_alias_is_planned_onto_the_known_object_and_the_new_object_keeps_the_items_forms(index):
    add(index, "person", "Берик Нурланов", ["я"], owner=True)
    product = add(index, "product", GROK)
    block = block_of(index, (GROK, "product"))
    label = label_of(block, product)
    first = item("a", "product", "Grok", CHAT1, match=label, aliases=["Грок"])
    out = decide(index, block, first, item("b", "product", "Grok", CHAT2, match=label))
    allowed, kept = matching.alias_plan(index, first, out["a"], {}, registry_base(), [])
    assert (allowed, kept) == (["Грок"], [])                       # the new object's alias, judged as a new object's is
    assert out["b"].object_id == out["a"].object_id != product.object_id     # whatever is planned for "b" goes to the new object
    assert not index.has_form(product.object_id, "Grok") and index.get(product.object_id).aliases == []


def test_a_later_note_names_the_new_object_by_rule_not_the_known_product(index):
    add(index, "person", "Берик Нурланов", ["я"], owner=True)
    product = add(index, "product", GROK)
    new = add(index, "product", "Grok Mini")                       # what the refused pick made, stored (two words: amendment 29, revision 2)
    block = block_of(index, ("Grok Mini", "product"))
    out = decide(index, block, item("a", "product", "Grok Mini", "Grok Mini снова советует подставку", match="new"))
    assert (out["a"].decision, out["a"].layer, out["a"].object_id) == ("enriched", "rule", new.object_id)
    assert out["a"].object_id != product.object_id


def test_a_one_word_name_that_another_product_shares_is_asked_not_merged_by_the_rule(index):
    add(index, "person", "Берик Нурланов", ["я"], owner=True)
    add(index, "product", GROK)
    new = add(index, "product", "Grok")
    block = block_of(index, ("Grok", "product"))
    out = decide(index, block, item("a", "product", "Grok", "Grok снова советует подставку", match="new"))["a"]
    assert (out.decision, out.cause, out.merge_refused, out.pairs) == ("unsure", "form_weak", new.object_id, [new.object_id])


def test_two_or_more_rule_hits_on_objects_this_run_made_give_a_pair_to_the_refused_pick_and_to_each_hit(index):
    add(index, "person", "Берик Нурланов", ["я"], owner=True)
    product = add(index, "product", GROK)
    other = add(index, "organization", "Контора Север")              # a pick of another type (not a Person: amendment 25 is not in play)
    block = block_of(index, (GROK, "product"), ("Контора Север", "organization"))
    plabel, hlabel = label_of(block, product), label_of(block, other)
    out = decide(index, block, item("a", "product", "Grok", "Grok один", match=hlabel), item("b", "product", "Grok", "Grok два", match=hlabel),
                 item("c", "product", "Grok", CHAT1, match=plabel))
    assert out["a"].decision == out["b"].decision == "unsure"                         # picks of another type: unsure as before
    assert out["a"].merge_refused is None and out["b"].merge_refused is None
    c = out["c"]
    assert (c.decision, c.layer, c.merge_refused) == ("unsure", "none", product.object_id)
    assert c.pairs == [product.object_id, out["a"].object_id, out["b"].object_id]
    assert matching.counts(out, [])["merges_unquoted"] == 1


# ---- AC-20 (ii): merges that must stay ------------------------------------------------------------------------------------------

def test_an_inflected_person_pick_goes_to_the_second_look_when_the_person_is_known_by_a_first_name_amendment_33(index, monkeypatch):
    """AC-20 (ii)'s "Динара", changed by amendment 33 (Known limits): a Person known only as "Динара" is no code merge for a pick by
    "Динара Сапарова"; with no answer a new Person with a pair, with "same" a merge of layer `second_look`. The organisation stays a code
    merge (its form is quoted whole), and with the ending at zero it is still the same."""
    add(index, "person", "Берик Нурланов", ["я"], owner=True)
    dinara = add(index, "person", "Динара")
    atlas = add(index, "organization", "Атлас Логистик")
    block = block_of(index, ("Динара Сапарова", "person"), ("Атлас", "organization"))
    quote_p, quote_o = "Веду вместе с Динарой Сапаровой.", "Перевели склад в Атлас Логистик."
    items = (item("p", "person", "Динара Сапарова", quote_p, match=label_of(block, dinara)),
             item("o", "organization", "Атлас", quote_o, match=label_of(block, atlas)))
    out = decide(index, block, *items)
    assert (out["p"].decision, out["p"].layer, out["p"].pairs, out["p"].merge_refused, out["p"].cause) == (
        "unsure", "none", [dinara.object_id], dinara.object_id, "form_weak")
    assert (out["o"].decision, out["o"].layer, out["o"].object_id) == ("enriched", "model", atlas.object_id)
    assert matching.counts(out, [])["merges_unquoted"] == 1 and matching.counts(out, [])["form_weak"] == 1
    again = matching.decide(list(items), block, index, has_meeting=False, registry=registry_base(), confirmed=frozenset({("p", dinara.object_id)}))
    assert (again["p"].decision, again["p"].layer, again["p"].object_id) == ("enriched", "second_look", dinara.object_id)
    monkeypatch.setattr(mergeguard.refuses, "__defaults__", (0, None))                   # the literal reading: MERGE_ENDING = 0
    out = decide(index, block, *items)
    assert out["p"].decision == "unsure" and out["p"].pairs == [dinara.object_id] and out["p"].merge_refused == dinara.object_id
    assert out["o"].decision == "enriched"                                          # `Атлас Логистик` is quoted whole
    assert matching.counts(out, [])["merges_unquoted"] == 1


# ---- AC-20 (iii): the rule layer's evidence -------------------------------------------------------------------------------------

def test_a_name_with_a_key_of_a_form_is_not_judged_and_the_quote_may_be_any(index):
    add(index, "person", "Берик Нурланов", ["я"], owner=True)
    timur = add(index, "person", "Тимур Ахметов", ["Тимур"])
    block = block_of(index, ("Тимур", "person"))
    out = decide(index, block, item("a", "person", "Тимур", "Он обещал прислать отчёт до пятницы.", match=label_of(block, timur)))
    assert (out["a"].decision, out["a"].layer, out["a"].object_id, out["a"].merge_refused) == ("enriched", "model", timur.object_id, None)
    block = block_of(index, ("Тимур Ахметов", "person"))
    out = decide(index, block, item("b", "person", "Timur Akhmetov", "q", match=label_of(block, timur)))       # the Latin key
    assert out["b"].decision == "enriched" and out["b"].merge_refused is None and matching.counts(out, [])["merges_unquoted"] == 0


def test_a_pick_that_a_rule_hit_on_another_known_object_contradicts_is_decided_as_before_and_not_counted(index):
    add(index, "person", "Берик Нурланов", ["я"], owner=True)
    one = add(index, "person", "Асхат Сулеев")
    two = add(index, "person", "Тимур Ахметов", ["Тимур"])
    block = block_of(index, ("Асхат Сулеев", "person"), ("Тимур", "person"))
    out = decide(index, block, item("a", "person", "Тимур", "q", match=label_of(block, one)))
    assert (out["a"].decision, out["a"].layer, out["a"].pairs, out["a"].merge_refused) == ("unsure", "none", [one.object_id, two.object_id], None)
    assert matching.counts(out, [])["merges_unquoted"] == 0


def test_a_pick_of_another_type_and_the_recorded_meeting_are_not_judged(index):
    add(index, "person", "Берик Нурланов", ["я"], owner=True)
    person = add(index, "person", "Асхат Сулеев")
    block = block_of(index, ("Асхат Сулеев", "person"))
    out = decide(index, block, item("a", "product", "Grok", "q", match=label_of(block, person)),
                 item("m", "meeting", "Планёрка", "q", match="M-REC"))
    assert (out["a"].decision, out["a"].pairs, out["a"].merge_refused) == ("unsure", [person.object_id], None)
    assert out["m"].decision == "recorded_meeting" and matching.counts(out, [])["merges_unquoted"] == 0


def test_the_quote_is_the_text_at_the_items_range_when_the_draft_keeps_it(index):
    add(index, "person", "Берик Нурланов", ["я"], owner=True)
    dinara = add(index, "person", "Динара Кайратовна Сапарова", ["Динара"])     # amendment 33: the one-word form is anchored in a fuller strong name
    block = block_of(index, ("Динара Сапарова", "person"))
    it = item("p", "person", "Динара Сапарова", "Веду вместе  с Динарой Сапаровой.", match=label_of(block, dinara))
    assert decide(index, block, it)["p"].decision == "enriched"
    it["quote_at_range"] = "что-то другое"
    d = decide(index, block, it)["p"]
    assert d.decision == "unsure" and d.merge_refused == dinara.object_id


# ---- AC-20 (iv): the owner ------------------------------------------------------------------------------------------------------

def test_the_owner_by_name_is_exempt_and_an_alias_only_owner_pick_is_judged_against_the_owners_forms(index):
    owner = add(index, "person", "Берик Нурланов", ["я", "Берик"], owner=True)
    block = block_of(index)
    out = decide(index, block, item("a", "person", "мне", "Напишите мне до пятницы, что решили.", match="K-0000"),
                 item("b", "person", "Руководитель проекта", "Руководитель проекта утвердил план.", match="K-0000",
                      aliases=["Берик Нурланов"]))
    a, b = out["a"], out["b"]
    assert (a.decision, a.layer, a.object_id, a.merge_refused) == ("enriched", "model", owner.object_id, None)
    assert (b.decision, b.layer, b.pairs, b.merge_refused) == ("unsure", "none", [owner.object_id], owner.object_id)   # never `owner_guard`
    assert b.object_id != owner.object_id
    counts = matching.counts(out, [])
    assert counts["merges_unquoted"] == 1 and counts["owner_guard"] == 0 and counts["by_model"] == 1


def test_an_alias_only_owner_pick_whose_quote_names_an_owner_form_is_taken(index):
    owner = add(index, "person", "Берик Нурланов", ["я", "Берик"], owner=True)
    out = decide(index, block_of(index), item("b", "person", "Руководитель проекта", "Берик утвердил план.", match="K-0000",
                                              aliases=["Берик"]))
    assert (out["b"].decision, out["b"].layer, out["b"].object_id) == ("enriched", "model", owner.object_id)


def test_an_owner_pick_refused_by_the_owners_guard_stays_the_owner_guards_and_is_not_counted_here(index):
    add(index, "person", "Берик Нурланов", ["я", "Берик"], owner=True)
    out = decide(index, block_of(index), item("a", "person", "Асхат Сулеев", "Асхат Сулеев пришёл.", match="K-0000"))
    assert out["a"].layer == "owner_guard" and out["a"].merge_refused is None
    assert matching.counts(out, [])["merges_unquoted"] == 0 and matching.counts(out, [])["owner_guard"] == 1


# ---- the counts -----------------------------------------------------------------------------------------------------------------

def test_counts_hold_merges_unquoted():
    d = {"a": matching.Decision("a", "unsure", "none", "x", ["k"], "k"), "b": matching.Decision("b", "enriched", "rule", "x", [], "k"),
         "c": matching.Decision("c", "enriched", "model", "k"), "d": matching.Decision("d", "new")}
    assert matching.counts(d, [])["merges_unquoted"] == 2


# ---- a backfill's picks are judged ----------------------------------------------------------------------------------------------

def mem_of(tmp_path, *known):
    s = Store.open(tmp_path / "m")
    ix = ObjectIndex(s)
    with s.tx():
        for object_id, type_key, name, aliases in known:
            ix.add_object(type_key, name, aliases, run="r0", object_id=object_id)
    return s, MemIndex(s, registry.compose([registry.BASE_PATH], []))


def fitem(ident, type_, name, quote, match="new", aliases=()):
    return {"id": ident, "key": f"b.{ident}", "kind": "object", "type": type_, "name": name, "aliases": list(aliases), "match": match,
            "quote": quote, "quote_found": True}


def test_a_backfill_pick_is_judged_and_objects_this_run_made_are_not_a_contradicting_rule_hit(tmp_path):
    s, mem = mem_of(tmp_path, ("g1", "product", GROK, ()))
    out = fillpolicy.decide([fitem("a", "product", "Grok", CHAT1, match="K-0001"), fitem("b", "product", "Grok", CHAT2, match="K-0001")],
                            mem, labels={"K-0001": "g1"}, shown=frozenset({"g1"}), model=True)
    a, b = out.decisions["b.a"], out.decisions["b.b"]
    assert (a.decision, a.layer, a.pairs, a.merge_refused) == ("unsure", "none", ["g1"], "g1")
    assert (b.decision, b.layer, b.object_id, b.pairs, b.merge_refused) == ("enriched", "rule", a.object_id, [], "g1")
    assert out.merges_unquoted == 2 and (out.new, out.unsure, out.enriched) == (0, 1, 1)
    assert not mem.has_form("g1", "Grok")
    s.close()


def test_a_backfill_pick_that_the_quote_names_is_taken_and_one_with_a_key_of_a_form_is_not_judged(tmp_path):
    s, mem = mem_of(tmp_path, ("g1", "product", GROK, ["Грок", "Грок-бот"]), ("d1", "person", "Динара Кайратовна Сапарова", ["Динара"]))
    # amendment 33: each one-word form is anchored in a fuller strong form of its object
    out = fillpolicy.decide([fitem("a", "product", "Grok", "Grok-бот дайджеста рынка молчит", match="K-0001"),
                             fitem("b", "product", "грок", "q", match="K-0001"),
                             fitem("c", "person", "Динара Сапарова", "Веду вместе с Динарой Сапаровой.", match="K-0002")],
                            mem, labels={"K-0001": "g1", "K-0002": "d1"}, shown=frozenset({"g1", "d1"}), model=True)
    assert [out.decisions[f"b.{k}"].object_id for k in "abc"] == ["g1", "g1", "d1"]
    assert all(out.decisions[f"b.{k}"].layer == "model" or k == "b" for k in "abc") and out.merges_unquoted == 0
    s.close()


def test_a_backfill_pick_that_a_rule_hit_on_another_known_object_contradicts_is_not_judged(tmp_path):
    s, mem = mem_of(tmp_path, ("a1", "person", "Асхат Сулеев", ()), ("t1", "person", "Тимур Ахметов", ["Тимур"]))
    out = fillpolicy.decide([fitem("a", "person", "Тимур", "q", match="K-0001")], mem, labels={"K-0001": "a1"},
                            shown=frozenset({"a1"}), model=True)
    d = out.decisions["b.a"]
    assert (d.decision, d.pairs, d.merge_refused) == ("unsure", ["a1", "t1"], None) and out.merges_unquoted == 0
    s.close()


def test_a_backfill_owner_pick_by_name_is_exempt_and_an_alias_only_one_is_judged(tmp_path):
    s, mem = mem_of(tmp_path, ("o1", "person", "Берик Нурланов", ["я", "Берик"]))
    with s.tx():                                                     # the owner's flag is on the index row, so mark it directly
        s.conn.execute("UPDATE idx_objects SET owner=1 WHERE object_id='o1'")
    known_owner = ObjectIndex(s).owner()
    out = fillpolicy.decide([fitem("a", "person", "мне", "q", match="K-0000"),
                             fitem("b", "person", "Руководитель проекта", "Руководитель проекта утвердил план.", match="K-0000",
                                   aliases=["Берик Нурланов"])],
                            mem, labels={"K-0000": "o1"}, shown=frozenset({"o1"}), model=True, owner=known_owner)
    a, b = out.decisions["b.a"], out.decisions["b.b"]
    assert (a.decision, a.object_id) == ("enriched", "o1")
    assert (b.decision, b.layer, b.pairs, b.merge_refused) == ("unsure", "none", ["o1"], "o1")
    assert out.merges_unquoted == 1 and out.owner_guard == 0
    s.close()


def test_a_fill_makes_no_pick_so_its_count_is_zero(tmp_path):
    s, mem = mem_of(tmp_path, ("g1", "product", GROK, ()))
    out = fillpolicy.decide([fitem("a", "product", "Grok", CHAT1, match="K-0001")], mem)
    assert out.merges_unquoted == 0 and out.decisions["b.a"].merge_refused is None
    s.close()


# ---- the single run: the draft, the counts and the log --------------------------------------------------------------------------

BODY = (f"{GROK} опять молчит с утра.\n\n{CHAT1}\n\n{CHAT2}")


def test_the_single_run_keeps_merge_refused_counts_it_and_logs_no_form_or_quote(tmp_path, capsys):
    env = Env(tmp_path, level=4)
    log.setup("00000000-0000-7000-8000-000000000001", 4, "test")
    with env.store.tx():
        ix = ObjectIndex(env.store)
        ix.add_object("person", "Берик Нурланов", ["я"], run=None, owner=True)
        product = ix.add_object("product", GROK, [], run="r0")
    reader = StubReader()
    raw = make_note(reader, "g2", BODY, doc_type="note", people=[])
    capsys.readouterr()
    answers = [answer(obj("a", "product", "Grok", CHAT1, match="K-0001"), obj("b", "product", "Grok", CHAT2, match="K-0001"))]
    p = params(env.store, model_mod.InjectedSource(answers), reader)
    outcome = run_mod.process_note(p, content_id="sha256:" + "4" * 64, note=raw, epoch=0, file="F", modified_at="2026-12-01T10:00:00Z")
    run_mod.complete_handoff(p, outcome, env.enter([outcome.batch], run=outcome.run))
    err = capsys.readouterr().err
    by = {i["id"]: i for i in outcome.draft["items"] if i["kind"] == "object"}
    assert outcome.draft["extractor_version"] == "2.14" and outcome.draft["draft_version"] == 2
    assert (by["a"]["decision"], by["a"]["layer"]) == ("unsure", "none") and by["a"]["pairs"] == [product.object_id]
    assert (by["b"]["decision"], by["b"]["layer"], by["b"]["object_id"]) == ("enriched", "rule", by["a"]["object_id"]) and "pairs" not in by["b"]
    for k in "ab":
        assert by[k]["match"] == "K-0001" and by[k]["merge_refused"] == {"object_id": product.object_id, "reason": "merge_unquoted"}
    assert outcome.counts["merges_unquoted"] == 2
    ix = ObjectIndex(env.store)
    assert ix.get(product.object_id).aliases == [] and len(ix.all("product")) == 2
    assert [pair["object_b"] for pair in ix.pairs()] == [product.object_id]
    decided = err.split("MATCHES_DECIDED")[1].split("\n")[0]
    assert "merges_unquoted=2" in decided and "by_model=0" in decided
    assert "merges_unquoted=2" in err.split("NOTE_RUN_FINISHED")[1].split("\n")[0]
    for line in err.splitlines():                                   # no log line holds a form or a quote
        assert "вентилятор" not in line and "подставке" not in line and "дайджеста" not in line
