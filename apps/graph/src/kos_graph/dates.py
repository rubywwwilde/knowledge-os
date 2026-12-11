"""Dates: from a date as written to an interval, by a closed grammar and a reference date (SPEC-070, "Dates")."""

from __future__ import annotations

import calendar
import datetime as dt
import re
from dataclasses import dataclass

DAY, MONTH, YEAR = "day", "month", "year"
_RANK = {DAY: 0, MONTH: 1, YEAR: 2}

RU_GEN = {"января": 1, "февраля": 2, "марта": 3, "апреля": 4, "мая": 5, "июня": 6, "июля": 7, "августа": 8,
          "сентября": 9, "октября": 10, "ноября": 11, "декабря": 12}
RU_NOM = {"январь": 1, "февраль": 2, "март": 3, "апрель": 4, "май": 5, "июнь": 6, "июль": 7, "август": 8,
          "сентябрь": 9, "октябрь": 10, "ноябрь": 11, "декабрь": 12}
RU_PREP = {"январе": 1, "феврале": 2, "марте": 3, "апреле": 4, "мае": 5, "июне": 6, "июле": 7, "августе": 8,
           "сентябре": 9, "октябре": 10, "ноябре": 11, "декабре": 12}
EN = {"january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6, "july": 7, "august": 8,
      "september": 9, "october": 10, "november": 11, "december": 12}

_PREPOSITIONS = ("as of", "с", "со", "от", "до", "по", "на", "к", "в", "за", "since", "from", "until", "till", "by",
                 "on", "in")
_PREP_RE = re.compile(r"^(?:" + "|".join(re.escape(p) for p in _PREPOSITIONS) + r")\s+")
_TIME_RE = re.compile(r"\s+(?:(?:в|at)\s+)?\d{1,2}:\d{2}$")
_YEAR_SUFFIX = r"(?:\s+(?:года?|г\.?))?"


class DateError(Exception):
    reason = "date_unresolved"


class DateUnresolved(DateError):
    reason = "date_unresolved"


class NoReference(DateError):
    reason = "no_reference"


@dataclass(frozen=True)
class Span:
    lo: dt.date
    hi: dt.date
    precision: str


