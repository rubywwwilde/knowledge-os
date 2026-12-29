"""One note run, from the note's bytes to the claim batch (SPEC-069, steps 3 to 13), and what follows the hand-off.

Phase A makes no Lake writes: `process_note` ends with the batch ready to hand to SPEC-070's
`enter_batches(store, writer, registry, [batch], today, run)`; `complete_handoff` records what the entry answered. The
reading of the note over MCP (`read_note`, `processing`, `get_object`) and the hand-off itself are the caller's.
"""

from __future__ import annotations

import unicodedata

import hashlib
import json
import time
import uuid
from dataclasses import dataclass, field

from kos_graph import widening as widening_mod
from kos_graph import retype as retype_mod
from kos_graph import fault, log
from kos_graph.errors import LakeError, LakeNoteUnavailable
from kos_graph.extraction import EXTRACTOR_VERSION, STAGED_EXTRACTOR_VERSION, extractor_version as route_version, batch as batch_mod, draft as draft_mod, matching, conceptbar, nickname
from kos_graph.extraction import egress as egress_mod, model as model_mod, repeats as repeats_mod, secondlook, stage_blocks, stages as stages_mod
from kos_graph.inbox import place as inbox_place
from kos_graph.extraction import linklook, note as note_mod, evidence, persist, prompt as prompt_mod, quotes, reference as reference_mod, taskcheck, tasknames, givenname
from kos_graph.extraction.index import ObjectIndex
from kos_graph.extraction import continuity, normalize
from kos_graph.extraction.normalize import normalise, sentences
from kos_graph.extraction.registry_view import ModelView
from kos_graph.harness import inputs as inputs_mod


@dataclass
class Params:
    store: object
    index: ObjectIndex
    registry: object
    run_id: str                       # the command run's ID
    source: object | None = None      # ModelSource, InjectedSource, or None (a run that needs a model is `not_done`)
    setup: object | None = None       # model.Setup, when a real model is configured
    prompt: str | None = None         # the slot's text (the module's `PROMPT` when None)
    reader: object | None = None
    config_refusal: str | None = None  # a step-1 refusal recorded on every note run of the command
    trigger: str = "cli"
    clock: object = time.monotonic
    passes: str = "staged"            # SPEC-074: `staged` (roots, subtypes, links) or `single` (SPEC-069's one request)
    allowance: object | None = None   # SPEC-069 amendment 27: the note run's allowance under `scope: listed` (read fresh for each note run)
    lake_files: list = field(default_factory=list)   # SPEC-103 E: `[(Lake ID, name)]` of the Lake's file objects, read once per command
    live_source: object | None = None  # SPEC-069 amendment 28, revision 2: `--live-pass second_look`: the real source of the second look in a checking run
    harness: object | None = None     # SPEC-089: the Harness route (`harness.route.HarnessRoute`) of the extraction requests; None is the direct route


@dataclass
class Outcome:
    run: str
    result: str                       # handoff (the batch is ready), unchanged, skipped, not_done
    reason: str | None = None
    built: object | None = None
    draft: dict | None = None
    draft_id: int | None = None
    counts: dict = field(default_factory=dict)
    file: str | None = None
    started: float | None = None
    identity_error: LakeError | None = None      # the failed check that ends the command; not set for one note's own (`LakeNoteUnavailable`)
    quota: object | None = None       # the QuotaExhausted that ended the run (SPEC-074 Amendment 3), else None
    refused: object | None = None     # the ProviderRefused that ended the run (SPEC-069 amendment 26), else None

    @property
    def batch(self):
        return self.built.batch if self.built else None


def _model_name(params: Params, injected: bool = False) -> str:
    """The run's model: `none` for a checking run, unless its second look is live (amendment 28, revision 2: the job's model is named)."""
    if injected and params.live_source is None:
        return "none"
    if params.harness is not None and params.harness.setup is not None:
        return params.harness.setup.model
    return params.setup.model if params.setup is not None else "none"


def route_of(params: Params) -> str:
    return "harness" if params.harness is not None else "direct"


def digests_of(params: Params, prompt_text: str | None, staged: bool) -> str:
    """The run's `prompt_digest`: the direct route's digest for the mode; on the Harness route the passes' (SPEC-096 part 10)."""
    if params.harness is not None:
        from kos_graph.harness import passes
        return passes.passes_digest(params.harness.sampling)
    return prompt_mod.staged_digest() if staged else prompt_mod.digest(prompt_text)


def settings_of(params: Params) -> tuple[str, str]:
    """The run's extractor version and prompt digest, from its settings alone (no note needed): what `process_note` stores with each run
    and what the shortcut of step 4 compares. Read once by whoever counts the notes of a plan (SPEC-324, Amendment 1, C2)."""
    staged = params.passes == "staged"
    prompt_text = prompt_mod.PROMPT if params.prompt is None else params.prompt
    return route_version(staged, route_of(params)), digests_of(params, prompt_text, staged)


def same_as_latest(store, content_id: str, note_content_id: str, extractor_version: str, digest: str) -> dict | None:
    """The shortcut's comparison (step 4): the latest finished run of the content, when it read the same text with the same extractor version
    and prompt digest, else None. `process_note` and the count of the notes a stopped run did not take use this one function, so that a
    note counted as waiting is a note the run would really take (the registry version is no longer part of it, SPEC-074)."""
    previous = persist.latest_done(store, content_id)
    if (previous and previous["note_content_id"] == note_content_id and previous["extractor_version"] == extractor_version
            and previous["prompt_digest"] == digest):
        return previous
    return None


