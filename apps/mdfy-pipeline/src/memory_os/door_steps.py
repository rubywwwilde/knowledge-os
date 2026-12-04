"""Run the two durable steps and report their outcomes to the Door worker."""

import hashlib
import json
import os
import stat
from time import monotonic
from dataclasses import dataclass, replace
from sqlite3 import Row
from subprocess import SubprocessError

import yaml

from . import not_run
from .direct_summary import INPUT_LIMIT as DIRECT_SUMMARY_LIMIT, build_guide as build_direct_guide, has_visible_text
from .model_roles import (ModelError, ModelRoles, direct_allowed_of, text_allowed_of, text_limit_of)
from . import header_items
from .notes import MAX_MARKDOWN_BYTES, enrich_note, quoted_strings, render_note, split_note
from .provenance import assemble_body, scan_ocr_spans
from .reader import _identity, SourceError, check_source_identity, read_eligible_text
from .routes import FORMATS, SHEET_KINDS, convert_format, convert_source, read_source_text, source_reason
from .facts import finish_pdf, pdf_records
from .section_evidence import withheld_roles
from .section_map import SectionMapError, build_section_map, document_credits
from .section_render import contents_titles, render_sections, section_prefix
from . import section_models
from .section_models import SectionModels
from .section_windows import SectionSource
from .text_fragments import build_fragments
from .text_guide import publish_text
from .text_synthesis import synthesize_text
from .visual_evidence import attach_visual_evidence, visual_records
from .converters import docling_dev, local_document


DESCRIBE_SECONDS = 1_200  # the floor of a description's time budget, and speech's budget (SPEC-062)

# A description's time budget T and call limit C grow with its number of windows W (SPEC-072, part 4): the
# floors are `DESCRIBE_SECONDS` and `section_models.TEXT_CALLS`, and a route adds a base and a per-window term.
# A test that forces `model_budget` or the call limit lowers a floor and sets its route's terms to 0.
BUDGET_CEILING_SECONDS = 14_400
BUDGET_TERMS = {  # route: (base seconds, seconds per window, base calls, calls per window)
    "pdf": (100, 26, 64, 4),
    "fragments": (250, 230, 64, 8),
}


def description_budget(route, windows):
    """The time budget in seconds and the call limit of a description of `windows` windows on `route`."""
    seconds, per_window, calls, calls_per_window = BUDGET_TERMS[route]
    return (min(BUDGET_CEILING_SECONDS, max(DESCRIBE_SECONDS, seconds + per_window * windows)),
            max(section_models.TEXT_CALLS, calls + calls_per_window * windows))


@dataclass(frozen=True)
class StepResult:
    outcome: str
    reason: str | None = None
    note: dict | None = None
    route: str | None = None
    pages: dict | None = None
    model: str | None = None
    provenance: dict | None = None
    source_identity: tuple | None = None
    jobs_not_run: tuple | None = None
    deadline: float | None = None  # the description's grown deadline (SPEC-072), when its budget grew


def _not_run(trace, job, reason, digest, units=1):
    """The item-level record that a model job did not run (SPEC-064): job, reason and units; the unit's own trace
    carries the item's digest (`sha256`) and the operation identifiers."""
    trace(9, "MODEL_JOB_NOT_RUN", job=job, reason=reason, units=units)


def _note(markdown: str) -> dict:
    header, _ = split_note(markdown)
    return {
        "markdown": markdown,
        "header": header,
        "sha256": hashlib.sha256(markdown.encode("utf-8")).hexdigest(),
    }


_source_reason = source_reason


def _page_header(claims: list[dict], credits: list[dict]) -> dict:
    if not claims and not credits:
        return {}
    by_page = {}
    for record in claims:
        by_page.setdefault(record["evidence"]["page"], []).append(record)
    return {
        "evidence_version": 1,
        "document_credits": document_credits({None: {"credits": credits}}),
        "page_evidence": [{"page": page, "claims": rows} for page, rows in by_page.items()],
    }


def _media_identity(path):
    try:
        info = os.stat(path, follow_symlinks=False)
    except FileNotFoundError as error:
        raise SourceError("source_missing") from error
    except OSError as error:
        raise SourceError("source_unreadable") from error
    if not stat.S_ISREG(info.st_mode):
        raise SourceError("source_changed")
    return _identity(info)


