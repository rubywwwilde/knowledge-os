// The operations core (SPEC-324): what the Web view's routes and the MCP tools share. Reads start no probe, retry or repair.
// The acting functions do not ask anyone: the Web route's caller is the person pressing the button, and the MCP tools ask the
// person by elicitation before they call these.
import { Clock, Config, Effect, Option, Schema } from "effect"
import { randomUUID } from "node:crypto"
import { updatePaused } from "./UpdatePause.ts"
import { Search } from "./Search.ts"
import * as DataDir from "./DataDir.ts"
import { classOf, isClassified, groupClass, retrySettingsFrom } from "./FailureClasses.ts"
import { GraphRun } from "./GraphRun.ts"
import { makeModelsReader } from "./ModelsRoutes.ts"
import { exportDiagnostics, readDiagnostics } from "./OperationsDiagnostics.ts"
import { readCleanup, readDependencies, readUpdateStatus, unreadReason, type Unread } from "./OperationsState.ts"
import { pipelineTrace } from "./PipelineProcess.ts"
import { PipelineView } from "./PipelineView.ts"
import { olderMethod, Renewal, renewalGroupOf } from "./Renewal.ts"
import { findService, type ServiceName } from "./ServiceControl.ts"
import { connections } from "./Shutdown.ts"
import { CurrentWorkspace } from "./Workspace.ts"

export class OperationsRefused extends Schema.TaggedError<OperationsRefused>()("OperationsRefused", {
  reason: Schema.Literals(["person_not_asked", "person_declined", "busy", "not_available", "not_stopped", "invalid_input"]),
  operationId: Schema.optionalKey(Schema.String)
}) {}

type LastGraphRun = {
  readonly outcome: string
  readonly reason?: string | undefined
  readonly stopped?: string | undefined
  readonly finishedAt: string
  readonly counts?: Readonly<Record<string, number>> | undefined
  readonly notDoneReasons?: Readonly<Record<string, number>> | undefined
  readonly skippedReasons?: Readonly<Record<string, number>> | undefined
}

/** What the last graph run left undone: the code (its stop, else its process's reason, else the notes' most frequent one) and the number
 * of notes it left. A run that exits 7 has no `reason`; its code is the stop or the notes' codes (Amendment 1, C3).
 *
 * The number is the run's own `notDone` plus its `not_started`, and only when the run came to its own end: outcome `not_done`, or `stopped`
 * for quota or allowance, with full totals and, if it names a stop, `not_started`. For a `failed` or `refused` run and for `host_shutdown`
 * (the totals, if any, are of a plan that was not finished) it is `null`: not known, never 0. A finished plan has no `not_started`. */
export const graphFailure = (last: LastGraphRun | undefined): { readonly code: string; readonly notes: number | null } | undefined => {
  if (last === undefined || ["done", "done_with_refusals"].includes(last.outcome)) return undefined
  const reasons = Object.entries(last.notDoneReasons ?? {})
  const frequent = reasons.sort((a, b) => b[1] - a[1])[0]?.[0]
  const code = last.stopped ?? last.reason ?? frequent
  if (code === undefined) return undefined
  const ownEnd = last.outcome === "not_done" ||
    (last.outcome === "stopped" && (last.reason === "quota_exhausted" || last.reason === "allowance_exhausted"))
  const notDone = last.counts?.notDone
  const notStarted = last.counts?.notStarted
  const known = ownEnd && notDone !== undefined && (last.stopped === undefined || notStarted !== undefined)
  return { code, notes: known ? notDone + (notStarted ?? 0) : null }
}

/** The graph's endpoint, from the last run: a read never probes. Down when the run stopped before its first note because it did not
 * answer; up when a run got as far as its notes. */
export const graphEndpoint = (last: LastGraphRun | undefined) => {
  const down = last?.stopped === "model_endpoint_unavailable"
  // `ok` only after a run in which a note was done: a run that failed to start, or stopped for another cause, says nothing of the endpoint.
  const answered = (last?.counts?.["done"] ?? 0) > 0
  return {
    dependency: "model_endpoint_extract_graph",
    state: last === undefined ? "not_observed" : down ? "down" : answered ? "ok" : "not_observed",
    reason: down ? "model_endpoint_unavailable" : null, observedAt: last?.finishedAt ?? null
  }
}

