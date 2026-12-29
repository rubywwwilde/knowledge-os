// One process command visits each content once. A skip can appear in two events
// carrying the same note run ID. Only the command can say how many notes it visited.
import type { Outcome, ReadLine } from "./GraphRun.ts"
import type { TraceFields } from "./PipelineProcess.ts"

export const countNames = {
  notes: "notes", done: "done", unchanged: "unchanged", skipped: "skipped", not_done: "notDone", claims_refused: "claimsRefused",
  not_started: "notStarted", objects_created: "objectsCreated", aliases_added: "aliasesAdded",
  claims: "claims", refused: "refused", assertions_written: "assertionsWritten", assertions_known: "assertionsKnown",
  withdrawn: "withdrawn", proposals_suppressed: "proposalsSuppressed", proposals_existing_type: "proposalsExistingType"
} as const

const skipCodes = new Set([
  "version_changed", "not_final", "not_enriched", "no_note", "not_watched", "reader_not_supported", "source_content_mismatch",
  "transcripts_not_allowed",
  "attempts_exhausted"   // SPEC-324, Amendment 1, C2: a scheduled run leaves a note with three failures of its own
])
const stops = new Set([
  "harness_runtime_unavailable", "harness_image_missing", "harness_sandbox_setup", "harness_broker_unavailable", "harness_budget", "harness_key_refused",
  "scheduled_local_required", "quota_exhausted", "allowance_exhausted", "provider_refused",
  "model_endpoint_unavailable"   // SPEC-324, Amendment 1, C2: the model's endpoint did not answer before a note
])
const failures = new Set([
  ...stops, "version_changed", "identity_unavailable", "model_not_configured", "model_unavailable", "model_unreachable", "egress_not_allowed", "job_without_egress", "off",
  "key_missing", "key_by_variable", "note_too_long", "schema_failed", "stopped", "answer_cut", "part_invalid", "none_kept",
  "check_failed", "harness_failed", "harness_cancelled", "harness_material_refused", "harness_request_limit",
  "harness_input_limit", "harness_route_refused", "harness_repeat", "harness_timeout", "harness_worker_exit",
  "harness_no_progress", "harness_reply_cut"   // SPEC-104: the module names them when every pass of the note ended so
])
const unchanged = (reason: unknown) => reason === "unchanged" || reason === "epoch_updated"

// Never promote a free-form reason into a status key or a trace field.
export function noteEvent(block: string, fields: TraceFields): TraceFields {
  if (block === "NOTE_RUN_FINISHED" && fields.result === "not_done") {
    return typeof fields.reason === "string" && failures.has(fields.reason) ? fields : { ...fields, reason: "unknown" }
  }
  if (block !== "NOTE_RUN_SKIPPED" && !(block === "NOTE_RUN_FINISHED" && fields.result === "skipped")) return fields
  const reason = fields.reason
  if (block === "NOTE_RUN_SKIPPED" && unchanged(reason)) return fields
  return typeof reason === "string" && skipCodes.has(reason) ? fields : { ...fields, reason: "unknown" }
}

type Counts = Record<string, number>
const totals = ["notes", "done", "unchanged", "skipped", "notDone"]
const complete = (counts: Counts | undefined): counts is Counts =>
  counts !== undefined && totals.every((key) => counts[key] !== undefined)

function invalid(counts: Counts): boolean {
  for (const [key, value] of Object.entries(counts)) {
    if (value < 0 || !Number.isFinite(value) || (key !== "costUsd" && !Number.isSafeInteger(value))) return true
  }
  return complete(counts) && counts.notes !== counts.done! + counts.unchanged! + counts.skipped! + counts.notDone!
}

interface Observations {
  readonly done: number
  readonly notDone: number
  readonly unchanged: number
}

export class ProcessEvidence {
  private log: Counts | undefined
  private conflicting = false
  private stopped = false
  private incomplete = false
  private readonly reasons = new Map<string, string>()
  private unkeyedSkip = false

  observe(block: string, fields: TraceFields) {
    if (block === "RUN_FINISHED" && fields.command === "process") {
      if (this.log !== undefined) this.conflicting = true
      const log: Counts = {}
      for (const [key, name] of Object.entries(countNames)) {
        const value = fields[key]
        if (typeof value === "number") log[name] = value
        else if (value !== undefined) this.conflicting = true
      }
      this.log = log
      this.stopped = fields.not_started !== undefined
      this.incomplete = fields.outcome !== undefined && fields.outcome !== "done"
      return
    }
    if ((block !== "NOTE_RUN_SKIPPED" || unchanged(fields.reason)) &&
        (block !== "NOTE_RUN_FINISHED" || fields.result !== "skipped")) return
    if (typeof fields.run !== "string") {
      this.unkeyedSkip = true
      return
    }
    const reason = typeof fields.reason === "string" && skipCodes.has(fields.reason) ? fields.reason : "unknown"
    const prior = this.reasons.get(fields.run)
    this.reasons.set(fields.run, prior === undefined || prior === reason ? reason : "unknown")
  }

