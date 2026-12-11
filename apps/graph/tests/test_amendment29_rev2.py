"""SPEC-069 amendment 29, revision 2 (AC-21 (x), (xi) and the automated tests): a known form that does not tell an individual apart merges
nothing by code. `one_word`, `shares_word`, `evidence`, `shares` (both indexes), the weak pick and the weak rule hit in step 11, the
backfill's and the fill's policy, the order of the causes, the counts, `weak_pairs`, and the cases A1-A4, P1, P2 and (x-b) to (x-g) at the
decision level and (x), (x-b), (x-c) end to end in a single run and a staged run. Invented data only."""

import pytest

from kos_graph import log, registry
from kos_graph.extraction import (EXTRACTOR_VERSION, STAGED_EXTRACTOR_VERSION, matching, mergeguard, model as model_mod, run as run_mod,
                                  secondlook)
from kos_graph.extraction.index import ObjectIndex
from kos_graph.extraction.normalize import normalise
from kos_graph.inbox import fillpolicy
from kos_graph.inbox.memindex import MemIndex
from kos_graph.store import Store

from extraction_support import StubReader, answer, make_note, obj, params, registry_base
from helpers import Env
from staged_support import hand_off, links, roots, staged_note
from test_hint_forms import seed_alias

# ---- the pure functions ------------------------------------------------------------------------------------------------------


def test_the_versions_rise_and_the_second_looks_floor_stays():
    assert (EXTRACTOR_VERSION, STAGED_EXTRACTOR_VERSION) == (("2.11", "3.11"))
    assert secondlook.VERSION_FLOOR == {2: (2, 5), 3: (3, 5)}


def test_one_word():
    for form in ("агент", "Qwen3", "ChatGPT", "Ербол", "o'zbek", "Агенты"):
        assert mergeguard.one_word(form), form
    for form in ("AI-агенты", "mb-3", "GPT-4o", "агент остатков", "", "  ", "«»"):
        assert not mergeguard.one_word(form), form


def test_shares_word_equal_or_one_begins_with_the_other_by_at_most_two_letters_and_cuts_nothing_from_the_end():
    yes = [("агент", "агента"), ("агенты", "агент"), ("qwen", "qwen3"), ("марат", "марат"), ("qwen3", "qwen3"), ("алия", "алиям"),
           ("ербол", "ерболат"), ("дан", "дана")]
    no = [("марат", "мария"), ("ербол", "ербулан"), ("айдар", "айдана"), ("домашка", "домашек"), ("проверка", "проверить"),
          ("qwen3", "qwen35"), ("агент", "агентство"), ("ли", "лии"), ("", "агент"), ("агент", "")]
    for f, w in yes:
        assert mergeguard.shares_word(f, w), (f, w)
    for f, w in no:
        assert not mergeguard.shares_word(f, w), (f, w)
    # a shorter word of three letters is enough, of two it is not; the digit rule is about f only
    assert mergeguard.shares_word("гпт", "гпт4") is True and mergeguard.shares_word("ли", "лии") is False
    assert mergeguard.shares_word("qwen", "qwen3") and not mergeguard.shares_word("qwen3", "qwen")
    assert mergeguard.shares_word("агент", "агента", ending=0) is False


def test_the_words_stands_would_match_but_shares_word_does_not():
    # `stands` cuts two letters from the end of a five-letter form, so "Марат" stands in "Мария"; `shares_word` does not
    assert mergeguard.stands("Марат", "Мария") and not mergeguard.shares_word("марат", "мария")
    assert mergeguard.stands("Ербол", "Ербулан") and not mergeguard.shares_word("ербол", "ербулан")


