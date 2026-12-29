// The words the web app uses for the graph run (SPEC-069, amendment 32): what the server answers at `GET /graph/run` is codes and
// counts only, and this file turns them into the panel's sentences. A code the tables don't know is shown as the code itself, never
// dropped.
import { Schema } from "effect"
import { applyOutcomeWords, applyPhaseWords, applyResultLines } from "./inboxWords.ts"

const Counts = Schema.Record(Schema.String, Schema.Finite)

// The route and the Harness figures (SPEC-089, Amendment 1; SPEC-096 part 12). Optional: an answer of a server that has no check row says no route.
const Harness = Schema.Struct({
  notes: Schema.Finite,
  published: Schema.Finite,
  passes: Schema.Finite,
  drafts: Schema.Finite,
  described: Schema.Finite,
  unchanged: Schema.Finite,
  noOutput: Schema.Finite,
  costUsd: Schema.Finite,
  costFrom: Schema.String,
  refused: Counts
})

const Running = Schema.Struct({
  operationId: Schema.String,
  // The job in hand: the button's `process`, or the Inbox's `apply` (SPEC-101). Absent from a server that has no apply.
  job: Schema.optionalKey(Schema.String),
  trigger: Schema.optionalKey(Schema.Literals(["manual", "scheduled"])),
  route: Schema.optionalKey(Schema.String),
  startedAt: Schema.String,
  phase: Schema.String,
  notes: Schema.Struct({ done: Schema.Finite, unchanged: Schema.Finite, skipped: Schema.Finite, notDone: Schema.Finite }),
  ms: Schema.Finite
})

const Last = Schema.Struct({
  operationId: Schema.String,
  job: Schema.optionalKey(Schema.String),
  trigger: Schema.optionalKey(Schema.Literals(["manual", "scheduled"])),
  // An apply's way and, when it stopped early, why; its figures are in `counts` (SPEC-101, section 4).
  way: Schema.optionalKey(Schema.String),
  stopped: Schema.optionalKey(Schema.String),
  route: Schema.optionalKey(Schema.String),
  harness: Schema.optionalKey(Harness),
  startedAt: Schema.String,
  finishedAt: Schema.String,
  outcome: Schema.String,
  reason: Schema.optionalKey(Schema.String),
  exitCode: Schema.NullOr(Schema.Finite),
  counts: Schema.optionalKey(Counts),
  countsFrom: Schema.optionalKey(Schema.String),
  skippedReasons: Schema.optionalKey(Counts),
  notDoneReasons: Schema.optionalKey(Counts)
})

/** The body of `GET /graph/run`. */
export const GraphRunAnswer = Schema.Struct({
  available: Schema.Boolean,
  reason: Schema.optionalKey(Schema.String),
  route: Schema.optionalKey(Schema.String),
  spendCap: Schema.optionalKey(Schema.Finite),
  running: Schema.optionalKey(Running),
  last: Schema.optionalKey(Last)
})
export type GraphRunAnswer = typeof GraphRunAnswer.Type
export type LastRun = typeof Last.Type
export type RunningRun = typeof Running.Type

export function triggerLine(run: RunningRun | LastRun | undefined): string | undefined {
  if (run?.job !== "process" || run.trigger === undefined) return undefined
  const source = run.trigger === "scheduled" ? "scheduled" : "manual"
  return `${"phase" in run ? "Current" : "Last"} update: ${source}`
}
export type HarnessFigures = typeof Harness.Type

/** The body of `POST /graph/run`: `202` has the operation ID; `409` has the reason (and the run in hand's ID). */
export const StartedAnswer = Schema.Struct({ operationId: Schema.String })
export const RefusedAnswer = Schema.Struct({ reason: Schema.String, operationId: Schema.optionalKey(Schema.String) })

