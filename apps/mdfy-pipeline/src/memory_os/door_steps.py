"""Run the two durable steps and report their outcomes to the Door worker."""

import hashlib
import html
import json
import os
import re
import stat
import unicodedata
from collections import Counter
from itertools import accumulate
from time import monotonic
from dataclasses import dataclass, replace
from sqlite3 import Row

import yaml

from . import model_config, not_run
from .model_roles import ModelRoles, page_refusal_of, text_limit_of
from .notes import enrich_note, render_note, split_note
from .reader import MAX_SOURCE_BYTES, _identity, SourceError, check_source_identity
from .routes import FORMATS, convert_format, convert_source, read_source_text, source_reason
from .section_evidence import document_credits
from .visual_evidence import visual_records
from .converters import (csv_table, docling_comparison, docling_image_trial, docling_input, docling_media_trial,
                         docling_route, local_document)
from .converters.text import TextConversionError


DESCRIBE_SECONDS = 1_200  # the floor of a description's time budget, and speech's budget (SPEC-062)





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
    media_completed_at: float | None = None
    harness_item_map: dict | None = None
    # SPEC-324: the harness's own reason and the failing sandbox check, so that the class of the failure can be chosen.
    detail: str | None = None
    check: str | None = None
    # local base, its provenance and the count of what stays unread, staged until accepted publication
    reread: tuple[dict, dict, tuple] | None = None


def _not_run(trace, job, reason, digest, units=1):
    """The item-level record that a model job did not run (SPEC-064): job, reason and units; the unit's own trace
    carries the item's digest (`sha256`) and the operation identifiers."""
    trace(9, "MODEL_JOB_NOT_RUN", job=job, reason=reason, units=units)


# Internal codes of a base that fails its checks: the host sees only `section_map_invalid`.
INVALID_ELIGIBLE_RANGES_INVALID = "eligible_ranges_invalid"
INVALID_ELIGIBLE_NOT_UTF8_BOUNDARY = "eligible_not_utf8_boundary"
INVALID_BASE_INVALID = "base_invalid"
INVALID_BASE_DIGEST_MISMATCH = "base_digest_mismatch"
INVALID_PROVENANCE_EPOCH_MISMATCH = "provenance_epoch_mismatch"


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


def _speech_convert(item, trace, checkpoints, deadline, cancelled, *, revalidate=False):
    from .speech.runtime import transcribe, verified_source
    from .speech.probe_decode import Clock, MediaFailure
    from .speech.timeline import SpeechWireError, build_base, clock_label

    try:
        identity = _media_identity(item["source"])
        if revalidate:
            # A receipt can have waited across restarts. Refuse changed bytes before any model access.
            clock = Clock(deadline if deadline is not None else monotonic() + 1200, cancelled)
            with verified_source(item["source"], item["sha256"], clock, trace):
                pass
        info, segments = transcribe(item["source"], item["sha256"], checkpoints, trace,
                                    deadline=deadline, cancelled=cancelled)
        metadata = {name: getattr(info, name) for name in
                    ("media_kind", "container", "audio_stream", "duration_ms")}
        if info.seam_cuts:
            # A seam that was cut by time (SPEC-010 amendment 1) is marked in the header, by the row-label clock.
            metadata["speech_seam_cuts"] = [clock_label(cut) for cut in info.seam_cuts]
        note = _note(build_base(item["sha256"], identity[2], metadata,
                                [(s.start_ms, s.end_ms, s.text) for s in segments]))
        check_source_identity(item["source"], identity)
        header = note["header"]
        trace(9, "SPEECH_TIMELINE_VALIDATED", segments=len(segments), note_sha256=note["sha256"],
              seam_cuts=len(info.seam_cuts))
        return StepResult("done", note=note, route="whisper", source_identity=identity,
                          provenance={"epoch": item["epoch"], "note_sha256": note["sha256"],
                                      "transcript_sha256": header["transcript_sha256"],
                                      "timeline_sha256": header["timeline_sha256"]})
    except (MediaFailure, SourceError, SpeechWireError) as error:
        # `check` names the failing test of a diagnostic (SPEC-010 amendment 3), and only a failure that has one writes it.
        named = {"check": error.check} if getattr(error, "check", None) else {}
        trace(10, "MEDIA_BOUNDARY_FAILED", stage=getattr(error, "stage", "assembly"),
              reason=str(error), error_class=getattr(error, "diagnostic", type(error).__name__), **named)
        if str(error) == "media_not_configured":
            _not_run(trace, "recognize_speech", "media_not_configured", item["sha256"])
        return StepResult("failed", str(error), route="whisper")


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