EVIDENCE_CASES = [
    ("Сделка Тулпар по лизингу", "Сделку по лизингу закрыли в пятницу.", ["Сделка Тулпар по лизингу"], None),
    ("Сделка Тулпар по лизингу", "Сделку по лизингу закрыли в пятницу.", ["Сделка Тулпар по лизингу"], "Сделку по лизингу закрыли в пятницу."),
    ("Сделка Тулпар по лизингу", "Сделку по лизингу закрыли в пятницу.", ["Сделка Тулпар по лизингу"],
     "Сделку с Тулпар по лизингу закрыли в пятницу."),
    ("агент остатков", "под агента остатков и прогноз", ["агент", "агенты"], None),
    ("агент остатков", "под агента остатков и прогноз", ["агент", "агенты"], "под агента остатков и прогноз"),
    ("Grok", "Grok снова советует", ["Grok-бот дайджеста рынка"], None),
    ("Grok", "Grok-бот дайджеста рынка снова советует", ["Grok-бот дайджеста рынка"], None),
    ("", "Алия пришла", ["Алия"], None),
    ("Алия", "", ["Алия"], "Алия"),
    ("Другое", "Алия пришла", [], None),
    ("Динара", "Веду вместе с Динарой Сапаровой.", ["Динара Сапарова", "Динара"], "Динара"),
]


@pytest.mark.parametrize("name,quote,forms,text", EVIDENCE_CASES)
def test_evidence_is_not_refuses_and_keeps_the_forms_in_the_order_given(name, quote, forms, text):
    found = mergeguard.evidence(name, quote, forms, text=text)
    assert bool(found) is (not mergeguard.refuses(name, quote, forms, text=text))
    assert found == [f for f in forms if f in found]


def test_evidence_lists_the_keyed_forms_when_grounded_and_the_forms_standing_in_the_quote():
    forms = ["агент", "агенты", "Другой агент"]
    assert mergeguard.evidence("агент", "q", forms) == ["агент"]
    assert mergeguard.evidence("агент", "q", forms, text="нет") == []                      # not grounded: no exemption (a)
    assert mergeguard.evidence("агент остатков", "прототип своего агента", forms) == ["агент", "агенты"]


# ---- the index: shares -------------------------------------------------------------------------------------------------------


@pytest.fixture
def index(tmp_path):
    s = Store.open(tmp_path / "d")
    ix = ObjectIndex(s)
    yield ix
    s.close()


def add(index, type_key, name, aliases=(), **more):
    return index.add_object(type_key, name, aliases, run="r0", **more)


def mem_of(index):
    return MemIndex(index.store, registry_base())


def item(ident, type_, name, quote="q", match="new", aliases=()):
    return {**obj(ident, type_, name, quote, match=match, aliases=aliases), "quote_found": True}


def block_of(index, *mentions):
    return matching.build_candidates(index, list(mentions), normalise(" ".join(m[0] for m in mentions)), None)


def label_of(block, known):
    return next(k for k, v in block.labels.items() if v == known.object_id)


REG = registry_base()


@pytest.mark.parametrize("kind", ["db", "mem"])
def test_shares_the_own_object_is_not_counted_and_a_sibling_type_and_another_branch_are_not(index, kind):
    me = add(index, "product", "агент")
    add(index, "organization", "агент и партнёры")           # a sibling type (both under thing)
    add(index, "person", "агентов Ерлан")                     # another branch
    other = mem_of(index) if kind == "mem" else index
    assert other.shares("агент", me.object_id, "product", REG) is False
    twin = add(index, "product", "агент для сверки счетов")
    other = mem_of(index) if kind == "mem" else index
    assert other.shares("агент", me.object_id, "product", REG) is True
    assert other.shares("агент", twin.object_id, "product", REG) is True         # the first object's form, seen from the second


