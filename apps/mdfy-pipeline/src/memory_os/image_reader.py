"""Read and convert the exact picture bytes identified by a host version digest (stage A entry point)."""

import hashlib
import logging
import os
import re
from dataclasses import dataclass
from time import monotonic
from uuid import uuid4

from .converters.image import READER, ImageConversionError, convert_picture, reverify_note
from .model_roles import ModelRoles
from .reader import MAX_SOURCE_BYTES, SourceError, _confirm_source, _identity, _regular_file

logger = logging.getLogger(__name__)
FUNCTION = "read_host_image"


@dataclass(frozen=True)
class ImageResult:
    operation_id: str
    sha256: str | None
    reader: str | None
    markdown: str | None
    reason: str | None
    pictures: dict | None = None
    model: str | None = None
    provenance: dict | None = None
    spans: list | None = None
    identity: tuple | None = None
    outcome: str | None = None
    reading_ranges: list | None = None
    body: str | None = None
    kind: str = "image"
    transcription_ranges: list[tuple[int, int, int]] | None = None


def read_host_image(path, sha256: str, *, roles: ModelRoles | None = None,
                    describe_mode: str | None = None) -> ImageResult:
    """Convert an absolute path for a known version and return Markdown or a reason."""
    return _run(path, sha256, roles or ModelRoles(), None, describe_mode)


def reverify_image(path, sha256: str, note: str, provenance: dict) -> ImageResult:
    """Re-derive a result from fresh bytes and the saved readings. No pixels are decoded and no model is called."""
    return _run(path, sha256, ModelRoles(), (note, provenance), None)


def _run(path, expected_sha256, roles, check, describe_mode=None) -> ImageResult:
    operation_id = uuid4().hex
    start = monotonic()
    sha256 = reader = None
    stage = "validation"

    def event(importance, block, *, function=FUNCTION, **facts):
        details = " ".join(f"{key}={value}" for key, value in facts.items())
        level = logging.DEBUG if importance < 7 else logging.INFO
        if importance == 10:
            level = logging.ERROR
        logger.log(level, "[IMP:%d][%s][%s] operation_id=%s sha256=%s reader=%s %s",
                   importance, function, block, operation_id, sha256 or "-", reader or "-", details)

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
            with os.fdopen(fd, "rb", closefd=False) as source:
                content = source.read(initial.st_size + 1)
            event(8, "SOURCE_READ", bytes_read=len(content))

            stage = "identity"
            _confirm_source(path, fd, initial)
            if len(content) != initial.st_size or hashlib.sha256(content).hexdigest() != sha256:
                raise SourceError("source_changed")
            event(9, "IDENTITY_VERIFIED")

            stage = "route"
            if not content:
                raise SourceError("empty_source")
            reader = READER
            event(9, "ROUTE_SELECTED", kind="image")

            if check is not None:
                stage = "reverify"
                try:
                    rebuilt = reverify_note(content, sha256, *check)
                except ValueError as error:
                    event(9, "REVERIFIED", outcome="failed", reason=error.args[0], spans=0, reading_ranges=0)
                    stage = "final_identity"
                    _confirm_source(path, fd, initial)
                    event(9, "FINISHED", outcome="failed", reason=error.args[0],
                          duration_ms=int((monotonic() - start) * 1000))
                    return ImageResult(operation_id, sha256, reader, None, error.args[0], outcome="failed")
                event(9, "REVERIFIED", outcome="verified", spans=len(rebuilt.spans),
                      reading_ranges=len(rebuilt.reading_ranges))
                stage = "final_identity"
                _confirm_source(path, fd, initial)
                event(9, "SOURCE_CONFIRMED")
                event(9, "FINISHED", outcome="success", duration_ms=int((monotonic() - start) * 1000))
                return ImageResult(operation_id, sha256, reader, rebuilt.markdown, None, spans=rebuilt.spans,
                                   identity=_identity(initial), outcome="verified",
                                   reading_ranges=[list(r) for r in rebuilt.reading_ranges], body=rebuilt.body,
                                   transcription_ranges=rebuilt.transcription_ranges)

            stage = "convert"
            converted = convert_picture(content, sha256, roles, event, describe_mode=describe_mode)
            event(9, "NOTE_RENDERED", characters=len(converted.markdown))
            stage = "final_identity"
            _confirm_source(path, fd, initial)
            event(9, "SOURCE_CONFIRMED")
        finally:
            os.close(fd)
    except Exception as error:
        if isinstance(error, (SourceError, ImageConversionError)):
            reason = error.args[0]
        elif isinstance(error, FileNotFoundError):
            reason = "source_missing"
        elif isinstance(error, OSError) and stage in {"open", "read", "identity", "final_identity"}:
            reason = "source_unreadable"
        elif isinstance(error, TypeError) and stage == "validation":
            reason = "invalid_path"
        else:
            reason = "unexpected_error"
        error_class = getattr(error, "error_class", "") if isinstance(error, ImageConversionError) else ""
        if isinstance(error, ImageConversionError):
            stage = error.stage
        event(10, "FAILED", stage=stage, reason=reason,
              error_class=error_class or type(error.__cause__ or error).__name__)
        event(7, "FINISHED", outcome="failed", reason=reason, duration_ms=int((monotonic() - start) * 1000))
        return ImageResult(operation_id, sha256, reader, None, reason)

    event(9, "FINISHED", outcome="success", duration_ms=int((monotonic() - start) * 1000))
    return ImageResult(operation_id, sha256, reader, converted.markdown, None, converted.pictures,
                       converted.model, converted.provenance, converted.assembled.spans, _identity(initial))
