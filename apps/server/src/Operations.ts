// The operations core (SPEC-324): what the Web view's routes and the MCP tools share. Reads start no probe, retry or repair.
// The acting functions do not ask anyone: the Web route's caller is the person pressing the button, and the MCP tools ask the
// person by elicitation before they call these.
import { Config, Effect, Option, Schema } from "effect"
import { randomUUID } from "node:crypto"
import { updatePaused } from "./UpdatePause.ts"
import { Search } from "./Search.ts"
import * as DataDir from "./DataDir.ts"
import { classOf, groupClass, retrySettingsFrom } from "./FailureClasses.ts"
import { GraphRun } from "./GraphRun.ts"
import { makeModelsReader } from "./ModelsRoutes.ts"
import { exportDiagnostics, readDiagnostics } from "./OperationsDiagnostics.ts"
import { readCleanup, readDependencies, readUpdateStatus } from "./OperationsState.ts"
import { pipelineTrace } from "./PipelineProcess.ts"
import { PipelineView } from "./PipelineView.ts"
import { findService, type ServiceName } from "./ServiceControl.ts"
import { connections } from "./Shutdown.ts"
import { CurrentWorkspace } from "./Workspace.ts"

export class OperationsRefused extends Schema.TaggedError<OperationsRefused>()("OperationsRefused", {
  reason: Schema.Literals(["person_not_asked", "person_declined", "busy", "not_available", "not_stopped", "invalid_input"]),
  operationId: Schema.optionalKey(Schema.String)
}) {}

export type Stage = "convert" | "describe" | "index" | "graph"
const maxUnits = 500

export const makeOperations = Effect.gen(function*() {
  const workspace = yield* CurrentWorkspace
  const read = yield* makeModelsReader
  const dataDir = workspace.dataDir || (yield* DataDir.dataDir)
  const view = Option.getOrUndefined(yield* Effect.serviceOption(PipelineView))
  const graph = Option.getOrUndefined(yield* Effect.serviceOption(GraphRun))
  const search = yield* Search
  const settings = yield* Effect.sync(() => retrySettingsFrom(workspace.env ?? {}))
  const updaterState = yield* Config.String("KWIZ_UPDATER_STATE").pipe(Config.option, Effect.map(Option.getOrUndefined))
  const release = yield* Config.String("KWIZ_RELEASE_COMMIT").pipe(Config.option, Effect.map(Option.getOrUndefined))
  const manifestDigest = yield* Config.String("KWIZ_RELEASE_MANIFEST_DIGEST").pipe(Config.option, Effect.map(Option.getOrUndefined))
  const trace = (block: string, fields: Record<string, string | number | boolean | undefined>, importance = 9) =>
    pipelineTrace("Operations", block, { workspace: workspace.id, ...fields }, importance)
  const refused = (reason: OperationsRefused["reason"], operationId: string) => new OperationsRefused({ reason, operationId })

  const status = (operationId: string) => Effect.gen(function*() {
    const { health } = yield* read("mcp")
    const control = (name: ServiceName) => {
      const stopped = findService(workspace.id, name)?.stopped() ?? null
      return stopped ? { stopped: true, reason: "repeating_failure", code: stopped.code, class: classOf(stopped.code), at: stopped.at } : { stopped: false }
    }
    // A finished `model_not_configured` group is the owner's to settle; a unit that waits on the container runtime is held under
    // `harness_runtime_unavailable` instead, which is a dependency (SPEC-324, B2).
    const groups = health.queues.flatMap((queue) => queue.groups.map((group) => ({
      stage: group.stage, state: group.state, reason: group.reason, class: groupClass(group.reason), count: group.count,
      oldestWaitMs: group.oldestWaitMs, retryInMs: group.retryInMs, startsUsed: group.attempts, startsLimit: health.attemptLimit
    })))
    const services = {
      pipeline: { ...health.services.pipeline, ...control("pipeline") },
      search: { ...health.services.search, ...control("search") },
      graph: { ...health.services.graph, ...control("graph") }
    }
    // After a restore search rebuilds from the history: the Library and notes are there at once, and the index queue is the progress.
    const indexQueue = health.queues.find((queue) => queue.stage === "index")
    const search = {
      state: indexQueue === undefined ? "unknown" : indexQueue.reason === "reconciling" || (indexQueue.count ?? 0) > 0 ? "rebuilding" : "ready",
      pending: indexQueue?.count ?? null
    }
    return {
      operationId, workspace: workspace.id, search, dependencies: readDependencies(dataDir), observedAt: health.observedAt, completeness: health.completeness, reason: health.reason,
      release: { commit: release ?? null, manifestDigest: manifestDigest ?? null },
      services, groups, models: health.models, storage: health.storage, backup: health.backup,
      clients: connections().clients(), diagnostics: { records: readDiagnostics(dataDir).length },
      cleanup: readCleanup(), update: readUpdateStatus(updaterState)
    }
  })

  const diagnostics = (operationId: string) => Effect.gen(function*() {
    const current = yield* status(operationId)
    const text = exportDiagnostics(dataDir, { services: current.services, groups: current.groups, release: current.release, dependencies: current.dependencies },
      { maxRecords: settings.diagnosticsMaxRecords, maxBytes: settings.diagnosticsMaxBytes }, operationId)
    return { operationId, export: JSON.parse(text) as unknown, text }
  })

  const updateStatus = () => Effect.sync(() => ({ operationId: randomUUID(), ...readUpdateStatus(updaterState) }))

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
    trace("OPERATIONS_ACTION", { operation_id: operationId, channel, action: "retry_group", stage, reason, confirmation })
    if (stage === "index") {
      const done = yield* search.retryIndex!(operationId).pipe(Effect.result)
      if (done._tag === "Failure") return yield* refused("not_available", operationId)
      trace("RETRY_STARTED", { operation_id: operationId, stage, reason, units: done.success.resent, probing: done.success.probing })
      return { operationId, outcome: done.success.probing || done.success.resent > 0 ? "queued" as const : "nothing_to_retry" as const,
        units: done.success.resent, refused: 0 }
    }
    if (stage === "graph") {
      const started = yield* graph!.start(operationId).pipe(Effect.result)
      if (started._tag === "Failure") return yield* refused(started.failure.reason === "already_running" ? "busy" : "not_available", operationId)
      return { operationId, outcome: "started" as const, units: 1, refused: 0 }
    }
    const step = stage === "convert" ? "full" as const : "describe" as const
    const matches: Array<string> = []
    let after = 0
    let more = true
    let over = 0
    while (more) {
      const page = yield* view!.items({ after, limit: 100 }).pipe(Effect.orElseSucceed(() => undefined))
      if (page === undefined) break
      for (const row of page.rows) {
        if (row.state === "failed" && row.stage === stage && row.reason === reason) {
          if (matches.length < maxUnits) matches.push(row.contentId)
          else over += 1
        }
      }
      after = page.next
      more = page.more
    }
    let retried = 0
    let refusedUnits = over
    for (const contentId of matches) {
      const accepted = yield* view!.reprocess(contentId, step).pipe(Effect.result)
      if (accepted._tag === "Success") retried += 1
      else refusedUnits += 1
    }
    trace("RETRY_STARTED", { operation_id: operationId, stage, reason, units: retried, refused: refusedUnits })
    return { operationId, outcome: retried === 0 ? "nothing_to_retry" as const : "queued" as const, units: retried, refused: refusedUnits }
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

  return { workspace: workspace.id, status, diagnostics, updateStatus, checkRetry, retry, checkResume, resume, refused }
})
