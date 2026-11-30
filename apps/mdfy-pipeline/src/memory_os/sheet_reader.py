"""Read and convert the exact bytes of an XLSX workbook or a CSV file identified by a host version digest.

One module serves both kinds: the kind is the host's hint and is never inferred from a file name. A conversion
verifies the source as `reader.py` does, converts the native layer, reads qualifying embedded pictures with the
page model (XLSX only) and returns the note, its spans and the provenance a later re-derivation needs.
"""

import hashlib
import importlib
import logging
import os
import re
from dataclasses import dataclass
from time import monotonic
from uuid import uuid4

from .converters import csv_table, xlsx
from .not_run import note_not_run
from .converters.pptx_package import PptxError
from .converters.xlsx_package import XlsxError, translate
from .language import language_hint
from .markdown_escape import escape_block
from .model_roles import ModelError, ModelRoles
from .notes import MAX_MARKDOWN_BYTES
from .reader import MAX_SOURCE_BYTES, SourceError, _confirm_source, _identity, _regular_file

logger = logging.getLogger(__name__)
UNIT = "sheet"
MODE = "mixed"
KINDS = {"xlsx": (xlsx.READER, "sheets"), "csv": (csv_table.READER, "table")}
UNSUPPORTED = {
    "xlsx": {"empty_source", "unsupported_format", "xlsx_not_workbook", "xlsx_encrypted", "xlsx_legacy_binary",
             "xlsx_binary_unsupported", "xlsx_strict_unsupported"},
    "csv": {"empty_source", "unsupported_format", "csv_not_text", "csv_encoding_unsupported"},
}


@dataclass(frozen=True)
class SheetResult:
    """Outcome of a conversion, correlated to the operation log by operation_id."""

    operation_id: str
    sha256: str | None
    reader: str | None
    outcome: str
    reason: str | None
    markdown: str | None
    summary: dict | None = None
    spans: list | None = None
    provenance: dict | None = None
    model: str | None = None
    kind: str = "xlsx"
    reading_ranges: dict | None = None

    def to_json(self) -> dict:
        """The object the scenario prints: `sheets` for a workbook, `table` for a CSV."""
        return {"operation_id": self.operation_id, "sha256": self.sha256, "reader": self.reader,
                "outcome": self.outcome, "reason": self.reason, "markdown": self.markdown,
                KINDS[self.kind][1]: self.summary, "spans": self.spans, "provenance": self.provenance,
                "model": self.model}


def _load_visual():
    """Import the shared picture input only when a page role is configured."""
    return importlib.import_module("memory_os.visual_input")


def _refusal(outcome):
    """A refusal carries `reason` and no `text`; a reading carries `text`."""
    return None if hasattr(outcome, "text") else getattr(outcome, "reason", "model_answer_invalid")


def read_host_xlsx(path, expected_sha256: str, **options) -> SheetResult:
    return convert("xlsx", path, expected_sha256, **options)


def read_host_csv(path, expected_sha256: str, **options) -> SheetResult:
    return convert("csv", path, expected_sha256, **options)


def reverify_xlsx(path, expected_sha256: str, saved: dict, **options) -> SheetResult:
    return convert("xlsx", path, expected_sha256, saved=saved if saved is not None else {}, **options)


def reverify_csv(path, expected_sha256: str, saved: dict, **options) -> SheetResult:
    return convert("csv", path, expected_sha256, saved=saved if saved is not None else {}, **options)


