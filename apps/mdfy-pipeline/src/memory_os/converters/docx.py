"""Read a DOCX into source-linked Markdown: native layer, pictures, header, re-derivation (SPEC-015)."""

import hashlib
import io
import logging
import os
import re
from dataclasses import dataclass, field
from importlib import metadata
from time import monotonic
from uuid import uuid4

import mammoth
import yaml

from .. import visual_input
from ..language import language_hint
from ..not_run import note_not_run
from ..notes import MAX_MARKDOWN_BYTES
from ..page_gate import OUTAGE
from ..reader import (MAX_SOURCE_BYTES, SourceError, _confirm_source, _identity, _regular_file,
                      check_source_identity)
from .docx_archive import CENSUS_KEYS, DocxRefusal, Inspected, inspect_docx, unwrap_fields
from .docx_render import (RENDERER_VERSION, PICTURE_PREFIX, Rendered, Renderer, assemble, hint_text, native_text_for)

logger = logging.getLogger(__name__)

KIND = "docx"
MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
READER = f"mammoth {metadata.version('mammoth')}; mdfy-docx {RENDERER_VERSION}"
UNSUPPORTED = {"empty_source", "not_docx", "docx_variant_unsupported", "docx_encrypted", "docx_legacy_binary"}
STYLE_NAME = re.compile(r"[A-Za-z0-9 _.-]{1,100}")
BUILT_IN_HEADING = re.compile(r"heading ?[1-6]", re.IGNORECASE)
MEDIA = re.compile(r"[a-z0-9][a-z0-9.+-]{0,60}/[a-z0-9][a-z0-9.+-]{0,60}")


def shown_media_type(declared: str | None) -> str:
    """The part's content type, lower-cased, when it then has the form of a media type; else `other`. It is the
    only form that reaches the trace and the JSON."""
    lowered = (declared or "").lower()
    return lowered if MEDIA.fullmatch(lowered) else "other"


INSPECT_LIMIT = 64
INSPECT_SECONDS = 120
DECORATIVE_EDGE = 48


@dataclass
class DocxResult:
    operation_id: str
    sha256: str | None
    outcome: str
    reason: str | None = None
    check: str | None = None
    markdown: str | None = None
    counts: dict | None = None
    pictures: list[dict] = field(default_factory=list)
    spans: list[dict] | None = None
    provenance: dict | None = None
    reading_ranges: dict[int, list[int]] | None = None
    identity: tuple | None = None
    has_native_text: bool = False

    def to_json(self) -> dict:
        return {
            "operation_id": self.operation_id, "sha256": self.sha256, "outcome": self.outcome,
            "reason": self.reason, "check": self.check, "markdown": self.markdown, "counts": self.counts,
            "pictures": self.pictures, "spans": self.spans, "provenance": self.provenance,
            "reading_ranges": self.reading_ranges,
        }


class _YamlDumper(yaml.SafeDumper):
    def ignore_aliases(self, data):
        return True


_YamlDumper.add_representer(
    list, lambda dumper, data: dumper.represent_sequence("tag:yaml.org,2002:seq", data, flow_style=True))


def render_header(sha256: str, size: int, properties: dict, census: dict, readings: dict[int, tuple[int, int]]) -> str:
    header = {"kind": KIND, "media_type": MEDIA_TYPE, "sha256": sha256, "size_bytes": size, "converter": READER}
    if properties:
        header["docx_properties"] = dict(properties)
    header["docx_census"] = {key: census[key] for key in CENSUS_KEYS}
    if readings:
        header["picture_readings"] = [[number, start, end] for number, (start, end) in sorted(readings.items())]
    return yaml.dump(header, Dumper=_YamlDumper, allow_unicode=True, width=float("inf"), sort_keys=False)


def render_note(header: str, body: str) -> str:
    return f"---\n{header}---\n\n{body}"


def _style_map(inspected: Inspected) -> str:
    """The fixed style map: Title, plus custom paragraph styles whose outline level is 0 to 5."""
    lines = ["p[style-name='Title'] => h1:fresh"]
    styles = inspected.styles
    taken = {"title"}
    for entry in styles.values():
        name = entry.get("name")
        if (entry.get("type") != "paragraph" or not name or not STYLE_NAME.fullmatch(name)
                or BUILT_IN_HEADING.fullmatch(name) or name.lower() in taken):
            continue
        current, steps, seen, level = entry, 0, set(), None
        while current is not None and steps <= 10:
            outline = current.get("outline")
            if outline is not None:
                level = int(outline) if outline.isdigit() and int(outline) <= 5 else None
                break
            based = current.get("based")
            if based in seen:
                break
            seen.add(based)
            current = styles.get(based)
            steps += 1
        if level is not None:
            taken.add(name.lower())
            lines.append(f"p[style-name='{name}'] => h{level + 1}:fresh")
    return "\n".join(lines)


