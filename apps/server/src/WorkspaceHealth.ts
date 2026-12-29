import { Config, DateTime, Effect, Option } from "effect"
import { readFileSync } from "node:fs"
import { join } from "node:path"
import * as DataDir from "./DataDir.ts"
import { GraphRun } from "./GraphRun.ts"
import type { ModelsAnswer } from "./ModelsRoutes.ts"
import type { ModelsPageCheck, ModelsPageState } from "./Pipeline.ts"
import type { QueueGroup, WorkerHealth } from "./PipelineHealth.ts"
import { type PipelineProcess, traceFor } from "./PipelineProcess.ts"
import { PipelineFailure } from "./PipelineResult.ts"
import { conversionRestartPrefix, PipelineView, type Availability } from "./PipelineView.ts"
import { Search } from "./Search.ts"
import { findService } from "./ServiceControl.ts"
import { storageHealth } from "./StorageHealth.ts"
import { CurrentWorkspace } from "./Workspace.ts"

type Supervisor = ReturnType<PipelineProcess["health"]>
type Incident = { at: string; reason: string }
const safeReasons = new Set([
  "disabled", "not_provided", "worker_aborted", "child_exited", "instance_setup_failed", "instance_in_use",
  "overlapping_storage", "model_config_check_failed", "invalid_model_config", "spawn_failed", "invalid_readiness",
  "status_failed", "startup_timeout", "worker_binding", "environment_sync_failed", "migration_failed",
  "pipeline_disabled", "pipeline_not_ready", "module_missing", "graph_data_dir_not_absolute", "model_not_configured",
  "graph_not_set_up", "off", "key_by_variable", "key_missing", "key_file_unsafe", "egress_none", "harness_not_configured",
  "harness_key_by_variable", "harness_key_missing", "harness_egress_none", "harness_profile_refused",
  "spend_cap_invalid", "quota_exhausted", "time_limit", "host_shutdown", "repeating_failure"
])
const safe = (reason: string | undefined, fallback: string) => reason && safeReasons.has(reason) ? reason : fallback
const reasonCode = /^[a-z][a-z0-9_]{0,47}$/
/** The vector job with why it is down, as a code: what the index module reported, or the state's own word for anything that is no code. */
const vectorsOf = (vectors: { readonly state: string; readonly pending: number; readonly retryInMs: number | null; readonly reason?: string | null } | null | undefined) =>
  vectors ? { state: vectors.state, pending: vectors.pending, retryInMs: vectors.retryInMs,
    reason: vectors.reason == null ? null : reasonCode.test(vectors.reason) ? vectors.reason : `vectors_${vectors.state}` } : null
function latest(...events: Array<Incident | null | undefined>) {
  let found: Incident | null = null
  for (const event of events) {
    if (event && Number.isFinite(Date.parse(event.at)) && (!found || Date.parse(found.at) < Date.parse(event.at))) {
      found = { reason: event.reason, at: new Date(event.at).toISOString() }
    }
  }
  return found
}

const versionLabel = /^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$/
const versionCodes = new Set(["endpoint_unreported", "not_checked"])
/** The model versions the worker recorded, by role. Anything that is not a plain label or a known code is dropped. */
export function readModelVersions(dataDir: string): Record<string, { version: string | null; reason: string | null } | undefined> {
  if (!dataDir) return {}
  try {
    const parsed = JSON.parse(readFileSync(join(dataDir, "mdfy-pipeline", "model-versions.json"), "utf8")) as Record<string, { version?: unknown; reason?: unknown }>
    const found: Record<string, { version: string | null; reason: string | null }> = {}
    for (const [role, entry] of Object.entries(parsed)) {
      const version = typeof entry.version === "string" && versionLabel.test(entry.version) && !entry.version.includes("://") ? entry.version : null
      const reason = typeof entry.reason === "string" && versionCodes.has(entry.reason) ? entry.reason : null
      found[role] = { version, reason: version ? null : reason ?? "not_checked" }
    }
    return found
  } catch {
    return {}
  }
}
const versionOf = (configured: boolean, entry: { version: string | null; reason: string | null } | undefined) =>
  !configured ? { version: null, versionReason: "not_configured" }
    : entry?.version ? { version: entry.version, versionReason: null }
    : { version: null, versionReason: entry?.reason ?? "not_checked" }

