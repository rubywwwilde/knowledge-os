"""The reference dates of a note (SPEC-069, step 5): the modification time, the document date and the meeting date.

Each is kept as written and as resolved: `modified_at` a UTC timestamp to the second or null, `document_date` and
`meeting_date` days or null. A date resolves only to a single day, by SPEC-070's closed grammar, and only by what the document
itself writes: a day without its year, or a relative one, stays as written. The file's modification time never completes a date, since a
copy resets it; it remains the weak reference of a claim that names no date.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass

from kos_graph import dates
from kos_graph.dates import strip_trailing
from kos_graph.extraction.draft import C_NOTE, M_REC, ikey

ANY_DAY = dt.date(2000, 1, 1)             # any year does where only the day and month are asked for


def normalise_modified(value) -> str | None:
    """`version.modifiedAt` as `YYYY-MM-DDTHH:MM:SSZ` in UTC, or None when it is not a timestamp."""
    if value is None:
        return None
    try:
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            moment = dt.datetime.fromtimestamp(value / 1000 if value > 1e11 else value, dt.UTC)
        else:
            text = str(value).strip().replace("Z", "+00:00")
            moment = dt.datetime.fromisoformat(text)
            if moment.tzinfo is None:
                moment = moment.replace(tzinfo=dt.UTC)
            moment = moment.astimezone(dt.UTC)
    except (ValueError, OverflowError, OSError):
        return None
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class References:
    modified_at: str | None
    document_as_written: str | None
    document_date: str | None
    meeting_as_written: str | None
    meeting_date: str | None

    def as_batch(self) -> dict:
        return {"document_date": self.document_date, "meeting_date": self.meeting_date, "modified_at": self.modified_at}

    def as_draft(self) -> dict:
        return {"document_date": {"as_written": self.document_as_written, "resolved": self.document_date},
                "meeting_date": {"as_written": self.meeting_as_written, "resolved": self.meeting_date},
                "modified_at": {"as_written": self.modified_at, "resolved": self.modified_at}}

    def own_day(self) -> tuple[dt.date | None, str]:
        """The day a date without a year, or a relative one, is read against, and its rule: the document's own date, else the meeting's, else
        none. The file's modification time is left out."""
        document, meeting = (dt.date.fromisoformat(day) if day else None for day in (self.document_date, self.meeting_date))
        return dates.choose_reference(document, meeting, None)


def _one_day(as_written: str | None, ref: dt.date | None, reading=None) -> dt.date | None:
    """The single day a date as written names against `ref`, or None."""
    text = strip_trailing(as_written or "")
    try:
        span = dates.resolve(text, ref, reading if dates.reading_fits(text, reading) else None)
    except dates.DateError:
        return None
    return span.lo if span.precision == dates.DAY and span.lo == span.hi else None


def resolve_day(as_written: str | None) -> str | None:
    """The day a date as written stands for by its own words, or None unless they name a single day, year included."""
    day = _one_day(as_written, None)
    return day.isoformat() if day else None


NO_DAY = "9999-99-99"


def day_order(document_date: str | None, modified_at: str | None, content_id: str) -> tuple:
    """The order of `--all` (SPEC-069 amendment 25), shared by `process`, the fill and the backfill: by **day**, the resolved document date
    or else the UTC date of the resolved weak modification time, a content with neither last; within a day a document date first, then
    content ID. A note without a document date thus sits among the dated ones by its file's date."""
    day = document_date or (modified_at[:10] if modified_at else None) or NO_DAY
    return (day, 0 if document_date else 1, content_id)


def resolve_references(identity_date: str | None, records_meeting: bool, modified_at) -> References:
    modified = normalise_modified(modified_at)
    document = resolve_day(identity_date)
    return References(modified, identity_date, document, *((identity_date, document) if records_meeting else (None, None)))


def needs_reference(as_written: str, reading=None) -> bool:
    """Whether a date as written names one day as soon as the day it counts from is known: `17 January` and `tomorrow` do, `not stated`,
    `March` and a date with its year do not."""
    return _one_day(as_written, None, reading) is None and _one_day(as_written, ANY_DAY, reading) is not None


def day_and_month(as_written: str) -> dict | None:
    """The reading `{year: null, month, day}` of a date that lacks only its year, by the closed grammar; None for any other."""
    if not dates.has_digit(as_written) or not needs_reference(as_written):
        return None
    day = _one_day(as_written, ANY_DAY)
    return {"year": None, "month": day.month, "day": day.day}


def _header_can_mean(header: str, day: dt.date, text: str, reading=None) -> bool:
    """Whether the header's words can stand for `day`, which `text` writes in full: they name that day, or the month or year it lies in; a
    header that code cannot read has to stand whole in `text`, unless it holds no number at all. A missing header speaks against no day."""
    try:
        span = dates.resolve(header, day, reading)
    except dates.DateError:
        return not dates.has_digit(header) or re.search(r"(?<!\w)" + re.escape(header) + r"(?!\w)", text) is not None
    return span.lo <= day <= span.hi


def complete(refs: References, items: list) -> References:
    """SPEC-326 B5: when the header date is missing or does not resolve (it writes no year, or the closed tables may not read it), a full
    date of the extraction stands in, one whose year is stated by its digits. **A date completes another only when it is shown to be the
    document's or the meeting's own; that nothing speaks against it is not enough.** Two things show it: the date is written in the header's
    own words, or it is a `holds_at` date about the recorded meeting or the note itself (`M-REC`, `C-NOTE`, or the object matched to
    `M-REC`) that the header's words can mean, day and month included. The date of another meeting never does, though `today` fits every day
    and `17 January` one of every year. Two different days settle nothing: the header stays as written. A day is the model's reading; a
    year the text does not write is never taken from it."""
    if refs.document_date:
        return refs
    by_id = {ikey(i): i for i in items if i.get("kind") == "object"}
    header = strip_trailing(refs.document_as_written or "")
    dated = [(i, strip_trailing(i.get("as_written") or "")) for i in items if i.get("kind") == "date" and not i.get("dropped")]
    header_reading = next((i.get("reading") for i, text in dated if text == header and dates.reading_fits(text, i.get("reading"))), None)
    own_words, own_dates = set(), set()
    for item, text in dated:
        about, day = item.get("about_key", item.get("about")), _one_day(text, None, item.get("reading"))
        target = by_id.get(about) or {}
        own = about in (M_REC, C_NOTE) or target.get("match") == M_REC
        if day is None or not dates.year_stated(text, day.year):
            continue
        if text == header and (own or target.get("type") == "meeting"):
            own_words.add(day)
        elif own and item.get("date_kind") == "holds_at" and (not header or _header_can_mean(header, day, text, header_reading)):
            own_dates.add(day)
    found = own_words or own_dates
    if len(found) != 1:
        return refs
    day = found.pop().isoformat()
    return References(refs.modified_at, refs.document_as_written, day, refs.meeting_as_written,
                      refs.meeting_date or (day if refs.meeting_as_written else None))


def of_draft(draft: dict) -> References:
    """The references of a stored draft, by what its document writes. The day the draft stored as resolved is not taken: a draft of an
    earlier release holds one whose year came from the file's modification time."""
    ref = draft.get("reference") or {}

    def pick(name, key):
        return (ref.get(name) or {}).get(key)
    written, meeting = pick("document_date", "as_written"), pick("meeting_date", "as_written")
    return complete(References(pick("modified_at", "resolved"), written, resolve_day(written), meeting, resolve_day(meeting)),
                    draft.get("items") or [])
