"""Conversion and byte-exact handoff for the digest-scoped Docling comparison."""

import base64
import copy
from dataclasses import dataclass
import hashlib
import html
import json
import math
import os
from pathlib import Path
import re
import subprocess
import tempfile
from time import monotonic

from . import csv_table, docling_delimited_trial, docling_route, docling_image_trial, docling_media_trial, docling_office_trial, docling_text_trial, docling_web_trial, granite_route
from .docling_input import read_verified_input
from .local_document import LocalDocumentError, html_fallback_resources
from .text import convert_text
from .. import visual_input
from ..markdown_escape import escape_block, escape_inline
from ..not_run import note_not_run
from ..notes import MAX_MARKDOWN_BYTES, render_note, split_note
from ..page_gate import OUTAGE, SETTINGS
from ..reader import MAX_SOURCE_BYTES, check_source_identity


READER = "docling-comparison"
KINDS = frozenset({"pdf", "docx", "pptx", "xlsx", "html", "epub", "text", "csv", "image", "media"})
EXPLICIT_MODES = {"image": docling_image_trial.MODE, "media": docling_media_trial.MODE}
MEDIA_TYPES = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "html": "text/html",
}
ITEM_KINDS = frozenset({"heading", "paragraph", "list", "code", "table", "picture"})
SOURCE_LIMIT = 16 * 1024 * 1024
PDF_ITEM_LIMIT = 16384
REPLY_LIMIT = 48 * 1024 * 1024
HTML_IMAGE_LIMIT = 24 * 1024 * 1024
MARKER = re.compile(r"(?m)^\s*<!--mdfy-v\d+-\d+-(?:open-f\d+|close-f\d+|guide|contents)")
TEXT_MARKER = re.compile(r"<!--\s*/?mdfy-v3-|\]\(#mdfy-v3-", re.IGNORECASE)
SANDBOX = "/usr/bin/sandbox-exec"
NO_NETWORK = "(version 1) (allow default) (deny network*)"
EGRESS = {"enforcement": "macos_deny_network", "recipients": [], "requests": 0, "request_bytes": 0}


class ComparisonError(ValueError):
    def __init__(self, stage, reason):
        self.stage = stage
        self.reason = reason
        super().__init__(reason)


@dataclass(frozen=True)
class Trial:
    directory: Path
    python: Path
    tokenizer: Path
    mode: str | None = None
    default: bool = False  # the default route (SPEC-090): the trial-only guards do not apply


def select(kind, digest):
    """The trial of a listed digest, else the default route's answer for a stored HTML or PDF (SPEC-090).

    The default answer names the mode and the receipts folder whatever the runtime, so that a stored Docling base
    stays readable. It is not the test of whether a digest is listed in the trial manifest: that is `listed`.
    """
    trial = listed(kind, digest)
    if trial is not None:
        return trial
    return docling_route.receipt_trial(kind)


def is_listed(kind, digest):
    """Whether the trial manifest lists this digest. A manifest that cannot be read counts as listing it, so
    that the trial reports its own refusal, as before."""
    try:
        return listed(kind, digest) is not None
    except ComparisonError:
        return True


def listed(kind, digest):
    directory = os.environ.get("MEMORY_OS_T325_DIRECTORY")
    if kind not in KINDS or not directory:
        return None
    root = Path(directory)
    if not root.is_absolute():
        raise ComparisonError("configure", "comparison_directory_invalid")
    try:
        with (root / "allow.json").open("rb") as stream:
            manifest = json.loads(stream.read(256 * 1024))
    except (OSError, ValueError):
        raise ComparisonError("configure", "comparison_manifest_invalid") from None
    if not isinstance(manifest, dict):
        raise ComparisonError("configure", "comparison_manifest_invalid")
    entry = manifest.get(digest)
    mode = None
    if kind in EXPLICIT_MODES:
        if not isinstance(entry, dict) or entry.get("kind") != kind:
            return None
        if set(entry) != {"kind", "mode"} or entry["mode"] != EXPLICIT_MODES[kind]:
            raise ComparisonError("configure", "comparison_manifest_invalid")
        mode = entry["mode"]
    elif kind == "text":
        if not isinstance(entry, dict) or entry.get("kind") != kind:
            return None
        mode = entry.get("mode")
        if set(entry) != {"kind", "mode"} or not isinstance(mode, str) or mode not in docling_text_trial.MODES:
            raise ComparisonError("configure", "comparison_manifest_invalid")
    elif kind in docling_office_trial.KINDS and isinstance(entry, dict):
        if entry.get("kind") != kind:
            return None
        if set(entry) != {"kind", "mode"} or entry["mode"] != docling_office_trial.MODE:
            raise ComparisonError("configure", "comparison_manifest_invalid")
        mode = entry["mode"]
    elif kind in {"epub", "html"} and isinstance(entry, dict):
        if entry.get("kind") != kind:
            return None
        if set(entry) != {"kind", "mode"} or entry["mode"] != "local-web":
            raise ComparisonError("configure", "comparison_manifest_invalid")
        mode = entry["mode"]
    elif kind == "epub" or entry != kind:
        return None
    python = Path(os.environ.get("MEMORY_OS_T325_PYTHON", ""))
    tokenizer = Path(os.environ.get("MEMORY_OS_T325_TOKENIZER", ""))
    if not python.is_absolute() or not tokenizer.is_absolute() or not tokenizer.is_file():
        raise ComparisonError("configure", "comparison_runtime_unavailable")
    return Trial(root, python, tokenizer, mode)


def read_worker(trial, kind, source, *, deadline=None, eligible=None, raster_guard=None, pages=None):
    if not Path(SANDBOX).is_file():
        raise ComparisonError("worker", "comparison_network_sandbox_unavailable")
    if not trial.python.is_file() or not os.access(trial.python, os.X_OK):
        raise ComparisonError("worker", "comparison_runtime_unavailable")
    env = {
        "PATH": os.defpath,
        "T325_TOKENIZER": str(trial.tokenizer),
        "HF_HUB_CACHE": str(Path.home() / ".cache/huggingface/hub"),
        "HF_HUB_OFFLINE": "1",
        "HF_HUB_DISABLE_TELEMETRY": "1",
        "ORT_DISABLE_TELEMETRY": "1",  # ONNX Runtime's own upload thread: no network here, and it has crashed the worker
        "TRANSFORMERS_OFFLINE": "1",
        "DO_NOT_TRACK": "1",
        "TOKENIZERS_PARALLELISM": "false",
    }
    child = Path(__file__).with_name("docling_structured_child.py")
    command = [SANDBOX, "-p", NO_NETWORK, str(trial.python), "-I", "-B", str(child), kind]
    if trial.mode == docling_office_trial.MODE:
        command.append("local-office")
        if raster_guard is not None:
            env["T327_RASTER_GUARD"] = json.dumps(raster_guard, separators=(",",":"))
    if kind == "text":
        command.extend((trial.mode, str(eligible)))
    limit = docling_route.worker_seconds(pages)
    timeout = min(limit, deadline - monotonic()) if deadline is not None else limit
    try:
        with tempfile.TemporaryFile(dir=trial.directory) as output:
            result = subprocess.run(command, input=source, stdout=output, stderr=subprocess.PIPE, env=env,
                                    timeout=max(0, timeout), check=False)
            if result.returncode:
                if b"sandbox_apply:" in result.stderr:
                    raise ComparisonError("worker", "comparison_network_sandbox_unavailable")
                # The worker's last line names its reason; the log's `docling_reason` holds up to 72 characters.
                reasons = re.findall(rb"(?m)^docling-structured:([A-Za-z][A-Za-z0-9_-]{0,63})\s*$", result.stderr)
                if reasons:
                    raise ComparisonError("worker", "docling_" + reasons[-1].decode("ascii").lower().replace("-", "_"))
                if b"ModuleNotFoundError" in result.stderr or b"LocalEntryNotFoundError" in result.stderr:
                    raise ComparisonError("worker", "comparison_runtime_unavailable")
                # No reason line: the worker was killed or crashed. Name the signal or the exit status.
                if result.returncode < 0:
                    raise ComparisonError("worker", f"comparison_worker_signal_{-result.returncode}")
                raise ComparisonError("worker", f"comparison_worker_exit_{result.returncode}")
            if output.tell() > REPLY_LIMIT:
                raise ComparisonError("worker", "comparison_reply_too_large")
            output.seek(0)
            reply = json.load(output)
    except subprocess.TimeoutExpired:
        raise ComparisonError("worker", "comparison_worker_timeout") from None
    except OSError:
        raise ComparisonError("worker", "comparison_runtime_unavailable") from None
    except (UnicodeError, json.JSONDecodeError, RecursionError):
        raise ComparisonError("worker", "comparison_reply_invalid") from None
    if (not isinstance(reply, dict) or not isinstance(reply.get("items"), list)
            or len(reply["items"]) > (PDF_ITEM_LIMIT if kind in {"pdf", "docx"} else 8192) or (kind not in {"text", "web", "image"} and not reply["items"])
            or not isinstance(reply.get("chunks"), list)
            or not isinstance(reply.get("versions"), dict) or not isinstance(reply.get("metrics"), dict)):
        raise ComparisonError("worker", "comparison_reply_invalid")
    return reply