export function service(phase: Availability | undefined, supervisor: Supervisor | undefined,
  activity: string | null, statusReason: string | null, error?: Incident | null, stopped?: { readonly code: string; readonly at: string; readonly count?: number } | null) {
  // A service the supervisor stopped after repeating failures is `stopped`, never "restarting" (Amendment 1, L1).
  if (stopped) {
    // A refusal that stops at its first failure (a binding refusal) is not "repeating".
    return { state: "stopped", phase: phase?.state ?? "unknown", reason: (stopped.count ?? 2) > 1 ? "repeating_failure" : safe(stopped.code, "stopped"), starts: supervisor?.starts ?? null,
      latestError: latest(error, { at: stopped.at, reason: safe(stopped.code, "repeating_failure") }) }
  }
  const event = supervisor?.events.findLast((entry) => entry.event === "start_failed" || entry.event === "exited")
  const down = phase?.state === "down" ? phase.reason : undefined
  const reason = down?.startsWith(conversionRestartPrefix) ? "restart_required"
    : down ? safe(down, "worker_unavailable") : !phase ? "not_provided" : statusReason
  const state = down === "disabled" ? "disabled" : down === "not_provided" ? "unknown"
    : phase?.state === "ready" ? statusReason === "status_timeout" ? "stalled" : activity ?? "unknown"
    : (phase?.state === "starting" || phase?.state === "down") && event && reason !== "restart_required"
      ? "restarting" : phase?.state ?? "unknown"
  return { state, phase: phase?.state ?? "unknown", reason, starts: supervisor?.starts ?? null,
    latestError: latest(error, event && { at: event.at, reason: safe(event.reason, event.event) }) }
}

function queue(stage: string, groups: ReadonlyArray<QueueGroup> | null | undefined, reason: string | null) {
  const rows = groups?.filter((row) => row.stage === stage)
  const waits = rows?.flatMap((row) => row.oldestWaitMs === null ? [] : [row.oldestWaitMs]) ?? []
  return { stage, count: rows?.reduce((n, row) => n + (row.oldestWaitMs === null ? 0 : row.count), 0) ?? null,
    oldestWaitMs: waits.length ? Math.max(...waits) : null,
    reason: rows ? null : reason ?? "observation_limit", groups: rows ?? [] }
}

const workerStatus = (check: ModelsPageCheck["Service"] | undefined, operationId: string) =>
  Effect.promise(async (signal): Promise<{ value?: WorkerHealth; reason: string | null }> => {
    try {
      const value = await check?.workerHealth?.(operationId, signal)
      return value ? { value, reason: null } : { reason: "worker_unavailable" }
    } catch (error) {
      const code = error instanceof PipelineFailure ? error.reason : null
      return { reason: code === "request_timeout" || code === "deadline" ? "status_timeout"
        : code === "invalid_response" ? "invalid_status" : "status_unavailable" }
    }
  })