def _finish(params: Params, run: str, result: str, reason: str | None, counts: dict, started: float, *, stored: bool = True) -> None:
    counts = {**counts, "seconds": round(params.clock() - started, 3)}
    if params.harness is not None:                       # SPEC-096: the Harness passes' count and cost, beside the totals
        counts = {**counts, **params.harness.tally(run)}
    if stored:
        with params.store.tx():
            persist.finish_run(params.store, run, result, reason, counts)
    harness_fields = ({"route": "harness", "harness_passes": counts["harness_passes"], "harness_cost": f"{counts['harness_cost']:.8f}"}
                      if params.harness is not None else {"route": "direct"})
    log.event(9, "extract", "NOTE_RUN_FINISHED", run=run, result=result, reason=reason or "-", **harness_fields,
              created=counts.get("created", 0), enriched=counts.get("enriched", 0), aliases=counts.get("aliases", 0), aliases_kept=counts.get("aliases_kept", 0),
              aliases_script_refused=counts.get("aliases_script_refused", 0), merges_unquoted=counts.get("merges_unquoted", 0),
              second_look_asked=counts.get("second_look_asked", 0), second_look_same=counts.get("second_look_same", 0),
              second_look_refused=counts.get("second_look_refused", 0), merges_hint_only=counts.get("merges_hint_only", 0), form_weak=counts.get("form_weak", 0), repeats=counts.get("repeats", 0),
              key_ungrounded=counts.get("key_ungrounded", 0), claims=counts.get("claims", 0), refused=counts.get("refused", 0), possibly_same=counts.get("possibly_same", 0),
              calls=counts.get("calls", 0), tokens_in=counts.get("tokens_in", 0), tokens_out=counts.get("tokens_out", 0),
              cost=model_mod.cost_text(counts.get("cost", 0.0), counts.get("cost_unknown", 0), counts.get("calls", 0)),
              proposals=counts.get("proposals", 0), instances=counts.get("instances", 0), suppressed=counts.get("suppressed", 0),
              owner_aliases_dropped=counts.get("owner_aliases_dropped", 0), trashed=counts.get("trashed", 0),
              task_names_with_doer=counts.get("task_names_with_doer", 0), tasks_dropped=counts.get("tasks_dropped", 0), retyped=counts.get("retyped", 0),
              publications_held=counts.get("publications_held", 0), by_given_name=counts.get("by_given_name", 0), given_name_refused=counts.get("given_name_refused", 0),
              ms=int(counts["seconds"] * 1000))


def _skip(params: Params, run: str, reason: str, started: float, result: str = "skipped", *, stored: bool = True) -> Outcome:
    block = "NOTE_RUN_SKIPPED"
    log.event(9, "extract", block, run=run, reason=reason)
    _finish(params, run, result, reason, {}, started, stored=stored)
    return Outcome(run, result, reason)


def _calls_totals(calls: list) -> dict:
    """The run's calls, tokens and cost (SPEC-069 amendment 26: `cost` the sum of the costs given, `cost_unknown` the calls without one)."""
    t = model_mod.totals(calls)
    del t["seconds"]
    return t


def egress_answer(params: Params, content_id: str, run: str | None, injected: bool, material: str, counting: bool = False) -> tuple:
    """`(refusal or None, answer, second look's answer or None)`: the egress question of a note run, for the direct route and the Harness
    route (SPEC-104 A3). `process_note` and the count of the notes that wait use this one function (SPEC-324, Amendment 1, C2)."""
    sources = egress_mod.other_sources(params.store)
    if params.harness is not None:
        from kos_graph.harness import config as harness_config
        refusal, answered = harness_config.egress_check(params.harness.setup, content_id, sources, run, injected, material, counting=counting)
        if refusal is None and not harness_config.same_jobs(params.harness.setup, params.setup):
            refusal, second_answer = model_mod.egress_check(params.setup, content_id, sources, run, injected, material, counting=counting)
            if refusal is None:
                return None, answered, second_answer
            answered = second_answer                  # SPEC-104 A3: the answer that refused decides how the run ends
        return refusal, answered, None
    refusal, answered = model_mod.egress_check(params.setup, content_id, sources, run, injected, material, counting=counting)
    return refusal, answered, None


def standing_no(material: str, answered: dict) -> bool:
    """A transcript with no consent is a standing choice, not a failure (amendment 34): the run skips it as `transcripts_not_allowed`."""
    return material == "transcripts" and not answered.get("refused")


def transcript_is_blocked(params: Params, content_id: str, data: bytes) -> bool:
    """Whether a run would skip this note as `transcripts_not_allowed`: no run takes it, so it waits for nobody. Judged by the functions
    `process_note` uses (`egress_answer`, `standing_no`). False for a note that is not a transcript or cannot be read here, for a refused
    configuration and when the question of consent could not be answered (SPEC-324, Amendment 1, C2). The question is asked for a count and logs
    nothing per note: no run is made and nothing is sent (the count logs one `EGRESS_COUNTED`)."""
    if params.config_refusal:
        return False
    try:
        read = note_mod.read_note_bytes(data, params.reader)
    except note_mod.ReaderRefused:
        return False
    if read.material != "transcripts":
        return False
    if params.setup is None or params.source is None:
        return True                                   # fail closed: a transcript never passes without an allowed answer
    injected = bool(getattr(params.source, "injected", False))
    refusal, answered, _ = egress_answer(params, content_id, None, injected, read.material, counting=True)
    return refusal is not None and standing_no(read.material, answered)


