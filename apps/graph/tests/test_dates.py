import datetime as dt

import pytest

from kos_graph import dates
from kos_graph.dates import DateUnresolved, NoReference, interval, resolve

REF = dt.date(2026, 10, 6)
D = dt.date


@pytest.mark.parametrize("written,lo,hi,precision", [
    ("2026-09-15", D(2026, 9, 15), D(2026, 9, 15), "day"),
    ("20260915", D(2026, 9, 15), D(2026, 9, 15), "day"),
    ("15.09.2026", D(2026, 9, 15), D(2026, 9, 15), "day"),
    ("15 сентября 2026", D(2026, 9, 15), D(2026, 9, 15), "day"),
    ("15 September 2026", D(2026, 9, 15), D(2026, 9, 15), "day"),
    ("September 15", D(2026, 9, 15), D(2026, 9, 15), "day"),
    ("15 сентября", D(2026, 9, 15), D(2026, 9, 15), "day"),
    ("15.09", D(2026, 9, 15), D(2026, 9, 15), "day"),
    ("2026-09", D(2026, 9, 1), D(2026, 9, 30), "month"),
    ("сентябрь", D(2026, 9, 1), D(2026, 9, 30), "month"),
    ("в сентябре 2026", D(2026, 9, 1), D(2026, 9, 30), "month"),
    ("September", D(2026, 9, 1), D(2026, 9, 30), "month"),
    ("2026", D(2026, 1, 1), D(2026, 12, 31), "year"),
    ("2026 год", D(2026, 1, 1), D(2026, 12, 31), "year"),
    ("в 2026 году", D(2026, 1, 1), D(2026, 12, 31), "year"),
    ("сегодня", REF, REF, "day"),
    ("today", REF, REF, "day"),
    ("вчера", D(2026, 10, 5), D(2026, 10, 5), "day"),
    ("tomorrow", D(2026, 10, 7), D(2026, 10, 7), "day"),
    ("с 9 октября", D(2026, 10, 9), D(2026, 10, 9), "day"),
    ("since 15 September", D(2026, 9, 15), D(2026, 9, 15), "day"),
    ("2026-09-08 14:32", D(2026, 9, 8), D(2026, 9, 8), "day"),
    ("15 сентября в 10:30", D(2026, 9, 15), D(2026, 9, 15), "day"),
    ("as of 2026-09-01", D(2026, 9, 1), D(2026, 9, 1), "day"),
])
def test_grammar_rows(written, lo, hi, precision):
    span = resolve(written, REF)
    assert (span.lo, span.hi, span.precision) == (lo, hi, precision)


def test_yearless_day_takes_the_nearest_year():
    assert resolve("28 декабря", dt.date(2027, 1, 3)).lo == D(2026, 12, 28)
    assert resolve("3 января", dt.date(2026, 12, 30)).lo == D(2027, 1, 3)
    assert resolve("январь", dt.date(2026, 12, 20)).lo == D(2027, 1, 1)


@pytest.mark.parametrize("bad", ["15.13.2026", "next week", "", "31 февраля 2026", "2026-02-30"])
def test_unresolved(bad):
    with pytest.raises(DateUnresolved):
        resolve(bad, REF)


@pytest.mark.parametrize("written", ["15 сентября", "сентябрь", "15.09", "сегодня", "вчера"])
def test_needs_reference(written):
    with pytest.raises(NoReference):
        resolve(written, None)


def test_full_dates_need_no_reference():
    assert resolve("2026-09-15", None).lo == D(2026, 9, 15)
    assert resolve("сентябрь 2026", None).precision == "month"


def test_reference_order():
    assert dates.choose_reference(D(2026, 1, 1), D(2026, 2, 2), "2026-03-03T10:00:00Z") == (D(2026, 1, 1), "document_date")
    assert dates.choose_reference(None, D(2026, 2, 2), "2026-03-03T10:00:00Z") == (D(2026, 2, 2), "meeting_date")
    assert dates.choose_reference(None, None, "2026-03-03T23:59:59Z") == (D(2026, 3, 3), "modified_time_weak")
    assert dates.choose_reference(None, None, None) == (None, "none")


def test_interval_kinds():
    assert interval([("с 9 октября", "starts")], REF) == dates.Interval(D(2026, 10, 9), None, "starts", "day")
    assert interval([("до 15 сентября", "ends")], REF).valid_to == D(2026, 9, 15)
    m = interval([("сентябрь 2026", "holds_at")], REF)
    assert (m.valid_from, m.valid_to, m.time_kind, m.precision) == (D(2026, 9, 1), D(2026, 9, 30), "holds_at", "month")
    both = interval([("2026-09-01", "starts"), ("2026", "ends")], REF)
    assert (both.valid_from, both.valid_to, both.time_kind, both.precision) == (D(2026, 9, 1), D(2026, 12, 31),
                                                                              "starts_and_ends", "year")


def test_undated_holds_at_the_reference_date():
    iv = interval([], REF)
    assert (iv.valid_from, iv.valid_to, iv.time_kind, iv.precision) == (REF, REF, "holds_at", "day")
    with pytest.raises(NoReference):
        interval([], None)


def test_interval_reversed():
    with pytest.raises(dates.IntervalReversed):
        interval([("2026-09-15", "starts"), ("2026-09-01", "ends")], REF)


def test_value_reference_is_the_days_own_when_full():
    assert dates.value_reference([("2026-09-08", "holds_at")], D(2026, 11, 1)) == D(2026, 9, 8)
    assert dates.value_reference([("2026-09", "holds_at")], D(2026, 11, 1)) == D(2026, 11, 1)
    assert dates.value_reference([], D(2026, 11, 1)) == D(2026, 11, 1)