@pytest.mark.parametrize("kind", ["db", "mem"])
def test_shares_counts_an_ancestor_and_a_descendant_and_takes_the_items_type(index, kind):
    me = add(index, "work", "домашка")
    add(index, "task", "домашка потока")           # a descendant of work
    add(index, "project", "поток 3")
    other = mem_of(index) if kind == "mem" else index
    assert other.shares("домашка", me.object_id, "work", REG) is True            # an item of the ancestor type counts every descendant
    assert other.shares("домашка", me.object_id, "task", REG) is True            # item type task, known work: an ancestor
    assert other.shares("домашка", me.object_id, "meeting", REG) is False       # a sibling of task: no
    assert other.shares("поток", me.object_id, "work", REG) is True


@pytest.mark.parametrize("kind", ["db", "mem"])
def test_shares_with_no_registry_counts_only_the_same_type(index, kind):
    me = add(index, "work", "домашка")
    add(index, "task", "домашка потока")
    other = mem_of(index) if kind == "mem" else index
    assert other.shares("домашка", me.object_id, "work", None) is False
    add(index, "work", "домашка потока")
    other = mem_of(index) if kind == "mem" else index
    assert other.shares("домашка", me.object_id, "work", None) is True


@pytest.mark.parametrize("kind", ["db", "mem"])
def test_shares_counts_a_hint_form_and_reads_only_one_word_forms(index, kind):
    me = add(index, "person", "Ербол Сапаров")
    other_person = add(index, "person", "Динара Ким")
    seed_alias(index, other_person.object_id, "Ерболат", "rh1")                   # a hint form of the other person
    other = mem_of(index) if kind == "mem" else index
    assert other.shares("Ербол", me.object_id, "person", REG) is True
    assert other.shares("Ербол Сапаров", me.object_id, "person", REG) is False   # a form of two words shares nothing
    assert other.shares("", me.object_id, "person", REG) is False


def test_shares_is_read_again_after_a_write_and_read_hints_drops_the_map(index):
    me = add(index, "product", "агент")
    assert index.shares("агент", me.object_id, "product", REG) is False
    add(index, "product", "агент остатков")
    assert index.shares("агент", me.object_id, "product", REG) is True
    index.read_hints()
    assert index.shares("агент", me.object_id, "product", REG) is True


def test_the_word_lookup_is_the_exact_word_and_two_prefix_ranges(index):
    add(index, "product", "qwen")
    for name in ["qwen3 coder", "qwen35", "qwenxyz", "qwe", "qw", "мария", "марина"]:
        add(index, "product", name)
    words = index.word_map()
    # the exact word and the words beginning with it (at most two letters longer), and the prefixes of it of three or more letters
    got = {w for w in words.sorted if mergeguard.shares_word("qwen", w)}
    assert got == {"qwen", "qwen3", "qwen35", "qwe"}
    assert {o for o, _ in words.matches("qwen")} == {o for w in got for o in words.by_word[w]}
    assert {o for o, _ in words.matches("qwen3")} == {o for w in ("qwen3",) for o in words.by_word[w]}      # a digit: the exact word only


# ---- step 11, the weak pick: the cases of AC-21 (x) at the decision level --------------------------------------------------------


def decide(index, block, *items, **kw):
    return matching.decide(list(items), block, index, has_meeting=False, registry=REG, **kw)


def agents(index, *, a2=True):
    """The owner, A1's Product "агент" and, unless `a2` is False, A2's Product "агент для сверки счетов"."""
    add(index, "person", "Берик Нурланов", ["я"], owner=True)
    a1 = add(index, "product", "агент")
    if a2:
        add(index, "product", "агент для сверки счетов")
    return a1


A3Q = "Под агента остатков нужен доступ к складу."


def test_x_a3_a_pick_whose_only_evidence_is_a_shared_one_word_form_is_refused_as_form_weak(index):
    a1 = agents(index)
    block = block_of(index, ("агент остатков", "product"))
    refusals, causes = [], {}
    d = decide(index, block, item("a", "product", "агент остатков", A3Q, match=label_of(block, a1)), refusals=refusals, causes=causes,
               text=A3Q)["a"]
    assert (d.decision, d.layer, d.cause, d.merge_refused, d.pairs) == ("unsure", "none", "form_weak", a1.object_id, [a1.object_id])
    assert refusals == [("a", a1.object_id)] and causes == {("a", a1.object_id): "form_weak"} and not d.key_ungrounded
    c = matching.counts({"a": d}, [])
    assert (c["form_weak"], c["merges_unquoted"], c["merges_hint_only"], c["key_ungrounded"]) == (1, 1, 0, 0)