def process_note(params: Params, *, content_id: str, note: bytes, epoch: int, file: str | None = None, modified_at=None,
                 again: bool = False, expected_note_content_id: str | None = None, pages: int = 1, state: str = "ready",
                 final: bool = True, file_name: str | None = None, current=None, get_object=None) -> Outcome:
    """Steps 3 to 13 for one content whose note is `final` and `ready`. `file` is the app's file ID the modification time was
    read from (else the producer's key `content:<content ID>`), `modified_at` that file version's `modifiedAt`, `file_name` that
    file's name as the app shows it, which names the content's object (SPEC-069 amendment 35)."""
    started = params.clock()
    run = str(uuid.uuid7())
    store, index = params.store, params.index
    note_sha = hashlib.sha256(note).hexdigest()
    note_content_id = f"sha256:{note_sha}"
    prompt_text = prompt_mod.PROMPT if params.prompt is None else params.prompt
    view = ModelView(params.registry)
    injected = bool(params.source is not None and getattr(params.source, "injected", False))
    staged = params.passes == "staged"
    extractor_version, digest = settings_of(params)
    mode = "staged" if staged else "single"
    fault.new_note_run()
    with store.tx():
        persist.start_run(store, run=run, run_id=params.run_id, trigger=params.trigger, content_id=content_id,
                          note_content_id=note_content_id, epoch=epoch, extractor_version=extractor_version,
                          prompt_digest=digest, registry_version=view.version,
                          model=_model_name(params, injected), injected=injected, mode=mode,
                          registry_release=params.registry.release_count, route=route_of(params))
    log.event(6, "extract", "NOTE_RUN_STARTED", run=run, trigger=params.trigger, content_id=content_id, file_id=log.holder(file), note_sha256=note_sha,
              epoch=epoch, model=_model_name(params, injected), mode=mode, route=route_of(params))

    # step 3: the note
    if expected_note_content_id is not None and expected_note_content_id != note_content_id:
        raise ValueError("note bytes do not match their content ID")
    try:
        read = note_mod.read_note_bytes(note, params.reader)
    except note_mod.ReaderRefused:
        return _skip(params, run, "reader_not_supported", started)
    if read.header.get("enrich_format_version") in (1, 2):
        original = read.header.get("sha256")
        if not isinstance(original, str) or original.removeprefix("sha256:") != content_id.removeprefix("sha256:"):
            return _skip(params, run, "source_content_mismatch", started)
    log.event(7, "note", "NOTE_READ", run=run, bytes=len(note), pages=pages, state=state, final=final,
              eligible_sha256=read.eligible.sha256, eligible_chars=read.eligible.chars, doc_type=read.doc_type or "-",
              records_meeting=read.records_meeting, material=read.material)
    with store.tx():                                    # amendment 34: the material the run read, for the next runs' `also`
        persist.set_material(store, run, read.material)
    if read.eligible.chars > note_mod.MAX_ELIGIBLE_CHARS and params.harness is None:     # SPEC-096: no length limit in code on the Harness route
        _finish(params, run, "not_done", "note_too_long", {}, started)
        return Outcome(run, "not_done", "note_too_long")

    # step 4: the shortcut
    refused_here = bool(params.config_refusal)     # step 1's refusal applies to every note run, a checking run's included (amendment 28, revision 2)
    if not again and not refused_here:
        previous = same_as_latest(store, content_id, note_content_id, extractor_version, digest)
        if previous:
            if previous["epoch"] == epoch:
                return _skip(params, run, "unchanged", started, "unchanged")
            if current is not None:
                try:
                    if not current("render", run):
                        return _skip(params, run, "version_changed", started)
                except LakeError as failure:
                    failed = _not_done(params, run, "identity_unavailable", started, [])
                    failed.identity_error = None if isinstance(failure, LakeNoteUnavailable) else failure
                    return failed
            with store.tx():
                index.add_rendering(content_id, note_content_id, epoch, run)
            return _skip(params, run, "epoch_updated", started, "unchanged")

    # SPEC-089 as amended by SPEC-104 A3: the Harness route asks the egress question for a transcript as it does for text; a material that is
    # neither is refused until a specification admits it
    if params.harness is not None and read.material not in ("text", "transcripts") and not refused_here:
        from kos_graph.harness import config as harness_config
        harness_config.log_refused("harness_material_refused")
        return _not_done(params, run, "harness_material_refused", started, [])

    # amendment 27: the egress rule is honoured per note, after the shortcut and before anything is shown to the model
    params.allowance = None
    judged, listed = None, False                      # the egress answer's `also` (both scopes), kept for the second look's passages
    sl_judged, sl_listed, sl_apart = None, False, False   # the second look's own answer when it goes to another provider or model than the Harness job (SPEC-089)
    asked = params.setup is not None and not refused_here and params.source is not None
    if asked:
        unknown = egress_mod.unknown_sources(store)    # SPEC-104 A4: `unknown` is never asked, always not allowed
        refusal, answered, second = egress_answer(params, content_id, run, injected, read.material)
        if second is not None:
            sl_judged, sl_listed, sl_apart = egress_mod.judge(second.get("also"), unknown), second.get("scope") == "listed", True
        if refusal is not None:
            if standing_no(read.material, answered):    # amendment 34: no consent for a transcript is a standing choice
                return _skip(params, run, "transcripts_not_allowed", started)
            return _not_done(params, run, refusal, started, [])
        judged, listed = egress_mod.judge(answered.get("also"), unknown), answered.get("scope") == "listed"
        if egress_mod.filtering(listed, judged):    # amendment 34: also when a source in `also` is judged not allowed, whatever the scope
            params.allowance = egress_mod.Allowance(store, content_id, judged, answered.get("scope") or "listed")
    elif read.material == "transcripts" and not refused_here:     # fail closed: a transcript never passes without an allowed answer
        return _skip(params, run, "transcripts_not_allowed", started)
    allowance = params.allowance
    if not sl_apart:
        sl_judged, sl_listed = judged, params.allowance is not None
    else:
        sl_listed = egress_mod.filtering(sl_listed, sl_judged)

    # steps 5 and 6: seeds, reference dates, the recorded meeting
    seeds = read.seeds
    mentions = seeds.mentions(view.resolve_object_type)
    refs = reference_mod.resolve_references(seeds.date.value if seeds.date else None, read.records_meeting, modified_at)
    log.event(6, "seeds", "REFERENCE_RESOLVED", run=run, document="day" if refs.document_date else "null",
              meeting="day" if refs.meeting_date else "null", modified="day" if refs.modified_at else "null")
    log.event(6, "seeds", "SEEDS_BUILT", run=run, mentions=len(mentions), parties=len(seeds.parties),
              outcomes=len(seeds.outcomes), dated=len(seeds.dated))
    recorded = None
    if read.records_meeting:
        recorded = {"date": seeds.date.value if seeds.date else None, "parties": [[p.value, p.role] for p in seeds.parties]}

    # step 7: candidates
    block = matching.build_candidates(index, mentions, normalise(normalize.beside(read.eligible.for_names)), refs.meeting_date,
                                      sentences=sentences(read.eligible.for_names),
                                      line=stage_blocks.candidate_line(view) if staged else None, allowance=allowance)
    log.event(6, "match", "CANDIDATES_FOUND", run=run, mentions=block.mentions, candidates=block.count,
              rule_hits=block.rule_hits, near=block.near)

    # step 8: the data blocks, then the call
    recorded_text = (prompt_mod.recorded_meeting_block(recorded["date"], [tuple(p) for p in recorded["parties"]])
                     if recorded is not None else None)
    stage_extra = {}
    if params.harness is not None:                       # SPEC-096: the passes' files are built from these inputs, not prompt blocks
        blocks = {}
    elif staged:
        blocks, stage_extra = stages_mod.roots_blocks(store, view, note_mod.render_seeds(seeds, mentions), recorded_text, block.text,
                                                      read.eligible.text, allowance)
    else:
        blocks = prompt_mod.assemble(
            registry_text=view.render(), seeds_text=note_mod.render_seeds(seeds, mentions), recorded_meeting_text=recorded_text,
            candidates_text=block.text, eligible_text=read.eligible.text)
    with store.tx():
        persist.put_blocks(store, run, blocks)
        if stage_extra:
            persist.put_stage_blocks(store, run, "roots", stage_extra)
    prompt_digest = digest
    if params.config_refusal:
        return _not_done(params, run, params.config_refusal, started, [])
    if params.source is None:
        return _not_done(params, run, "model_not_configured", started, [])
    session = str(uuid.uuid4())                         # one session per note run: the stages and the second look's source share it (j4)
    if hasattr(params.source, "begin_run"):             # the real call's events name the run and the note's text
        params.source.begin_run(run, read.eligible.sha256, session)
    elif hasattr(params.source, "run"):
        params.source.run = run
    if params.live_source is not None:
        params.live_source.begin_run(run, read.eligible.sha256, session)
    stage_stats = None
    published_info = []
    try:                                                # the allowance's counts are logged once the request(s) are done, whatever came of them
        if params.harness is not None:
            from kos_graph.harness import assemble as assemble_mod
            task = assemble_mod.note_task(params, run=run, read=read, note=note, block=block, view=view, recorded=recorded,
                                          recorded_text=recorded_text, records_meeting=read.records_meeting,
                                          recorded_name=batch_mod.meeting_name(seeds, content_id, file_name), allowance=allowance)
            result = params.harness.run_passes(params, run=run, task=task)
            got = model_mod.Obtained(result.items, result.calls, result.failures)
            got.reason = result.reason
            stage_stats = result.stats
            if result.items is not None:
                block, published_info = result.block, result.info      # the published pass's block (part 4) is the block from here on
        elif staged:
            result = stages_mod.run_passes(params, run=run, read=read, block=block, view=view, roots=(blocks, stage_extra),
                                           recorded_name=batch_mod.meeting_name(seeds, content_id, file_name),
                                           records_meeting=read.records_meeting, clock=params.clock)
            got = model_mod.Obtained(result.items, result.calls, result.failures)
            got.reason = result.reason
            stage_stats = result.stats
        else:
            ctx = draft_mod.Context(view, frozenset(block.labels), read.records_meeting)
            rendered = prompt_mod.render(blocks, view.version, prompt_text)
            got = model_mod.obtain(params.source, ctx, rendered, run=run)
    except inputs_mod.InputLimit:
        return _not_done(params, run, "harness_input_limit", started, [])
    except model_mod.ModelUnavailable as error:
        calls = getattr(error, "calls", [])
        with store.tx():
            persist.put_calls(store, run, calls)
        stats = None if staged or not calls else {"single": model_mod.pass_stat(calls)}
        if staged and getattr(getattr(params.source, "setup", None), "scheduled", False):
            stats = {name: model_mod.pass_stat([c for c in calls if c.stage == name])
                     for name in dict.fromkeys(c.stage for c in calls if c.stage)}
        outcome = _not_done(params, run, error.reason, started, calls, stats)
        outcome.quota = error if isinstance(error, model_mod.QuotaExhausted) else None
        outcome.refused = error if isinstance(error, model_mod.ProviderRefused) else None
        return outcome
    finally:
        if allowance is not None:
            allowance.log(run)

    if published_info:
        from kos_graph.harness import assemble as assemble_mod
        assemble_mod.log_subtypes(run, published_info)
    reference, labels = refs.as_draft(), block.labels
    looked, sl_counts, sl_stat = None, {}, None       # the second look (amendment 28, revision 2), when a pick was refused

    def make_draft(items, failures, proposals=()):
        digests = prompt_mod.staged_digests()
        if params.harness is not None:                # SPEC-096: the passes' and the runtime pin's digests
            from kos_graph.harness import passes
            digests = {"harness_passes": passes.passes_digest(params.harness.sampling), "harness_runtime": passes.runtime_pin_digest()}   # part 10: no prompt of the direct route was sent
        if looked is not None:                        # amendment 28, revision 2: kept beside, not part of `prompt_digest`
            digests = {**digests, "second_look": looked.digest}
        common = dict(run=run, extractor_version=extractor_version, registry_version=view.version, prompt_digest=prompt_digest,
                      content_id=content_id, note_content_id=note_content_id, epoch=epoch,
                      eligible_sha256=read.eligible.sha256, reference=reference, labels=labels, recorded_meeting=recorded,
                      items=items, failures=failures)
        if not staged:
            draft = draft_mod.build_draft(**common)
            if looked is not None:
                draft["second_look_digest"] = looked.digest
            return draft
        return draft_mod.build_draft_staged(**common, registry_release=params.registry.release_count,
                                            prompt_digests=digests, proposals=list(proposals))
    # step 9: the schema check failed twice
    if got.items is None:
        draft = make_draft([], got.failures)
        with store.tx():
            persist.put_calls(store, run, got.calls)
            failed_id = persist.put_draft(store, draft, "schema_failed")
        log.event(8, "draft", "DRAFT_STORED", run=run, draft_id=failed_id, failures=len(got.failures))
        return _not_done(params, run, getattr(got, "reason", "schema_failed"), started, got.calls,
                         stage_stats if staged else {"single": model_mod.pass_stat(got.calls)})

    extraction_calls = list(got.calls)               # the second look's request is counted apart (amendment 28, revision 2)

    # step 10: quotes
    items = got.items
    found = quoted = 0
    for item in items:
        if "quote" not in item:                       # a `subtype` item has no quote
            continue
        quoted += 1
        result = quotes.find(read.eligible, read.fragments, item["quote"])
        item["quote_found"] = result.found
        item["unit"], item["byte_range"] = result.unit, (list(result.byte_range) if result.byte_range else None)
        if staged:
            item["anchor"] = result.anchor if result.found else None
        quotes.record(item, result)                   # amendment 39: `quote_match`, `quote_matches`
        if result.found:
            found += 1
            if not result.complete_clause and item["kind"] in ("date", "object", "value"):
                item["partial_clause"] = True
            if result.text != item["quote"]:
                item["quote_at_range"] = result.text
    log.event(6, "extract", "QUOTES_FOUND", run=run, items=quoted, found=found, not_found=quoted - found, **quotes.counts(items))
    # SPEC-103 part A3: a Task has a doer, and its doer is grounded. The Harness route's passes ran this check already; the items it dropped stay dropped.
    ranges = {draft_mod.ikey(i): i["byte_range"] for i in items if i.get("quote_found") and i.get("byte_range")}
    checked_tasks = taskcheck.check(items, ranges=ranges, registry=params.registry, labels=block.labels, index=index, eligible=read.eligible,
                                     mentions=mentions)
    taskcheck.apply(items, checked_tasks)
    taskcheck.log_checked(log, run, checked_tasks, items)
    if conceptbar.ROOT in params.registry.object_types:      # SPEC-074 Amendment 5: a Concept below the bar stays a candidate
        conceptbar.log_counts(log, run, conceptbar.apply(items, conceptbar.unit_texts(read.eligible, read.fragments), params.registry))

    proposals, root_instance = [], lambda item: False
    if staged:
        # the range check of links, then what the proposals came to (SPEC-074)
        checked = stages_mod.check_ranges(items, block=block, index=index, registry=params.registry,
                                          records_meeting=read.records_meeting)
        proposals = _proposal_rows(items)
        root_instance = lambda item: item["kind"] == "object" and (item.get("instance") or {}).get("level") == "root"

    # step 11: the policy (a root-level instance is not matched and makes no object). Two rounds (amendment 28, revision 2): round 1 only
    # finds the picks the merge guard refuses; the second look asks about them; round 2 decides again with the confirmed picks.
    repeated = repeats_mod.apply(items, run=run, stage="roots" if staged else "single")     # amendment 29: a looping answer's repeats are set aside
    live = [i for i in items if not root_instance(i) and not i.get("dropped") and not repeats_mod.is_repeat(i)]
    retype_mod.reconcile_index(store)                    # SPEC-074 Amendment 6, reading S-3: the index follows the ledger first
    hint_forms, hint_objects = index.read_hints()        # revision 4: the hint rows, read once before round 1
    log.event(6, "match", "HINT_FORMS_READ", run=run, forms=hint_forms, objects=hint_objects)
    nickname.recover(live, index, params.registry, matching.OwnerGuard(index.owner()), log, run, block.labels)
    round1: list = []
    causes1: dict = {}
    decisions = matching.decide(live, block, index, has_meeting=read.records_meeting, registry=params.registry, compat=staged,
                                refusals=round1, causes=causes1, text=read.eligible.for_names, content_id=content_id)
    if round1:
        try:
            looked = secondlook.look(params, run=run, read=read, content_id=content_id, refusals=round1,
                                     items={draft_mod.ikey(i): i for i in live}, index=index, judged=sl_judged, listed=sl_listed,
                                     number=max((c.attempt for c in got.calls), default=0) + 1, labels=block.labels,
                                     causes=causes1)
        except (model_mod.QuotaExhausted, model_mod.ScheduledRouteRefused) as error:
            calls = [*got.calls, *getattr(error, "calls", [])]
            with store.tx():
                persist.put_calls(store, run, calls)
            stats = dict(stage_stats) if staged else {"single": model_mod.pass_stat(extraction_calls)}
            if getattr(error, "calls", None):
                stats["second_look"] = model_mod.pass_stat(error.calls)
            outcome = _not_done(params, run, error.reason, started, calls, stats)
            if isinstance(error, model_mod.QuotaExhausted):
                outcome.quota = error
            return outcome
        got.calls.extend(looked.calls)
        round2: list = []
        decisions = matching.decide(live, block, index, has_meeting=read.records_meeting, registry=params.registry, compat=staged,
                                    confirmed=looked.confirmed, refusals=round2, text=read.eligible.for_names, content_id=content_id)
        sl_counts, sl_stat = secondlook.finish(looked, {draft_mod.ikey(i): i for i in live}, decisions, round2, run=run)
    owner_dropped = matching.strip_owner_aliases(items, decisions, index)     # the owner's forms are no other object's alias (step 11)
    for item in items:
        if item.get("dropped"):
            continue
        if repeats_mod.is_repeat(item):
            continue
        if root_instance(item):
            item["decision"], item["layer"] = "proposed", "none"
            continue
        d = decisions.get(draft_mod.ikey(item))
        if d is None:
            continue
        item["decision"], item["layer"] = d.decision, d.layer
        if d.decision in ("enriched", "new", "unsure", "retyped"):
            item["object_id"] = d.object_id
        if d.retyped_from:                           # SPEC-074 Amendment 6
            item["retyped_from"] = d.retyped_from
        if d.retype_held:
            item["retype_held"] = d.retype_held
        if d.pairs:
            item["pairs"] = list(d.pairs)
        if d.merge_refused:                          # amendment 28: the model's `match` stays as given; the refusal is kept beside it
            item["merge_refused"] = {"object_id": d.merge_refused, "reason": d.cause or "merge_unquoted"}
        if d.given_refused:                          # amendment 38
            item["given_name_refused"] = d.given_refused
    repeats_mod.resolve(items)
    kept_total, script_refused, taken, unseen = 0, 0, {}, 0
    note_text = unicodedata.normalize("NFC", normalize.beside(read.eligible.for_names)).casefold()
    for item in items:
        d = decisions.get(draft_mod.ikey(item))
        if d is not None and item["kind"] == "object":
            refused = []
            allowed, kept = matching.alias_plan(index, item, d, taken, params.registry, refused)
            item["alias_forms"] = allowed
            if item["kind"] == "object" and allowed:       # SPEC-326 B1: an alias is kept only when the note itself writes it
                held = [form for form in allowed if form == item["name"] or normalize.alias_in_note(form, note_text)]
                if len(held) != len(allowed):
                    item["aliases_unseen"] = [form for form in allowed if form not in held]
                    unseen += len(item["aliases_unseen"])
                    item["alias_forms"] = held
            if kept:
                item["aliases_kept"] = kept
                kept_total += len(kept)
            if refused:                                  # amendment 25: kept in the draft item, counted apart from `aliases_kept`
                item["alias_refused"] = refused
                script_refused += len(refused)
    if unseen:
        log.event(6, "extract", "ALIASES_CHECKED", run=run, unseen=unseen)
    sl_counts = {"second_look_asked": 0, "second_look_same": 0, "second_look_refused": 0, **sl_counts}
    log.event(9, "match", "MATCHES_DECIDED", run=run, **matching.counts(decisions, items, by_stem=block.by_stem, aliases_kept=kept_total,
                                                                           owner_aliases_dropped=owner_dropped,
                                                                           aliases_script_refused=script_refused,
                                                                           repeats=len(repeated)), **sl_counts)

    ranges_before = {id(i): i.get("range") for i in items if i["kind"] == "link"}
    held, held_counts = batch_mod.hold_publications(items, index, params.registry, labels=block.labels)     # SPEC-104 B9: before anything is stored
    if staged:
        # the range check's count, as the hold leaves the ranges: a link the hold judged by a retyped book's type is `ok` now (SPEC-104 B9.1)
        flipped = sum(1 for i in items if i["kind"] == "link" and ranges_before.get(id(i)) == "out_of_range" and i.get("range") == "ok")
        checked = {**checked, "ok": checked["ok"] + flipped, "out_of_range": checked["out_of_range"] - flipped}
        log.event(7, "stage", "LINKS_CHECKED", run=run, **checked)
    batch_mod.log_held(run, "extract", held)
    kept_links = widening_mod.keep_links(items, labels=block.labels, index=index, registry=params.registry, store=store,
                                         records_meeting=read.records_meeting)       # SPEC-074 Amendment 6, item 8 (B-1)
    named_doer = tasknames.check(items, index, block.labels)      # SPEC-069 amendment 37: a warning only, the name is kept
    tasknames.log_count(log, run, named_doer)

    # Check after all extraction requests, including a second look, and before the first publication write.
    recovered = {}
    if current is not None or (file and get_object):
        error = None
        try:
            if file and get_object:
                recovered = continuity.recover(index, file, content_id, items, read.eligible, get_object, run)
            valid = current is None or current("publish", run)
        except LakeError as failure:
            error, valid = failure, False
        if not valid:
            with store.tx():
                persist.put_calls(store, run, got.calls)
            stats = dict(stage_stats) if staged else {"single": model_mod.pass_stat(extraction_calls)}
            if sl_stat is not None:
                stats["second_look"] = sl_stat
            reason = "identity_unavailable" if error is not None else "version_changed"
            failed = _not_done(params, run, reason, started, got.calls, stats)
            failed.identity_error = None if isinstance(error, LakeNoteUnavailable) else error
            return failed

    # step 12: the draft and the index rows of the new objects, in one transaction
    placing = (lambda: inbox_place.place(store, run, items, proposals)) if staged else None
    refs = reference_mod.complete(refs, items)
    meeting_id, draft, draft_id, placed = _store_step(params, run, read, refs, seeds, items, decisions, recovered, content_id, note_content_id,
                             epoch, view, block, lambda its, fails: make_draft(its, fails, proposals), got, placing,
                             file_name=file_name)
    if placed is not None:
        log.event(8, "inbox", "PROPOSALS_FOUND", run=run, **placed.counts)
    if kept_links:
        with store.tx():
            widening_mod.propose_kept(store, run, params.registry, kept_links, content_id, note_content_id, draft_id)
    file_mentions, listed, cut = batch_mod.lake_file_mentions(read.eligible, read.fragments, params.lake_files, file)
    log.event(7, "handoff", "LAKE_FILES_MENTIONED", run=run, files=listed, mentioned=len(file_mentions), cut=cut)
    facts = batch_mod.NoteFacts(file or f"content:{content_id}", content_id, epoch, note_content_id, refs, seeds,
                                read.records_meeting, meeting_id, file_name=file_name, file_mentions=file_mentions)
    built = batch_mod.build(facts, draft, index, view)
    evidence.prepare(built, facts, draft, read, index, looker=linklook.looker_for(params))
    s = built.stats
    log.event(7, "handoff", "BATCH_BUILT", run=run, objects=s["objects"], claims=s["claims"], by_model=s["by_model"],
              by_code=s["by_code"], dates_kept=s["dates_kept"], parties_unresolved=s["parties_unresolved"], complete=True,
              links_self=s["links_self"])
    counts = {"items": len(items), "created": sum(1 for d in decisions.values() if d.decision in ("new", "unsure")),
              "enriched": sum(1 for d in decisions.values() if d.decision == "enriched"), "claims": s["claims"],
              "aliases": built.aliases_added, "aliases_kept": kept_total, "aliases_script_refused": script_refused,
              "merges_unquoted": sum(1 for d in decisions.values() if d.unquoted),
              "merges_hint_only": sum(1 for d in decisions.values() if d.unquoted and d.cause == "alias_hint"),
              "form_weak": sum(1 for d in decisions.values() if d.unquoted and d.cause == "form_weak"),
              "repeats": len(repeated), "key_ungrounded": sum(1 for d in decisions.values() if d.key_ungrounded), **sl_counts,
              "possibly_same": len(built.pair_claims), "owner_aliases_dropped": owner_dropped, **_calls_totals(got.calls),
              "task_names_with_doer": named_doer, "tasks_dropped": taskcheck.tasks_dropped(items),
              "by_given_name": sum(1 for d in decisions.values() if d.decision in ("enriched", "retyped") and d.layer == "given_name"),
              "given_name_refused": sum(1 for d in decisions.values() if d.given_refused is not None),
              "retyped": sum(1 for i in items if i.get("decision") == "retyped"), **held_counts}      # SPEC-104 B9: the retypes written
    counts["stages"] = dict(stage_stats) if staged else {"single": model_mod.pass_stat(extraction_calls)}
    if sl_stat is not None:
        counts["stages"]["second_look"] = sl_stat
    if staged:
        counts.update(proposals=placed.counts["proposals"], instances=placed.counts["instances"],
                      suppressed=placed.counts["suppressed"])
    return Outcome(run, "handoff", None, built, draft, draft_id, counts, file=facts.file, started=started)