def _compare_docling(item, roles, trace, deadline, conversion_unit=None, *, confirm_attempt=None):
    digest, kind, path = item["sha256"], item["kind"], item["source"]
    route = docling_comparison.READER
    stage = "configure"
    provenance = None
    try:
        # A listed CSV is an isolated fidelity trial. Refuse a misconfigured trial before a
        # normal converter can schedule any model work for it. Unlisted digests use the ordinary route.
        if kind == "image" and not docling_image_trial.trial_allowed(roles, digest):
            return None
        if kind in {"csv", "html", "epub", "image"}:
            trial = docling_comparison.listed(kind, digest)
            if trial is None:
                return None
        else:
            trial = None
        if trial is not None and trial.mode == "local-web" and roles.allowed_digest is not None:
            return None
        if kind == "csv" or trial is not None and trial.mode == "local-web":
            policy_invalid = (bool(roles.whisper)
                              or roles.policy is not None and roles.policy.layer != "synthetic")
            if kind == "csv" and (policy_invalid or roles.page_role):
                raise docling_comparison.ComparisonError("configure", "comparison_csv_policy_invalid")
            if kind != "csv" and (policy_invalid or roles.page_role is not None and roles.policy is None):
                raise docling_comparison.ComparisonError("configure", "comparison_web_policy_invalid")
        elif kind != "image":
            if text_limit_of(roles, digest) is not None:
                return None
            policy = roles.policy
            if policy is not None:
                if policy.layer != "synthetic":
                    return None
                if (page := roles.page_role) is not None:
                    decision = policy.decide(page.provider, "pages", page.name, digest)
                    if not decision.allowed or decision.pages is not None:
                        return None
            if trial is None:
                trial = docling_comparison.listed(kind, digest)
                if trial is None:
                    return None
        mode = {"mode": trial.mode} if trial.mode else {}
        trace(8, "DOCLING_COMPARISON_SELECTED", route=route, **mode)
        stage = "convert"
        if kind == "csv":
            markdown, identity, provenance = docling_comparison.prepare_csv(
                trial, path, digest, item["epoch"], conversion_unit, trace, deadline=deadline)
        elif trial.mode == docling_image_trial.MODE:
            markdown, identity, provenance = docling_image_trial.prepare(
                trial, path, digest, item["epoch"], conversion_unit, roles, trace,
                confirm_attempt=confirm_attempt, deadline=deadline)
        elif trial.mode == "local-office":
            if roles.allowed_digest is not None:
                return None
            if roles.page_role is not None and roles.policy is None or roles.whisper:
                raise docling_comparison.ComparisonError("configure", "comparison_office_policy_invalid")
            markdown, identity, provenance = docling_comparison.prepare_office(
                trial, path, kind, digest, item["epoch"], conversion_unit, roles, trace, deadline=deadline)
        elif trial.mode == "local-web":
            markdown, identity, provenance = docling_comparison.prepare_web(
                trial, path, kind, digest, item["epoch"], conversion_unit, roles, trace, deadline=deadline)
        elif kind == "text":
            markdown, identity = docling_comparison.prepare_text(trial, path, digest, item["epoch"], trace,
                                                                 deadline=deadline)
        else:
            body, identity = docling_comparison.prepare(trial, path, kind, digest, item["epoch"], trace,
                                                        deadline=deadline)
            markdown = render_note(body, digest, identity[2], route, kind=kind,
                                   extra={"media_type": docling_comparison.MEDIA_TYPES[kind]})
        note = _note(markdown)
        check_source_identity(path, identity)
    except csv_table.CsvError as error:
        from .sheet_reader import UNSUPPORTED
        reason = str(error)
        outcome = "unsupported" if reason in UNSUPPORTED["csv"] else "failed"
        facts = {"limit_kind": error.limit} if error.limit else {}
        trace(10, "UNIT_FAILED", stage="admission", route=route, reason=reason, check=error.check or "-", **facts)
        return StepResult(outcome, reason, route=route)
    except TextConversionError as error:
        reason = str(error)
        outcome = "unsupported" if reason in {"unsupported_format", "empty_source"} else "failed"
        trace(9, "DOCLING_COMPARISON_TEXT_REFUSED", check=error.check or "-", outcome=outcome, reason=reason, **mode)
        trace(10, "UNIT_FAILED", stage="normalize", route=route, reason=reason)
        return StepResult(outcome, reason, route=route)
    except docling_comparison.ComparisonError as error:
        stage, reason = error.stage, error.reason
        if stage == "unsupported":
            trace(10, "UNIT_FAILED", stage="admission", route=route, reason=reason)
            return StepResult("unsupported", reason, route=route)
    except SourceError as error:
        stage, reason = "source", str(error)
    except (OSError, ValueError, RecursionError):
        reason = "comparison_result_invalid"
    else:
        return StepResult("done", note=note, route=route, source_identity=identity, provenance=provenance,
                          model=roles.page if provenance and provenance.get("readings") else None)
    trace(10, "UNIT_FAILED", stage=stage, route=route, reason=reason)
    return StepResult("failed", reason, route=route)


class _Flow:
    """What one conversion unit says about its route, for `CONVERT_ROUTE_FINISHED` (SPEC-090)."""

    def __init__(self):
        self.route = None  # `docling` or `earlier` once `CONVERT_ROUTE_SELECTED` is logged; None for an unknown kind
        self.fallback = "none"
        self.started = monotonic()
        self.table_cell_items = None  # the receipt's `metrics.table_cell_items` on a Docling route (SPEC-093, part 5)


def _selected(trace, flow, route, reason, **facts):
    flow.route = route
    trace(9, "CONVERT_ROUTE_SELECTED", route=route, reason=reason, **facts)


def convert(item: Row, roles: ModelRoles, trace, *, checkpoints=None, deadline=None,
            cancelled=None, conversion_unit=None, confirm_attempt=None) -> StepResult:
    """Read the verified source and prepare the base result of this unit.

    The units the page job was due to read and did not are counted by reason, logged as `MODEL_JOB_NOT_RUN` and
    stored with the stage (SPEC-064). The route that ran, and why, is logged between `CONVERT_ROUTE_SELECTED` and
    `CONVERT_ROUTE_FINISHED` (SPEC-090).
    """
    flow = _Flow()
    with not_run.collecting() as ledger:
        result = _convert(item, roles, trace, checkpoints=checkpoints, deadline=deadline, cancelled=cancelled,
                          conversion_unit=conversion_unit, confirm_attempt=confirm_attempt, flow=flow)
    entries = not_run.entries(ledger)
    for entry in entries:
        _not_run(trace, entry["job"], entry["reason"], item["sha256"], entry["units"])
    if flow.route is not None:
        trace(10 if result.outcome == "failed" else 9, "CONVERT_ROUTE_FINISHED", route=flow.route,
              fallback=flow.fallback, outcome=result.outcome, reason=result.reason or "-",
              duration_ms=int((monotonic() - flow.started) * 1000),
              **({} if flow.table_cell_items is None else {"table_cell_items": flow.table_cell_items}))
    return replace(result, jobs_not_run=tuple(entries)) if entries else result


def _media_convert(item, roles, trace, checkpoints, deadline, cancelled, conversion_unit, confirm_attempt):
    digest = item["sha256"]
    native = _speech_convert(item, trace, checkpoints, deadline, cancelled,
                             revalidate=getattr(getattr(roles, "effective", None), "offline", False))
    native_finished = monotonic()
    if (native.outcome != "done" or deadline is None or native_finished >= deadline
            or not os.environ.get("MEMORY_OS_T325_DIRECTORY")
            or not docling_media_trial.trial_allowed(roles, digest)):
        return native
    try:
        trial = docling_comparison.listed("media", digest)
    except docling_comparison.ComparisonError as error:
        trace(9, "DOCLING_COMPARISON_MEDIA_HELD", reason=error.reason)
        return native
    if trial is None:
        return native
    trace(8, "DOCLING_COMPARISON_SELECTED", route=docling_comparison.READER, mode=trial.mode)
    try:
        result = docling_media_trial.prepare(trial, item, native, trace, unit=conversion_unit,
                                             confirm_attempt=confirm_attempt, deadline=deadline)
    except Exception as error:
        trace(10, "DOCLING_COMPARISON_MEDIA_HELD", reason="comparison_media_candidate_error",
              error_class=type(error).__name__)
        result = native
    return replace(result, media_completed_at=native_finished)