/** The index group: the vector job's own failure, with the notes waiting for their vectors and the time of its next probe. */
export const indexGroupOf = (vectors: { readonly state: string; readonly pending: number; readonly retryInMs: number | null; readonly reason?: string | null } | null | undefined) => {
  if (!vectors || (vectors.state !== "unavailable" && vectors.state !== "failed")) return []
  // The job's own code when it says what to expect (SPEC-327 B4: `model_unreadable`, `model_load_failed`), else what its state says.
  const reason = vectors.reason && isClassified(vectors.reason) ? vectors.reason
    : vectors.state === "failed" ? "vectors_failed" : "vectors_unavailable"
  return [{ stage: "index", state: "held", reason, check: null, class: classOf(reason), count: vectors.pending,
    oldestWaitMs: null, retryInMs: vectors.retryInMs, startsUsed: null, startsLimit: null }]
}

/** The graph groups: what the last run left undone, with the number of notes, and the notes the scheduled update left alone after three
 * failures of their own (`attempts_exhausted` in `skippedReasons`), which a press of the button takes again. */
export const graphGroupOf = (last: LastGraphRun | undefined, now: number) => {
  const failure = graphFailure(last)
  const waited = Math.max(0, now - Date.parse(last?.finishedAt ?? "") || 0)
  const exhausted = last?.skippedReasons?.["attempts_exhausted"] ?? 0
  return [
    ...(failure === undefined ? [] : [{
      stage: "graph", state: "failed", reason: failure.code, check: null, class: classOf(failure.code), count: failure.notes,
      oldestWaitMs: waited, retryInMs: null, startsUsed: null, startsLimit: null }]),
    ...(exhausted > 0 ? [{
      stage: "graph", state: "exhausted", reason: "attempts_exhausted", check: null, class: classOf("attempts_exhausted"), count: exhausted,
      oldestWaitMs: waited, retryInMs: null, startsUsed: null, startsLimit: null }] : [])
  ]
}

/** The first of these that is true (SPEC-324, C3, L2): `stopped`; `off`; `pipeline_disabled` (the pipeline is `disabled`: search is given
 * nothing to index and waits for nothing); `waiting_for_pipeline`; `starting` or `restarting` (the search service's own state);
 * `unknown` (the service did not answer its own status request, or the index queue's count is empty for a reason other than `reconciling`;
 * the service's reason goes before the queue's); `rebuilding`; `vectors_waiting`; `ready`. Never a word that hides a cause. */
export const searchStateOf = (input: {
  readonly stopped: boolean
  readonly disabled?: boolean
  readonly pipelineDisabled?: boolean
  readonly pipelinePhase: string
  readonly searchState?: string
  readonly searchReason?: string | null
  readonly indexQueue: { readonly reason: string | null; readonly count: number | null } | undefined
  readonly vectorsWaiting: boolean
}): { readonly state: string; readonly why: string | null } => {
  const say = (state: string, why: string | null = null) => ({ state, why })
  if (input.stopped) return say("stopped")
  if (input.disabled === true) return say("off")
  if (input.pipelineDisabled === true) return say("pipeline_disabled")
  if (input.pipelinePhase !== "ready") return say("waiting_for_pipeline")
  if (input.searchState === "starting" || input.searchState === "restarting") return say(input.searchState)
  if (input.searchReason === "status_timeout" || input.searchReason === "status_unavailable") return say("unknown", input.searchReason)
  const queue = input.indexQueue
  if (queue === undefined) return say("unknown", "not_observed")
  if (queue.reason === "reconciling" || (queue.count ?? 0) > 0) return say("rebuilding")
  if (queue.count === null) return say("unknown", queue.reason ?? "not_observed")
  return input.vectorsWaiting ? say("vectors_waiting") : say("ready")
}

/** The rows the worker recorded, and the graph's endpoint row from its last run unless the file already holds one of that name. */
export const dependencyRows = <A extends { readonly dependency: string; readonly state: string }>(recorded: ReadonlyArray<A>, graphRow: A): ReadonlyArray<A> =>
  // What the last run found wins over a mere label the worker recorded (`reported`); with no observation the recorded row stands.
  graphRow.state === "not_observed" && recorded.some((row) => row.dependency === graphRow.dependency) ? recorded
    : [...recorded.filter((row) => row.dependency !== graphRow.dependency), graphRow]

/** The answer to a retry holds the list of what could not be read, empty when all was read: here nothing was read at all, so it is empty. */
const noneUnread: ReadonlyArray<Unread> = []

export type Stage = "convert" | "describe" | "index" | "graph"
const maxUnits = 500