def test_x_a3_is_restored_by_a_second_look_that_says_same(index):
    a1 = agents(index)
    block = block_of(index, ("агент остатков", "product"))
    d = decide(index, block, item("a", "product", "агент остатков", A3Q, match=label_of(block, a1)), text=A3Q,
               confirmed=frozenset({("a", a1.object_id)}))["a"]
    assert (d.decision, d.layer, d.object_id, d.cause, d.restored) == ("enriched", "second_look", a1.object_id, "form_weak", a1.object_id)
    assert matching.counts({"a": d}, [])["form_weak"] == 1 and matching.counts({"a": d}, [])["merges_unquoted"] == 1


def test_x_b_a_weak_rule_hit_is_hint_only_and_the_item_is_shape_two_with_no_item_of_layer_rule(index):
    a1 = agents(index)
    block = block_of(index, ("агент", "product"))
    refusals, causes = [], {}
    d = decide(index, block, item("a", "product", "агент", A3Q, match="new"), refusals=refusals, causes=causes, text=A3Q)["a"]
    assert (d.decision, d.layer, d.cause, d.merge_refused, d.pairs) == ("unsure", "none", "form_weak", a1.object_id, [a1.object_id])
    assert refusals == [("a", a1.object_id)] and causes == {("a", a1.object_id): "form_weak"}
    c = matching.counts({"a": d}, [])
    assert (c["by_rule"], c["form_weak"], c["merges_unquoted"], c["merges_hint_only"]) == (0, 1, 1, 0)
    # the second look's "same" restores it
    d2 = decide(index, block, item("a", "product", "агент", A3Q, match="new"), text=A3Q, confirmed=frozenset({("a", a1.object_id)}))["a"]
    assert (d2.decision, d2.layer, d2.object_id, d2.cause) == ("enriched", "second_look", a1.object_id, "form_weak")


def test_x_c_the_first_of_a_kind_no_longer_merges_by_code_amendment_33(index):
    """AC-21 (x-c) inverted (amendment 33): no other object shares the word, but the store has never seen it in a fuller name of A1."""
    a1 = agents(index, a2=False)
    block = block_of(index, ("агент остатков", "product"))
    d = decide(index, block, item("a", "product", "агент остатков", A3Q, match=label_of(block, a1)), text=A3Q)["a"]
    assert (d.decision, d.layer, d.cause, d.merge_refused, d.pairs) == ("unsure", "none", "form_weak", a1.object_id, [a1.object_id])
    c = matching.counts({"a": d}, [])
    assert (c["form_weak"], c["merges_unquoted"]) == (1, 1)


def test_a4_a_form_of_four_words_in_the_quote_is_not_weak(index):
    agents(index)
    a2 = index.all("product")[1]
    q = "Агент для сверки счетов падает по ночам."
    block = block_of(index, ("агент для сверки счетов", "product"))
    d = decide(index, block, item("a", "product", "агент для сверки счетов", q, match=label_of(block, a2)), text=q)["a"]
    assert (d.decision, d.layer, d.object_id, d.cause) == ("enriched", "model", a2.object_id, None)


def p1_world(index, *, p0=None):
    add(index, "person", "Берик Нурланов", ["я"], owner=True)
    if p0:
        add(index, "person", p0)
    p1 = add(index, "person", "Ербол Сапаров", ["Ербол"])
    add(index, "task", "написать Ерболу про смету")
    return p1


P2Q = "Ербол прислал смету."


