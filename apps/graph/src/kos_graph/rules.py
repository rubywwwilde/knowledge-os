"""The rules of groups: winners, contradictions, statuses at a day (SPEC-070, "Statuses and the projection").

Pure functions over `A`, the facts of one assertion that the rules read. Time kinds are the keys `starts`, `ends`,
`holds_at` and `starts_and_ends`. Withdrawn assertions never reach these functions.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

MIN, MAX = dt.date.min, dt.date.max


@dataclass
class A:
    key: str
    value: tuple  # (kind, value)
    vf: dt.date | None
    vt: dt.date | None
    kind: str
    ref: dt.date | None = None
    entry: int = 0
    status: str = "current"
    extra: dict = field(default_factory=dict)
    date_class: bool = False   # the relation's class holds dates (value kind `dates`): the loaders set it from the registry


def lo(a: A) -> dt.date:
    return a.vf or MIN


def hi(a: A) -> dt.date:
    return a.vt or MAX


def span(a: A) -> tuple[dt.date, dt.date]:
    if a.kind == "starts":
        return lo(a), lo(a)
    if a.kind == "ends":
        return hi(a), hi(a)
    return lo(a), hi(a)


def ends_explicit(a: A) -> bool:
    return a.kind in ("ends", "starts_and_ends")


def known(a: A, day: dt.date) -> bool:
    return lo(a) <= day


def unresolved(a: A) -> bool:
    """A value whose validity is unknown (the mark `date_unresolved`: a date as written that names no single day, kept with no reference date to
    read it against): a text in a relation whose class holds dates, with no validity at all. Any other assertion without validity fields, from
    another writer or in another relation, competes as before. It holds at no day, so it never outranks a value that has one; alone it is the value, shown as written."""
    return a.date_class and a.value[0] == "text" and a.vf is None and a.vt is None and a.kind == "holds_at"


def pool(asr: list[A], day: dt.date) -> list[A]:
    """The assertions known at `day`, less the unresolved ones whenever any has a day."""
    now = [a for a in asr if known(a, day)]
    dated = [a for a in now if not unresolved(a)]
    return dated or now


def anchor(a: A, day: dt.date) -> dt.date:
    return lo(a) if a.kind == "starts" else min(hi(a), day)


def order_key(a: A, day: dt.date) -> tuple:
    ended_here = ends_explicit(a) and hi(a) == anchor(a, day)
    return (anchor(a, day), not ended_here, a.ref or MIN, a.entry, a.key)


def winner(asr: list[A], day: dt.date) -> A | None:
    candidates = pool(asr, day)
    return max(candidates, key=lambda a: order_key(a, day)) if candidates else None


def value_at(asr: list[A], day: dt.date):
    """(value or None, winner, ended: the day the winner's value ended, or None)."""
    w = winner(asr, day)
    if w is None:
        return None, None, None
    if ends_explicit(w) and hi(w) < day:
        return None, w, hi(w)
    return w.value, w, None


def support(asr: list[A], day: dt.date, w: A | None = None) -> list[A]:
    w = w or winner(asr, day)
    if w is None:
        return []
    known_now = pool(asr, day)
    others = [anchor(a, day) for a in known_now if a.value != w.value]
    floor = max(others) if others else None
    return [a for a in known_now if a.value == w.value and (floor is None or anchor(a, day) >= floor)]


def contradicts(a: A, b: A) -> bool:
    if a.value == b.value or unresolved(a) or unresolved(b):      # an unknown validity overlaps nothing it can be told from
        return False
    a0, a1 = span(a)
    b0, b1 = span(b)
    if not (a0 <= b1 and b0 <= a1):
        return False
    if ends_explicit(a) and a1 == b0:
        return False
    if ends_explicit(b) and b1 == a0:
        return False
    return True


def contradiction_pairs(asr: list[A]) -> list[tuple[A, A]]:
    pairs = []
    # Jump over a consecutive run of the same value in one step. Every
    # other step visits a different value, in the original pair order.
    n = len(asr)
    after = [n] * n
    for i in range(n - 2, -1, -1):
        after[i] = after[i + 1] if asr[i].value == asr[i + 1].value else i + 1
    for i, a in enumerate(asr):
        j = after[i]
        while j < n:
            b = asr[j]
            if a.value == b.value:
                j = after[j]
                continue
            j += 1
            if contradicts(a, b):
                pairs.append((a, b) if a.key < b.key else (b, a))
    return pairs


@dataclass
class Single:
    statuses: dict
    winner: A | None
    value: tuple | None
    ended: dt.date | None
    pairs: list
    contradicted: set


def single_group(asr: list[A], today: dt.date, contra: set | None = None) -> Single:
    """`contra`, the keys of the contradicted ones, when the caller knows them already: then no pairs are told."""
    value, w, ended = value_at(asr, today)
    pairs = contradiction_pairs(asr) if contra is None else []
    contra = {a.key for pair in pairs for a in pair} if contra is None else contra
    sup = {a.key for a in support(asr, today, w)}
    statuses = {}
    for a in asr:
        if a.key in contra:
            statuses[a.key] = "contradicted"
        elif not known(a, today) or a.key in sup:
            statuses[a.key] = "current"
        else:
            statuses[a.key] = "superseded"
    return Single(statuses, w, value, ended, pairs, contra)


def multi_holds(asr: list[A], today: dt.date) -> bool:
    """For one value of a class that is not single-valued: does it hold at `today`?"""
    w = winner(asr, today)
    return w is not None and not (ends_explicit(w) and hi(w) < today)


def multi_statuses(asr: list[A], today: dt.date) -> dict:
    holds = multi_holds(asr, today)
    return {a.key: ("current" if (not known(a, today) or holds) else "superseded") for a in asr}


def many_statuses(asr: list[A], today: dt.date) -> dict:
    """The statuses of a whole group whose class is not single-valued: each value for itself."""
    by_value: dict = {}
    for a in asr:
        by_value.setdefault(a.value, []).append(a)
    return {key: status for group in by_value.values() for key, status in multi_statuses(group, today).items()}


def single_shows(s: Single, value: tuple) -> bool | None:
    """What the projection of a single-valued group makes of one value: True, it stands; False, it does not; None, the place is left as it is
    found, because no fact has begun or the winner is contradicted."""
    if s.winner is None:
        return None if s.statuses else False
    return None if s.winner.key in s.contradicted else s.value == value


def multi_shows(asr: list[A], today: dt.date) -> bool | None:
    """The same for the facts of one value of a class that is not single-valued."""
    if not asr:
        return False
    return None if winner(asr, today) is None else multi_holds(asr, today)


def not_current_reason(a: A, s: Single, today: dt.date) -> str:
    if a.key in s.contradicted:
        return "contradicted"
    if ends_explicit(a) and hi(a) < today:
        return "ended"
    return "older_valid_time"
