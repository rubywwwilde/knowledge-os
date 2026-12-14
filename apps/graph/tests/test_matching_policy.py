"""Candidates under labels and the matching policy after the call (SPEC-069, steps 7 and 11; AC-3, AC-8)."""

import pytest

from kos_graph import store as store_mod
from kos_graph.extraction import matching, schema
from kos_graph.extraction.index import ObjectIndex
from kos_graph.extraction.normalize import normalise
from kos_graph.store import Store

from extraction_support import obj, registry_base


@pytest.fixture
def index(tmp_path, monkeypatch):
    s = Store.open(tmp_path / "d")
    yield ObjectIndex(s)
    s.close()


def add(index, type_key, name, aliases=(), **more):
    return index.add_object(type_key, name, aliases, run="r0", **more)


def item(ident, type_, name, match="new", **more):
    return {**obj(ident, type_, name, "q", match=match), "quote_found": True, **more}


def block_of(index, mentions=(), text="", day=None):
    return matching.build_candidates(index, list(mentions), normalise(text), day)


# ---- candidates

def test_the_owner_is_always_present_and_no_lake_id_is_shown(index):
    owner = add(index, "person", "Берик Нурланов", ["я"], owner=True)
    index.set_lake_id(owner.object_id, "LAKE-ID-1")
    block = block_of(index)
    assert block.labels == {"K-0000": owner.object_id}
    assert "K-0000 | person | Берик Нурланов | aliases: я" in block.text and "LAKE-ID" not in block.text


def test_each_mention_gets_at_most_five_and_all_at_most_sixty_under_labels(index):
    add(index, "person", "Берик Нурланов", owner=True)
    for n in range(12):
        add(index, "person", f"Нурланов Номер{chr(97 + n)}")      # twelve people sharing a word
    block = block_of(index, [("Нурланов", "person")])
    assert block.count == 1 + 5 and sorted(block.labels)[:3] == ["K-0000", "K-0001", "K-0002"]
    for n in range(80):
        add(index, "organization", f"Орг{n} Компания")
    mentions = [(f"Орг{n} Компания", "organization") for n in range(80)]
    big = block_of(index, mentions)
    assert big.count == 60 and "K-0000" in big.labels


def test_the_header_person_the_index_holds_by_an_equal_latin_key_is_a_candidate(index):
    known = add(index, "person", "Камила Нурланова")
    block = block_of(index, [("Kamila Nurlanova", "person")])
    assert known.object_id in block.labels.values() and block.rule_hits == 1


def test_a_known_object_named_in_the_text_is_a_candidate_and_a_known_meeting_of_the_same_day_too(index):
    known = add(index, "person", "Асем")
    meeting = add(index, "meeting", "Созвон", ref="meeting:sha256:00", meeting_date="2026-11-03")
    add(index, "meeting", "Другой созвон", ref="meeting:sha256:01", meeting_date="2026-11-04")
    block = block_of(index, text="Сегодня Асем показала план.", day="2026-11-03")
    assert set(block.labels.values()) == {known.object_id, meeting.object_id}
    assert block_of(index, text="", day=None).count == 0


# ---- the policy

def test_the_latin_spelling_of_a_known_person_enriches_by_the_rule(index):
    known = add(index, "person", "Камила Нурланова")
    block = block_of(index)
    d = matching.decide([item("a", "person", "Kamila Nurlanova")], block, index, has_meeting=False)["a"]
    assert (d.decision, d.layer, d.object_id) == ("enriched", "rule", known.object_id)


def test_a_model_pick_with_no_rule_hit_enriches_by_the_model(index):
    known = add(index, "person", "Камила Нурланова")
    block = block_of(index, [("Kamila Nurlanova", "person")])
    label = next(k for k, v in block.labels.items() if v == known.object_id)
    d = matching.decide([item("a", "person", "Kamila", match=label, quote="Камила Нурланова прислала файл")], block, index,
                        has_meeting=False)["a"]                                  # amendment 28: the quote names the picked person
    assert (d.decision, d.layer, d.object_id) == ("enriched", "model", known.object_id)


def test_two_rule_hits_make_a_new_object_with_a_pair_to_each(index):
    one = add(index, "person", "Камила Нурланова", ["Камила"])
    two = add(index, "person", "Камила Тулеева", ["Камила"])
    d = matching.decide([item("a", "person", "Камила")], block_of(index), index, has_meeting=False)["a"]
    assert d.decision == "unsure" and set(d.pairs) == {one.object_id, two.object_id} and d.object_id not in d.pairs


def test_a_model_pick_against_the_rule_makes_a_new_object_paired_with_both(index):
    picked = add(index, "person", "Асем Тулеева")
    ruled = add(index, "person", "Камила Нурланова")
    block = block_of(index, [("Асем Тулеева", "person")])
    label = next(k for k, v in block.labels.items() if v == picked.object_id)
    d = matching.decide([item("a", "person", "Камила Нурланова", match=label)], block, index, has_meeting=False)["a"]
    assert d.decision == "unsure" and set(d.pairs) == {picked.object_id, ruled.object_id}


def test_a_mention_with_only_near_candidates_and_new_makes_a_new_object_with_no_pair(index):
    add(index, "person", "Камила Нурланова")
    d = matching.decide([item("a", "person", "Нурланова Асем")], block_of(index, [("Нурланова Асем", "person")]), index,
                        has_meeting=False)["a"]
    assert (d.decision, d.pairs) == ("new", [])


