"""Standalone image comparison. Only the guarded decoder receives original containers.

The isolated worker loads this file by path, with its own pinned dependencies. Imports
from the service package are confined to parent-side functions.
"""

import hashlib
import json
import math
import os
import re
import struct
import tempfile
from dataclasses import dataclass
from pathlib import Path
from time import monotonic
from urllib.parse import urlsplit


MODE = "local-image"
UNIT_LIMIT = 16
STAGING_MIB = 16
STAGING_LIMIT = STAGING_MIB * 1024**2
RASTER_EDGE = 5200
RASTER_AREA = 16_000_000
RASTER_BYTES = 300_000_000
SECONDS = 240  # the default of `MEMORY_OS_DOCLING_TIMEOUT_SECONDS`; the attempt reads the setting
PINS = {"docling": "2.99.0", "docling-core": "2.82.0",
        "tokenizer_sha256": "21106b6d7dab2952c1d496fb21d5dc9db75c28ed361a05f5020bbba27810dd08"}
# Fingerprint of the verified local IMAGE probe's package, revision and weight manifest.
LAYOUT_OCR = "8e8d05286a50f01178e9c5d76180a79ff138f9b9cb11887c1779c2ad9d415dad"
PNG = b"\x89PNG\r\n\x1a\n"
# SPEC-121: the worker's counts of the lines it recovered from a table and the words it could not (reply metrics)
TABLE_TEXT_LABEL = "Lines read inside the table above that could not be placed in its cells:"
SUPPLEMENT_LABELS = {"title", "section_header", "caption", "text", "list_item"}
TABLE_TEXT_COUNTS = ("table_text_recovered", "table_text_dropped", "table_text_tables")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def _render(side, milli):
    """The pixels of a side rendered at a scale of `milli` thousandths, rounded up, in whole numbers."""
    return (side * milli + 999) // 1000


def _fits(width, height, milli):
    w, h = _render(width, milli), _render(height, milli)
    return max(w, h) <= RASTER_EDGE and w * h <= RASTER_AREA


def _inside(width, height, milli):
    """No box can pass the frame's edge (SPEC-118 part 1.1): Docling's image backend renders `round(side * s)` pixels,
    RapidOCR clips its boxes to that render and Docling divides them by `s`, in floating point as the worker does."""
    scale = milli / 1000
    return all(round(side * scale) / scale <= side for side in (width, height))


def ocr_scale_milli(width, height):
    """SPEC-118 part 1: the scale of the frame's OCR render in thousandths. 3000 when its render at 3 fits the raster
    limit, else the largest below 3000 whose render fits and keeps every box inside the frame; at least 2000, or the
    frame is refused (`comparison_image_raster_limit`). The host and the worker both run this function."""
    if not all(type(n) is int and n > 0 for n in (width, height)):
        raise ValueError("comparison_image_raster_limit")
    if _fits(width, height, 3000):
        return 3000
    milli = min(2999, RASTER_EDGE * 1000 // max(width, height),
                int(1000 * math.sqrt(RASTER_AREA / (width * height))) + 2)
    while milli >= 2000:
        if _fits(width, height, milli) and _inside(width, height, milli):
            return milli
        milli -= 1
    raise ValueError("comparison_image_raster_limit")


def raster_bytes(width, height):
    """Bound one serial worker's full-frame and crop/copy buffers in four-byte pixels.

    Each scale budgets both its backing image and one simultaneous full-sized copy: the layout model's (1), the
    picture crops' (2) and the OCR's (`ocr_scale_milli`). The charge is one frame's: the frames of a file are read by
    one worker process each, one after another (SPEC-118 part 6.1).
    """
    milli = ocr_scale_milli(width, height)   # refuses a frame that does not fit at scale 2
    size = 0
    for scale in (1000, 2000, milli):
        if not _fits(width, height, scale):
            raise ValueError("comparison_image_raster_limit")
        size += _render(width, scale) * _render(height, scale) * 4 * 2
    if size > RASTER_BYTES:
        raise ValueError("comparison_image_raster_limit")
    return size


def pixel_box(box, normalized, displayed):
    """Convert the actual Docling box to half-open pixel edges in both displayed spaces."""
    w, h = normalized
    left, top, right, bottom = (box[k] for k in ("l", "t", "r", "b"))
    if not all(type(v) in (int, float) and math.isfinite(v) for v in (left, top, right, bottom)):
        raise ValueError("comparison_image_geometry_invalid")
    if box["coord_origin"] == "BOTTOMLEFT":
        top, bottom = h - top, h - bottom
    elif box["coord_origin"] != "TOPLEFT":
        raise ValueError("comparison_image_geometry_invalid")
    if not (0 <= left < right <= w and 0 <= top < bottom <= h):
        raise ValueError("comparison_image_geometry_invalid")
    def edges(out_w, out_h):
        return [math.floor(left * out_w / w), math.floor(top * out_h / h),
                math.ceil(right * out_w / w), math.ceil(bottom * out_h / h)]
    return {"normalized_box": edges(w, h), "displayed_box": edges(*displayed)}


