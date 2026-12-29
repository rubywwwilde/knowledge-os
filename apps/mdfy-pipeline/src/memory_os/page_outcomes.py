"""What became of each picture of a file, read from the Docling receipt of its conversion, and the comparison of two conversions of the
same bytes (SPEC-327, B2.5). Standard library only; it reads receipts and writes nothing.

A later reading may replace a note only when it gains a picture and loses none. Fewer unread pictures is not enough: the page model can
read two pictures more and refuse one that it read before. The counts beside the note only say which files are worth a look.
"""

import hashlib
import json
from pathlib import Path
from typing import NamedTuple

from .not_run import NOT_DUE
from .page_gate import KEYS, OUTAGE, SETTINGS

READ, NOTHING, UNREAD = "read", "nothing", "unread"
_READ_BY_THE_PAGE_MODEL = frozenset({"read", "accepted"})
_NOTHING_FOUND = NOT_DUE | {"native_text_repeated"}
_OFFICE = frozenset({"docx", "pptx", "xlsx", "pdf"})
_WEB = frozenset({"html", "epub"})
_REPEATS = frozenset({"pptx", "xlsx"})      # the kinds whose reader gives a picture placed again no outcome of its own
_NOT_ISSUED = "not_issued"
# The owner chose it: no page model, no rule for this material, or the restricted setting names other sources, pages or pictures.
CHOSEN = SETTINGS | {"source_not_authorized", "page_not_authorized", "visual_unit_not_authorized"}
_MODES = ("scan", "describe")               # an image's text and its visual description
_POINT = 1.0                                # PDF points: the same box, whatever the last digits of the layout model


class Picture(NamedTuple):
    state: str
    page_model: bool      # the page model read it, not the second local reader alone
    outage: bool          # nobody read it because the page model was away
    key: bool = False     # of these: there was no key to ask it with, so it was not asked at all
    left: str | None = None      # why there is no text of the page model, also where the second local reader read it


class Outcomes(NamedTuple):
    pictures: dict        # number (an image: number and mode; HTML and EPUB: slot) -> Picture
    places: dict          # a PDF: number -> (page, box)
    numbers: dict         # HTML and EPUB: slot -> number, as the page reader counts them
    versions: dict
    ready: bool
    in_tables: tuple = ()      # a PDF: (page, box) of each picture left out because it showed only a table, which the note has as one
    digests: dict = {}         # DOCX, PPTX, XLSX, HTML, EPUB: number -> the digest of the picture's own bytes in the file

    @property
    def outage(self) -> int:
        return sum(picture.outage for picture in self.pictures.values())

    @property
    def keys(self) -> int:
        return sum(picture.key for picture in self.pictures.values())


class Verdict(NamedTuple):
    refusal: str | None   # None: the new conversion may be published
    gained: int
    lost: int


def _picture(outcome) -> Picture:
    if outcome in _READ_BY_THE_PAGE_MODEL:
        return Picture(READ, True, False)
    if outcome in _NOTHING_FOUND:
        return Picture(NOTHING, False, False, left=outcome)
    return Picture(UNREAD, False, outcome in OUTAGE, outcome in KEYS, outcome)


def _local(picture: Picture) -> Picture:
    """The second local reader read it."""
    return Picture(READ, False, False, left=picture.left)


_BEST = {READ: 2, NOTHING: 1, UNREAD: 0}


def _granite_read(section, key) -> set[str]:
    return {name for name, record in ((section.get("granite") or {}).get(key) or {}).items() if record["outcome"] == "read"}


def _place(slot):
    return slot["page"], tuple(float(slot["bbox"][side]) for side in "ltrb")


def _office(report, kind):
    slots = report["office"]["slots"]
    found, places, digests = {}, {}, {}
    for slot in slots:
        outcome = slot["outcome"]
        picture = _picture(outcome)
        if outcome == _NOT_ISSUED and kind in _REPEATS and slot.get("media_part"):
            twins = [_picture(other["outcome"]) for other in slots
                     if other["media_part"] == slot["media_part"] and other["outcome"] != _NOT_ISSUED]
            picture = max(twins, key=lambda twin: _BEST[twin.state], default=picture)
        number = slot["picture"]
        if number not in found or _BEST[picture.state] > _BEST[found[number].state]:
            found[number] = picture
        if kind == "pdf":
            places[number] = _place(slot)
        elif slot.get("raw_sha256"):
            digests.setdefault(number, slot["raw_sha256"])
    for number, reason in (report["office"].get("unread") or {}).items():
        found.setdefault(int(number), _picture(reason))      # a picture the reader refused that has no slot
    if kind == "pdf":
        pages = _granite_read(report["office"], "pages")
        for item in report["items"]:
            number = item["location"].get("picture")
            if (str(item["id"]).startswith("full-page-scan:") and str(item["location"].get("page")) in pages
                    and number in found and found[number].state != READ):
                found[number] = _local(found[number])
    return found, places, {}, digests


