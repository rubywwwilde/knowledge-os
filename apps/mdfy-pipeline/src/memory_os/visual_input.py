"""The shared picture input: local decoding in a child process and bounded page-model readings.

Standalone pictures and the pictures embedded in other documents pass through this module. The
service process never imports Pillow; every decode runs in `visual_child.py`.
"""

import hashlib
import json
import re
import struct
import subprocess
import sys
from dataclasses import dataclass, replace
from pathlib import Path
from time import monotonic
from unicodedata import normalize

from .converters.pdf_text import (MAX_ADDITIONS, MAX_IMAGE_EDGE, MAX_PNG_BYTES, MAX_PIXELS, PdfReadError,
                                  _normalize, _visual_answer)
from .language import LANGUAGES
from .model_roles import PAGE_BUDGET_SECONDS, PAGE_CALLS, ModelError, ModelRoles, page_refusal_of
from . import vision_trace
from .page_gate import KEYS, LIMIT
from .not_run import note_cut_short
from .visual_evidence import MAX_PAGE_ANSWER, complete_text, picture_event, read_picture, validate_visual_answer, validate_visual_shape
from .visual_render import render_block
from .visual_structure import check_structure, validate_structure_shape

CHILD = str(Path(__file__).with_name("visual_child.py"))
INSPECT_SECONDS = 30
NORMALIZE_SECONDS = 60
MAX_DECODES = 16
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
# Refusals of page_reader that happen before its own request counter.
_UNCOUNTED = {"invalid_mode", "invalid_language", "source_not_authorized", "page_not_authorized",
              "visual_unit_not_authorized", "model_not_configured", "model_budget"} | KEYS | LIMIT
MEMORY_EXIT_STATUS = 77       # a child the memory watchdog ended (visual_child.py)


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
    memory_guard: str = "rlimit"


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
    memory_guard: str = "rlimit"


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
    lines_added: int = 0               # SPEC-108, R2: lines the answer listed or quoted that completed its text
    lines_left_out: int = 0            # SPEC-108, D2: lines it listed or quoted that could not complete it

    @property
    def incomplete(self) -> bool:
        return self.lines_left_out > 0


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
        if done.returncode == MEMORY_EXIT_STATUS and not done.stdout:
            return refusal("picture_limit", "MemoryLimit", "memory", stderr)   # ended by the memory watchdog
        return refusal("picture_malformed", "ChildFailed", stderr=stderr)
    header["_stderr"] = stderr
    header["_ms"] = int((monotonic() - started) * 1000)
    return header, payload, stderr


def _failure(header, stage):
    try:
        return PictureRefusal(header["reason"], header.get("error_class", ""), header.get("limit"), stage,
                              sum(header.get("warnings", {}).values()), header["_stderr"], header["_ms"])
    except (KeyError, TypeError, AttributeError):
        return PictureRefusal("picture_malformed", "ChildFailed", None, stage, 0, header.get("_stderr", 0),
                              header.get("_ms", 0))


def inspect_picture(data: bytes, declared_media_type: str | None = None) -> PictureInfo | PictureRefusal:
    """Read headers and EXIF in the child, never pixels."""
    answer = _run_child(["inspect"], data, INSPECT_SECONDS)
    if isinstance(answer, PictureRefusal):
        return answer
    header, _, _ = answer
    if not header.get("ok"):
        return _failure(header, "inspect")
    try:
        media_type = header["media_type"]
        return PictureInfo(
            header["decoder_format"], media_type, header["picture_format"],
            tuple(PictureUnit(number, width, height) for number, (width, height) in enumerate(header["units"], 1)),
            header["frames_ignored"], header["captured_at"], header["capture_invalid"],
            header["exif_tags_dropped"],
            None if declared_media_type is None else declared_media_type == media_type,
            sum(header.get("warnings", {}).values()), header["_stderr"], header["_ms"],
            header["memory_guard"])
    except (KeyError, TypeError, ValueError, AttributeError):
        return PictureRefusal("picture_malformed", "ChildFailed", None, "inspect", 0, header["_stderr"], header["_ms"])


def normalize_picture(data: bytes, declared_media_type: str | None = None, *, unit: int = 1,
                      session: "VisualSession | None" = None, _report_rss: bool = False,
                      _child_options: tuple = ()) -> NormalizedPicture | PictureRefusal:
    """Decode one unit to a bounded 8-bit PNG without metadata.

    `_report_rss` and `_child_options` (the child's test-only `--memory-limit-mb=N` and `--allocate-mb=N`) are
    for tests; the converter never passes them.
    """
    if session is not None:
        if session.decodes >= MAX_DECODES:
            return PictureRefusal("model_budget", "DecodeBudget", stage="normalize")
        session.decodes += 1
    answer = _run_child(["normalize", str(unit), *(["--rss"] if _report_rss else []), *_child_options], data,
                        NORMALIZE_SECONDS)
    if isinstance(answer, PictureRefusal):
        return PictureRefusal(answer.reason, answer.error_class, answer.limit, "normalize",
                              answer.decoder_warnings, answer.decoder_stderr_bytes, answer.duration_ms)
    header, png, _ = answer
    if not header.get("ok"):
        return _failure(header, "normalize")
    try:
        return NormalizedPicture(png, "image/png", header["width"], header["height"], header["source_format"],
                                 header["steps"], header["mode"], unit, hashlib.sha256(data).hexdigest(),
                                 sum(header.get("warnings", {}).values()), header["_stderr"], header["_ms"],
                                 header.get("max_rss_bytes"), header["memory_guard"])
    except (KeyError, TypeError, ValueError, AttributeError):
        return PictureRefusal("picture_malformed", "ChildFailed", None, "normalize", 0, header["_stderr"],
                              header["_ms"])