def test_p2_a_first_name_is_not_weak_when_only_a_task_of_another_branch_holds_the_word(index):
    p1 = p1_world(index)
    block = block_of(index, ("Ербол", "person"))
    d = decide(index, block, item("a", "person", "Ербол", P2Q, match=label_of(block, p1)), text=P2Q)["a"]
    assert (d.decision, d.layer, d.object_id, d.cause) == ("enriched", "model", p1.object_id, None)


def test_x_e_a_second_person_with_the_same_first_name_makes_the_pick_weak(index):
    p1 = p1_world(index, p0="Ербол Жумабаев")
    block = block_of(index, ("Ербол", "person"))
    d = decide(index, block, item("a", "person", "Ербол", P2Q, match=label_of(block, p1)), text=P2Q)["a"]
    assert (d.decision, d.cause, d.merge_refused, d.pairs) == ("unsure", "form_weak", p1.object_id, [p1.object_id])
    # x-f: the second look says same
    d = decide(index, block, item("a", "person", "Ербол", P2Q, match=label_of(block, p1)), text=P2Q,
               confirmed=frozenset({("a", p1.object_id)}))["a"]
    assert (d.decision, d.layer, d.object_id) == ("enriched", "second_look", p1.object_id)


def test_x_g_a_name_that_only_looks_like_the_first_name_does_not_make_it_weak(index):
    p1 = p1_world(index, p0="Ербулан Жумабаев")
    block = block_of(index, ("Ербол", "person"))
    d = decide(index, block, item("a", "person", "Ербол", P2Q, match=label_of(block, p1)), text=P2Q)["a"]
    assert (d.decision, d.layer, d.object_id, d.cause) == ("enriched", "model", p1.object_id, None)
    # the weak first draft used `stands`: it would have sent this one
    assert mergeguard.stands("Ербол", "Ербулан")


def test_marat_is_not_shared_with_maria_but_is_with_a_marat(index):
    add(index, "person", "Берик Нурланов", ["я"], owner=True)
    p = add(index, "person", "Марат Ким", ["Марат"])
    add(index, "person", "Мария Сон")
    q = "Марат прислал смету."
    block = block_of(index, ("Марат", "person"))
    d = decide(index, block, item("a", "person", "Марат", q, match=label_of(block, p)), text=q)["a"]
    assert (d.decision, d.layer, d.cause) == ("enriched", "model", None)
    add(index, "person", "Марат Омаров")
    block = block_of(index, ("Марат", "person"))
    d = decide(index, block, item("a", "person", "Марат", q, match=label_of(block, p)), text=q)["a"]
    assert (d.decision, d.cause) == ("unsure", "form_weak")


def test_a_pick_whose_evidence_also_holds_a_form_of_two_words_is_not_weak(index):
    add(index, "person", "Берик Нурланов", ["я"], owner=True)
    a1 = add(index, "product", "агент", ["Умный агент"])
    add(index, "product", "агент для сверки счетов")
    q = "Хочу показать умный агент вживую."
    block = block_of(index, ("агент остатков", "product"))
    d = decide(index, block, item("a", "product", "агент остатков", q, match=label_of(block, a1)), text=q)["a"]
    assert (d.decision, d.layer, d.object_id, d.cause) == ("enriched", "model", a1.object_id, None)


def test_the_owners_hit_admitted_by_the_owners_guard_is_not_withdrawn(index):
    owner = add(index, "person", "Берик", ["я"], owner=True)
    add(index, "person", "Берик Нурланов")
    block = block_of(index)
    d = decide(index, block, item("a", "person", "Берик", "q"), text="Берик")["a"]
    assert (d.decision, d.layer, d.object_id, d.cause) == ("enriched", "rule", owner.object_id, None)