def _table(item):
    rows = item.get("rows")
    if not isinstance(rows, list) or not rows or any(not isinstance(row, list) for row in rows):
        raise ComparisonError("render", "comparison_table_invalid")
    lines = ["<table>"]
    if item.get("location", {}).get("sheet") and item.get("text"):
        lines.append(f'<caption>{html.escape(item["text"])}</caption>')
    for row in rows:
        lines.append("<tr>")
        for cell in row:
            if cell is None:
                continue
            if not isinstance(cell, dict) or not isinstance(cell.get("text"), str):
                raise ComparisonError("render", "comparison_table_invalid")
            tag = "th" if cell.get("header") is True else "td"
            attributes = []
            for key in ("rowspan", "colspan"):
                count = cell.get(key, 1)
                if type(count) is not int or not 1 <= count <= 16384:
                    raise ComparisonError("render", "comparison_table_invalid")
                if count != 1:
                    attributes.append(f' {key}="{count}"')
            value = html.escape(cell["text"], quote=False).replace("\r\n", "\n").replace("\r", "\n")
            value = value.replace("\n", "<br>")
            lines.append(f"<{tag}{''.join(attributes)}>{value}</{tag}>")
        lines.append("</tr>")
    lines.append("</table>")
    return "\n".join(lines)


def _fenced(text):
    fence = "`" * max(3, 1 + max((len(run) for run in re.findall(r"`+", text)), default=0))
    return f"{fence}\n{text}{'' if text.endswith(chr(10)) else chr(10)}{fence}"


def _picture(item, text, assets, directory_name):
    if not isinstance(item.get("image"), str):
        return f"*{escape_inline(text or 'Picture unavailable')}*"
    try:
        data = base64.b64decode(item["image"], validate=True)
    except ValueError:
        raise ComparisonError("render", "comparison_asset_invalid") from None
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        extension = "png"
    elif data.startswith(b"\xff\xd8\xff"):
        extension = "jpg"
    else:
        raise ComparisonError("render", "comparison_asset_invalid")
    name = f"{hashlib.sha256(data).hexdigest()}.{extension}"
    assets[name] = data
    location = item.get("location", {})
    if location.get("sheet") and location.get("end_address"):
        text = f'{text}:{location["end_address"]}'
    label = escape_inline(" ".join((text or "Picture").split()))
    return f"![{label}]({directory_name}/{name})"


# The bullets that say something: Docling knows these four, and the note keeps them. Any other bullet is written `- `.
SIGN_BULLETS = frozenset("✓✔✗✘")


def _list_numbers(place, count):
    """The numbers and signs printed before the lines of a PDF's list, as the reader took them off. A Word file's
    numbers are Docling's own count, which is not always what Word shows, so they are not written."""
    members = place.get("members") or []
    if "page" not in place or len(members) != count:
        return [""] * count
    marks = [(member.get("marker") or "").strip() for member in members]
    return [f"{mark} " if mark and (member.get("ordered") or mark in SIGN_BULLETS) else ""
            for member, mark in zip(members, marks)]


def _block(item, text, assets, directory_name):
    kind = item["kind"]
    if kind == "table":
        return _table(item)
    if kind == "picture":
        return _picture(item, text, assets, directory_name)
    if kind == "code":
        return _fenced(text)
    if kind == "list":
        lines = [line for line in text.splitlines() if line.strip()]
        numbers = _list_numbers(item["location"], len(lines)) if "location" in item else [""] * len(lines)
        return "\n".join(f"{' ' * (len(line) - len(line.lstrip()))}- {escape_inline(number + line.strip())}"
                         for line, number in zip(lines, numbers))
    return escape_block(text).strip()


def render(items, directory_name, *, office_blocks=None):
    assets, ids, parts, records = {}, set(), [], []
    stack = []
    heading_paths = set()
    reserved = {item.get("text", "").strip() for item in items if isinstance(item, dict)
                and item.get("kind") == "heading" and isinstance(item.get("text"), str)}
    offset = 0
    for index, item in enumerate(items):
        if not isinstance(item, dict) or not isinstance(item.get("kind"), str) or item["kind"] not in ITEM_KINDS:
            raise ComparisonError("render", "comparison_item_invalid")
        key, kind, text = item.get("id"), item["kind"], item.get("text", "")
        location = item.get("location", {})
        if (not isinstance(key, str) or not key or key in ids or not isinstance(text, str)
                or not isinstance(location, dict)):
            raise ComparisonError("render", "comparison_item_invalid")
        ids.add(key)
        if kind == "heading":
            level = item.get("level", 1)
            if type(level) is not int or not 1 <= level <= 6 or not text.strip():
                raise ComparisonError("render", "comparison_heading_invalid")
            while stack and stack[-1][0] >= level:
                stack.pop()
            label = " ".join(text.split())
            parents = tuple(value for _, value in stack)
            if parents + (label,) in heading_paths:
                number = 2
                while f"{label} [{number}]" in reserved or parents + (f"{label} [{number}]",) in heading_paths:
                    number += 1
                stack.append((level, f"{label} [{number}]"))
            else:
                stack.append((level, label))
            heading_paths.add(tuple(value for _, value in stack))
            block = f"{'#' * level} {escape_inline(label)}"
        else:
            block = _block(item, text.replace("\r\n", "\n").replace("\r", "\n"), assets, directory_name)
        if office_blocks and key in office_blocks:
            block = office_blocks[key]
        if not block:
            raise ComparisonError("render", "comparison_item_empty")
        separated = block + ("\n" if index == len(items) - 1 else "\n\n")
        record = {"id": key, "kind": kind, "location": location, "start_byte": offset,
                  "end_byte": offset + len(block.encode("utf-8")),
                  "headings": [value for _, value in stack]}
        if item.get("contributors"):
            from .scan_merge import source_spans
            record["location"] = dict(location, source_spans=source_spans(item["contributors"], text, offset))
        if kind == "table":
            record["rows"] = item["rows"]
        if item.get("supplement") is True:
            record["supplement"] = True
        records.append(record)
        parts.append(separated)
        offset += len(separated.encode("utf-8"))
        if offset > MAX_MARKDOWN_BYTES:
            raise ComparisonError("render", "comparison_markdown_limit")
    return "".join(parts), records, assets


