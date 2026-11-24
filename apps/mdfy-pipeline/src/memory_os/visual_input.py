"""The shared picture input: local decoding in a child process and bounded page-model readings.

Standalone pictures and the pictures embedded in other documents pass through this module. The
service process never imports Pillow; every decode runs in `visual_child.py`.
"""

import hashlib
import inspect
import json
import re
import struct
import subprocess
import sys
from dataclasses import dataclass, replace
from pathlib import Path
from time import monotonic

from .converters.pdf_text import (MAX_ADDITIONS, MAX_IMAGE_EDGE, MAX_PNG_BYTES, MAX_PIXELS, PdfReadError,
                                  _normalize, _visual_answer)
from .model_roles import PAGE_BUDGET_SECONDS, PAGE_CALLS, ModelError, ModelRoles
from .visual_evidence import validate_visual_answer
from .visual_render import render_block
from .visual_structure import check_structure, validate_structure_shape

CHILD = str(Path(__file__).with_name("visual_child.py"))
INSPECT_SECONDS = 30
NORMALIZE_SECONDS = 60
MAX_DECODES = 16
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
# Refusals of page_reader that happen before its own request counter.
_UNCOUNTED = {"source_not_authorized", "page_not_authorized", "model_not_configured", "model_budget"}


@dataclass(frozen=True)
class PictureUnit:
    ordinal: int
    width: int
    height: int


@dataclass(frozen=True)
class PictureInfo:
    decoder_format: str
    media_type: str
    picture_format: str
    units: tuple[PictureUnit, ...]
    frames_ignored: int
    captured_at: str | None
    capture_invalid: int
    exif_tags_dropped: int
    declared_matches: bool | None
    decoder_warnings: int = 0
    decoder_stderr_bytes: int = 0
    duration_ms: int = 0


@dataclass(frozen=True)
class PictureRefusal:
    reason: str
    error_class: str = ""
    limit: str | None = None
    stage: str = "inspect"
    decoder_warnings: int = 0
    decoder_stderr_bytes: int = 0
    duration_ms: int = 0


@dataclass(frozen=True)
class NormalizedPicture:
    data: bytes
    media_type: str
    width: int
    height: int
    source_format: str
    steps: int
    mode: str
    unit: int = 1
    source_key: str = ""
    decoder_warnings: int = 0
    decoder_stderr_bytes: int = 0
    duration_ms: int = 0
    max_rss_bytes: int | None = None


@dataclass(frozen=True)
class VisualRefusal:
    reason: str
    error_class: str = ""


@dataclass(frozen=True)
class VisualReading:
    text: str
    claims: list
    credits: list
    dropped_claims: int = 0
    dropped_credits: int = 0
    reused: bool = False
    structure: dict | None = None      # a describe reading: the answer as returned
    kind: str | None = None
    fallback: str = "none"
    drops: dict | None = None
    checked: object = None


