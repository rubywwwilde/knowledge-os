"""Stem candidates, the cut-from-block rule and placeholders (SPEC-069 amendment 21): the invented cases A to D, the
cut-from-block case, the determinism of the block, and the acceptance's imperative-versus-past shape."""

import pytest

from kos_graph.extraction import matching, model as model_mod, run as run_mod
from kos_graph.extraction.index import ObjectIndex
from kos_graph.extraction.normalize import normalise, sentences, stem_match, stem_word, stems
from kos_graph.extraction.note import read_note_bytes

from extraction_support import StubReader, answer, link, make_note, obj, params, value
from helpers import Env

CIDS = ["sha256:" + c * 64 for c in "abcdef0"]
TASK = "Отправить отчёт по продажам за квартал"
NOTE_A = "Бекзат обещал отправить отчёт по продажам за квартал до пятницы."
NOTE_B = "Бекзат отправил отчёт по продажам за квартал."
PAST = "отправил отчёт по продажам за квартал"


@pytest.fixture
def env(tmp_path):
    e = Env(tmp_path)
    with e.store.tx():
        ObjectIndex(e.store).add_object("person", "Берик Нурланов", ["я"], run=None, owner=True)
    return e


def run_note(env, reader, raw, cid, answers):
    p = params(env.store, model_mod.InjectedSource(answers), reader)
    out = run_mod.process_note(p, content_id=cid, note=raw, epoch=0, file="F", modified_at="2026-11-03T12:00:00.000Z")
    assert out.result == "handoff", out.reason
    result = env.enter([out.batch], run=out.run)
    run_mod.complete_handoff(p, out, result)
    return out


def block_for(env, reader, raw):
    read = read_note_bytes(raw, reader)
    return matching.build_candidates(ObjectIndex(env.store), read.seeds.mentions(), normalise(read.eligible.text), None,
                                     sentences=sentences(read.eligible.text))


def note_a(env, reader):
    raw = make_note(reader, "A", NOTE_A, people=["Бекзат"])
    run_note(env, reader, raw, CIDS[0], [answer(obj("p", "person", "Бекзат", NOTE_A), obj("t", "task", TASK, NOTE_A),
                                                           link("a", "assigned_to", "t", "p", NOTE_A))])


def tasks(env):
    return ObjectIndex(env.store).all("task")


def give_the_person_a_fuller_name(env):
    """Store a full alias. Under SPEC-321 the later mention must independently identify the person."""
    index = ObjectIndex(env.store)
    with env.store.tx():
        index.add_alias(index.all("person")[-1].object_id, "Бекзат Омаров", "r0")


# ---- the stem key

def test_the_stems_follow_the_closed_lists():
    assert stems(normalise(TASK)) == frozenset({"отправ", "отч", "продаж", "кварт"})
    assert stems(normalise("отправил отчёт по продажам за квартал")) >= stems(normalise(TASK))
    assert stem_word("отправить") == stem_word("отправил") == "отправ"
    assert stem_word("кон") == "кон" and stem_word("море") == "мор"          # only while 3 letters remain
    assert stem_word("Latin") == "Latin" and stem_word("3") == "3"
    assert stems("the план of 3 месяца") == frozenset({"план", "3", "месяц"})   # stop words dropped, digits kept
    assert stem_word("кітаптар") == "кітап"                                    # a Kazakh suffix
    assert stem_match(frozenset({"a", "b", "c"}), frozenset({"a", "b", "c", "d"})) == (3, 4)
    assert stem_match(frozenset({"a"}), frozenset({"a", "b"})) is None          # s < min(k, 2)
    assert stem_match(frozenset({"a", "b"}), frozenset({"a", "b", "c", "d"})) is None   # s / k < 0.6
    assert stem_match(frozenset({"a"}), frozenset({"a"})) == (1, 1)


def test_sentences_split_at_stops_and_line_ends():
    assert sentences("Первое. Второе!\nТретье? Четвёртое") == ["Первое", "Второе", "Третье", "Четвёртое"]


# ---- cases A and B

def test_note_b_is_offered_the_known_task_and_a_pick_enriches_it(env):
    reader = StubReader()
    note_a(env, reader)
    give_the_person_a_fuller_name(env)
    body = NOTE_B.replace("Бекзат", "Бекзат Омаров")
    raw = make_note(reader, "B", body, people=["Бекзат Омаров"])
    block = block_for(env, reader, raw)
    task = tasks(env)[0]
    label = next(k for k, v in block.labels.items() if v == task.object_id)
    assert block.by_stem == 1
    assert f"{label} | task | {TASK}" in block.text
    out = run_note(env, reader, raw, CIDS[1], [answer(obj("p", "person", "Бекзат Омаров", body),
                                                     obj("t", "task", PAST, body, match=label))])
    assert len(tasks(env)) == 1 and ObjectIndex(env.store).pairs() == []
    item = next(i for i in out.draft["items"] if i["id"] == "t")
    assert (item["decision"], item["layer"]) == ("enriched", "model")