@dataclass
class NativeLayer:
    rendered: Rendered
    pictures: dict[str, tuple[bytes, str]]
    warnings: int
    html_bytes: int


def native_layer(inspected: Inspected, event) -> NativeLayer:
    """Convert the verified package with mammoth, then render the HTML to blocks."""
    unwrapped = unwrap_fields(inspected)
    event(9, "FIELDS_UNWRAPPED", fields=inspected.fields)
    package = io.BytesIO(unwrapped if unwrapped is not None else inspected.content)
    pictures: dict[str, tuple[bytes, str]] = {}
    read_parts: dict[str, str] = {}  # archive entry name -> digest, for each picture part already read
    failed_parts: set[str] = set()   # archive entry names whose open or read failed

    def convert_image(image):
        """Each picture part is read from the archive at most once per conversion, keyed by its entry name, which
        the opened file object carries. A later placement reuses the digest, or, for a part that failed, is dropped
        without reading."""
        try:
            with image.open() as handle:
                name = getattr(handle, "name", None)
                if name in failed_parts:
                    return {"src": "docx-dropped"}
                digest = read_parts.get(name) if name is not None else None
                if digest is None:
                    try:
                        data = handle.read()
                    except Exception:
                        if name is not None:
                            failed_parts.add(name)
                        raise
                    digest = hashlib.sha256(data).hexdigest()
                    pictures.setdefault(digest, (data, image.content_type or ""))
                    if name is not None:
                        read_parts[name] = digest
        except Exception:  # remote, missing or unreadable: no placement, counted by the census
            return {"src": "docx-dropped"}
        return {"src": PICTURE_PREFIX + digest}

    try:
        result = mammoth.convert_to_html(
            package, style_map=_style_map(inspected), include_embedded_style_map=False,
            external_file_access=False, convert_image=mammoth.images.img_element(convert_image))
    except Exception as error:
        raise DocxRefusal("docx_malformed", stage="render", check="reader",
                          error_class=type(error).__name__) from None
    warnings = sum(1 for message in result.messages if message.type == "warning")
    rendered = Renderer().render(result.value)
    event(9, "NATIVE_LAYER_RENDERED", blocks=len(rendered.blocks), body_bytes=rendered.body_bytes,
          warnings=warnings, pictures=len(rendered.order), placements=sum(rendered.placements.values()))
    return NativeLayer(rendered, pictures, warnings, len(result.value))


