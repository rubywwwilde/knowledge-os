// The web app's read-only Models page asks `GET /configuration/models` (SPEC-092): for each stage of processing, the model, the
// provider, where it runs and which material may leave the machine under which egress rule.
//
// - The one source is the pipeline's own check, `memory-os config check --json --defer-env-keys`, as read at the pipeline's last start
//   (`ModelsPageCheck`, Pipeline.ts). The server never parses the models file.
// - The route reads what the server holds in memory, and the SHA-256 of the checked file (normally `realpath(DATA_DIR)/models.toml`), read on each request with
//   the pipeline's 1 MiB bound, to say whether the file has changed since that start. It writes nothing.
// - Only the owner's devices reach it (`LocalOnly.layer`), as with `/processing`.
// - Every answer says `Cache-Control: no-store` and carries `X-Operation-Id`.
// - No answer holds a key or any part of it, a provider's base URL, a weights path, a request field other than `provider.order`, the
//   check's `errors` or any text of a note: `ModelConfigCheck.decodePage` keeps only the fields listed in the specification, each
//   checked against its form.
// - Where a key is expected (its file and name, its Keychain entry or its variable) is said only while the worker waits for it, and only
//   to this route: the owner has to know where to put it. An agent's answer names no place.
import { healthReader } from "./WorkspaceHealth.ts"
import { Effect, Layer, Option } from "effect"
import { HttpRouter, HttpServerResponse } from "effect/http"
import { createHash, randomUUID } from "node:crypto"
import { constants } from "node:fs"
import { lstat, open, realpath } from "node:fs/promises"
import { dirname, join } from "node:path"
import * as DataDir from "./DataDir.ts"
import * as LocalOnly from "./LocalOnly.ts"
import type { ConfigRefusal, CheckedJob, CheckedKey, CheckedRule, ModelsCheck } from "./ModelConfigCheck.ts"
import { ModelsPageCheck, type ModelsPageState } from "./Pipeline.ts"
import { CurrentWorkspace } from "./Workspace.ts"
import { keyNow, waitingKeysNow, type WaitingKey } from "./PipelineKeys.ts"
import { pipelineTrace } from "./PipelineProcess.ts"

/** The most of the models file read to hash it: the pipeline's own bound. */
export const maxConfigBytes = 1024 * 1024

export type StageCode =
  | "page_reading" | "speech_recognition" | "enrich" | "graph" | "search" | "answer" | "other"

/** The one fixed table: the stage of each job, in the order the stages are shown. */
export const stageTable: ReadonlyArray<{ readonly stage: StageCode; readonly jobs: ReadonlyArray<string>; readonly always: boolean }> = [
  { stage: "page_reading", jobs: ["read_pages"], always: true },
  { stage: "speech_recognition", jobs: ["recognize_speech"], always: true },
  { stage: "enrich", jobs: ["harness_generate", "harness_review"], always: true },
  { stage: "graph", jobs: ["extract_graph", "extract_graph_harness"], always: false },
  { stage: "search", jobs: ["embed", "rerank"], always: true },
  { stage: "answer", jobs: ["answer"], always: false }
]

export interface ModelsJob extends Omit<CheckedJob, "key"> {
  /** `waiting`: the worker's word, not the check's (`keyNow`). */
  readonly key: { readonly source: CheckedKey["source"]; readonly state: CheckedKey["state"] | "waiting" } | null
  readonly inUse: boolean
}