def test_the_order_of_the_causes_hint_forms_and_ungrounded_names_come_before_form_weak(index):
    a1 = agents(index)
    # merge_unquoted: the quote names no form of the object and the name has no key of it
    block = block_of(index, ("агент остатков", "product"))
    d = decide(index, block, item("a", "product", "агент остатков", "Совсем другая фраза.", match=label_of(block, a1)), text="Совсем другая фраза.")["a"]
    assert d.cause == "merge_unquoted"
    # alias_hint: a hint form is the only evidence
    add(index, "person", "Ербол Сапаров")
    other = add(index, "person", "Динара Ким")
    seed_alias(index, other.object_id, "Ербол", "rh1")
    block = block_of(index, ("Ербол", "person"))
    d = decide(index, block, item("b", "person", "Ербол", "q", match=label_of(block, other)), text="Ербол")["b"]
    assert d.cause == "alias_hint"
    # name_ungrounded before form_weak: the name "агент" is not in the note, so grounding withdraws the hit first
    block = block_of(index, ("агент", "product"))
    d = decide(index, block, item("c", "product", "агент", "Другая фраза.", match="new"), text="Другая фраза.")["c"]
    assert (d.decision, d.cause, d.key_ungrounded) == ("unsure", "name_ungrounded", True)


def test_a_weak_pick_in_a_staged_run_and_a_hit_on_an_object_this_run_made_is_unchanged(index):
    a1 = agents(index)
    block = block_of(index, ("агент остатков", "product"))
    d = decide(index, block, item("a", "product", "агент остатков", A3Q, match=label_of(block, a1)), text=A3Q, compat=True)["a"]
    assert (d.decision, d.cause) == ("unsure", "form_weak")
    # an object this run made: a second item naming it by rule still enriches it (the overlay is not counted)
    out = decide(index, block, item("a", "product", "агент остатков", A3Q, match="new"), item("b", "product", "агент остатков", A3Q, match="new"),
                 text=A3Q)
    assert out["a"].decision == "new" and (out["b"].decision, out["b"].layer, out["b"].object_id) == ("enriched", "rule", out["a"].object_id)


# ---- the fill's and the backfill's policy ----------------------------------------------------------------------------------------


def fitem(ident, type_, name, quote="q", match="new"):
    return {**item(ident, type_, name, quote, match), "key": ident}


def test_the_fill_ends_a_weak_hit_unsure_with_possibly_same_as_and_no_second_look(index):
    a1 = agents(index)
    out = fillpolicy.decide([fitem("a", "product", "агент", A3Q)], mem_of(index), text=A3Q)
    d = out.decisions["a"]
    assert (d.decision, d.layer, d.cause, d.merge_refused, d.pairs) == ("unsure", "none", "form_weak", a1.object_id, [a1.object_id])
    assert (out.form_weak, out.merges_unquoted, out.merges_hint_only, out.unsure) == (1, 1, 0, 1)
    assert out.causes == {("a", a1.object_id): "form_weak"}


def test_the_fill_ends_unsure_with_a_pair_when_the_form_is_shared_by_no_object_but_anchored_in_none_amendment_33(index):
    """Inverted (amendment 33): the fill's rule hit on an unanchored one-word form is weak; with a fuller strong form it enriches by rule."""
    a1 = agents(index, a2=False)
    out = fillpolicy.decide([fitem("a", "product", "агент", A3Q)], mem_of(index), text=A3Q)
    d = out.decisions["a"]
    assert (d.decision, d.layer, d.cause, d.pairs, out.form_weak) == ("unsure", "none", "form_weak", [a1.object_id], 1)


def test_the_fill_does_not_count_the_objects_it_made_and_keeps_a_hit_on_them(index):
    add(index, "person", "Берик Нурланов", ["я"], owner=True)
    out = fillpolicy.decide([fitem("a", "product", "агент остатков", A3Q), fitem("b", "product", "агент остатков", A3Q)],
                            mem_of(index), text=A3Q)
    assert out.decisions["a"].decision == "new" and (out.decisions["b"].decision, out.decisions["b"].layer) == ("enriched", "rule")
    assert out.form_weak == 0


