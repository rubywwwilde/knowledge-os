"""Opt-in, digest-scoped Docling conversion for the isolated development trial."""

import base64
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import subprocess
from time import monotonic

from .. import visual_input as visual
from ..language import language_hint
from ..markdown_escape import escape_block
from ..not_run import note_not_run
from ..notes import MAX_MARKDOWN_BYTES, render_note
from ..reader import SourceError, _identity, check_source_identity


READER = "docling"
MAX_SOURCE_BYTES = 2_000_000
MAX_REPLY_BYTES = 12_000_000
WORD_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
_CHILD = str(Path(__file__).with_name("docling_child.py"))


def interpreter(kind: str, digest: str) -> str | None:
    """A separate interpreter is selected only for explicitly listed versions."""
    if kind in {"docx", "pdf"} and digest in os.environ.get("MEMORY_OS_DOCLING_ALLOWED_SHA256", "").split(","):
        return os.environ.get("MEMORY_OS_DOCLING_PYTHON") or None
    return None


def _valid_pdf_location(position: dict) -> bool:
    if set(position) != {"page", "bbox"} or type(position["page"]) is not int or not 1 <= position["page"] <= 16:
        return False
    box = position["bbox"]
    if type(box) is not dict or set(box) != {"l", "t", "r", "b", "coord_origin"}:
        return False
    coordinates = [box[key] for key in ("l", "t", "r", "b")]
    try:
        if any(type(value) not in (int, float) or not math.isfinite(value) for value in coordinates):
            return False
    except OverflowError:
        return False
    left, top, right, bottom = coordinates
    origin = box["coord_origin"]
    return left < right and ((origin == "TOPLEFT" and top < bottom)
                             or (origin == "BOTTOMLEFT" and bottom < top))


def extract(path, digest, kind, python, trace):
    started = monotonic()
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_SOURCE_BYTES:
                raise SourceError("source_changed")
            content = stream.read(MAX_SOURCE_BYTES + 1)
            identity = _identity(info)
            if (len(content) != info.st_size or hashlib.sha256(content).hexdigest() != digest
                    or _identity(os.fstat(stream.fileno())) != identity):
                raise SourceError("source_changed")
            check_source_identity(path, identity)
    except FileNotFoundError:
        raise SourceError("source_missing") from None
    except OSError:
        raise SourceError("source_unreadable") from None

    if not Path(python).is_absolute():
        raise ValueError("interpreter path must be absolute")
    env = {
        "PATH": os.defpath,
        "HF_HUB_CACHE": os.environ.get("HF_HUB_CACHE", str(Path.home() / ".cache/huggingface/hub")),
        "HF_HUB_OFFLINE": "1",
        "HF_HUB_DISABLE_TELEMETRY": "1",
        "TRANSFORMERS_OFFLINE": "1",
        "DO_NOT_TRACK": "1",
    }
    child = subprocess.run([python, "-I", "-B", _CHILD, kind], input=content, stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, env=env, timeout=90, check=True)
    if len(child.stdout) > MAX_REPLY_BYTES:
        raise ValueError("Docling reply too large")
    blocks = json.loads(child.stdout)
    if type(blocks) is not list or not blocks or len(blocks) > 512:
        raise ValueError("invalid blocks")
    pictures = 0
    for block in blocks:
        if type(block) is not dict:
            raise ValueError("invalid block")
        if set(block) == {"text", "heading"} and type(block["text"]) is str and type(block["heading"]) is bool:
            block["text"].encode("utf-8")
            continue
        if set(block) != {"png", "location"} or type(block["png"]) is not str or type(block["location"]) is not dict:
            raise ValueError("invalid picture block")
        position = block["location"]
        if kind == "pdf" and not _valid_pdf_location(position):
            raise ValueError("invalid picture location")
        if kind == "docx" and position:
            raise ValueError("unexpected picture location")
        block["png"] = base64.b64decode(block["png"], validate=True)
        if not block["png"].startswith(visual.PNG_SIGNATURE):
            raise ValueError("invalid PNG")
        pictures += 1
    if pictures > visual.MAX_DECODES:
        raise ValueError("too many pictures")
    # Decode the whole reply before either step can send data to a model.
    for block in blocks:
        if "png" in block:
            picture = visual.normalize_picture(block["png"], "image/png")
            if isinstance(picture, visual.PictureRefusal):
                raise ValueError("invalid PNG in Docling reply")
            block["png"] = picture
    check_source_identity(path, identity)
    trace(8, "READER_RETURNED", outcome="done", route=READER, reason="-",
          duration_ms=int((monotonic() - started) * 1000))
    return blocks, identity