def _image(report):
    image = report["image"]
    whole = {int(number): "" for number in image["pixels"]}
    whole.update({int(number): reason for number, reason in (image.get("unread") or {}).items()})
    for limit in image.get("limits") or ():
        whole.update(dict.fromkeys(range(limit["first"], limit["last"] + 1), limit["reason"]))
    found = {(number, mode): _picture(reason) for number, reason in whole.items() for mode in _MODES}
    for entry in image["visual"]:
        found[entry["picture"], entry["mode"]] = _picture(entry["outcome"])
    for number in _granite_read(image, "pictures"):
        if found[int(number), "scan"].state != READ:
            found[int(number), "scan"] = _local(found[int(number), "scan"])      # it reads the words; the visual description stays the page model's
    return found, {}, {}, {}


def _web(report):
    slots = [picture for item in report["items"] for picture in item["location"].get("pictures") or ()]
    slots.sort(key=lambda slot: slot["start_byte"])
    found = {slot["slot"]: _picture("read" if "text" in slot["outcome"] else slot["outcome"]["reason"]) for slot in slots}
    return (found, {}, {slot["slot"]: number for number, slot in enumerate(slots, 1)},
            {slot["slot"]: slot["asset_sha256"] for slot in slots if slot.get("asset_sha256")})


def read(folder, digest: str, kind: str, provenance, note_sha256: str | None) -> Outcomes | None:
    """The outcomes of the conversion that made this note, or None when they cannot be known: no receipt, one that is not the note's, or
    a note of another reader."""
    try:
        epoch = provenance.get("base_epoch", provenance["epoch"])
        data = (Path(folder) / f"{digest}.{epoch}.json").read_bytes()
        if hashlib.sha256(data).hexdigest() != provenance["comparison_receipt_sha256"]:
            return None
        report = json.loads(data)
        if ((report["source_sha256"], report["epoch"], report["unit"], report["kind"]) != (digest, epoch, provenance["unit"], kind)
                or not report["note_sha256"] == provenance["note_sha256"] == note_sha256):
            return None
        if kind in _OFFICE:
            pictures, places, numbers, digests = _office(report, kind)
        elif kind == "image":
            pictures, places, numbers, digests = _image(report)
        elif kind in _WEB:
            pictures, places, numbers, digests = _web(report)
        else:
            return None
        in_tables = tuple(map(_place, report["office"].get("in_tables") or ())) if kind == "pdf" else ()
        return Outcomes(pictures, places, numbers, report["versions"], report["status"] == "ready", in_tables, digests)
    except (OSError, KeyError, TypeError, ValueError, AttributeError, RecursionError):
        return None


def _moved(one, other) -> bool:
    return one[0] != other[0] or any(abs(a - b) > _POINT for a, b in zip(one[1], other[1], strict=True))


def _comparable(before: Outcomes | None, after: Outcomes | None) -> bool:
    return not (before is None or after is None or before.pictures.keys() != after.pictures.keys() or before.versions != after.versions
                or before.ready and not after.ready
                or any(_moved(place, after.places[number]) for number, place in before.places.items()))


def compare(before: Outcomes | None, after: Outcomes | None, cut_before: int = 0, cut_now=()) -> Verdict:
    """Whether the new conversion may take the place of the stored one. `cut_before` is how many texts the store counted as cut short;
    `cut_now` names the pictures whose text the new conversion cut short, `(number, mode)`, with None for one that is not known."""
    if not _comparable(before, after):
        return Verdict("not_comparable", 0, 0)
    gained = lost = 0
    for key, old in before.pictures.items():
        new = after.pictures[key]
        if old.state == UNREAD:
            gained += new.state != UNREAD
        elif old.state == NOTHING:
            lost += new.state == UNREAD
        else:
            lost += new.state != READ or old.page_model and not new.page_model
    known = {before.numbers.get(key, key) for key, old in before.pictures.items() if old.state == READ}
    lost += max(0, sum(number is None or number in known or (number, mode) in known for number, mode in cut_now) - cut_before)
    return Verdict("loss" if lost else None if gained else "no_gain", gained, lost)