def project(body, records, proposals, *, attach_leading_supplements=False):
    if MARKER.search(body):
        raise ComparisonError("handoff", "comparison_reserved_marker")
    if not records or len(proposals) > 16384:
        raise ComparisonError("handoff", "comparison_chunks_missing")
    if not proposals:
        # SPEC-121 part 3: nothing in the note needs a chunk when every record is a supplement; the receipt is `ready`
        if all(record.get("supplement") for record in records):
            return []
        raise ComparisonError("handoff", "comparison_chunks_missing")
    positions = {record["id"]: index for index, record in enumerate(records)}
    cuts, covered = {0, len(records)}, set()
    proposals_in_source_order = []
    for proposal in proposals:
        if (not isinstance(proposal, list) or not proposal
                or any(not isinstance(key, str) or key not in positions for key in proposal)):
            raise ComparisonError("handoff", "comparison_chunk_reference_invalid")
        indexes = [positions[key] for key in proposal]
        start, end = min(indexes), max(indexes)
        if attach_leading_supplements:
            while (start > 0 and records[start - 1].get("supplement")
                   and records[start - 1]["headings"] == records[start]["headings"]):
                start -= 1
        proposals_in_source_order.append((start, end))
        covered.update(indexes)
    previous_end = -1
    # A serialized chunk may move a picture's caption before its table. Read only the
    # referenced interval, in the canonical Markdown order, and coalesce intersections.
    for start, end in sorted(proposals_in_source_order):
        if start > previous_end and previous_end >= 0:
            cuts.add(start)
        previous_end = max(previous_end, end)
    for index, record in enumerate(records):
        if index not in covered and not record.get("supplement"):
            raise ComparisonError("handoff", "comparison_chunk_coverage_invalid")
        if index and records[index - 1]["headings"] != record["headings"]:
            cuts.add(index)
    offsets = [record["start_byte"] for record in records] + [len(body.encode("utf-8"))]
    bounds = sorted(cuts)
    return [{"start_byte": offsets[start], "end_byte": offsets[end], "headings": records[start]["headings"]}
            for start, end in zip(bounds, bounds[1:])]