def _proposal_rows(items: list) -> list:
    """One row for each `type_proposal` item: its stored ID, the entry it was placed in (the inbox's, later), its outcome and the
    type it resolved to. A proposal that names a registry type is `existing_type`; its instances became items of that type."""
    rows = []
    for item in items:
        if item["kind"] != "type_proposal":
            continue
        existing = item.get("existing")
        item["entry"], item["outcome"] = None, "existing_type" if existing else None
        if existing:
            item["resolved_type"] = existing
        row = {"key": item["key"], "stage": item["stage"], "id": item["id"], "level": item["level"], "name": item["name"],
               "entry": None, "outcome": item["outcome"], "resolved_type": existing}
        if item.get("parent"):
            row["parent"] = item["parent"]
        rows.append(row)
    for item in items:                                # an instance has its entry: an open entry's at once, a proposal's when placed
        instance = item.get("instance")
        if instance:
            item["entry"] = instance.get("entry")
    return rows


def _not_done(params: Params, run: str, reason: str, started: float, calls: list, stages: dict | None = None) -> Outcome:
    counts = _calls_totals(calls)
    if stages:
        counts["stages"] = stages
    _finish(params, run, "not_done", reason, counts, started)
    return Outcome(run, "not_done", reason, counts=counts)


def _store_step(params, run, read, refs, seeds, items, decisions, recovered, content_id, note_content_id, epoch, view, block,
                make_draft, got, placing=None, file_name=None):
    store, index = params.store, params.index
    meeting_id = None
    with store.tx():
        persist.put_calls(store, run, got.calls)
        index.add_rendering(content_id, note_content_id, epoch, run)
        # new objects, in answer order
        for item in items:
            if item["kind"] == "object" and item.get("decision") in ("new", "unsure"):
                key = draft_mod.ikey(item)
                if key in recovered:
                    ref, lake_id, name = recovered[key]
                    index.add_object(item["type"], name, run=run, object_id=item["object_id"], ref=ref, lake_id=lake_id)
                    item["decision"] = decisions[key].decision = "enriched"
                    item["layer"] = decisions[key].layer = "entered_ref"
                    continue
                index.add_object(item["type"], item["name"], item.get("alias_forms", []), run=run, object_id=item["object_id"])
                index.set_given(item["object_id"], givenname.given_key_of(item))         # amendment 38
                item["lake_id"] = None
        # enriched targets: a form is recorded at once only for an object the Lake does not have yet
        for item in items:
            if item["kind"] == "object" and item.get("decision") in ("enriched", "retyped"):
                known = index.get(item["object_id"])
                item["lake_id"] = known.lake_id if known else None
                if known is not None and index.set_given(known.object_id, givenname.given_key_of(item)) == "differs":
                    item["given_differs"] = True          # amendment 38, the reader's round 4: no given-name pair from now on
                if known is not None and not known.lake_id:
                    for form in item.get("alias_forms", []):
                        index.add_alias(known.object_id, form, run, hint=item.get("layer") == "second_look")
        for item in items:
            if item["kind"] == "object" and item.get("decision") == "new":
                item["lake_id"] = None
        # the content and the recorded meeting
        content_type = "meeting_recording" if read.records_meeting else "content"
        index.put_content(content_id, content_type)
        if read.records_meeting:
            meeting_id = _recorded_meeting(index, run, content_id, refs, seeds, items, decisions, file_name)
            _rename_hashed_meeting(index, run, meeting_id, content_id, seeds, file_name)
            index.put_content(content_id, content_type, meeting_object_id=meeting_id)
        for item in items:     # pairs; the recorded meeting is known by now
            if item["kind"] == "object" and item.get("pairs"):
                item["pairs"] = [meeting_id if t == "M-REC" else t for t in item.get("pairs", [])]
                for target in item["pairs"]:
                    if target:
                        index.add_pair(item["object_id"], target, run)
        _leave_bare_tasks(index, run, read, refs, seeds, items, decisions, content_id, note_content_id, epoch, view, block.labels, meeting_id)
        placed = placing() if placing is not None else None       # the inbox, in the same transaction (SPEC-074)
        draft = make_draft(items, got.failures)
        draft_id = persist.put_draft(store, draft, "complete")
        if placed is not None:
            placed.record(store, draft_id, run, content_id, note_content_id)

        differs = sum(1 for i in items if i.get("given_differs"))
        if differs:
            log.event(6, "match", "GIVEN_DIFFERS", run=run, count=differs)
        log.event(8, "draft", "DRAFT_STORED", run=run, draft_id=draft_id, object=sum(1 for i in items if i["kind"] == "object"),
                  link=sum(1 for i in items if i["kind"] == "link"), value=sum(1 for i in items if i["kind"] == "value"),
                  date=sum(1 for i in items if i["kind"] == "date"),
                  type_proposal=sum(1 for i in items if i["kind"] == "type_proposal"), failures=len(got.failures))
    return meeting_id, draft, draft_id, placed