def set_ocr_scale(converter, worker, scale):
    """SPEC-118 part 2.1: Docling's RapidOCR model renders the whole frame at a scale it sets to 3 in its constructor
    (no option reaches it) and divides its boxes by the same scale. Build the image pipeline, check that it is the one
    the pinned runtime builds, and set that attribute. Anything else ends the worker before it converts."""
    from docling.datamodel.base_models import InputFormat
    from docling.models.stages.ocr.rapid_ocr_model import RapidOcrModel
    from docling.pipeline.standard_pdf_pipeline import StandardPdfPipeline

    converter.initialize_pipeline(InputFormat.IMAGE)
    pipelines = list(converter.initialized_pipelines.values())
    if len(pipelines) != 1 or type(pipelines[0]) is not StandardPdfPipeline:
        raise worker.WorkerError("image-ocr-scale-unavailable")
    model = getattr(pipelines[0], "ocr_model", None)
    if type(model) is not RapidOcrModel or getattr(model, "scale", None) != 3:
        raise worker.WorkerError("image-ocr-scale-unavailable")
    model.scale = scale


def extract_png(source, worker):
    """Run only in the structured, network-denied child. No model role is available."""
    from docling.datamodel.base_models import InputFormat
    from docling.document_converter import DocumentConverter, ImageFormatOption
    from docling_core.types.doc import PictureItem, TableItem, TextItem

    if len(source) > 4 * 1024**2 or source[:8] != PNG or source[12:16] != b"IHDR":
        raise worker.WorkerError("image-input-invalid")
    width, height = struct.unpack(">II", source[16:24])
    raster_bytes(width, height)
    milli = ocr_scale_milli(width, height)
    tokenizer, versions = worker.worker_versions()
    with tempfile.TemporaryDirectory() as assets:
        pins = {}
        options = worker.pdf_options(Path(assets), pins).pipeline_options
        if (sha(json.dumps(pins, sort_keys=True, separators=(",", ":")).encode()) != LAYOUT_OCR or
                any(versions.get(k) != v for k, v in PINS.items())):
            raise worker.WorkerError("image-version-mismatch")
        versions.update(pins)
        worker.give_flat_lines_their_height()
        converter = DocumentConverter(allowed_formats=[InputFormat.IMAGE], format_options={
            InputFormat.IMAGE: ImageFormatOption(pipeline_options=options)})
        if milli < 3000:
            set_ocr_scale(converter, worker, milli / 1000)
        result = worker.convert_document(converter, "png", source)
        if len(result.pages) != 1:
            raise worker.WorkerError("image-page-invalid")
        page = result.pages[0]
        if (page.page_no, page.size.width, page.size.height) != (1, width, height):
            raise worker.WorkerError("image-page-invalid")
        # SPEC-121 part 1: the lines the table model left out become texts right after their table.
        recovery = worker.recover_table_text(result.document, result.pages)
        items, losses = [], []
        for item in worker.docling_items(result.document):
            if len(items) >= worker.ITEM_LIMIT:
                raise worker.WorkerError("item-limit")
            location = worker.location_of(item, "image")
            if len(item.prov) != 1 or location.get("page") != 1:
                raise worker.WorkerError("image-provenance-invalid")
            pixel_box(location["bbox"], (width, height), (width, height))
            record = {"id": item.self_ref, "label": item.label.value, "location": location}
            if isinstance(item, TextItem) and item.text.strip():
                record.update(kind="paragraph", text=item.text)
                if item.self_ref in recovery["lines"]:
                    record["table_text_for"] = recovery["lines"][item.self_ref]
                if worker.enclosing_picture(item, result.document):
                    record["in_picture"] = True
            elif isinstance(item, PictureItem):
                record.update(kind="region")
            elif isinstance(item, TableItem):
                rows = worker.table_rows(item.data, losses, item.self_ref)
                if not rows or losses:
                    raise worker.WorkerError("image-table-unresolved")
                record.update(kind="table", rows=rows)
            else:
                raise worker.WorkerError("image-item-unresolved")
            items.append(record)
        chunks = list(worker.chunk_references(result.document, worker.hybrid_chunker(tokenizer)))
        if len(chunks) > worker.ITEM_LIMIT:
            raise worker.WorkerError("chunk-limit")
        # SPEC-121 part 2: a heading, an owned caption or a text in a picture that no chunk names is a supplement.
        marks = worker.image_supplements(result.document, {ref for chunk in chunks for ref in chunk})
        for record in items:
            if record["id"] in marks:
                record["supplement"] = True
        metrics = {"transport_sha256": sha(source), "dimensions": [width, height],
                   "ocr_cells": sum(c.from_ocr for c in page.cells), "ocr_scale_milli": milli}
        # Part 1.8: counts, each only when above 0.
        counts = {"table_text_recovered": len(recovery["lines"]),
                  "table_text_dropped": sum(t["dropped"] for t in recovery["tables"]),
                  "table_text_tables": len(recovery["tables"])}
        metrics.update({key: number for key, number in counts.items() if number})
        return {"items": items, "chunks": chunks, "versions": versions, "metrics": metrics}


@dataclass(frozen=True)
class Frame:
    """Immutable source, attempt and normalized PNG binding in the service process."""
    source: str
    epoch: int
    unit: str
    picture: int
    pixel_sha: str
    normalized: object


def verified_frame(frame, key, ordinal):
    png = frame.normalized
    if ((frame.source, frame.epoch, frame.unit) != key or frame.picture != ordinal or
            (png.source_key, png.unit) != (key[0], ordinal) or png.media_type != "image/png" or
            sha(png.data) != frame.pixel_sha or png.data[:8] != PNG or png.data[12:16] != b"IHDR" or
            len(png.data) < 24 or struct.unpack(">II", png.data[16:24]) != (png.width, png.height)):
        raise ValueError("comparison_image_binding_invalid")
    return png