export const makeOperations = Effect.gen(function*() {
  const workspace = yield* CurrentWorkspace
  const read = yield* makeModelsReader
  const dataDir = workspace.dataDir || (yield* DataDir.dataDir)
  const view = Option.getOrUndefined(yield* Effect.serviceOption(PipelineView))
  const graph = Option.getOrUndefined(yield* Effect.serviceOption(GraphRun))
  const search = yield* Search
  const renewal = Option.getOrUndefined(yield* Effect.serviceOption(Renewal))
  const settings = yield* Effect.sync(() => retrySettingsFrom(workspace.env ?? {}))
  const updaterState = yield* Config.String("KWIZ_UPDATER_STATE").pipe(Config.option, Effect.map(Option.getOrUndefined))
  const release = yield* Config.String("KWIZ_RELEASE_COMMIT").pipe(Config.option, Effect.map(Option.getOrUndefined))
  const manifestDigest = yield* Config.String("KWIZ_RELEASE_MANIFEST_DIGEST").pipe(Config.option, Effect.map(Option.getOrUndefined))
  const trace = (block: string, fields: Record<string, string | number | boolean | undefined>, importance = 9) =>
    pipelineTrace("Operations", block, { workspace: workspace.id, ...fields }, importance)
  const refused = (reason: OperationsRefused["reason"], operationId: string) => new OperationsRefused({ reason, operationId })

  const status = (operationId: string, channel: "http" | "mcp" = "mcp") => Effect.gen(function*() {
    const { health } = yield* read(channel)
    const control = (name: ServiceName) => {
      const stopped = findService(workspace.id, name)?.stopped() ?? null
      // A service the supervisor stopped is `stopped`, not "restarting" (Amendment 1, L1).
      return stopped ? { state: "stopped", stopped: true, reason: stopped.count > 1 ? "repeating_failure" : stopped.code, code: stopped.code, class: classOf(stopped.code), at: stopped.at, failures: stopped.count } : { stopped: false }
    }
    // A finished `model_not_configured` group is the owner's to settle; a unit that waits on the container runtime is held under
    // `harness_runtime_unavailable` instead, which is a dependency (SPEC-324, B2).
    const queued = health.queues.flatMap((queue) => queue.groups.map((group) => ({
      stage: group.stage, state: group.state, reason: group.reason, check: group.check ?? null, class: groupClass(group.reason, group.check),
      count: group.count, oldestWaitMs: group.oldestWaitMs, retryInMs: group.retryInMs, startsUsed: group.attempts,
      // Only a conversion and a description end at their limit of starts: every other group, the server's own `index` and `dispatch` queues
      // included, has none (SPEC-324, C3).
      startsLimit: group.stage === "convert" || group.stage === "describe" ? health.attemptLimit : null
    })))
    // The index and the graph have groups of their own, so that every failure with a button has a place to press it (Amendment 1, C3).
    const indexGroup = indexGroupOf(health.services.search.vectors)
    const now = yield* Clock.currentTimeMillis
    const last = (graph ? yield* graph.status : undefined)?.last
    const graphGroup = graphGroupOf(last, now)
    const older = renewal === undefined ? Option.some(undefined) : yield* Effect.option(renewal.state)
    const groups = [...queued, ...indexGroup, ...graphGroup, ...renewalGroupOf(Option.getOrUndefined(older))]
    const services = {
      pipeline: { ...health.services.pipeline, ...control("pipeline") },
      search: { ...health.services.search, ...control("search") },
      graph: { ...health.services.graph, ...control("graph") }
    }
    // After a restore search rebuilds from the history: the Library and notes are there at once, and the index queue is the progress.
    const indexQueue = health.queues.find((queue) => queue.stage === "index")
    const searchRead = searchStateOf({
      stopped: "stopped" in services.search && services.search.stopped === true, disabled: services.search.state === "disabled",
      pipelineDisabled: services.pipeline.state === "disabled", pipelinePhase: services.pipeline.phase,
      searchState: services.search.state, searchReason: services.search.reason, indexQueue, vectorsWaiting: indexGroup.length > 0
    })
    const search = { state: searchRead.state, pending: indexQueue?.count ?? null }
    // An unread value is never shown as an empty one: each part that could not be read is named here, with why (SPEC-324, C3).
    const { unread: updateUnread, ...update } = readUpdateStatus(updaterState)
    const pipelineStages = ["submission", "restart", "convert", "describe"]
    const pipelineGroupsReason = services.pipeline.state === "disabled" ? undefined
      : health.queues.find((queue) => pipelineStages.includes(queue.stage) && queue.reason !== null)?.reason ?? undefined
    const unread: Array<Unread> = [
      ...(searchRead.state === "unknown" ? [{ part: "search" as const, reason: unreadReason(searchRead.why) }] : []),
      ...(pipelineGroupsReason === undefined ? [] : [{ part: "pipeline_groups" as const, reason: unreadReason(pipelineGroupsReason) }]),
      ...(Option.isSome(older) ? [] : [{ part: "files" as const, reason: "unreadable" as const }]),
      ...updateUnread
    ]
    return {
      operationId, workspace: workspace.id, search, dependencies: dependencyRows(readDependencies(dataDir), graphEndpoint(last)), observedAt: health.observedAt, completeness: health.completeness, reason: health.reason,
      release: { commit: release ?? null, manifestDigest: manifestDigest ?? null },
      services, groups, models: health.models, storage: health.storage, backup: health.backup,
      clients: connections().clients(), diagnostics: { records: readDiagnostics(dataDir).length },
      cleanup: readCleanup(), update, unread
    }
  })

  const diagnostics = (operationId: string, channel: "http" | "mcp" = "mcp") => Effect.gen(function*() {
    const current = yield* status(operationId, channel)
    const text = exportDiagnostics(dataDir, { services: current.services, groups: current.groups, release: current.release, dependencies: current.dependencies, unread: current.unread },
      { maxRecords: settings.diagnosticsMaxRecords, maxBytes: settings.diagnosticsMaxBytes }, operationId)
    return { operationId, export: JSON.parse(text) as unknown, text }
  })

  const updateStatus = () => Effect.sync(() => ({ operationId: randomUUID(), ...readUpdateStatus(updaterState) }))   // `unread` is part of it

  /** Checks a retry before anyone is asked: the failure it names, and that the stage can be retried here. */
  const checkRetry = (stage: Stage, reason: string, operationId: string) => Effect.gen(function*() {
    if (updatePaused()) return yield* refused("busy", operationId)   // an update has closed the app's work (SPEC-324, B5)
    if (classOf(reason) === "not_a_failure") return yield* refused("invalid_input", operationId)
    if (stage === "index" && search.retryIndex === undefined) return yield* refused("not_available", operationId)
    if (stage === "graph" && graph === undefined) return yield* refused("not_available", operationId)
    if ((stage === "convert" || stage === "describe") && view === undefined) return yield* refused("not_available", operationId)
  })

  const retry = (stage: Stage, reason: string, operationId: string, channel: "http" | "mcp", confirmation: string) => Effect.gen(function*() {
    yield* checkRetry(stage, reason, operationId)
    const said = isClassified(reason) ? reason : "other"   // the caller's own word doesn't get into the log
    trace("OPERATIONS_ACTION", { operation_id: operationId, channel, action: "retry_group", stage, reason: said, confirmation })
    if (stage === "index") {
      const done = yield* search.retryIndex!(operationId).pipe(Effect.result)
      if (done._tag === "Failure") return yield* refused("not_available", operationId)
      trace("RETRY_STARTED", { operation_id: operationId, stage, reason: said, units: done.success.resent, probing: done.success.probing })
      return { operationId, outcome: done.success.probing || done.success.resent > 0 ? "queued" as const : "nothing_to_retry" as const,
        units: done.success.resent, refused: 0, unread: noneUnread }
    }
    if (stage === "graph") {
      // As the other stages: a reason no group of the graph carries has nothing to retry, and no run is started for it.
      const current = (yield* graph!.status).last
      if (!graphGroupOf(current, yield* Clock.currentTimeMillis).some((group) => group.reason === reason)) {
        trace("RETRY_STARTED", { operation_id: operationId, stage, reason: said, units: 0, refused: 0 })
        return { operationId, outcome: "nothing_to_retry" as const, units: 0, refused: 0, unread: noneUnread }
      }
      const started = yield* graph!.start(operationId).pipe(Effect.result)
      if (started._tag === "Failure") return yield* refused(started.failure.reason === "already_running" ? "busy" : "not_available", operationId)
      return { operationId, outcome: "started" as const, units: 1, refused: 0, unread: noneUnread }
    }
    if (stage === "convert" && reason === olderMethod) {
      if (renewal === undefined) return yield* refused("not_available", operationId)
      const units = yield* renewal.start(operationId).pipe(Effect.mapError((error) => refused(error.reason, operationId)))
      return { operationId, outcome: units === 0 ? "nothing_to_retry" as const : "started" as const, units, refused: 0, unread: noneUnread }
    }
    const matches: Array<{ readonly contentId: string; readonly step: "full" | "describe" }> = []
    let after = 0
    let more = true
    let over = 0
    let listRead = true   // false when a page could not be read: the list was not read to its end (SPEC-324, C3, `files`)
    while (more) {
      const page = yield* view!.items({ after, limit: 100 }).pipe(Effect.orElseSucceed(() => undefined))
      if (page === undefined) { listRead = false; break }
      for (const row of page.rows) {
        // The state and the reason of the stage that was asked for, not of the row: a row that waits for its description
        // still has a convert stage that ended (Amendment 1, C3).
        const own = row[stage]
        // The pictures of a converted file that nothing will read by itself are a group of their own: the worker says which (SPEC-327 B2.6).
        const unread = stage === "convert" && reason === "pages_unread" && row.unreadPages === "person"
        // A file whose last whole start failed at this stage and whose note stands is listed with the failures of that reason, and is started
        // again with them, whole: a new description belongs to the text that was read with it.
        const reread = own.rereadFailed === reason
        if (unread || reread || ["failed", "unsupported", "skipped"].includes(own.state) && own.reason === reason) {
          if (matches.length < maxUnits) matches.push({ contentId: row.contentId, step: stage === "convert" || reread ? "full" : "describe" })
          else over += 1
        }
      }
      after = page.next
      more = page.more
    }
    let retried = 0
    let refusedUnits = over
    for (const { contentId, step } of matches) {
      const accepted = yield* view!.reprocess(contentId, step).pipe(Effect.result)
      if (accepted._tag === "Success") retried += 1
      else refusedUnits += 1
    }
    trace("RETRY_STARTED", { operation_id: operationId, stage, reason: said, units: retried, refused: refusedUnits })
    // Only what was found was started: with the list unread, "nothing started" is `not_read` (units unknown), never "nothing to retry".
    if (!listRead) {
      const unread = [{ part: "files" as const, reason: "unreadable" as const }]
      return retried === 0 ? { operationId, outcome: "not_read" as const, units: null, refused: refusedUnits, unread }
        : { operationId, outcome: "queued" as const, units: retried, refused: refusedUnits, unread }
    }
    return { operationId, outcome: retried === 0 ? "nothing_to_retry" as const : "queued" as const, units: retried, refused: refusedUnits, unread: noneUnread }
  })

  /** What is known of the files an older method made; refused while nothing is: the pipeline is away or their list cannot be read. */
  const olderFiles = Effect.fnUntraced(function*(operationId: string) {
    const state = renewal === undefined ? undefined : yield* renewal.state.pipe(Effect.mapError((error) => refused(error.reason, operationId)))
    return state === undefined ? yield* refused("not_available", operationId) : state
  })

  /** Ends the renewal of older files after the one that runs: those it renewed stay so, and the others are offered again. */
  const stopRenewal = (operationId: string) => Effect.gen(function*() {
    trace("OPERATIONS_ACTION", { operation_id: operationId, channel: "http", action: "renewal_stop", confirmation: "pressed" })
    if (renewal === undefined || !(yield* renewal.stop(operationId))) return yield* refused("not_available", operationId)
    return { operationId, outcome: "stopped" as const }
  })

  const checkResume = (service: ServiceName, operationId: string) => Effect.gen(function*() {
    const found = findService(workspace.id, service)
    if (!found) return yield* refused("not_available", operationId)
    if (found.stopped() === null) return yield* refused("not_stopped", operationId)
  })

  const resume = (service: ServiceName, operationId: string, channel: "http" | "mcp", confirmation: string) => Effect.gen(function*() {
    yield* checkResume(service, operationId)
    trace("OPERATIONS_ACTION", { operation_id: operationId, channel, action: "service_resume", service, confirmation })
    const resumed = findService(workspace.id, service)!.resume()
    return { operationId, outcome: resumed ? "started" as const : "nothing_to_retry" as const, units: resumed ? 1 : 0, refused: 0 }
  })

  return { workspace: workspace.id, status, diagnostics, updateStatus, checkRetry, retry, olderFiles, stopRenewal, checkResume, resume, refused }
})