def _speech_convert(item, trace, checkpoints, deadline, cancelled):
    from .speech.runtime import transcribe
    from .speech.probe_decode import MediaFailure
    from .speech.timeline import SpeechWireError, build_base

    try:
        identity = _media_identity(item["source"])
        info, segments = transcribe(item["source"], item["sha256"], checkpoints, trace,
                                    deadline=deadline, cancelled=cancelled)
        metadata = {name: getattr(info, name) for name in
                    ("media_kind", "container", "audio_stream", "duration_ms")}
        note = _note(build_base(item["sha256"], identity[2], metadata,
                                [(s.start_ms, s.end_ms, s.text) for s in segments]))
        check_source_identity(item["source"], identity)
        header = note["header"]
        trace(9, "SPEECH_TIMELINE_VALIDATED", segments=len(segments), note_sha256=note["sha256"])
        return StepResult("done", note=note, route="whisper", source_identity=identity,
                          provenance={"epoch": item["epoch"], "note_sha256": note["sha256"],
                                      "transcript_sha256": header["transcript_sha256"],
                                      "timeline_sha256": header["timeline_sha256"]})
    except (MediaFailure, SourceError, SpeechWireError) as error:
        trace(10, "MEDIA_BOUNDARY_FAILED", stage=getattr(error, "stage", "assembly"),
              reason=str(error), error_class=getattr(error, "diagnostic", type(error).__name__))
        if str(error) == "media_not_configured":
            _not_run(trace, "recognize_speech", "media_not_configured", item["sha256"])
        return StepResult("failed", str(error), route="whisper")


def _docling_convert(item, roles, python, trace):
    path, digest, kind = item["source"], item["sha256"], item["kind"]
    try:
        blocks, identity = docling_dev.extract(path, digest, kind, python, trace)
        readings = docling_dev.read_pictures(blocks, roles, digest, lambda: check_source_identity(path, identity),
                                             trace)
        markdown, _, _, read_count = docling_dev.assemble(blocks, readings, digest, kind, identity[2])
        note = _note(markdown)
        check_source_identity(path, identity)
    except (SourceError, SubprocessError, OSError, ValueError) as error:
        reason = str(error) if isinstance(error, SourceError) else "unexpected"
        trace(10, "UNIT_FAILED", stage="convert", route=docling_dev.READER, reason=reason,
              error_class=type(error).__name__)
        return StepResult("failed", reason, route=docling_dev.READER)
    return StepResult("done", note=note, route=docling_dev.READER, model=roles.page if read_count else None,
                      source_identity=identity, provenance={"reader": docling_dev.READER, "epoch": item["epoch"],
                                                           "note_sha256": note["sha256"], "readings": readings})


def _local_document_convert(item, roles, trace):
    path, digest, kind = item["source"], item["sha256"], item["kind"]
    event = local_document.operation(trace, kind)
    try:
        document = local_document.extract(path, digest, kind, event)
        outcomes = local_document.read_pictures(document, roles, path, digest, event)
        converted = local_document.finish(document, outcomes, kind, digest, event)
        note = _note(converted.markdown)
        check_source_identity(path, document.identity)
    except (SourceError, local_document.LocalDocumentError) as error:
        stage = error.stage if isinstance(error, local_document.LocalDocumentError) else "source"
        reason = _source_reason(str(error))
        event(10, "UNIT_FAILED", stage=stage, reason=reason, error_class=type(error).__name__)
        return StepResult("failed", reason, route=local_document.READER)
    event(9, "SOURCE_CONFIRMED", note_sha256=note["sha256"])
    provenance = {"reader": local_document.READER, "epoch": item["epoch"], "note_sha256": note["sha256"],
                  "outcomes": outcomes, "spans": converted.spans}
    return StepResult("done", note=note, route=local_document.READER, source_identity=document.identity,
                      model=roles.page if converted.readings else None, provenance=provenance)


def convert(item: Row, roles: ModelRoles, trace, *, checkpoints=None, deadline=None,
            cancelled=None) -> StepResult:
    """Read the verified source and prepare the base result of this unit.

    The units the page job was due to read and did not are counted by reason, logged as `MODEL_JOB_NOT_RUN` and
    stored with the stage (SPEC-064).
    """
    with not_run.collecting() as ledger:
        result = _convert(item, roles, trace, checkpoints=checkpoints, deadline=deadline, cancelled=cancelled)
    entries = not_run.entries(ledger)
    for entry in entries:
        _not_run(trace, entry["job"], entry["reason"], item["sha256"], entry["units"])
    return replace(result, jobs_not_run=tuple(entries)) if entries else result