export interface ModelsAnswer {
  readonly operationId: string
  readonly state: "read" | "not_checked" | "check_failed" | "disabled"
  readonly reason?: string
  /** Why the pipeline refused the models file, with `check_failed` (SPEC-327 B1). */
  readonly refusals?: ReadonlyArray<ConfigRefusal>
  readonly checkedAt: string | null
  readonly file: {
    readonly origin: ModelsCheck["origin"]
    readonly sha256: string | null
    readonly changedSinceCheck: boolean | null
  }
  readonly layer: ModelsCheck["layer"]
  readonly routes: ModelsCheck["routes"]
  readonly nothingLeaves: boolean | null
  /** Present and true when cloud models are forbidden on this instance (SPEC-327 B1). */
  readonly localOnly?: boolean
  readonly stages: ReadonlyArray<{ readonly stage: StageCode; readonly jobs: ReadonlyArray<ModelsJob> }>
  readonly rules: ReadonlyArray<CheckedRule>
  /** The keys the worker waits for now, on the page alone; absent when it waits for none. */
  readonly waitingKeys?: ReadonlyArray<WaitingKey>
}

/** Whether the running code uses the job now, by the pipeline's own routes (SPEC-092, "Which jobs a stage uses now"). */
function inUse(job: CheckedJob, check: ModelsCheck): boolean {
  if (job.state !== "configured") return false
  switch (job.job) {
    case "harness_generate":
    case "harness_review":
      return check.routes?.text === "harness"
    case "extract_graph_harness":
      return check.graphHarnessChosen
    case "extract_graph":
      return !check.graphHarnessChosen
    default:
      return true
  }
}

/** The stages of a check, in the table's order. */
export function stagesOf(check: ModelsCheck): ModelsAnswer["stages"] {
  const named = new Set(stageTable.flatMap((entry) => entry.jobs))
  const rows = new Map(check.jobs.map((job) => [job.job, job]))
  const stages: Array<{ stage: StageCode; jobs: Array<ModelsJob> }> = []
  for (const entry of stageTable) {
    const jobs = entry.jobs.flatMap((name) => rows.has(name) ? [rows.get(name)!] : [])
      .map((job) => ({ ...job, inUse: inUse(job, check) }))
    if (jobs.length > 0 || entry.always) stages.push({ stage: entry.stage, jobs })
  }
  const other = check.jobs.filter((job) => !named.has(job.job)).map((job) => ({ ...job, inUse: inUse(job, check) }))
  if (other.length > 0) stages.push({ stage: "other", jobs: other })
  return stages
}

/** What the file's bytes are now: their SHA-256, `missing` when there is no file, `unreadable` when it cannot be read or is over the bound. */
async function digestOf(path: string, privatePolicy = false): Promise<string | "missing" | "unreadable"> {
  let handle
  try {
    if (privatePolicy && (!(await lstat(dirname(path))).isDirectory() || !(await lstat(path)).isFile())) return "unreadable"
    handle = await open(path, privatePolicy ? constants.O_RDONLY | constants.O_NOFOLLOW : "r")
  } catch (error) {
    return (error as NodeJS.ErrnoException).code === "ENOENT" ? "missing" : "unreadable"
  }
  try {
    const buffer = Buffer.alloc(maxConfigBytes + 1)
    const { bytesRead } = await handle.read(buffer, 0, buffer.length, 0)
    if (bytesRead > maxConfigBytes) return "unreadable"
    return createHash("sha256").update(buffer.subarray(0, bytesRead)).digest("hex")
  } catch {
    return "unreadable"
  } finally {
    await handle.close().catch(() => undefined)
  }
}

/** `changedSinceCheck`: the file's bytes now differ from the check's digest; `null` when the check was not of a file. */
export function changedOf(check: ModelsCheck, now: string | "missing" | "unreadable"): boolean | null {
  if (check.origin !== "file") return null
  if (check.sha256 === null) return null
  return now !== check.sha256
}

