import datetime as dt
import itertools
import random

import pytest

from kos_graph import rules
from kos_graph.extraction.index import ObjectIndex
from kos_graph.extraction.nickname import introduced
from extraction_support import StubReader, answer, make_note, obj, value, date
from helpers import Env, assertion_rows, lake_values
from test_extraction_run import run_note, hand_off, CID1, CID2


@pytest.mark.parametrize("reverse", [False, True])
def test_binding(tmp_path, reverse):
    env, reader = Env(tmp_path), StubReader()
    full, nick = "Lina Haver", "Falcon"
    notes = [(full, "Lina Haver, also known as Falcon, is a curator.", "curator"),
             (nick, "Falcon is a diver.", "diver")]
    for cid, (name, quote, role) in zip((CID1, CID2), notes[::-1] if reverse else notes):
        raw = make_note(reader, name, quote, people=[name])
        result = answer(obj("p", "person", name, quote), value("r", "p", "role", role, quote))
        p, outcome = run_note(env, reader, raw, cid, 1, [result], file=cid[-1])
        hand_off(env, p, outcome)
    person, = ObjectIndex(env.store).all("person")
    assert set(person.strong_forms()) == {full, nick}
    rows = assertion_rows(env, relation_key="role")
    assert {r["subject_id"] for r in rows} == {person.lake_id}
    assert {r["quote"] for r in rows} == {q for _, q, _ in notes}


@pytest.mark.parametrize("phrase", ["met", "is not also known as", "also known as @", "works with", "also known as Борис"])
def test_negative(phrase):
    assert not introduced("Lina Haver", f"Lina Haver {phrase} Falcon.")




def test_work(monkeypatch):
    visits = []
    check = rules.contradicts
    monkeypatch.setattr(rules, "contradicts", lambda a, b: visits.append(1) or check(a, b))
    for n in (500, 1000):
        assert not rules.contradiction_pairs([rules.A(str(i), ("text", "x"), None, None, "holds_at") for i in range(n)])
        assert not visits
    rng = random.Random(182)
    for _ in range(30):
        rows = [rules.A(str(i), ("text", rng.randrange(4)), dt.date(2025, 1, 1), dt.date(2025, 1, rng.randrange(1, 4)),
                        rng.choice(["starts", "ends", "holds_at"])) for i in range(30)]
        assert rules.contradiction_pairs(rows) == [tuple(sorted((a,b), key=lambda r: r.key))
                                                  for a,b in itertools.combinations(rows, 2) if check(a,b)]


@pytest.mark.parametrize("quote", ["Алина Орлова (псевдоним «Чайка»).", "Алина «Чайка» Орлова", "Алина Орлова, она же Чайка."])
def test_direct(quote):
    assert introduced("Алина Орлова", quote) == "Чайка"




@pytest.mark.parametrize("prior", [
    ["Lina Haver", "Falcon"], ["Mira Crane", "Lee Brown"], ["Falcon", "Falcon Grey"], ["@Falcon"],
])
def test_competing_or_handle(tmp_path, prior):
    env, reader = Env(tmp_path), StubReader()
    index = ObjectIndex(env.store)
    with env.store.tx():
        for name in prior:
            index.add_object("person", name, ["Falcon"] if name in ("Mira Crane", "Lee Brown") else [], run=None)
    quote = "Lina Haver, also known as Falcon, is a diver."
    raw = make_note(reader, "new", quote, people=["Lina Haver"])
    _, outcome = run_note(env, reader, raw, CID1, 1, [answer(obj("p", "person", "Lina Haver", quote))])
    item, = outcome.draft["items"]
    assert "explicit_nickname" not in item
    assert item["alias_forms"] == []




@pytest.mark.parametrize("text", [
    "Lina Haver, also known as Falcon, or Mira Stone.",
    "Possibly Lina Haver, also known as Falcon.",
    "The claim “Lina Haver, aka Falcon.” was fabricated.",
    "Lina Haver, aka Falcon, might be an editor.",
    "Lina Haver (Falcon).",
    "Lina Falcon Haver",
])
def test_only_direct_introductions(text):
    assert introduced("Lina Haver", text) is None