def _convert(item: Row, roles: ModelRoles, trace, *, checkpoints=None, deadline=None,
             cancelled=None) -> StepResult:
    digest = item["sha256"]
    if item["kind"] == "media":
        return _speech_convert(item, trace, checkpoints, deadline, cancelled)
    if item["kind"] == "unknown":
        # No converter reads this file, and no byte of it is read here.
        trace(9, "CONVERSION_SKIPPED", reason="unsupported_source")
        return StepResult("skipped", "unsupported_source")
    if item["kind"] in local_document.KINDS:
        return _local_document_convert(item, roles, trace)
    # A page-limited item (restricted mode, or a listed rule with pages) keeps to the standard readers.
    if (python := docling_dev.interpreter(item["kind"], digest)) and text_limit_of(roles, digest) is None:
        return _docling_convert(item, roles, python, trace)
    if item["kind"] in FORMATS:
        converted = convert_format(item["kind"], item["source"], digest, roles)
        note = _note(converted["markdown"]) if converted["markdown"] is not None else None
        provenance = converted["provenance"]
        if provenance is not None:
            provenance = {**provenance, "epoch": item["epoch"]}
        trace(8, "READER_RETURNED", reader_operation=converted["operation_id"], outcome=converted["outcome"],
              reason=converted["reason"] or "-", route=item["kind"])
        return StepResult(converted["outcome"], converted["reason"], note, item["kind"],
                          model=converted["model"], provenance=provenance)
    result, model = convert_source(item["kind"], item["source"], digest, roles)
    reason = _source_reason(result.reason)
    note = provenance = None
    if result.markdown is not None:
        outcome = "done"
        page_claims, page_credits = visual_records(
            result.native_pages, result.visual_answers or {}, result.visual_evidence or {},
        ) if result.visual_evidence else ([], [])
        additions = _page_header(page_claims, page_credits)
        note = _note(enrich_note(result.markdown, additions) if additions else result.markdown)
        if additions:
            trace(8, "PAGE_EVIDENCE_PACKAGED", claims=len(page_claims), credits=len(page_credits))
        if item["kind"] == "text":
            provenance = {"epoch": item["epoch"], "note_sha256": note["sha256"]}
        elif result.spans is not None:
            provenance = {
                "epoch": item["epoch"], "note_sha256": note["sha256"],
                "spans": result.spans, "visual_answers": result.visual_answers,
                "visual_evidence": result.visual_evidence or {},
            }
    elif reason in {"unsupported_format", "empty_source"}:
        outcome = "unsupported"
    else:
        outcome = "failed"
    trace(8, "READER_RETURNED", reader_operation=result.operation_id, outcome=outcome,
          reason=reason or "-", route=result.reader or "-", **(result.pages or {}))
    return StepResult(outcome, reason, note, result.reader, result.pages, model, provenance)


