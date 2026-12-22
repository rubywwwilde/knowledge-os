"""The reference dates of a note (SPEC-069, step 5): the modification time, the document date and the meeting date.

Each is kept as written and as resolved: `modified_at` a UTC timestamp to the second or null, `document_date` and
`meeting_date` days or null. A date resolves only to a single day, by SPEC-070's closed grammar, as a `holds_at` mention
against the UTC date of the modification time.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

from kos_graph import dates

TRAILING = " \t.,;:!?"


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


def strip_trailing(value: str) -> str:
    return value.strip().rstrip(TRAILING).strip()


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


def resolve_day(as_written: str | None, modified_at: str | None) -> str | None:
    """The day a date as written stands for, or None unless it resolves to a single day."""
    if not as_written:
        return None
    text = strip_trailing(as_written)
    if not text:
        return None
    ref = dt.date.fromisoformat(modified_at[:10]) if modified_at else None
    try:
        span = dates.resolve(text, ref)
    except dates.DateError:
        return None
    if span.precision != dates.DAY or span.lo != span.hi:
        return None
    return span.lo.isoformat()


NO_DAY = "9999-99-99"


def day_order(document_date: str | None, modified_at: str | None, content_id: str) -> tuple:
    """The order of `--all` (SPEC-069 amendment 25), shared by `process`, the fill and the backfill: by **day**, the resolved document date
    or else the UTC date of the resolved weak modification time, a content with neither last; within a day a document date first, then
    content ID. A note without a document date thus sits among the dated ones by its file's date."""
    day = document_date or (modified_at[:10] if modified_at else None) or NO_DAY
    return (day, 0 if document_date else 1, content_id)


def resolve_references(identity_date: str | None, records_meeting: bool, modified_at) -> References:
    modified = normalise_modified(modified_at)
    document = resolve_day(identity_date, modified)
    meeting_as_written = identity_date if records_meeting else None
    meeting = resolve_day(meeting_as_written, modified) if records_meeting else None
    return References(modified, identity_date, document, meeting_as_written, meeting)


def complete(refs: References, items: list) -> References:
    """SPEC-326 B5: when the header date is missing or does not resolve (the closed tables may not read it), the extraction's own dated
    header item stands in: a `holds_at` date item about the recorded meeting or the note whose model reading fits and whose year is
    stated by its digits. The item whose date as written equals the header's comes first. Its reading is the model's; a year the text
    does not write is never taken from it."""
    if refs.document_date:
        return refs
    modified = dt.date.fromisoformat(refs.modified_at[:10]) if refs.modified_at else None
    by_id = {i.get("id"): i for i in items if i.get("kind") == "object"}
    header = strip_trailing(refs.document_as_written or "")
    found = []
    for item in items:
        if item.get("kind") != "date" or item.get("dropped") or item.get("date_kind") != "holds_at":
            continue
        about = item.get("about_key", item.get("about"))
        target = by_id.get(about)
        if about not in ("M-REC", "C-NOTE") and not (target is not None and target.get("type") == "meeting"):
            continue
        text = strip_trailing(item.get("as_written") or "")
        reading = item.get("reading")
        try:
            span = dates.resolve(text, modified, reading if dates.reading_fits(text, reading) else None)
        except dates.DateError:
            continue
        if span.precision != dates.DAY or span.lo != span.hi or not dates.year_stated(text, span.lo.year):
            continue
        found.append((text != header, span.lo.isoformat()))
    if not found:
        return refs
    day = min(found)[1]
    return References(refs.modified_at, refs.document_as_written, day, refs.meeting_as_written,
                      refs.meeting_date or (day if refs.meeting_as_written else None))
