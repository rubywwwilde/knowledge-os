"""Standalone image comparison. Only the guarded decoder receives original containers.

The isolated worker loads this file by path, with its own pinned dependencies. Imports
from the service package are confined to parent-side functions.
"""

import hashlib
import json
import math
import re
import struct
import tempfile
from dataclasses import dataclass
from pathlib import Path
from time import monotonic
from urllib.parse import urlsplit


MODE = "local-image"
UNIT_LIMIT = 16
STAGING_LIMIT = 16 * 1024**2
RASTER_EDGE = 5200
RASTER_AREA = 16_000_000
RASTER_BYTES = 300_000_000
SECONDS = 240  # the default of `MEMORY_OS_DOCLING_TIMEOUT_SECONDS`; the attempt reads the setting
PINS = {"docling": "2.99.0", "docling-core": "2.82.0",
        "tokenizer_sha256": "21106b6d7dab2952c1d496fb21d5dc9db75c28ed361a05f5020bbba27810dd08"}
# Fingerprint of the verified local IMAGE probe's package, revision and weight manifest.
LAYOUT_OCR = "8e8d05286a50f01178e9c5d76180a79ff138f9b9cb11887c1779c2ad9d415dad"
PNG = b"\x89PNG\r\n\x1a\n"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def raster_bytes(width, height):
    """Bound one serial worker's full-frame and crop/copy buffers in four-byte pixels.

    Each scale budgets both its backing image and one simultaneous full-sized copy.
    Every submitted unit is charged in full against the per-attempt sum.
    """
    if not all(type(n) is int and n > 0 for n in (width, height)):
        raise ValueError("comparison_image_raster_limit")
    size = 0
    for scale in (1, 2, 3):
        w, h = math.ceil(width * scale), math.ceil(height * scale)
        if max(w, h) > RASTER_EDGE or w * h > RASTER_AREA:
            raise ValueError("comparison_image_raster_limit")
        size += w * h * 4 * 2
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


def extract_png(source, worker):
    """Run only in the structured, network-denied child. No model role is available."""
    from docling.datamodel.base_models import InputFormat
    from docling.document_converter import DocumentConverter, ImageFormatOption
    from docling_core.types.doc import PictureItem, TableItem, TextItem

    if len(source) > 4 * 1024**2 or source[:8] != PNG or source[12:16] != b"IHDR":
        raise worker.WorkerError("image-input-invalid")
    width, height = struct.unpack(">II", source[16:24])
    raster_bytes(width, height)
    tokenizer, versions = worker.worker_versions()
    with tempfile.TemporaryDirectory() as assets:
        pins = {}
        options = worker.pdf_options(Path(assets), pins).pipeline_options
        if (sha(json.dumps(pins, sort_keys=True, separators=(",", ":")).encode()) != LAYOUT_OCR or
                any(versions.get(k) != v for k, v in PINS.items())):
            raise worker.WorkerError("image-version-mismatch")
        versions.update(pins)
        converter = DocumentConverter(allowed_formats=[InputFormat.IMAGE], format_options={
            InputFormat.IMAGE: ImageFormatOption(pipeline_options=options)})
        result = worker.convert_document(converter, "png", source)
        if len(result.pages) != 1:
            raise worker.WorkerError("image-page-invalid")
        page = result.pages[0]
        if (page.page_no, page.size.width, page.size.height) != (1, width, height):
            raise worker.WorkerError("image-page-invalid")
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
        return {"items": items, "chunks": chunks, "versions": versions,
                "metrics": {"transport_sha256": sha(source), "dimensions": [width, height],
                            "ocr_cells": sum(c.from_ocr for c in page.cells)}}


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


def stage_frames(source, key, session, trace, deadline):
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
    if len(info.units) > UNIT_LIMIT:
        raise ComparisonError("scope", "comparison_image_unit_limit")
    frames, unread = {}, {}
    size = staged = 0
    for unit in info.units:
        if monotonic() >= deadline:
            raise ComparisonError("scope", "comparison_image_timeout")
        png = visual.normalize_picture(source, unit=unit.ordinal, session=session)
        if isinstance(png, visual.PictureRefusal):
            unread[unit.ordinal] = png.reason
            trace(9, "PICTURE_REFUSED", stage="normalize", picture=unit.ordinal, reason=png.reason)
            continue
        try:
            size += raster_bytes(png.width, png.height)
        except ValueError as error:
            raise ComparisonError("scope", str(error)) from None
        staged += len(png.data)
        if size > RASTER_BYTES or staged > STAGING_LIMIT:
            raise ComparisonError("scope", "comparison_image_aggregate_limit")
        frame = Frame(*key, unit.ordinal, sha(png.data), png)
        verified_frame(frame, key, unit.ordinal)
        frames[unit.ordinal] = frame
        trace(8, "PICTURE_NORMALIZED", picture=unit.ordinal, width=png.width, height=png.height,
              bytes_count=len(png.data), pixel_sha256=frame.pixel_sha)
    trace(8, "DOCLING_IMAGE_PREFLIGHT", workers_at_once=1, units=len(frames),
          raster_bytes=size, staged_bytes=staged)
    return info, frames, unread


def note_unread_pictures(frames, readings, ledger):
    """Count a picture that nothing read, by the reason of its scan, as the earlier reader does (SPEC-090)."""
    from ..not_run import note_not_run
    refused = {entry["picture"]: entry["outcome"] for entry in ledger if entry["mode"] == "scan"}
    for ordinal in frames:
        if (ordinal, "scan") not in readings and (ordinal, "describe") not in readings:
            note_not_run(refused.get(ordinal, "no_ocr"))