class VisualSession:
    """One conversion's budget: at most 16 decodes and 16 requests in 600 seconds.

    It makes its reader once, with `roles.page_reader(digest, unit="picture")`, and keeps the refusals `admit`
    makes, which `summarize` writes as one line per reason.
    """

    def __init__(self, roles: ModelRoles | None, digest: str):
        self.roles = roles or ModelRoles()
        self.digest = digest
        self.decodes = 0
        self.requests = 0
        self.additions = 0
        self.first_request = None
        self._read = self.roles.page_reader(digest, unit="picture")
        code = self.roles.visual_language
        self._language_unknown = code is not None and code not in LANGUAGES   # checked once, when the session opens
        self._accepted: dict[tuple, VisualReading] = {}
        self._refusals: list[tuple] = []     # (reason, ordinal, mode), in order of occurrence

    def admit(self, unit: str, ordinal: int, mode: str, *, decoded: bool = False) -> VisualRefusal | None:
        """Say before any decoding whether a reading can be requested.

        `decoded` says that the caller already holds a decoded picture (or its refusal) for `ordinal`. A refusal
        is recorded for `summarize`; nothing is written to a trace here.
        """
        roles = self.roles
        reason = None
        if roles.page_role is None:
            reason = "model_not_configured"
        elif self._language_unknown:
            reason = "invalid_language"
        elif (reason := page_refusal_of(roles, self.digest, ordinal, "picture")) is not None:
            pass
        elif self.requests >= PAGE_CALLS or (
                self.first_request is not None and monotonic() - self.first_request >= PAGE_BUDGET_SECONDS) or (
                self.decodes >= MAX_DECODES and not decoded):
            reason = "model_budget"
        if reason is None:
            return None
        self.record(reason, ordinal, mode)
        return VisualRefusal(reason, "VisualRefusal")

    def record(self, reason: str, ordinal: int, mode: str) -> None:
        """Count a reading refused before any request, for `summarize`."""
        self._refusals.append((reason, ordinal, mode))

    def summarize(self, event) -> None:
        """Write one `PICTURE_READINGS_REFUSED` line per reason, in the order of first refusal."""
        reasons: dict[str, list] = {}
        for reason, ordinal, _ in self._refusals:
            reasons.setdefault(reason, []).append(ordinal)
        for reason, ordinals in reasons.items():
            event(8, "PICTURE_READINGS_REFUSED", reason=reason, readings=len(ordinals), units=len(set(ordinals)),
                  first_picture=min(ordinals))

    @staticmethod
    def _key(raw_digest, unit_number, mode, language, transcription):
        """The last element is the SHA-256 of the remembered scan text (trimmed, LF), or "" when absent."""
        text = (transcription or "").replace("\r\n", "\n").replace("\r", "\n").strip()
        return (raw_digest, unit_number, mode, language, hashlib.sha256(text.encode()).hexdigest() if text else "")

    def reuse(self, data: bytes, unit_number: int, mode: str, ordinal: int, trace=None, *,
              language: str | None = None, transcription: str | None = None) -> VisualReading | None:
        """Return an earlier accepted reading of the same raw bytes, unit number, mode, code and transcription."""
        earlier = self._accepted.get(self._key(hashlib.sha256(data).hexdigest(), unit_number, mode, language,
                                               transcription))
        if earlier is None or len(earlier.text) + self.additions > MAX_ADDITIONS:
            return None
        self.additions += len(earlier.text)
        if earlier.incomplete:
            note_cut_short(None, mode)                    # the same picture placed again is counted again (SPEC-108, D2)
        if trace is not None:
            facts = {"picture": ordinal, "mode": mode, "characters": len(earlier.text), "reused": 1}
            if earlier.kind:
                facts["kind"] = earlier.kind
            picture_event(trace, "accepted", **facts)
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


def _quoted_native_phrase(answer: str, native_text: str) -> bool:
    """Prevent a complete answer made up of a substantial phrase copied from the supplied context."""
    def words(text: str) -> list[str]:
        return re.findall(r"[^\W_]+", normalize("NFKC", text).casefold())

    tokens = words(answer)
    phrase = " ".join(tokens)
    return len(tokens) >= 4 and len(phrase) >= 16 and f" {phrase} " in f" {' '.join(words(native_text))} "