def parse_iso(text: str) -> dt.date | None:
    if not isinstance(text, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return None
    try:
        return dt.date.fromisoformat(text)
    except ValueError:
        return None


def _month_span(year: int, month: int) -> tuple[dt.date, dt.date]:
    return dt.date(year, month, 1), dt.date(year, month, calendar.monthrange(year, month)[1])


def _nearest_day(day: int, month: int, ref: dt.date) -> dt.date:
    found = []
    for year in (ref.year - 1, ref.year, ref.year + 1):
        try:
            found.append(dt.date(year, month, day))
        except ValueError:
            pass
    if not found:
        raise DateUnresolved()
    return min(found, key=lambda d: abs((d - ref).days))


def _nearest_month(month: int, ref: dt.date) -> tuple[dt.date, dt.date]:
    def distance(span):
        lo, hi = span
        return 0 if lo <= ref <= hi else min(abs((ref - lo).days), abs((ref - hi).days))
    return min((_month_span(y, month) for y in (ref.year - 1, ref.year, ref.year + 1)), key=distance)


def _need(ref: dt.date | None) -> dt.date:
    if ref is None:
        raise NoReference()
    return ref


def resolve(text: str, ref: dt.date | None) -> Span:
    """The span a date as written stands for, against `ref` when it needs one (no year, or relative)."""
    x = re.sub(r"\s+", " ", text.strip().lower())
    x = _PREP_RE.sub("", x, count=1)
    x = _TIME_RE.sub("", x)
    try:
        return _resolve(x, ref)
    except ValueError:
        raise DateUnresolved() from None


def _resolve(x: str, ref: dt.date | None) -> Span:
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", x) or re.fullmatch(r"(\d{4})(\d{2})(\d{2})", x)
    if m:
        d = dt.date(int(m[1]), int(m[2]), int(m[3]))
        return Span(d, d, DAY)
    m = re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", x)
    if m:
        d = dt.date(int(m[3]), int(m[2]), int(m[1]))
        return Span(d, d, DAY)
    months = {**RU_GEN, **EN}
    m = re.fullmatch(r"(\d{1,2}) (\S+?)(?: (\d{4}))?" + _YEAR_SUFFIX, x)
    if m and m[2] in months:
        mo = months[m[2]]
        d = dt.date(int(m[3]), mo, int(m[1])) if m[3] else _nearest_day(int(m[1]), mo, _need(ref))
        return Span(d, d, DAY)
    m = re.fullmatch(r"([a-z]+) (\d{1,2})(?:,? (\d{4}))?", x)
    if m and m[1] in EN:
        mo = EN[m[1]]
        d = dt.date(int(m[3]), mo, int(m[2])) if m[3] else _nearest_day(int(m[2]), mo, _need(ref))
        return Span(d, d, DAY)
    m = re.fullmatch(r"(\d{1,2})\.(\d{1,2})", x)
    if m:
        d = _nearest_day(int(m[1]), int(m[2]), _need(ref))
        return Span(d, d, DAY)
    m = re.fullmatch(r"(\d{4})-(\d{2})", x)
    if m:
        lo, hi = _month_span(int(m[1]), int(m[2]))
        return Span(lo, hi, MONTH)
    names = {**RU_NOM, **RU_PREP, **EN}
    m = re.fullmatch(r"(\S+?)(?: (\d{4}))?" + _YEAR_SUFFIX, x)
    if m and m[1] in names:
        mo = names[m[1]]
        lo, hi = _month_span(int(m[2]), mo) if m[2] else _nearest_month(mo, _need(ref))
        return Span(lo, hi, MONTH)
    m = re.fullmatch(r"(\d{4})(?: года?| году)?", x)
    if m:
        y = int(m[1])
        return Span(dt.date(y, 1, 1), dt.date(y, 12, 31), YEAR)
    delta = {"сегодня": 0, "today": 0, "вчера": -1, "yesterday": -1, "завтра": 1, "tomorrow": 1}.get(x)
    if delta is not None:
        d = _need(ref) + dt.timedelta(days=delta)
        return Span(d, d, DAY)
    raise DateUnresolved()


def choose_reference(document_date: dt.date | None, meeting_date: dt.date | None,
                     modified_at: str | None) -> tuple[dt.date | None, str]:
    """The reference date and its rule key: document date, meeting date, modified time (weak), none."""
    if document_date:
        return document_date, "document_date"
    if meeting_date:
        return meeting_date, "meeting_date"
    if modified_at:
        return dt.date.fromisoformat(modified_at[:10]), "modified_time_weak"
    return None, "none"


@dataclass(frozen=True)
class Interval:
    valid_from: dt.date | None
    valid_to: dt.date | None
    time_kind: str  # starts, ends, holds_at, starts_and_ends
    precision: str


def interval(mentions: list[tuple[str, str]], ref: dt.date | None) -> Interval:
    """The interval of a claim from its mentions `(as_written, kind)`; an undated claim holds at the reference date."""
    if not mentions:
        return Interval(_need(ref), ref, "holds_at", DAY)
    vf = vt = None
    precision = DAY
    for written, kind in mentions:
        span = resolve(written, ref)
        if _RANK[span.precision] > _RANK[precision]:
            precision = span.precision
        if kind == "starts":
            vf = span.lo
        elif kind == "ends":
            vt = span.hi
        else:
            vf, vt = span.lo, span.hi
    kinds = {k for _, k in mentions}
    time_kind = "starts_and_ends" if kinds == {"starts", "ends"} else next(iter(kinds))
    if vf and vt and vt < vf:
        raise IntervalReversed()
    return Interval(vf, vt, time_kind, precision)


class IntervalReversed(DateError):
    reason = "interval_reversed"


def value_reference(mentions: list[tuple[str, str]], ref: dt.date | None) -> dt.date | None:
    """The date a value date is read against: a lone `holds_at` with a full day and year gives its own day."""
    if len(mentions) == 1 and mentions[0][1] == "holds_at" and re.search(r"\d{4}", mentions[0][0]):
        try:
            span = resolve(mentions[0][0], ref)
        except DateError:
            return ref
        if span.precision == DAY:
            return span.lo
    return ref