def _read_pictures(layer: NativeLayer, digest: str, event, visual, roles,
                   past_limit=frozenset()) -> tuple[dict[int, str], dict[int, str], set[int]]:
    """Handle each picture once, in number order. Returns the readings, the unread reasons, and the pictures
    whose two readings found nothing readable (SPEC-015, "Pictures" step 7). The caller has counted the numbers of `past_limit`,
    which are past the number of pictures a file may have read."""
    rendered = layer.rendered
    session = visual.open_visual_session(roles, digest)
    readings: dict[int, str] = {}
    unread: dict[int, str] = {}
    no_content: set[int] = set()
    inspected_count = 0
    spent = 0.0
    language = None
    computed = False   # the conversion's one code, computed when the first picture reaches `read_visual`
    for number, picture_digest in enumerate(rendered.order, 1):
        data, media_type = layer.pictures[picture_digest]
        event(8, "PICTURE_FOUND", picture=number, media_type=shown_media_type(media_type), bytes=len(data),
              placements=rendered.placements[number])

        def refuse(reason: str) -> None:
            unread[number] = reason
            note_not_run(reason)
            event(9, "PICTURE_UNREAD", picture=number, reason=reason)

        if number in past_limit:
            unread[number] = "picture_count_limit"
            event(9, "PICTURE_UNREAD", picture=number, reason="picture_count_limit")
            continue
        refusal = session.admit("picture", number, "mixed")
        if refusal is not None:
            refuse(refusal.reason)
            continue
        if inspected_count >= INSPECT_LIMIT or spent > INSPECT_SECONDS:
            refuse("picture_budget")
            continue
        inspected_count += 1
        started = monotonic()
        info = visual.inspect_picture(data, media_type)
        spent += monotonic() - started
        if isinstance(info, visual.PictureRefusal):
            refuse(info.reason)
            continue
        unit = info.units[0]
        if unit.width <= DECORATIVE_EDGE and unit.height <= DECORATIVE_EDGE:
            refuse("picture_decorative")
            continue
        normalized = visual.normalize_picture(data, media_type, unit=1, session=session)
        if isinstance(normalized, visual.PictureRefusal):
            if normalized.reason == "model_budget":
                session.record("model_budget", number, "mixed")   # the decode budget, as `admit` would have said
            refuse(normalized.reason)
            continue
        event(9, "PICTURE_NORMALIZED", picture=number, width=normalized.width, height=normalized.height,
              bytes_count=len(normalized.data), steps=normalized.steps, mode=normalized.mode)
        index = next(i for i, block in enumerate(rendered.blocks) if number in block.pictures)
        if not computed:
            language = language_hint(hint_text(rendered.blocks)) or session.roles.visual_language
            computed = True
        reading = visual.read_visual("picture", number, normalized, native_text_for(rendered.blocks, index),
                                     session, event, mode="mixed", language=language)
        # A picture the mixed reading finds no figure in may still be a scan of a page with text: one
        # transcription of the same picture, in the document's language, inside the same session and its
        # budget, and with no native text beside it. Only that refusal earns the second request (SPEC-015).
        scanned = isinstance(reading, visual.VisualRefusal) and reading.reason == "model_abstained"
        if scanned:
            reading = visual.read_visual("picture", number, normalized, "", session, event, mode="scan",
                                         language=language)
        if isinstance(reading, visual.VisualRefusal):
            refuse(reading.reason)
            if scanned and reading.reason == "model_abstained":
                no_content.add(number)
            continue
        answer = reading.text.replace("\r\n", "\n").replace("\r", "\n").strip() if isinstance(reading.text, str) else ""
        if not answer:
            # An answer with nothing in it is a refusal in the same words; after the scan it is the last word.
            refuse("model_abstained" if scanned else "model_answer_invalid")
            if scanned:
                no_content.add(number)
            continue
        readings[number] = answer
    session.summarize(event)
    return readings, unread, no_content


def _finish(inspected: Inspected, layer: NativeLayer, readings: dict[int, str], sha256: str, size: int,
            event, no_content: set[int] | frozenset[int] = frozenset(), unread: dict[int, str] | None = None) -> tuple[str, "object", dict]:
    """Place the readings, count what the body leaves out, write the note. A file of pictures alone, of which an outage or the limit left
    one (`unread`), is a note that says of each that it was not read."""
    rendered = layer.rendered
    native = any(text.strip("\t\n\r ") for block in rendered.blocks for text, eligible, _ in block.pieces if eligible)
    later = {number: f"the picture could not be read ({reason})" for number, reason in (unread or {}).items()} \
        if not native and not readings and not OUTAGE.isdisjoint((unread or {}).values()) else {}
    assembled = assemble(rendered.blocks, readings, no_content, unread=later)
    census = dict(inspected.census)
    census["pictures"] = len(rendered.order)
    census["pictures_read"] = len(readings)
    census["pictures_unread"] = len(rendered.order) - len(readings)
    census["converter_warnings"] = layer.warnings
    if not native and not readings and not later:
        raise DocxRefusal("visual_unread" if rendered.order else "empty_source", stage="render")
    for number in sorted(readings):
        start, end = assembled.readings[number]
        event(9, "PICTURE_PLACED", picture=number, start_byte=start, end_byte=end)
    header = render_header(sha256, size, inspected.properties, census, assembled.readings)
    markdown = render_note(header, assembled.body)
    if len(markdown.encode("utf-8")) > MAX_MARKDOWN_BYTES:
        raise DocxRefusal("markdown_limit", stage="render")
    event(9, "NOTE_RENDERED", markdown_bytes=len(markdown.encode("utf-8")), spans=len(assembled.spans),
          pictures_read=census["pictures_read"], pictures_unread=census["pictures_unread"])
    return markdown, assembled, census