def trial_allowed(roles, digest):
    """Check source restrictions before consulting the candidate manifest."""
    from ..model_roles import text_limit_of
    if roles.allowed_digest is not None or roles.allowed_pages or text_limit_of(roles, digest) is not None:
        return False
    if roles.policy is None:
        return True
    if roles.policy.layer != "synthetic":
        return False
    page = roles.page_role
    if page is None:
        return True
    decision = roles.policy.decide(page.provider, "pages", page.name, digest)
    return decision.allowed and decision.pages is None


def check_recipient(role):
    """An in-process/loopback recording role or the active synthetic Flash route."""
    if role is None:
        return
    address = urlsplit(role.endpoint)
    if address.scheme in {"http", "https"} and address.hostname in {"127.0.0.1", "::1"}:
        return
    options = (role.request or {}).get("provider", {})
    route = ["wafer", "deepinfra"]
    if (role.endpoint.rstrip("/") != "https://openrouter.ai/api/v1" or
            role.name != "deepseek/deepseek-v4.1-flash" or options.get("order") != route or
            options.get("only") != route or options.get("allow_fallbacks") is not False):
        from .docling_comparison import ComparisonError
        raise ComparisonError("configure", "comparison_image_recipient_invalid")


def limit_words(reason):
    """What a note says of the limit that left frames unread (SPEC-118 part 6.4); the time names no seconds."""
    return {"frame_limit": f"frame limit {UNIT_LIMIT}",
            "frame_bytes_limit": f"the file's pages are too large to read together ({STAGING_MIB} MiB)",
            "frame_time_limit": "time limit"}[reason]


def limit_line(numbers, reason):
    """"Pictures 17\u201320 not read: frame limit 16." for the frames a limit left unread (one frame: "Picture 20 ...")."""
    head = f"Pictures {min(numbers)}\u2013{max(numbers)}" if len(numbers) > 1 else f"Picture {numbers[0]}"
    return f"{head} not read: {limit_words(reason)}."


class Limits:
    """What kept frames of a file out of the reading (SPEC-118 part 6): `left_out` maps a frame's number to the limit that
    left it unread (`frame_limit`, `frame_bytes_limit` or `frame_time_limit`), `raster` holds the frames whose own raster
    charge did not fit (shown unread, `picture_limit`)."""

    def __init__(self):
        self.left_out, self.raster = {}, set()

    def group(self):
        """`[(reason, [numbers])]` in the order of each reason's first frame."""
        groups = {}
        for number in sorted(self.left_out):
            groups.setdefault(self.left_out[number], []).append(number)
        return sorted(groups.items(), key=lambda entry: entry[1][0])

    def runs(self):
        """`[(reason, [numbers])]` with each reason's numbers split where a frame between them is not left out by it (a
        frame the normalizer refused has its own section): a line or a receipt range never names such a frame."""
        found = []
        for reason, numbers in self.group():
            run = [numbers[0]]
            for number in numbers[1:]:
                if number == run[-1] + 1:
                    run.append(number)
                else:
                    found.append((reason, run))
                    run = [number]
            found.append((reason, run))
        return found


def stage_frames(source, key, session, trace, reading_end):
    """Inspect the file and normalize its frames in order, up to the frame limit, the size limit and the reading end.

    Returns `(info, frames, unread, limits)`: the staged frames by number, the units a size limit or the normalizer
    refused with their reasons, and the frames left out by a limit (`Limits`). Each frame's raster charge is its own
    (part 6.1); a frame that does not fit is shown unread. Raises only for a file refused as a whole."""
    from .. import visual_input as visual
    from .docling_comparison import ComparisonError
    if not source:
        raise ComparisonError("unsupported", "empty_source")
    info = visual.inspect_picture(source)
    if isinstance(info, visual.PictureRefusal):
        trace(9, "PICTURE_REFUSED", stage="inspect", reason=info.reason, limit_kind=info.limit or "-")
        raise ComparisonError("unsupported" if info.reason == "picture_unsupported" else "inspect", info.reason)
    trace(8, "PICTURE_INSPECTED", format=info.picture_format, units=len(info.units),
          frames_ignored=info.frames_ignored, captured=int(bool(info.captured_at)))
    frames, unread, limits = {}, {}, Limits()
    size = staged = 0
    units = list(info.units)
    stopped = None
    for index, unit in enumerate(units[:UNIT_LIMIT]):
        if monotonic() >= reading_end:
            stopped = index, "frame_time_limit"
            break
        png = visual.normalize_picture(source, unit=unit.ordinal, session=session)
        if isinstance(png, visual.PictureRefusal):
            unread[unit.ordinal] = png.reason
            trace(9, "PICTURE_REFUSED", stage="normalize", picture=unit.ordinal, reason=png.reason)
            continue
        try:
            charge = raster_bytes(png.width, png.height)
        except ValueError:
            unread[unit.ordinal] = "picture_limit"
            limits.raster.add(unit.ordinal)
            trace(9, "PICTURE_REFUSED", stage="raster", picture=unit.ordinal, reason="picture_limit")
            continue
        if staged + len(png.data) > STAGING_LIMIT:
            stopped = index, "frame_bytes_limit"
            break
        size += charge
        staged += len(png.data)
        frame = Frame(*key, unit.ordinal, sha(png.data), png)
        verified_frame(frame, key, unit.ordinal)
        frames[unit.ordinal] = frame
        trace(8, "PICTURE_NORMALIZED", picture=unit.ordinal, width=png.width, height=png.height,
              bytes_count=len(png.data), pixel_sha256=frame.pixel_sha)
    if stopped is not None:
        index, reason = stopped
        left = units[index:UNIT_LIMIT]
        limits.left_out.update(dict.fromkeys((u.ordinal for u in left), reason))
        if reason == "frame_bytes_limit":   # the time limit is told once, by `prepare`, with the frames its workers meet
            trace(9, "PICTURE_FRAMES_NOT_READ", first_picture=left[0].ordinal, pictures=len(left), reason=reason)
    if len(units) > UNIT_LIMIT:
        limits.left_out.update(dict.fromkeys((u.ordinal for u in units[UNIT_LIMIT:]), "frame_limit"))
        trace(9, "PICTURE_FRAMES_NOT_READ", first_picture=units[UNIT_LIMIT].ordinal, pictures=len(units) - UNIT_LIMIT,
              reason="frame_limit")
    trace(8, "DOCLING_IMAGE_PREFLIGHT", workers_at_once=1, units=len(frames),
          raster_bytes=size, staged_bytes=staged)
    scaled = [f.normalized for f in frames.values() if ocr_scale_milli(f.normalized.width, f.normalized.height) < 3000]
    if scaled:
        smallest = min(ocr_scale_milli(png.width, png.height) for png in scaled)
        trace(8, "PICTURE_OCR_SCALED", pictures=len(scaled), smallest_scale=f"{smallest / 1000:.3f}",
              largest_side_px=max(max(png.width, png.height) for png in scaled))
    return info, frames, unread, limits


