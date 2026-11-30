"""Read and convert the exact bytes of a PPTX deck identified by a host version digest."""

import hashlib
import importlib
import json
import logging
import os
import re
from dataclasses import dataclass
from time import monotonic
from uuid import uuid4

from .converters import pptx
from .converters.pptx_package import PptxError
from .language import language_hint
from .not_run import note_not_run
from .model_roles import ModelError, ModelRoles, text_limit_of
from .notes import MAX_MARKDOWN_BYTES
from .reader import MAX_SOURCE_BYTES, SourceError, _confirm_source, _identity, _regular_file
from .section_windows import SectionMapError, SectionSource

logger = logging.getLogger(__name__)
FUNCTION = "read_host_pptx"
UNIT = "slide"
MODE = "mixed"


@dataclass(frozen=True)
class PptxResult:
    """Outcome of a conversion, correlated to the operation log by operation_id."""

    operation_id: str
    sha256: str | None
    reader: str | None
    markdown: str | None
    reason: str | None
    slides: dict[str, int] | None = None
    spans: list[dict] | None = None
    provenance: dict | None = None
    model: str | None = None


@dataclass(frozen=True)
class PptxReverification(PptxResult):
    """Additional source checks and compact-guide input for the service's describe unit."""

    identity: tuple[int, int, int, int, int] | None = None
    fragment_source: SectionSource | None = None


def _load_visual():
    """Import the shared picture input only when a page role is configured."""
    return importlib.import_module("memory_os.visual_input")


def _refusal(outcome):
    """A refusal carries `reason` and no `text`; a reading carries `text`."""
    return None if hasattr(outcome, "text") else getattr(outcome, "reason", "model_answer_invalid")


def read_host_pptx(path, expected_sha256: str, *, roles: ModelRoles | None = None,
                   saved: dict | None = None, visual=None) -> PptxResult:
    """Convert (or, with `saved`, re-derive) a deck for a known version and return a note or a reason.

    `roles` defaults to `ModelRoles.from_env()`. `visual` lets a caller supply the picture-input
    module; it is imported lazily, and only when the page role is set, otherwise.
    """
    return _read_host_pptx(path, expected_sha256, roles=roles, saved=saved, visual=visual)


def reverify_pptx(path, digest: str, roles: ModelRoles, *, base: dict, provenance: dict,
                 model: str | None) -> PptxReverification:
    """Re-derive the service's stored conversion after the caller verifies its epoch binding."""
    saved = {"sha256": digest, "markdown": base["markdown"], "model": model,
             "provenance": {**provenance, "epoch": 0}}
    return _read_host_pptx(path, digest, roles=roles, saved=saved, for_description=True)