def _verified_body(
    item: Row, source, base: dict,
) -> tuple[str, list[dict], list[dict], list[dict], str | None, set[int], dict[int, tuple[int, int]]]:
    """Reproduce precisely the spans and the body with the freshly verified native layer."""
    saved = json.loads(item["provenance"])
    header, body = split_note(base["markdown"])
    original_keys = {"epoch", "note_sha256", "spans", "visual_answers"}
    if (base != _note(base["markdown"])
            or header["sha256"] != item["sha256"]
            or header["size_bytes"] != source.identity[2]
            or header["converter"] != source.reader
            or saved.keys() not in (original_keys, original_keys | {"visual_evidence"})
            or type(saved["epoch"]) is not int
            or saved["epoch"] != item["epoch"]
            or saved["note_sha256"] != base["sha256"]):
        raise ValueError("section_map_invalid")

    answers = {}
    for key, value in saved["visual_answers"].items():
        page = int(key)
        if (str(page) != key or not 1 <= page <= len(source.native_pages)
                or not isinstance(value, str) or not value or value.strip() != value or "\r" in value):
            raise ValueError("section_map_invalid")
        answers[page] = value
    raw = saved.get("visual_evidence", {})
    visual_ranges = {}
    current_body, current_spans = assemble_body(source.native_pages, answers, visual_ranges=visual_ranges)
    saved_spans = json.dumps(saved["spans"], sort_keys=True)
    verified = source
    if current_body != body or json.dumps(current_spans, sort_keys=True) != saved_spans:
        # A pending conversion can predate visible line-ending hyphens. Authenticate the entire old
        # rendering before using the current one. A real control code can occur in either rendering.
        if "-" not in current_body or not ("\x02" in body or "\ufffe" in body or current_body == body):
            raise ValueError("section_map_invalid")
        verified = read_eligible_text(item["source"], item["sha256"], legacy_hyphens=True)
        if verified.reason:
            raise ModelError(_source_reason(verified.reason))
        if verified.identity != source.identity:
            raise ModelError("source_changed")
        old_body, original_spans = assemble_body(verified.native_pages, answers)
        if old_body != body or json.dumps(original_spans, sort_keys=True) != saved_spans:
            raise ValueError("section_map_invalid")

    claims, credits = visual_records(verified.native_pages, answers, raw) if raw != {} else ([], [])
    markdown = render_note(body, item["sha256"], verified.identity[2], verified.reader)
    if additions := _page_header(claims, credits):
        markdown = enrich_note(markdown, additions)
    if markdown != base["markdown"]:
        raise ValueError("section_map_invalid")
    original_scans = {number for number, page in enumerate(verified.native_pages, 1) if page.route == "scan"}
    current_scans = {number for number, page in enumerate(source.native_pages, 1) if page.route == "scan"}
    scan_pages = original_scans | current_scans
    route = None
    if scan_pages:
        if base["sha256"] != item["note_sha256"] or len(markdown.encode("utf-8")) != item["note_bytes"]:
            raise ValueError("section_map_invalid")
        routes = {page.route for page in source.native_pages + verified.native_pages}
        route = "scan" if routes.isdisjoint({"text", "mixed"}) else "hybrid"
    if verified is not source and raw:
        claims, credits = visual_records(source.native_pages, answers, raw)
    verified_scans = original_scans & current_scans
    scans = {page: bounds for page, bounds in visual_ranges.items() if page in verified_scans}
    return current_body, current_spans, claims, credits, route, scan_pages, scans


def _verified_text_body(item: Row, source, base: dict) -> str:
    """Bind a fresh local conversion, including its source metadata, to this epoch."""
    saved = json.loads(item["provenance"])
    if (type(saved) is not dict or type(saved.get("epoch")) is not int
            or base != _note(source.markdown)
            or saved != {"epoch": item["epoch"], "note_sha256": base["sha256"]}):
        raise ValueError("section_map_invalid")
    return split_note(source.markdown)[1]


def _read_converted_for_description(item, invalid_reason):
    base = json.loads(item["note"])
    saved = json.loads(item["provenance"])
    # Older conversions wrote epoch zero even after a restart. Their base and spans still have to rederive exactly.
    if (not isinstance(base, dict) or not isinstance(base.get("markdown"), str)
            or type(saved) is not dict or type(saved.get("epoch")) is not int
            or saved["epoch"] not in (0, item["epoch"]) or base != _note(base["markdown"])):
        raise ValueError(invalid_reason)
    if item["kind"] == "image":
        from .image_reader import reverify_image

        return base, reverify_image(item["source"], item["sha256"], base["markdown"], saved)
    from .converters.docx import reverify_docx

    return base, reverify_docx(item["source"], item["sha256"], {**base, "provenance": saved})


def _stored_base_for_description(item, invalid_reason):
    """Read the stored conversion and verify its local digest and current or legacy epoch."""
    base = json.loads(item["note"])
    saved = json.loads(item["provenance"])
    if (type(base) is not dict or type(base.get("markdown")) is not str
            or type(saved) is not dict or type(saved.get("epoch")) is not int
            or saved["epoch"] not in (0, item["epoch"]) or base != _note(base["markdown"])
            or base["sha256"] != item["note_sha256"]
            or len(base["markdown"].encode("utf-8")) != item["note_bytes"]):
        raise ValueError(invalid_reason)
    return base, saved


def _read_pptx_for_description(item, roles):
    from .pptx_reader import reverify_pptx

    base, saved = _stored_base_for_description(item, "pptx_note_invalid")
    return base, reverify_pptx(item["source"], item["sha256"], roles, base=base, provenance=saved,
                               model=item["convert_model"])