def _leave_bare_tasks(index, run, read, refs, seeds, items, decisions, content_id, note_content_id, epoch, view, labels, meeting_id) -> None:
    """SPEC-326 B4: a Task kept without a doer is marked, and the mark stands on its facts. A new one that no stored fact is about would enter
    the graph with nothing to show the mark on, so it stays in the draft only: no object, no `mentioned_in`, no pair. What is a stored fact is
    asked of the batch itself, so a link the range check refused or a date no rule stores is none."""
    unnamed: dict = {}
    for item in items:
        if item["kind"] == "object" and item.get("object_id") and not item.get("dropped"):
            unnamed.setdefault(item["object_id"], []).append(item)
    unnamed = {object_id: own for object_id, own in unnamed.items() if all(i.get("doer_not_named") for i in own)
               and any(i.get("decision") in ("new", "unsure") for i in own)}
    if not unnamed:
        return
    facts = batch_mod.NoteFacts(f"content:{content_id}", content_id, epoch, note_content_id, refs, seeds, read.records_meeting, meeting_id)
    stated = evidence.stated_ends(batch_mod.build(facts, {"items": items, "given": {"labels": labels}}, index, view, stated_only=True), facts, read)
    bare = {object_id: own for object_id, own in unnamed.items() if index.get(object_id).ref not in stated}
    for object_id, own in bare.items():
        index.drop_object(object_id)
        for item in own:
            item["dropped"] = taskcheck.WITHOUT_DOER
            for name in ("decision", "object_id", "lake_id", "pairs"):
                item.pop(name, None)
            decisions.pop(draft_mod.ikey(item), None)
    for item in items:
        if item.get("pairs"):
            item["pairs"] = [target for target in item["pairs"] if target not in bare]
    if bare:
        log.event(7, "extract", "TASKS_LEFT_IN_DRAFT", run=run, count=len(bare))


