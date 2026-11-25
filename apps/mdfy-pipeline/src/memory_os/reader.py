"""Read and convert the exact bytes identified by a host version digest."""

import hashlib
import logging
import os
import re
import stat
from dataclasses import dataclass
from time import monotonic
from uuid import uuid4

from .converters.pdf_text import READER, PageReader, PdfReadError, extract_text
from .converters.text import READER as TEXT_READER, TextConversionError, convert_text
from .notes import render_note
from .provenance import NativePage


logger = logging.getLogger(__name__)
PDF_SIGNATURE = b"%PDF-"
MAX_SOURCE_BYTES = 50 * 1024 * 1024


@dataclass(frozen=True)
class ReadResult:
    """Outcome of a conversion, correlated to the operation log by operation_id."""

    operation_id: str
    sha256: str | None
    reader: str | None
    markdown: str | None
    reason: str | None
    pages: dict[str, int] | None = None
    eligible_text: str = ""
    native_pages: tuple[NativePage, ...] = ()
    visual_answers: dict[int, str] | None = None
    spans: list[dict] | None = None
    identity: tuple[int, int, int, int, int] | None = None
    visual_evidence: dict[int, dict] | None = None
    frontmatter_unclosed: bool = False


class SourceError(Exception):
    """An anticipated file or input failure with a stable reason code."""


def _regular_file(info: os.stat_result) -> None:
    if not stat.S_ISREG(info.st_mode):
        raise SourceError("unsupported_source")


def _identity(info: os.stat_result) -> tuple[int, int, int, int, int]:
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _confirm_source(path: str, descriptor: int, initial: os.stat_result) -> None:
    try:
        current = os.stat(path, follow_symlinks=False)
    except FileNotFoundError as error:
        raise SourceError("source_changed") from error
    if _identity(initial) != _identity(os.fstat(descriptor)) or _identity(initial) != _identity(current):
        raise SourceError("source_changed")


def check_source_identity(path: str, identity: tuple[int, int, int, int, int]) -> None:
    """Check the name still identifies the version verified by the reread."""
    try:
        current = os.stat(path, follow_symlinks=False)
    except FileNotFoundError as error:
        raise SourceError("source_missing") from error
    except OSError as error:
        raise SourceError("source_unreadable") from error
    if _identity(current) != identity:
        raise SourceError("source_changed")


def read_host_pdf(path: str | os.PathLike[str], expected_sha256: str, *,
                  page_reader: PageReader | None = None) -> ReadResult:
    """Convert an absolute path for a known version and return Markdown or a reason."""
    return _read_source(path, expected_sha256, page_reader=page_reader)


def read_eligible_text(path: str | os.PathLike[str], expected_sha256: str, *,
                       legacy_hyphens: bool = False) -> ReadResult:
    """Reverify native pages locally; the old hyphen rendering authenticates pending conversions."""
    return _read_source(path, expected_sha256, layer_only=True, legacy_hyphens=legacy_hyphens)


def read_host_text(path: str | os.PathLike[str], expected_sha256: str) -> ReadResult:
    """Convert the exact host version to a text note without dispatching a model."""
    return _read_source(path, expected_sha256, text=True)


def read_unrecognized(path: str | os.PathLike[str], expected_sha256: str) -> ReadResult:
    """Reverify an unrecognized host version before returning its refusal."""
    return _read_source(path, expected_sha256, unrecognized=True)