// The Harness route's reasons (SPEC-089, Amendment 1): the server's refusals of the button, and the module's reasons of a note run.
// Both tables below fall back to this one.
const harnessReasons: Readonly<Record<string, string>> = {
  harness_not_configured: "The Harness route is chosen for the graph, but its job isn't set up.",
  harness_key_by_variable: "The Harness job's key is set by a variable; it must be named in a file or the Keychain.",
  harness_key_missing: "The Harness job's key isn't there or can't be used now: Models says what to do.",
  harness_egress_none: "No rule lets notes go to the Harness job's model.",
  harness_profile_refused: "The Harness runs only on an instance of invented data.",
  spend_cap_invalid: "The Harness spend cap for one run is out of range.",
  harness_runtime_unavailable: "Docker isn't running or doesn't answer",
  harness_image_missing: "the Harness's container image isn't installed: install the pinned image, then run again",
  harness_budget: "the run's spend cap was reached",
  harness_route_refused: "the Harness job doesn't name the model and the providers the route allows",
  harness_material_refused: "the note's material can't go to the Harness",
  harness_sandbox_setup: "the Harness's sandbox couldn't be set up",
  harness_broker_unavailable: "the Harness's broker didn't start",
  harness_failed: "the Harness gave no answer",
  schema_failed: "the answers didn't fit the graph's schema",
  harness_cancelled: "the run was stopped during a pass",
  harness_key_refused: "the model provider did not accept the key",
  model_unavailable: "the model could not be reached",
  harness_request_limit: "the note is too large for one Harness reading",
  harness_repeat: "the agent repeated the same step, or the same few steps, over and over, so its reading was stopped before it wrote an answer that could be kept",
  harness_no_progress: "the agent wrote nothing new for many requests in a row, so its reading was stopped before it wrote an answer that could be kept",
  harness_reply_cut: "the model's replies were cut off at their limit more than once, so the reading was stopped before an answer that could be kept",
  harness_input_limit: "the note's files are too large for the Harness",
  note_too_long: "the note is too long for the graph to read",
  harness_staged_only: "the Harness route runs the staged passes only",
  check_failed: "the Harness's answer could not be checked",
  none_kept: "no pass gave an answer to keep",
  nothing_kept: "a review kept no item, so the earlier answer stands",
  answer_cut: "a reply was cut before the answer was finished",
  part_invalid: "a part of the answer could not be read"
}

// Why the button is not offered, and why a press was refused.
const unavailable: Readonly<Record<string, string>> = {
  module_missing: "The graph module isn't installed with this server.",
  graph_data_dir_not_absolute: "The graph folder's setting must be a full path.",
  pipeline_disabled: "Graph extraction is disabled for this pipeline configuration.",
  pipeline_not_ready: "The pipeline isn't ready yet, and the graph reads every note through it.",
  model_not_configured: "No model is set for the graph.",
  off: "The graph's model is switched off.",
  job_without_egress: "The graph's model has no rule that lets notes go to it.",
  key_by_variable: "The graph's key is set by a variable; it must be named in a file or the Keychain.",
  key_missing: "The graph's key isn't there or can't be used now: Models says what to do.",
  key_file_unsafe: "The key's file is not used: it must be an ordinary file, not a link, that belongs to you and that only you can read (chmod 600). Models names the file.",
  egress_none: "No rule lets notes go to the graph's model.",
  graph_not_set_up: "The graph isn't set up for this workspace. Set it up with the four commands of the install guide, \"First start\", step 2; the files already here stay as they are.",
  already_running: "A graph run is in progress.",
  host_shutdown: "The server is stopping.",
  update_in_progress: "The app is being updated. Try again in a few minutes."
}

// Why a finished run ended as it did, or a note was not done: the module's own reasons and the server's.
const ended: Readonly<Record<string, string>> = {
  scheduled_local_required: "the scheduled update could not verify a direct local model",
  model_endpoint_unavailable: "the model server did not answer",
  version_changed: "the file or note changed during extraction, so its result was withheld",
  identity_unavailable: "the file or note version could not be verified",
  totals_unavailable: "the graph did not report complete note counts",
  totals_inconsistent: "the graph reported conflicting note counts",
  owner_missing: "no owner is recorded for this graph yet",
  store_in_use: "another graph run is using the store",
  no_marker: "the graph's mark was not found here: it was renamed or moved to the trash, or this graph store belongs to other data; see the install guide, \"First start\", step 2",
  setup_incomplete: "an earlier write of the graph was cut off; run the command with --separate-user-types from the install guide's \"First start\", step 2, again: it finishes the write's check or says what to do; see also \"When a stage does not run\"",
  store_not_bound: "the set-up was begun and not finished; run the third command of the install guide's \"First start\", step 2, again",
  marker_mismatch: "the graph's mark was not found here: it was renamed or moved to the trash, or this graph store belongs to other data; see the install guide, \"First start\", step 2",
  flag_missing: "the run wasn't allowed to write",
  quota_exhausted: "the model's account has no credit",
  allowance_exhausted: "the subscription's allowance for this period is used up; it resets later",
  host_shutdown: "the server stopped during the run",
  time_limit: "the run took longer than two hours and was stopped; press again to go on where it stopped",
  spawn_failed: "the run couldn't start",
  exited: "the run ended without an answer",
  unforeseen: "an error nobody foresaw",
  unreadable: "the graph's store couldn't be read",
  too_new: "the graph's store is from a newer version",
  bad_format: "a file the run needs isn't in the right form",
  registry_file_missing: "a type file the graph recorded is gone",
  registry_file_changed: "a type file the graph recorded has changed",
  unknown: "no reason was given",
  egress_not_allowed: "no rule lets the note go to the model",
  model_not_configured: "no model is set",
  preview_stale: "something changed since the prices were shown",
  backfill_over_limit: "more notes need reading than the price shown",
  nothing_to_apply: "there was nothing to apply",
  stopped: "the run stopped first",
  provider_refused: "the model's provider refused",
  model_unreachable: "the model couldn't be reached"
}

