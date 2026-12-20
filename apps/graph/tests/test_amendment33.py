"""SPEC-069 amendment 33 (AC-25 (ii) and the automated tests): a lone word names no one until the store has seen it in a fuller name.
`mergeguard.anchored`, condition (3) of the weak test in `matching.decide` and `fillpolicy.decide`, the note's own objects (reading B-1),
hint rows that never anchor, the versions, and the injected cases (ii-a) to (ii-h) end to end in a single run. Invented text only."""

import json

import pytest

from kos_graph import log
from kos_graph.extraction import EXTRACTOR_VERSION, STAGED_EXTRACTOR_VERSION, matching, mergeguard, prompt as prompt_mod, secondlook
from kos_graph.extraction.index import ObjectIndex
from kos_graph.inbox import fillpolicy
from kos_graph.inbox.memindex import MemIndex
from kos_graph.store import Store

from extraction_support import obj, registry_base
from test_amendment29_rev2 import A3Q, add, block_of, decide, fitem, item, label_of, mem_of
from test_hint_forms import seed_alias
from test_second_look import Stand, by_id, events, pairs_answer, same

# ---- the pure function ------------------------------------------------------------------------------------------------------------


def test_anchored():
    assert mergeguard.anchored("ильяс", ["Ильяс Галиев"]) is True
    assert mergeguard.anchored("Ильяс", ["Ильяс Галиев"]) is True
    assert mergeguard.anchored("домашка", ["домашка"]) is False
    assert mergeguard.anchored("домашка", ["сбор домашек"]) is False            # `shares_word` cuts no letter
    assert mergeguard.anchored("лейла", ["Лейла Хасанова"]) is True
    assert mergeguard.anchored("лейле", ["Лейла Хасанова"]) is False
    assert mergeguard.anchored("Qadam", ["Раунд Qadam AI"]) is True
    assert mergeguard.anchored("агент", ["агента остатков"]) is True              # a longer form of the same word
    assert mergeguard.anchored("раунд сделки", ["Раунд Qadam AI"]) is False       # a form of two words is never anchored
    assert mergeguard.anchored("", ["Раунд Qadam AI"]) is False
    assert mergeguard.anchored("агент", []) is False
    assert mergeguard.anchored("агент", ["агент", "агенты"]) is False             # one-word forms anchor nothing
    assert mergeguard.anchored("агент", ["агента остатков"], ending=0) is False   # `ending=0` needs equal words
    assert mergeguard.anchored("агент", ["агент остатков"], ending=0) is True


def test_the_versions_rise():
    assert (EXTRACTOR_VERSION, STAGED_EXTRACTOR_VERSION) == (("2.12", "3.12"))
    assert prompt_mod.stage_digest("second_look").startswith("18d728285bdd5d8f")
    assert secondlook.VERSION_FLOOR == {2: (2, 5), 3: (3, 5)}


# ---- the run row that makes an object a note's own ----------------------------------------------------------------------------------


def make_run(index, run, content_id):
    with index.store.tx():
        index.conn.execute("INSERT INTO run_runs (run, run_id, trigger, source_content_id, extractor_version, prompt_digest, registry_version, "
                           "model, started_at) VALUES (?,?,?,?,?,?,?,?,?)",
                           (run, "id-" + run, "test", content_id, "2.9", "-", "0.1", "none", "2026-12-04T10:00:00Z"))


def own(index, type_key, name, aliases, content_id, run="r-own"):
    make_run(index, run, content_id)
    return index.add_object(type_key, name, aliases, run=run)


def other_content(index, type_key, name, aliases, content_id, run="r-other"):
    return own(index, type_key, name, aliases, content_id, run)


CONTENT_A, CONTENT_B = "sha256:" + "a" * 64, "sha256:" + "b" * 64


@pytest.fixture
def index(tmp_path):
    s = Store.open(tmp_path / "d")
    yield ObjectIndex(s)
    s.close()


# ---- the weak test in matching.decide -----------------------------------------------------------------------------------------------


def world(index):
    add(index, "person", "Берик Нурланов", ["я"], owner=True)


def test_made_by_content_reads_the_run_that_made_the_object(index):
    world(index)
    a = own(index, "product", "агент", [], CONTENT_A)
    b = add(index, "product", "помощник")                       # run `r0` has no run row
    assert index.made_by_content(a.object_id) == CONTENT_A and index.made_by_content(b.object_id) is None
    assert index.made_by_content("nobody") is None