def text_lost(before: Outcomes | None, after: Outcomes | None, same_model: bool) -> str | None:
    """Why a conversion that a person started may not take the place of the stored one: the reason for which it lacks a text that a page
    model had read. None when it may, "" when the two cannot be compared picture by picture.

    A text goes only by the owner's choice: the job, or the rule for this file, is gone (`CHOSEN`), or another model has answered. So of
    the model that read it every other reason counts; of another one only that it was away, or that it read nothing at all."""
    if not _comparable(before, after):
        return ""
    lost = [new.left for number, old in before.pictures.items() if old.page_model and (new := after.pictures[number]).left]
    counted = [left for left in lost if left not in CHOSEN]
    if not same_model and any(new.page_model for new in after.pictures.values()):
        counted = [left for left in counted if left in OUTAGE]
    return counted[0] if counted else None


# ---- the rule of a renewal ---------------------------------------------------------------------------------------------------------

class Seen(NamedTuple):
    """One picture, page, frame or place of a file, as one reading of the file left it."""
    picture: Picture
    identity: tuple | None = None      # what tells it from every other one, whichever version read it: (page, box) in a PDF, (page, ()) of a whole
                                       # page, else (the digest of its bytes, ()) or (a frame and which text, ()). None when that is not kept
    number: object = None


def seen(found: Outcomes) -> list:
    """Each picture once, also one that stands in the file several times: it has a text when it was read in one of its places."""
    best = {}
    for number, picture in found.pictures.items():
        same_in_all = found.digests.get(number, number if type(number) is tuple else None)      # every reader finds the same frames
        identity = found.places.get(number) or (None if same_in_all is None else (same_in_all, ()))
        one = Seen(picture, identity, found.numbers.get(number, number))
        key = one.identity or number
        if key not in best or (_BEST[picture.state], picture.page_model) > (_BEST[best[key].picture.state], best[key].picture.page_model):
            best[key] = one
    return list(best.values())


def _same(one: Seen, other: Seen, alike: bool) -> bool | None:
    """Whether two readings speak of one picture; None when it cannot be told. By number only when both number `alike`."""
    if one.identity is None or other.identity is None:
        return one.number == other.number if alike else None
    (place, box), (other_place, other_box) = one.identity, other.identity
    if place != other_place:
        return False
    if not (box and other_box):
        return True if box == other_box else None
    if not _moved(one.identity, other.identity):
        return True
    (l, r, b, t), (m, s, c, u) = ((*sorted(sides[::2]), *sorted(sides[1::2])) for sides in (box, other_box))
    shared = max(0, min(r, s) - max(l, m)) * max(0, min(t, u) - max(b, c))
    return None if 2 * shared > max((r - l) * (t - b), (s - m) * (u - c)) else False      # a logo is not the page that it stands on


def not_accounted(before: list, after: list, alike: bool, in_tables=(), away: str | None = None) -> str | None:
    """THE RULE OF A RENEWAL. Every text of a picture, page, frame or place (`Seen`) in the stored note is looked for in the new one, one by
    one. The first that is not accounted for keeps the stored note: its reason, or "" when the new reading does not know of it.

    1. The same picture is there: it must have a text, and what a page model had read a page model must have read again.
    2. It is not there, and the reader left it out because the table in this very place has all its words (`in_tables`): accounted for.
    3. It cannot be found again: a box that moved, or readers that keep nothing in common. Only then it is counted: a text that may be its own
       stands for it, one for each. Never one of a picture that is known to be another one, never while the page model is `away`, and not when
       a picture that may be its own has no text: one about where it stood, or any on a page that was read whole."""
    def has(new, old):
        return new.picture.state == READ and (new.picture.page_model or not old.picture.page_model)

    unmatched = None
    for old in sorted((old for old in before if old.picture.state == READ), key=lambda old: not old.picture.page_model):
        there = [new for new in after if _same(old, new, alike)]
        if there:
            if not any(has(new, old) for new in there):
                return there[0].picture.left or "text_incomplete"
        elif not any(_same(old, Seen(old.picture, place), alike) for place in in_tables):
            if away:
                return away
            if unmatched is None:      # what may be a picture that was not found again: not one that was
                unmatched = [new for new in after if not any(_same(other, new, alike) for other in before)]
            may_be = [new for new in unmatched if _same(old, new, alike) is None]
            for new in may_be:
                if not has(new, old) and new.identity and old.identity:      # in a PDF: about this place, or any on a page read whole
                    return new.picture.left or "text_incomplete"
            if (one := next((new for new in may_be if has(new, old)), None)) is None:
                return ""
            unmatched.remove(one)
    return None


def cut_now(before: list, after: list, alike: bool, cut) -> int:
    """How many of the texts that the new conversion cut short (`cut`, as in `compare`) are, or may be, of a picture that had one before."""
    had = [old for old in before if old.picture.state == READ]

    def new_one(number, mode):      # known to be a picture that had no text
        found = [new for new in after if number is not None and new.number in (number, (number, mode))]
        return bool(found) and all(_same(old, new, alike) is False for old in had for new in found)

    return sum(not new_one(number, mode) for number, mode in cut)