def test_note_b_saying_new_makes_a_second_task_and_no_pair_because_the_model_saw_the_known_one(env):
    reader = StubReader()
    note_a(env, reader)
    give_the_person_a_fuller_name(env)
    body = NOTE_B.replace("Бекзат", "Бекзат Омаров")
    raw = make_note(reader, "B", body, people=["Бекзат Омаров"])
    out = run_note(env, reader, raw, CIDS[1], [answer(obj("p", "person", "Бекзат Омаров", body), obj("t", "task", PAST, body),
                                                           link("a", "assigned_to", "t", "p", body))])
    assert len(tasks(env)) == 2 and ObjectIndex(env.store).pairs() == []
    assert next(i for i in out.draft["items"] if i["id"] == "t")["decision"] == "new"
    # the event line carries both new counters
    assert set(matching.counts(out.draft and {}, [], by_stem=1)) >= {"by_stem", "by_placeholder"}


@pytest.mark.parametrize("pick", [True, False])
def test_the_original_bare_name_pairs_only_the_people_and_preserves_the_task_decision(env, pick):
    reader = StubReader()
    note_a(env, reader)
    give_the_person_a_fuller_name(env)
    raw = make_note(reader, "B", NOTE_B, people=["Бекзат"])
    index = ObjectIndex(env.store)
    prior_person = index.all("person")[-1]
    prior_task, = tasks(env)
    block = block_for(env, reader, raw)
    label = next(k for k, v in block.labels.items() if v == prior_task.object_id)
    assert block.by_stem == 1 and f"{label} | task | {TASK}" in block.text
    items = [obj("p", "person", "Бекзат", NOTE_B), obj("t", "task", PAST, NOTE_B, match=label if pick else "new")]
    if not pick:
        items.append(link("a", "assigned_to", "t", "p", NOTE_B))
    out = run_note(env, reader, raw, CIDS[1], [answer(*items)])
    task = next(i for i in out.draft["items"] if i["id"] == "t")
    person = next(i for i in out.draft["items"] if i["id"] == "p")
    assert (task["decision"], task["layer"]) == (("enriched", "model") if pick else ("new", "none"))
    assert len(tasks(env)) == (1 if pick else 2)
    assert (task["object_id"] == prior_task.object_id) is pick
    assert person["decision"] == "unsure" and person["pairs"] == [prior_person.object_id]
    pair, = index.pairs()
    assert pair["kind"] == "possibly_same" and pair["run"] == out.run
    assert {pair["object_a"], pair["object_b"]} == {prior_person.object_id, person["object_id"]}
    assert index.get(person["object_id"]).lake_id != prior_person.lake_id
    assert any(c["relation"] == "assigned_to" for c in out.batch["claims"]) is (not pick)      # SPEC-326: an unsure identity keeps the link and marks it
    assert any(r["reason"] == "identity_uncertain" for r in out.draft["claimEvidence"]["review"])


# ---- the acceptance's real shape

def test_an_imperative_task_name_is_offered_for_a_past_tense_mention(env):
    reader = StubReader()
    index = ObjectIndex(env.store)
    with env.store.tx():
        known = index.add_object("task", "Прислать когорты удержания за 3 месяца", (), run="r0")
    text = "Тимур прислал когорты удержания за 3 месяца"
    raw = make_note(reader, "R", text)
    block = block_for(env, reader, raw)
    assert known.object_id in block.labels.values() and block.by_stem == 1


# ---- cases C and D: a placeholder (amendment 23's setup)

