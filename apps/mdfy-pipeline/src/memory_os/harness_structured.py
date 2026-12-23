"""Bind live Docling receipts to the structured Harness and publication path."""

from math import isfinite
import re

from .converters import docling_comparison as comparison, docling_image_trial, docling_route
from .harness_validation import ValidationError


SOURCE_LIMIT = 32_768
QUOTE_LIMIT = 320


CHUNK_FAILURES = frozenset({"comparison_chunks_missing", "comparison_chunk_reference_invalid",
                           "comparison_chunk_coverage_invalid"})
RECEIPT_REASON = re.compile(r"comparison_[a-z0-9_]{1,61}")
PICTURE_LINK = re.compile(rb"!\[(?:\\.|[^\]\\])*\]\([^)\s]*\)")


class ReceiptNotReady(Exception):
    """A receipt that is not `ready` for a reason other than chunk projection (amendment 10, part 3)."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason if RECEIPT_REASON.fullmatch(reason or "") else "receipt_not_ready"


def load_receipt(item, markdown, provenance):
    """The receipt of a stored Docling base, read for every kind and checked against the base.

    A receipt of status `ready`, or one that failed only in chunk projection, is accepted: the Harness reads
    only its items, spans and digests."""
    kind, digest, epoch = item["kind"], item["sha256"], item["epoch"]
    if isinstance(provenance, dict) and "base_epoch" in provenance:
        # A describe-only epoch (SPEC-114): the receipt and the assets are those of the conversion that wrote the base.
        epoch = provenance["base_epoch"]
        if type(epoch) is not int or not 0 <= epoch < item["epoch"]:
            raise ValidationError("structured_handoff_unavailable")
    trial = comparison.listed(kind, digest) or docling_route.trial_for(kind)
    if trial is None or not isinstance(provenance, dict) or kind not in docling_route.SWITCHED:
        raise ValidationError("structured_handoff_unavailable")
    if trial.mode != docling_route.TRIAL_MODES.get(kind):
        raise ValidationError("structured_handoff_unavailable")
    unit = provenance.get("unit")
    if kind in ("html", "epub"):
        report = comparison.read_web_receipt(trial.directory, digest, epoch, unit, markdown, provenance)
    elif kind == "csv":
        report = comparison.read_csv_receipt(trial.directory, digest, epoch, unit, markdown, provenance)
    elif kind == "image":
        report = docling_image_trial.read_receipt(trial.directory, digest, epoch, unit, markdown, provenance)
    else:
        report = comparison.read_office_receipt(trial.directory, digest, epoch, unit, markdown, provenance)
    if report.get("kind", kind) != kind:
        raise ValidationError("structured_handoff_not_ready")
    if report["status"] != "ready" and report.get("reason") not in CHUNK_FAILURES:
        raise ReceiptNotReady(report.get("reason"))
    return report


def _whitespace_eligible(source, spans):
    """Amendment 10, point 1 of the correction: a span that is not eligible and holds only whitespace becomes eligible,
    and touching eligible spans merge into one. Applied here once, to every Docling mode (the `spans` of web and csv
    included). A span with content stays as it was."""
    merged = []
    for span in spans:
        eligible = span["eligible"] or not source[span["start_byte"]:span["end_byte"]].strip()
        if eligible and merged and merged[-1]["eligible"]:
            merged[-1]["end_byte"] = span["end_byte"]
        else:
            merged.append({"start_byte": span["start_byte"], "end_byte": span["end_byte"], "eligible": eligible})
    return merged


def _duplicate_readings(report):
    """The ids of the items whose text duplicates a reading of the page job (point 3 of the correction): the OCR of a
    picture the page job transcribed, on an image, and the other items of a scanned page, or the text inside a picture,
    on a PDF that has a reading for it. A picture item itself is never one. Nothing is masked on a guess."""
    items = report["items"]
    # SPEC-115: the label and the list of uncertain words that mark a local model's reading are not description
    # source on any kind: the list holds the OCR's alternatives, some of them look-alike noise.
    masked = {item["id"] for item in items if (item.get("location") or {}).get("granite_note")}
    if report.get("scan_merge") == 1:
        # New receipts already align the approved readings before rendering. Do not
        # suppress unmatched local evidence. Older receipts keep their original masks.
        masked.update(row["id"] for row in items
                      if (row.get("location") or {}).get("origin") in {"generated", "layout"})
        if report.get("kind") == "image":
            return masked
    if report.get("kind") == "image":
        scanned = {(item.get("location") or {}).get("picture") for item in items
                   if (item.get("location") or {}).get("origin") == "page_model" and (item.get("location") or {}).get("mode") == "scan"}
        for item in items:
            place = item.get("location") or {}
            # The items a local model read stand beside the OCR's as a reading to mask when the page job scan-read it.
            if ("docling_ref" in place or place.get("origin") == "granite") and place.get("picture") in scanned:
                masked.add(item["id"])
        return masked
    if report.get("kind") != "pdf":
        return masked
    slots = (report.get("office") or {}).get("slots") or []
    read = {slot.get("picture") for slot in slots if slot.get("outcome") == "read"}
    pictures = {item["id"] for item in items
                if item["kind"] == "picture" and (item.get("location") or {}).get("picture") in read}
    scanned_pages = {(item.get("location") or {}).get("page") for item in items
                     if item["kind"] == "picture" and item["id"].startswith("full-page-scan:")
                     and not item["location"].get("scan_asset")
                     and (item.get("location") or {}).get("picture") in read}
    for item in items:
        if item["kind"] == "picture":
            continue
        place = item.get("location") or {}
        picture = place.get("picture")
        if place.get("page") in scanned_pages or (isinstance(picture, str) and picture in pictures):
            masked.add(item["id"])
    return masked


def source_spans(source, report):
    kind = report.get("kind")
    if kind in ("html", "epub"):
        return _whitespace_eligible(source, report["web"]["spans"])
    if "csv" in report:
        return _whitespace_eligible(source, report["csv"]["spans"])
    # The PDF receiver may use native text and local OCR. Rendered asset labels
    # and paths are local data. Keep their bytes in the canonical publication.
    # A picture's own link is not eligible; the reading that follows it is (amendment 10, part 3), and an
    # inline picture's link inside a Word paragraph is masked the same way.
    spans = []
    cursor = 0
    duplicates = _duplicate_readings(report)

    def add(start, end, eligible):
        if start < end:
            spans.append({"start_byte": start, "end_byte": end, "eligible": eligible})

    for item in report["items"]:
        a, b = item["start_byte"], item["end_byte"]
        if not cursor <= a < b <= len(source):
            raise ValidationError("structured_item_ranges")
        add(cursor, a, False)
        if item["kind"] == "picture":
            link = PICTURE_LINK.match(source, a, b)
            # A picture with no link (its image is not kept) is a line of words: only that line is masked, and the reading
            # that follows the blank line stays eligible.
            end = link.end() if link else (source.find(b"\n\n", a, b) if source.find(b"\n\n", a, b) >= 0 else b)
            add(a, end, False)
            add(end, b, True)
        elif item["id"] in duplicates:
            add(a, b, False)
        else:
            masks = sorted((slot["start_byte"], slot["end_byte"])
                           for slot in item.get("location", {}).get("placements", []))
            position = a
            for start, end in masks:
                if not position <= start < end <= b:
                    raise ValidationError("structured_item_ranges")
                add(position, start, True)
                add(start, end, False)
                position = end
            add(position, b, True)
        cursor = b
    add(cursor, len(source), False)
    return _whitespace_eligible(source, spans)












def publication_map(report):
    """Project established PDF rectangles into Search's top-left point wire format."""
    items = []
    for record in report["items"]:
        location = dict(record["location"])
        bounds = location.get("bbox")
        if report["kind"] == "pdf" and isinstance(bounds, dict):
            width, height = location.get("page_width"), location.get("page_height")
            left, top, right, bottom = (bounds.get(k) for k in ("l", "t", "r", "b"))
            if (all(type(x) in (int, float) and isfinite(x) for x in (width, height, left, top, right, bottom))
                    and bounds.get("coord_origin") in {"BOTTOMLEFT", "TOPLEFT"}):
                if bounds["coord_origin"] == "BOTTOMLEFT":
                    top, bottom = height - top, height - bottom
                location["bbox"] = {"origin": "top_left", "unit": "pt", "left": left, "top": top,
                                    "right": right, "bottom": bottom, "page_width": width, "page_height": height}
        items.append({**record, "location": location})
    return {**report, "items": items}