  private breakdown(skipped: number): Counts {
    const result: Counts = {}
    if (this.reasons.size > skipped || this.unkeyedSkip) return { unknown: skipped }
    for (const code of this.reasons.values()) result[code] = (result[code] ?? 0) + 1
    const missing = skipped - this.reasons.size
    if (missing > 0) result.unknown = (result.unknown ?? 0) + missing
    return result
  }

  finish(line: ReadLine | undefined, observed: Observations, exit: Outcome) {
    const primary = line?.counts
    const log = this.log
    const disagree = primary !== undefined && log !== undefined &&
      Object.entries(log).some(([key, value]) => primary[key] !== undefined && primary[key] !== value)
    const conflict = this.conflicting || line?.conflicting === true || disagree || (primary !== undefined && invalid(primary)) || (log !== undefined && invalid(log))
    const countsFrom = complete(primary) ? "line" : complete(log) ? "log" : undefined
    const counts: Counts = countsFrom === "log" ? { ...log } : { ...primary }
    if (log?.notStarted !== undefined) counts.notStarted = log.notStarted
    if (log?.claimsRefused !== undefined) counts.claimsRefused = log.claimsRefused
    const stopped = line?.stopped === undefined
      ? this.stopped || counts.notStarted !== undefined ? "unknown" : undefined
      : stops.has(line.stopped) ? line.stopped : "unknown"
    const success = exit === "done" || exit === "done_with_refusals"
    const contradicted = conflict || (complete(counts) && (
      counts.done! < observed.done || counts.notDone! < observed.notDone || counts.unchanged! < observed.unchanged ||
      (counts.skipped === 0 && (this.reasons.size > 0 || this.unkeyedSkip))))
    if (contradicted || countsFrom === undefined) {
      // A prior stop or failure remains authoritative. Keep partial figures from
      // older stopped commands but do not treat them as evidence of completion.
      const reason = contradicted ? "totals_inconsistent" : "totals_unavailable"
      const partial = !success && !contradicted && primary?.notes !== undefined
      return {
        outcome: success ? "failed" as const : exit, reason: success ? reason : undefined, issue: reason,
        counts: partial ? counts : undefined, countsFrom: partial ? "line" as const : undefined,
        skippedReasons: undefined, stopped
      }
    }
    const skippedReasons = this.breakdown(counts.skipped!)
    const issue = skippedReasons.unknown === undefined ? undefined : "skip_details_unavailable"
    if (issue === undefined) counts.deferred = skippedReasons.not_final ?? 0
    // A file that has no note (`no_note`: unreadable, or not converted yet) is skipped in every run and waits for nothing a later run adds
    // (T-419): it is counted, and the card says how many, but it does not make the run incomplete. So is a file that is not in a watched
    // folder (`not_watched`): what was read from it stays, and no run takes it until the file is back.
    const waiting = counts.skipped! - (skippedReasons.no_note ?? 0) - (skippedReasons.not_watched ?? 0)
    const incomplete = waiting > 0 || counts.notDone! > 0 || stopped !== undefined || this.incomplete || line?.incomplete
    let outcome = exit
    if (success && incomplete) outcome = "not_done"
    else if (success && (counts.claimsRefused ?? 0) > 0) outcome = "done_with_refusals"
    return { outcome, reason: undefined, issue, counts, countsFrom, skippedReasons, stopped } as const
  }
}

/** What a scheduled run does to the schedule's count of failed runs (SPEC-324, Amendment 1, C2). */
export type ScheduleVerdict =
  | { readonly kind: "count"; readonly code: string }
  | { readonly kind: "reset" }
  | { readonly kind: "leave" }

export interface ScheduledRunFacts {
  /** The code of a process that failed with a reversible code, else undefined (as before the amendment). */
  readonly failedReversible: string | undefined
  readonly stopped: string | undefined
  readonly notes: number
  /** Notes with result `done`: an `unchanged` note is not finished. */
  readonly done: number
  readonly notDone: number
  readonly notDoneReasons: Readonly<Record<string, number>>
}

/**
 * A run that finished a note (result `done`) resets the count, whatever ended it. Otherwise it counts toward the bound when the
 * process failed with a reversible code, or when it started at least one note and left every note it started `model_unavailable`,
 * whether or not the endpoint was then down. A run stopped by the endpoint check before its first note, and any other run, leave it as it is.
 */
export function scheduleVerdict(facts: ScheduledRunFacts): ScheduleVerdict {
  // A run that finished at least one note made progress, whatever ended it (a cut at the time limit included): it resets the count.
  if (facts.done > 0) return { kind: "reset" }
  if (facts.failedReversible !== undefined) return { kind: "count", code: facts.failedReversible }
  if (facts.stopped === "model_endpoint_unavailable" && facts.notes === 0) return { kind: "leave" }
  const reasons = Object.keys(facts.notDoneReasons)
  if (facts.notDone > 0 && reasons.length === 1 && reasons[0] === "model_unavailable") return { kind: "count", code: "model_unavailable" }
  return { kind: "leave" }
}