export function answerOf(
  operationId: string, state: ModelsPageState, now: () => Promise<string | "missing" | "unreadable">
): Promise<ModelsAnswer> {
  const empty = { origin: null, sha256: null, changedSinceCheck: null } as const
  const base = { operationId, layer: null, routes: null, nothingLeaves: null, stages: [], rules: [] } as const
  switch (state.kind) {
    case "not_checked":
      return Promise.resolve({ ...base, state: "not_checked", checkedAt: null, file: empty })
    case "disabled":
      return Promise.resolve({ ...base, state: "disabled", checkedAt: null, file: empty })
    case "check_failed":
      return Promise.resolve({ ...base, state: "check_failed", reason: state.reason,
        ...(state.refusals === undefined ? {} : { refusals: state.refusals }), checkedAt: state.at.toISOString(), file: empty })
    case "read":
      return now().then((digest) => ({
        operationId,
        state: "read" as const,
        checkedAt: state.at.toISOString(),
        file: { origin: state.check.origin, sha256: state.check.sha256, changedSinceCheck: changedOf(state.check, digest) },
        layer: state.check.layer,
        routes: state.check.routes,
        nothingLeaves: state.check.nothingLeaves,
        ...(state.check.localOnly ? { localOnly: true } : {}),
        stages: stagesOf(state.check),
        rules: state.check.leaves
      }))
  }
}

/** The answer with each job's key as the worker sees it now and, for the owner's page, the places of those it waits for. */
export const withKeys = (answer: ModelsAnswer, waiting: ReadonlyArray<WaitingKey> | undefined, places: boolean): ModelsAnswer => ({
  ...answer,
  stages: answer.stages.map((stage) => ({ ...stage, jobs: stage.jobs.map((job) =>
    job.key === null ? job : { ...job, key: { ...job.key, state: keyNow(job.job, job.key.state, waiting) } }) })),
  ...(places && waiting !== undefined && waiting.length > 0 ? { waitingKeys: waiting } : {})
})

export const makeModelsReader = Effect.gen(function*() {
  const check = Option.getOrUndefined(yield* Effect.serviceOption(ModelsPageCheck))
  const health = yield* healthReader
  const dataDir = (yield* CurrentWorkspace).dataDir || (yield* DataDir.dataDir.pipe(Effect.orElseSucceed(() => "")))
  // `realpath(DATA_DIR)`, the path the pipeline's check was given; a directory that cannot be resolved is used as named.
  const real = yield* Effect.promise(() => realpath(dataDir).catch(() => dataDir))
  const worker = (yield* CurrentWorkspace).checkInput?.worker
  const configPath = worker?.config ?? join(real, "models.toml")

  return Effect.fnUntraced(function*(channel: "http" | "mcp") {
    const operationId = randomUUID()
    const state: ModelsPageState = check ? yield* check.latest : { kind: "not_checked" }
    const checked = yield* Effect.promise(() => answerOf(operationId, state, () => digestOf(configPath, worker !== undefined)))
    const waiting = state.kind === "read" ? yield* waitingKeysNow(check?.waitingKeys, operationId) : undefined
    const answer = withKeys(checked, waiting, channel === "http")
    return { ...answer, health: yield* health(channel, check, state, answer) }
  })
})

export const ModelsRoutes = HttpRouter.use(Effect.fnUntraced(function*(router) {
  const read = yield* makeModelsReader
  yield* router.add("GET", "/configuration/models", Effect.suspend(() => {
    return Effect.gen(function*() {
      const answer = yield* read("http")
      const { operationId } = answer
      const jobs = answer.stages.flatMap((stage) => stage.jobs)
      pipelineTrace("ModelsRoutes", "MODELS_PAGE_ANSWERED", {
        operation_id: operationId,
        state: answer.state,
        layer: answer.layer ?? "-",
        stages: answer.stages.length,
        configured: jobs.filter((job) => job.state === "configured").length,
        cloud: jobs.filter((job) => job.state === "configured" && job.locality !== "local").length,
        rules: answer.rules.length,
        changed: answer.file.changedSinceCheck === true
      }, 8)
      return HttpServerResponse.jsonUnsafe(answer, {
        status: 200, headers: { "cache-control": "no-store", "x-operation-id": operationId }
      })
    })
  }))
})).pipe(Layer.provide(LocalOnly.layer))