def read_pictures(blocks, roles, digest, confirm_source, trace):
    session = visual.open_visual_session(roles, digest)
    language = language_hint("\n".join(block["text"] for block in blocks if "text" in block))
    language = language or roles.visual_language
    readings = []

    def picture_trace(importance, event, *, function=None, **facts):
        # The worker trace already writes its function in the log envelope.
        trace(importance, event, **facts)

    for number, picture in enumerate((block["png"] for block in blocks if "png" in block), 1):
        trace(8, "PICTURE_FOUND", picture=number, media_type="image/png", bytes=len(picture.data), placements=1)
        confirm_source()
        answer = visual.read_visual("picture", number, picture, "", session, picture_trace,
                                    mode="mixed", language=language)
        if isinstance(answer, visual.VisualRefusal) and answer.reason == "model_abstained":
            confirm_source()
            answer = visual.read_visual("picture", number, picture, "", session, picture_trace,
                                        mode="scan", language=language)
        if isinstance(answer, visual.VisualReading):
            readings.append({"text": answer.text})
        else:
            trace(9, "PICTURE_UNREAD", picture=number, reason=answer.reason)
            note_not_run(answer.reason)
            readings.append({"reason": answer.reason})
    session.summarize(trace)
    return readings


def assemble(blocks, readings, digest, kind, size):
    """Build a replayable base with eligible native text and separate picture blocks."""
    parts, spans, locations = [], [], []
    offset = 0
    read_count = 0
    native = False
    saved = iter(readings)

    def append(text, eligible):
        nonlocal offset
        end = offset + len(text.encode("utf-8"))
        if end > offset:
            spans.append({"start_byte": offset, "end_byte": end, "eligible": eligible})
            parts.append(text)
            offset = end

    for index, block in enumerate(blocks, 1):
        if parts:
            append("\n\n", False)
        if "text" in block:
            text = escape_block(block["text"].replace("\r\n", "\n").replace("\r", "\n")).strip()
            if text:
                native = True
                append(f"## {text}" if block["heading"] else text, True)
            continue
        number = len(locations) + 1
        entry = next(saved, None)
        if type(entry) is not dict or len(entry) != 1:
            raise ValueError("invalid reading")
        locations.append({"picture": number, "block": index, **block["location"]})
        if isinstance(text := entry.get("text"), str) and text:
            read_count += 1
            append(f"[Picture {number}]\n\n**Picture {number} · model reading**\n\n"
                   f"{escape_block(text)}\n\n**End of picture {number}**", False)
        elif isinstance(reason := entry.get("reason"), str) and re.fullmatch(r"[a-z][a-z0-9_]{0,63}", reason):
            append(f"[Picture {number}]\n\n**Picture {number} not read: {reason}.**", False)
        else:
            raise ValueError("invalid reading")
    end_of_readings = object()
    if next(saved, end_of_readings) is not end_of_readings or not native and not locations:
        raise ValueError("incomplete readings or empty document")
    append("\n", False)
    body = "".join(parts)
    extra = {"pictures": len(locations), "pictures_read": read_count,
             "pictures_unread": len(locations) - read_count, "picture_locations": locations}
    if kind == "docx":
        extra = {"media_type": WORD_MEDIA_TYPE, **extra}
    markdown = render_note(body, digest, size, READER, kind=kind, extra=extra)
    if len(markdown.encode("utf-8")) > MAX_MARKDOWN_BYTES:
        raise ValueError("note too large")
    return markdown, body, spans, read_count