/** The words for a reason the button is not offered or a press was refused; a code the table doesn't know is the code itself. */
export const unavailableWords = (code: string): string => unavailable[code] ?? harnessReasons[code] ?? code

/** The words for the reason a run ended or a note was not done; a code the table doesn't know is the code itself. With the run itself
 * (a graph run, not an apply from the Inbox) a stop at the model server and the time limit say who starts it again (SPEC-324, C3). */
export const endedWords = (code: string, route?: string, run?: Pick<LastRun, "trigger" | "counts">): string =>
  code === "time_limit" && run !== undefined ? `${limitWords(route)}; ${whatNext(run)}`
    : code === "time_limit" && route === "harness"
      ? "the run took longer than four hours and was stopped; press again to go on where it stopped"
    : code === "model_endpoint_unavailable" && run !== undefined ? endpointWords(run)
    : ended[code] ?? harnessReasons[code] ?? code

const limitWords = (route?: string): string => `the run took longer than ${route === "harness" ? "four" : "two"} hours and was stopped`

/** What happens next, said for the way the run was started: the schedule is never promised without its hold being named. */
const whatNext = (run: Pick<LastRun, "trigger">): string =>
  run.trigger === "scheduled" ? "the schedule tries again unless Operations shows it as stopped" : "you can press the button to start it again"

/** A stop at the model server, said as it was. What happened; the number of notes that wait, once, and only when the run gave it
 * (before the first note "30 notes wait", after it "30 other notes wait"); what next. */
const endpointWords = (run: Pick<LastRun, "trigger" | "counts">): string => {
  const taken = run.counts?.["notes"]
  const left = run.counts?.["notStarted"]
  const first = taken === undefined || taken === 0
  const said = first ? "the model server did not answer before the first note"
    : `the model server stopped answering after ${plural(taken, "note", "notes")} ${taken === 1 ? "was" : "were"} taken`
  const other = first ? "" : "other "
  const waiting = left === undefined ? "" : left === 0 ? `; no ${other}note waits`
    : left === 1 ? `; 1 ${other}note waits` : `; ${left} ${other}notes wait`
  return `${said}${waiting}; ${whatNext(run)}`
}

/** The reason an apply stopped or ended, always in words: the table's words, else one general sentence. A raw code never reaches the person. */
export const reasonWords = (code: string, route?: string): string => {
  const known = endedWords(code, route)
  return known !== code ? known : "the graph gave a reason this page has no words for"
}

const phaseTable: Readonly<Record<string, string>> = {
  starting: "Starting",
  checking: "Checking the Lake",
  listing: "Listing the notes",
  processing: "Reading notes"
}
export const phaseWords = (phase: string): string => phaseTable[phase] ?? phase

const outcomeTable: Readonly<Record<string, string>> = {
  done: "Done",
  done_with_refusals: "Done, some claims refused",
  not_done: "Some notes were not done",
  stopped: "Stopped",
  refused: "Refused",
  failed: "Failed"
}
export const outcomeWords = (outcome: string): string => outcomeTable[outcome] ?? outcome

const plural = (n: number, one: string, many: string): string => `${n} ${n === 1 ? one : many}`

/** The line while a run is in hand: its phase and, once notes are being read, how many so far (the total isn't known). */
export const runningLine = (run: Pick<RunningRun, "phase" | "notes" | "job">): string => {
  if (run.job === "apply") return applyPhaseWords(run.phase)
  const soFar = run.notes.done + run.notes.unchanged + run.notes.skipped + run.notes.notDone
  return run.phase === "processing" ? `${phaseWords(run.phase)}: ${plural(soFar, "note", "notes")} so far` : phaseWords(run.phase)
}