def note_unread_pictures(frames, readings, ledger, no_text=(), local=()):
    """Count a picture that nothing read, as the earlier reader does (SPEC-090): by the reason of its scan, or, for a
    frame with no text (SPEC-118 part 4), `no_ocr`, whatever the page job said. An outage of the page model comes before both (SPEC-327,
    B2): nobody has looked at that frame, or its words were read and its visual description was not, and it is read when the model is
    back. So does a setting that kept the frame from the model (SPEC-339). `local` holds the frames whose words the second local reader
    read. One count per frame, one call, after the last render."""
    from ..not_run import note_not_run
    from ..page_gate import OUTAGE, SETTINGS
    refused = {(entry["picture"], entry["mode"]): entry["outcome"] for entry in ledger}
    for ordinal in frames:
        scan, describe = refused.get((ordinal, "scan")), refused.get((ordinal, "describe"))
        if scan in OUTAGE | SETTINGS and ordinal not in local:
            note_not_run(scan)
        elif describe in OUTAGE:
            note_not_run(describe)
        elif ordinal in no_text:
            note_not_run("no_ocr")
        elif (ordinal, "scan") not in readings and (ordinal, "describe") not in readings:
            note_not_run(scan or "no_ocr")


def read_units(frames, key, roles, session, confirm, trace, reading_end=None):
    """One session owns scan memory. Both modes receive the original unit's full PNG.

    No request is sent after `reading_end` (SPEC-118 part 6.3): a frame not reached is recorded `model_budget`."""
    from .. import visual_input as visual
    from ..language import language_hint
    readings, ledger = {}, []
    transport = session._read
    dispatch_errors = []

    def guarded_read(ordinal, png, mode, **options):
        # The start trace can precede dispatch. Fence at the call itself.
        try:
            confirm()
            vetted = verified_frame(frames[ordinal], key, ordinal)
            if png != vetted.data or mode not in {"scan", "describe"}:
                raise ValueError("comparison_image_binding_invalid")
        except Exception as error:
            dispatch_errors.append(error)
            raise
        return transport(ordinal, png, mode, **options)

    guarded_read.transcription_digest = transport.transcription_digest
    guarded_read.default_language = transport.default_language
    session._read = guarded_read
    for mode in ("scan", "describe"):
        for ordinal, frame in frames.items():
            first = readings.get((ordinal, "scan"))
            context = first.text if mode == "describe" and first else None
            refusal = session.admit("picture", ordinal, mode, decoded=True)
            if refusal:
                ledger.append({"picture": ordinal, "mode": mode, "outcome": refusal.reason})
                continue
            if reading_end is not None and monotonic() >= reading_end:
                session.record("model_budget", ordinal, mode)
                ledger.append({"picture": ordinal, "mode": mode, "outcome": "model_budget"})
                continue
            confirm()
            png = verified_frame(frame, key, ordinal)
            # The transport remembers its own scan response. Attach it only when
            # the bytes match the text the higher-level visual validator accepted.
            if context and session._read.transcription_digest(ordinal) != sha(context.encode()):
                context = None
            lang = (language_hint(context) if context else None) or roles.visual_language
            calls = session.requests
            result = visual.read_visual("picture", ordinal, png, "", session, trace, mode=mode,
                                        language=lang, transcription=context, use_transcription=bool(context))
            if dispatch_errors:
                raise dispatch_errors[0]
            accepted = isinstance(result, visual.VisualReading)
            if accepted:
                readings[ordinal, mode] = result
            ledger.append({"picture": ordinal, "mode": mode, "outcome": "accepted" if accepted else result.reason,
                           "pixel_sha256": frame.pixel_sha, "dimensions": [png.width, png.height],
                           "media_type": png.media_type, "context_sha256": sha(context.encode()) if context else None,
                           "requests": session.requests - calls})
    session.summarize(trace)
    return readings, ledger


def table_text_label(row):
    """The generated line `unit_items` puts before the lines of a table that the table model left out."""
    return row["location"].get("origin") == "generated" and "table_text_for" in row["location"]