def _convert(item: Row, roles: ModelRoles, trace, *, checkpoints=None, deadline=None,
             cancelled=None, conversion_unit=None, confirm_attempt=None, flow=None) -> StepResult:
    """Route one unit (SPEC-090): the media and unknown kinds as before; a trial-listed digest by the comparison
    trial; every other file of a switched kind by Docling, with the earlier reader as the fallback."""
    flow = flow if flow is not None else _Flow()
    digest, kind = item["sha256"], item["kind"]
    if kind == "unknown":
        # No converter reads this file, and no byte of it is read here.
        trace(9, "CONVERSION_SKIPPED", reason="unsupported_source")
        return StepResult("skipped", "unsupported_source")
    flow.started = monotonic()
    if getattr(getattr(roles, "effective", None), "text_only", False):
        if kind != "text":
            trace(9, "CONVERSION_SKIPPED", reason="unsupported_format")
            return StepResult("unsupported", "unsupported_format")
        _selected(trace, flow, "earlier", "kind_not_switched")
        return _earlier_convert(item, roles, trace)
    if kind == "media":
        _selected(trace, flow, "earlier", "kind_not_switched")
        return _media_convert(item, roles, trace, checkpoints, deadline, cancelled, conversion_unit, confirm_attempt)
    if os.environ.get("MEMORY_OS_T325_DIRECTORY") and docling_comparison.is_listed(kind, digest):
        announced = False

        def watch(importance, block, /, **facts):
            nonlocal announced
            if block == "DOCLING_COMPARISON_SELECTED" and not announced:
                announced = True
                mode = docling_route.mode_of(kind)
                _selected(trace, flow, "docling", "trial_listed", **({"mode": mode} if mode else {}))
            trace(importance, block, **facts)

        comparison = _compare_docling(item, roles, watch, deadline, conversion_unit, confirm_attempt=confirm_attempt)
        if not announced:
            _selected(trace, flow, "docling" if comparison is not None else "earlier", "trial_listed")
        if comparison is not None:
            return comparison
        flow.route = "earlier"
    else:
        route, reason = docling_route.decide(kind, roles, digest)
        if route == "docling":
            attempted = _default_docling(item, roles, trace, deadline, conversion_unit, cancelled, confirm_attempt,
                                         flow)
            if attempted is not None:
                return attempted
        elif reason == "docling_unavailable" and os.environ.get("MEMORY_OS_DSH_PROFILE") is not None:
            _selected(trace, flow, "docling", reason)
            trace(10, "UNIT_FAILED", stage="runtime", route=docling_comparison.READER, reason="docling_unavailable")
            return StepResult("failed", "docling_unavailable", route=docling_comparison.READER)
        else:
            _selected(trace, flow, "earlier", reason)
    return _earlier_convert(item, roles, trace)


def _attempt_guard(confirm_attempt, cancelled):
    """The check that a Docling attempt is still the store's current unit and that the service is not stopping."""
    def guard():
        if confirm_attempt is not None:
            confirm_attempt()
        if cancelled is not None and cancelled():
            raise RuntimeError("service stopping")
    return guard


def _docling_attempt(item, roles, trace, deadline, unit, confirm_attempt, guard):
    """One Docling conversion on the default route: the note, its source identity and its provenance."""
    digest, kind, path = item["sha256"], item["kind"], item["source"]
    trial = docling_route.trial_for(kind)
    if trial is None:
        raise docling_comparison.ComparisonError("configure", "comparison_directory_invalid")

    def confirm():
        try:
            guard()
        except RuntimeError:
            raise docling_comparison.ComparisonError("identity", "comparison_unit_obsolete") from None

    confirm()
    if kind == "csv":
        markdown, identity, provenance = docling_comparison.prepare_csv(
            trial, path, digest, item["epoch"], unit, trace, deadline=deadline)
    elif kind == "image":
        markdown, identity, provenance = docling_image_trial.prepare(
            trial, path, digest, item["epoch"], unit, roles, trace,
            confirm_attempt=guard if confirm_attempt is not None else None, deadline=deadline)
    elif trial.mode == "local-office":
        markdown, identity, provenance = docling_comparison.prepare_office(
            trial, path, kind, digest, item["epoch"], unit, roles, trace, deadline=deadline)
    else:
        markdown, identity, provenance = docling_comparison.prepare_web(
            trial, path, kind, digest, item["epoch"], unit, roles, trace, deadline=deadline)
    note = _note(markdown)
    check_source_identity(path, identity)
    confirm()
    return note, identity, provenance


def _table_cell_items(item, note, provenance):
    """The receipt's count of table-cell items the conversion skipped, or None when the receipt has none (SPEC-093, part 5)."""
    from . import harness_structured

    try:
        report = harness_structured.load_receipt(item, note["markdown"], provenance)
        count = (report.get("metrics") or {}).get("table_cell_items")
    except Exception:  # a receipt that cannot be read is not this log line's business
        return None
    return count if type(count) is int and count >= 0 else None


# The refusals of the picture route's inspection (and the route's own `empty_source`) and the earlier image reader's
# outcome for each (`routes._UNSUPPORTED["image"]`); a picture over the source limit ends `failed / source_limit`.
_PICTURE_REFUSALS = {"picture_malformed": "failed", "picture_limit": "failed", "picture_unsupported": "unsupported",
                     "empty_source": "unsupported"}


# What a file is told when a limit stops it (SPEC-333): the reason a person reads for each inner code of a Docling attempt that ends
# a file for its size. Every other code keeps `docling_<fallback>`. A worker the system killed (signal 9) is a passing failure.
_LIMIT_ENDS = {
    "comparison_office_pdf_page_limit": "page_limit", "page_limit": "page_limit",
    "character_limit": "character_limit", "docling_item_limit": "character_limit", "docling_chunk_limit": "character_limit",
    "docling_response_size_limit": "character_limit", "comparison_reply_too_large": "character_limit",
    "comparison_office_receipt_limit": "character_limit", "comparison_office_markdown_limit": "character_limit",
    "comparison_markdown_limit": "character_limit",
    "source_limit": "source_limit", "comparison_office_source_limit": "source_limit",
    "comparison_office_projection_limit": "source_limit", "comparison_office_picture_input_limit": "source_limit",
    "docling_image_byte_limit": "source_limit", "docling_source_size_limit": "source_limit",
    "comparison_worker_signal_9": "unexpected",
}


def _picture_refusal(kind, failure, stage, code):
    """SPEC-118 part 7: the outcome a picture refused as a whole ends with under the profile, else None. Only the
    picture route: `docling_route.classify` serves every route and keeps `docling_held` for a source over the limit."""
    if kind != "image":
        return None
    if isinstance(failure, SourceError) and code == "source_limit":
        return "failed"
    if (isinstance(failure, docling_comparison.ComparisonError) and stage in {"inspect", "unsupported"}
            and failure.reason == code):
        return _PICTURE_REFUSALS.get(code)
    return None