def _picture_report(layer: NativeLayer, readings, unread, assembled) -> list[dict]:
    report = []
    for number, digest in enumerate(layer.rendered.order, 1):
        data, media_type = layer.pictures[digest]
        entry = {"picture": number, "media_type": shown_media_type(media_type), "bytes": len(data),
                 "placements": layer.rendered.placements[number], "read": number in readings,
                 "reason": unread.get(number)}
        if number in assembled.readings:
            entry["start_byte"], entry["end_byte"] = assembled.readings[number]
        report.append(entry)
    return report


def _provenance(markdown: str, spans: list[dict], readings: dict[int, str],
                no_content: set[int] | frozenset[int] = frozenset()) -> dict:
    provenance = {"epoch": 0, "note_sha256": hashlib.sha256(markdown.encode("utf-8")).hexdigest(),
                  "spans": spans, "visual_answers": {str(n): t for n, t in sorted(readings.items())}}
    if no_content:
        provenance["not_read"] = sorted(no_content)
    return provenance


def _event_factory(function: str, operation_id: str, state: dict):
    def event(importance: int, block: str, *, function: str = function, **facts) -> None:
        details = " ".join(f"{key}={value}" for key, value in facts.items())
        level = logging.DEBUG if importance < 7 else logging.INFO
        if importance == 10:
            level = logging.ERROR
        logger.log(level, "[IMP:%d][%s][%s] operation_id=%s sha256=%s %s", importance, function, block,
                   operation_id, state["sha256"] or "-", details)

    return event


