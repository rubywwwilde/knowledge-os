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
from .page_gate import OUTAGE

READ, NOTHING, UNREAD = "read", "nothing", "unread"
_READ_BY_THE_PAGE_MODEL = frozenset({"read", "accepted"})
_NOTHING_FOUND = NOT_DUE | {"native_text_repeated"}
_OFFICE = frozenset({"docx", "pptx", "xlsx", "pdf"})
_WEB = frozenset({"html", "epub"})
_REPEATS = frozenset({"pptx", "xlsx"})      # the kinds whose reader gives a picture placed again no outcome of its own
_NOT_ISSUED = "not_issued"
_MODES = ("scan", "describe")               # an image's text and its visual description
_POINT = 1.0                                # PDF points: the same box, whatever the last digits of the layout model


class Picture(NamedTuple):
    state: str
    page_model: bool      # the page model read it, not the second local reader alone
    outage: bool          # nobody read it because the page model was away


class Outcomes(NamedTuple):
    pictures: dict        # number (an image: number and mode; HTML and EPUB: slot) -> Picture
    places: dict          # a PDF: number -> (page, box)
    numbers: dict         # HTML and EPUB: slot -> number, as the page reader counts them
    versions: dict
    ready: bool

    @property
    def outage(self) -> int:
        return sum(picture.outage for picture in self.pictures.values())


class Verdict(NamedTuple):
    refusal: str | None   # None: the new conversion may be published
    gained: int
    lost: int


def _picture(outcome) -> Picture:
    if outcome in _READ_BY_THE_PAGE_MODEL:
        return Picture(READ, True, False)
    if outcome in _NOTHING_FOUND:
        return Picture(NOTHING, False, False)
    return Picture(UNREAD, False, outcome in OUTAGE)


_LOCAL = Picture(READ, False, False)
_BEST = {READ: 2, NOTHING: 1, UNREAD: 0}


def _granite_read(section, key) -> set[str]:
    return {name for name, record in ((section.get("granite") or {}).get(key) or {}).items() if record["outcome"] == "read"}


def _office(report, kind):
    slots = report["office"]["slots"]
    found, places = {}, {}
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
            places[number] = (slot["page"], tuple(float(slot["bbox"][side]) for side in "ltrb"))
    for number, reason in (report["office"].get("unread") or {}).items():
        found.setdefault(int(number), _picture(reason))      # a picture the reader refused that has no slot
    if kind == "pdf":
        pages = _granite_read(report["office"], "pages")
        for item in report["items"]:
            number = item["location"].get("picture")
            if (str(item["id"]).startswith("full-page-scan:") and str(item["location"].get("page")) in pages
                    and number in found and found[number].state != READ):
                found[number] = _LOCAL
    return found, places, {}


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
            found[int(number), "scan"] = _LOCAL              # it reads the words; the visual description stays the page model's
    return found, {}, {}


def _web(report):
    slots = [picture for item in report["items"] for picture in item["location"].get("pictures") or ()]
    slots.sort(key=lambda slot: slot["start_byte"])
    found = {slot["slot"]: _picture("read" if "text" in slot["outcome"] else slot["outcome"]["reason"]) for slot in slots}
    return found, {}, {slot["slot"]: number for number, slot in enumerate(slots, 1)}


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
            pictures, places, numbers = _office(report, kind)
        elif kind == "image":
            pictures, places, numbers = _image(report)
        elif kind in _WEB:
            pictures, places, numbers = _web(report)
        else:
            return None
        return Outcomes(pictures, places, numbers, report["versions"], report["status"] == "ready")
    except (OSError, KeyError, TypeError, ValueError, AttributeError, RecursionError):
        return None


def _moved(one, other) -> bool:
    return one[0] != other[0] or any(abs(a - b) > _POINT for a, b in zip(one[1], other[1], strict=True))


def compare(before: Outcomes | None, after: Outcomes | None, cut_before: int = 0, cut_now=()) -> Verdict:
    """Whether the new conversion may take the place of the stored one. `cut_before` is how many texts the store counted as cut short;
    `cut_now` names the pictures whose text the new conversion cut short, `(number, mode)`, with None for one that is not known."""
    if (before is None or after is None or before.pictures.keys() != after.pictures.keys() or before.versions != after.versions
            or before.ready and not after.ready
            or any(_moved(place, after.places[number]) for number, place in before.places.items())):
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