def test_a_backfills_pick_is_refused_as_form_weak_and_restored_by_a_confirmed_pair(index):
    a1 = agents(index)
    mem = mem_of(index)
    labels = {"K-0001": a1.object_id}
    out = fillpolicy.decide([fitem("a", "product", "агент остатков", A3Q, match="K-0001")], mem, labels=labels,
                            shown=frozenset(labels.values()), model=True, text=A3Q)
    d = out.decisions["a"]
    assert (d.decision, d.cause, d.merge_refused, d.pairs) == ("unsure", "form_weak", a1.object_id, [a1.object_id])
    assert out.refusals == [("a", a1.object_id)] and (out.form_weak, out.merges_unquoted, out.merges_hint_only) == (1, 1, 0)
    out = fillpolicy.decide([fitem("a", "product", "агент остатков", A3Q, match="K-0001")], mem_of(index), labels=labels,
                            shown=frozenset(labels.values()), model=True, text=A3Q, confirmed=frozenset({("a", a1.object_id)}))
    d = out.decisions["a"]
    assert (d.decision, d.layer, d.object_id, d.cause) == ("enriched", "second_look", a1.object_id, "form_weak")
    assert (out.form_weak, out.by_second_look) == (1, 1)


def test_the_fills_owner_hit_admitted_by_name_is_kept(index):
    owner = add(index, "person", "Берик", ["я"], owner=True)
    add(index, "person", "Берик Нурланов")
    from kos_graph.extraction.index import ObjectIndex as _I
    out = fillpolicy.decide([fitem("a", "person", "Берик", "q")], mem_of(index), owner=_I(index.store).owner(), text="Берик")
    d = out.decisions["a"]
    assert (d.decision, d.object_id, out.form_weak) == ("enriched", owner.object_id, 0)


# ---- the run: a single run and a staged run, end to end --------------------------------------------------------------------------

N1, N1Q = "Каждый участник собирает своего агента.", "Каждый участник собирает своего агента."
N2, N2Q = "Запустили агента для сверки счетов.", "Запустили агента для сверки счетов."
CID = ["sha256:" + c * 64 for c in "123"]


def run_notes(tmp_path, capsys, staged, third_name="агент остатков", third_match=None, skip_a2=False):
    env = Env(tmp_path, level=4)
    with env.store.tx():
        ObjectIndex(env.store).add_object("person", "Берик Нурланов", ["я"], run=None, owner=True)
    reader = StubReader()
    log.setup("00000000-0000-7000-8000-000000000001", 4, "test")
    steps = [("n1", N1, [obj("a", "product", "агент", N1Q)]), ("n2", N2, [obj("a", "product", "агент для сверки счетов", N2Q)])]
    if skip_a2:
        steps = steps[:1]
    outcomes = []
    for n, (seed, text, objs) in enumerate(steps):
        raw = make_note(reader, seed, text, doc_type="note")
        if staged:
            p, out = staged_note(env, reader, raw, CID[n], {"roots": roots(*objs), "links": links()})
            hand_off(env, p, out)
        else:
            p = params(env.store, model_mod.InjectedSource([answer(*objs)]), reader)
            out = run_mod.process_note(p, content_id=CID[n], note=raw, epoch=1, file=f"F{n}", modified_at="2026-11-03T12:00:00.000Z")
            run_mod.complete_handoff(p, out, env.enter([out.batch], run=out.run))
        outcomes.append(out)
    capsys.readouterr()
    raw = make_note(reader, "n3", A3Q + " Агент ждёт ответа.", doc_type="note")     # the word "агент" is whole in the note, so the candidate block offers A1
    name = third_name
    match = third_match or "K-0001"
    objs = [obj("a", "product", name, A3Q, match=match)]
    if staged:
        p, out = staged_note(env, reader, raw, CID[2], {"roots": roots(*objs), "links": links()})
        hand_off(env, p, out)
    else:
        p = params(env.store, model_mod.InjectedSource([answer(*objs)]), reader)
        out = run_mod.process_note(p, content_id=CID[2], note=raw, epoch=1, file="F3", modified_at="2026-11-04T12:00:00.000Z")
        run_mod.complete_handoff(p, out, env.enter([out.batch], run=out.run))
    return outcomes, out, capsys.readouterr().err