def _run_child(arguments, data, timeout):
    """Run the decoder child. Returns (header, payload, stderr_bytes) or a PictureRefusal."""
    started = monotonic()

    def refusal(reason, error_class, limit=None, stderr=0):
        return PictureRefusal(reason, error_class, limit, decoder_stderr_bytes=stderr,
                              duration_ms=int((monotonic() - started) * 1000))

    try:
        done = subprocess.run([sys.executable, "-I", CHILD, *arguments], input=data, env={},
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
    except subprocess.TimeoutExpired:
        return refusal("picture_limit", "TimeoutExpired", "time")
    except OSError as error:
        return refusal("picture_malformed", type(error).__name__)
    stderr = len(done.stderr)
    try:
        (length,) = struct.unpack(">I", done.stdout[:4])
        header = json.loads(done.stdout[4:4 + length])
        payload = done.stdout[4 + length:]
        if done.returncode != 0 or type(header) is not dict:
            raise ValueError()
    except (struct.error, ValueError):
        return refusal("picture_malformed", "ChildFailed", stderr=stderr)
    header["_stderr"] = stderr
    header["_ms"] = int((monotonic() - started) * 1000)
    return header, payload, stderr


def _failure(header, stage):
    return PictureRefusal(header["reason"], header.get("error_class", ""), header.get("limit"), stage,
                          sum(header.get("warnings", {}).values()), header["_stderr"], header["_ms"])


def inspect_picture(data: bytes, declared_media_type: str | None = None) -> PictureInfo | PictureRefusal:
    """Read headers and EXIF in the child, never pixels."""
    answer = _run_child(["inspect"], data, INSPECT_SECONDS)
    if isinstance(answer, PictureRefusal):
        return answer
    header, _, _ = answer
    if not header.get("ok"):
        return _failure(header, "inspect")
    media_type = header["media_type"]
    return PictureInfo(
        header["decoder_format"], media_type, header["picture_format"],
        tuple(PictureUnit(number, width, height) for number, (width, height) in enumerate(header["units"], 1)),
        header["frames_ignored"], header["captured_at"], header["capture_invalid"],
        header["exif_tags_dropped"],
        None if declared_media_type is None else declared_media_type == media_type,
        sum(header.get("warnings", {}).values()), header["_stderr"], header["_ms"])


def normalize_picture(data: bytes, declared_media_type: str | None = None, *, unit: int = 1,
                      session: "VisualSession | None" = None,
                      _report_rss: bool = False) -> NormalizedPicture | PictureRefusal:
    """Decode one unit to a bounded 8-bit PNG without metadata."""
    if session is not None:
        if session.decodes >= MAX_DECODES:
            return PictureRefusal("model_budget", "DecodeBudget", stage="normalize")
        session.decodes += 1
    answer = _run_child(["normalize", str(unit), *(["--rss"] if _report_rss else [])], data, NORMALIZE_SECONDS)
    if isinstance(answer, PictureRefusal):
        return PictureRefusal(answer.reason, answer.error_class, answer.limit, "normalize",
                              answer.decoder_warnings, answer.decoder_stderr_bytes, answer.duration_ms)
    header, png, _ = answer
    if not header.get("ok"):
        return _failure(header, "normalize")
    return NormalizedPicture(png, "image/png", header["width"], header["height"], header["source_format"],
                             header["steps"], header["mode"], unit, hashlib.sha256(data).hexdigest(),
                             sum(header.get("warnings", {}).values()), header["_stderr"], header["_ms"],
                             header.get("max_rss_bytes"))


class VisualSession:
    """One conversion's budget: at most 16 decodes and 16 requests in 600 seconds."""

    def __init__(self, roles: ModelRoles | None, digest: str):
        self.roles = roles or ModelRoles()
        self.digest = digest
        self.decodes = 0
        self.requests = 0
        self.additions = 0
        self.first_request = None
        self._read = self.roles.page_reader(digest)
        # The language code is forwarded only when the reader takes it (the shared language task adds it).
        parameters = inspect.signature(self._read).parameters
        # The describe request belongs to the shared reader; it is used only when the reader offers it.
        self._describes = "use_transcription" in parameters
        self.forwards_language = "language" in parameters or any(
            item.kind is inspect.Parameter.VAR_KEYWORD for item in parameters.values())
        self._accepted: dict[tuple, VisualReading] = {}

    def admit(self, unit: str, ordinal: int, mode: str, trace=None) -> VisualRefusal | None:
        """Say before any decoding whether a reading can be requested."""
        roles = self.roles
        reason = None
        if roles.page_role is None:
            reason = "model_not_configured"
        elif roles.allowed_digest is not None and self.digest != roles.allowed_digest:
            reason = "source_not_authorized"
        elif roles.allowed_digest is not None and ordinal not in roles.allowed_pages:
            reason = "visual_unit_not_authorized"
        elif self.requests >= PAGE_CALLS or (
                self.first_request is not None and monotonic() - self.first_request >= PAGE_BUDGET_SECONDS):
            reason = "model_budget"
        if reason is None:
            return None
        if trace is not None and reason != "model_not_configured":
            trace(8, "PAGE_MODEL_REFUSED", picture=ordinal, mode=mode, reason=reason, error_class="VisualRefusal")
        return VisualRefusal(reason, "VisualRefusal")

    @staticmethod
    def _key(raw_digest, unit_number, mode, language, transcription):
        """The last element is the SHA-256 of the remembered scan text (trimmed, LF), or "" when absent."""
        text = (transcription or "").replace("\r\n", "\n").replace("\r", "\n").strip()
        return (raw_digest, unit_number, mode, language, hashlib.sha256(text.encode()).hexdigest() if text else "")

    @property
    def can_describe(self) -> bool:
        return self._describes

    def reuse(self, data: bytes, unit_number: int, mode: str, ordinal: int, trace=None, *,
              language: str | None = None, transcription: str | None = None) -> VisualReading | None:
        """Return an earlier accepted reading of the same raw bytes, unit number, mode, code and transcription."""
        earlier = self._accepted.get(self._key(hashlib.sha256(data).hexdigest(), unit_number, mode, language,
                                               transcription))
        if earlier is None or len(earlier.text) + self.additions > MAX_ADDITIONS:
            return None
        self.additions += len(earlier.text)
        if trace is not None:
            facts = {"picture": ordinal, "mode": mode, "characters": len(earlier.text), "reused": 1}
            if earlier.kind:
                facts["kind"] = earlier.kind
            trace(9, "PAGE_MODEL_ACCEPTED", **facts)
        return replace(earlier, reused=True)


def open_visual_session(roles: ModelRoles | None, digest: str) -> VisualSession:
    return VisualSession(roles, digest)


def _png_within_limits(data: bytes) -> bool:
    if len(data) > MAX_PNG_BYTES or data[:8] != PNG_SIGNATURE or data[12:16] != b"IHDR":
        return False
    width, height = struct.unpack(">II", data[16:24])
    return 0 < max(width, height) <= MAX_IMAGE_EDGE and width * height <= MAX_PIXELS


def _mostly_repeated(answer: str, native_text: str) -> bool:
    """True when native paragraphs of 40+ characters make up at least half of the answer.

    Every occurrence counts, without overlap. Nothing is cut out of the answer.
    """
    text = _normalize(answer)
    covered = [False] * len(text)
    paragraphs = re.split(r"\n[^\S\n]*\n", native_text.replace("\r\n", "\n").replace("\r", "\n"))
    for paragraph in paragraphs:
        native = _normalize(paragraph)
        if len(native) < 40:
            continue
        position = text.find(native)
        while position >= 0:
            covered[position:position + len(native)] = [True] * len(native)
            position = text.find(native, position + len(native))
    return bool(text) and sum(covered) * 2 >= len(text)


def read_visual(unit: str, ordinal: int, picture: NormalizedPicture, native_text: str,
                session: VisualSession, trace, *, mode: str, language: str | None = None,
                transcription: str | None = None, use_transcription: bool = True) -> VisualReading | VisualRefusal:
    """Perform one bounded reading of a normalized picture.

    `native_text` is text of the source outside the picture, never the picture's own transcription.
    """
    refusal = session.admit(unit, ordinal, mode, trace)
    if refusal is not None:
        return refusal

    def refuse(reason, error):
        if reason != "model_not_configured":
            trace(8, "PAGE_MODEL_REFUSED", picture=ordinal, mode=mode, reason=reason,
                  error_class=type(error).__name__)
        return VisualRefusal(reason, type(error).__name__)

    if mode == "describe" and not session.can_describe:
        return refuse("model_describe_unavailable", ModelError())
    if picture.media_type != "image/png" or not _png_within_limits(picture.data):
        return refuse("visual_image_limit", PdfReadError("visual_image_limit"))
    # The trace names the code actually sent: none while the reader cannot take it.
    sent = language if language is not None and (session.forwards_language or mode == "describe") else None
    trace(8, "PAGE_MODEL_STARTED", picture=ordinal, mode=mode, language=sent or "none")
    if session.first_request is None:
        session.first_request = monotonic()
    counted = True
    try:
        try:
            if mode == "describe":
                # The reader remembers its own last scan answer for this ordinal; the caller can only withhold it.
                reply = session._read(ordinal, picture.data, "describe", language=language,
                                      use_transcription=use_transcription)
            elif sent is not None:
                reply = session._read(ordinal, picture.data, mode == "mixed", language=sent)
            else:
                reply = session._read(ordinal, picture.data, mode == "mixed")
        except ModelError as error:
            counted = error.args[0] not in _UNCOUNTED if error.args else True
            raise
        finally:
            if counted:
                session.requests += 1
        if mode == "describe":
            try:
                validate_structure_shape(reply)
            except ValueError:
                raise ModelError("model_answer_invalid") from None
            checked = check_structure(reply, transcription)
            if checked.abstained:
                raise PdfReadError("model_abstained")
            answer = render_block(checked)
            if len(answer) + session.additions > MAX_ADDITIONS:
                raise PdfReadError("model_output_limit")
            evidence = {"claims": [], "credits": []}
            dropped_claims = dropped_credits = 0
        else:
            try:
                evidence = validate_visual_answer(reply, mixed=mode == "mixed", allow_ungrounded=True)
            except ValueError:
                raise PdfReadError("invalid_page_answer") from None
            dropped_claims = len(reply["claims"]) - len(evidence["claims"])
            dropped_credits = len(reply["credits"]) - len(evidence["credits"])
            answer = _visual_answer(evidence.pop("text"), "")
            if mode == "mixed" and native_text and _mostly_repeated(answer, native_text):
                raise PdfReadError("native_text_repeated")
            if len(answer) + session.additions > MAX_ADDITIONS:
                raise PdfReadError("model_output_limit")
    except (ModelError, PdfReadError) as error:
        reason = error.args[0] if error.args else "model_error"
        if not isinstance(reason, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", reason):
            reason = "model_error"
        if reason == "page_not_authorized":
            reason = "visual_unit_not_authorized"
        if not counted and session.first_request is not None and session.requests == 0:
            session.first_request = None
        return refuse(reason, error)
    answer = answer.replace("\r\n", "\n").replace("\r", "\n")
    session.additions += len(answer)
    reading = VisualReading(answer, evidence["claims"], evidence["credits"], dropped_claims, dropped_credits)
    facts = {"picture": ordinal, "mode": mode, "characters": len(answer), "reused": 0}
    if mode == "describe":
        reading = replace(reading, structure=reply, kind=reply["kind"], fallback=checked.fallback,
                          drops=checked.drops, checked=checked)
        facts["kind"] = reply["kind"]
    session._accepted[session._key(picture.source_key, picture.unit, mode, language,
                                  transcription if use_transcription else None)] = reading
    trace(9, "PAGE_MODEL_ACCEPTED", **facts)
    if mode != "describe":
        trace(9, "PAGE_EVIDENCE_VALIDATED", picture=ordinal, claims=len(reading.claims),
              credits=len(reading.credits), dropped_claims=dropped_claims, dropped_credits=dropped_credits)
    return reading