def _read_host_pptx(path, expected_sha256: str, *, roles: ModelRoles | None, saved: dict | None,
                    visual=None, for_description=False):
    operation_id = uuid4().hex
    start = monotonic()
    sha256 = None
    reader = None
    stage = "validation"
    slides_read = False   # the deck's slides were read: a re-derivation owes one PPTX_REVERIFIED line
    reverified = False

    def event(importance: int, block: str, *, function: str = FUNCTION, **facts) -> None:
        details = " ".join(f"{key}={value}" for key, value in facts.items())
        level = logging.DEBUG if importance < 7 else logging.ERROR if importance == 10 else logging.INFO
        logger.log(level, "[IMP:%d][%s][%s] operation_id=%s sha256=%s reader=%s %s",
                   importance, function, block, operation_id, sha256 or "-", "pptx" if reader else "-", details)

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

            stage = "route"
            pptx.refuse_container(content)
            reader = pptx.READER
            event(9, "ROUTE_SELECTED", kind="pptx")

            stage = "inspect"
            deck = pptx.open_deck(content)
            event(9, "PPTX_INSPECTED", main_type=deck.main_type.replace("-", "_"), slides=len(deck.parts),
                  members=deck.package.member_count())

            stage = "read"
            native = pptx.read_slides(deck, lambda slide: event(
                7, "PPTX_SLIDE_READ", slide=slide.ordinal, hidden=int(slide.hidden), titled=int(bool(slide.title)),
                blocks=sum(1 for kind, _ in slide.items if kind == "text"),
                pictures=sum(1 for kind, _ in slide.items if kind == "pic"),
                tables=slide.counts["tables"], charts=slide.counts["charts"],
                relations=slide.counts["relations"], smartart=slide.counts["smartart"],
                notes=slide.counts["notes"]))
            slides_read = True

            if saved is not None:
                stage = "reverify"
                try:
                    readings, unread = _saved_readings(saved)
                except pptx.NoteInvalid:
                    reverified = True
                    event(9, "PPTX_REVERIFIED", outcome="mismatch", spans=0)
                    raise
            else:
                stage = "pictures"
                readings, unread = _read_pictures(native, deck.package, roles, sha256, visual, event)

            stage = "render"
            try:
                rendered = pptx.render(native, readings, unread)
            except pptx.NoteInvalid:
                reverified = True
                event(9, "PPTX_REVERIFIED", outcome="mismatch", spans=0)
                raise
            body_bytes = len(rendered.body.encode("utf-8"))
            markdown = pptx.render_pptx_note(rendered.body, sha256, len(content))
            if len(markdown.encode("utf-8")) > MAX_MARKDOWN_BYTES:
                raise SourceError("markdown_limit")
            note_sha256 = hashlib.sha256(markdown.encode("utf-8")).hexdigest()
            provenance = {"epoch": 0, "note_sha256": note_sha256, "spans": rendered.spans,
                          "readings": {str(n): text for n, text in sorted(readings.items())},
                          "unread": {str(n): reason for n, (decision, reason) in sorted(rendered.decisions.items())
                                     if decision == "unread"}}
            if saved is not None:
                stage = "reverify"
                match = _matches(saved, markdown, rendered, provenance, sha256, readings,
                                 for_description=for_description)
                if match and for_description:
                    allowed = text_limit_of(roles, sha256)
                    try:
                        fragment_source = _description_source(native, rendered, allowed)
                    except SectionMapError:
                        raise pptx.NoteInvalid() from None
                reverified = True
                event(9, "PPTX_REVERIFIED", outcome="match" if match else "mismatch", spans=len(rendered.spans))
                if not match:
                    raise pptx.NoteInvalid()
            event(9, "NOTE_RENDERED", characters=len(markdown), body_bytes=body_bytes, spans=len(rendered.spans))

            stage = "final_identity"
            _confirm_source(path, descriptor, initial)
            event(9, "SOURCE_CONFIRMED")
        finally:
            os.close(descriptor)
    except Exception as error:
        extra = {}
        if isinstance(error, PptxError):
            reason = error.args[0]
            if error.check:
                extra["check"] = error.check
            if error.limit:
                extra["limit_kind"] = error.limit
        elif isinstance(error, pptx.NoteInvalid):
            reason = "pptx_note_invalid"
        elif isinstance(error, (SourceError, ModelError)):
            reason = error.args[0]
        elif isinstance(error, FileNotFoundError):
            reason = "source_missing"
        elif isinstance(error, OSError) and stage in {"open", "read", "identity", "final_identity"}:
            reason = "source_unreadable"
        elif isinstance(error, TypeError) and stage == "validation":
            reason = "invalid_path"
        else:
            reason = "unexpected_error"
        if saved is not None and slides_read and not reverified:
            event(9, "PPTX_REVERIFIED", outcome="mismatch", spans=0)
        event(10, "FAILED", stage=stage, reason=reason, error_class=type(error).__name__, **extra)
        event(7, "FINISHED", outcome="failed", reason=reason, duration_ms=int((monotonic() - start) * 1000))
        result_type = PptxReverification if for_description else PptxResult
        return result_type(operation_id, sha256, reader, None, reason)

    event(9, "FINISHED", outcome="success", duration_ms=int((monotonic() - start) * 1000))
    # A re-derivation makes no call: the model is the one the saved result names, already checked against its readings.
    model = saved.get("model") if saved is not None else (roles.page if readings else None)
    if for_description:
        return PptxReverification(operation_id, sha256, reader, markdown, None, rendered.summary, rendered.spans,
                                  provenance, model, _identity(initial), fragment_source)
    return PptxResult(operation_id, sha256, reader, markdown, None, rendered.summary, rendered.spans,
                      provenance, model)


# -- re-derivation -------------------------------------------------------------------------


def _saved_readings(saved: dict) -> tuple[dict[int, str], dict[int, str]]:
    try:
        provenance = saved["provenance"]
        readings = {int(key): text for key, text in provenance["readings"].items()}
        unread = {int(key): reason for key, reason in provenance["unread"].items()}
    except (KeyError, TypeError, ValueError, AttributeError):
        raise pptx.NoteInvalid() from None
    if not all(isinstance(text, str) for text in readings.values()):
        raise pptx.NoteInvalid()
    if not all(isinstance(reason, str) and re.fullmatch(r"[a-z][a-z0-9_]{0,63}", reason)
               for reason in unread.values()):
        raise pptx.NoteInvalid()
    return readings, unread


