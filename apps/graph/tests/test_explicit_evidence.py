import datetime as dt
import itertools
import random

import pytest

from kos_graph import rules, corrections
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


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("verb,old,new", [("rescheduled from {} to {}", "2026-12-21", "2026-12-03"),
                                         ("перенесли с {} на {}", "2026-12-01", "2026-12-22")])
def test_move(tmp_path, reverse, verb, old, new):
    env, reader = Env(tmp_path), StubReader()
    quote = "Forum " + verb.format(old, new) + "."
    raw = make_note(reader, "forum", "2026-11-02\n\n" + quote, date="2026-11-02")
    items = [date("a", "m", old, "holds_at", quote), date("b", "m", new, "holds_at", quote)]
    result = answer(obj("m", "meeting", "Forum", quote), *(items[::-1] if reverse else items))
    p, outcome = run_note(env, reader, raw, CID1, 1, [result])
    hand_off(env, p, outcome)
    rows = assertion_rows(env, relation_key="date")
    assert {r["value"]: r["status"] for r in rows} == {old: "superseded", new: "current"}
    assert lake_values(env, rows[0]["subject_id"], "Date") == [new]
    assert {(r["time_kind"], r["valid_from"], r["status"]) for r in rows} == {
        ("starts_and_ends", "2026-11-02", "superseded"), ("starts", "2026-11-02", "current")}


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


@pytest.mark.parametrize("prefix", ["not moved", "may not have moved", "не перенесли", "if moved", "unchanged"])
def test_no_direction(prefix):
    assert not corrections.directed(prefix + " from 2029-03-02 to 2029-03-01", "2029-03-02", "2029-03-01")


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


@pytest.mark.parametrize("prefix", ["Forum deadline moved", "Forum has not moved", "Forum may be moved"])
def test_negative_move(tmp_path, prefix):
    env, reader = Env(tmp_path), StubReader()
    old, new = "2026-12-13", "2026-12-16"
    quote = f"{prefix} from {old} to {new}."
    raw = make_note(reader, "forum", "2026-11-02\n\n" + quote, date="2026-11-02")
    result = answer(obj("m", "meeting", "Forum", quote), date("a", "m", old, "holds_at", quote),
                    date("b", "m", new, "holds_at", quote))
    p, outcome = run_note(env, reader, raw, CID1, 1, [result])
    hand_off(env, p, outcome)
    if prefix == "Forum deadline moved":
        # A deadline is not the meeting. No directed replacement.
        assert [r["status"] for r in assertion_rows(env, relation_key="date")] == ["contradicted"] * 2
        return
    assert not assertion_rows(env, relation_key="date")
    assert not any(c["relation"] == "date" for c in outcome.batch["claims"])
    review, = outcome.draft["claimEvidence"]["review"]
    assert review["reason"] == "relationship_uncertain" and review["alternatives"]
    assert review["evidence"]["quote"] == quote
    assert review["evidence"]["negated"] is ("not" in prefix)
    assert (review["evidence"]["basis"] == "hypothetical") is ("may" in prefix)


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


@pytest.mark.parametrize("text,a,b", [
    ("They may have moved from 4 May to 7 May", "4 May", "7 May"),
    ("We discussed whether the meeting moved from 4 May to 7 May", "4 May", "7 May"),
    ("Предположительно встречу перенесли с 12 мая на 13 мая", "12 мая", "13 мая"),
    ("The event moved from 14 May to 7 May", "4 May", "7 May"),
    ("The event moved from 4 May to 7 May 2031", "4 May", "7 May"),
    ("The event moved from 4 May to 7 May or 8 May", "4 May", "7 May"),
    ("The event might have been moved from 4 May to 7 May", "4 May", "7 May"),
])
def test_only_direct_moves(text, a, b):
    assert not corrections.directed(text, a, b)


@pytest.mark.parametrize("text,a,b", [
    ("The event originally scheduled for 9 July is now rescheduled to 2 July.", "9 July", "2 July"),
    ("Встречу с Ариной, которая была назначена на 5 мая, переносим на **18 мая**.", "5 мая", "18 мая"),
])
def test_explicit_replacement(text, a, b):
    assert corrections.directed(text, a, b)
    assert not corrections.directed(text, b, a)


@pytest.mark.parametrize("subject", ["Congress was not", "Forum deadline", "Possibly Congress", "They may have", "Deadline", "Не", "Срок", "Not"])
def test_untrusted_title_cannot_swallow_modality(subject):
    assert not corrections.directed(f"{subject} moved from 9 May to 3 May.", "9 May", "3 May", subject)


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


def test_shortened_quote_cannot_omit_uncertainty(tmp_path):
    env, reader = Env(tmp_path), StubReader()
    old, new = "2026-12-13", "2026-12-16"
    quote = f"Forum moved from {old} to {new}."
    raw = make_note(reader, "forum", "2026-11-02\n\nPossibly " + quote, date="2026-11-02")
    result = answer(obj("m", "meeting", "Forum", quote), date("a", "m", old, "holds_at", quote),
                    date("b", "m", new, "holds_at", quote))
    p, outcome = run_note(env, reader, raw, CID1, 1, [result])
    hand_off(env, p, outcome)
    assert not assertion_rows(env, relation_key="date")
    assert not any(c["relation"] == "date" for c in outcome.batch["claims"])
    review, = outcome.draft["claimEvidence"]["review"]
    assert review["reason"] == "relationship_uncertain" and review["alternatives"]
    assert review["evidence"]["quote"] == quote
    assert review["evidence"]["basis"] == "hypothetical"


@pytest.mark.parametrize("ending", ["07.05", "07.05.", "07.05.2031."])
def test_source_year_cannot_be_clipped_from_replacement(tmp_path, ending):
    env, reader = Env(tmp_path), StubReader()
    prefix = "Встречу перенесли с 04.05.2031 на "
    source = prefix + "07.05.2031."
    quote = prefix + ending
    raw = make_note(reader, "year", "2026-11-02\n\n" + source, date="2026-11-02")
    result = answer(obj("m", "meeting", "Встречу", quote), date("a", "m", "04.05.2031", "holds_at", quote),
                    date("b", "m", ending.rstrip("."), "holds_at", quote))
    p, outcome = run_note(env, reader, raw, CID1, 1, [result])
    hand_off(env, p, outcome)
    rows = assertion_rows(env, relation_key="date")
    if quote == source:
        assert {r["value"]: r["status"] for r in rows} == {"2031-05-04": "superseded", "2031-05-07": "current"}
    else:
        assert [r["status"] for r in rows] == ["contradicted"] * 2
