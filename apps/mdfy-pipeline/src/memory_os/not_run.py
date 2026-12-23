"""A ledger of the units a model job was due to read and did not, kept for one conversion (SPEC-064).

Standard library only. A reader calls `note_not_run(reason)` where it records a unit it did not read; outside a
`collecting()` block the call does nothing, so a reader used alone is unchanged.
"""

from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar

# Reasons that say a picture was never due to be read by the page job (decorative, unsupported, over a size limit).
# `picture_beside` is not among them: the page job also counts a picture it could not be given because it is a
# separate file beside the page (SPEC-110).
NOT_DUE = frozenset({"picture_limit", "picture_unsupported", "picture_malformed", "picture_decorative",
                     "picture_budget", "picture_missing", "picture_external", "model_abstained",
                     "visual_image_limit"})

_LEDGER: ContextVar[Counter | None] = ContextVar("not_run_ledger", default=None)
_CUT: ContextVar[list | None] = ContextVar("not_run_cut_short", default=None)


def note_not_run(reason, units=1):
    ledger = _LEDGER.get()
    if ledger is not None and isinstance(reason, str) and reason not in NOT_DUE and reason != "none":
        ledger[reason] += units


def note_cut_short(number, mode):
    """A picture's text was cut short by the size bound: counted `text_incomplete` (SPEC-108, D2), and told by its number to a later
    reading, which may not cut short a text that was whole (SPEC-327, B2.5). `number` is None when the caller does not know it."""
    note_not_run("text_incomplete")
    cut = _CUT.get()
    if cut is not None:
        cut.append((number, mode))


@contextmanager
def cut_short():
    """Collect the pictures whose text this block cuts short: yields a list of `(number, mode)`."""
    cut: list = []
    token = _CUT.set(cut)
    try:
        yield cut
    finally:
        _CUT.reset(token)


@contextmanager
def collecting():
    """Collect what the readers of this block note: yields a `Counter` of reason to units."""
    ledger = Counter()
    token = _LEDGER.set(ledger)
    try:
        yield ledger
    finally:
        _LEDGER.reset(token)


def entries(ledger, job="read_pages"):
    """The stored form: one `{job, reason, units}` per reason, in order of first occurrence."""
    return [{"job": job, "reason": reason, "units": units} for reason, units in ledger.items()]