def test_a_pick_of_a_one_word_form_with_no_fuller_form_is_weak_and_a_fuller_strong_form_makes_it_not(index):
    world(index)
    a1 = add(index, "product", "агент")
    block = block_of(index, ("агент остатков", "product"))
    d = decide(index, block, item("a", "product", "агент остатков", A3Q, match=label_of(block, a1)), text=A3Q)["a"]
    assert (d.decision, d.cause, d.merge_refused, d.pairs) == ("unsure", "form_weak", a1.object_id, [a1.object_id])
    c = matching.counts({"a": d}, [])
    assert (c["form_weak"], c["merges_unquoted"]) == (1, 1)


def test_a_fuller_strong_form_on_its_object_makes_the_same_pick_a_code_merge(index):
    world(index)
    a1 = add(index, "product", "агент остатков", ["агент"])
    block = block_of(index, ("агент остатков", "product"))
    d = decide(index, block, item("a", "product", "агент остатков", A3Q, match=label_of(block, a1)), text=A3Q)["a"]
    assert (d.decision, d.layer, d.object_id, d.cause) == ("enriched", "model", a1.object_id, None)


def test_a_fuller_form_that_is_only_a_hint_row_does_not_anchor(index):
    world(index)
    a1 = add(index, "product", "агент")
    seed_alias(index, a1.object_id, "агент остатков", "rh1")
    assert index.get(a1.object_id).hints == ["агент остатков"] and index.get(a1.object_id).strong_forms() == ["агент"]
    block = block_of(index, ("агент остатков", "product"))
    d = decide(index, block, item("a", "product", "агент остатков", A3Q, match=label_of(block, a1)), text=A3Q)["a"]
    assert (d.decision, d.cause) == ("unsure", "form_weak")


def test_a_weak_rule_hit_on_an_unanchored_one_word_form_is_shape_two_and_an_anchored_one_is_not(index):
    world(index)
    a1 = add(index, "product", "агент")
    block = block_of(index, ("агент", "product"))
    refusals, causes = [], {}
    d = decide(index, block, item("a", "product", "агент", A3Q), refusals=refusals, causes=causes, text=A3Q)["a"]
    assert (d.decision, d.layer, d.cause, d.pairs) == ("unsure", "none", "form_weak", [a1.object_id])
    assert refusals == [("a", a1.object_id)] and matching.counts({"a": d}, [])["by_rule"] == 0
    anchored = add(index, "product", "агент для склада", ["Склад агент"])
    d = decide(index, block_of(index, ("склад агент", "product")), item("b", "product", "Склад агент", "q"), text="Склад агент")["b"]
    assert d.object_id == anchored.object_id and d.decision == "enriched"


def test_the_owner_admitted_by_name_and_m_rec_are_not_judged(index):
    owner = add(index, "person", "Берик", ["я"], owner=True)
    block = block_of(index)
    d = decide(index, block, item("a", "person", "Берик", "q"), text="Берик")["a"]
    assert (d.decision, d.object_id, d.cause) == ("enriched", owner.object_id, None)
    d = matching.decide([item("m", "meeting", "Созвон", match="M-REC")], block, index, has_meeting=True, registry=registry_base())["m"]
    assert d.decision == "recorded_meeting"


def test_the_notes_own_one_word_object_is_not_weak_by_condition_three_but_condition_two_still_applies(index):
    world(index)
    mine = own(index, "product", "агент", [], CONTENT_A)
    block = block_of(index, ("агент остатков", "product"))
    pick = item("a", "product", "агент остатков", A3Q, match=label_of(block, mine))
    d = matching.decide([pick], block, index, has_meeting=False, registry=registry_base(), text=A3Q, content_id=CONTENT_A)["a"]
    assert (d.decision, d.layer, d.object_id, d.cause) == ("enriched", "model", mine.object_id, None)
    # the same pick from another content is judged
    d = matching.decide([pick], block, index, has_meeting=False, registry=registry_base(), text=A3Q, content_id=CONTENT_B)["a"]
    assert (d.decision, d.cause) == ("unsure", "form_weak")
    # and with no content given, as before
    d = matching.decide([pick], block, index, has_meeting=False, registry=registry_base(), text=A3Q)["a"]
    assert (d.decision, d.cause) == ("unsure", "form_weak")
    # a rule hit on the own object stays by rule
    hit = matching.decide([item("b", "product", "агент", "q")], block_of(index, ("агент", "product")), index, has_meeting=False,
                          registry=registry_base(), text="агент", content_id=CONTENT_A)["b"]
    assert (hit.decision, hit.layer, hit.object_id) == ("enriched", "rule", mine.object_id)
    # condition (2), sharing, still applies to the own object
    add(index, "product", "агент для сверки счетов")
    d = matching.decide([pick], block_of(index, ("агент остатков", "product")), index, has_meeting=False, registry=registry_base(),
                        text=A3Q, content_id=CONTENT_A)["a"]
    assert (d.decision, d.cause) == ("unsure", "form_weak")