def _run(function: str, path, expected_sha256: str, work, *, visual, roles) -> DocxResult:
    """The source-reading sequence of reader._read_source, with `work(content, size, event)` inside."""
    operation_id = uuid4().hex
    started = monotonic()
    state = {"sha256": None}
    event = _event_factory(function, operation_id, state)
    stage = "validation"
    event(7, "STARTED")
    try:
        if not isinstance(expected_sha256, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", expected_sha256):
            raise SourceError("invalid_digest")
        state["sha256"] = sha256 = expected_sha256.lower()
        path = os.fspath(path)
        if not isinstance(path, str) or not path.startswith("/") or "\0" in path:
            raise SourceError("invalid_path")
        event(9, "VALIDATED")

        stage = "open"
        named = os.stat(path, follow_symlinks=False)
        _regular_file(named)
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            initial = os.fstat(fd)
            _regular_file(initial)
            if _identity(named) != _identity(initial):
                raise SourceError("source_changed")
            event(8, "SOURCE_OPENED", size_bytes=initial.st_size)

            stage = "read"
            if initial.st_size > MAX_SOURCE_BYTES:
                raise SourceError("source_limit")
            with os.fdopen(fd, "rb", closefd=False) as source:
                content = source.read(initial.st_size + 1)
            event(8, "SOURCE_READ", bytes_read=len(content))

            stage = "identity"
            _confirm_source(path, fd, initial)
            if len(content) != initial.st_size or hashlib.sha256(content).hexdigest() != sha256:
                raise SourceError("source_changed")
            event(9, "IDENTITY_VERIFIED")
            event(9, "ROUTE_SELECTED", kind=KIND)

            stage = "convert"
            result = work(content, sha256, event)
            stage = "final_identity"
            _confirm_source(path, fd, initial)
            event(9, "SOURCE_CONFIRMED")
            result.identity = _identity(initial)
        finally:
            os.close(fd)
    except Exception as error:
        check = None
        failed_stage = stage
        if isinstance(error, DocxRefusal):
            reason, check, failed_stage = error.reason, error.check, error.stage
            error_class = error.error_class
        elif isinstance(error, SourceError):
            reason, error_class = error.args[0], type(error.__cause__ or error).__name__
        elif isinstance(error, FileNotFoundError):
            reason, error_class = "source_missing", type(error).__name__
        elif isinstance(error, OSError) and stage in {"open", "read", "identity", "final_identity"}:
            reason, error_class = "source_unreadable", type(error).__name__
        elif isinstance(error, TypeError) and stage == "validation":
            reason, error_class = "invalid_path", type(error).__name__
        else:
            reason, error_class = "unexpected_error", type(error).__name__
        facts = {"stage": failed_stage, "reason": reason, "error_class": error_class}
        if check:
            facts["check"] = check
        event(10, "FAILED", **facts)
        outcome = "unsupported" if reason in UNSUPPORTED else "failed"
        event(7, "FINISHED", outcome="failed", reason=reason, duration_ms=int((monotonic() - started) * 1000))
        return DocxResult(operation_id, state["sha256"], outcome, reason, check)
    event(9, "FINISHED", outcome="success", duration_ms=int((monotonic() - started) * 1000))
    result.operation_id = operation_id
    return result


def _admit_and_render(content: bytes, event) -> tuple[Inspected, NativeLayer]:
    inspected = inspect_docx(content, event)
    return inspected, native_layer(inspected, event)


def read_host_docx(path, expected_sha256: str, *, visual=visual_input, roles=None) -> DocxResult:
    """Convert the exact host version to a DOCX note. No model is called without a page role."""
    def work(content, sha256, event):
        inspected, layer = _admit_and_render(content, event)
        readings, unread, no_content = _read_pictures(layer, sha256, event, visual, roles)
        markdown, assembled, census = _finish(inspected, layer, readings, sha256, len(content), event, no_content, unread)
        return DocxResult(
            "", sha256, "done", markdown=markdown, counts=census,
            pictures=_picture_report(layer, readings, unread, assembled), spans=assembled.spans,
            provenance=_provenance(markdown, assembled.spans, readings, no_content),
            reading_ranges={n: list(r) for n, r in assembled.readings.items()})

    return _run("read_host_docx", path, expected_sha256, work, visual=visual, roles=roles)


def reverify_docx(path, expected_sha256: str, saved: dict, *, visual=visual_input, roles=None) -> DocxResult:
    """Re-derive the stored note from the verified bytes and the saved readings, with no model."""
    def invalid(check: str):
        return DocxRefusal("docx_note_invalid", stage="render", check=check)

    def work(content, sha256, event):
        stored = saved.get("markdown") if isinstance(saved, dict) else None
        provenance = saved.get("provenance") if isinstance(saved, dict) else None
        if (not isinstance(stored, str) or not isinstance(provenance, dict)
                or not isinstance(provenance.get("visual_answers"), dict)):
            raise invalid("provenance")
        inspected, layer = _admit_and_render(content, event)
        answers: dict[int, str] = {}
        for key, text in provenance["visual_answers"].items():
            if not (isinstance(key, str) and key.isdigit() and 1 <= int(key) <= len(layer.rendered.order)):
                raise invalid("ordinal")
            if (not isinstance(text, str) or not text or text != text.strip() or "\r" in text):
                raise invalid("answer")
            answers[int(key)] = text
        not_read = provenance.get("not_read", [])
        if (not isinstance(not_read, list)
                or any(type(number) is not int or not 1 <= number <= len(layer.rendered.order) for number in not_read)):
            raise invalid("not_read")
        no_content = set(not_read)
        if len(no_content) != len(not_read) or no_content.intersection(answers):
            raise invalid("not_read")
        event(9, "READINGS_REPLACED", readings=len(answers))
        markdown, assembled, census = _finish(inspected, layer, answers, sha256, len(content), event, no_content)
        try:
            stored_header = yaml.safe_load(stored.split("\n---\n\n", 1)[0][4:]) if stored.startswith("---\n") else None
        except yaml.YAMLError:
            stored_header = None
        if not isinstance(stored_header, dict):
            raise invalid("note")
        if stored_header.get("converter") != READER:
            raise invalid("converter")
        if stored_header.get("docx_census") != {key: census[key] for key in CENSUS_KEYS}:
            raise invalid("census")
        if markdown != stored or provenance.get("note_sha256") != hashlib.sha256(markdown.encode("utf-8")).hexdigest():
            raise invalid("note")
        if provenance.get("spans") != assembled.spans:
            raise invalid("spans")
        event(9, "REVERIFIED")
        return DocxResult(
            "", sha256, "done", markdown=markdown, counts=census,
            pictures=_picture_report(layer, answers, {}, assembled), spans=assembled.spans,
            provenance=_provenance(markdown, assembled.spans, answers, no_content),
            reading_ranges={n: list(r) for n, r in assembled.readings.items()},
            has_native_text=layer.rendered.has_native_text)

    return _run("reverify_docx", path, expected_sha256, work, visual=visual, roles=roles)


__all__ = ["DocxResult", "READER", "read_host_docx", "reverify_docx", "check_source_identity"]
