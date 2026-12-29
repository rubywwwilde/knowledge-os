"""The Harness route of one note run (SPEC-096): up to three passes, each a fresh sealed session. Pass 1 is a draft of the whole note, the
later ones review the latest kept answer; code checks structure, quotes, types and known labels item by item and publishes the latest kept
answer into today's staged run.

`HarnessRoute` lives on the run's `Params` (`params.harness`). `run_passes` is called once for a note run (and once for a backfill); it
returns the published answer's items and block, or the reason the note run is not done.
"""

from __future__ import annotations

import hashlib
import json
import os
import signal
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from kos_graph import fault, log
from kos_graph.extraction import draft as draft_mod, model as model_mod, persist, quotes, taskcheck
from kos_graph.harness import broker, inputs, passes as passes_mod, pins, runner as runner_mod
from kos_graph.harness.sampling import Sampling

INFRASTRUCTURE = runner_mod.INFRASTRUCTURE + ("harness_budget", "harness_key_refused")     # reasons that end the note run and start no further one (a key is the command's, m1.3)
HOST_PIPE_ENV = "KOS_GRAPH_HOST_PIPE"             # SPEC-096 amendment (m), m2.6: `1` when the server keeps this process's standard input open as a pipe
UPSTREAM = ("harness_upstream", "harness_provider", "harness_upstream_silent")
_PROCESS_START = []


def process_start() -> str:
    """The start label of this graph process (m2.3): 16 random hex digits, made once."""
    if not _PROCESS_START:
        _PROCESS_START.append(uuid.uuid4().hex[:16])
    return _PROCESS_START[0]


REVIEW_TWO_MAX_CHARS = 30_000     # SPEC-103 F2: over this many SOURCE.md characters, a kept pass 2 ends the passes ...
REVIEW_TWO_MAX_REMARKS = 5        # ... when its check dropped at most this many items (rows of `kept: false`)


def _one_decimal(value):
    """A seconds figure with one decimal (`125.3`), or `-` when the runner found it missing or out of range."""
    return "-" if value is None else f"{value:.1f}"


def _tool_counts(counts):
    """Tool names arrive from the worker. Preserve totals and keep its labels private."""
    safe = {}
    for name, count in counts.items():
        label = name if name in broker.TOOL_NAMES or name == "unnamed" else "other"
        safe[label] = safe.get(label, 0) + count
    return safe or "-"


def _dash(value):
    """A checked fact of a log line, or `-` when the runner found it missing or out of range."""
    return "-" if value is None else value


