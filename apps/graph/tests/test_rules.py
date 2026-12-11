import datetime as dt

from kos_graph import rules
from kos_graph.rules import A

D = dt.date


def a(key, value, vf=None, vt=None, kind="holds_at", ref=None, entry=0):
    return A(key, ("text", value), vf, vt, kind, ref, entry)


def test_winner_starts_prefers_the_latest_start():
    old = a("a", "x", D(2026, 8, 1), kind="starts")
    new = a("b", "y", D(2026, 10, 1), kind="starts")
    assert rules.winner([old, new], D(2026, 11, 9)).key == "b"
    assert rules.winner([old, new], D(2026, 9, 1)).key == "a"
    assert rules.winner([old, new], D(2026, 7, 1)) is None


def test_winner_holds_at_a_month_anchors_at_the_day_asked():
    month = a("m", "x", D(2026, 9, 1), D(2026, 9, 30))
    day = a("d", "y", D(2026, 9, 5), D(2026, 9, 5))
    assert rules.winner([month, day], D(2026, 9, 5)).key in ("m", "d")
    assert rules.anchor(month, D(2026, 9, 5)) == D(2026, 9, 5)
    assert rules.anchor(month, D(2026, 11, 9)) == D(2026, 9, 30)


def test_tie_goes_to_the_later_reference_date_then_entry_then_key():
    p = a("p", "x", D(2026, 9, 5), D(2026, 9, 5), ref=D(2026, 9, 5), entry=1)
    q = a("q", "y", D(2026, 9, 1), D(2026, 9, 30), ref=D(2026, 10, 1), entry=2)
    assert rules.winner([p, q], D(2026, 9, 5)).key == "q"
    r = a("r", "x", D(2026, 9, 5), D(2026, 9, 5), ref=D(2026, 9, 5), entry=5)
    assert rules.winner([p, r], D(2026, 9, 5)).key == "r"
    s = a("s", "y", D(2026, 9, 5), D(2026, 9, 5), ref=D(2026, 9, 5), entry=5)
    assert rules.winner([r, s], D(2026, 9, 5)).key == "s"


def test_a_value_that_ends_explicitly_ended():
    e = a("e", "x", None, D(2026, 9, 30), kind="ends")
    value, w, ended = rules.value_at([e], D(2026, 11, 9))
    assert value is None and w.key == "e" and ended == D(2026, 9, 30)
    assert rules.value_at([e], D(2026, 9, 30))[0] == ("text", "x")
    both = a("b", "y", D(2026, 9, 1), D(2026, 9, 30), kind="starts_and_ends")
    assert rules.value_at([both], D(2026, 10, 1))[0] is None
    assert rules.value_at([both], D(2026, 9, 15))[0] == ("text", "y")


def test_an_open_end_is_an_assumption_not_a_claim():
    start = a("s", "x", D(2026, 9, 1), kind="starts")
    other = a("o", "y", D(2026, 10, 1), kind="starts")
    assert not rules.contradicts(start, other)
    assert rules.span(start) == (D(2026, 9, 1), D(2026, 9, 1))


def test_overlapping_asserted_spans_contradict():
    x = a("x", "42", D(2026, 9, 5), D(2026, 9, 5))
    y = a("y", "36", D(2026, 9, 1), D(2026, 9, 30))
    assert rules.contradicts(x, y)
    same = a("z", "42", D(2026, 9, 1), D(2026, 9, 30))
    assert not rules.contradicts(x, same)


def test_a_change_on_one_day_is_not_a_contradiction():
    old = a("o", "x", None, D(2026, 10, 9), kind="ends")
    new = a("n", "y", D(2026, 10, 9), kind="starts")
    assert not rules.contradicts(old, new)
    assert not rules.contradicts(new, old)
    also = a("s", "y", D(2026, 10, 9), D(2026, 10, 9))
    assert not rules.contradicts(old, also)
    late = a("l", "y", D(2026, 10, 8), D(2026, 10, 12))
    assert rules.contradicts(old, late)


def test_statuses_of_a_single_valued_group():
    old = a("o", "x", D(2026, 8, 1), kind="starts")
    new = a("n", "y", D(2026, 10, 1), kind="starts")
    future = a("f", "z", D(2027, 1, 1), kind="starts")
    s = rules.single_group([old, new, future], D(2026, 11, 9))
    assert s.statuses == {"o": "superseded", "n": "current", "f": "current"}
    assert s.value == ("text", "y")


def test_contradicted_both_sides_and_the_support():
    x = a("x", "42", D(2026, 9, 5), D(2026, 9, 5), ref=D(2026, 9, 5))
    y = a("y", "36", D(2026, 9, 1), D(2026, 9, 30), ref=D(2026, 10, 1))
    s = rules.single_group([x, y], D(2026, 11, 9))
    assert s.statuses == {"x": "contradicted", "y": "contradicted"}
    assert s.winner.key == "y"
    assert len(s.pairs) == 1 and [k.key for k in s.pairs[0]] == ["x", "y"]


def test_two_assertions_of_the_winners_value_are_both_current():
    a1 = a("a1", "y", D(2026, 10, 1), kind="starts", entry=1)
    a2 = a("a2", "y", D(2026, 10, 1), kind="starts", entry=2)
    old = a("o", "x", D(2026, 8, 1), kind="starts")
    s = rules.single_group([old, a1, a2], D(2026, 11, 9))
    assert s.statuses == {"o": "superseded", "a1": "current", "a2": "current"}


def test_groups_that_are_not_single_valued():
    held = a("h", "x", D(2026, 8, 1), kind="starts")
    ended = a("e", "y", D(2026, 8, 1), D(2026, 9, 1), kind="starts_and_ends")
    future = a("f", "z", D(2027, 1, 1), kind="starts")
    assert rules.multi_statuses([held], D(2026, 11, 9)) == {"h": "current"}
    assert rules.multi_statuses([ended], D(2026, 11, 9)) == {"e": "superseded"}
    assert rules.multi_statuses([future], D(2026, 11, 9)) == {"f": "current"}
    assert rules.multi_holds([ended], D(2026, 8, 15)) and not rules.multi_holds([ended], D(2026, 11, 9))


def test_not_current_reasons():
    old = a("o", "x", D(2026, 8, 1), D(2026, 8, 1))
    new = a("n", "y", D(2026, 10, 1), D(2026, 10, 1))
    s = rules.single_group([old, new], D(2026, 11, 9))
    assert rules.not_current_reason(old, s, D(2026, 11, 9)) == "older_valid_time"
    e = a("e", "z", None, D(2026, 5, 1), kind="ends")
    assert rules.not_current_reason(e, s, D(2026, 11, 9)) == "ended"