def _rename_hashed_meeting(index, run, meeting_id, content_id, seeds, file_name) -> None:
    """SPEC-103 C: a full run renames, once, the note's recorded meeting whose index name is the old hash form; a later run finds a name that no
    longer matches and leaves the index as it is. The Lake follows in `batch.build`."""
    known = index.get(meeting_id) if meeting_id else None
    if known is None or known.ref != f"meeting:{content_id}" or not batch_mod.HASH_MEETING.match(known.name):
        return
    name = batch_mod.meeting_name(seeds, content_id, file_name)
    if name == known.name or batch_mod.HASH_MEETING.match(name):
        return
    index.rename(known.object_id, name, run)
    log.event(7, "extract", "MEETING_RENAMED", run=run, object=known.object_id, lake=bool(known.lake_id))


def _recorded_meeting(index, run, content_id, refs, seeds, items, decisions, file_name=None) -> str:
    existing = index.content(content_id)
    if existing and existing["meeting_object_id"]:
        return existing["meeting_object_id"]
    if refs.meeting_date:
        for item in items:
            if item["kind"] == "object" and item.get("decision") == "enriched" and item["type"] == "meeting":
                known = index.get(item["object_id"])
                if known and known.meeting_date == refs.meeting_date:
                    return known.object_id
    new = index.add_object("meeting", batch_mod.meeting_name(seeds, content_id, file_name), (), run=run,
                           ref=f"meeting:{content_id}", meeting_date=refs.meeting_date)
    return new.object_id