/** The line after a run: its outcome and, when there is one, the reason in words. */
export const lastLine = (last: LastRun): string => {
  const counts = last.counts
  if (last.job !== "apply" && last.outcome === "done" && last.stopped === undefined && counts !== undefined) {
    // A file that has no note is neither updated nor waiting (T-419), nor is one that is not in a watched folder: it counts with the
    // unchanged ones here, and its own line says how many.
    const nothing = (last.skippedReasons?.["no_note"] ?? 0) + (last.skippedReasons?.["not_watched"] ?? 0)
    if (counts.notes === 0 || (counts.notes !== undefined && counts.notes > 0 && counts.notes === nothing)) return "No notes to update"
    if (counts.notes !== undefined && counts.notes > 0 && counts.notes === (counts.unchanged ?? 0) + nothing) return "All notes already up to date"
  }
  if (last.job !== "apply" && last.outcome === "not_done" && last.reason === undefined) {
    // Nothing failed and nothing was read: the lines below say why each note was skipped.
    const allSkipped = last.stopped === undefined && counts?.["notes"] !== undefined && counts["notes"] > 0 && counts["skipped"] === counts["notes"]
    return allSkipped ? "No note was read: every one was skipped" : "Graph update incomplete"
  }
  const outcome = last.job === "apply" ? applyOutcomeWords(last.outcome) : outcomeWords(last.outcome)
  return last.reason === undefined ? outcome
    : `${outcome}: ${last.job === "apply" ? reasonWords(last.reason, last.route) : endedWords(last.reason, last.route, last)}`
}

/** The route the button runs, under the button: "Route: direct", or the Harness with its cap. Nothing while the server names none. */
export const routeLine = (answer: Pick<GraphRunAnswer, "route" | "spendCap">): string | undefined => {
  if (answer.route === "harness") {
    const cap = answer.spendCap
    return cap === undefined ? "Route: Harness" : `Route: Harness, spend cap $${cap >= 0.01 ? cap.toFixed(2) : String(cap)}`
  }
  return answer.route === "direct" ? "Route: direct" : undefined
}

/** What a Harness run says of its passes, cost and refusals, in words, one per line. */
export const harnessLines = (harness: HarnessFigures): ReadonlyArray<string> => {
  const lines: Array<string> = []
  if (harness.passes > 0) {
    lines.push(
      `${plural(harness.passes, "pass", "passes")} over ${plural(harness.notes, "note", "notes")}: ` +
      `${plural(harness.drafts, "draft", "drafts")}, ${harness.described - harness.drafts} reviews changed, ` +
      `${harness.unchanged} unchanged, ${harness.noOutput} without output; ` +
      `${plural(harness.published, "note", "notes")} published`
    )
  }
  lines.push(`Harness cost $${harness.costUsd.toFixed(4)}${harness.costFrom === "log" ? " (from the log)" : ""}`)
  const refused = Object.entries(harness.refused).map(([reason, total]) => `${endedWords(reason)}: ${total}`)
  if (refused.length > 0) lines.push(`Harness refused: ${refused.join("; ")}`)
  return lines
}