def test_a_form_that_already_has_a_placeholder_enriches_it_and_makes_nothing_new(env):
    reader = StubReader()
    index = ObjectIndex(env.store)
    with env.store.tx():
        ruled = index.add_object("person", "Жанар Ахметова", [], run="r0")
        picked = index.add_object("person", "Бекзат", [], run="r0")
    q = "Жанар Ахметова прислала файл."
    raw_c = make_note(reader, "C", q, people=["Жанар Ахметова", "Бекзат"])
    block = block_for(env, reader, raw_c)
    pick = next(k for k, v in block.labels.items() if v == picked.object_id)
    out_c = run_note(env, reader, raw_c, CIDS[2], [answer(obj("a", "person", "Жанар Ахметова", q, match=pick))])
    placeholder = next(i for i in out_c.draft["items"] if i["id"] == "a")
    pairs = index.pairs()
    persons = len(index.all("person"))
    assert placeholder["decision"] == "unsure" and {(p["object_a"], p["object_b"]) for p in pairs} == {
        (placeholder["object_id"], picked.object_id), (placeholder["object_id"], ruled.object_id)}
    q2 = "Жанар Ахметова прислала ещё файл."
    raw_d = make_note(reader, "D", q2, people=["Жанар Ахметова"])
    out_d = run_note(env, reader, raw_d, CIDS[3], [answer(obj("a", "person", "Жанар Ахметова", q2))])
    item = out_d.draft["items"][0]
    assert (item["decision"], item["layer"], item["object_id"]) == ("enriched", "placeholder", placeholder["object_id"])
    assert "aliases_kept" not in item          # the placeholder's own name is no refused alias
    assert len(index.all("person")) == persons and index.pairs() == pairs
    assert not [c for c in out_d.batch["claims"] if c["relation"] == "possibly_same_as"]
    assert matching.counts({"a": matching.Decision("a", "enriched", "placeholder")}, [])["by_placeholder"] == 1
    # a pick outside the group enriches the placeholder with one new pair; a pick inside it is enriched by the model
    with env.store.tx():
        outside = index.add_object("person", "Асхат", (), run="r0")
    q3 = "Жанар Ахметова написала снова."
    raw_e = make_note(reader, "E", q3, people=["Жанар Ахметова", "Асхат"])
    block = block_for(env, reader, raw_e)
    pick = next(k for k, v in block.labels.items() if v == outside.object_id)
    out_e = run_note(env, reader, raw_e, CIDS[4], [answer(obj("a", "person", "Жанар Ахметова", q3, match=pick))])
    item = out_e.draft["items"][0]
    assert item["layer"] == "placeholder" and item["object_id"] == placeholder["object_id"] and item["pairs"] == [outside.object_id]
    assert len(index.all("person")) == persons + 1 and len(index.pairs()) == 3
    raw_f = make_note(reader, "F", q3, people=["Жанар Ахметова"])
    inside = next(k for k, v in block_for(env, reader, raw_f).labels.items() if v == ruled.object_id)
    out_f = run_note(env, reader, raw_f, CIDS[5], [answer(obj("a", "person", "Жанар Ахметова", q3, match=inside))])
    assert (out_f.draft["items"][0]["layer"], out_f.draft["items"][0]["object_id"]) == ("model", ruled.object_id)


# ---- cut from the block

def test_an_object_cut_from_the_block_by_the_bounds_gets_one_possibly_same_as(env):
    reader = StubReader()
    index = ObjectIndex(env.store)
    names = [f"Персона{n}" for n in range(65)]
    with env.store.tx():
        for n in names:
            index.add_object("person", n, (), run="r0")
        known = index.add_object("task", TASK, (), run="r0")
    body = " ".join(f"{n}." for n in names) + " " + NOTE_B
    raw = make_note(reader, "cut", body, people=names)
    block = block_for(env, reader, raw)
    assert block.count == 60 and known.object_id not in block.labels.values()
    out = run_note(env, reader, raw, CIDS[6], [answer(obj("t", "task", PAST, NOTE_B), link("a", "assigned_to", "t", "K-0000", NOTE_B))])
    item = next(i for i in out.draft["items"] if i["id"] == "t")
    assert item["decision"] == "unsure" and item["pairs"] == [known.object_id]
    pairs = [c for c in out.batch["claims"] if c["relation"] == "possibly_same_as"]
    assert len(pairs) == 1 and pairs[0]["rule"] == "match_unsure"


def test_the_same_note_and_index_give_the_same_block(env):
    reader = StubReader()
    note_a(env, reader)
    index = ObjectIndex(env.store)
    with env.store.tx():
        for n in range(80):
            index.add_object("person", f"Участник{n}", (), run="r1")
    body = " ".join(f"Участник{n} отправил отчёт." for n in range(80)) + " " + NOTE_B
    raw = make_note(reader, "det", body, people=[f"Участник{n}" for n in range(0, 80, 3)])
    first, second = block_for(env, reader, raw), block_for(env, reader, raw)
    assert first.text == second.text and first.labels == second.labels and first.count <= 60