def test_an_object_this_content_only_enriched_is_not_its_own(index):
    world(index)
    made = own(index, "product", "агент", [], CONTENT_B)          # made by another content; CONTENT_A only enriched it before
    block = block_of(index, ("агент остатков", "product"))
    pick = item("a", "product", "агент остатков", A3Q, match=label_of(block, made))
    d = matching.decide([pick], block, index, has_meeting=False, registry=registry_base(), text=A3Q, content_id=CONTENT_A)["a"]
    assert (d.decision, d.cause) == ("unsure", "form_weak")


def test_an_index_with_no_shares_runs_no_weak_test(index):
    world(index)
    a1 = add(index, "product", "агент")

    class Bare:
        def __getattr__(self, name):
            if name in ("shares", "made_by_content"):
                raise AttributeError(name)
            return getattr(index, name)

    block = block_of(index, ("агент остатков", "product"))
    d = matching.decide([item("a", "product", "агент остатков", A3Q, match=label_of(block, a1))], block, Bare(), has_meeting=False,
                        registry=registry_base(), text=A3Q)["a"]
    assert (d.decision, d.layer) == ("enriched", "model")


# ---- the same in fillpolicy.decide ----------------------------------------------------------------------------------------------------


def test_the_fill_ends_an_unanchored_pick_and_hit_unsure_with_a_pair_and_a_fuller_form_does_not(index):
    world(index)
    a1 = add(index, "product", "агент")
    mem = mem_of(index)
    labels = {"K-0001": a1.object_id}
    out = fillpolicy.decide([fitem("a", "product", "агент остатков", A3Q, match="K-0001")], mem, labels=labels,
                            shown=frozenset(labels.values()), model=True, text=A3Q)
    d = out.decisions["a"]
    assert (d.decision, d.cause, d.merge_refused, d.pairs) == ("unsure", "form_weak", a1.object_id, [a1.object_id])
    assert out.refusals == [("a", a1.object_id)] and (out.form_weak, out.merges_unquoted) == (1, 1)
    out = fillpolicy.decide([fitem("a", "product", "агент", A3Q)], mem_of(index), text=A3Q)
    assert (out.decisions["a"].decision, out.decisions["a"].cause, out.form_weak) == ("unsure", "form_weak", 1)
    fuller = add(index, "product", "помощник склада", ["Склад помощник"])
    out = fillpolicy.decide([fitem("b", "product", "Склад помощник", "q")], mem_of(index), text="Склад помощник")
    assert (out.decisions["b"].decision, out.decisions["b"].layer, out.decisions["b"].object_id, out.form_weak) == (
        "enriched", "rule", fuller.object_id, 0)
    full = add(index, "product", "агент остатков", ["Остатки"])
    block_labels = {"K-0001": full.object_id}
    out = fillpolicy.decide([fitem("c", "product", "агент остатков", A3Q, match="K-0001")], mem_of(index), labels=block_labels,
                            shown=frozenset(block_labels.values()), model=True, text=A3Q)
    assert (out.decisions["c"].decision, out.decisions["c"].layer, out.form_weak) == ("enriched", "model", 0)


def test_the_fill_with_a_fuller_form_only_as_a_hint_row_is_weak_again(index):
    world(index)
    a1 = add(index, "product", "агент")
    seed_alias(index, a1.object_id, "агент остатков", "rh1")
    mem = mem_of(index)
    assert mem.strong_forms(a1.object_id) == ["агент"]
    labels = {"K-0001": a1.object_id}
    out = fillpolicy.decide([fitem("a", "product", "агент остатков", A3Q, match="K-0001")], mem, labels=labels,
                            shown=frozenset(labels.values()), model=True, text=A3Q)
    assert (out.decisions["a"].decision, out.decisions["a"].cause) == ("unsure", "form_weak")