@pytest.mark.parametrize("source", ["@Falcon is a writer.", "Possibly Falcon is a writer."])
def test_nickname_origin_requires_a_complete_use(tmp_path, source):
    env, reader = Env(tmp_path), StubReader()
    first = "Falcon is a writer." if "Possibly" in source else source
    second = "Lina Haver, also known as Falcon, is a diver."
    for cid, name, text, quote in [(CID1, "Falcon", source, first), (CID2, "Lina Haver", second, second)]:
        raw = make_note(reader, name, text, people=[name])
        p, outcome = run_note(env, reader, raw, cid, 1, [answer(obj("p", "person", name, quote))], file=cid[-1])
        hand_off(env, p, outcome)
    assert len(ObjectIndex(env.store).all("person")) == 2






MOVE_FORMS = [("rescheduled from {} to {}", "2026-12-21", "2026-12-03"), ("перенесли с {} на {}", "2026-12-01", "2026-12-22")]


def move_run(tmp_path, verb, old, new, *, modality, reverse=False, **more):
    env, reader = Env(tmp_path), StubReader()
    quote = "Forum " + verb.format(old, new) + "."
    raw = make_note(reader, "forum", "2026-11-02\n\n" + quote, date="2026-11-02")
    items = [date("a", "m", old, "holds_at", quote),
             date("b", "m", new, "holds_at", quote, modality=modality, change="moved", previous_as_written=old, **more)]
    result = answer(obj("m", "meeting", "Forum", quote), *(items[::-1] if reverse else items))
    p, outcome = run_note(env, reader, raw, CID1, 1, [result])
    hand_off(env, p, outcome)
    return env, outcome


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("verb,old,new", MOVE_FORMS)
def test_a_decided_move_supersedes_the_old_value_in_any_language_or_order(tmp_path, reverse, verb, old, new):
    env, outcome = move_run(tmp_path, verb, old, new, modality="decided", reverse=reverse)
    rows = assertion_rows(env, relation_key="date")
    assert {r["value"]: r["status"] for r in rows} == {old: "superseded", new: "current"}
    assert lake_values(env, rows[0]["subject_id"], "Date") == [new]
    assert {(r["time_kind"], r["valid_from"], r["status"]) for r in rows} == {
        ("starts_and_ends", "2026-11-02", "superseded"), ("starts", "2026-11-02", "current")}


@pytest.mark.parametrize("modality", ["proposed", "hypothesis", "negated", "reported", "conditional"])
def test_a_move_that_is_not_decided_replaces_nothing(tmp_path, modality):
    env, outcome = move_run(tmp_path, *MOVE_FORMS[0], modality=modality)
    facts = outcome.draft["claimEvidence"]["facts"]
    assert not any("moved_to" in f["evidence"] or "moved_from" in f["evidence"] for f in facts)
    assert "superseded" not in {r["status"] for r in assertion_rows(env, relation_key="date")}


def test_a_move_whose_previous_value_is_not_in_the_quote_replaces_nothing(tmp_path):
    env, reader = Env(tmp_path), StubReader()
    quote = "Forum rescheduled from 2026-12-21 to 2026-12-03."
    raw = make_note(reader, "forum", "2026-11-02\n\n" + quote, date="2026-11-02")
    result = answer(obj("m", "meeting", "Forum", quote), date("a", "m", "2026-12-21", "holds_at", quote),
                    date("b", "m", "2026-12-03", "holds_at", quote, modality="decided", change="moved", previous_as_written="2026-12-30"))
    p, outcome = run_note(env, reader, raw, CID1, 1, [result])
    hand_off(env, p, outcome)
    assert "superseded" not in {r["status"] for r in assertion_rows(env, relation_key="date")}