def convert(kind: str, path, expected_sha256: str, *, roles: ModelRoles | None = None, saved: dict | None = None,
            visual=None) -> SheetResult:
    """Convert (or, with `saved`, re-derive) a workbook or CSV file for a known version.

    `roles` defaults to `ModelRoles.from_env()`. `visual` lets a caller supply the picture-input module; it is
    imported lazily, and only when the page role is set, otherwise.
    """
    function = ("reverify_" if saved is not None else "read_host_") + kind
    operation_id = uuid4().hex
    start = monotonic()
    sha256 = None
    reader = None
    stage = "validation"
    noun = xlsx if kind == "xlsx" else csv_table

    def event(importance: int, block: str, *, function: str = function, **facts) -> None:
        details = " ".join(f"{key}={value}" for key, value in facts.items())
        level = logging.DEBUG if importance < 7 else logging.ERROR if importance == 10 else logging.INFO
        logger.log(level, "[IMP:%d][%s][%s] operation_id=%s sha256=%s reader=%s %s",
                   importance, function, block, operation_id, sha256 or "-",
                   kind if reader else "-", details)

    event(7, "STARTED", mode="reverify" if saved is not None else "convert")
    try:
        if not isinstance(expected_sha256, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", expected_sha256):
            raise SourceError("invalid_digest")
        sha256 = expected_sha256.lower()
        path = os.fspath(path)
        if not isinstance(path, str) or not path.startswith("/") or "\0" in path:
            raise SourceError("invalid_path")
        event(9, "VALIDATED")

        stage = "roles"
        if roles is None:
            roles = ModelRoles.from_env()
        event(8, "ROLES_READY", page=int(roles.page_role is not None), text=int(roles.text_role is not None))

        stage = "open"
        named = os.stat(path, follow_symlinks=False)
        _regular_file(named)
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            initial = os.fstat(descriptor)
            _regular_file(initial)
            if _identity(named) != _identity(initial):
                raise SourceError("source_changed")
            event(8, "SOURCE_OPENED", size_bytes=initial.st_size)

            stage = "read"
            if initial.st_size > MAX_SOURCE_BYTES:
                raise SourceError("source_limit")
            with os.fdopen(descriptor, "rb", closefd=False) as source:
                content = source.read(initial.st_size + 1)
            event(8, "SOURCE_READ", bytes_read=len(content))

            stage = "identity"
            _confirm_source(path, descriptor, initial)
            if len(content) != initial.st_size or hashlib.sha256(content).hexdigest() != sha256:
                raise SourceError("source_changed")
            event(9, "IDENTITY_VERIFIED")

            readings: dict[int, str] = {}
            unread: dict[int, str] = {}
            stage = "route"
            reader = KINDS[kind][0]
            if kind == "xlsx":
                xlsx.refuse_container(content)
            event(9, "ROUTE_SELECTED", kind=kind)

            if kind == "xlsx":
                stage = "inspect"
                book = xlsx.open_book(content, event)
                stage = "read"
                native = xlsx.read_native(book, len(content), event)
                if saved is not None:
                    stage = "reverify"
                    readings, unread = _saved_readings(saved)
                else:
                    stage = "pictures"
                    readings, unread = _read_pictures(native, book, roles, sha256, visual, event)
                stage = "render"
                try:
                    rendered = xlsx.render(native, readings, unread)
                except xlsx.NoteInvalid:
                    event(9, "XLSX_REVERIFIED", outcome="mismatch", spans=0)
                    raise
                markdown = xlsx.render_note(native, rendered, sha256)
                summary, ranges = rendered.summary, rendered.reading_ranges
            else:
                stage = "read"
                native = csv_table.read_native(content, event)
                stage = "render"
                rendered = csv_table.render(native)
                markdown = csv_table.render_note(native, rendered, sha256)
                summary, ranges = rendered.summary, None
            body_bytes = len(rendered.body.encode("utf-8"))
            if len(markdown.encode("utf-8")) > MAX_MARKDOWN_BYTES:
                raise SourceError("markdown_limit")
            note_sha256 = hashlib.sha256(markdown.encode("utf-8")).hexdigest()
            provenance = {"epoch": 0, "note_sha256": note_sha256, "spans": rendered.spans}
            if kind == "xlsx":
                provenance["readings"] = {str(n): text for n, text in sorted(readings.items())}
                provenance["unread"] = {str(n): reason for n, (decision, reason) in sorted(rendered.decisions.items())
                                        if decision == "unread"}
            if saved is not None:
                stage = "reverify"
                match = _matches(saved, markdown, rendered.spans, summary, provenance, sha256, readings, kind)
                event(9, "XLSX_REVERIFIED" if kind == "xlsx" else "CSV_REVERIFIED",
                      outcome="match" if match else "mismatch", spans=len(rendered.spans))
                if not match:
                    raise noun.NoteInvalid()
            event(9, "NOTE_RENDERED", characters=len(markdown), body_bytes=body_bytes, spans=len(rendered.spans),
                  eligible_bytes=rendered.eligible_bytes)

            stage = "final_identity"
            _confirm_source(path, descriptor, initial)
            event(9, "SOURCE_CONFIRMED")
        finally:
            os.close(descriptor)
    except Exception as error:
        extra = {}
        reason = _reason(error, stage, kind, extra, saved is not None)
        if saved is not None and kind == "csv" and reason == "csv_note_invalid" and \
                isinstance(error, csv_table.CsvError):
            event(9, "CSV_REVERIFIED", outcome="mismatch", spans=0)
        event(10, "FAILED", stage=stage, reason=reason, error_class=type(error).__name__, **extra)
        event(7, "FINISHED", outcome="failed", reason=reason, duration_ms=int((monotonic() - start) * 1000))
        outcome = "unsupported" if reason in UNSUPPORTED[kind] else "failed"
        return SheetResult(operation_id, sha256, reader, outcome, reason, None, kind=kind)

    event(9, "FINISHED", outcome="success", duration_ms=int((monotonic() - start) * 1000))
    # A re-derivation makes no call: the model is the one the saved result names, already checked against its readings.
    model = saved.get("model") if saved is not None else (roles.page if readings else None)
    return SheetResult(operation_id, sha256, reader, "done", None, markdown, summary, rendered.spans, provenance,
                       model, kind, ranges)


def _reason(error: Exception, stage: str, kind: str, extra: dict, rederiving: bool = False) -> str:
    """The stable reason for a failure, with `check` and `limit` recorded in `extra`.

    A CSV that the current setting no longer reads the way it was read cannot give the stored note back, so a
    re-derivation says `csv_note_invalid` for it (SPEC-019, "Re-derivation").
    """
    if isinstance(error, PptxError):
        try:
            error = translate(error)
        except PptxError:
            return "unexpected_error"
    if rederiving and isinstance(error, csv_table.CsvError):
        return "csv_note_invalid"
    if isinstance(error, (XlsxError, csv_table.CsvError)):
        if error.check:
            extra["check"] = error.check
        if error.limit:
            extra["limit_kind"] = error.limit
        return error.args[0]
    if isinstance(error, (xlsx.NoteInvalid, csv_table.NoteInvalid)):
        return f"{kind}_note_invalid"
    if isinstance(error, (SourceError, ModelError)):
        return error.args[0]
    if isinstance(error, FileNotFoundError):
        return "source_missing"
    if isinstance(error, OSError) and stage in {"open", "read", "identity", "final_identity"}:
        return "source_unreadable"
    if isinstance(error, TypeError) and stage == "validation":
        return "invalid_path"
    return "unexpected_error"


# -- re-derivation -------------------------------------------------------------------------


def _saved_readings(saved: dict) -> tuple[dict[int, str], dict[int, str]]:
    try:
        provenance = saved["provenance"]
        readings = {int(key): text for key, text in provenance["readings"].items()}
        unread = {int(key): reason for key, reason in provenance["unread"].items()}
    except (KeyError, TypeError, ValueError, AttributeError):
        raise xlsx.NoteInvalid() from None
    if not all(isinstance(text, str) for text in readings.values()):
        raise xlsx.NoteInvalid()
    return readings, unread


def _matches(saved: dict, markdown: str, spans: list, summary: dict, provenance: dict, sha256: str, readings: dict,
             kind: str) -> bool:
    """Require the stored note, spans, summary and provenance to equal the re-derived ones."""
    named = saved.get("model")
    if not (named is None or isinstance(named, str)) or (named is not None) != bool(readings):
        return False
    return (saved.get("sha256") == sha256 and saved.get("markdown") == markdown and saved.get("spans") == spans
            and saved.get(KINDS[kind][1]) == summary and saved.get("provenance") == provenance)


# -- pictures ------------------------------------------------------------------------------


def _read_pictures(native, book, roles, digest, visual, event):
    """Decide pictures in source order and transcribe when a mixed reading abstains."""
    readings: dict[int, str] = {}
    unread: dict[int, str] = {}
    accepted: dict[str, int] = {}
    package = native.package
    session = None
    stopped = None
    module = visual
    language = None
    computed = False   # the conversion's one code, computed when the first picture reaches `reuse` or `read_visual`

    def decided(picture, decision, reason=None):
        facts = {"sheet": picture.sheet, "picture": picture.number, "decision": decision}
        if reason:
            facts["reason"] = reason
        event(9, "XLSX_PICTURE_DECIDED", **facts)

    announced = set()

    def refuse(picture, reason):
        unread[picture.number] = reason
        note_not_run(reason)
        if picture.number not in announced:  # a tried picture was announced as read; it is logged once
            decided(picture, "unread", reason)

    for picture in native.order:
        if isinstance(picture, int):
            event(9, "XLSX_PICTURE_DECIDED", sheet=picture, picture=0, decision="linked")
            continue
        if not picture.qualifies:
            decided(picture, "decorative")
            continue
        if picture.media_part in accepted:
            decided(picture, "duplicate")
            continue
        if roles.page_role is None:
            refuse(picture, "model_not_configured")
            continue
        if stopped:
            refuse(picture, stopped)
            continue
        if module is None:
            module = _load_visual()
        if session is None:
            session = module.open_visual_session(roles, digest)
        if package.media_check(picture.media_part):
            refuse(picture, "picture_limit")
            continue
        if (picture.declared_type or "").lower() in xlsx.UNSUPPORTED_PICTURE_TYPES:
            refuse(picture, "picture_unsupported")
            continue
        refusal = session.admit(UNIT, picture.sheet, MODE)
        if refusal is not None:
            refuse(picture, refusal.reason)
            if refusal.reason == "model_budget":
                stopped = refusal.reason
            continue
        try:
            data = package.read_media(picture.media_part)
        except PptxError:
            refuse(picture, "picture_malformed")
            continue
        if not computed:
            language = language_hint(book.language_text()) or session.roles.visual_language
            computed = True
        outcome = session.reuse(data, 1, MODE, picture.sheet, event, language=language)
        scanned = False
        if outcome is None:
            outcome = session.reuse(data, 1, "scan", picture.sheet, event, language=language)
            scanned = outcome is not None
        if outcome is None:
            normalized = module.normalize_picture(data, picture.declared_type, session=session)
            del data
            reason = getattr(normalized, "reason", None)
            if reason is not None:
                if reason == "model_budget":
                    session.record(reason, picture.sheet, MODE)   # the decode budget, as `admit` would have said
                    stopped = reason
                refuse(picture, reason)
                continue
            announced.add(picture.number)
            decided(picture, "read")
            outcome = module.read_visual(UNIT, picture.sheet, normalized, picture.native_text, session, event,
                                         mode=MODE, language=language)
            if _refusal(outcome) == "model_abstained":
                scanned = True
                outcome = module.read_visual(UNIT, picture.sheet, normalized, "", session, event,
                                             mode="scan", language=language)
            del normalized
        else:
            del data
            announced.add(picture.number)
            decided(picture, "read")
        reason = _refusal(outcome)
        text = None if reason else (outcome.text or "").strip("\n")
        if reason is None and not text.strip():
            reason = "model_abstained"
        if reason is not None:
            refuse(picture, reason)
            if reason in ("model_budget", "model_output_limit"):
                stopped = reason
            continue
        if scanned:
            text = escape_block(text)
        readings[picture.number] = text
        accepted[picture.media_part] = picture.number
        event(9, "XLSX_PICTURE_READ", sheet=picture.sheet, picture=picture.number, characters=len(text),
              claims=len(getattr(outcome, "claims", ()) or ()), credits=len(getattr(outcome, "credits", ()) or ()))
    if session is not None:
        session.summarize(event)
    return readings, unread