def _default_docling(item, roles, trace, deadline, unit, cancelled, confirm_attempt, flow):
    """Convert on the default Docling route (SPEC-090). A StepResult ends the unit; None means the attempt fell
    back, and the caller runs the earlier reader once in the same unit."""
    digest, kind = item["sha256"], item["kind"]
    route = docling_comparison.READER
    _selected(trace, flow, "docling", "qualified", mode=docling_route.mode_of(kind))
    guard = _attempt_guard(confirm_attempt, cancelled)
    started = monotonic()
    failure = None
    with not_run.collecting() as attempt:
        try:
            note, identity, provenance = _docling_attempt(item, roles, trace, deadline, unit, confirm_attempt, guard)
        except Exception as error:  # nothing the route raises may end the unit as unexpected (SPEC-090)
            failure = error
    if failure is None:
        if cancelled is not None and cancelled():
            return StepResult("failed", "unexpected", route=route)  # the service is stopping: the result is dropped
        for reason, units in attempt.items():
            not_run.note_not_run(reason, units)
        flow.table_cell_items = _table_cell_items(item, note, provenance)
        return StepResult("done", note=note, route=route, source_identity=identity, provenance=provenance,
                          model=roles.page if provenance and provenance.get("readings") else None)
    if cancelled is not None and cancelled():
        # The service is stopping: the unit ends as today, its result is dropped and the earlier reader is not started.
        return StepResult("failed", "unexpected", route=route)
    action, fallback, stage, code = docling_route.classify(failure)
    error_class = type(failure).__name__
    if action == "superseded":
        trace(10, "UNIT_FAILED", stage=stage, route=route, reason=code)
        return StepResult("failed", code, route=route)
    if action == "source":
        trace(10, "UNIT_FAILED", stage="source", route=route, reason=code)
        return StepResult("failed", code, route=route)
    if action == "configure":
        trace(10, "UNIT_FAILED", stage="configure", route=route, reason="unexpected", docling_reason=code,
              error_class=error_class)
        return StepResult("failed", "unexpected", route=route)
    docling_route.remove_attempt(digest, item["epoch"])
    if os.environ.get("MEMORY_OS_DSH_PROFILE") is not None:
        # Only Docling (SPEC-081 amendment 10, part 7): no earlier reader under the profile.
        refusal = _picture_refusal(kind, failure, stage, code)
        if refusal is not None:
            # SPEC-118 part 7: a picture refused as a whole keeps the reason and outcome the earlier image reader stores.
            trace(10, "UNIT_FAILED", stage=stage, route=route, reason=code, docling_reason=code)
            return StepResult(refusal, code, route=route)
        reason = _LIMIT_ENDS.get(code, "docling_" + fallback)
        trace(10, "UNIT_FAILED", stage=stage, route=route, reason=reason, docling_reason=code)
        if fallback == "unavailable" and docling_route.mark_unavailable():
            trace(9, "DOCLING_RUNTIME_CHECKED", outcome="unavailable", reason="runtime_unavailable")
        return StepResult("failed", reason, route=route)
    trace(8, "DOCLING_FALLBACK", stage=stage, reason="docling_" + fallback, docling_reason=code,
          duration_ms=int((monotonic() - started) * 1000))
    if fallback == "unavailable" and docling_route.mark_unavailable():
        trace(9, "DOCLING_RUNTIME_CHECKED", outcome="unavailable", reason="runtime_unavailable")
    flow.route, flow.fallback = "earlier", fallback
    return None


def _earlier_convert(item, roles, trace):
    """The earlier readers of the kind: the local document reader, the registered formats, then the PDF and text."""
    digest = item["sha256"]
    if item["kind"] in local_document.KINDS:
        return _local_document_convert(item, roles, trace)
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






def _base_epoch_ok(saved, item) -> bool:
    """A provenance's `base_epoch` (SPEC-114) is a whole number of an epoch before the current one."""
    base_epoch = saved.get("base_epoch")
    return type(base_epoch) is int and 0 <= base_epoch < item["epoch"]


def _verified_text_body(item: Row, source, base: dict) -> str:
    """Bind a fresh local conversion, including its source metadata, to this epoch."""
    saved = json.loads(item["provenance"])
    # A describe-only epoch (SPEC-114) moves the provenance to itself and adds `base_epoch`, the conversion's epoch.
    expected = {"epoch": item["epoch"], "note_sha256": base["sha256"]}
    if type(saved) is dict and "base_epoch" in saved and _base_epoch_ok(saved, item):
        expected["base_epoch"] = saved["base_epoch"]
    if (type(saved) is not dict or type(saved.get("epoch")) is not int
            or base != _note(source.markdown)
            or saved != expected):
        raise ValueError("section_map_invalid")
    return split_note(source.markdown)[1]














def _has_docling_receipt(kind, saved):
    """Whether a stored provenance is a Docling default-route base (amendment 10 corrected, point 4): a string
    `comparison_receipt_sha256` and a string `unit`, and a `reader`, where present, equal to the Docling reader. The CSV
    converter stores no `reader`; an earlier reader's base has no receipt."""
    return (isinstance(saved.get("comparison_receipt_sha256"), str) and isinstance(saved.get("unit"), str)
            and saved.get("reader", docling_comparison.READER) == docling_comparison.READER)






def _verified_media(item, deadline):
    """Describe's streaming check of a media source: its identity, read in blocks, with the 2 GiB bound."""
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
    return identity


def _spans_of_ranges(body, ranges):
    """Spans over the whole body from ascending, apart eligible ranges that lie on UTF-8 boundaries."""
    from .harness_validation import ValidationError

    raw = body.encode("utf-8")
    spans, cursor = [], 0
    for start, end in ranges:
        if not cursor <= start < end <= len(raw):
            raise ValidationError(INVALID_ELIGIBLE_RANGES_INVALID)
        if (raw[start] & 0xC0) == 0x80 or (end < len(raw) and (raw[end] & 0xC0) == 0x80):
            raise ValidationError(INVALID_ELIGIBLE_NOT_UTF8_BOUNDARY)
        if cursor < start:
            spans.append({"start_byte": cursor, "end_byte": start, "eligible": False})
        spans.append({"start_byte": start, "end_byte": end, "eligible": True})
        cursor = end
    if cursor < len(raw):
        spans.append({"start_byte": cursor, "end_byte": len(raw), "eligible": False})
    return spans


_FRAME_TEXTS = {"scan": "transcription", "describe": "description"}      # an image's two texts, as its two readers name them


def _page_model_answers(provenance, model, kind=None, outcomes=None) -> tuple:
    """How the reader of a note numbers what the page model read, and by (number, which text) None where there is a text, else the reason
    why there is none. In place of these only how many texts there are, where the reader stores no more; None when it cannot be told: a
    form that this code does not know, or a note from before the provenance.

    Every reader keeps them in one of three places: `visual_answers`, the texts by page (PDF) or picture (DOCX); `readings`, the texts by
    picture (PPTX, XLSX), for an image an entry a frame with its text and its description, for the first Docling pilot a list, and for
    Docling since then only their number; `outcomes`, a list (HTML, EPUB). In a list stands a text or the reason why there is none. A
    reader that asks no page model (CSV, plain text, speech) names none. An image has the same frames in every reader, so `outcomes`, what
    the receipt of its Docling conversion says, is put in the same words."""
    if kind == "image" and outcomes is not None:
        return "frames", {(str(number), _FRAME_TEXTS[mode]): None if picture.page_model else picture.left or "description_unread"
                          for (number, mode), picture in outcomes.pictures.items()}
    provenance = provenance or {}
    place = next((name for name in ("visual_answers", "readings", "outcomes") if provenance.get(name) is not None), None)
    if place is None:
        return None, 0 if model is None else None
    found, answers = provenance[place], {}
    if type(found) not in (dict, list):
        return None, found if type(found) is int else None
    for number, entry in found.items() if type(found) is dict else enumerate(found):
        entry = entry if type(entry) is dict else {"text": entry}
        if not entry.keys() & {"text", "transcription", "description", "reason"}:
            return None, None
        for name in _FRAME_TEXTS.values() if "transcription" in entry else ("text",):
            text = entry.get(name)
            if type(text) not in (str, type(None)):
                return None, None
            # The image reader stores no reason for a missing description; any other text missing without one is an empty answer.
            answers[str(number), name] = None if text and text.strip() else entry.get("reason") or (
                "description_unread" if name == "description" and text is None else "model_abstained")
    if type(beside := provenance.get("unread")) is dict:                  # PPTX, XLSX: the reasons
        answers = {(str(number), "text"): reason for number, reason in beside.items()} | answers
    if type(beside := provenance.get("not_read")) is list:                # DOCX: the pictures in which the model found nothing
        answers = {(str(number), "text"): "model_abstained" for number in beside} | answers
    return "frames" if kind == "image" and type(found) is dict else (place, type(found) is list and len(found)), answers


