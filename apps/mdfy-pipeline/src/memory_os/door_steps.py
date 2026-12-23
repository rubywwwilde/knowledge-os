"""Run the two durable steps and report their outcomes to the Door worker."""

import hashlib
import json
import os
import stat
from time import monotonic
from dataclasses import dataclass, replace
from sqlite3 import Row

import yaml

from . import model_config, not_run
from .model_roles import ModelRoles, text_limit_of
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


def _describe_harness(item, roles, trace, deadline, cancelled, profile, instance=None, fault_cap=False, names=()):
    """Describe the stored base's body of any kind on the text route (SPEC-081 amendment 10, parts 3 to 6)."""
    from . import harness_enrich, harness_structured
    from .harness_validation import ValidationError
    from .speech.timeline import SpeechWireError, eligible_ranges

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
            _, body = split_note(base["markdown"])
            if media:
                identity = _verified_media(item, deadline)
                _, ranges = eligible_ranges(base["markdown"])
                spans, reader = _spans_of_ranges(body, ranges), "whisper"
            else:
                if not _has_docling_receipt(kind, saved):
                    # A base an earlier reader stored has no Docling receipt (part 3).
                    trace(9, "HARNESS_NOT_PUBLISHED", reason="section_map_unavailable", harness_reason="earlier_base")
                    return StepResult("skipped", "section_map_unavailable")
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
                          source_identity=identity, harness_item_map=metadata, deadline=grown)
    except harness_enrich.HarnessFailure as error:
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
             fault_cap=False, names=()) -> StepResult:
    """Describe one converted item on the Harness passes route, the only Enrich (SPEC-099). A kind whose route is
    `none` is skipped with a stated reason and nothing is sent. `names` (SPEC-113) are the names the item kept when the unit
    started; the caller reads them once, and a description that sends nothing sends no names."""
    profile = os.environ.get("MEMORY_OS_DSH_PROFILE")
    media = item["kind"] == "media"
    effective = getattr(roles, "effective", None)
    routes = model_config.describe_routes(effective, os.environ)
    if routes["media" if media else "text"] == "harness":
        return _describe_harness(item, roles, trace, deadline, cancelled, profile, instance, fault_cap, names)
    reason = ("profile_missing" if profile is None else "media_not_allowed")
    trace(9, "HARNESS_NOT_PUBLISHED", reason="model_not_configured", harness_reason=reason)
    _not_run(trace, "harness_generate", "model_not_configured", item["sha256"])
    return StepResult("skipped", "model_not_configured")