def _read_source(path: str | os.PathLike[str], expected_sha256: str, *,
              page_reader: PageReader | None = None, layer_only: bool = False,
              unrecognized: bool = False, text: bool = False, legacy_hyphens: bool = False) -> ReadResult:
    operation_id = uuid4().hex
    start = monotonic()
    sha256 = None
    reader = None
    stage = "validation"

    function_name = "read_host_text" if text else "read_eligible_text" if layer_only else "read_host_pdf"

    def event(importance: int, block: str, *, function: str = function_name,
              **facts: str | int) -> None:
        details = " ".join(f"{key}={value}" for key, value in facts.items())
        level = logging.DEBUG if importance < 7 else logging.INFO
        if importance == 10:
            level = logging.ERROR
        logger.log(
            level, "[IMP:%d][%s][%s] operation_id=%s sha256=%s reader=%s %s",
            importance, function, block, operation_id, sha256 or "-", reader or "-", details,
        )

    event(7, "STARTED")
    try:
        if not isinstance(expected_sha256, str) or not re.fullmatch(r"[0-9a-fA-F]{64}", expected_sha256):
            raise SourceError("invalid_digest")
        sha256 = expected_sha256.lower()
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
            # One bounded in-memory image lets the digest and parser use exactly the same bytes.
            with os.fdopen(fd, "rb", closefd=False) as source:
                content = source.read(initial.st_size + 1)
            event(8, "SOURCE_READ", bytes_read=len(content))

            stage = "identity"
            _confirm_source(path, fd, initial)
            if len(content) != initial.st_size or hashlib.sha256(content).hexdigest() != sha256:
                raise SourceError("source_changed")
            event(9, "IDENTITY_VERIFIED")

            stage = "route"
            if text:
                reader = TEXT_READER
                event(9, "ROUTE_SELECTED", kind="text")
                stage = "normalize"
                converted = convert_text(content, sha256, event)
                body_bytes = len(converted.body.encode("utf-8"))
                event(9, "TEXT_NORMALIZED", raw_bytes=len(content), body_bytes=body_bytes,
                      local_bytes=converted.eligible_start_byte,
                      frontmatter_unclosed=int(converted.frontmatter_unclosed),
                      encoding=converted.encoding, basis=converted.basis)
                stage = "final_identity"
                _confirm_source(path, fd, initial)
                event(9, "SOURCE_CONFIRMED")
                event(9, "NOTE_RENDERED", characters=len(converted.markdown))
                event(9, "FINISHED", outcome="success", duration_ms=int((monotonic() - start) * 1000))
                return ReadResult(
                    operation_id, sha256, reader, converted.markdown, None,
                    spans=_text_spans(body_bytes, converted.eligible_start_byte),
                    identity=_identity(initial), frontmatter_unclosed=converted.frontmatter_unclosed,
                )

            if not content:
                raise SourceError("empty_source")
            if unrecognized or not content.startswith(PDF_SIGNATURE):
                raise SourceError("unsupported_format")
            reader = READER
            event(9, "ROUTE_SELECTED", kind="pdf")

            stage = "extract"
            event(7, "EXTRACTION_STARTED")
            extraction_error = None
            extracted = None
            try:
                if page_reader is None and not layer_only:
                    extracted = extract_text(content, event)
                else:
                    extracted = extract_text(content, event, page_reader=page_reader, layer_only=layer_only,
                                             legacy_hyphens=legacy_hyphens)
            except PdfReadError as error:
                if error.pages is None:
                    raise
                extraction_error = error

            markdown = None
            if extracted is not None:
                event(9, "TEXT_EXTRACTED", pages=extracted.page_count, characters=len(
                    extracted.eligible_text if layer_only else extracted.body))
                if not layer_only:
                    stage = "render"
                    markdown = render_note(extracted.body, sha256, len(content), reader)
                    event(9, "NOTE_RENDERED", characters=len(markdown))

            stage = "final_identity"
            _confirm_source(path, fd, initial)
            event(9, "SOURCE_CONFIRMED")
            if extraction_error is not None:
                stage = "extract"
                raise extraction_error

        finally:
            os.close(fd)
    except Exception as error:
        failure_details = {}
        if isinstance(error, (SourceError, PdfReadError, TextConversionError)):
            reason = error.args[0]
        elif isinstance(error, FileNotFoundError):
            reason = "source_missing"
        elif isinstance(error, OSError) and stage in {"open", "read", "identity", "final_identity"}:
            reason = "source_unreadable"
        elif isinstance(error, TypeError) and stage == "validation":
            reason = "invalid_path"
        else:
            reason = "unexpected_error"
        if isinstance(error, PdfReadError) and error.page is not None:
            failure_details["page"] = error.page
        if isinstance(error, TextConversionError) and error.check:
            failure_details["check"] = error.check
        cause = error.__cause__ if isinstance(error, (SourceError, PdfReadError, TextConversionError)) else None
        event(10, "FAILED", stage=stage, reason=reason, error_class=type(cause or error).__name__,
              **failure_details)
        event(7, "FINISHED", outcome="failed", reason=reason, duration_ms=int((monotonic() - start) * 1000))
        pages = error.pages if isinstance(error, PdfReadError) else None
        return ReadResult(operation_id, sha256, reader, None, reason, pages)

    event(9, "FINISHED", outcome="success", duration_ms=int((monotonic() - start) * 1000))
    return ReadResult(operation_id, sha256, reader, markdown, None, extracted.pages, extracted.eligible_text,
                      extracted.native_pages, extracted.visual_answers, extracted.spans, _identity(initial),
                      extracted.visual_evidence)


def _text_spans(body_bytes: int, eligible_start: int) -> list[dict]:
    spans = []
    if eligible_start:
        spans.append({"start_byte": 0, "end_byte": eligible_start, "eligible": False})
    if eligible_start < body_bytes:
        spans.append({"start_byte": eligible_start, "end_byte": body_bytes, "eligible": True})
    return spans