def _how_many(answers) -> int | None:
    return sum(reason is None for reason in answers.values()) if type(answers) is dict else answers


def page_model_texts(provenance, model) -> int | None:
    """How many texts of a page model a note has, by its provenance and the model beside it. None when it has some, but not how many."""
    return _how_many(_page_model_answers(provenance, model)[1])


def page_model_numbers(provenance, model, kind) -> tuple | None:
    """The pages or pictures of a note whose text a page model read, by number. None when there are none; empty when it is only known that
    there are some."""
    numbered, answers = _page_model_answers(provenance, model, kind)
    if _how_many(answers) == 0:
        return None
    if type(answers) is not dict or numbered != "frames" and numbered[1]:      # a list has places and no numbers
        return ()
    return tuple(sorted({int(number) for (number, _), reason in answers.items() if reason is None}))


def has_page_model_text(item) -> bool:
    """Whether the stored note has text that a page model read. One that cannot be counted is taken for a note that has it."""
    return page_model_texts(json.loads(item["provenance"]) if item["provenance"] else None, item["convert_model"]) != 0


def page_text_lost(item, kept, roles, result, trace, *, renewal=False, cut=()) -> str | None:
    """Why the new conversion (`result`) of the same bytes may not take the place of the note that a person started again, or None when it
    may. `kept` is that note and what stood beside it (`DoorStore.replaced`).

    One rule: the new conversion takes the place of a note with text of a page model only when it is shown to be no poorer.
    (a) Both have a receipt, and the two can be compared: picture by picture (`page_outcomes.text_lost`).
    (b) Both number the pages or pictures in the same way, as one earlier reader does each time, and every reader the frames of an image:
        each text of the note has one in its own place now.
    (c) Neither (another reader, another version of Docling, a form that this code does not know): there are at least as many texts as
        before, and one more for each page that an outage or a missing key left, also where the second local reader read it instead: that
        page may be one that had a text. Without an outage fewer are enough when no more is left without a text than was before: then this
        reader cuts the file into fewer pictures. What no other conversion can read (`later_reading.SAME_AGAIN`) is not counted, or it
        would hold the note for ever.
    In each a text goes by the owner's choice: the page model, or the rule for this page, is gone (`page_outcomes.CHOSEN`). So it does when
    another model has answered: only an outage, or a description whose reader does not store why it is missing, keeps the note from that.

    A person has a way on from every refusal. After an outage or without a key: start the file again when the model or its key is back.
    When the model gave nothing usable, or found nothing where there was a text: start it again, or choose another page model.

    A `renewal` is not a start of this file that a person chose, so it has a rule of its own (`_renewal_loses`)."""
    from . import page_gate, page_outcomes

    if renewal:
        return _renewal_loses(item, kept, result, trace, cut)
    if not has_page_model_text(kept):
        return None
    saved, fresh = json.loads(kept["provenance"] or "{}"), result.provenance or {}
    same_model = kept["convert_model"] == roles.page
    before, after = (page_outcomes.read(docling_route.directory(), item["sha256"], item["kind"], provenance, note)
                     for provenance, note in ((saved, saved.get("note_sha256")), (fresh, result.note["sha256"])))
    reason = page_outcomes.text_lost(before, after, same_model)
    if reason != "":
        return reason
    numbered, then = _page_model_answers(saved, kept["convert_model"], item["kind"], before)
    numbered_now, now = _page_model_answers(fresh, result.model, item["kind"], after)
    had, has = _how_many(then), _how_many(now) or 0
    entries, entries_then = (
        [entry for entry in found or () if entry["job"] == "read_pages"]
        for found in (result.jobs_not_run, json.loads(kept["convert_jobs_not_run"] or "[]")))
    matters = page_gate.OUTAGE | {"description_unread"} if has and not same_model else None      # None: every reason
    if numbered is not None and numbered == numbered_now:
        gone = [_why_gone(item, roles, now, key, entries) for key, reason in then.items()
                if reason is None and now.get(key, "") is not None]
        # `native_text_repeated`: the note has these words as the file's own.
        return next((reason for reason in gone if reason not in page_outcomes.CHOSEN | {"native_text_repeated"}
                     and (matters is None or reason in matters)), None)
    if had is None:
        trace(9, "STORED_TEXTS_NOT_COUNTED", reason="provenance_form_unknown")
    left = _reasons_left(item["kind"], entries, now, after, result.pages)
    left_then = _reasons_left(item["kind"], entries_then, then, before, json.loads(kept["convert_pages"] or "{}"))
    away = [reason for reason in left if reason in page_gate.OUTAGE]
    if away and (had is None or has < had + len(away)):       # each of these may be one that had a text
        return away[0]
    if had is not None and has >= had:
        return None
    more = Counter(left) - Counter(left_then) if len(left) > len(left_then) else Counter()
    return next((reason for reason in more if matters is None or reason in matters), None)


def _why_gone(item, roles, now, key, entries) -> str:
    """Why the text of this page or picture is not there in the new reading. The readers of PDF and DOCX store no reason beside it: then
    today's rule for it says so, or what was counted for the file."""
    from . import later_reading, page_gate, page_outcomes

    if key in now:
        return now[key]
    if roles.page is None:
        return "model_not_configured"
    if (refusal := page_refusal_of(roles, item["sha256"], int(key[0]), "page" if item["kind"] == "pdf" else "picture")) is not None:
        return refusal
    counted = [entry["reason"] for entry in entries if entry["reason"] not in page_outcomes.CHOSEN | later_reading.NOTHING_UNREAD]
    return next((reason for reason in counted if reason in page_gate.OUTAGE), counted[0] if counted else "model_abstained")