def _no_readable_text(text: str) -> bool:
    if text.casefold() == "null" or not any(character.isalnum() for character in text):
        return True
    if not text.startswith(("[", "{")):
        return False

    def has_value(value) -> bool:
        if isinstance(value, dict):
            return any(has_value(child) for child in value.values())
        if isinstance(value, list):
            return any(has_value(child) for child in value)
        if isinstance(value, str):
            return bool(value.strip())
        return value is not None

    try:
        return not has_value(json.loads(text))
    except (ValueError, RecursionError):
        return False


def read_visual(unit: str, ordinal: int, picture: NormalizedPicture, native_text: str,
                session: VisualSession, trace, *, mode: str, language: str | None = None,
                transcription: str | None = None, use_transcription: bool = True,
                send_native_context: bool = False, strict_reading: bool = False,
                diagram_retry: bool = False) -> VisualReading | VisualRefusal:
    """Perform one bounded reading of a normalized picture.

    `native_text` is text of the source outside the picture, never the picture's own transcription. The request
    goes through the traced wrapper `visual_evidence.read_picture`, which writes every `PAGE_MODEL_*` line.
    A `scan` or `mixed` reading is completed with the printed lines its answer lists and the lines its quotes show that its
    text lacks (SPEC-108, R1). Lines left out by the size bound mark it `incomplete`: logged `PAGE_TEXT_INCOMPLETE` and
    counted `text_incomplete` in the item's `jobs_not_run` (D2).
    """
    refusal = session.admit(unit, ordinal, mode, decoded=True)
    if refusal is not None:
        return refusal
    if picture.media_type != "image/png" or not _png_within_limits(picture.data):
        picture_event(trace, "refused", picture=ordinal, mode=mode, reason="visual_image_limit",
                      error_class="PdfReadError")
        return VisualRefusal("visual_image_limit", "PdfReadError")
    if session.first_request is None:
        session.first_request = monotonic()
    answered = False

    def accept(reply):
        """The caller's checks of the answer: they raise ModelError or PdfReadError with the reason."""
        nonlocal answered
        answered = True
        if mode == "describe":
            try:
                validate_structure_shape(reply)
            except ValueError:
                raise ModelError("model_answer_invalid") from None
            checked = check_structure(reply, transcription)
            if checked.abstained:
                raise PdfReadError("model_abstained")
            text = render_block(checked)
            if len(text) + session.additions > MAX_ADDITIONS:
                raise PdfReadError("model_output_limit")
            return VisualReading(text, [], [], structure=reply, kind=reply["kind"], fallback=checked.fallback,
                                 drops=checked.drops, checked=checked)
        try:
            validate_visual_shape(reply)
            reply, recovered, cut = complete_text(reply, native_text,
                                                  min(MAX_PAGE_ANSWER, max(0, MAX_ADDITIONS - session.additions)), scan=mode == "scan")
            evidence = validate_visual_answer(reply, mixed=mode == "mixed", allow_ungrounded=True)
        except ValueError:
            raise PdfReadError("invalid_page_answer") from None
        dropped_claims = len(reply["claims"]) - len(evidence["claims"])
        dropped_credits = len(reply["credits"]) - len(evidence["credits"])
        text = _visual_answer(evidence.pop("text"), "")
        if strict_reading and _no_readable_text(text):
            raise PdfReadError("model_abstained")
        if mode == "mixed" and native_text and (_mostly_repeated(text, native_text) or
                strict_reading and _quoted_native_phrase(text, native_text)):
            raise PdfReadError("native_text_repeated")
        if len(text) + session.additions > MAX_ADDITIONS:
            raise PdfReadError("model_output_limit")
        return VisualReading(text, evidence["claims"], evidence["credits"], dropped_claims, dropped_credits,
                             lines_added=recovered, lines_left_out=cut)

    options = {}
    if send_native_context:
        options["native_context"] = native_text
    if diagram_retry:
        options["diagram_retry"] = True
    try:
        reading = read_picture(session._read, ordinal, picture.data, trace, mode=mode, accept=accept,
                               language=language, use_transcription=use_transcription, **options)
    except ModelError as error:
        reason = error.args[0] if error.args else "model_error"
        if not isinstance(reason, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", reason):
            reason = "model_error"
        # A request the reader refused before its own counter is not a request; every other outcome is one.
        if not answered and reason in _UNCOUNTED:
            if session.requests == 0:
                session.first_request = None
        else:
            session.requests += 1
        return VisualRefusal(reason, type(error.__cause__ or error).__name__)
    session.requests += 1
    session.additions += len(reading.text)
    session._accepted[session._key(picture.source_key, picture.unit, mode, language,
                                  transcription if use_transcription else None)] = reading
    # SPEC-108: said only for a reading that was accepted.
    if reading.lines_added:
        trace(9, "PAGE_TEXT_RECOVERED", picture=ordinal, mode=mode, lines=reading.lines_added)
    if reading.incomplete:
        trace(9, "PAGE_TEXT_INCOMPLETE", picture=ordinal, mode=mode, lines=reading.lines_left_out)
        note_cut_short(vision_trace.picture(ordinal), mode)
    if mode != "describe":
        trace(9, "PAGE_EVIDENCE_VALIDATED", picture=ordinal, claims=len(reading.claims),
              credits=len(reading.credits), dropped_claims=reading.dropped_claims,
              dropped_credits=reading.dropped_credits)
    return reading