// Capture one workspace's services at layer construction, including for MCP
// sessions. The child is sampled only if already ready. No replay on failure.
export const healthReader = Effect.gen(function*() {
  const workspace = yield* CurrentWorkspace
  const view = Option.getOrUndefined(yield* Effect.serviceOption(PipelineView))
  const graph = Option.getOrUndefined(yield* Effect.serviceOption(GraphRun))
  const search = yield* Search
  const storage = { ...workspace, env: {
    BLOB_DIR: yield* Config.String("BLOB_DIR").pipe(Effect.orElseSucceed(() => undefined)),
    GRAPH_DATA_DIR: yield* Config.String("GRAPH_DATA_DIR").pipe(Effect.orElseSucceed(() => undefined))
  } }
  const trace = traceFor(workspace.id)
  const dataDir = workspace.dataDir || (yield* DataDir.dataDir.pipe(Effect.orElseSucceed(() => "")))
  return Effect.fnUntraced(function*(channel: "http" | "mcp", check: ModelsPageCheck["Service"] | undefined,
    state: ModelsPageState, answer: ModelsAnswer) {
    const operationId = answer.operationId
    const before = yield* view?.health ?? Effect.succeed(undefined)
    const [worker, observedIndex, store] = yield* Effect.all([
      workerStatus(before?.availability.state === "ready" ? check : undefined, operationId),
      search.health?.(operationId) ?? Effect.succeed(undefined),
      Effect.promise(() => storageHealth(storage))
    ], { concurrency: "unbounded" })
    const slot = yield* graph?.status ?? Effect.succeed(undefined)
    const phase = yield* search.state
    const after = yield* view?.health ?? Effect.succeed(undefined)
    const changed = before?.starts !== after?.starts || before?.workerStartedAt !== after?.workerStartedAt ||
      before?.availability.state !== after?.availability.state
    const index = observedIndex && search.healthGeneration && search.healthGeneration() !== observedIndex.generation
      ? { ...observedIndex, reason: "generation_changed", groups: null, vectors: null, active: null,
          queueReason: "generation_changed", supervisor: undefined } : observedIndex
    const workerReason = changed ? "generation_changed" : worker.reason
    const detail = changed ? undefined : worker.value
    const at = DateTime.formatIso(yield* DateTime.now)
    const incident = (reason: string | null) =>
      reason && ["status_timeout", "invalid_status", "status_unavailable"].includes(reason) ? { reason, at } : null
    const pipeline = service(after?.availability, after, detail?.activity ?? null, workerReason,
      latest(detail?.latestError, check?.hostError?.(), incident(workerReason)), findService(workspace.id, "pipeline")?.stopped() ?? null)
    const searchService = { ...service(phase, index?.supervisor,
      index && !index.reason ? (index.active ?? 0) > 0 ? "busy" : "ready" : null, index?.reason ?? (index ? null : "not_observed"),
      latest(index?.latestError, incident(index?.reason ?? null)), findService(workspace.id, "search")?.stopped() ?? null), activeRequests: index?.active ?? null, vectors: vectorsOf(index?.vectors) }
    const last = slot?.last
    const graphService = {
      state: !slot ? "unknown" : slot.running ? "busy" : slot.available ? "idle" :
        ["pipeline_disabled", "off"].includes(slot.reason ?? "") ? "disabled" : "unavailable",
      phase: slot?.running?.phase ?? null, reason: slot?.available ? null : safe(slot?.reason, "unavailable"),
      latestError: latest(last && last.outcome !== "done" ? { reason: safe(last.reason ?? last.stopped, last.outcome), at: last.finishedAt } : null)
    }
    const graphStopped = findService(workspace.id, "graph")?.stopped() ?? null
    if (graphStopped) Object.assign(graphService, { state: "stopped", reason: graphStopped.count > 1 ? "repeating_failure" : safe(graphStopped.code, "stopped") })
    const queues = [
      queue("dispatch", check?.hostHealth?.(), check?.hostHealth ? null : "not_observed"),
      ...["submission", "restart", "convert", "describe"].map((stage) => queue(stage, detail?.groups, workerReason)),
      changed ? queue("index", null, "generation_changed")
        : queue("index", index?.groups, index ? index.queueReason : "not_observed")
    ]
    const stale = state.kind === "read" && state.generation !== undefined && state.generation !== after?.starts
    // SPEC-324: the label each role's endpoint reported at worker start (the worker wrote it; a read never probes).
    const versions = readModelVersions(dataDir)
    const models = {
      checkedAt: answer.checkedAt,
      freshness: stale || answer.file.changedSinceCheck ? "stale" : answer.file.changedSinceCheck === false ? "current" : "unknown",
      reason: stale ? "generation_changed" : answer.file.changedSinceCheck ? "configuration_changed"
        : answer.state !== "read" ? answer.state : answer.file.changedSinceCheck === null ? "no_file_digest" : null,
      roles: answer.stages.filter((stage) => stage.stage !== "other").flatMap((stage) => stage.jobs.map((job) => {
        const configured = job.state === "configured"
        const model = configured && job.model && !job.model.includes("://") && state.kind === "read" && state.labels?.has(job.model)
          ? job.model : null
        return { role: job.job, configured, model, reason: model ? null : configured ? "label_unavailable" : "not_configured",
          ...versionOf(configured, versions[job.job]) }
      }))
    }
    const latestError = latest(pipeline.latestError, searchService.latestError, graphService.latestError)
    const reason = workerReason ?? index?.reason ?? queues.find((item) => item.reason)?.reason ??
      store.storage.find((item) => item.reason)?.reason ?? store.backup.reason ?? models.reason ??
      (models.roles.some((role) => role.configured && !role.version) ? "version_not_reported" : null) ??
      store.backup.freshnessReason ?? (store.backup.restorability === "incomplete" ? store.backup.restoreReason : null)
    const health = {
      operationId, workspace: workspace.id, observedAt: at,
      completeness: reason ? "partial" : "complete", reason,
      services: { pipeline, search: searchService, graph: graphService }, queues, attemptLimit: detail?.attemptLimit ?? null,
      latestError, errorReason: latestError ? null : "none_observed", models, ...store
    }
    trace("WorkspaceHealth", "WORKSPACE_HEALTH_READ", {
      operation_id: operationId, channel, completeness: health.completeness, reason: reason ?? "-"
    }, 8)
    return health
  })
})