def _reasons_left(kind, entries, answers, outcomes, pages) -> list:
    """A reason for each text that a note does not have, though another conversion might: from the count beside it and what its reader
    stores, without the owner's choice and what no conversion can read."""
    from . import later_reading, page_gate, page_outcomes

    counted = [entry["reason"] for entry in entries for _ in range(entry["units"])]
    own = [reason for reason in answers.values() if reason] if type(answers) is dict else []
    if kind == "image":
        left = own if type(answers) is dict else counted * 2      # one count a frame, of two texts
    else:
        # The count leaves out a page that only the second local reader read, because of an outage, and one in which the model found
        # nothing; but if a page has no text at all, whoever read it, it is counted, as `no_ocr`.
        nothing_found = own.count("model_abstained") - counted.count("no_ocr")
        if outcomes is not None:      # the receipt has each picture's own reason, where the count says `no_ocr` of every scan without a word
            counted, nothing_found = [picture.left for picture in outcomes.pictures.values() if picture.left and not picture.page_model], 0
        elif kind == "pdf" and type(answers) is dict:      # the earlier reader says only how many pages have no answer
            nothing_found += (pages or {}).get("visual_unread", 0) - sum(reason != "text_incomplete" for reason in counted)
        left = counted + ["model_abstained"] * nothing_found
    beyond = page_outcomes.CHOSEN | later_reading.NOTHING_UNREAD | later_reading.SAME_AGAIN | not_run.NOT_DUE - {"model_abstained"}
    return [reason for reason in left if reason not in beyond]


def _seen(kind, provenance, model, outcomes) -> tuple:
    """How the reader of a note numbered its pictures, pages, frames or places, and each of them (`page_outcomes.Seen`). None for them when it
    cannot be known which of them have a text: the note names a receipt that cannot be read, or its provenance has an unknown form."""
    from . import page_outcomes

    if outcomes is not None:
        return ("receipt", outcomes.versions, outcomes.pictures.keys()), page_outcomes.seen(outcomes)
    numbered, answers = _page_model_answers(provenance, model, kind)
    if "comparison_receipt_sha256" in provenance and (answers != 0 or kind in ("pdf", "image")):      # these two have a second local reader
        return None, None
    if type(answers) is not dict:
        return None, None if answers is None else [page_outcomes.Seen(page_outcomes.Picture(page_outcomes.READ, True, False))] * answers
    modes, found = {name: mode for mode, name in _FRAME_TEXTS.items()}, []
    for (number, name), reason in answers.items():
        picture = page_outcomes.Picture(page_outcomes.READ, True, False) if reason is None else page_outcomes._picture(reason)
        identity = (int(number), ()) if kind == "pdf" else ((int(number), modes[name]), ()) if kind == "image" and name in modes else None
        found.append(page_outcomes.Seen(picture, identity, (number, name)))
    return numbered, found


def _renewal_loses(item, kept, result, trace, cut) -> str | None:
    """Why a renewal may not take the place of the stored note, or None. It may only when (1) it can be known which texts of pictures, pages,
    frames and places the stored note has, whoever read them; (2) each of them is accounted for in the new one (`page_outcomes.not_accounted`,
    where the rule stands); (3) none of them is now cut short, and no text is known to be missing that was not missing before. No setting and
    no other model excuses a loss, and more texts than before make up for none. `cut` names what the new conversion cut short."""
    from . import page_gate, page_outcomes

    saved, fresh = json.loads(kept["provenance"] or "{}"), result.provenance or {}
    before, after = (page_outcomes.read(docling_route.directory(), item["sha256"], item["kind"], provenance, note)
                     for provenance, note in ((saved, saved.get("note_sha256")), (fresh, result.note["sha256"])))
    (numbered, then), (numbered_now, now) = (_seen(item["kind"], saved, kept["convert_model"], before), _seen(item["kind"], fresh, result.model, after))
    if then is None:
        trace(9, "STORED_TEXTS_NOT_COUNTED", reason="provenance_form_unknown")
        return "text_incomplete"
    now, alike = now or [], numbered is not None and numbered == numbered_now      # a new note of which nothing is known accounts for nothing
    counted_then, counted = ({entry["reason"]: entry["units"] for entry in found or () if entry["job"] == "read_pages"}
                             for found in (json.loads(kept["convert_jobs_not_run"] or "[]"), result.jobs_not_run))
    left_then, left = (Counter(one.picture.left for one in found if one.picture.left) | Counter(units)
                       for found, units in ((then, counted_then), (now, counted)))
    lost = page_outcomes.not_accounted(then, now, alike, after.in_tables if after is not None else (),
                                       next((reason for reason in left if reason in page_gate.OUTAGE), None))
    if lost is not None:      # "": the new reading does not know of it, so the reason is what is left unread now and was not, if there is any
        return lost or next(iter(left - left_then), "text_incomplete")
    # A paragraph that Docling's copy of a DOCX left out is counted here too. In any other kind a text that is cut short is no loss when nobody
    # had read that page or picture before.
    missing_then, missing = counted_then.get("text_incomplete", 0), counted.get("text_incomplete", 0)
    more = missing > missing_then and (item["kind"] == "docx" or sum(counted.values()) > sum(counted_then.values())
                                       or page_outcomes.cut_now(then, now, alike, cut) > missing_then)
    return "text_incomplete" if more else None


# Scripts written without spaces between words, by the first word of a character's Unicode name: there a line may join the next one.
_RUNS_ON = ("CJK", "IDEOGRAPHIC", "HIRAGANA", "KATAKANA", "BOPOMOFO", "THAI", "LAO", "KHMER", "MYANMAR", "TIBETAN")


def _loses_text(item, note) -> bool:
    """Whether `note` lacks a line or a table cell of the file's own text in the stored note, or has it fewer times.

    By letters and digits only, as a paragraph missing from Docling's reply is found (SPEC-337), and without the forms in which the two
    readers differ: the bars and tags of a table, the address of a link, a word that a hyphen breaks over two lines, and the number
    before a list item or in a heading, which each counts itself.
    """
    from .converters.docx_copy import letters

    def parts(markdown):
        lines = re.split(r"\n|</?(?:table|thead|tbody|tr|th|td|br)\b[^>]*>|(?<!\\)\|", re.sub(r"(?<!\\)\]\([^()\s]*\)", "]", markdown))
        plain = (re.sub(r"[\\*]", "", line) for line in lines)      # the two readers escape and mark a number in different ways
        found = (html.unescape(re.sub(r"^\s*(?:[-#]+ )?[0-9]+(?:\.[0-9]+)*\.\s+(?=\S)", "", line)) for line in plain)
        words = [list(filter(None, map(letters, re.split(r"[\W_]+", unicodedata.normalize("NFKC", line))))) for line in found]
        return Counter("".join(line) for line in words if line), {"".join(line): line for line in words}

    body = split_note(json.loads(item["note"])["markdown"])[1].encode("utf-8")
    stored = "\n".join(body[span["start_byte"]:span["end_byte"]].decode("utf-8")
                       for span in json.loads(item["provenance"])["spans"] if span["eligible"])
    # A broken word is joined here alone: in the new text it is found over the ends of two lines, and there the next line may be another one.
    old, _ = parts(re.sub(r"(?<=\w)[-\u2010][\s\\]*\n\s*(?=[^\W\d_])", "", stored))
    new, words_of = parts(split_note(note["markdown"])[1])
    # A line that is not there as it is may stand inside a longer one, or over the ends of several. The longest is looked for first, and
    # what was found is taken out, so that no text counts for two. The readers may space the words differently, so it is looked for
    # without spaces, but whole words only: "No" is not in "Notes". A number may not stand so: the note also has the numbers of clauses.
    words = [word for line in (new - old).elements() for word in words_of[line]]
    rest, ends = "".join(words), {0, *accumulate(map(len, words))}

    def whole(at):      # a word may begin or end here
        return at in ends or not all(c.isalnum() and not unicodedata.name(c, "").startswith(_RUNS_ON) for c in rest[at - 1:at + 1])

    for part in sorted((old - new).elements(), key=len, reverse=True):
        at = -1 if part.isdigit() else rest.find(part)
        while at >= 0 and not (whole(at) and whole(at + len(part))):
            at = rest.find(part, at + 1)
        if at < 0:
            return True
        rest = rest[:at] + "\n" * len(part) + rest[at + len(part):]
    return False