def _matches(saved: dict, markdown: str, rendered, provenance: dict, sha256: str, readings: dict, *,
             for_description: bool) -> bool:
    """Require the stored note, spans, summary and provenance to equal the re-derived ones."""
    stored = saved.get("provenance")
    named = saved.get("model")
    if not (named is None or isinstance(named, str)) or (named is not None) != bool(readings):
        return False
    return (saved.get("sha256") == sha256 and saved.get("markdown") == markdown
            and (for_description or (saved.get("spans") == rendered.spans and saved.get("slides") == rendered.summary))
            and json.dumps(stored, sort_keys=True) == json.dumps(provenance, sort_keys=True))


def _description_source(native, rendered, allowed) -> SectionSource:
    """Project verified native spans onto authorized slides for the compact guide."""
    spans = []
    headings = {}
    raw = rendered.body.encode("utf-8")
    previous_slide = character = 0

    def append(start, end, eligible):
        if spans and spans[-1]["eligible"] == eligible:
            spans[-1]["end_byte"] = end
        else:
            spans.append({"start_byte": start, "end_byte": end, "eligible": eligible})

    for span in rendered.spans:
        start, end, slide = span["start_byte"], span["end_byte"], span["slide"]
        eligible = span["eligible"] and (allowed is None or slide in allowed)
        if slide != previous_slide:
            # The conversion deliberately includes the generated slide number in its heading span.
            # For description, the native title starts after the heading syntax, if a title exists.
            authored = native.slides[slide - 1]
            if eligible and authored.title:
                prefix = f"## Slide {slide}" + (" (hidden)" if authored.hidden else "") + " · "
                title_byte = start + len(prefix.encode("utf-8"))
                headings[character] = (start, character + len(prefix))
                append(start, title_byte, False)
                append(title_byte, end, True)
            else:
                append(start, end, False)
        elif eligible and start in rendered.generated_native_ranges:
            bounds = rendered.generated_native_ranges[start]
            if bounds is None:
                append(start, end, False)
            else:
                native_start, native_end = bounds
                append(start, native_start, False)
                append(native_start, native_end, True)
                if native_end < end:
                    append(native_end, end, False)
        else:
            append(start, end, eligible)
        character += len(raw[start:end].decode("utf-8"))
        previous_slide = slide
    return SectionSource(rendered.body, spans, paginated=False, heading_starts=headings)


# -- pictures ------------------------------------------------------------------------------


def _read_pictures(native, package, roles, digest, visual, event):
    """Decide every numbered picture in source order; reads are one request each, in `mixed` mode."""
    readings: dict[int, str] = {}
    unread: dict[int, str] = {}
    accepted: dict[str, int] = {}
    session = None
    stopped = None
    module = visual
    language = None
    computed = False   # the conversion's one code, computed when the first picture reaches `reuse` or `read_visual`

    def decided(picture, decision, reason=None):
        facts = {"slide": picture.slide, "picture": picture.number, "decision": decision}
        if reason:
            facts["reason"] = reason
        event(9, "PPTX_PICTURE_DECIDED", **facts)

    def refuse(picture, reason):
        unread[picture.number] = reason
        note_not_run(reason)
        decided(picture, "unread", reason)

    slide_text = {slide.ordinal: native.slide_text(slide) for slide in native.slides}
    for picture in native.pictures:
        if picture.linked:
            decided(picture, "linked")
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
        if (picture.declared_type or "").lower() in pptx.UNSUPPORTED_PICTURE_TYPES:
            refuse(picture, "picture_unsupported")
            continue
        refusal = session.admit(UNIT, picture.slide, MODE)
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
            language = language_hint(native.language_text()) or session.roles.visual_language
            computed = True
        outcome = session.reuse(data, 1, MODE, picture.slide, event, language=language)
        if outcome is None:
            normalized = module.normalize_picture(data, picture.declared_type, session=session)
            del data
            reason = getattr(normalized, "reason", None)
            if reason is not None:
                if reason == "model_budget":
                    session.record(reason, picture.slide, MODE)   # the decode budget, as `admit` would have said
                    stopped = reason
                refuse(picture, reason)
                continue
            decided(picture, "read")
            outcome = module.read_visual(UNIT, picture.slide, normalized, slide_text[picture.slide], session,
                                         event, mode=MODE, language=language)
            del normalized
        else:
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
        readings[picture.number] = text
        accepted[picture.media_part] = picture.number
        event(9, "PPTX_PICTURE_READ", slide=picture.slide, picture=picture.number, characters=len(text),
              claims=len(getattr(outcome, "claims", ()) or ()), credits=len(getattr(outcome, "credits", ()) or ()))
    if session is not None:
        session.summarize(event)
    return readings, unread