def _write(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(data)
            stream.flush()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def _slide_notes(source, items):
    from . import pptx

    notes = {}
    try:
        deck = pptx.open_deck(source)
        for ordinal, part in enumerate(deck.parts, 1):
            rel = next((rel for rel in deck.package.relationships(part).values()
                        if rel.kind == "notesSlide" and not rel.external), None)
            if rel is not None and (text := pptx._notes_text(deck.package.xml(rel.target))):
                notes[ordinal] = {"id": f"speaker-notes:{ordinal}", "kind": "paragraph",
                                  "text": "Speaker notes\n" + text,
                                  "location": {"slide": ordinal, "supplement": "speaker-notes"},
                                  "supplement": True}
    except pptx.PptxError as error:
        raise ComparisonError("render", str(error)) from None
    items = [item for item in items if item.get("location", {}).get("supplement") != "speaker-notes"]
    last = {item.get("location", {}).get("slide"): index for index, item in enumerate(items)}
    if not notes.keys() <= last.keys():
        raise ComparisonError("render", "comparison_slide_location_invalid")
    positioned = {last[ordinal]: note for ordinal, note in notes.items()}
    ordered = []
    for index, item in enumerate(items):
        ordered.append(item)
        if index in positioned:
            ordered.append(positioned[index])
    return ordered


def _cell(row, column):
    letters = []
    while column:
        column, remainder = divmod(column - 1, 26)
        letters.append(chr(ord("A") + remainder))
    return "".join(reversed(letters)) + str(row)


def _sheet_anchors(source, items):
    from . import xlsx

    pictures = [item for item in items if item.get("kind") == "picture"]
    if not any(not item.get("location", {}).get("end_address") for item in pictures):
        return
    try:
        book = xlsx.open_book(source, lambda *args, **facts: None)
    except xlsx.XlsxError as error:
        raise ComparisonError("render", str(error)) from None
    for item in pictures:
        location = item.get("location", {})
        if location.get("end_address"):
            continue
        sheet = location.get("sheet")
        matches = [picture.anchor for picture in book.pictures if picture.sheet == sheet and picture.anchor]
        if address := location.get("address"):
            matches = [anchor for anchor in matches if _cell(*anchor[:2]) == address]
        elif sum(other.get("location", {}).get("sheet") == sheet for other in pictures) != 1:
            continue
        if len(matches) != 1:
            continue
        anchor = matches[0]
        location["address"] = address = _cell(*anchor[:2])
        if anchor[:2] != anchor[2:]:
            location["end_address"] = _cell(*anchor[2:])
        name = location.get("sheet_name", f"Sheet {sheet}")
        item["text"] = f"{name} · {address}"


def _recover_html_resources(source, items, metrics, deadline):
    slots = [item for item in items if item.get("kind") == "picture" and item.get("html_resource")]
    image_keys = {item["html_resource"] for item in slots if "image" not in item}
    caption_keys = {(item["html_resource"], item["html_caption"]) for item in slots if item.get("html_caption")}
    if not (image_keys or caption_keys):
        return items
    try:
        images, captions = html_fallback_resources(source, image_keys, caption_keys)
    except LocalDocumentError as error:
        metrics["html_fallback"] = {"reason": str(error)}
        return items

    recovered = set()
    normalized = {}
    captions_by_item = {}
    items_by_id = {item["id"]: item for item in items if isinstance(item.get("id"), str)}
    decodes, total_bytes = 0, 0
    for item in slots:
        key = item["html_resource"]
        if "image" not in item and (image := images.get(key)) and not image.reason:
            if (key not in normalized and decodes < visual_input.MAX_DECODES and
                    (deadline is None or deadline - monotonic() > visual_input.NORMALIZE_SECONDS)):
                decodes += 1
                picture = visual_input.normalize_picture(image.data, image.media_type)
                normalized[key] = None
                if isinstance(picture, visual_input.NormalizedPicture) and total_bytes + len(picture.data) <= HTML_IMAGE_LIMIT:
                    total_bytes += len(picture.data)
                    normalized[key] = base64.b64encode(picture.data).decode("ascii")
            if normalized.get(key):
                item["image"] = normalized[key]
                recovered.add((item["id"], "image-unavailable"))
        text = captions.get((key, item.get("html_caption")))
        if text:
            if caption_id := item.get("html_replace_caption"):
                caption = items_by_id.get(caption_id)
                if not caption or caption["location"].get("caption_for") != item["id"]:
                    continue
                caption["text"] = text
                caption["location"]["supplement"] = "html-figure-caption"
            else:
                caption_id = f'{item["id"]}:caption'
                item["location"]["caption_ids"] = [caption_id]
                captions_by_item[item["id"]] = {
                    "id": caption_id, "kind": "paragraph", "text": text, "supplement": True,
                    "location": {"caption_for": item["id"], "supplement": "html-figure-caption"},
                }
            recovered.add((item["id"], "caption-unavailable"))

    metrics["losses"] = [loss for loss in metrics["losses"] if (loss.get("item"), loss["reason"]) not in recovered]
    metrics["html_fallback"] = {
        "images": sum(reason == "image-unavailable" for _, reason in recovered),
        "captions": sum(reason == "caption-unavailable" for _, reason in recovered),
    }
    if not captions_by_item:
        return items
    ordered = []
    for item in items:
        ordered.append(item)
        if (caption := captions_by_item.get(item["id"])) is not None:
            ordered.append(caption)
    return ordered


def prepare(trial, path, kind, digest, epoch, trace, *, deadline=None):
    started = monotonic()
    source, identity = read_verified_input(path, digest, SOURCE_LIMIT)
    reply = read_worker(trial, kind, source, deadline=deadline)
    check_source_identity(path, identity)
    trace(8, "DOCLING_COMPARISON_EXTRACTED", items=len(reply["items"]),
          duration_ms=int((monotonic() - started) * 1000))
    name = f"{digest}.{epoch}"
    items = reply["items"]
    if any(not isinstance(item, dict) or not isinstance(item.get("location", {}), dict) for item in items):
        raise ComparisonError("render", "comparison_item_invalid")
    if kind == "pptx":
        items = _slide_notes(source, items)
    elif kind == "xlsx":
        _sheet_anchors(source, items)
    elif kind == "html":
        items = _recover_html_resources(source, items, reply["metrics"], deadline)
        if fallback := reply["metrics"].get("html_fallback"):
            reason = fallback.get("reason")
            trace(10 if reason else 8, "DOCLING_COMPARISON_HTML_FALLBACK",
                  outcome="failed" if reason else "finished", **fallback)
    body, records, assets = render(items, f"{name}.assets")
    chunks, reason = None, None
    try:
        chunks = project(body, records, reply["chunks"])
    except ComparisonError as error:
        reason = error.reason
    report = {"source_sha256": digest, "markdown_sha256": hashlib.sha256(body.encode("utf-8")).hexdigest(),
              "items": records, "chunks": chunks, "status": "failed" if reason else "ready",
              "reason": reason, "metrics": {**reply["metrics"], "egress": EGRESS}, "versions": reply["versions"]}
    check_source_identity(path, identity)
    if assets:
        asset_dir = trial.directory / f"{name}.assets"
        asset_dir.mkdir(exist_ok=True)
        for filename, data in assets.items():
            _write(asset_dir / filename, data)
    _write(trial.directory / f"{name}.json", json.dumps(report, ensure_ascii=False, allow_nan=False).encode("utf-8"))
    trace(10 if reason else 8, "DOCLING_COMPARISON_HANDOFF", outcome=report["status"],
          **code_facts(reason), markdown_sha256=report["markdown_sha256"],
          chunks=len(chunks or []), assets=len(assets))
    return body, identity


def _text_reply_is_valid(reply, mode):
    metrics, versions = reply["metrics"], reply["versions"]
    return (
        metrics.get("parse_status") == "success"
        and type(metrics.get("parse_item_count")) is int and 0 <= metrics["parse_item_count"] <= 8192
        and type(metrics.get("docling_item_count")) is int and 0 <= metrics["docling_item_count"] <= 8192
        and isinstance(metrics.get("losses"), list) and all(isinstance(code, str) for code in metrics["losses"])
        and metrics.get("resource_fetch") == {"local": False, "remote": False, "images": False}
        and "handoff_reason" in metrics and metrics["handoff_reason"] in (None, "comparison_text_ownership_invalid")
        and all(isinstance(versions.get(key), str) and re.fullmatch(r"[A-Za-z0-9._+-]{1,80}", versions[key])
                for key in ("docling", "docling-core"))
        and (mode != "literal" or
             (not reply["items"] and not reply["chunks"] and metrics["docling_item_count"] == 0
              and metrics["handoff_reason"] is None))
    )


def _text_handoff(source, converted, mode, reply):
    metrics = reply["metrics"]
    proposals = reply["chunks"]
    chunks, reason, records = None, metrics["handoff_reason"], []
    try:
        if reason:
            raise ComparisonError("handoff", reason)
        records, owners, optional = docling_text_trial.records_for(source, converted, mode, reply["items"])
        if len(owners) != metrics["docling_item_count"]:
            raise docling_text_trial.OwnershipError
        if TEXT_MARKER.search(converted.body) or MARKER.search(converted.body):
            raise ComparisonError("handoff", "comparison_reserved_marker")
        if mode == "markdown":
            if converted.frontmatter_unclosed:
                raise ComparisonError("handoff", "source_frontmatter_unclosed")
            mapped = []
            covered = set()
            for refs in proposals:
                if (not isinstance(refs, list) or not refs
                        or any(not isinstance(ref, str) or ref not in owners for ref in refs)):
                    raise ComparisonError("handoff", "comparison_chunk_reference_invalid")
                mapped.append(list(dict.fromkeys(owners[ref] for ref in refs)))
                covered.update(refs)
            if owners.keys() - covered - optional:
                raise ComparisonError("handoff", "comparison_chunk_coverage_invalid")
            chunks = project(converted.body, records, mapped, attach_leading_supplements=True)
    except ComparisonError as error:
        reason = error.reason
    except docling_text_trial.OwnershipError:
        reason = "comparison_text_ownership_invalid"
    return records, chunks, reason


def prepare_text(trial, path, digest, epoch, trace, *, deadline=None):
    started = monotonic()
    name = f"{digest}.{epoch}.json"
    receipt = trial.directory / name
    # Recovery may retry the same epoch. Its sidecar is only valid for the current attempt.
    receipt.unlink(missing_ok=True)
    source, identity = read_verified_input(path, digest, MAX_SOURCE_BYTES, limit_reason="source_limit")
    converted = convert_text(source, digest, trace)
    header, _ = split_note(converted.markdown)
    encoding = {key: header[key] for key in ("source_encoding", "source_encoding_basis") if key in header}
    markdown = render_note(converted.body, digest, identity[2], READER, kind="text", extra=encoding)
    if len(markdown.encode("utf-8")) > MAX_MARKDOWN_BYTES:
        raise ComparisonError("normalize", "markdown_limit")
    text = docling_text_trial.facts(source, converted, trial.mode)
    body = converted.body.encode("utf-8")
    markdown_sha256 = hashlib.sha256(body).hexdigest()
    trace(8, "DOCLING_COMPARISON_TEXT_NORMALIZED", mode=trial.mode, body_sha256=markdown_sha256,
          body_bytes=len(body), raw_bytes=len(source), encoding=converted.encoding, basis=converted.basis,
          local_bytes=converted.eligible_start_byte, frontmatter_unclosed=int(converted.frontmatter_unclosed))
    worker_start = monotonic()
    reply = read_worker(trial, "text", body, deadline=deadline, eligible=converted.eligible_start_byte)
    worker_ms = int((monotonic() - worker_start) * 1000)
    check_source_identity(path, identity)
    if not _text_reply_is_valid(reply, trial.mode):
        raise ComparisonError("worker", "comparison_reply_invalid")
    proposals = reply["chunks"]
    trace(8, "DOCLING_COMPARISON_EXTRACTED", mode=trial.mode, items=reply["metrics"]["parse_item_count"],
          docling=reply["versions"]["docling"], count=len(proposals), duration_ms=worker_ms)
    records, chunks, reason = _text_handoff(source, converted, trial.mode, reply)
    report = {
        "source_sha256": digest, "markdown_sha256": markdown_sha256, "text": text,
        "items": records, "chunks": chunks, "versions": reply["versions"],
        "status": "failed" if reason else "ready", "reason": reason,
        "metrics": {**reply["metrics"], "docling_proposals": proposals, "proposal_count": len(proposals),
                    "worker_ms": worker_ms,
                    "egress": EGRESS},
    }
    check_source_identity(path, identity)
    _write(receipt, json.dumps(report, ensure_ascii=False, allow_nan=False).encode("utf-8"))
    trace(10 if reason else 8, "DOCLING_COMPARISON_HANDOFF", mode=trial.mode, outcome=report["status"],
          **code_facts(reason), body_sha256=markdown_sha256, count=len(chunks or []),
          duration_ms=int((monotonic() - started) * 1000))
    return markdown, identity


def _csv_handoff(rendered, rows, columns, parent, proposals):
    items = []
    try:
        if MARKER.search(rendered.body) or TEXT_MARKER.search(rendered.body) or "mdfy-v3-0-" in rendered.body:
            raise ComparisonError("handoff", "comparison_reserved_marker")
        items = docling_delimited_trial.physical_items(rendered, rows, columns, parent)
        # Check the projected ranges against the actual renderer pieces independently of the item mapper.
        source_bytes = rendered.body.encode("utf-8")
        blocks = [(text.replace("\x00", rendered.prefix).encode("utf-8"), eligible)
                  for text, eligible, _, _ in rendered.placed.pieces if text]
        cursor, ranges = 0, []
        for block, eligible in blocks:
            end = cursor + len(block)
            if source_bytes[cursor:end] != block:
                raise ComparisonError("handoff", "comparison_csv_range_invalid")
            if eligible:
                ranges.append((cursor, end))
            cursor = end
        if (source_bytes[cursor:] not in {b"", b"\n"} or
                [(item["start_byte"], item["end_byte"]) for item in items] != ranges):
            raise ComparisonError("handoff", "comparison_csv_range_invalid")
        if not proposals:
            raise ComparisonError("handoff", "comparison_chunks_missing")
        if len(proposals) > 8192 or any(proposal != [parent] for proposal in proposals):
            raise ComparisonError("handoff", "comparison_chunk_reference_invalid")
        # Every actual proposal targets the same logical table. Let consumers place finer cuts
        # between its physical blocks. Separators and the final LF belong to the preceding block.
        chunks = project(rendered.body, items, [[item["id"] for item in items]])
        if chunks != [{"start_byte": 0, "end_byte": len(source_bytes), "headings": []}]:
            raise ComparisonError("handoff", "comparison_csv_range_invalid")
        return items, chunks, None
    except (ComparisonError, docling_delimited_trial.Invalid) as error:
        return items, None, str(error)


def prepare_csv(trial, path, digest, epoch, unit, trace, *, deadline=None):
    receipt = trial.directory / f"{digest}.{epoch}.json"
    receipt.unlink(missing_ok=True)
    if not isinstance(unit, str) or not unit:
        raise ComparisonError("configure", "comparison_unit_missing")
    source, identity = read_verified_input(path, digest, MAX_SOURCE_BYTES, limit_reason="source_limit")
    admission = csv_table.admit(source, trace)
    try:
        wire = docling_delimited_trial.transport(admission, SOURCE_LIMIT)
        reference = csv_table.place_rows(admission, wire.rows, trace)
        docling_delimited_trial.require_full(reference)
    except docling_delimited_trial.ScopeLimit as error:
        facts = {"count": error.observed} if type(error.observed) is int else {"form": error.observed}
        trace(9, "DOCLING_COMPARISON_CSV_HELD", outcome="held", **code_facts(str(error)), limit_kind=error.category, **facts)
        raise ComparisonError("scope", str(error)) from None

    start = monotonic()
    reply = read_worker(trial, "csv", wire.data, deadline=deadline)
    worker_ms = int((monotonic() - start) * 1000)
    check_source_identity(path, identity)
    try:
        parent, rows = docling_delimited_trial.recover(reply, wire)
    except docling_delimited_trial.Invalid as error:
        raise ComparisonError("worker", str(error)) from None
    proposals = reply["chunks"]
    trace(8, "DOCLING_COMPARISON_EXTRACTED", items=1, docling=reply["versions"]["docling"],
          count=len(proposals), duration_ms=worker_ms)
    native = csv_table.place_rows(admission, rows, lambda *_args, **_facts: None)
    rendered = csv_table.render(native)
    original = csv_table.render(reference)
    if (rendered.body, rendered.spans, rendered.summary) != (original.body, original.spans, original.summary):
        raise ComparisonError("render", "comparison_csv_display_mismatch")
    markdown = csv_table.render_note(native, rendered, digest, reader=READER)
    note_digest = hashlib.sha256(markdown.encode("utf-8")).hexdigest()
    body_digest = hashlib.sha256(rendered.body.encode("utf-8")).hexdigest()
    items, chunks, reason = _csv_handoff(rendered, rows, admission.columns, parent, proposals)
    csv_facts = {"encoding": admission.decoded.encoding, "basis": admission.decoded.basis,
                 "delimiter": admission.dialect.label, "delimiter_character": admission.dialect.delimiter,
                 "sep_line": admission.dialect.sep_line, "census": rendered.summary, "spans": rendered.spans,
                 "transport_sha256": wire.digest, "table_ref": parent, "shape": wire.shape,
                 "rows": [{"record": ordinal, "fields": fields} for ordinal, fields in rows]}
    report = {"source_sha256": digest, "epoch": epoch, "unit": unit, "markdown_sha256": body_digest,
              "note_sha256": note_digest, "items": items, "chunks": chunks, "csv": csv_facts,
              "chunk_parent": {"table_ref": parent} if chunks else None,
              "status": "failed" if reason else "ready", "reason": reason, "versions": reply["versions"],
              "metrics": {**reply["metrics"], "docling_proposals": proposals, "proposal_count": len(proposals),
                          "worker_ms": worker_ms, "egress": EGRESS, "asset_count": 0,
                          "matched_source_fields": sum(len(fields) for _, fields in rows)}}
    encoded = json.dumps(report, ensure_ascii=False, allow_nan=False).encode("utf-8")
    check_source_identity(path, identity)
    _write(receipt, encoded)
    provenance = {"epoch": epoch, "unit": unit, "note_sha256": note_digest, "spans": rendered.spans,
                  "comparison_receipt_sha256": hashlib.sha256(encoded).hexdigest()}
    trace(10 if reason else 8, "DOCLING_COMPARISON_HANDOFF", outcome=report["status"],
          **code_facts(reason), body_sha256=body_digest, count=len(chunks or []))
    return markdown, identity, provenance


def bound_epoch(provenance):
    """The epoch a stored base's receipt is bound to: the epoch of the conversion that wrote it. A describe-only epoch
    (SPEC-114) moves the provenance's `epoch` to itself and records that one as `base_epoch`; a conversion's own provenance
    has none, and its `epoch` is the conversion's."""
    return provenance.get("base_epoch", provenance.get("epoch"))


def read_csv_receipt(directory, digest, epoch, unit, markdown, provenance):
    """Open the evidence only when the caller's committed conversion unit and actual note match it."""
    receipt = directory / f"{digest}.{epoch}.json"
    try:
        if not isinstance(provenance, dict) or bound_epoch(provenance) != epoch or provenance.get("unit") != unit:
            raise ValueError
        with receipt.open("rb") as stream:
            data = stream.read(REPLY_LIMIT + 1)
        if len(data) > REPLY_LIMIT or hashlib.sha256(data).hexdigest() != provenance["comparison_receipt_sha256"]:
            raise ValueError
        report = json.loads(data)
        header, body = split_note(markdown)
        note_hash = hashlib.sha256(markdown.encode("utf-8")).hexdigest()
        if (report["epoch"] != epoch or report["unit"] != unit or report["source_sha256"] != digest
                or header["sha256"] != digest or header["converter"] != READER or header["kind"] != "csv"
                or report["note_sha256"] != note_hash or provenance["note_sha256"] != note_hash
                or report["markdown_sha256"] != hashlib.sha256(body.encode("utf-8")).hexdigest()
                or report["csv"]["spans"] != provenance["spans"]):
            raise ValueError
        return report
    except (KeyError, TypeError, OSError, UnicodeError, ValueError, RecursionError):
        raise ComparisonError("handoff", "comparison_csv_receipt_invalid") from None


def prepare_web(trial, path, kind, digest, epoch, unit, roles, trace, *, deadline=None):
    from . import local_document as local
    from .docx_archive import DocxRefusal
    name = f"{digest}.{epoch}"
    receipt = trial.directory / (name + ".json")
    receipt.unlink(missing_ok=True)
    if not isinstance(unit, str) or not unit:
        raise ComparisonError("configure", "comparison_unit_missing")
    deadline = min(deadline if deadline is not None else float("inf"),
                   monotonic() + docling_route.timeout_seconds())
    source, identity = read_verified_input(path, digest, local.MAX_SOURCE, limit_reason="source_limit")
    if len(source) > SOURCE_LIMIT:
        raise ComparisonError("scope", "comparison_web_source_limit")
    try:
        book, wire = docling_web_trial.admit(source, kind, trace, SOURCE_LIMIT)
        grids = docling_web_trial.prepare_grids(book)
        if not book.block_count:
            raise local.LocalDocumentError("empty_source", "sanitize")
        if trial.default and kind == "html" and any(chapter.aria_prose for chapter in book.chapters):
            # The default route holds a page with standalone aria-hidden prose until there is a visibility decision.
            raise docling_web_trial.Held("comparison_web_aria_hidden_prose")
        trace(8, "DOCLING_COMPARISON_WEB_INPUT", chapters=len(book.chapters), blocks=book.block_count,
              pictures=len(book.pictures), bytes_count=len(wire))
        started = monotonic()
        reply = read_worker(trial, "web", wire, deadline=deadline)
        versions = reply["versions"]
        expected = {"docling": "2.99.0", "docling-core": "2.82.0", "docling-parse": "6.2.0",
                    "tokenizer_sha256": "21106b6d7dab2952c1d496fb21d5dc9db75c28ed361a05f5020bbba27810dd08"}
        if any(versions.get(k) != v for k, v in expected.items()):
            raise ComparisonError("worker", "comparison_web_version_mismatch")
        worker_ms = int((monotonic() - started) * 1000)
        trace(8, "DOCLING_COMPARISON_EXTRACTED", items=len(reply["items"]), duration_ms=worker_ms)
        check_source_identity(path, identity)
        normalized, assets = docling_web_trial.validated_pictures(book, deadline)
        records, pieces, document = docling_web_trial.reconcile_document(book, reply, grids, identity)
        check_source_identity(path, identity)
        outcomes = local.read_pictures(document, roles, path, digest, local.operation(trace, kind, reader=READER),
                                       normalized_slots=normalized)
        body, spans = docling_web_trial.publish_body(records, pieces, document, outcomes, name + ".assets")
        if not document.rendered.has_native_text and not any("text" in o or o.get("reason") in OUTAGE for o in outcomes):
            raise local.LocalDocumentError("visual_unread" if outcomes else "empty_source", "render")
        if trial.default:
            local.note_unread(outcomes)
    except docling_web_trial.Held as error:
        raise ComparisonError("scope", str(error)) from None
    except local.LocalDocumentError as error:
        raise ComparisonError(error.stage, str(error)) from None
    except ValueError as error:
        if isinstance(error, ComparisonError):
            raise
        reason = str(error)
        raise ComparisonError("render", reason if reason.startswith("comparison_web_") else "comparison_result_invalid") from None
    except DocxRefusal as error:
        raise ComparisonError("scope", "comparison_web_" + error.reason) from None

    reason, proposals = None, []
    try:
        if "mdfy-v3-0-" in body or TEXT_MARKER.search(body):
            raise ComparisonError("handoff", "comparison_reserved_marker")
        proposals = docling_web_trial.project_proposals(records, reply["chunks"])
        chunks = project(body, records, proposals, attach_leading_supplements=True)
    except ValueError as error:
        chunks, reason = None, str(error)
    markdown = render_note(body, digest, identity[2], READER, kind=kind, extra={"media_type": local.MEDIA_TYPES[kind]})
    if len(markdown.encode()) > MAX_MARKDOWN_BYTES:
        raise ComparisonError("scope", "comparison_web_markdown_limit")
    note_hash = docling_web_trial.digest(markdown.encode())
    web = {"chapters": [chapter.address | {"item_count": len(chapter.blocks), "encoding": chapter.encoding,
                                          "aria_hidden_count": chapter.aria_excluded}
                        for chapter in book.chapters], "spans": spans,
           "visibility": "suppress-aria-hidden" if kind == "html" else "epub-authored-caption"}
    report = {"source_sha256": digest, "epoch": epoch, "unit": unit, "kind": kind, "mode": trial.mode,
              "markdown_sha256": docling_web_trial.digest(body.encode()), "note_sha256": note_hash, "items": records,
              "chunks": chunks, "status": "failed" if reason else "ready", "reason": reason, "web": web,
              "versions": versions, "metrics": {**reply["metrics"], "worker_egress": EGRESS, "worker_ms": worker_ms,
                                               "docling_proposals": reply["chunks"], "projected_proposals": proposals,
                                               "asset_count": len(assets), "transport_sha256": docling_web_trial.digest(wire)}}
    encoded = json.dumps(report, ensure_ascii=False, allow_nan=False).encode()
    if len(encoded) > REPLY_LIMIT:
        raise ComparisonError("scope", "comparison_web_receipt_limit")
    check_source_identity(path, identity)
    if assets:
        asset_dir = trial.directory / (name + ".assets")
        asset_dir.mkdir(exist_ok=True)
        for filename, data in assets.items():
            _write(asset_dir / filename, data)
    _write(receipt, encoded)
    provenance = {"reader": READER, "epoch": epoch, "unit": unit, "note_sha256": note_hash, "spans": spans,
                  "comparison_receipt_sha256": docling_web_trial.digest(encoded),
                  "readings": sum("text" in outcome for outcome in outcomes)}
    trace(10 if reason else 8, "DOCLING_COMPARISON_HANDOFF", outcome=report["status"], **code_facts(reason),
          body_sha256=report["markdown_sha256"], count=len(chunks or []), assets=len(assets))
    return markdown, identity, provenance


def read_web_receipt(directory, digest, epoch, unit, markdown, provenance):
    """Bind evidence to the committed note and unit even when two attempts used the same epoch."""
    try:
        if not isinstance(provenance, dict) or (bound_epoch(provenance), provenance.get("unit")) != (epoch, unit):
            raise ValueError
        with (directory / f"{digest}.{epoch}.json").open("rb") as stream:
            data = stream.read(REPLY_LIMIT + 1)
        if len(data) > REPLY_LIMIT or docling_web_trial.digest(data) != provenance["comparison_receipt_sha256"]:
            raise ValueError
        report = json.loads(data)
        header, body = split_note(markdown)
        note_sha = docling_web_trial.digest(markdown.encode())
        if ((report["source_sha256"], report["epoch"], report["unit"]) != (digest, epoch, unit)
                or report["mode"] != "local-web" or report["kind"] not in {"epub", "html"}
                or (header["sha256"], header["converter"], header["kind"]) != (digest, READER, report["kind"])
                or report["note_sha256"] != note_sha or provenance["note_sha256"] != note_sha
                or report["markdown_sha256"] != docling_web_trial.digest(body.encode())
                or report["web"]["spans"] != provenance["spans"]):
            raise ValueError
        return report
    except (KeyError, TypeError, OSError, UnicodeError, ValueError, RecursionError):
        raise ComparisonError("handoff", "comparison_web_receipt_invalid") from None


CODE = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,29}")