class HarnessStop(model_mod.ModelUnavailable):
    """A note run ends here: `harness_budget`, or an infrastructure reason. Carries the calls and failures made so far."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.calls, self.failures = [], []


@dataclass
class AttemptRecord:
    """One row of `run_harness_attempts`: a pass (`stage` is `extract` or `backfill`, `attempt` its number)."""
    stage: str
    attempt: int
    kind: str                  # draft | review
    outcome: str               # described | unchanged | no_output
    reason: str | None
    findings: int              # the pass's remarks
    quotes: int
    not_found: int
    requests: int
    delegations: int
    tool_calls: dict
    tokens_in: int
    tokens_out: int
    cost: float
    providers: list
    seconds: float


@dataclass
class Validated:
    items: list                # the answer's items as `validate_stage` returned them (with `dropped` reasons), keys set
    info: list = field(default_factory=list)   # what the run logs once the pass is published (SUBTYPES_DECIDED rows)


@dataclass
class PassTask:
    """What one note run (or one backfill) hands the passes."""
    stage: str                       # `extract` or `backfill`
    base: inputs.Base
    label_map: inputs.LabelMap
    view: object
    read: object
    has_meeting: bool
    block: object                    # the run's own block: a CandidateBlock (extract) or a label-to-object dict (backfill)
    labels_of: object                # block -> {label: object ID}
    with_labels: object              # (block, {label: object ID}) -> that pass's own copy of the block
    validate: object                 # (survivors, pass block) -> Validated; raises `draft.AnswerRejected`
    kinds: dict
    review_backfill: bool = False
    index: object = None             # SPEC-103 part A3: the object index of a note run (its owner and known persons), for the host's task check


@dataclass
class KeptPass:
    number: int
    items: list
    block: object
    previous: dict               # `{"items": [...]}` as the host kept it
    remarks: list
    info: list


@dataclass
class PassesResult:
    items: list | None
    block: object | None
    calls: list = field(default_factory=list)
    failures: list = field(default_factory=list)
    stats: dict = field(default_factory=dict)
    reason: str = "harness_failed"
    published: int = 0
    decided: str = "none_kept"
    info: list = field(default_factory=list)
    passes: int = 0
    cost: float = 0.0


@dataclass
class HarnessRoute:
    setup: object                              # model.Setup of the job `extract_graph_harness` (key None in a checking run)
    cap: float
    checking: bool = False
    answers: dict = field(default_factory=dict)  # a checking run: pass number 1..3 -> the agent's answer texts (several: the parts)
    bundle_dir: str | None = None
    answer_dir: str | None = None                # a backfill checking run: `<content hex>.backfill.<N>.json` is pass N's answer
    content_hex: str | None = None               # the backfill note run's content, set by `run_backfill`
    attempt_runner: object = None                # the runner of one pass (`runner.run_attempt` when None; replaced in tests)
    runtime_check: object = None                 # the preflight (`runner.check_runtime` when None)
    clock: object = None                         # seconds (`time.monotonic` when None)
    spent: float = 0.0                         # the command's passes, all notes
    tallies: dict = field(default_factory=dict)   # run -> {"passes", "cost"}
    _preflight: set = field(default_factory=set)
    cancel_requested: bool = False                # SIGTERM or SIGINT arrived while a pass was in hand (SPEC-089 Amendment 1, SPEC-104 C8)
    attempt_in_hand: bool = False
    terminate: object = None                      # `terminate(signal number)` ends the process by that signal; replaced in tests
    signal_caught: int | None = None              # the first stop signal that arrived: the process ends by it (SPEC-104 C8)
    sampling: Sampling = field(default_factory=Sampling)    # SPEC-104 C7: the command's settable sampling; the defaults are today's
    sweeper: object = None                        # SPEC-096 amendment (m), m2.4: `sweeper(instance, start)` (`runner.sweep_leftovers` when None; replaced in tests)
    instance: str | None = None                   # m2.3: the labels of the command's containers and volumes, set at its first `run_passes`
    start: str | None = None
    kill: object = None                           # `kill(pid, signal number)` (`os.kill` when None; replaced in tests)
    _swept: bool = False
    _watching: bool = False

    # ---- a stopped run (SPEC-089 Amendment 1): the server's SIGTERM ends the pass in hand cleanly, then the process
    def on_signal(self, number=None, frame=None) -> None:
        """The handler of the Harness route for SIGTERM and for SIGINT (SPEC-104 C8). During a pass it only sets the runner's cancel hook, a
        second signal included; at any other moment the process ends at once by the signal it got, as it would without a handler."""
        if self.signal_caught is None:
            self.signal_caught = number if number is not None else signal.SIGTERM
        if self.attempt_in_hand:
            self.cancel_requested = True
        else:
            self.end()

    on_sigterm = on_signal                        # the name SPEC-089 Amendment 1 gave it

    def end(self) -> None:
        """Ends the process by the signal that stopped it (SIGTERM when none is known), with the default action."""
        number = self.signal_caught if self.signal_caught is not None else signal.SIGTERM
        (self.terminate or _end_by)(number)

    def cancelled(self) -> bool:
        return self.cancel_requested

    def attempt(self, spec):
        """Runs one pass with the SIGTERM handler's hook: `attempt_in_hand` is true from the first container to the cleanup."""
        spec.cancelled = self.cancelled
        self.attempt_in_hand = True
        try:
            return (self.attempt_runner or runner_mod.run_attempt)(spec)
        finally:
            self.attempt_in_hand = False

    def tally(self, run: str) -> dict:
        t = self.tallies.get(run, {"passes": 0, "cost": 0.0})
        return {"harness_passes": t["passes"], "harness_cost": round(t["cost"], 8)}

    # ---- one note run's passes
    def run_passes(self, params, *, run: str, task: PassTask) -> PassesResult:
        """The passes of part 6, with the money and time of part 7. Raises `HarnessStop` (an infrastructure reason, or `harness_budget`
        before the note's first pass), `model_mod.QuotaExhausted`, `model_mod.ModelUnavailable` and `model_mod.ProviderRefused`, each with
        the calls and failures made so far; returns `PassesResult` otherwise (`items` None: no pass kept an answer)."""
        stage = task.stage
        if not self.checking and run not in self._preflight:      # no Docker or no image: the note run ends before any request
            try:
                (self.runtime_check or runner_mod.check_runtime)()
            except runner_mod.InfraError as error:
                config_log_refused(error.reason, True, run=run)
                raise self._stop(error.reason, [], [])
            self._preflight.add(run)
        self._begin_command(params)
        note_spent, horizon = 0.0, None
        kept: KeptPass | None = None
        carried: list = []
        records, calls, failures, stats, outcomes, results = [], [], [], {}, [], []
        stop = None
        number = 0
        while number < pins.PASSES:
            number += 1
            if number == 3 and outcomes[1] == "unchanged":                 # a review that found nothing to change is the end
                break
            if (number == 3 and outcomes[0] == "described" and outcomes[1] == "described" and task.base.source_chars > REVIEW_TWO_MAX_CHARS and kept is not None
                    and kept.number == 2 and sum(1 for r in kept.remarks if not r.kept) <= REVIEW_TWO_MAX_REMARKS):
                stop = "review_two"                                        # SPEC-103 F2: a large note's kept first review is published, no second review
                break
            note_left = round(pins.NOTE_USD - note_spent, 8)
            command_left = round(self.cap - self.spent, 8)
            budget = round(min(note_left, command_left) - pins.BUDGET_MARGIN_USD, 8)   # the caps' budget `L`, the broker's `limit`; Amendment (h):
            term = "command_cap" if command_left <= note_left else "note_cap"             # the share `PASS_USD` is apart from it, on settled spend
            if budget < pins.MIN_PASS_USD:
                binding = "command_cap" if command_left <= note_left else "note_cap"
                if number == 1:
                    config_log_refused("harness_budget", False, run=run)
                    raise self._stop("harness_budget", calls, failures)
                stop = binding
                break
            now = (self.clock or time.monotonic)()
            if horizon is None:
                horizon = now + pins.NOTE_SECONDS - pins.HORIZON_MARGIN
            left = horizon - now
            if left < pins.MIN_PASS_SECONDS:
                stop = "no_time"
                break
            review = kept is not None
            try:
                result, record, call, passed = self._one_pass(params, run, task, number, kept, review, budget,
                                                              pins.pass_seconds(bool((self.setup.recipient or {}).get("free")), left), left, carried, term)
            except runner_mod.InfraError as error:           # no Docker, or a sandbox that cannot be set up, in this pass: the earlier passes still count
                if self.cancel_requested:
                    self.end()
                self._decided(run, stage, outcomes, kept, error.reason, note_spent)
                self._store(params, run, records)
                config_log_refused(error.reason, True, run=run)
                raise self._stop(error.reason, calls, failures)
            note_spent = round(note_spent + result.charged, 8)
            self.spent = round(self.spent + result.charged, 8)
            t = self.tallies.setdefault(run, {"passes": 0, "cost": 0.0})
            t["passes"] += 1
            t["cost"] += result.charged
            carried = result.carry if record.outcome == "no_output" else []     # an incomplete review's answer remarks reach the next review
            records.append(record)
            calls.append(call)
            results.append(result)
            outcomes.append(record.outcome)
            stats[f"pass{number}"] = model_mod.pass_stat([call])
            if record.outcome == "no_output":
                failures.append({"stage": f"pass{number}", "attempt": number, "reason": record.reason})
            if result.reason == "quota_exhausted":
                self._decided(run, stage, outcomes, kept, "quota_exhausted", note_spent)
                self._store(params, run, records)
                if result.allowance:                         # the provider's exhausted allowance, latched by the broker (amendment (j), j3)
                    error = model_mod.QuotaExhausted(number, "allowance", call, 429, cause=result.allowance_cause)
                else:
                    error = model_mod.QuotaExhausted(number, "402" if result.last_status == 402 else "insufficient_quota", call,
                                                     result.last_status or 402)
                error.calls, error.failures = calls, failures
                raise error
            if record.outcome == "described":
                kept = passed
            if result.reason == "harness_upstream_silent":   # SPEC-327 B0: no further pass; an earlier kept pass is published, else the note is unavailable
                stop = "upstream_silent"
                break
            if result.reason == "harness_input_limit":       # a review file past its bound ends the note's passes: the same kept answer would fail again
                break
            if result.reason in ("harness_broker_unavailable", "harness_cancelled"):   # the worker's place is gone: no further pass or note run
                self._decided(run, stage, outcomes, kept, result.reason, note_spent)
                if self.cancel_requested:                   # the pass is logged ended; the process ends with no further write
                    self.end()
                self._store(params, run, records)
                config_log_refused(result.reason, True, run=run)
                raise self._stop(result.reason, calls, failures)
            if result.reason == "harness_key_refused":      # m1.3: the key is the command's: nothing is published (an earlier kept pass too), no further note run
                self._decided(run, stage, outcomes, None, result.reason, note_spent)
                if self.cancel_requested:
                    self.end()
                self._store(params, run, records)
                config_log_refused(result.reason, True, run=run, error_class="KeyRefused")
                raise self._stop(result.reason, calls, failures)
            if self.cancel_requested:                       # the pass has ended and is cleaned up: no further note run, no further write
                self.end()
        self._store(params, run, records)
        published = kept.number if kept is not None else 0
        decided = self._reason(stop, outcomes, kept)
        if kept is None and records and all(r.reason == runner_mod.NO_PROGRESS for r in records):
            decided = runner_mod.NO_PROGRESS                 # SPEC-104 C4 (AC-9): every pass of the note ended so
        self._decided(run, stage, outcomes, kept, decided, note_spent)
        if kept is not None:
            return PassesResult(kept.items, kept.block, calls, failures, stats, "", published, decided, kept.info, len(outcomes), note_spent)
        return self._none_kept(results, calls, failures, stats, outcomes, len(outcomes), note_spent, [r.reason for r in records])

    # ---- the command's own start (SPEC-096 amendment (m), m2): labels, the sweep of what an earlier process left, the server's pipe
    def _begin_command(self, params) -> None:
        """At the first `run_passes` of a command (after the runtime check, which a checking run does not make): the labels of the command's
        containers and volumes, the sweep, and the watch of the server's pipe. A checking run does none of it. A store with no path (none in a
        command's run) gets no labels and no sweep: there is no instance to name."""
        if self.checking:
            return
        if self.instance is None:
            folder = getattr(getattr(params, "store", None), "path", None)
            if folder is not None:
                self.instance = hashlib.sha256(str(Path(folder).resolve().parent).encode()).hexdigest()[:16]
                self.start = self.start or process_start()
        if not self._swept:
            self._swept = True
            if self.instance is not None:
                counts = (self.sweeper or runner_mod.sweep_leftovers)(self.instance, self.start)
                log.event(8, "harness", "HARNESS_LEFTOVERS_SWEPT", run=getattr(params, "run_id", "-"), containers=counts["containers"],
                          volumes=counts["volumes"], failed=counts["failed"], reason=counts["reason"])
        if os.environ.get(HOST_PIPE_ENV) == "1" and not self._watching:
            self._watching = True
            self.watch_host(getattr(params, "run_id", "-"), 0)

    def watch_host(self, run_id, descriptor) -> threading.Thread:
        """m2.6: a thread reads the descriptor to its end. The end means the server that started this process is gone: it logs `HARNESS_HOST_GONE`
        and sends its own process SIGTERM, so that the handler does what the server's stop does (the pass in hand is cancelled, its containers and
        volumes removed, and the process ends by SIGTERM)."""
        def read():
            try:
                while os.read(descriptor, 4096):
                    pass
            except (OSError, ValueError):
                pass
            log.event(8, "harness", "HARNESS_HOST_GONE", run=run_id)
            (self.kill or os.kill)(os.getpid(), signal.SIGTERM)

        thread = threading.Thread(target=read, name="host-watch", daemon=True)
        thread.start()
        return thread

    @staticmethod
    def _decided(run, stage, outcomes, kept, reason, cost) -> None:
        log.event(8, "harness", "HARNESS_PASSES_DECIDED", run=run, stage=stage, passes=len(outcomes), published=kept.number if kept else 0,
                  items=len(kept.previous["items"]) if kept else 0, reason=reason, cost=f"{cost:.8f}")

    @staticmethod
    def _reason(stop, outcomes, kept) -> str:
        """Why the note's passes ended (part 6, `HARNESS_PASSES_DECIDED`)."""
        if kept is None:
            return "none_kept"
        if stop is not None:
            return stop
        if outcomes[-1] == "unchanged":
            return "unchanged"
        if outcomes[-1] == "no_output":
            return "last_pass_empty"
        return "three_passes" if len(outcomes) >= pins.PASSES else "last_pass_empty"

    def _none_kept(self, results, calls, failures, stats, outcomes, count, cost, ended=None) -> PassesResult:
        if results and all(r.reason in UPSTREAM for r in results):
            last = results[-1]
            if last.last_status == 403:
                error = model_mod.ProviderRefused(count, calls[-1], 403)
            else:
                error = model_mod.ModelUnavailable("model_unavailable")
            error.calls, error.failures = calls, failures
            raise error
        # The reasons the passes ended with, as their `HARNESS_PASS_ENDED` lines say: a stopped draft whose collected export then failed the
        # host's check has `result.reason` None and its stop's reason in `bound_reason`, which the pass's record carries (SPEC-096 (k), k2).
        reasons = ended if ended is not None else [r.reason for r in results]
        reason = next((name for name in ("harness_request_limit", "harness_repeat", runner_mod.NO_PROGRESS, "harness_reply_cut")
                       if reasons and all(r == name for r in reasons)), "harness_failed")
        return PassesResult(None, None, calls, failures, stats, reason, 0, "none_kept", [], count, cost)

    # ---- one pass
    def _one_pass(self, params, run, task: PassTask, number: int, kept: KeptPass | None, review: bool, budget: float, seconds: float,
                  seconds_left: float, carried=(), term="note_cap"):
        stage, base = task.stage, task.base
        files, read_bytes, refused = dict(base.files), len(base.files[inputs.SOURCE_FILE]) + len(base.files[inputs.HEADER_FILE]), None
        if review:                                                     # every review is a whole review of the latest kept answer
            try:
                files = inputs.review_files(base, kept.previous, passes_mod.remarks_file([*kept.remarks, *carried]))
                read_bytes += sum(len(files[n]) for n in (inputs.PREVIOUS_FILE, inputs.REMARKS_FILE))
            except inputs.InputLimit:
                refused = "harness_input_limit"
        answer_items = len(kept.previous["items"]) if review else 0
        kind = "review" if review else "draft"
        head = dict(run=run, stage=stage)
        note_left = round(pins.NOTE_USD - self.tallies.get(run, {"cost": 0.0})["cost"], 8)
        log.event(8, "harness", "HARNESS_PASS_STARTED", **head, **{"pass": number}, mode=kind, note_left_usd=f"{note_left:.8f}",
                  command_left_usd=f"{round(self.cap - self.spent, 8):.8f}", budget_usd=f"{budget:.8f}", share_usd=f"{pins.PASS_USD:.8f}", seconds_left=int(seconds_left),
                  source_chars=base.source_chars, source_bytes=base.source_bytes, read_bytes=read_bytes, runs=base.runs,
                  header_rows=base.header_rows, header_cut=base.header_cut, header_from=base.header_from, candidates=base.candidates,
                  known_rows=base.known_rows, known_cut=base.known_cut, files=inputs.listing(files),
                  prompt_sha256=passes_mod.passes_digest(self.sampling)[:16], answer_items=answer_items,
                  temperature=self.sampling.temperature, top_p=_dash(self.sampling.top_p),      # SPEC-104 C7.7: the settings, once per pass
                  thinking_budget=_dash(self.sampling.thinking_budget), max_output=self.sampling.max_output)
        prompt = passes_mod.render(review=review, backfill=task.review_backfill, chars=base.source_chars, runs=base.run_starts,
                                   known_rows=base.known_rows, known_cut=base.known_cut, header_cut=base.header_cut,
                                   previous_items=answer_items)
        if refused is None and self.bundle_dir is not None:
            self._write_bundle(run, stage, number, files)
        if refused is not None:
            result = runner_mod.Result(outcome="failed", reason=refused)
        else:
            result = self._execute(run, stage, number, files, prompt, budget, seconds, keep_parts=not review,
                                   source_chars=base.source_chars)       # an `InfraError` goes to `run_passes`
        money = "pass_usd" if result.stop == "share" else term       # Amendment (h), h3: named by the broker's stop reason
        result.bound = {"time": "time", "money": money, "budget_waits": "budget_waits", "repeat": "repeat", "reply_cut": "reply_cut",
                                                    "no_progress": "no_progress"}.get(result.stop_kind, "-")   # Amendment (g), g3
        checked = self._check(run, stage, number, task, kept, review, result)
        if result.bound != "-":
            result.kept_parts = max(0, result.parts_read - result.parts_dropped)
        record, passed, changed = checked
        self._log_end(run, stage, number, result, record, changed)
        request = prompt + "\n" + json.dumps(inputs.listing(files), separators=(",", ":"))
        call = self._call_record(number, request, result, record)
        return result, record, call, passed

    def _check(self, run, stage, number, task: PassTask, kept, review, result):
        """The host's check of part 5 on the exported answer: `(AttemptRecord, KeptPass | None, changed)`."""
        kind = "review" if review else "draft"
        state = dict(outcome="no_output", reason=result.reason, found=0, missing=0)

        def record(findings):
            return AttemptRecord(stage, number, kind, state["outcome"], state["reason"], findings, state["found"], state["missing"],
                                 len(result.requests), result.delegations, result.tool_calls, result.tokens_in, result.tokens_out,
                                 result.charged, result.providers, result.seconds)
        if result.outcome != "answered":
            return record(0), None, "-"
        texts = self._texts(result)
        result.parts_read = len(texts)
        try:
            items, flag, remarks, stats = passes_mod.parse_parts(texts, single=result.answer is not None, review=review)
        except passes_mod.AnswerBad as bad:                        # H1, H2: no output
            state["reason"] = result.bound_reason or bad.reason     # Amendment (g): a stopped draft that keeps nothing ends with its stop's reason
            result.parts_dropped = len(texts) if bad.reason == "part_invalid" else 0
            return record(0), None, "-"
        result.parts_read, result.parts_dropped = stats["parts"], stats["parts_dropped"]
        if result.cut or result.bound_reason:                      # the worker failed after a reply reached the cap, or (Amendment (g)) time or
            remarks.append(passes_mod.Remark("answer", None, "answer_cut", False, "", -1))   # money stopped the draft: what was exported is incomplete
        changed = "-" if not review else ("absent" if flag is None else ("yes" if flag else "no"))
        if review and (result.cut or result.parts_dropped):        # a review replaces the answer whole: an incomplete one is never kept (Amendment (b))
            state["reason"] = "answer_cut" if result.cut else "part_invalid"
            held = [r for r in remarks if r.reason in ("answer_cut", "part_invalid")]
            self._log_remarks(run, stage, number, task, held)
            result.carry = [passes_mod.Remark("earlier_review", None, r.reason, False, r.as_written, -1) for r in held]    # about the lost review, not PREVIOUS.json
            return record(len(held)), None, changed
        deletes = stats["deletes"]
        if review and (not items and not deletes):                       # A4: an empty change set is `unchanged`; `changed` does not decide
            state.update(outcome="unchanged", reason=None)               # empty change set is `unchanged` whatever `changed` says)
            self._log_checked(run, stage, number, dict(proposed=len(items) + len(deletes), kept=len(kept.previous["items"]), dropped=0, quotes=0,
                                                       quotes_found=0, match_unknown=0, known_named=0, **_by_kind(kept.previous["items"])),
                              changed)
            return record(0), None, changed
        merged = None
        try:
            if review and flag is False:                           # A4: the change set is applied whatever `changed` says; the disagreement is logged
                log.event(8, "harness", "HARNESS_CHANGED_DISAGREES", run=run, stage=stage, **{"pass": number},
                          items=len(items), proposed=len(items) + len(deletes))
            if review:                                             # SPEC-326 A4: the change set is merged into PREVIOUS.json, then checked as one answer
                merged = passes_mod.merge_review(kept.previous["items"], items, deletes)
                remarks = [*remarks, *merged.remarks]
                items = merged.items
            prior = list(remarks)
            passed, remarks, counts = self._checked(task, number, items, remarks)
            restored = 0
            if merged is not None:
                passed, remarks, restored, counts = self._restore_refused(task, number, merged, passed, remarks, counts, prior)
        except draft_mod.AnswerRejected as rejected:               # H9: a case H2 to H8 did not foresee; the remarks already made are kept
            state["reason"] = result.bound_reason or "check_failed"
            held = getattr(rejected, "remarks", remarks)
            log.event(8, "harness", "HARNESS_PASS_CHECKED", run=run, stage=stage, **{"pass": number}, proposed=len(items), kept=0,
                      refused=rejected.reason, changed=changed)
            self._log_remarks(run, stage, number, task, held)
            return record(len(held)), None, changed
        state.update(outcome="described", reason=None, found=counts["quotes_found"], missing=counts["quotes"] - counts["quotes_found"])
        nothing_kept = review and kept.previous["items"] and not passed.previous["items"]
        # SPEC-104 C10.1: a stopped pass's part holds a live object or link, else it describes nothing and is not kept
        # (A4: for a review, the part is the change set's own surviving items, not the carried ones)
        no_items = bool(result.bound_reason) and not nothing_kept and not any(
            i.get("kind") in ("object", "link") for i in passed.previous["items"] if merged is None or i.get("id") in merged.written)
        shown = dict(proposed=len(items), dropped=len(items) - len(passed.previous["items"]))
        if merged is not None:                                     # A4: the classes of PREVIOUS.json's items, and the merge's own counts
            shown = dict(proposed=merged.proposed, carried=merged.carried, replaced=len(merged.replaced), deleted=len(merged.deleted),
                         kept_refused=merged.kept_refused, kind_mismatch=merged.kind_mismatch, added=merged.added, delete_unknown=merged.delete_unknown, merged=len(items),
                         restored=restored, dropped=len(items) - len(passed.previous["items"]) + restored)
            for kind, reason in merged.deleted:
                log.event(5, "harness", "HARNESS_ITEM_DELETED", run=run, stage=stage, **{"pass": number},
                          kind=kind if kind in task.kinds else "-", reason=reason)
            if self.bundle_dir is not None:                        # the merged answer, beside the pass's inputs
                folder = Path(self.bundle_dir) / run / stage / str(number)
                folder.mkdir(parents=True, exist_ok=True)
                (folder / "merged.json").write_text(json.dumps({"items": passed.previous["items"]}, ensure_ascii=False), encoding="utf-8")
        self._log_checked(run, stage, number, dict(kept=len(passed.previous["items"]), **shown, **counts,
                                                   **_by_kind(passed.previous["items"]), **(dict(refused="no_items") if no_items else {})),
                          changed)
        self._log_remarks(run, stage, number, task, remarks)
        if nothing_kept:
            state.update(outcome="no_output", reason="nothing_kept")   # a review that keeps no item while the previous answer had some does not replace (Amendment (a))
            return record(len(remarks)), None, changed
        if no_items:                                               # Amendment (g), SPEC-104 C10.1: a stopped pass with no object or link keeps nothing
            state.update(outcome="no_output", reason=result.bound_reason)
            return record(len(remarks)), None, changed
        return record(len(remarks)), passed, changed

    def _restore_refused(self, task, number, merged, passed, remarks, counts, prior):
        """SPEC-326 A4: a replacement the checks dropped never costs the item it was meant to correct. The PREVIOUS version goes back (with the
        check's own `kept=0` remark kept, and `replacement_refused` with `kept=1` added) when every reference of it still resolves in the kept
        answer; otherwise the item leaves with its reason from the second check (`unknown_reference`). The checks run once more over the answer
        with the earlier versions back, and what they say replaces the first check's: the remarks of the items that depend on a restored Task, and
        the `found`/`missing` counts, come from the answer that is kept. `prior` is the remarks made before the first check.
        Returns `(KeptPass, remarks, restored, counts)`."""
        survivors = {i["id"] for i in passed.previous["items"]}
        refused = [ident for ident in merged.replaced if ident not in survivors]
        if not refused:
            return passed, remarks, 0, counts
        back = [merged.replaced[item["id"]] if item.get("id") in refused else item for item in merged.items if isinstance(item, dict)]
        again, again_remarks, again_counts = self._checked(task, number, back, list(prior))
        kept_now = {i["id"] for i in again.previous["items"]}
        put_back = [ident for ident in refused if ident in kept_now]
        final = list(again_remarks)
        for ident in put_back:
            earlier = merged.replaced[ident]
            final += [r for r in remarks if r.item == ident and not r.kept]       # why the check dropped the replacement
            final.append(passes_mod.Remark(ident, earlier.get("kind"), "replacement_refused", True, passes_mod._written(earlier),
                                           next((n for n, i in enumerate(again.previous["items"]) if i["id"] == ident), -1)))
        again.remarks = final
        return again, final, len(put_back), again_counts

    @staticmethod
    def _log_remarks(run, stage, number, task, remarks) -> None:
        for remark in remarks:
            known = remark.kind if remark.kind in task.kinds else "-"          # what the agent wrote as a kind never reaches the log
            log.event(5, "harness", "HARNESS_ITEM_REMARK", run=run, stage=stage, **{"pass": number},
                      item="answer" if remark.position < 0 else f"items[{remark.position}]", kind=known, reason=remark.reason,
                      kept=int(remark.kept))

    @staticmethod
    def _texts(result) -> list:
        if result.answer is not None:
            return [result.answer.decode("utf-8", "replace")]
        return [part.decode("utf-8", "replace") for part in result.parts or []]

    def _checked(self, task: PassTask, number, items, remarks):
        """H3 to H10 over the items of one answer: `(KeptPass, remarks, counts)`."""
        screened = passes_mod.screen(items, kinds=task.kinds, view=task.view, labels=task.label_map.labels, has_meeting=task.has_meeting,
                                     one_answer=task.stage == "backfill")
        remarks = [*remarks, *screened.remarks]
        survivors = screened.survivors
        have = task.labels_of(task.block)
        extra = {label: task.label_map.labels[label] for label in passes_mod.named_labels(survivors)
                 if label in task.label_map.labels and label not in have}
        block = task.with_labels(task.block, extra)                      # this pass's own copy, from its own answer (part 4)
        try:
            validated = task.validate(survivors, block)                  # may raise AnswerRejected: the pass is `check_failed`
        except draft_mod.AnswerRejected as rejected:
            rejected.remarks = remarks                                   # H3 to H8's remarks are logged and counted all the same
            raise
        original = {s["id"]: s for s in survivors}                       # an item H9 drops leaves its label in the block (part 4)
        place = dict(screened.positions)
        for item in validated.items:
            if item.get("dropped"):
                allowed = item.pop("dropped_allowed", None)          # SPEC-069 amendment 37: an unknown_type row names the field and its values
                remarks.append(passes_mod.Remark(item["id"], item["kind"], item["dropped"], False,
                                                 passes_mod._written(original.get(item["id"], item)), place.get(item["id"], -1),
                                                 "type" if allowed is not None else None, tuple(allowed or ())))
        for item in validated.items:                  # SPEC-069 amendment 38: a `given` code dropped is named to the review pass
            if item.get("given_invalid") and not item.get("dropped"):
                remarks.append(passes_mod.Remark(item["id"], item["kind"], "given_invalid", True,
                                                 passes_mod._written(original.get(item["id"], item)), place.get(item["id"], -1), "given", ()))
        found = missing = 0
        gone = {i["id"] for i in validated.items if i.get("dropped")}
        ranges = {}
        for item in validated.items:
            if item.get("dropped") or "quote" not in item:
                continue
            at = quotes.find(task.read.eligible, task.read.fragments, item["quote"])
            if at.found:
                found += 1
                if at.byte_range:
                    ranges[draft_mod.ikey(item)] = at.byte_range
            else:
                missing += 1
                gone.add(item["id"])
                remarks.append(passes_mod.Remark(item["id"], item["kind"], "quote_not_found", False,
                                                 passes_mod._written(original.get(item["id"], item)), place.get(item["id"], -1)))
        if task.stage == "extract" and task.index is not None:       # SPEC-103 part A3: the task check; what fails leaves with a remark
            checked = taskcheck.check(validated.items, ranges=ranges, registry=task.view.registry, labels=task.label_map.labels,
                                      index=task.index, eligible=task.read.eligible,
                                      mentions=task.read.seeds.mentions(task.view.resolve_object_type))
            for item in taskcheck.apply(validated.items, checked):
                if item["id"] in gone:                  # its quote was not found: it has its REMARKS row already
                    continue
                gone.add(item["id"])
                remarks.append(passes_mod.Remark(item["id"], item["kind"], item["dropped"], False,
                                                 passes_mod._written(original.get(item["id"], item)), place.get(item["id"], -1)))
            for item in validated.items:                    # kept, and the review pass is asked for its doer
                if item.get("doer_not_named"):
                    remarks.append(passes_mod.Remark(item["id"], item["kind"], taskcheck.WITHOUT_DOER, True,
                                                     passes_mod._written(original.get(item["id"], item)), place.get(item["id"], -1)))
        previous = {"items": [s for s in survivors if s["id"] not in gone]}
        counts = dict(quotes=found + missing, quotes_found=found, match_unknown=screened.match_unknown, known_named=len(extra))
        return KeptPass(number, validated.items, block, previous, remarks, validated.info), remarks, counts

    # ---- running a pass
    def _execute(self, run, stage, number, files, prompt, budget, seconds, keep_parts=False, source_chars=None) -> runner_mod.Result:
        status = fault.harness_status()
        if status is not None:                                    # the test settings: the broker's outcome is read, no worker starts
            return runner_mod.Result(outcome="failed", reason="quota_exhausted" if status == 402 else "harness_upstream",
                                     last_status=status, quota=status == 402)
        if self.checking:
            given = self.answers.get(number)
            if self.answer_dir is not None:
                try:
                    given = [(Path(self.answer_dir) / f"{self.content_hex}.backfill.{number}.json").read_text(encoding="utf-8")]
                except (OSError, UnicodeDecodeError):
                    given = None
            if not given:
                return runner_mod.Result(outcome="failed", reason="no_answer")
            parts = [text.encode("utf-8") for text in given]
            if len(parts) == 1:
                return runner_mod.Result(outcome="answered", answer=parts[0])
            return runner_mod.Result(outcome="answered", parts=parts)

        def emit(event, **fields):
            self._emit(run, stage, number, event, **fields)
        spec = runner_mod.Spec(files=files, prompt=prompt, key=self.setup.key.value(), emit=emit, seconds=seconds, limit=budget,
                               share=pins.PASS_USD, requests=pins.PASS_REQUESTS, keep_parts=keep_parts,
                               recipient=self.setup.recipient, session=str(uuid.uuid4()), sampling=self.sampling,
                               instance=self.instance, start=self.start,
                               idle_bound=None if source_chars is None else runner_mod.idle_bound_for(source_chars))   # SPEC-104 C3: from SOURCE.md's size
        return self.attempt(spec)

    def _write_bundle(self, run, stage, number, files) -> None:
        folder = Path(self.bundle_dir) / run / stage / str(number)
        for name, content in files.items():
            target = folder / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)

    def _emit(self, run, stage, number, event, **f):
        head = dict(run=run, stage=stage, **{"pass": number})
        if event == "provider_gap":
            log.event(9, "harness", "GRAPH_PROVIDER_GAP", **head, reason=f["reason"])
            return
        if event in ("provider_requested", "provider_dispatched", "provider_finished", "provider_closed"):
            log.event(7, "harness", event.upper(), **head, provider_stage="graph_harness", **f)
            return
        if f.get("tool") and f["tool"] not in broker.TOOL_NAMES:
            f["tool"] = "other"
        if f.get("finish") and f["finish"] not in broker.STOP_REASONS:
            f["finish"] = "other"
        if "request_id" in f:
            head["request_id"] = f["request_id"]
        if event == "model_request":
            if "reserved" in f:
                head["reserved_usd"] = f"{f['reserved']:.8f}"
            log.event(7, "harness", "HARNESS_MODEL_REQUEST", **head, request=f.get("n"), repeats=_dash(f.get("repeats")), period=_dash(f.get("period")),
                      write_repeats_seen=_dash(f.get("write_repeats_seen")), bytes=f.get("bytes"),
                      tool=_dash(f.get("tool")), calls=_dash(f.get("calls")), sig=_dash(f.get("sig")), idle=_dash(f.get("idle")),
                      temperature=f.get("temperature"), thinking=f.get("thinking"), top_p=_dash(f.get("top_p")),
                      thinking_budget=_dash(f.get("thinking_budget")), max_output=_dash(f.get("max_output")), asked=_dash(f.get("asked")),
                      retry_of=_dash(f.get("retry_of")))      # SPEC-104 C12.5
        elif event == "model_outcome":
            log.event(7, "harness", "HARNESS_MODEL_OUTCOME", **head, request=f.get("n"), status=f.get("status"),
                      provider=f.get("provider") or "-", tokens_in=f.get("tokens_in"), tokens_out=f.get("tokens_out"),
                      cost="-" if f.get("cost") is None else f"{f['cost']:.8f}",
                      allowance="-" if f.get("allowance") is None else f"{f['allowance']:.8f}", charged=f"{f.get('charged', 0.0):.8f}",
                      finish=_dash(f.get("finish")), text_blocks=_dash(f.get("text_blocks")), thinking_blocks=_dash(f.get("thinking_blocks")),
                      tool_blocks=_dash(f.get("tool_blocks")), tool=_dash(f.get("tool")), reasoning_tokens=_dash(f.get("reasoning_tokens")),
                      withheld=_dash(f.get("withheld")), delivered=_dash(f.get("delivered")), held_seconds=_one_decimal(f.get("held_seconds")))      # SPEC-104 C12.5
        elif event == "cap" and f.get("reason") == "repeat":      # Amendment (k), k3: in place of HARNESS_CAP_REACHED; the runner has checked the fields
            log.event(8, "harness", "HARNESS_REPEAT_STOPPED", **head, kind=_dash(f.get("rule")), repeats=_dash(f.get("repeats")), period=_dash(f.get("period")), tool=_dash(f.get("tool")),
                      calls=_dash(f.get("calls")))
        elif event == "idle_settlement":
            log.event(8, "harness", "HARNESS_IDLE_SETTLEMENT", **head, pending=f["pending"], settled=f["settled"],
                      unresolved=f["unresolved"], elapsed_ms=f["elapsed_ms"], outcome=f["exit"])
        elif event == "no_progress":                                # SPEC-104 C4: the runner's own stop, no broker row
            log.event(8, "harness", "HARNESS_NO_PROGRESS_STOPPED", **head, requests=f.get("requests"), idle=f.get("idle"), idle_bound=f.get("idle_bound"),
                      answer_states=f.get("answer_states"), checks=f.get("checks"), checks_failed=f.get("checks_failed"))
        elif event == "cap":
            log.event(8, "harness", "HARNESS_CAP_REACHED", **head, reason=f.get("reason"))
        elif event == "refused":
            permanent = f.get("permanent")
            log.event(7, "harness", "HARNESS_BROKER_REFUSED", **head, reason=f.get("reason"), status=f.get("status"),
                      permanent="-" if permanent is None else ("true" if permanent else "false"), cause=f["cause"] if f.get("cause") in broker.CAUSES else "-")

    @staticmethod
    def _log_checked(run, stage, number, fields: dict, changed) -> None:
        log.event(8, "harness", "HARNESS_PASS_CHECKED", run=run, stage=stage, **{"pass": number}, **fields, changed=changed)

    def _log_end(self, run, stage, number, result, record, changed) -> None:
        head = dict(run=run, stage=stage, **{"pass": number})
        log.event(5, "harness", "HARNESS_PROGRESS", **head, steps=result.steps, tool_calls=_tool_counts(result.tool_calls),
                  child_tool_calls=_tool_counts(result.child_tool_calls), child_tools="named" if result.child_tools_named else "lead_only",
                  child_starts=result.child_starts, child_ends=result.child_ends)
        final = result.final_kind if result.final_kind in ("none", "completed", "failed", "max_output", "max-tokens", "cancelled", "error") else "other"
        log.event(8, "harness", "HARNESS_PASS_ENDED", **head, outcome=record.outcome, reason=record.reason or "-", changed=changed,
                  requests=len(result.requests), delegations=result.delegations, largest_request_bytes=result.largest_request, budget_waits=result.budget_waits,
                  seconds=result.seconds, cost=f"{result.charged:.8f}", uncertain=int(result.rows_lost), cut=int(result.cut),
                  parts=result.parts_read, parts_dropped=result.parts_dropped, tokens_out_max=result.tokens_out_max,
                  exit_status="-" if result.exit_status is None else result.exit_status, exit_stage=result.exit_stage, final_kind=final, stderr_cause=result.stderr_cause,
                  bound=result.bound, kept_parts=result.kept_parts, collect=result.collect, ceiling_usd=f"{result.ceiling_usd:.8f}",
                  repeat_max=_dash(result.repeat_max), repeat_period=_dash(result.repeat_period),   # Amendment (g), g3
                  write_repeat_max=_dash(result.write_repeat_max),   # SPEC-104 C9.5
                  idle_max=_dash(result.idle_max), idle_bound=_dash(result.idle_bound), answer_states=_dash(result.answer_states),   # SPEC-104 C4
                  checks=_dash(result.checks), checks_failed=_dash(result.checks_failed),
                  replies_cut=result.replies_cut, retried=result.retried, undelivered=result.undelivered)     # SPEC-104 C12.5

    @staticmethod
    def _call_record(number, request, result, record) -> model_mod.CallRecord:
        answer = None
        if result.answer is not None:
            answer = result.answer.decode("utf-8", "replace")
        elif result.parts:
            answer = "\n".join(p.decode("utf-8", "replace") for p in result.parts)
        injected = not result.requests and result.outcome == "answered"
        return model_mod.CallRecord(number, hashlib.sha256(request.encode()).hexdigest(), request, answer, answer or "",
                                    200 if result.outcome == "answered" else None, result.tokens_in, result.tokens_out, 0,
                                    None if injected or not result.requests else result.charged, result.seconds,
                                    record.reason if record.outcome == "no_output" else None, injected, f"pass{number}")

    def _stop(self, reason, calls, failures) -> HarnessStop:
        error = HarnessStop(reason)
        error.calls, error.failures = calls, failures
        return error

    def _store(self, params, run, records) -> None:
        with params.store.tx():
            for r in records:
                persist.put_harness_attempt(params.store, run, r)


def _by_kind(kept: list) -> dict:
    """The kept items by kind, as `HARNESS_PASS_CHECKED` counts them."""
    kinds = [i.get("kind") for i in kept]
    return dict(objects=kinds.count("object"), links=kinds.count("link"), values=kinds.count("value"), dates=kinds.count("date"),
                proposals=kinds.count("type_proposal"))


def _end_by(number) -> None:
    """The process ends as the signal ends it without a handler: by the signal, with the default action (SPEC-104 C8)."""
    signal.signal(number, signal.SIG_DFL)
    os.kill(os.getpid(), number)


def _end_as_sigterm() -> None:
    """The process ends as a SIGTERM ends it today: by the signal, with the default action."""
    _end_by(signal.SIGTERM)


def end_at_once(number, frame=None) -> None:
    """The handler of a command with no route yet (`types apply` before its backfill): the process ends at once by the signal it got."""
    _end_by(number)


def config_log_refused(reason: str, infrastructure: bool, run: str | None = None, error_class: str = "HarnessInfrastructure") -> None:
    if infrastructure:
        log.event(10, "harness", "HARNESS_REFUSED", run=run, reason=reason, error_class=error_class)
    else:
        log.event(9, "harness", "HARNESS_REFUSED", run=run, reason=reason)