def test_the_fill_and_a_backfill_pick_of_the_notes_own_object_is_not_weak_by_condition_three(index):
    world(index)
    mine = own(index, "product", "агент", [], CONTENT_A)
    mem = mem_of(index)
    assert mem.objs[mine.object_id]["content"] == CONTENT_A
    labels = {"K-0001": mine.object_id}
    pick = lambda: [fitem("a", "product", "агент остатков", A3Q, match="K-0001")]       # noqa: E731
    kw = dict(labels=labels, shown=frozenset(labels.values()), model=True, text=A3Q)
    out = fillpolicy.decide(pick(), mem, content_id=CONTENT_A, **kw)
    assert (out.decisions["a"].decision, out.decisions["a"].layer, out.form_weak) == ("enriched", "model", 0)
    out = fillpolicy.decide([fitem("h", "product", "агент", "q")], mem_of(index), text="агент", content_id=CONTENT_A)
    assert (out.decisions["h"].decision, out.decisions["h"].layer) == ("enriched", "rule")
    out = fillpolicy.decide(pick(), mem_of(index), content_id=CONTENT_B, **kw)            # a content that only enriched it
    assert (out.decisions["a"].decision, out.decisions["a"].cause) == ("unsure", "form_weak")
    add(index, "product", "агент для сверки счетов")                                       # condition (2) still applies
    out = fillpolicy.decide(pick(), mem_of(index), content_id=CONTENT_A, **kw)
    assert (out.decisions["a"].decision, out.decisions["a"].cause) == ("unsure", "form_weak")


# ---- AC-25 (ii): the injected cases, end to end in a single run ------------------------------------------------------------------------

A1_TEXT = "Каждый участник собирает своего агента."
A1_BODY = A1_TEXT + " Агент готов."          # the word "агент" is whole in the note, so the candidate block offers a known object holding it
A3_TEXT = A3Q + " Агент ждёт ответа."
P2_TEXT, P1_TEXT, P0_TEXT = "Ербол прислал смету.", "Ербол Сапаров прислал отчёт.", "Ербол Жумабаев ведёт склад."


@pytest.fixture
def stand(tmp_path):
    return Stand(tmp_path)


def a1(stand, **more):
    return stand.run(1, A1_BODY, [obj("a", "product", "агент", A1_TEXT)], **more)


def one_item(out):
    return next(i for i in out.draft["items"] if i["kind"] == "object")


def assert_weak_pair(out, known, err):
    it = one_item(out)
    assert it["decision"] == "unsure" and it["merge_refused"] == {"object_id": known.object_id, "reason": "form_weak"}
    assert it["second_look"]["cause"] == "form_weak" and it["second_look"]["outcome"] == "refused" and it["second_look"]["reason"] == "no_answer"
    assert it["pairs"] == [known.object_id]
    assert "pairs=1" in events(err, "SECOND_LOOK_ASKED")[0] and "weak_pairs=1" in events(err, "SECOND_LOOK_ASKED")[0]


def test_ii_a_the_first_of_a_kind_goes_to_the_second_look(stand, capsys):
    a1(stand)
    known = stand.objects("product")[0]
    capsys.readouterr()
    out = stand.run(2, A3_TEXT, [obj("a", "product", "агент остатков", A3Q, match="K-0001")])
    err = capsys.readouterr().err
    assert_weak_pair(out, known, err)
    assert out.counts["form_weak"] == 1 and out.counts["merges_unquoted"] == 1
    assert "form_weak=1" in events(err, "MATCHES_DECIDED")[0] and "merges_unquoted=1" in events(err, "MATCHES_DECIDED")[0]
    assert len(stand.objects("product")) == 2 and out.draft["extractor_version"] == "2.12"
    for text in ("агент остатков", "агента", "Под агента"):
        assert text not in err


def test_ii_b_the_bare_word_whose_name_equals_the_form_is_asked(stand, capsys):
    a1(stand)
    known = stand.objects("product")[0]
    capsys.readouterr()
    out = stand.run(2, A3_TEXT, [obj("a", "product", "агент", A3Q, match="K-0001")])
    assert_weak_pair(out, known, capsys.readouterr().err)
    assert out.counts["form_weak"] == 1 and out.counts["merges_unquoted"] == 1