def test_a_new_organization_is_new_and_the_second_item_for_it_in_one_answer_finds_the_first(index):
    out = matching.decide([item("a", "organization", "Нур-Софт"), item("b", "organization", "Nur Soft")], block_of(index), index,
                          has_meeting=False)
    assert out["a"].decision == "new"
    assert (out["b"].decision, out["b"].layer, out["b"].object_id) == ("enriched", "rule", out["a"].object_id)


def test_reserved_types_the_recorded_meeting_and_unfound_quotes_are_not_matched(index):
    add(index, "person", "Берик", owner=True)
    items = [item("c", "content", "sha256:x"), item("m", "meeting", "Созвон", match="M-REC"),
             item("n", "person", "Тимур", quote_found=False)]
    items[2]["quote_found"] = False
    out = matching.decide(items, block_of(index), index, has_meeting=True)
    assert [out[i].decision for i in ("c", "m", "n")] == ["reserved_type", "recorded_meeting", "quote_not_found"]
    assert matching.counts(out, items)["reserved"] == 1


def test_the_owner_label_enriches_the_owner(index):
    owner = add(index, "person", "Берик Нурланов", ["я"], owner=True)
    block = block_of(index)
    d = matching.decide([item("a", "person", "я", match="K-0000")], block, index, has_meeting=False)["a"]
    assert (d.decision, d.layer, d.object_id) == ("enriched", "model", owner.object_id)


def test_counts():
    d = {"a": matching.Decision("a", "enriched", "rule"), "b": matching.Decision("b", "enriched", "model"),
         "c": matching.Decision("c", "new"), "d": matching.Decision("d", "unsure")}
    items = [{"kind": "type_proposal", "id": "p"}]
    assert matching.counts(d, items) == {"by_rule": 1, "by_model": 1, "new": 1, "unsure": 1, "reserved": 0, "proposals": 1,
                                                     "by_stem": 0, "aliases_kept": 0, "by_placeholder": 0, "owner_guard": 0,
                                     "owner_aliases_dropped": 0, "aliases_script_refused": 0, "merges_unquoted": 0, "merges_hint_only": 0, "form_weak": 0,
                                                         "by_second_look": 0, "repeats": 0, "key_ungrounded": 0,
                                                         "by_given_name": 0, "given_name_refused": 0, "retyped": 0, "spelling_variants": 0}


def test_a_pick_of_another_type_is_unsure_but_a_work_and_a_task_are_compatible(index):
    owner = add(index, "person", "Берик", owner=True)
    work = add(index, "work", "Запуск проекта", ["Запуск"])      # amendment 33: the one-word form is anchored in a fuller strong name
    block = block_of(index, [("Запуск", "work")])
    label = next(k for k, v in block.labels.items() if v == work.object_id)
    reg = registry_base()
    bad = matching.decide([item("a", "task", "Выслать", match="K-0000")], block, index, has_meeting=False, registry=reg)["a"]
    assert bad.decision == "unsure" and bad.pairs == [owner.object_id]
    ok = matching.decide([item("a", "task", "Запуск", match=label)], block, index, has_meeting=False, registry=reg)["a"]
    assert (ok.decision, ok.object_id) == ("enriched", work.object_id)        # an ancestor of the item's type


def test_the_recorded_meeting_label_is_for_a_meeting_item_only(index):
    add(index, "person", "Берик", owner=True)
    reg = registry_base()
    fine = matching.decide([item("m", "meeting", "Созвон", match="M-REC")], block_of(index), index, has_meeting=True, registry=reg)
    assert fine["m"].decision == "recorded_meeting"
    odd = matching.decide([item("t", "task", "Задача", match="M-REC")], block_of(index), index, has_meeting=True, registry=reg)["t"]
    assert odd.decision == "unsure" and odd.pairs == ["M-REC"]


# ---- the overflow order (the spec: rule hits, the owner, the same-day meeting, score, creation order)

def test_an_overflowing_block_keeps_the_owner_cuts_the_meeting_and_the_last_rule_hits(index):
    owner = add(index, "person", "Берик", owner=True)
    names = [f"Персона{n}" for n in range(65)]
    people = [add(index, "person", n) for n in names]
    meeting = add(index, "meeting", "Созвон", ref="meeting:sha256:00", meeting_date="2026-11-03")
    block = block_of(index, [(n, "person") for n in names], day="2026-11-03")
    held = set(block.labels.values())
    assert block.count == 60 and block.labels["K-0000"] == owner.object_id and meeting.object_id not in held
    assert held - {owner.object_id} == {p.object_id for p in people[:59]}          # creation order among the rule hits


def test_the_meeting_comes_before_candidates_by_score_when_the_rule_hits_leave_room(index):
    owner = add(index, "person", "Берик", owner=True)
    names = [f"Персона{n}" for n in range(58)]
    for n in names:
        add(index, "person", n)
    meeting = add(index, "meeting", "Созвон", ref="meeting:sha256:00", meeting_date="2026-11-03")
    near = add(index, "person", "Персона0 Другой")           # a near candidate (shares a word): scored below the rule hits
    block = block_of(index, [(n, "person") for n in names], day="2026-11-03")
    held = set(block.labels.values())
    assert block.count == 60 and owner.object_id in held and meeting.object_id in held and near.object_id not in held