def code_facts(code):
    """The facts that carry a Docling code on a trace line: `reason` holds a code of up to 30 letters, digits and
    underscores, and any other code goes under `docling_reason`, as `DOCLING_FALLBACK` carries it (SPEC-090)."""
    if not code or code == "-":
        return {"reason": "-"}
    if CODE.fullmatch(code):
        return {"reason": code}
    return {"reason": "-", "docling_reason": code}


# The reasons that are no loss when the picture's image is in the note; with the image left out they are one.
NO_LOSS_WITH_IMAGE = frozenset({"model_not_configured", "egress_not_allowed", "source_not_authorized",
                                "page_not_authorized", "visual_unit_not_authorized", "no_ocr"})


def note_unread_crops(trial, kind, unread, no_text=frozenset(), local=frozenset(), left_out=frozenset(), scans=frozenset(),
                      missing=frozenset(), only_text=frozenset()):
    """Count the PDF crops that the page job did not read (SPEC-090: the ledger of the page job).

    The Office readers of the other kinds note a picture they did not read themselves; the PDF crops are read in
    `read_office_slots`, which notes nothing, so the refusals are counted here. Only the default route is counted.

    SPEC-117 part 4: this runs once, after the last `keep_one_reading`. `no_text` holds the picture numbers of the
    full-page scans whose page ended with no text from any reader; each is counted once, as `no_ocr`, in place of the
    page job's reason (or with none, when the page job gave none). An outage of the page model (SPEC-327 B2) and a setting (SPEC-339) keep
    their reason: nobody has looked at that scan, and it is read when the model is back or set up; not so for the scans of `local`, which
    the second local reader has read.

    `left_out` holds the numbers of the pictures whose image the worker left out of the note, `scans` those of the
    full-page scans. A picture with neither its image nor a reading is a loss: it is counted `image_not_kept` in place of a
    reason that is none with the image kept. A scan whose page has text in the note is no loss, and keeps its reason.

    `missing` holds the numbers of the scans whose text is known to be missing from the note: each is counted once, as
    `text_incomplete`.

    `only_text` holds the numbers of the pictures that are only text of the note: nothing of them is unread, so none is counted."""
    def counted(picture, reason):
        if picture in left_out and reason in NO_LOSS_WITH_IMAGE and (picture not in scans or picture in no_text):
            return "image_not_kept"
        return reason

    if trial.default and kind == "pdf":
        for picture, reason in unread.items():
            if picture in only_text or picture in local and reason in OUTAGE | SETTINGS:
                continue
            if reason not in OUTAGE:
                nothing_there = picture in no_text and reason not in SETTINGS
                reason = "text_incomplete" if picture in missing else "no_ocr" if nothing_there else reason
            note_not_run(counted(picture, reason))
        for picture in sorted((set(no_text) | set(missing)) - set(unread)):
            note_not_run(counted(picture, "text_incomplete" if picture in missing else "no_ocr"))