def unit_items(unit, frame, reply):
    """Scope worker-local refs before combining documents. Regions are local only."""
    from .docling_comparison import ComparisonError
    n = unit.ordinal
    prefix = f"picture-{n}/"
    items = [{"id": prefix + "heading", "kind": "heading", "level": 2, "text": f"Picture {n}",
              "location": {"picture": n, "origin": "generated"}, "supplement": True}]
    proposals = []
    if reply is None:
        return items, proposals
    png = frame.normalized
    norm, display = (png.width, png.height), (unit.width, unit.height)
    metrics = reply["metrics"]
    if any(key in metrics and (type(metrics[key]) is not int or metrics[key] < 0) for key in TABLE_TEXT_COUNTS):
        raise ComparisonError("worker", "comparison_image_binding_invalid")
    if (metrics.get("table_text_recovered") or metrics.get("table_text_dropped")) and not metrics.get("table_text_tables"):
        raise ComparisonError("worker", "comparison_image_binding_invalid")
    if (metrics.get("transport_sha256") != frame.pixel_sha or metrics.get("dimensions") != list(norm)
            or type(metrics.get("ocr_scale_milli")) is not int or metrics["ocr_scale_milli"] != ocr_scale_milli(*norm)):
        raise ComparisonError("worker", "comparison_image_binding_invalid")
    identifiers, labelled = set(), set()
    for row in reply["items"]:
        ref = row["id"]
        if not isinstance(ref, str) or not re.fullmatch(r"#/(?:texts|tables|pictures)/[0-9]+", ref) or ref in identifiers:
            raise ComparisonError("worker", "comparison_image_ref_invalid")
        identifiers.add(ref)
        place, kind = row["location"], row["kind"]
        if place.get("page") != 1 or "regions" in place:
            raise ComparisonError("worker", "comparison_image_geometry_invalid")
        try:
            boxes = pixel_box(place["bbox"], norm, display)
        except (ValueError, TypeError, KeyError, OverflowError):
            raise ComparisonError("worker", "comparison_image_geometry_invalid") from None
        region = kind == "region"
        if kind not in {"paragraph", "table", "region"} or type(row.get("supplement", False)) is not bool:
            raise ComparisonError("worker", "comparison_image_item_invalid")
        # SPEC-121 part 2: only a heading, a caption or a text in a picture (whatever its label: a footnote, a formula) is a
        # supplement; a table row, a line recovered from a table, or another label outside a picture that claims it is a worker fault
        if row.get("supplement") is True and kind != "region" and (
                kind == "table" or row.get("table_text_for") is not None
                or (row.get("label") not in SUPPLEMENT_LABELS and row.get("in_picture") is not True)):
            raise ComparisonError("worker", "comparison_image_item_invalid")
        location = {"picture": n, "docling_ref": ref, "page": 1, "bbox": place["bbox"], **boxes,
                    "origin": "layout" if region else "ocr", "pixel_sha256": frame.pixel_sha}
        item = {"id": prefix + ref, "kind": "paragraph" if region else kind, "location": location}
        if region:
            item.update(text=f"Figure in picture {n}", supplement=True)
        elif kind == "table":
            item["rows"] = row["rows"]
        else:
            item["text"] = row["text"]
            if row.get("table_text_for") is not None:
                owner = row["table_text_for"]
                if not isinstance(owner, str):
                    raise ComparisonError("worker", "comparison_image_ref_invalid")
                location["table_text_for"] = prefix + owner
                if owner not in labelled:
                    labelled.add(owner)
                    items.append({"id": f"{prefix}{owner}:table-text", "kind": "paragraph", "text": TABLE_TEXT_LABEL,
                                  "location": {"picture": n, "origin": "generated", "table_text_for": prefix + owner,
                                               # as the lines it labels carry one: the Harness masks both together
                                               "docling_ref": f"{owner}:table-text"},
                                  "supplement": True})
        if row.get("supplement") is True and not region:
            item["supplement"] = True
        items.append(item)
    tables = {row["id"] for row in reply["items"] if row["kind"] == "table"}
    if any(not isinstance(row["table_text_for"], str) or row["table_text_for"] not in tables
           for row in reply["items"] if row.get("table_text_for") is not None):
        raise ComparisonError("worker", "comparison_image_ref_invalid")
    for group in reply["chunks"]:
        if not isinstance(group, list) or any(ref not in identifiers for ref in group):
            raise ComparisonError("worker", "comparison_image_chunk_invalid")
        if group:
            proposals.append([prefix + ref for ref in group])
    return items, proposals


def picture_locator(ordinal, normalized, displayed, pixel_sha):
    """SPEC-115: a box on Granite's 512 grid to the item's location, in the frame's own pixels (`pixel_box`)."""
    width, height = normalized

    def locate(box):
        left, top, right, bottom = box
        bbox = {"l": left * width / 512, "t": top * height / 512, "r": right * width / 512,
                "b": bottom * height / 512, "coord_origin": "TOPLEFT"}
        return {"picture": ordinal, "page": 1, "bbox": bbox, **pixel_box(bbox, normalized, displayed),
                "origin": "granite", "pixel_sha256": pixel_sha}
    return locate