def _left_unread(item, result, incomplete) -> tuple:
    """The count to store with a published reread. What nobody read stays counted under the reason it has; the local run's own reasons
    would call a logo, or a picture that timed out, not set up. The pages that the second local reader (Granite) read now are taken off
    the reasons for which it stands in (SPEC-327, B2.5). `incomplete` is how many places the new text is known to miss."""
    from . import page_gate, page_outcomes

    # `text_incomplete` was said of the text that is replaced.
    entries = [entry for entry in json.loads(item["convert_jobs_not_run"] or "[]") if entry["reason"] != "text_incomplete"]
    read = 0
    if entries and item["kind"] == "pdf":
        found = page_outcomes.read(docling_route.trial_for("pdf").directory, item["sha256"], "pdf", result.provenance, result.note["sha256"])
        if found is not None:      # no page model took part: every picture in the state `read` is Granite's scan of a page
            read = sum(picture.state == page_outcomes.READ for picture in found.pictures.values())
        # A page in which the page model found nothing is unread too, but not counted. Granite may have read just that one: when in doubt
        # a counted page stays counted.
        unread = json.loads(item["convert_pages"] or "{}").get("visual_unread", 0)
        read = max(0, read - max(0, unread - sum(entry["units"] for entry in entries)))
    for reasons in (page_gate.SETTINGS, page_gate.OUTAGE):
        for entry in entries:
            if entry["reason"] in reasons:
                taken = min(read, entry["units"])
                entry["units"] -= taken
                read -= taken
    return (*(entry for entry in entries if entry["units"]), *not_run.entries({"text_incomplete": incomplete} if incomplete else {}))


def reread_legacy(item, roles, trace, deadline, unit, cancelled, confirm_attempt):
    """Use the regular offline Docling worker without a page recipient or an earlier-reader fallback.

    Text that a page model read is replaced only by a page model (SPEC-327, B2.5), and a local reread has none: a note with such text is
    refused before anything starts. A reread that is known to miss text (SPEC-337) is refused when the stored note has that text. The
    check says why.
    """
    kind, digest = item["kind"], item["sha256"]
    trace(9, "LEGACY_REREAD_STARTED", reason="section_map_unavailable")
    if has_page_model_text(item):
        trace(10, "LEGACY_REREAD_FINISHED", outcome="failed", reason="page_model_text_would_be_lost")
        return StepResult("skipped", "section_map_unavailable", check="page_model_text_would_be_lost")
    route, reason = docling_route.decide(kind, roles, digest)
    if getattr(getattr(roles, "effective", None), "text_only", False) or docling_comparison.is_listed(kind, digest):
        route, reason = "earlier", "source_restricted"
    if route == "docling":
        with not_run.collecting() as fresh:
            result = _default_docling(item, ModelRoles(), trace, deadline, unit, cancelled, confirm_attempt, _Flow())
        if result is not None and result.outcome == "done":
            incomplete = fresh["text_incomplete"]
            # Of a PDF only a scan without a text layer is counted so: the note has nothing of it, or text of a page model (refused above).
            if incomplete and kind == "docx" and _loses_text(item, result.note):
                trace(10, "LEGACY_REREAD_FINISHED", outcome="failed", reason="text_would_be_lost")
                return StepResult("skipped", "section_map_unavailable", check="text_would_be_lost")
            trace(9, "LEGACY_REREAD_FINISHED", outcome="done", reason="-", note_sha256=result.note["sha256"])
            return replace(result, jobs_not_run=_left_unread(item, result, incomplete))
        reason = result.reason if result is not None else "docling_failed"
    trace(10, "LEGACY_REREAD_FINISHED", outcome="failed", reason=reason)
    if reason in {"source_changed", "source_missing", "source_unreadable", "source_limit"}:
        return StepResult("failed", reason)
    return StepResult("skipped", "section_map_unavailable")