def prepare_office(
    trial, path, kind, digest, epoch, unit, roles, trace, *, deadline=None
):
    """Build a digest-scoped candidate and publish the receipt bound to this conversion unit."""
    from . import docx, pptx, pdf_text, xlsx
    from ..sheet_reader import UNSUPPORTED

    office = docling_office_trial
    if not isinstance(unit, str) or not unit:
        raise ComparisonError("configure", "comparison_unit_missing")
    name = f"{digest}.{epoch}"
    receipt = trial.directory / (name + ".json")
    receipt.unlink(missing_ok=True)
    source, identity = read_verified_input(
        path, digest, MAX_SOURCE_BYTES, limit_reason="source_limit"
    )
    verify = lambda: check_source_identity(path, identity)
    base = {
        "source_sha256": digest,
        "mode": trial.mode,
        "kind": kind,
        "epoch": epoch,
        "unit": unit,
    }
    starts = 0
    preflight = {}
    # Part 10: under the profile, on the default route, a fidelity check of the module's own reading that Docling's
    # output does not meet leaves the file unchecked and logged, once, instead of holding it.
    profile = (
        kind != "pdf"
        and trial.default
        and os.environ.get("MEMORY_OS_DSH_PROFILE") is not None
    )
    unowned = []

    def unchecked_by(error):
        unowned.append(str(error))
        if len(unowned) == 1:
            trace(
                8,
                "DOCLING_OWNERSHIP_UNCHECKED",
                kind=kind,
                **code_facts(str(error)),
            )

    try:
        if len(source) > (MAX_SOURCE_BYTES if kind == "pdf" else SOURCE_LIMIT):
            office.hold("source_limit")
        try:
            admission = office.admit(source, kind, trace, profile=profile)
        except office.Unowned as error:
            if not profile:
                raise
            unchecked_by(error)
            admission = office.admit(source, kind, trace, profile=True, unchecked=True)
        # The worker is bound to the facts of the bytes it reads (the reading copy's, when a page was scaled); the
        # receipt's preflight adds the list of scaled pages (SPEC-117 part 2).
        preflight = admission.facts | ({"scaled": admission.scaled} if admission.scaled else {})
        verify()
        trace(
            8,
            "DOCLING_OFFICE_PREFLIGHT",
            kind=kind,
            outcome="admitted",
            bytes_count=len(admission.wire),
        )
        if admission.scaled:
            trace(
                8,
                "PDF_PAGES_SCALED",
                pages=len(admission.scaled),
                smallest_factor=f"{min(entry['factor'] for entry in admission.scaled):.3f}",
                largest_side_pt=math.floor(max(max(entry["width"], entry["height"]) for entry in admission.scaled) + 0.5),
            )
        starts = 1
        pages = len(admission.facts["pages"]) if kind == "pdf" else None
        limit = docling_route.worker_seconds(pages)
        trace(8, "DOCLING_OFFICE_WORKER_START", kind=kind, **({"pages": pages, "limit": limit} if pages else {}))
        started = monotonic()
        reply = read_worker(
            trial,
            kind,
            admission.wire,
            deadline=deadline,
            raster_guard=admission.facts if kind == "pdf" else None,
            pages=pages,
        )
        duration = int((monotonic() - started) * 1000)
        versions = reply["versions"]
        if (
            versions.get("docling") != "2.99.0"
            or versions.get("docling-core") != "2.82.0"
            or versions.get("tokenizer_sha256")
            != "21106b6d7dab2952c1d496fb21d5dc9db75c28ed361a05f5020bbba27810dd08"
            or reply["metrics"].get("transport_sha256") != office.sha(admission.wire)
        ):
            raise ComparisonError("worker", "comparison_office_worker_identity")
        verify()
        retained = (
            (copy.deepcopy(reply), copy.deepcopy(admission.pictures))
            if profile and not admission.unchecked
            else None
        )
        try:
            items, aliases = office.reconcile(admission, kind, source, reply)
        except office.Unowned as error:
            if retained is None:
                raise
            unchecked_by(error)
            # The first reconcile changed the reply and the slot list in place: start from the copies.
            reply, admission.pictures = retained
            admission.unchecked = True
            items, aliases = office.reconcile(admission, kind, source, reply)
        turned = reply["metrics"].get("turned_pages", [])
        if not isinstance(turned, list) or not all(type(page) is int for page in turned):
            raise ComparisonError("worker", "comparison_reply_invalid")
        admission.recognised = frozenset(
            region["page"] for region in reply["metrics"].get("ocr_regions", ()) if region["text"].strip())
        admission.turned = frozenset(turned)
        lost = []
        if admission.expected is not None:
            from .docx_copy import missing as lost_paragraphs

            lost = lost_paragraphs(admission.expected, items)
            if lost:
                note_not_run("text_incomplete", len(lost))
        elif "copy_failed" in admission.facts:
            note_not_run("text_incomplete")
        if kind == "docx" and profile:
            trace(8, "DOCX_COPY_READ", outcome="written" if admission.expected is not None else "as_it_was",
                  **admission.facts.get("copy", {}), missing=len(lost))
        # Validate all locations, assets and table byte ownership before the page role is reachable.
        directory = digest + ".assets"
        office.render_office(items, kind, admission, {}, directory)
        verify()
        readings, unread, ledger = office.read_office_slots(
            admission, kind, roles, digest, verify, trace, default=trial.default
        )
        for reason, count in admission.pruned.items():
            note_not_run(reason, count)
        # SPEC-115: Granite reads the full-page scans the page model did not read. Never on a trial-listed digest.
        granite = (
            granite_route.pdf_scans(items, admission, digest, deadline, trace)
            if kind == "pdf" and trial.default
            else None
        )
        scan_facts = {}
        decisions = {}
        try:
            local = granite.read() if granite is not None else None
            before = items
            items, replaced, scan_facts = office.keep_one_reading(before, kind, admission, local, readings=readings, decisions=decisions)
            try:
                body, records, assets = office.render_office(
                    items, kind, admission, readings, directory
                )
            except ComparisonError:
                if not local:
                    raise
                # A defect the validation missed: render again without any Granite item, and go on (part 3 step 7).
                granite.fail("granite_reply_invalid")
                local = {}
                items, replaced, scan_facts = office.keep_one_reading(before, kind, admission, local, readings=readings, decisions=decisions)
                body, records, assets = office.render_office(
                    items, kind, admission, readings, directory
                )
            if granite is not None:
                granite.finish(trace)
        finally:
            # FINISHED, then DROPPED once, from the last reading kept (a redo replaces the facts); render logs nothing.
            if granite is not None:
                granite.finish(trace)
            if scan_facts:
                trace(8, "DOCLING_SCAN_OCR_DROPPED", **scan_facts)
        # SPEC-117 parts 2 and 4, once per conversion, after the last `keep_one_reading`: the locations become the
        # original's, and the unread crops are counted (a scan whose page has no text is counted `no_ocr`).
        if scan_facts:
            from . import scan_merge
            for scan in office.scans_by_number(items).values():
                page = scan["location"]["page"]
                if page in decisions:
                    trace(8, "SCAN_RECONCILED", page=page, **decisions[page])
                else:
                    scan_merge.trace_single(trace, [i for i in items if i["location"].get("page") == page],
                                            "page", page, page in (local or {}))
        # While the page model is away or not set up a picture waits for it as any other does: those are not looked at.
        only_text = office.only_text(admission, items, {
            picture for picture, reason in unread.items() if reason not in OUTAGE | SETTINGS
        }) if trial.default and kind == "pdf" else frozenset()
        office.to_original_points(admission, records, reply["metrics"])
        scans = office.scans_by_number(items) if kind == "pdf" else {}
        no_text = office.scans_without_text(items, admission) if kind == "pdf" else frozenset()
        note_unread_crops(
            trial, kind, unread, no_text,
            {number for number, scan in scans.items() if scan["location"]["page"] in (local or {})},
            {item["location"]["picture"] for item in items if item.get("left_out") and "picture" in item["location"]},
            set(scans),
            {number for number in no_text if scans[number]["location"]["page"] in admission.recognised}
            | office.turned_scans(scans, admission, local),
            only_text,
        )
        if left_out_count := sum(1 for item in items if item.get("left_out")):
            trace(8, "DOCLING_PICTURES_LEFT_OUT", kind=kind, count=left_out_count)
    except (
        office.Held,
        docx.DocxRefusal,
        pptx.PptxError,
        xlsx.XlsxError,
        pdf_text.PdfReadError,
        ComparisonError,
    ) as error:
        reason = (
            error.reason
            if isinstance(error, (ComparisonError, docx.DocxRefusal))
            else str(error)
        )
        if isinstance(error, office.Held) and error.facts:
            preflight = error.facts
        _write(
            receipt,
            json.dumps(
                base
                | {
                    "status": "held",
                    "reason": reason,
                    "office": {
                        "preflight": preflight,
                        "worker_starts": starts,
                        "slots": [],
                    },
                },
                ensure_ascii=False,
            ).encode(),
        )
        unsupported = reason in docx.UNSUPPORTED | UNSUPPORTED["xlsx"] | {
            "pptx_not_presentation",
            "pptx_legacy_binary",
            "pptx_encrypted",
        }
        held_copy = (
            {key: error.facts[key] for key in ("copy", "error_class") if key in error.facts}
            if isinstance(error, office.Held)
            else {}
        )
        trace(
            9,
            "DOCLING_OFFICE_HELD",
            reason="docling_held",
            docling_reason=reason,
            worker_starts=starts,
            **held_copy,
        )
        raise ComparisonError(
            "unsupported" if unsupported else "scope", reason
        ) from None
    trace(8, "DOCLING_COMPARISON_EXTRACTED", items=len(items), duration_ms=duration)
    if table_text := reply["metrics"].get("table_text"):
        # SPEC-121 part 1.8: the lines the worker recovered from a table and the words it could not, counted
        if (not isinstance(table_text, list) or len(table_text) > (PDF_ITEM_LIMIT if kind in {"pdf", "docx"} else 8192) or not all(
                isinstance(entry, dict) and type(entry.get("page")) is int
                and (entry.get("table") is None or (isinstance(entry["table"], str) and re.fullmatch(r"#/tables/[0-9]+", entry["table"])))
                and all(type(entry.get(key, 0)) is int and entry.get(key, 0) >= 0 for key in ("lines", "dropped"))
                for entry in table_text)):
            raise ComparisonError("worker", "comparison_reply_invalid")
        trace(8, "DOCLING_TABLE_TEXT_RECOVERED", kind="pdf", pages=len({entry["page"] for entry in table_text}),
              tables=len(table_text), lines=sum(entry.get("lines", 0) for entry in table_text),
              dropped=sum(entry.get("dropped", 0) for entry in table_text))
    if admission.read_once:
        trace(8, "PDF_TABLE_READ_ONCE", **admission.read_once)
    proposals = [[aliases.get(ref, ref) for ref in chunk] for chunk in reply["chunks"]]
    if replaced or local:
        # A proposal that named a left-out OCR item names its page's scan instead, once (SPEC-090 amendment 2); on a
        # page a local model read it names the page's Granite items (SPEC-115 part 3 step 8).
        page_of = {item["id"]: item["location"].get("page") for item in before}
        page_of.update({ref: page for page, reading in (local or {}).items() for ref in reading.ids})
        proposals = granite_route.rewrite_proposals(proposals, replaced, local or {}, page_of)
    from .scan_merge import remap
    proposals = remap(records, proposals)
    chunks = None
    reason = None
    try:
        if "mdfy-v3-0-" in body or TEXT_MARKER.search(body):
            raise ComparisonError("handoff", "comparison_reserved_marker")
        chunks = project(body, records, proposals)
    except ComparisonError as error:
        reason = error.reason
    markdown = render_note(
        body,
        digest,
        identity[2],
        READER,
        kind=kind,
        extra={
            "media_type": admission.book.media_type
            if kind == "xlsx"
            else MEDIA_TYPES[kind]
        },
    )
    if len(markdown.encode()) > MAX_MARKDOWN_BYTES:
        raise ComparisonError("render", "comparison_office_markdown_limit")
    report = base | {
        "markdown_sha256": office.sha(body.encode()),
        "note_sha256": office.sha(markdown.encode()),
        "items": records,
        "chunks": chunks,
        "status": "failed" if reason else "ready",
        "reason": reason,
        "versions": versions,
        "metrics": reply["metrics"]
        | {
            "docling_proposals": reply["chunks"],
            "projected_proposals": proposals,
            "worker_ms": duration,
            "worker_egress": EGRESS,
            "asset_count": len(assets),
            "assets": sorted(assets),
            "supplement_count": sum(
                bool(i["location"].get("supplement")) for i in records
            )
            + sum(len(i["location"].get("display_supplements", [])) for i in records),
        },
        "office": {
            "preflight": preflight,
            "worker_starts": starts,
            "slots": admission.pictures,
            "requests": ledger,
            "readings": len(readings),
            "unread": unread,
            "ownership": "unchecked" if admission.unchecked else "checked",
            "ownership_reasons": unowned,
            "pruned": admission.pruned,
            **({"in_tables": admission.in_tables} if admission.in_tables else {}),
            **({"missing_paragraphs": lost[:1000]} if lost else {}),
        },
    }
    if scan_facts:
        report["scan_merge"] = 1
    if granite is not None and (granite.pages or granite.kept_ocr or granite.worked):
        report["office"]["granite"] = granite.receipt("pages")
    encoded = json.dumps(report, ensure_ascii=False, allow_nan=False).encode()
    if len(encoded) > REPLY_LIMIT:
        raise ComparisonError("scope", "comparison_office_receipt_limit")
    verify()
    if assets:
        asset_dir = trial.directory / directory
        asset_dir.mkdir(exist_ok=True)
        for filename, data in assets.items():
            _write(asset_dir / filename, data)
    _write(receipt, encoded)
    trace(
        8,
        "DOCLING_COMPARISON_HANDOFF",
        outcome=report["status"],
        **code_facts(reason),
        count=len(chunks or []),
    )
    return (
        markdown,
        identity,
        {
            "reader": READER,
            "epoch": epoch,
            "unit": unit,
            "note_sha256": report["note_sha256"],
            "comparison_receipt_sha256": office.sha(encoded),
            "readings": len(readings),
        },
    )