/** The counts a finished run shows, in words, one per line; a count the run didn't give is left out. */
export const countLines = (last: LastRun): ReadonlyArray<string> => {
  if (last.job === "apply") return applyResultLines(last.counts, last.stopped)
  const counts = last.counts
  if (counts === undefined) return []
  const lines: Array<string> = []
  const n = (name: string): number | undefined => counts[name]
  const notes = n("notes")
  if (notes !== undefined) lines.push(`${plural(notes, "note", "notes")} considered`)
  const done = n("done")
  if (done !== undefined) lines.push(`${plural(done, "note", "notes")} processed`)
  const unchanged = n("unchanged")
  if (unchanged !== undefined) lines.push(`${unchanged} already up to date`)
  const noNote = last.skippedReasons?.["no_note"] ?? 0
  const notWatched = last.skippedReasons?.["not_watched"] ?? 0
  // The files without a note and those not in a watched folder are said on lines of their own.
  const skipped = n("skipped") === undefined ? undefined : n("skipped")! - noNote - notWatched
  if (skipped !== undefined && skipped > 0) lines.push(`${skipped} skipped`)
  if (skipped !== undefined && skipped > 0 && last.skippedReasons !== undefined) {
    const deferred = n("deferred")
    lines.push(deferred === undefined
      ? "The number of skipped notes awaiting finalization is unknown"
      : `Of the skipped notes, ${deferred} ${deferred === 1 ? "awaits" : "await"} finalization`)
    for (const [reason, total] of Object.entries(last.skippedReasons)) {
      if (reason === "not_final" || reason === "no_note" || reason === "not_watched") continue
      switch (reason) {
        case "version_changed": lines.push(`The file or note version changed before extraction for ${plural(total, "item", "items")}`); break
        case "not_enriched": lines.push(plural(total, "final note lacks a description", "final notes lack descriptions")); break
        case "attempts_exhausted": lines.push(`${plural(total, "note was", "notes were")} left by the scheduled update after three failures of their own; press the button to try again`); break
        case "reader_not_supported": lines.push(plural(total, "note uses an unsupported format", "notes use an unsupported format")); break
        case "source_content_mismatch": lines.push(`${plural(total, "note did", "notes did")} not match the source`); break
        case "transcripts_not_allowed": lines.push(`Transcript processing was not allowed for ${plural(total, "note", "notes")}`); break
        default: lines.push(`Reason unknown for ${plural(total, "skipped note", "skipped notes")}`)
      }
    }
  }
  if (noNote > 0) {
    lines.push(`${plural(noNote, "file has", "files have")} no note, so the graph has nothing to read from ${noNote === 1 ? "it" : "them"}; ` +
      "each file's mark in the Library says why")
  }
  if (notWatched > 0) {
    lines.push(notWatched === 1
      ? "1 file isn't in a watched folder now, so its note was left out; what the graph already has from it stays. " +
        "To have it read again, put the file back or watch its folder"
      : `${notWatched} files aren't in a watched folder now, so their notes were left out; what the graph already has from them stays. ` +
        "To have them read again, put the files back or watch their folders")
  }
  const notDone = n("notDone")
  if (notDone !== undefined) {
    const reasons = Object.entries(last.notDoneReasons ?? {}).map(([reason, total]) => `${endedWords(reason, last.route)}: ${total}`)
    const label = last.skippedReasons === undefined ? "not done" : notDone === 1 ? "failed attempt" : "failed attempts"
    lines.push(`${notDone} ${label}${reasons.length === 0 ? "" : ` (${reasons.join("; ")})`}`)
  }
  // A `process` run that stopped early (the module's line names why and how many notes it did not start).
  if (last.stopped !== undefined) {
    const notStarted = n("notStarted")
    // The line for a stop at the model server already says how many notes wait: the number is said once.
    const saidAlready = last.stopped === "model_endpoint_unavailable"
    lines.push(`Stopped early: ${endedWords(last.stopped, last.route, last)}${notStarted === undefined || saidAlready ? "" : `; ${plural(notStarted, "note", "notes")} not started`}`)
  }
  const created = n("objectsCreated")
  if (created !== undefined) lines.push(`${plural(created, "object", "objects")} created`)
  const enriched = n("enriched")
  if (enriched !== undefined) lines.push(`${plural(enriched, "known object", "known objects")} enriched`)
  const claims = n("claims")
  if (claims !== undefined) {
    const refused = n("refused") ?? 0
    lines.push(`${claims - refused} links and values accepted, new or already known`)
    if (refused !== n("claimsRefused")) lines.push(`${refused} refused`)
  }
  const claimsRefused = n("claimsRefused")
  if (claimsRefused !== undefined && claimsRefused > 0) lines.push(`${plural(claimsRefused, "claim", "claims")} refused`)
  const written = n("assertionsWritten")
  if (written !== undefined) lines.push(`${plural(written, "new assertion", "new assertions")}`)
  const proposals = n("proposals")
  if (proposals !== undefined) lines.push(`${plural(proposals, "type proposal", "type proposals")} touched, ${n("proposalsNew") ?? 0} new`)
  const cost = n("costUsd")
  if (cost !== undefined) {
    const unknown = n("costUnknown") ?? 0
    lines.push(`Cost $${cost.toFixed(4)}${unknown > 0 ? `, unknown for ${plural(unknown, "call", "calls")}` : ""}`)
  } else if (last.countsFrom === "log") lines.push("Cost unknown")
  if (last.harness !== undefined) lines.push(...harnessLines(last.harness))
  return lines
}