def _read_sheet_for_description(item, roles, invalid_reason):
    from .sheet_describe import reverify_sheet

    base, saved = _stored_base_for_description(item, invalid_reason)
    return base, reverify_sheet(item, roles, base, saved)


def _transcription_spans(body, ranges):
    spans = []
    cursor = 0
    for start, end in ranges:
        if cursor < start:
            spans.append({"start_byte": cursor, "end_byte": start, "eligible": False})
        spans.append({"start_byte": start, "end_byte": end, "eligible": True})
        cursor = end
    if cursor < (size := len(body.encode("utf-8"))):
        spans.append({"start_byte": cursor, "end_byte": size, "eligible": False})
    return spans


def _docling_base(item, trace):
    path, digest, kind = item["source"], item["sha256"], item["kind"]
    base, saved = json.loads(item["note"]), json.loads(item["provenance"])
    python = docling_dev.interpreter(kind, digest)
    if (not python or set(saved) != {"reader", "epoch", "note_sha256", "readings"}
            or type(saved["epoch"]) is not int or saved["epoch"] != item["epoch"]
            or type(saved["readings"]) is not list or saved["note_sha256"] != base["sha256"]):
        raise ValueError("invalid Docling provenance")
    blocks, identity = docling_dev.extract(path, digest, kind, python, trace)
    markdown, body, spans, _ = docling_dev.assemble(blocks, saved["readings"], digest, kind, identity[2])
    if _note(markdown) != base:
        raise ValueError("Docling base changed")
    return base, identity, body, spans


def _is_docling_base(item):
    if item["kind"] not in {"docx", "pdf"} or item["provenance"] is None:
        return False
    try:
        saved = json.loads(item["provenance"])
    except (ValueError, TypeError):
        return False
    return isinstance(saved, dict) and saved.get("reader") == docling_dev.READER