def complete_handoff(params: Params, outcome: Outcome, answer: dict) -> None:
    """Records what SPEC-070's entry answered for the run's batch (`answer` is the dictionary `enter_batches` returned) and ends
    the run `done`."""
    store, index, built = params.store, params.index, outcome.built
    entry = answer["batches"][0]
    refs = entry["refs"]
    claim_answers = entry["claims"]
    with store.tx():
        for ref, lake_id in refs.items():
            if ref.startswith("content:"):
                index.put_content(ref.split(":", 1)[1], "meeting_recording" if outcome.draft["given"]["recorded_meeting"] is not None
                                  else "content", lake_id=lake_id)
                continue
            known = index.by_ref(ref)
            if known is not None and not known.lake_id:
                index.set_lake_id(known.object_id, lake_id)
        for object_id, forms, hint in built.alias_adds:
            for form in forms:
                index.add_alias(object_id, form, outcome.run, hint=hint)
        for i, (a, b) in built.pair_claims.items():
            if i < len(claim_answers) and claim_answers[i].get("assertion"):
                index.set_pair_claim(a, b, claim_answers[i]["assertion"])
        evidence.bind(store, outcome.draft, claim_answers)
        persist.put_writes(store, outcome.run, _digest(built.batch), built.batch, refs, claim_answers, outcome.run)
        _fill_lake_ids(store, index, outcome)
        retype_handed(store, answer)
    refused = sum(1 for c in claim_answers if c.get("outcome") == "refused")
    log.event(8, "handoff", "CLAIMS_HANDED", run=outcome.run, claims=len(claim_answers),
              recorded=sum(1 for c in claim_answers if c.get("outcome") == "recorded"),
              unchanged=sum(1 for c in claim_answers if c.get("outcome") == "unchanged"), refused=refused, refs=len(refs))
    counts = {**outcome.counts, "refused": refused, "trashed": answer["summary"].get("objects_trashed", 0),
              "objects_retyped": answer["summary"].get("objects_retyped", 0),
              "writes_made": sum(1 for c in claim_answers if c.get("outcome") == "recorded"),
              "writes_skipped": sum(1 for c in claim_answers if c.get("outcome") == "unchanged")}
    outcome.counts = counts
    _finish(params, outcome.run, "done", None, counts, outcome.started if outcome.started is not None else params.clock())