def prepare(trial, path, digest, epoch, unit, roles, trace, *, confirm_attempt, deadline=None):
    """Produce the base note and a receipt bound to the store's current conversion unit.

    confirm_attempt() checks the current store epoch/unit, raising when superseded.
    A read-only receipt replay has no worker, role or access to the source path.
    """
    from .. import visual_input as visual
    from ..notes import MAX_MARKDOWN_BYTES, render_note
    from ..reader import MAX_SOURCE_BYTES, check_source_identity
    from . import docling_comparison as common, granite_route
    from .docling_input import read_verified_input

    if trial.mode != MODE or not isinstance(unit, str) or not unit or not callable(confirm_attempt):
        raise common.ComparisonError("configure", "comparison_image_attempt_invalid")
    if not trial.default:
        # These guards belong to a trial-listed digest. The default route sends a picture only to the page job,
        # under the same egress rules as the earlier readers (SPEC-090).
        if (not trial_allowed(roles, digest) or roles.whisper or
                roles.page_role is not None and roles.policy is None):
            raise common.ComparisonError("configure", "comparison_image_policy_invalid")
        check_recipient(roles.page_role)
    key = digest, epoch, unit
    from . import docling_route  # parent side only: the worker runs this file by path, so no relative import at the top

    deadline = min(deadline if deadline is not None else float("inf"), monotonic() + docling_route.timeout_seconds())
    # SPEC-118 part 6.2: the reading stops 20 s before the attempt's deadline, the margin Granite keeps, for composing
    # and writing the note. No frame is staged, no worker started and no page-model request sent after it.
    reading_end = deadline - granite_route.GRANITE_DEADLINE_MARGIN
    profile = os.environ.get("MEMORY_OS_DSH_PROFILE") is not None
    source, identity = read_verified_input(path, digest, MAX_SOURCE_BYTES, limit_reason="source_limit")

    def confirm():
        # Identity only: the time is the reading end's business, so a file whose frames were read is never turned into a
        # timeout by composing it (part 6.3).
        try:
            confirm_attempt()
        except RuntimeError:
            raise common.ComparisonError("identity", "comparison_image_obsolete_unit") from None
        check_source_identity(path, identity)

    confirm()
    session = visual.open_visual_session(roles, digest)
    info, frames, unread, limits = stage_frames(source, key, session, trace, reading_end)
    left_out = limits.left_out
    if profile and not frames and unread and not left_out and not limits.raster:
        # Part 7.4, under the profile only (without it the note is published as before, with each frame's line): every
        # unit was refused by the normalizer, so nothing can be read: a refusal of the whole file, with the first
        # refused unit's reason.
        raise common.ComparisonError("inspect", unread[min(unread)])
    first = info.units[0].ordinal
    replies, read_frames, pixels, versions = {}, {}, {}, {}
    table_text = dict.fromkeys(("pictures", *TABLE_TEXT_COUNTS), 0)
    worker_ms = starts = 0
    killed = None
    stopped = False
    for original in info.units:
        ordinal = original.ordinal
        confirm()
        frame = frames.get(ordinal)
        if frame is None:
            continue
        if stopped or monotonic() >= reading_end:
            stopped = True
            left_out[ordinal] = "frame_time_limit"
            continue
        png = verified_frame(frame, key, ordinal)
        started = monotonic()
        trace(8, "DOCLING_COMPARISON_IMAGE_WORKER", picture=ordinal, pixel_sha256=frame.pixel_sha)
        starts += 1
        try:
            reply = common.read_worker(trial, "image", png.data, deadline=reading_end)
        except common.ComparisonError as error:
            if error.reason != "comparison_worker_timeout":
                raise
            # A worker killed at its limit or at the reading end: this frame and every later one are left out (6.2).
            killed, stopped = error, True
            left_out[ordinal] = "frame_time_limit"
            worker_ms += int((monotonic() - started) * 1000)
            continue
        worker_ms += int((monotonic() - started) * 1000)
        if (any(reply["versions"].get(k) != v for k, v in PINS.items())
                or versions and reply["versions"] != versions):
            raise common.ComparisonError("worker", "comparison_image_version_mismatch")
        versions = reply["versions"]
        replies[ordinal] = reply
        read_frames[ordinal] = frame
        pixels[str(ordinal)] = {"sha256": frame.pixel_sha, "normalized": [png.width, png.height],
                                "displayed": [original.width, original.height],
                                "space": "top-left-displayed-after-exif", "steps": png.steps,
                                "ocr_cells": reply["metrics"]["ocr_cells"]}
        milli = ocr_scale_milli(png.width, png.height)
        if milli < 3000:
            pixels[str(ordinal)]["ocr_scale"] = milli / 1000
        # SPEC-121 part 1.8: the worker's counts, whether or not Granite then replaces the OCR items
        for count in ("table_text_recovered", "table_text_dropped"):
            if reply["metrics"].get(count):
                pixels[str(ordinal)][count] = reply["metrics"][count]
        if reply["metrics"].get("table_text_tables"):
            table_text["pictures"] += 1
            for count in TABLE_TEXT_COUNTS:
                table_text[count] += reply["metrics"].get(count, 0)
    time_left = [n for n, why in left_out.items() if why == "frame_time_limit"]
    if time_left:
        trace(9, "PICTURE_FRAMES_NOT_READ", first_picture=min(time_left), pictures=len(time_left),
              reason="frame_time_limit")
    # SPEC-090's rule for a file of which nothing was read: the first frame stopped by the time or its own charge.
    nothing_read = not read_frames and (first in limits.raster or "frame_time_limit" in left_out.values())
    if nothing_read and not profile:
        if first in limits.raster:
            raise common.ComparisonError("scope", "comparison_image_raster_limit")
        raise killed or common.ComparisonError("scope", "comparison_image_timeout")
    stopped_first = nothing_read and left_out.get(first) == "frame_time_limit"
    sections, proposals = {}, []
    missing_proposals = False
    missing_ordinals = set()
    for original in info.units:
        ordinal = original.ordinal
        if ordinal in left_out and not (ordinal == first and stopped_first):
            continue   # a frame a limit left out has no section of its own: the note names it in a line (part 6.4)
        blocks, groups = unit_items(original, read_frames.get(ordinal), replies.get(ordinal))
        reply = replies.get(ordinal)
        # Part 2: a picture is missing its chunks only when it has a row that is not a supplement and no chunk names a row
        if reply and reply["items"] and not groups and any(not row.get("supplement") for row in blocks):
            missing_proposals = True
            missing_ordinals.add(ordinal)
        sections[ordinal] = blocks
        proposals.extend(groups)
    trace(8, "DOCLING_COMPARISON_EXTRACTED", items=len(read_frames), duration_ms=worker_ms)
    if table_text["pictures"]:
        trace(8, "DOCLING_TABLE_TEXT_RECOVERED", kind="image", pictures=table_text["pictures"],
              tables=table_text["table_text_tables"], lines=table_text["table_text_recovered"],
              dropped=table_text["table_text_dropped"])
    confirm()
    name = f"{digest}.{epoch}"
    def render(sections):
        return common.render([row for rows in sections.values() for row in rows], name + ".assets")[:2]

    local_body, _ = render(sections)
    reserved = "mdfy-v3-0-" in local_body or bool(common.TEXT_MARKER.search(local_body))
    readings, ledger = (({}, []) if reserved
                        else read_units(read_frames, key, roles, session, confirm, trace, reading_end))
    # SPEC-115: Granite reads the pictures in which the OCR found text, after the page model, before the last render.
    granite, local = None, {}
    if not reserved and trial.default and granite_route.active() is not None:
        displayed = {u.ordinal: (u.width, u.height) for u in info.units}
        candidates, admitted = [], 0
        for ordinal, frame in read_frames.items():
            if pixels.get(str(ordinal), {}).get("ocr_cells", 0) < 1:
                continue
            admitted += 1
            png = verified_frame(frame, key, ordinal)
            candidates.append(granite_route.Candidate(
                key=f"i{ordinal}", unit="picture", ordinal=ordinal, png=png.data, size=(png.width, png.height),
                ocr_items=[row for row in sections[ordinal] if row["location"].get("origin") == "ocr"],
                prefix=f"picture-{ordinal}/granite/",
                locate=picture_locator(ordinal, (png.width, png.height), displayed[ordinal], frame.pixel_sha),
                note_location={"picture": ordinal}, subject=f"picture {ordinal}"))
        granite = granite_route.read("image", digest, candidates, admitted, deadline, trace)
        local = granite.read() if granite is not None else {}
    base = {ordinal: list(blocks) for ordinal, blocks in sections.items()}
    no_text = set()

    from . import scan_merge
    decisions = {}

    def compose(local):
        decisions.clear()
        composed = {}
        no_text.clear()
        for ordinal, blocks in base.items():
            blocks = list(blocks)
            reading = local.get(ordinal)
            if reading is not None:
                places = [i for i, row in enumerate(blocks) if row["location"].get("origin") == "ocr"]
                at = places[0] if places else len(blocks)
                # SPEC-121 part 1.6: the label of a table's recovered lines goes with the OCR rows it introduces
                blocks = ([row for row in blocks[:at] if not table_text_label(row)] + reading.items
                          + [row for row in blocks[at:]
                             if row["location"].get("origin") != "ocr" and not table_text_label(row)])
            location = {"picture": ordinal, "origin": "generated"}
            for mode in ("scan", "describe"):
                reading = readings.get((ordinal, mode))
                if reading is None or not reading.text.strip():
                    continue
                if mode == "scan":
                    facts = []
                    scope = {"picture": ordinal, "pixel_sha256": frames[ordinal].pixel_sha}
                    rows = scan_merge.reconcile(blocks[1:], reading.text, scope, f"picture-{ordinal}/scan",
                                                "granite" if ordinal in local else "ocr", facts)
                    decisions[ordinal] = facts[0]
                    blocks = [blocks[0], *rows]
                    continue
                title = "Visual description"
                blocks.append({"id": f"picture-{ordinal}/{mode}-label", "kind": "paragraph",
                               "text": f"{title} (picture {ordinal})", "location": location, "supplement": True})
                blocks.append({"id": f"picture-{ordinal}/{mode}", "kind": "paragraph", "text": reading.text,
                               "location": {"picture": ordinal, "origin": "page_model", "mode": mode,
                                            "pixel_sha256": frames[ordinal].pixel_sha}, "supplement": True})
            text = (ordinal, "scan") in readings or (ordinal, "describe") in readings or any(
                row["location"].get("origin") in {"ocr", "granite", "page_model"} for row in blocks)
            line = None
            if ordinal in read_frames:
                if not text:   # part 4: a frame the worker read, with no text from any reader
                    no_text.add(ordinal)
                    line = f"No text could be read from picture {ordinal}."
            elif ordinal in unread:
                line = f"Picture {ordinal} not read: {unread[ordinal]}."
            elif ordinal in left_out:   # the first frame, when the time stopped the reading before any (part 6.5)
                line = f"No text could be read from picture {ordinal}: {limit_words('frame_time_limit')}."
            if line is not None:
                blocks.append({"id": f"picture-{ordinal}/unread", "kind": "paragraph", "supplement": True,
                               "location": location, "text": line})
            composed[ordinal] = blocks
        # Part 6.4: one line per limit that stopped the reading, after the last section.
        last = next(reversed(composed), None)
        for reason, numbers in limits.runs():
            numbers = [n for n in numbers if not (n == first and stopped_first)]
            if numbers and last is not None:
                composed[last].append({"id": f"picture-{last}/{reason}-{numbers[0]}", "kind": "paragraph", "supplement": True,
                                       "location": {"picture": last, "origin": "generated"},
                                       "text": limit_line(numbers, reason)})
        return composed

    try:
        raw_proposals = list(proposals)
        if local:
            gone = {row["id"]: list(local[o].ids) for o, blocks in base.items() if o in local
                    for row in blocks if row["location"].get("origin") == "ocr"}
            page_of = {row["id"]: o for o, blocks in base.items() for row in blocks}
            page_of.update({ref: o for o, reading in local.items() for ref in reading.ids})
            proposals = granite_route.rewrite_proposals(proposals, gone, local, page_of)
            missing_proposals = bool(missing_ordinals - set(local))
        sections = compose(local)
        try:
            body, records = render(sections)
        except common.ComparisonError:
            if not local:
                raise
            granite.fail("granite_reply_invalid")
            local, proposals, missing_proposals = {}, raw_proposals, bool(missing_ordinals)
            sections = compose(local)
            body, records = render(sections)
    finally:
        if granite is not None:
            granite.finish(trace)
    for ordinal in read_frames:
        if ordinal in decisions:
            trace(8, "SCAN_RECONCILED", picture=ordinal, **decisions[ordinal])
        else:
            scan_merge.trace_single(trace, sections[ordinal], "picture", ordinal, ordinal in local)
    # Part 4.3 and 6.6: the count is made once, from the final sections.
    from ..not_run import note_not_run
    if not reserved:   # a note with a reserved marker fails: as before, its pictures are not counted
        note_unread_pictures(read_frames, readings, ledger, no_text, local)
    for reason, numbers in limits.group():
        note_not_run(reason, len(numbers))
    reason = None
    try:
        if reserved or "mdfy-v3-0-" in body or common.TEXT_MARKER.search(body):
            raise common.ComparisonError("handoff", "comparison_reserved_marker")
        if missing_proposals:
            raise common.ComparisonError("handoff", "comparison_chunks_missing")
        proposals = scan_merge.remap(records, proposals)
        chunks = common.project(body, records, proposals, attach_leading_supplements=True)
    except common.ComparisonError as error:
        chunks, reason = None, error.reason
    header = {"media_type": info.media_type, "picture_format": info.picture_format,
              "pictures": [{"picture": u.ordinal, "width": u.width, "height": u.height} for u in info.units]}
    if info.frames_ignored:
        header["frames_ignored"] = info.frames_ignored
    if info.captured_at:
        header["captured_at"] = info.captured_at
    markdown = render_note(body, digest, len(source), common.READER, kind="image", extra=header)
    if len(markdown.encode()) > MAX_MARKDOWN_BYTES:
        raise common.ComparisonError("scope", "comparison_image_markdown_limit")
    note_hash = sha(markdown.encode())
    report = {"source_sha256": digest, "epoch": epoch, "unit": unit, "kind": "image", "mode": MODE,
              "markdown_sha256": sha(body.encode()), "note_sha256": note_hash, "items": records,
              "chunks": chunks, "status": "failed" if reason else "ready", "reason": reason,
              "image": {"pixels": pixels, "unread": unread, "frames_ignored": info.frames_ignored,
                        "visual": ledger}, "versions": versions, "metrics": {"worker_egress": common.EGRESS,
                        "worker_ms": worker_ms, "worker_starts": starts, "docling_proposals": raw_proposals}}
    report["scan_merge"] = 1
    report["metrics"]["projected_proposals"] = proposals
    if limits.left_out:
        report["image"]["limits"] = [{"first": min(numbers), "last": max(numbers), "reason": reason}
                                     for reason, numbers in limits.runs()]
    if granite is not None and (granite.pages or granite.kept_ocr or granite.worked):
        report["image"]["granite"] = granite.receipt("pictures")
    encoded = json.dumps(report, ensure_ascii=False, allow_nan=False).encode()
    if len(encoded) > common.REPLY_LIMIT:
        raise common.ComparisonError("scope", "comparison_image_receipt_limit")
    confirm()
    common._write(trial.directory / (name + ".json"), encoded)
    trace(9, "DOCLING_COMPARISON_HANDOFF", outcome=report["status"], **common.code_facts(reason),
          body_sha256=report["markdown_sha256"], count=len(chunks or []), readings=len(readings))
    return markdown, identity, {"reader": common.READER, "epoch": epoch, "unit": unit, "note_sha256": note_hash,
                                "comparison_receipt_sha256": sha(encoded), "readings": len(readings)}


def read_receipt(directory, digest, epoch, unit, markdown, provenance):
    from ..notes import split_note
    from . import docling_comparison as common
    try:
        with (directory / f"{digest}.{epoch}.json").open("rb") as stream:
            data = stream.read(common.REPLY_LIMIT + 1)
        if len(data) > common.REPLY_LIMIT or sha(data) != provenance["comparison_receipt_sha256"]:
            raise ValueError
        report = json.loads(data)
        header, body = split_note(markdown)
        note_hash = sha(markdown.encode())
        if ((common.bound_epoch(provenance), provenance["unit"]) != (epoch, unit)
                or (report["source_sha256"], report["epoch"], report["unit"]) != (digest, epoch, unit)
                or (report["kind"], report["mode"]) != ("image", MODE)
                or (header["kind"], header["converter"], header["sha256"]) != ("image", common.READER, digest)
                or (report["note_sha256"], provenance["note_sha256"]) != (note_hash, note_hash)
                or sha(body.encode()) != report["markdown_sha256"]):
            raise ValueError
        return report
    except (KeyError, TypeError, OSError, UnicodeError, ValueError, RecursionError):
        raise common.ComparisonError("handoff", "comparison_image_receipt_invalid") from None