def test_ii_c_a_rule_hit_is_shape_two(stand, capsys):
    a1(stand)
    known = stand.objects("product")[0]
    capsys.readouterr()
    out = stand.run(2, A3_TEXT, [obj("a", "product", "агент", A3Q, match="new")])
    err = capsys.readouterr().err
    assert_weak_pair(out, known, err)
    assert one_item(out)["layer"] != "rule" and out.counts["form_weak"] == 1
    assert "by_rule=0" in events(err, "MATCHES_DECIDED")[0]


def p2(stand, **more):
    return stand.run(3, P2_TEXT, [obj("p", "person", "Ербол", P2_TEXT)], **more)


def p1(stand, **more):
    return stand.run(4, P1_TEXT, [obj("p", "person", "Ербол Сапаров", P1_TEXT, match="K-0001", aliases=["Ербол"])], **more)


def test_ii_d_a_person_known_by_a_first_name_is_asked(stand, capsys):
    p2(stand)
    known = stand.objects("person")[-1]
    capsys.readouterr()
    out = p1(stand)
    assert_weak_pair(out, known, capsys.readouterr().err)
    assert [p.name for p in stand.objects("person")] == ["Берик Нурланов", "Ербол", "Ербол Сапаров"]


def test_ii_e_a_second_look_same_requires_evidence_for_the_full_name_on_both_sides(stand, capsys):
    p2(stand)
    known = stand.objects("person")[-1]
    capsys.readouterr()
    out = p1(stand, second=pairs_answer(same(1, P1_TEXT)))
    it = one_item(out)
    assert (it["decision"], it["layer"], it["pairs"]) == ("unsure", "none", [known.object_id])
    assert it["second_look"]["reason"] == "identity_uncertain" and it["second_look"]["same"]
    assert len(stand.objects("person")) == 3
    person = ObjectIndex(stand.env.store).get(known.object_id)
    assert person.name == "Ербол" and person.aliases == person.hints == []
    assert person.strong_forms() == ["Ербол"]
    capsys.readouterr()
    out = stand.run(5, P0_TEXT, [obj("p", "person", "Ербол", P0_TEXT, match="K-0001")])
    assert_weak_pair(out, person, capsys.readouterr().err)
    assert one_item(out)["second_look"]["cause"] == "form_weak"


def test_ii_f_a_given_name_alias_alone_cannot_join_two_contents(stand, capsys):
    p1_new = stand.run(4, P1_TEXT, [obj("p", "person", "Ербол Сапаров", P1_TEXT, aliases=["Ербол"])])
    assert one_item(p1_new)["decision"] == "new"
    capsys.readouterr()
    out = stand.run(3, P2_TEXT, [obj("p", "person", "Ербол", P2_TEXT, match="K-0001")])
    err = capsys.readouterr().err
    it = one_item(out)
    assert (it["decision"], it["layer"]) == ("unsure", "none") and out.counts["form_weak"] == 1
    assert_weak_pair(out, stand.objects("person")[1], err)
    assert len(stand.objects("person")) == 3



def test_ii_g_a_rerun_of_the_note_keeps_its_own_one_word_object(stand, capsys):
    first = a1(stand)
    made = one_item(first)["object_id"]
    capsys.readouterr()
    out = stand.run(1, A1_BODY, [obj("a", "product", "агент", A1_TEXT, match="K-0001")], again=True)
    err = capsys.readouterr().err
    it = one_item(out)
    assert (it["decision"], it["layer"], it["object_id"]) == ("enriched", "model", made)
    assert out.counts["form_weak"] == 0 and "SECOND_LOOK_ASKED" not in err and len(stand.objects("product")) == 1


def test_ii_h_the_limit_a_descriptive_name_anchors_its_common_word(stand, capsys):
    first = stand.run(2, A3_TEXT, [obj("a", "product", "агент остатков", A3Q, aliases=["агент"])])
    made = one_item(first)["object_id"]
    capsys.readouterr()
    out = stand.run(1, A1_BODY, [obj("a", "product", "агент", A1_TEXT, match="K-0001")])
    err = capsys.readouterr().err
    it = one_item(out)
    assert (it["decision"], it["layer"], it["object_id"]) == ("enriched", "model", made)
    assert out.counts["form_weak"] == 0 and "SECOND_LOOK_ASKED" not in err