def retype_handed(store, answer: dict) -> None:
    """SPEC-074 Amendment 6, reading S-3: the index gives each object the entry retyped, or found already of its new type, that type."""
    for r in answer.get("retypes", []):
        store.conn.execute("UPDATE idx_objects SET type_key=? WHERE lake_id=?", (r["type"], r["lake_id"]))


def _digest(batch: dict) -> str:
    return hashlib.sha256(json.dumps(batch, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def require_owner(index: ObjectIndex):
    """The instance's owner, or `UsageError("owner_missing")` (exit 2): `process` refuses before the guard and any read when
    the store has none (phase B calls this first)."""
    from kos_graph.errors import UsageError
    owner = index.owner()
    if owner is None:
        raise UsageError("owner_missing")
    return owner


def scheduled_exhausted(params: Params, content_id: str, note_content_id: str | None) -> bool:
    """SPEC-324, Amendment 1, C2: a scheduled run skips a note with three failures of its own (`persist.scheduled_failures`)."""
    if params.trigger != "scheduled":
        return False
    version = route_version(params.passes == "staged", route_of(params))
    return persist.scheduled_failures(params.store, content_id, note_content_id, version) >= persist.SCHEDULED_NOTE_LIMIT


def record_skip(params: Params, *, content_id: str, reason: str, file: str | None = None, note_content_id: str | None = None, epoch: int | None = None) -> Outcome:
    """A note run the caller ends before the note is read: `no_note`, `not_watched`, `not_final`, `not_enriched`, `version_changed`; and
    `identity_unavailable`, which says nothing of the note and so is `not_done`, not skipped.

    `no_note` (the pipeline holds no note for the content, a mistyped `--content-id` among them) is logged and counted but
    leaves no row in `run_runs`: with no note there is no note run to keep, and SPEC-069 AC-2 asks no write of it. A note
    that is not final or not enriched yet exists, so its skipped run is kept."""
    started = params.clock()
    run = str(uuid.uuid7())
    view = ModelView(params.registry)
    staged = params.passes == "staged"
    stored = reason != "no_note"
    if stored:
        with params.store.tx():
            persist.start_run(params.store, run=run, run_id=params.run_id, trigger=params.trigger, content_id=content_id,
                              note_content_id=note_content_id,
                              epoch=epoch, extractor_version=route_version(staged, route_of(params)),
                              prompt_digest=digests_of(params, params.prompt, staged),
                              registry_version=view.version, model="none", injected=False,
                              mode="staged" if staged else "single", registry_release=params.registry.release_count,
                              route=route_of(params))
    log.event(6, "extract", "NOTE_RUN_STARTED", run=run, trigger=params.trigger, content_id=content_id,
              file_id=log.holder(file), note_sha256=(note_content_id or "-").split(":")[-1], epoch=epoch if epoch is not None else 0, model="none", route=route_of(params))
    if reason == "identity_unavailable":
        return _not_done(params, run, reason, started, [])
    return _skip(params, run, reason, started, stored=stored)


def _fill_lake_ids(store, index: ObjectIndex, outcome: Outcome) -> None:
    """The Lake ID of every object item of the run's draft, now that the entry has answered: in `draft_items` and in the
    stored draft (the run's own rows; an earlier run's are never touched)."""
    draft = outcome.draft
    for item in draft["items"]:
        if item["kind"] == "object" and item.get("object_id"):
            known = index.get(item["object_id"])
            lake = known.lake_id if known else None
            if lake:
                item["lake_id"] = lake
                store.conn.execute("UPDATE draft_items SET lake_id=? WHERE draft_id=? AND item_id=?",
                                   (lake, outcome.draft_id, draft_mod.ikey(item)))
    store.conn.execute("UPDATE draft_drafts SET draft_json=? WHERE draft_id=?", (draft_mod.canonical(draft), outcome.draft_id))