def read_units(frames, key, roles, session, confirm, trace):
    """One session owns scan memory. Both modes receive the original unit's full PNG."""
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
    note_unread_pictures(frames, readings, ledger)
    session.summarize(trace)
    return readings, ledger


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
    if metrics.get("transport_sha256") != frame.pixel_sha or metrics.get("dimensions") != list(norm):
        raise ComparisonError("worker", "comparison_image_binding_invalid")
    identifiers = set()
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
        if kind not in {"paragraph", "table", "region"}:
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
        items.append(item)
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
    source, identity = read_verified_input(path, digest, MAX_SOURCE_BYTES, limit_reason="source_limit")
    def confirm():
        if monotonic() >= deadline:
            raise common.ComparisonError("scope", "comparison_image_timeout")
        try:
            confirm_attempt()
        except RuntimeError:
            raise common.ComparisonError("identity", "comparison_image_obsolete_unit") from None
        check_source_identity(path, identity)

    confirm()
    session = visual.open_visual_session(roles, digest)
    info, frames, unread = stage_frames(source, key, session, trace, deadline)
    sections, proposals, pixels, versions = {}, [], {}, {}
    worker_ms = 0
    missing_proposals = False
    missing_ordinals = set()
    workers_read = 0
    for original in info.units:
        ordinal = original.ordinal
        confirm()
        frame = frames.get(ordinal)
        reply = None
        if frame is not None:
            png = verified_frame(frame, key, ordinal)
            started = monotonic()
            trace(8, "DOCLING_COMPARISON_IMAGE_WORKER", picture=ordinal, pixel_sha256=frame.pixel_sha)
            reply = common.read_worker(trial, "image", png.data, deadline=deadline)
            worker_ms += int((monotonic() - started) * 1000)
            workers_read += 1
            if (any(reply["versions"].get(k) != v for k, v in PINS.items())
                    or versions and reply["versions"] != versions):
                raise common.ComparisonError("worker", "comparison_image_version_mismatch")
            versions = reply["versions"]
            pixels[str(ordinal)] = {"sha256": frame.pixel_sha, "normalized": [png.width, png.height],
                                    "displayed": [original.width, original.height],
                                    "space": "top-left-displayed-after-exif", "steps": png.steps,
                                    "ocr_cells": reply["metrics"]["ocr_cells"]}
        blocks, groups = unit_items(original, frame, reply)
        if reply and reply["items"] and not groups:
            missing_proposals = True
            missing_ordinals.add(ordinal)
        sections[ordinal] = blocks
        proposals.extend(groups)
    trace(8, "DOCLING_COMPARISON_EXTRACTED", items=workers_read, duration_ms=worker_ms)
    confirm()
    name = f"{digest}.{epoch}"
    def render(sections):
        return common.render([row for rows in sections.values() for row in rows], name + ".assets")[:2]

    local_body, _ = render(sections)
    reserved = "mdfy-v3-0-" in local_body or bool(common.TEXT_MARKER.search(local_body))
    readings, ledger = ({}, []) if reserved else read_units(frames, key, roles, session, confirm, trace)
    refusals = {(entry["picture"], entry["mode"]): entry["outcome"] for entry in ledger}
    # SPEC-115: Granite reads the pictures in which the OCR found text, after the page model, before the last render.
    granite, local = None, {}
    if not reserved and trial.default and granite_route.active() is not None:
        displayed = {u.ordinal: (u.width, u.height) for u in info.units}
        candidates, admitted = [], 0
        for ordinal, frame in frames.items():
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

    def compose(local):
        composed = {}
        for ordinal, blocks in base.items():
            blocks = list(blocks)
            reading = local.get(ordinal)
            if reading is not None:
                places = [i for i, row in enumerate(blocks) if row["location"].get("origin") == "ocr"]
                at = places[0] if places else len(blocks)
                blocks = ([row for row in blocks[:at]] + reading.items
                          + [row for row in blocks[at:] if row["location"].get("origin") != "ocr"])
            location = {"picture": ordinal, "origin": "generated"}
            for mode in ("scan", "describe"):
                reading = readings.get((ordinal, mode))
                if reading is None or not reading.text.strip():
                    continue
                title = "Visual transcription" if mode == "scan" else "Visual description"
                blocks.append({"id": f"picture-{ordinal}/{mode}-label", "kind": "paragraph",
                               "text": f"{title} (picture {ordinal})", "location": location, "supplement": True})
                blocks.append({"id": f"picture-{ordinal}/{mode}", "kind": "paragraph", "text": reading.text,
                               "location": {"picture": ordinal, "origin": "page_model", "mode": mode,
                                            "pixel_sha256": frames[ordinal].pixel_sha}, "supplement": True})
            if len(blocks) == 1:
                reason = unread.get(ordinal) or refusals.get((ordinal, "scan"), "no_ocr")
                blocks.append({"id": f"picture-{ordinal}/unread", "kind": "paragraph", "supplement": True,
                               "location": location, "text": f"Picture {ordinal} not read: {reason}."})
            composed[ordinal] = blocks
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
    reason = None
    try:
        if reserved or "mdfy-v3-0-" in body or common.TEXT_MARKER.search(body):
            raise common.ComparisonError("handoff", "comparison_reserved_marker")
        if missing_proposals:
            raise common.ComparisonError("handoff", "comparison_chunks_missing")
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
                        "worker_ms": worker_ms, "worker_starts": len(frames), "docling_proposals": raw_proposals}}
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