@pytest.mark.parametrize("staged", [False, True])
def test_x_a3_end_to_end_the_pick_goes_to_the_second_look_as_form_weak(tmp_path, capsys, staged):
    firsts, out, err = run_notes(tmp_path, capsys, staged)
    a1 = firsts[0].draft["items"][0]
    it = next(i for i in out.draft["items"] if i["kind"] == "object")
    assert it["decision"] == "unsure" and it["merge_refused"] == {"object_id": a1["object_id"], "reason": "form_weak"}
    assert it["second_look"]["cause"] == "form_weak" and it["second_look"]["outcome"] == "refused" and it["second_look"]["reason"] == "no_answer"
    assert [p for p in it["pairs"]] == [a1["object_id"]]
    c = out.counts
    assert (c["form_weak"], c["merges_unquoted"], c["key_ungrounded"], c["merges_hint_only"]) == (1, 1, 0, 0)
    ask = err.split("SECOND_LOOK_ASKED")[1].split("\n")[0]
    assert "pairs=1" in ask and "weak_pairs=1" in ask and "hint_pairs=0" in ask
    assert "form_weak=1" in err.split("MATCHES_DECIDED")[1].split("\n")[0] and "form_weak=1" in err.split("NOTE_RUN_FINISHED")[1].split("\n")[0]
    assert out.draft["extractor_version"] == (("3.11" if staged else "2.11"))
    for text in ("агент остатков", "агента", "Под агента", "агент для сверки"):
        assert text not in err


@pytest.mark.parametrize("staged", [False, True])
def test_x_b_end_to_end_a_weak_rule_hit_is_asked_and_the_item_is_not_by_rule(tmp_path, capsys, staged):
    firsts, out, err = run_notes(tmp_path, capsys, staged, third_name="агент", third_match="new")
    a1 = firsts[0].draft["items"][0]
    it = next(i for i in out.draft["items"] if i["kind"] == "object")
    assert it["decision"] == "unsure" and it["layer"] != "rule" and it["merge_refused"] == {"object_id": a1["object_id"], "reason": "form_weak"}
    c = out.counts
    assert (c["form_weak"], c["merges_unquoted"], c["merges_hint_only"]) == (1, 1, 0)
    assert "by_rule=0" in err.split("MATCHES_DECIDED")[1].split("\n")[0]


@pytest.mark.parametrize("staged", [False, True])
def test_x_c_end_to_end_the_first_of_a_kind_goes_to_the_second_look_amendment_33(tmp_path, capsys, staged):
    """AC-25 (ii-a), inverted from AC-21 (x-c): A3's pick of A1's Product, held in no fuller name, is asked."""
    firsts, out, err = run_notes(tmp_path, capsys, staged, skip_a2=True)
    a1 = firsts[0].draft["items"][0]
    it = next(i for i in out.draft["items"] if i["kind"] == "object")
    assert it["decision"] == "unsure" and it["merge_refused"] == {"object_id": a1["object_id"], "reason": "form_weak"}
    assert it["second_look"]["cause"] == "form_weak" and it["second_look"]["reason"] == "no_answer" and it["pairs"] == [a1["object_id"]]
    assert (out.counts["form_weak"], out.counts["merges_unquoted"]) == (1, 1)
    assert "pairs=1" in err.split("SECOND_LOOK_ASKED")[1].split("\n")[0] and "weak_pairs=1" in err.split("SECOND_LOOK_ASKED")[1].split("\n")[0]