def _describe_harness(item, roles, trace, deadline, cancelled, profile, instance=None, fault_cap=False, names=(),
                      reread=None):
    """Describe the stored base's body of any kind on the text route (SPEC-081 amendment 10, parts 3 to 6)."""
    from . import harness_enrich, harness_structured
    from .harness_validation import ValidationError
    from .speech.timeline import SpeechWireError, converted, eligible_ranges

    kind, digest, path = item["kind"], item["sha256"], item["source"]
    media = kind == "media"
    try:
        try:
            keys = harness_enrich.authorize(roles, profile, digest, "transcripts" if media else "text")
        except harness_enrich.HarnessFailure as refusal:
            if not media:
                raise
            # The host accepts a skipped media description only for these reasons; the log keeps the exact refusal.
            trace(9, "HARNESS_NOT_PUBLISHED", reason=refusal.reason, harness_reason=refusal.detail)
            return StepResult("skipped", "speech_text_not_authorized")
        # Outside the inner `try`: a refusal here ends the item `skipped / model_not_configured`, media included
        # (SPEC-081 amendment 11, parts 4 and 5).
        harness_enrich.preflight(profile, getattr(keys, "layer", "-"), trace)
        base = json.loads(item["note"])
        header = base["header"]
        report = None
        replacement = None
        if kind == "text":
            source = read_source_text("text", path, digest)
            reason = _source_reason(source.reason)
            trace(8, "READER_RETURNED", reader_operation=source.operation_id,
                  outcome="failed" if reason else "verified", reason=reason or "-")
            if reason:
                return StepResult("failed", reason)
            if source.frontmatter_unclosed:
                return StepResult("failed", "source_frontmatter_unclosed")
            body = _verified_text_body(item, source, base)
            identity, spans, reader = source.identity, source.spans, "text"
        else:
            saved = json.loads(item["provenance"]) if item["provenance"] else None
            if (type(base) is not dict or type(base.get("markdown")) is not str
                    or base != _note(base["markdown"])):
                raise ValidationError(INVALID_BASE_INVALID)
            if base["sha256"] != item["note_sha256"]:
                raise ValidationError(INVALID_BASE_DIGEST_MISMATCH)
            if (type(saved) is not dict or saved.get("epoch") != item["epoch"]
                    or ("base_epoch" in saved and not _base_epoch_ok(saved, item))):
                raise ValidationError(INVALID_PROVENANCE_EPOCH_MISMATCH)
            if media:      # a start of the description alone keeps the described note: the text under it is described again
                base = _note(converted(base["markdown"], saved.get("note_sha256")))
                header = base["header"]
            _, body = split_note(base["markdown"])
            if media:
                identity = _verified_media(item, deadline)
                _, ranges = eligible_ranges(base["markdown"])
                spans, reader = _spans_of_ranges(body, ranges), "whisper"
            else:
                if reread is not None and saved.get("reader") != docling_comparison.READER:
                    fresh = reread()
                    if fresh.outcome != "done":
                        return fresh
                    base, saved = fresh.note, fresh.provenance
                    replacement = base, saved, fresh.jobs_not_run
                    header, body = split_note(base["markdown"])
                    identity = fresh.source_identity
                else:
                    identity = None
                if not _has_docling_receipt(kind, saved):
                    # A base an earlier reader stored has no Docling receipt (part 3).
                    trace(9, "HARNESS_NOT_PUBLISHED", reason="section_map_unavailable", harness_reason="earlier_base")
                    return StepResult("skipped", "section_map_unavailable")
                if identity is None:
                    limit = local_document.MAX_SOURCE if kind in {"html", "epub"} else MAX_SOURCE_BYTES
                    _, identity = docling_input.read_verified_input(path, digest, limit, limit_reason="source_limit")
                try:
                    report = harness_structured.load_receipt(item, base["markdown"], saved)
                except harness_structured.ReceiptNotReady as error:
                    trace(9, "HARNESS_NOT_PUBLISHED", reason="section_map_unavailable", harness_reason=error.reason)
                    return StepResult("skipped", "section_map_unavailable")
                spans = harness_structured.source_spans(body.encode("utf-8"), report)
                reader = "docling"
                if kind in {"html", "pdf"}:
                    trace(8, "HARNESS_CONVERSION_BOUND", source_sha256=report["markdown_sha256"],
                          conversion_unit=report["unit"], count=len(report.get("chunks") or []))

        def current():
            check_source_identity(path, identity)

        # The restricted diagnostics (SPEC-081 amendment 4, part 6): the instance's data folder and the layer its models
        # file resolved. The writer itself writes only on the synthetic layer and fails closed on any other.
        effective = getattr(roles, "effective", None)
        diagnostics = harness_enrich.Diagnostics(instance, getattr(effective, "layer", None),
                                                 f"{item['item_id']}-{item['epoch']}")
        # SPEC-093, part 1: a unit of the section map is a receipt item on a Docling base.
        starts = {i["start_byte"] for i in (report or {}).get("items") or () if isinstance(i, dict)
                  and type(i.get("start_byte")) is int} or None
        # SPEC-095, part 8: on the passes route a non-media description has 1,800 s (media keeps the door's 1,200 s).
        grown = None
        if not media:
            grown = deadline - DESCRIBE_SECONDS + harness_enrich.PASSES_SECONDS
        try:
            markdown = harness_enrich.run(body, spans, header, keys, trace, deadline if grown is None else grown, cancelled,
                                          current, diagnostics=diagnostics, reader=reader, item_starts=starts,
                                          # SPEC-113: the names the unit read at its start; `authorize` above has decided that the
                                          # item's text may go to this recipient, and the names go only where it goes.
                                          **({"names": tuple(names)} if names else {}),
                                          **({"fault_cap": True} if fault_cap else {}))
        except OSError as error:
            # T-142: the source's own checks during the run raise SourceError. An OSError from the Harness's processes,
            # pipes or files is not a fault of the source, so it is not named `source_unreadable`.
            trace(10, "HARNESS_NOT_PUBLISHED", reason="unexpected", error_class=type(error).__name__)
            return StepResult("failed", "unexpected")
        metadata = harness_structured.publication_map(report) if kind in {"html", "pdf"} else None
        return StepResult("done", getattr(markdown, "reason", "described"), _note(markdown), route="harness", model=harness_enrich.model_of(keys),
                          source_identity=identity, harness_item_map=metadata, deadline=grown, reread=replacement)
    except harness_enrich.HarnessFailure as error:
        if error.detail == "harness_key_refused":       # the other descriptions wait for a good one (`model_config.waiting_key`)
            model_config.refuse_key(getattr(roles, "effective", None), keys.recipient["provider"], keys[0])
        trace(9, "HARNESS_NOT_PUBLISHED", reason=error.reason, harness_reason=error.detail)
        skipped = {"egress_not_allowed", "model_not_configured", "no_eligible_text"}
        return StepResult("skipped" if error.reason in skipped else "failed", error.reason,
                          detail=error.detail if isinstance(error.detail, str) else None, check=getattr(error, "check", None))
    except (SourceError, OSError) as error:
        reason = _source_reason(str(error)) if isinstance(error, SourceError) else "source_unreadable"
        trace(10, "HARNESS_NOT_PUBLISHED", reason=reason)
        return StepResult("failed", reason)
    except (ValidationError, docling_comparison.ComparisonError, SpeechWireError) as error:
        trace(10, "HARNESS_NOT_PUBLISHED", reason="section_map_invalid", harness_reason=str(error))
        return StepResult("failed", "section_map_invalid")
    except (ValueError, TypeError, KeyError, yaml.YAMLError) as error:
        trace(10, "HARNESS_NOT_PUBLISHED", reason="section_map_invalid", error_class=type(error).__name__)
        return StepResult("failed", "section_map_invalid")


def describe(item: Row, roles: ModelRoles, trace, deadline: float, cancelled=None, instance=None,
             fault_cap=False, names=(), reread=None) -> StepResult:
    """Describe one converted item on the Harness passes route, the only Enrich (SPEC-099). A kind whose route is
    `none` is skipped with a stated reason and nothing is sent. `names` (SPEC-113) are the names the item kept when the unit
    started; the caller reads them once, and a description that sends nothing sends no names."""
    profile = os.environ.get("MEMORY_OS_DSH_PROFILE")
    media = item["kind"] == "media"
    effective = getattr(roles, "effective", None)
    routes = model_config.describe_routes(effective, os.environ)
    if routes["media" if media else "text"] == "harness":
        return _describe_harness(item, roles, trace, deadline, cancelled, profile, instance, fault_cap, names, reread)
    reason = ("profile_missing" if profile is None else "media_not_allowed")
    trace(9, "HARNESS_NOT_PUBLISHED", reason="model_not_configured", harness_reason=reason)
    _not_run(trace, "harness_generate", "model_not_configured", item["sha256"])
    return StepResult("skipped", "model_not_configured")