def read_office_receipt(directory, digest, epoch, unit, markdown, provenance):
    try:
        with (directory / f"{digest}.{epoch}.json").open("rb") as stream:
            data = stream.read(REPLY_LIMIT + 1)
        header, body = split_note(markdown)
        report = json.loads(data)
        if (
            len(data) > REPLY_LIMIT
            or docling_office_trial.sha(data) != provenance["comparison_receipt_sha256"]
            or report["mode"] != docling_office_trial.MODE
            or report["kind"] not in docling_office_trial.KINDS
            or (digest, epoch, unit)
            != (report["source_sha256"], report["epoch"], report["unit"])
            or (epoch, unit) != (bound_epoch(provenance), provenance["unit"])
            or (header["sha256"], header["converter"], header["kind"])
            != (digest, READER, report["kind"])
            or report["note_sha256"] != provenance["note_sha256"]
            or report["note_sha256"] != docling_office_trial.sha(markdown.encode())
            or report["markdown_sha256"] != docling_office_trial.sha(body.encode())
        ):
            raise ValueError
        office = report.get("office", {})
        if office.get("ownership", "checked") not in {"checked", "unchecked"} or not (
            isinstance(office.get("ownership_reasons", []), list)
            and all(isinstance(r, str) for r in office.get("ownership_reasons", []))
        ):
            raise ValueError
        for filename in report["metrics"]["assets"]:
            if not re.fullmatch(r"[a-f0-9]{64}\.(?:png|jpg)", filename):
                raise ValueError
            with (directory / (digest + ".assets") / filename).open("rb") as asset:
                if (
                    hashlib.file_digest(asset, "sha256").hexdigest()
                    != filename.partition(".")[0]
                ):
                    raise ValueError
        return report
    except KeyError, TypeError, OSError, ValueError, RecursionError:
        raise ComparisonError("handoff", "comparison_office_receipt_invalid") from None