def describe(item: Row, roles: ModelRoles, trace, deadline: float, cancelled=None) -> StepResult:
    """Reverify the source, ground its map and reduce it before returning one publishable note."""
    if item["kind"] == "media":
        from .speech.guide import describe as describe_speech

        try:
            path = item["source"]
            identity = _media_identity(path)
            if identity[2] > 2 * 1024**3:
                raise SourceError("source_changed")
            # Bind this fresh describe unit to the verified blob before any text can leave.
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as stream:
                if _identity(os.fstat(stream.fileno())) != identity:
                    raise SourceError("source_changed")
                digest = hashlib.sha256()
                remaining = identity[2]
                while remaining:
                    block = stream.read(min(1024 * 1024, remaining))
                    if not block:
                        raise SourceError("source_changed")
                    remaining -= len(block)
                    if monotonic() >= deadline:
                        raise SourceError("model_budget")
                    digest.update(block)
                if stream.read(1):
                    raise SourceError("source_changed")
            check_source_identity(path, identity)
            if digest.hexdigest() != item["sha256"]:
                raise SourceError("source_changed")
            outcome, reason, md, model = describe_speech(
                item, roles, lambda: check_source_identity(path, identity), trace, deadline, cancelled)
            return StepResult(outcome, reason, _note(md) if md else None, model=model,
                              source_identity=identity)
        except (SourceError, OSError) as error:
            reason = str(error) if isinstance(error, SourceError) else "source_unreadable"
            trace(10, "MEDIA_BOUNDARY_FAILED", reason=reason, stage="describe_source",
                  error_class=type(error).__name__)
            return StepResult("failed", reason)
    docling = _is_docling_base(item)
    if docling and text_limit_of(roles, item["sha256"]) is not None:
        if getattr(roles, "policy", None) is not None:
            # With a models file the rules decide: this item's text may not go whole, so it is not described.
            trace(9, "DESCRIPTION_SKIPPED", reason="egress_not_allowed")
            _not_run(trace, "enrich_text", "egress_not_allowed", item["sha256"])
            return StepResult("skipped", "egress_not_allowed")
        trace(10, "DESCRIPTION_FAILED", phase="provenance", reason="source_not_authorized")
        return StepResult("failed", "source_not_authorized")
    if not roles.text:
        trace(9, "DESCRIPTION_SKIPPED", reason="model_not_configured")
        _not_run(trace, "enrich_text", "model_not_configured", item["sha256"])
        return StepResult("skipped", "model_not_configured")
    if not text_allowed_of(roles, item["sha256"], item["kind"]) and not (
            item["kind"] == "text" and getattr(roles, "direct_summary_role", None) is not None
            and direct_allowed_of(roles, item["sha256"])):
        # (A native text item whose own direct job is allowed goes on: that job's rule decides, below.)
        # A file's rules do not let this item's text reach the model: skipped, not retried, no request made.
        trace(9, "DESCRIPTION_SKIPPED", reason="egress_not_allowed")
        _not_run(trace, "enrich_text", "egress_not_allowed", item["sha256"])
        return StepResult("skipped", "egress_not_allowed")
    docx = item["kind"] == "docx" and not docling
    image = item["kind"] == "image"
    pptx = item["kind"] == "pptx"
    sheet = item["kind"] in SHEET_KINDS
    local = item["kind"] in local_document.KINDS
    rederived = docx or image or pptx or sheet or docling or local
    pdf = item["kind"] == "pdf" and not docling
    text = item["kind"] == "text"
    fragments_route = text or rederived
    if pdf and item["provenance"] is None and item["legacy_description"]:
        trace(9, "DESCRIPTION_SKIPPED", reason="section_map_unavailable")
        return StepResult("skipped", "section_map_unavailable")

    digest = item["sha256"]
    if local:
        event = local_document.operation(trace, item["kind"])
        try:
            base, source_identity, body, spans, local_native_text = local_document.reverify(item, event)
        except (SourceError, local_document.LocalDocumentError) as error:
            phase = error.stage if isinstance(error, local_document.LocalDocumentError) else "source"
            reason = _source_reason(str(error))
            event(10, "DESCRIPTION_FAILED", phase=phase, reason=reason, error_class=type(error).__name__)
            return StepResult("failed", reason)
        source = None
    elif docling:
        try:
            base, source_identity, body, spans = _docling_base(item, trace)
        except (SourceError, SubprocessError, OSError, ValueError, KeyError, TypeError, yaml.YAMLError) as error:
            reason = str(error) if isinstance(error, SourceError) else "section_map_invalid"
            trace(10, "DESCRIPTION_FAILED", phase="provenance", reason=reason,
                  error_class=type(error).__name__)
            return StepResult("failed", reason)
        source = None
    elif rederived:
        invalid_reason = "image_reading_invalid" if image else f"{item['kind']}_note_invalid"
        try:
            if pptx:
                base, source = _read_pptx_for_description(item, roles)
            elif sheet:
                base, source = _read_sheet_for_description(item, roles, invalid_reason)
            else:
                base, source = _read_converted_for_description(item, invalid_reason)
        except (ValueError, KeyError, TypeError, yaml.YAMLError) as error:
            trace(10, "DESCRIPTION_FAILED", phase="provenance", reason=invalid_reason,
                  error_class=type(error).__name__)
            return StepResult("failed", invalid_reason)
    else:
        source = read_source_text(item["kind"], item["source"], digest)
    if source is not None:
        reason = _source_reason(source.reason)
        trace(8, "READER_RETURNED", reader_operation=source.operation_id,
              outcome="failed" if reason else "verified", reason=reason or "-")
        if reason:
            if pptx or sheet:
                trace(10, "DESCRIPTION_FAILED", phase="provenance", reason=reason)
            return StepResult("failed", reason)
        source_identity = source.identity

    def check_source() -> None:
        try:
            check_source_identity(item["source"], source_identity)
        except SourceError as error:
            raise ModelError(str(error)) from error

    phase = "provenance"
    try:
        if not rederived:
            base = json.loads(item["note"])
        fragment_source = None
        pdf_route = None
        approved_scans = {}
        if docling or local:
            fragment_source = SectionSource(body, spans, paginated=False)
        elif pdf:
            body, spans, page_claims, page_credits, pdf_route, scan_pages, scan_ranges = _verified_body(
                item, source, base,
            )
            if pdf_route is not None:
                limit = text_limit_of(roles, digest)
                if limit is not None:
                    roles.authorized_text_role(digest)
                approved_scans = {page: bounds for page, bounds in scan_ranges.items()
                                  if limit is None or page in limit}
                spans = scan_ocr_spans(spans, approved_scans)
        elif text:
            body = _verified_text_body(item, source, base)
            spans = source.spans
        elif docx:
            _, body = split_note(source.markdown)
            spans = source.spans
            try:
                fragment_source = SectionSource(body, spans, paginated=False)
                for span in spans:
                    if set(span) != {"start_byte", "end_byte", "eligible"} or (span["eligible"] and any(
                        span["start_byte"] < end and start < span["end_byte"]
                        for start, end in source.reading_ranges.values()
                    )):
                        raise SectionMapError()
            except SectionMapError:
                raise SectionMapError("docx_note_invalid") from None
        elif image:
            body = source.body
            limit = text_limit_of(roles, digest)
            ranges = [(start, end) for number, start, end in source.transcription_ranges
                      if limit is None or number in limit]
            spans = _transcription_spans(body, ranges)
        elif pptx or sheet:
            roles.authorized_text_role(digest, kind=item["kind"])
            fragment_source = source.fragment_source
            body, spans = fragment_source.body, fragment_source.spans
        else:
            if not source.eligible_text.strip():
                trace(9, "DESCRIPTION_SKIPPED", reason="no_eligible_text")
                return StepResult("skipped", "no_eligible_text")
            phase = "legacy_description"
            fields = roles.describe(digest, source.eligible_text)
            return StepResult("done", "described", _note(enrich_note(base["markdown"], fields)), model=roles.text)

        encoded = body.encode("utf-8")
        eligible = [encoded[span["start_byte"]:span["end_byte"]].decode("utf-8")
                    for span in spans if span["eligible"]]
        trace(8, "PROVENANCE_VERIFIED", spans=len(spans),
              eligible_bytes=sum(len(value.encode("utf-8")) for value in eligible),
              eligible_characters=sum(map(len, eligible)), body_bytes=len(encoded),
              base_note_sha256=base["sha256"],
              **({"route": pdf_route} if pdf_route is not None else {}),
              **({"pages": len(source.native_pages)} if pdf
                 else {"body_sha256": hashlib.sha256(encoded).hexdigest()}))
        if not rederived and source.frontmatter_unclosed:
            raise SectionMapError("source_frontmatter_unclosed")
        direct = (text and roles.direct_terra_configured
                  and len(eligible) == 1 and len(eligible[0]) <= DIRECT_SUMMARY_LIMIT)
        if direct and not direct_allowed_of(roles, digest):
            # Configured, but the file's rules keep this item's text from that model: the standard route follows.
            _not_run(trace, "direct_summary", "egress_not_allowed", digest)
            direct = False
        if not direct and not text_allowed_of(roles, digest, item["kind"]):
            trace(9, "DESCRIPTION_SKIPPED", reason="egress_not_allowed")
            _not_run(trace, "enrich_text", "egress_not_allowed", digest)
            return StepResult("skipped", "egress_not_allowed")
        if direct:
            has_native_text = has_visible_text(eligible[0])
        elif local:
            has_native_text = local_native_text
        else:
            has_native_text = source.has_native_text if docx else any(value.strip() for value in eligible)
        if not has_native_text:
            trace(9, "DESCRIPTION_SKIPPED", reason="no_eligible_text")
            return StepResult("skipped", "no_eligible_text")

        models = SectionModels(roles, digest, trace, deadline, check_source=check_source,
                               kind=item["kind"], cancelled=cancelled)
        phase = "discovery"
        grown = None

        def set_budget(route):
            """Give the description its budget once its windows are counted, before its first request."""
            def apply(windows):
                nonlocal grown
                seconds, calls = description_budget(route, windows)
                started = deadline - DESCRIBE_SECONDS
                models.deadline, models.limit = started + seconds, calls
                if seconds != DESCRIBE_SECONDS:
                    grown = started + seconds
                trace(8, "DESCRIPTION_BUDGET", windows=windows, budget=seconds, limit=calls)
            return apply

        if fragments_route:
            if direct:
                phase = "direct_summary"
                answer = models.direct_summary(eligible[0])
                fragments, fields = build_direct_guide(body, eligible[0], spans[-1]["start_byte"], answer, trace,
                                                       model=roles.direct_summary_role.name)
                credits = {}
            else:
                fragments, credits = build_fragments(body, spans, models, trace, source=fragment_source,
                                                   budget=set_budget("fragments"))
                if item["kind"] == "xlsx":
                    from .sheet_describe import withhold_workbook_quantities

                    withhold_workbook_quantities(fragments, models, trace)
                models.check_deadline()
                phase = "synthesis"
                fields = synthesize_text(fragments, models, trace, body=body, spans=spans)
            phase = "packaging"
            fields, marked_body = publish_text(body, spans, fragments, credits, fields, trace,
                                               counts=models.fact_counts, kind=item["kind"])
        else:
            scan = pdf_route == "scan"
            toc, marked_body = build_section_map(
                body, spans, models.discover, trace, recover=True, models=models, native_evidence=not scan,
                scan_pages=approved_scans.keys(), budget=set_budget("pdf"),
            )
            phase = "reduction"
            fields = models.synthesize(toc)
            visual_header = {}
            if pdf_route is not None:
                attach_visual_evidence(toc, page_claims, [], scan_pages=approved_scans.keys())
                visual_header = _page_header(page_claims, page_credits)
                if visual_header:
                    fields["page_evidence"] = visual_header["page_evidence"]
            if scan:
                credits = visual_header.get("document_credits", {})
                identity = finish_pdf(toc, {}, set(), models.fact_counts, trace)
            else:
                mixed_claims = [row for row in page_claims if row["evidence"]["page"] not in scan_pages]
                mixed_credits = [row for row in page_credits if row["evidence"]["page"] not in scan_pages]
                attach_visual_evidence(toc, mixed_claims, mixed_credits)
                scan_credits = [row for row in page_credits if row["evidence"]["page"] in approved_scans]
                credit_sections = {**toc, None: {"credits": scan_credits}} if scan_credits else toc
                credits = document_credits(credit_sections)
                withheld = withheld_roles(credit_sections)
                identity = finish_pdf(toc, credits, withheld, models.fact_counts, trace)
            for section in toc.values():
                section.pop("credits")
            pdf_facts = pdf_records(toc, identity)
            marked_body = render_sections(body.encode("utf-8"), section_prefix(body), toc,
                                          navigation=contents_titles(section_prefix(body), toc))
            trace(9, "DOCUMENT_EVIDENCE_PACKAGED", sections=len(toc),
                  claims=sum(len(entry["claims"]) for entry in toc.values()),
                  credits=len(credits.get("authors", [])) + int("title" in credits) + int("date" in credits))
            fields = {**{key: value for key, value in fields.items() if key in header_items.CATALOG_KEYS},
                      **header_items.header_fields(facts_=pdf_facts),
                      **{key: value for key, value in fields.items() if key not in header_items.CATALOG_KEYS}}
            fields.update(evidence_version=1, document_credits=credits, section_map_version=1, fact_version=2,
                          section_toc=toc)
        phase = "packaging"
        markdown = enrich_note(base["markdown"], fields, marked_body=marked_body)
        markdown_bytes = len(markdown.encode("utf-8"))
        if markdown_bytes > MAX_MARKDOWN_BYTES:
            raise SectionMapError("section_map_limit")
        note = _note(markdown)
        if fragments_route:
            summary_line = header_items.first_item_line(markdown)
            if summary_line is None or summary_line > 20:
                raise SectionMapError("section_map_limit")
            trace(9, "TEXT_NOTE_PACKAGED", note_sha256=note["sha256"], markdown_bytes=markdown_bytes,
                  markdown_lines=markdown.count("\n") + int(not markdown.endswith("\n")),
                  summary_line=summary_line)
        header_items.written_event(trace, "compact" if fragments_route else "pdf",
                                   6 if fragments_route else 2, fields, markdown, quoted_strings())
        models.check_deadline()
        # The source's identity is confirmed once more after packaging and before publication.
        phase = "final_identity"
        check_source()
        trace(9, "SOURCE_CONFIRMED", phase=phase, note_sha256=note["sha256"],
              body_sha256=hashlib.sha256(marked_body.encode("utf-8")).hexdigest())
    except (ModelError, SectionMapError) as error:
        trace(10, "DESCRIPTION_FAILED", reason=str(error), phase=phase,
              error_class=type(error).__name__, model=roles.text)
        return StepResult("failed", str(error), model=None if fragments_route else roles.text)
    except (ValueError, TypeError, AttributeError, IndexError, KeyError, yaml.YAMLError) as error:
        trace(10, "DESCRIPTION_FAILED", reason="section_map_invalid", phase=phase,
              error_class=type(error).__name__, model=roles.text)
        return StepResult("failed", "section_map_invalid", model=None if fragments_route else roles.text)
    return StepResult("done", "described", note,
                      model=roles.direct_summary_role.name if direct else roles.text,
                      source_identity=source_identity if (
                          direct or pptx or sheet or local or docling or pdf_route is not None) else None,
                      deadline=grown)
