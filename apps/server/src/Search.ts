// The search module's side of the server (SPEC-063, DEC-063): the second child of the pipeline's supervisor, the
// client of its interface (`apps/search/docs/child-interface.md`), and what keeps the child's index equal to the
// pipeline's notes and the Lake's files.
//
// - The child (`kos-search`, Python, under `apps/search`) is started by `startPipelineProcess` with the options of
//   `searchChild` and `searchLaunch`. It reads nothing of the pipeline or the Lake: everything it indexes is sent here.
// - Reconciliation, at every start of the child and of the pipeline's worker, makes the index hold exactly the notes
//   the pipeline holds. Between reconciliations the follower reads the pipeline's feed (`PipelineView.changes`) and
//   sends each note the feed says was written.
// - Holders: the files that have a content as their current version and are neither gone nor in the trash, from the
//   server's copy of the Lake, are sent when they change.
// - `Search` is what other server code reads: the child's state, how far its index is, and a query. The MCP tool
//   `search` (McpSearch.ts) is its one reader. A composition that does not provide it gets a search that is down.
//
// Every event is in the server's log under function `Search`; a line holds identifiers, counts, digests, sizes and
// reason codes, never a query, note text, a file name, a path or an error's message.
import { LakeStore } from "@knowledge-os/lake/LakeStore"
import * as Queries from "@knowledge-os/lake/queries"
import { Config, Context, Effect, Layer, Schema, Semaphore, type Scope } from "effect"
import { randomUUID } from "node:crypto"
import { fileURLToPath } from "node:url"
import { BlobStore } from "./BlobStore.ts"
import * as DataDir from "./DataDir.ts"
import {
  type Backoff, type ChildKind, type FieldClassifier, type ChildLaunch, type PipelineProcess, type Phase, pipelineTrace, rejected,
  startPipelineProcess, type TraceFields
} from "./PipelineProcess.ts"
import { baseEnvironment, stepEnvironment } from "./PipelineEnvironment.ts"
import { PipelineView } from "./PipelineView.ts"

export const contract = "kos-search/1"

// ---- What other server code reads --------------------------------------------------------------------------------

/** Whether the child can be asked: the supervisor's phase, in the words of `search.state` in the tool's answer. */
export const SearchState = Schema.Union([
  Schema.Struct({ state: Schema.Literal("ready") }),
  Schema.Struct({ state: Schema.Literal("starting") }),
  Schema.Struct({ state: Schema.Literal("down"), reason: Schema.String }),
  Schema.Struct({ state: Schema.Literal("stopping") })
])
export type SearchState = typeof SearchState.Type

/** The index as the server last knew it: the child's counts, and what only the server knows. */
export interface IndexProgress {
  readonly notes: number
  readonly units: number
  readonly pendingVectors: number
  /** Notes the pipeline holds that the child does not index yet. */
  readonly pendingNotes: number
  /** The first reconciliation of this child and this pipeline worker finished and nothing is pending. */
  readonly complete: boolean
}

/** A question for the child, as the tool validated it (the child's own keys are snake case, as in the interface). */
export interface SearchRequest {
  readonly query: string
  readonly limit: number
  readonly unitsPerNote: number
  readonly versions: "current" | "all"
  readonly filters: {
    readonly kinds?: ReadonlyArray<string> | undefined
    readonly docTypes?: ReadonlyArray<string> | undefined
    readonly people?: ReadonlyArray<string> | undefined
    readonly organizations?: ReadonlyArray<string> | undefined
    readonly places?: ReadonlyArray<string> | undefined
    readonly tags?: ReadonlyArray<string> | undefined
    readonly fileIds?: ReadonlyArray<string> | undefined
    readonly contentIds?: ReadonlyArray<string> | undefined
  }
}

export const Engines = Schema.Struct({
  words: Schema.Literals(["used", "no_terms"]),
  exact: Schema.Literals(["used", "no_terms"]),
  vectors: Schema.Literals(["used", "pending", "loading", "not_configured", "timed_out", "unavailable", "failed"]),
  reranker: Schema.Literals(["used", "not_needed", "loading", "not_configured", "timed_out", "unavailable", "failed"])
})

const ChildAnswer = Schema.Struct({
  engines: Engines,
  index: Schema.Struct({ notes: Schema.Int, units: Schema.Int, pendingVectors: Schema.Int }),
  notes: Schema.Array(Schema.Unknown)
})
export type ChildAnswer = typeof ChildAnswer.Type

export class SearchUnavailable extends Schema.TaggedError<SearchUnavailable>()("Search/Unavailable", {
  state: SearchState
}) {}

export class SearchQueryFailed extends Schema.TaggedError<SearchQueryFailed>()("Search/QueryFailed", {
  reason: Schema.String,
  errorClass: Schema.String
}) {}

export interface SearchApi {
  readonly state: Effect.Effect<SearchState>
  readonly progress: Effect.Effect<IndexProgress>
  /** One question to the child under the call's operation ID. */
  readonly query: (operationId: string, request: SearchRequest) => Effect.Effect<ChildAnswer, SearchUnavailable | SearchQueryFailed>
}

const nothing: IndexProgress = { notes: 0, units: 0, pendingVectors: 0, pendingNotes: 0, complete: false }

/** The search a composition without `Search.layer` has: down, and says so. */
const notProvided: SearchApi = {
  state: Effect.succeed({ state: "down", reason: "not_provided" }),
  progress: Effect.succeed(nothing),
  query: () => Effect.fail(new SearchUnavailable({ state: { state: "down", reason: "not_provided" } }))
}

export const Search = Context.Reference<SearchApi>("knowledge-os/server/Search", { defaultValue: () => notProvided })

// ---- The child's own options for the supervisor ------------------------------------------------------------------

const statusBody = Schema.decodeUnknownSync(Schema.Struct({
  contract: Schema.Literal(contract),
  started_at: Schema.optionalKey(Schema.String),
  index_version: Schema.Int,
  cut_version: Schema.Int,
  index: Schema.Struct({ notes: Schema.Int, units: Schema.Int, cards: Schema.Int, pending_vectors: Schema.Int }),
  vectors: Schema.Struct({
    state: Schema.Literals(["not_configured", "loading", "ready", "unavailable", "failed"]),
    reason: Schema.optionalKey(Schema.String),
    provider: Schema.optionalKey(Schema.String),
    model: Schema.optionalKey(Schema.String),
    locality: Schema.optionalKey(Schema.String),
    retry_after_ms: Schema.optionalKey(Schema.Int),
    model_id: Schema.optionalKey(Schema.String),
    dims: Schema.optionalKey(Schema.Int),
    device: Schema.optionalKey(Schema.String)
  }),
  reranker: Schema.optionalKey(Schema.Struct({
    state: Schema.Literals(["not_configured", "loading", "ready", "unavailable", "failed"]),
    reason: Schema.optionalKey(Schema.String),
    provider: Schema.optionalKey(Schema.String),
    model: Schema.optionalKey(Schema.String),
    locality: Schema.optionalKey(Schema.String),
    retry_after_ms: Schema.optionalKey(Schema.Int)
  }))
}))

const operationForm = /^(?:[a-f0-9]{32}|[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12})$/
const searchCounters = new Set([
  "port", "index_notes", "index_units", "index_version", "cut_version", "dims", "load_ms", "count", "pending", "elapsed_ms",
  "units", "cards", "epoch", "from_epoch", "query_chars", "query_terms", "allowed_contents", "words", "exact", "vector",
  "notes", "vector_ms", "contents", "files", "tokens", "documents", "attempt", "retry_after_ms", "embed_ms", "rerank_ms",
  "embed_requests", "rerank_requests", "rerank_documents", "requests", "retries", "reranked", "pending_notes", "sent", "removed", "failed",
  // FILL_STOPPED: how many times one batch was refused before the filler stopped.
  "attempts"
])
const searchCodes = new Set([
  "action", "reason", "offline_flags", "reader", "device", "error_class", "state", "outcome", "trigger",
  // The jobs: their states, who serves them and for what (never where the key is, nor its name's value).
  "job", "purpose", "provider", "locality", "vectors", "reranker", "embed", "rerank", "embed_provider", "embed_locality",
  "rerank_provider", "rerank_locality", "embedding_model",
  // Where the jobs came from (SPEC-067): the models file given or absent, each job's origin (`file`, `env`, `none`, `-`), and
  // each key's state (`found`, the refusal's code, `-`). Never the file's path, the key's source or any name of a key.
  "models_config", "embed_origin", "rerank_origin", "embed_key", "rerank_key"
])
const searchFlags = new Set(["replaced", "timed_out", "retryable"])
// A model's name as a provider gives it: `qwen/qwen3-embedding-8b`, one slash at most, no path, no URL.
// A variant after a colon (`qwen/qwen3-embedding-8b:nitro`) is part of the name.
const modelName = /^(?:-|[A-Za-z0-9][A-Za-z0-9._:-]{0,63}(?:\/[A-Za-z0-9][A-Za-z0-9._:-]{0,63})?)$/
// A host name, or the stand's loopback address with its port: never a scheme, a path or a query.
const hostName = /^(?:-|[A-Za-z0-9](?:[A-Za-z0-9.-]{0,98}[A-Za-z0-9])?(?::\d{1,5})?)$/
// A cost as the provider gives it (`4.8e-07`) or a sum of costs at full float width (`0.0036379999999999997`), at most
// 24 characters, or `-` when the answer gave none.
const costForm = /^(?:-|(?=.{1,24}$)\d{1,3}(?:\.\d{1,22})?(?:e[+-]?\d{1,3})?)$/

/**
 * The fields the search child's lines may carry: identifiers (the operation), digests, counts, codes, flags and the
 * model's identity. A line with any other key, or a value of another form, is dropped whole.
 */
export const searchFields: FieldClassifier = (key, value) => {
  if (key === "operation_id") return operationForm.test(value) ? value : rejected
  if ((key === "digest" || key === "note_sha256") && /^(?:(?:sha256:)?[a-f0-9]{64}|-)$/.test(value)) return value
  if (searchCounters.has(key) && /^\d{1,15}$/.test(value)) return Number(value)
  // The tokens of a call that got no usage in its answer (a failure, a timeout, a hedge's loser) are `-`.
  if (key === "tokens" && value === "-") return value
  if (key === "per_second" && /^\d{1,12}(?:\.\d{1,6})?$/.test(value)) return Number(value)
  // What the query's rerank call held (SPEC-068): the SHA-256 of the candidates' identifiers and of their scores, or `-`.
  if ((key === "rerank_digest" || key === "rerank_score_digest") && /^(?:[a-f0-9]{64}|-)$/.test(value)) return value
  if (key === "model_id" && /^(?:[a-f0-9]{16}|-)$/.test(value)) return value
  // Codes and class names up to 64 characters: the child clamps a reader's refusal code to 40, and a class name is shorter.
  if (searchCodes.has(key) && /^(?:[A-Za-z][A-Za-z0-9_-]{0,63}|-)$/.test(value)) return value
  if ((key === "model" || key === "embed_model" || key === "rerank_model") && modelName.test(value)) return value
  if (key === "host" && hostName.test(value)) return value
  if (key === "upstream" && /^(?:[A-Za-z0-9_]{1,32}|-)$/.test(value)) return value
  if (key === "cost" && costForm.test(value)) return value
  // The HTTP status of a provider call, or what stands for none (`timeout`, `unreachable`, `abandoned`).
  if (key === "status" && /^(?:\d{3}|[a-z_]{1,32}|-)$/.test(value)) return value
  if (searchFlags.has(key) && /^(?:True|False|true|false)$/.test(value)) return value === "True" || value === "true"
  return rejected
}

/**
 * The variables of the host the child is given, each only when set and not empty and passed unchanged: the local weights'
 * folder of each of the two jobs (SPEC-063, "Jobs"; SPEC-067). The jobs and the key come from the instance's models file,
 * which the child reads through `model_config.py`; the server reads neither the file nor a key.
 */
export const searchVariables = ["SEARCH_EMBEDDING_MODEL", "SEARCH_RERANKER_MODEL"] as const

/**
 * The names of the first way of giving search its jobs and its key (SPEC-063): the two job descriptions, the key file's place
 * and the name of the variable that holds the key. They are retired (DEC-067): never passed to any step and never read by the
 * child; each one still set in the server's environment is named, never its value, at each spawn.
 */
export const retiredSearchVariables = ["SEARCH_EMBED_JOB", "SEARCH_RERANK_JOB", "SEARCH_KEY_FILE", "SEARCH_KEY_NAME"] as const

const isSet = (value: string | undefined): value is string => value !== undefined && value !== ""

/**
 * The child's environment, and nothing else of the server's: where it finds programs and its home, the variables of
 * `searchVariables` that are set, and the three flags that keep a model library from the network. No key of any
 * service, no `MEMORY_OS_*`. The token is added for the service alone.
 */
const offlineFlags = {
  HF_HUB_OFFLINE: "1",
  TRANSFORMERS_OFFLINE: "1",
  HF_HUB_DISABLE_TELEMETRY: "1",
  PYTHONDONTWRITEBYTECODE: "1"
} as const

export const searchEnvironment = (source: NodeJS.ProcessEnv): NodeJS.ProcessEnv => ({
  ...(source.PATH === undefined ? {} : { PATH: source.PATH }),
  ...(source.HOME === undefined ? {} : { HOME: source.HOME }),
  ...Object.fromEntries(searchVariables.flatMap((name) => {
    const value = source[name]
    return isSet(value) ? [[name, value]] : []
  })),
  ...offlineFlags
})

export const searchChild: ChildKind = {
  label: "search",
  directory: "search",
  contract,
  tokenVariable: "KOS_SEARCH_TOKEN",
  status: (body) => {
    const status = statusBody(body)
    return {
      startedAt: status.started_at,
      // The child has no model roles of the pipeline's kind.
      models: { text: false, page: false, flag: false },
      trace: {
        index_notes: status.index.notes, index_units: status.index.units, index_version: status.index_version,
        cut_version: status.cut_version, vectors: status.vectors.state,
        ...(status.reranker === undefined ? {} : { reranker: status.reranker.state })
      }
    }
  },
  classify: searchFields,
  // Each step holds what it needs. `sync` takes what the pipeline's install takes (main's `stepEnvironment`: the base, the
  // proxy and certificate names, uv's settings); `prepare` the base and the offline flags; neither holds a `SEARCH_*` name
  // or the models file's path, which reach `serve` alone, with the token.
  steps: ["sync", "migrate", "serve"],
  environment: (step, source, extras) => {
    if (step === "sync") return stepEnvironment("sync", source)
    const env: Record<string, string> = step === "serve" ? {} : { ...baseEnvironment(source), ...offlineFlags }
    if (step === "serve") {
      for (const [name, value] of Object.entries(searchEnvironment(source))) if (value !== undefined) env[name] = value
      // The instance's models file, the same path the pipeline's check and `serve` get; a path where nothing exists is the
      // child's no-file mode.
      if (extras?.configPath !== undefined) env.KOS_MODELS_CONFIG = extras.configPath
      if (extras?.doorToken !== undefined) env[searchChild.tokenVariable] = extras.doorToken
    }
    return { env, names: Object.keys(env).sort() }
  },
  // At each spawn, whether it reaches ready or not: which of the override variables this start was given, never their values;
  // and the retired variables still set, by name.
  onSpawn: (source) => {
    const given = (name: string) => isSet(source[name]) ? "set" : "unset"
    pipelineTrace("Search", "SEARCH_JOBS", {
      operation_id: randomUUID(), embedding_model: given("SEARCH_EMBEDDING_MODEL"), reranker_model: given("SEARCH_RERANKER_MODEL")
    })
    for (const variable of retiredSearchVariables) {
      if (isSet(source[variable])) pipelineTrace("Search", "SEARCH_VARIABLE_RETIRED", { operation_id: randomUUID(), variable }, 9)
    }
  }
}

const moduleDir = fileURLToPath(new URL("../../search/", import.meta.url))

export const searchLaunch: ChildLaunch = {
  cwd: moduleDir,
  sync: ["uv", "sync", "--locked"],
  // `prepare` takes the place of the pipeline's migration: it creates or opens the index (exit 3: in use).
  migrate: (index) => ["uv", "run", "--locked", "--no-sync", "kos-search", "prepare", "--index", index],
  serve: (index) => ["uv", "run", "--locked", "--no-sync", "kos-search", "serve", "--index", index, "--port", "0"],
  // The first sync of this environment downloads torch.
  syncLimitMs: 30 * 60_000,
  migrateLimitMs: 5 * 60_000,
  startupMs: 30_000
}

/** The supervisor of a search the host was told not to run (`SEARCH_DISABLED`): nothing is spawned. */
export function disabledSearchProcess(): PipelineProcess {
  pipelineTrace("Search", "SEARCH_DISABLED", { operation_id: randomUUID(), reason: "disabled" })
  let phase: Phase = { state: "down", reason: "disabled" }
  const serverStartedAt = new Date().toISOString()
  return {
    phase: () => phase,
    health: () => ({ serverStartedAt, workerStartedAt: null, starts: 0, events: [] }),
    close: async () => { phase = { state: "stopping" } }
  }
}

// ---- The client of the child's interface --------------------------------------------------------------------------

class ChildUnreachable extends Schema.TaggedError<ChildUnreachable>()("Search/ChildUnreachable", {
  errorClass: Schema.String
}) {}

interface Child {
  readonly origin: string
  readonly token: string
  readonly generation: number
}

const Outcome = Schema.Literals(["indexed", "unchanged", "epoch_updated"])
const Put = Schema.Struct({ outcome: Outcome })
const Listed = Schema.Struct({
  notes: Schema.Array(Schema.Struct({ content_id: Schema.String, note_content_id: Schema.String, epoch: Schema.Int })),
  next: Schema.NullOr(Schema.String)
})
const systemNow = () => Date.now()

// One request to the child, loopback and bearer token, the operation in its header. The body, when there is one, is JSON.
async function fetchChild(on: Child, method: string, path: string, operationId: string, body: unknown, signal: AbortSignal) {
  const response = await fetch(new URL(path, on.origin), {
    method,
    redirect: "error",
    signal,
    headers: {
      "Authorization": `Bearer ${on.token}`,
      "X-Operation-Id": operationId,
      ...(body === undefined ? {} : { "Content-Type": "application/json" })
    },
    ...(body === undefined ? {} : { body: JSON.stringify(body) })
  })
  const text = await response.text()
  let json: unknown
  try {
    json = JSON.parse(text)
  } catch {
    json = undefined
  }
  return { status: response.status, json }
}

const contentIdForm = /^sha256:[0-9a-f]{64}$/
const hexOf = (contentId: string) => contentId.slice("sha256:".length)
const sameList = (a: ReadonlyArray<string>, b: ReadonlyArray<string>) => a.length === b.length && a.every((value, index) => value === b[index])

const childFilters = (filters: SearchRequest["filters"]) => ({
  ...(filters.kinds === undefined ? {} : { kinds: filters.kinds }),
  ...(filters.docTypes === undefined ? {} : { doc_types: filters.docTypes }),
  ...(filters.people === undefined ? {} : { people: filters.people }),
  ...(filters.organizations === undefined ? {} : { organizations: filters.organizations }),
  ...(filters.places === undefined ? {} : { places: filters.places }),
  ...(filters.tags === undefined ? {} : { tags: filters.tags }),
  ...(filters.fileIds === undefined ? {} : { file_ids: filters.fileIds }),
  ...(filters.contentIds === undefined ? {} : { content_ids: filters.contentIds })
})

/** What the search layer needs, so that a test can give it a fake pipeline and its own child. */
export interface SearchDeps {
  readonly view: Pick<PipelineView["Service"], "availability" | "health" | "items" | "changes" | "note">
  readonly store: LakeStore["Service"]
  readonly dataDir: string
  readonly blobDir: string
  readonly disabled: boolean
  readonly launch?: ChildLaunch
  readonly backoff?: Backoff
  readonly sleep?: (ms: number, signal: AbortSignal) => Promise<void>
  readonly env?: NodeJS.ProcessEnv
  /** How often the pipeline's feed is read: at most 2 s (SPEC-063). */
  readonly followMs?: number
  /** How often the Lake's holders are looked at again, apart from a change the Lake reports. */
  readonly holdersMs?: number
  /** How often the loops look at what changed. */
  readonly tickMs?: number
  readonly now?: () => number
  /** The wait before a note whose sending failed is sent again; it doubles up to a minute. */
  readonly retryMs?: number
}

export const make = Effect.fnUntraced(function*(deps: SearchDeps): Effect.fn.Return<SearchApi, never, Scope.Scope> {
  const followMs = deps.followMs ?? 2_000
  // The Lake's own changes, trash included, reach the loop through the subscription; this look is a fallback.
  const holdersMs = deps.holdersMs ?? 10_000
  const tickMs = deps.tickMs ?? 100
  const clock = deps.now ?? systemNow
  const retryMs = deps.retryMs ?? 2_000
  const trace = (block: string, fields: TraceFields, importance = 8) => pipelineTrace("Search", block, fields, importance)

  let child: Child | undefined
  let generation = 0
  let lastCounts = { notes: 0, units: 0, pendingVectors: 0 }

  // What the server wants indexed and has not sent yet, with when the retry loop may try it (a send in hand removes it).
  const pending = new Map<string, { attempts: number; due: number }>()
  // The Lake's holders as the child last had them from this server.
  const sentHolders = new Map<string, ReadonlyArray<string>>()
  const holdersLock = Semaphore.makeUnsafe(1)
  let baselined = 0
  let holdersFailing = false
  // After a failed send of holders: when to try again, and how long the next wait is.
  let holdersRetryAt = 0
  let holdersDelay = 2_000
  let skippedHolders = 0
  // What the first reconciliation saw: the generation of the child and the pipeline worker's stamp.
  let reconciledKey: string | undefined
  let currentKey: string | undefined
  let attemptDelay = 2_000
  let retryAt = 0
  let feedPosition = 0
  let feedReset = false
  const itemContents = new Map<string, string>()
  let itemsCursor = 0
  let nextFollow = 0
  let holdersDirty = true
  let holdersAt = 0

  const supervisor = deps.disabled ? disabledSearchProcess() : startPipelineProcess({
    dataDir: deps.dataDir,
    blobDir: deps.blobDir,
    child: searchChild,
    launch: deps.launch ?? searchLaunch,
    ...(deps.backoff === undefined ? {} : { backoff: deps.backoff }),
    ...(deps.sleep === undefined ? {} : { sleep: deps.sleep }),
    ...(deps.env === undefined ? {} : { env: deps.env }),
    ready: (ready) => {
      generation += 1
      child = { origin: ready.origin, token: ready.token, generation }
    },
    exited: () => { child = undefined }
  })
  const stop = () => supervisor.close()
  const onSignal = () => { void stop() }
  globalThis.process.once("SIGINT", onSignal)
  globalThis.process.once("SIGTERM", onSignal)
  yield* Effect.addFinalizer(() => Effect.promise(() => {
    globalThis.process.removeListener("SIGINT", onSignal)
    globalThis.process.removeListener("SIGTERM", onSignal)
    return stop()
  }))

  const stateNow = (): SearchState => {
    const phase = supervisor.phase()
    if (phase.state === "ready") return child === undefined ? { state: "starting" } : { state: "ready" }
    return phase
  }

  // ---- calls ----------------------------------------------------------------------------------------------------

  const call = (on: Child, method: string, path: string, operationId: string, body?: unknown, timeoutMs = 120_000) =>
    Effect.tryPromise({
      try: (signal) => fetchChild(on, method, path, operationId, body, AbortSignal.any([signal, AbortSignal.timeout(timeoutMs)])),
      catch: (error) => new ChildUnreachable({ errorClass: error instanceof Error ? error.name : typeof error })
    })

  // The notes the child indexes, by content ID.
  const listIndexed = Effect.fnUntraced(function*(on: Child) {
    const held = new Map<string, { readonly noteContentId: string; readonly epoch: number }>()
    let after: string | null = null
    while (true) {
      const path: string = after === null ? "/v1/notes?limit=1000" : `/v1/notes?limit=1000&after=${encodeURIComponent(after)}`
      const answer = yield* call(on, "GET", path, randomUUID())
      if (answer.status !== 200) return yield* new ChildUnreachable({ errorClass: `status_${answer.status}` })
      const page = yield* Schema.decodeUnknownEffect(Listed)(answer.json).pipe(
        Effect.mapError(() => new ChildUnreachable({ errorClass: "invalid_answer" }))
      )
      for (const entry of page.notes) held.set(entry.content_id, { noteContentId: entry.note_content_id, epoch: entry.epoch })
      if (page.next === null || page.next === after) return held
      after = page.next
    }
  })

  // ---- the Lake's holders ----------------------------------------------------------------------------------------

  // Every content that has a holder, with its holders' file IDs sorted: files that have it as their current version
  // and are neither gone nor in the trash.
  const desiredHolders = () => {
    const found = new Map<string, Array<string>>()
    let skipped = 0
    for (const file of deps.store.run(Queries.allFiles)) {
      if (file.version === null || file.gone) continue
      // The Lake takes any string as a content ID; the child refuses a whole batch for one that is not the app's form.
      if (!contentIdForm.test(file.version.contentId)) {
        skipped += 1
        continue
      }
      if (deps.store.run(Queries.object, file.id)?.trashed !== false) continue
      const held = found.get(file.version.contentId)
      if (held === undefined) found.set(file.version.contentId, [file.id])
      else held.push(file.id)
    }
    for (const files of found.values()) files.sort()
    if (skipped !== skippedHolders) {
      skippedHolders = skipped
      if (skipped > 0) trace("HOLDERS_SKIPPED", { operation_id: randomUUID(), files: skipped, reason: "invalid_content_id" }, 10)
    }
    return found
  }

  // Sends the holders of these contents, a thousand at a time. Gives whether every batch was taken.
  const putHolders = Effect.fnUntraced(function*(on: Child, contents: ReadonlyArray<readonly [string, ReadonlyArray<string>]>) {
    for (let from = 0; from < contents.length; from += 1000) {
      const batch = contents.slice(from, from + 1000)
      const operationId = randomUUID()
      const started = performance.now()
      const answer = yield* call(on, "PUT", "/v1/holders", operationId, {
        contents: batch.map(([contentId, fileIds]) => ({ content_id: contentId, file_ids: fileIds }))
      }).pipe(Effect.result)
      if (answer._tag === "Failure" || answer.success.status !== 200) {
        if (!holdersFailing) {
          trace("HOLDERS_SEND_FAILED", {
            operation_id: operationId, contents: batch.length,
            reason: answer._tag === "Failure" ? "search_unavailable" : "refused",
            ...(answer._tag === "Failure" ? {} : { status: answer.success.status })
          }, 10)
        }
        holdersFailing = true
        holdersRetryAt = clock() + holdersDelay
        holdersDelay = Math.min(holdersDelay * 2, 30_000)
        return false
      }
      holdersFailing = false
      holdersDelay = 2_000
      for (const [contentId, fileIds] of batch) {
        if (fileIds.length === 0) sentHolders.delete(contentId)
        else sentHolders.set(contentId, fileIds)
      }
      trace("HOLDERS_SENT", {
        operation_id: operationId, contents: batch.length,
        files: batch.reduce((total, [, fileIds]) => total + fileIds.length, 0),
        elapsed_ms: Math.round(performance.now() - started)
      })
    }
    return true
  })

  // The holders of every content the Lake or the index knows: an empty list for a content that has none now.
  const sendAllHolders = Effect.fnUntraced(function*(on: Child, indexed?: Iterable<string>) {
    return yield* holdersLock.withPermit(Effect.gen(function*() {
      const known = indexed === undefined ? (yield* listIndexed(on).pipe(Effect.result)) : undefined
      if (known !== undefined && known._tag === "Failure") {
        holdersRetryAt = clock() + holdersDelay
        holdersDelay = Math.min(holdersDelay * 2, 30_000)
        return { ok: false, sent: 0 }
      }
      const desired = desiredHolders()
      const targets = new Set<string>([...desired.keys(), ...sentHolders.keys()])
      for (const contentId of indexed ?? (known !== undefined && known._tag === "Success" ? known.success.keys() : [])) targets.add(contentId)
      const all = [...targets].sort().map((contentId) => [contentId, desired.get(contentId) ?? []] as const)
      sentHolders.clear()
      const ok = yield* putHolders(on, all)
      if (ok && child !== undefined && child.generation === on.generation) baselined = on.generation
      holdersDirty = false
      holdersAt = clock()
      return { ok, sent: ok ? all.length : 0 }
    }))
  })

  // What changed in the Lake since the holders were last sent.
  const sendChangedHolders = Effect.fnUntraced(function*(on: Child) {
    yield* holdersLock.withPermit(Effect.gen(function*() {
      if (baselined !== on.generation) return
      const now = clock()
      if (!holdersDirty && now - holdersAt < holdersMs) return
      holdersDirty = false
      holdersAt = now
      const desired = desiredHolders()
      const changed: Array<readonly [string, ReadonlyArray<string>]> = []
      for (const [contentId, fileIds] of desired) {
        const before = sentHolders.get(contentId)
        if (before === undefined || !sameList(before, fileIds)) changed.push([contentId, fileIds])
      }
      for (const contentId of sentHolders.keys()) if (!desired.has(contentId)) changed.push([contentId, []])
      if (changed.length === 0) return
      const ok = yield* putHolders(on, changed)
      // A failed send is seen again at the next look.
      if (!ok) holdersDirty = true
    }))
  })

  const unsubscribe = deps.store.subscribe(deps.store.live(Queries.allFiles), () => { holdersDirty = true })
  yield* Effect.addFinalizer(() => Effect.sync(unsubscribe))

  // ---- notes ----------------------------------------------------------------------------------------------------

  type Sent =
    | { readonly kind: "sent"; readonly outcome: typeof Outcome.Type }
    | { readonly kind: "failed"; readonly retryable: boolean; readonly unreachable: boolean }
    | { readonly kind: "none" }

  // One content's note, read from the pipeline and put to the child under an operation of its own.
  const sendNote = Effect.fnUntraced(function*(on: Child, contentId: string): Effect.fn.Return<Sent> {
    const operationId = randomUUID()
    const digest = hexOf(contentId)
    const started = performance.now()
    const failed = (reason: string, retryable: boolean, unreachable = false): Sent => {
      trace("NOTE_SEND_FAILED", { operation_id: operationId, digest, reason, retryable }, 10)
      return { kind: "failed", retryable, unreachable }
    }
    const read = yield* deps.view.note(contentId).pipe(Effect.result)
    if (read._tag === "Failure") {
      const error = read.failure
      return error.reason === "note_digest_mismatch" ? failed("note_digest_mismatch", false) : failed("note_unavailable", error.retryable)
    }
    const note = read.success
    // The pipeline has no note for it now: nothing to index.
    if (!note.found) return { kind: "none" }
    const noteContentId = `sha256:${note.sha256}`
    const answer = yield* call(on, "PUT", `/v1/notes/${encodeURIComponent(contentId)}`, operationId, {
      note_content_id: noteContentId, epoch: note.epoch, markdown: note.markdown
    }).pipe(Effect.result)
    if (answer._tag === "Failure") return failed("search_unavailable", true, true)
    const { status, json } = answer.success
    if (status === 503) return failed("search_unavailable", true, true)
    if (status === 409) return failed("note_digest_mismatch", false)
    if (status !== 200) return failed("refused", status >= 500)
    const put = yield* Schema.decodeUnknownEffect(Put)(json).pipe(Effect.result)
    if (put._tag === "Failure") return failed("refused", false)
    trace("NOTE_SENT", {
      operation_id: operationId, digest, epoch: note.epoch, note_sha256: note.sha256, outcome: put.success.outcome,
      elapsed_ms: Math.round(performance.now() - started)
    })
    return { kind: "sent", outcome: put.success.outcome }
  })

  const later = (attempts: number) => clock() + Math.min(retryMs * 2 ** (attempts - 1), 60_000)

  // A send and what it means for the pending set. Gives the result.
  const deliver = Effect.fnUntraced(function*(on: Child, contentId: string) {
    const result = yield* sendNote(on, contentId)
    if (result.kind === "failed" && result.retryable) {
      const before = pending.get(contentId)
      const attempts = (before?.attempts ?? 0) + 1
      pending.set(contentId, { attempts, due: later(attempts) })
    } else {
      pending.delete(contentId)
    }
    return result
  })

  // ---- reconciliation ---------------------------------------------------------------------------------------------

  // Every item the pipeline has, by receipt: the contents with a note, and the item IDs of all.
  const walkItems = Effect.fnUntraced(function*() {
    const notes = new Map<string, { readonly epoch: number; readonly noteContentId: string }>()
    const items = new Map<string, string>()
    let after = 0
    let head: number | undefined
    while (true) {
      const page = yield* deps.view.items({ after, limit: 1000 })
      head ??= page.head
      for (const row of page.rows) {
        if (row.itemId !== null) items.set(row.itemId, row.contentId)
        if (row.note !== null) notes.set(row.contentId, { epoch: row.epoch, noteContentId: `sha256:${row.note.sha256}` })
      }
      if (!page.more) return { notes, items, head, cursor: page.next }
      if (page.next <= after) return yield* new ChildUnreachable({ errorClass: "items_not_advancing" })
      after = page.next
    }
  })

  const reconcile = Effect.fnUntraced(function*(on: Child, trigger: string): Effect.fn.Return<boolean> {
    const operationId = randomUUID()
    const started = performance.now()
    trace("RECONCILE_STARTED", { operation_id: operationId, trigger })
    const stats = { pipeline_notes: 0, indexed_before: 0, sent: 0, epoch_updated: 0, unchanged: 0, removed: 0, failed: 0, holders_sent: 0 }
    const finish = (reason?: string) => {
      trace("RECONCILE_FINISHED", {
        operation_id: operationId, trigger, ...stats, ...(reason === undefined ? {} : { reason }),
        elapsed_ms: Math.round(performance.now() - started)
      }, reason === undefined ? 9 : 10)
      return reason === undefined
    }

    const walk = yield* walkItems().pipe(Effect.result)
    const indexed = yield* listIndexed(on).pipe(Effect.result)
    if (indexed._tag === "Failure") {
      stats.failed += 1
      return finish("search_unavailable")
    }
    const held = indexed.success
    stats.indexed_before = held.size
    // The holders go first: they need nothing of the pipeline, and a note's holders are then in when it arrives.
    const holders = yield* sendAllHolders(on, held.keys())
    stats.holders_sent = holders.sent
    if (walk._tag === "Failure") {
      // No complete view of the pipeline: nothing is removed, and the walk is tried again later.
      stats.failed += 1
      return finish("pipeline_unreadable")
    }
    const { notes, items, head, cursor } = walk.success
    stats.pipeline_notes = notes.size
    itemContents.clear()
    for (const [itemId, contentId] of items) itemContents.set(itemId, contentId)
    itemsCursor = cursor
    // The feed from the head the first page saw: what happened since is read again, which is harmless.
    feedPosition = head ?? feedPosition
    feedReset = false

    // What the index lacks, or holds as another note or run.
    const wanted: Array<string> = []
    pending.clear()
    for (const [contentId, note] of [...notes].sort((a, b) => a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0)) {
      const have = held.get(contentId)
      // An index that holds another note, or the same note of another run, is sent the note.
      if (have === undefined || have.epoch !== note.epoch || have.noteContentId !== note.noteContentId) wanted.push(contentId)
    }
    for (const contentId of wanted) pending.set(contentId, { attempts: 0, due: clock() })
    let aborted = false
    for (const contentId of wanted) {
      if (aborted) break
      const result = yield* deliver(on, contentId)
      if (result.kind === "sent") {
        stats.sent += 1
        if (result.outcome === "epoch_updated") stats.epoch_updated += 1
        if (result.outcome === "unchanged") stats.unchanged += 1
      } else if (result.kind === "failed") {
        stats.failed += 1
        if (result.unreachable) aborted = true
      }
    }
    // A content the pipeline has no note for, after a walk that read everything: removed from the index.
    if (!aborted) {
      for (const contentId of held.keys()) {
        if (notes.has(contentId)) continue
        const operationOfRemoval = randomUUID()
        const removal = yield* call(on, "DELETE", `/v1/notes/${encodeURIComponent(contentId)}`, operationOfRemoval).pipe(Effect.result)
        if (removal._tag === "Failure") {
          stats.failed += 1
          aborted = true
          break
        }
        if (removal.success.status === 200) stats.removed += 1
        else stats.failed += 1
      }
    }
    if (aborted) return finish("search_unavailable")
    return finish()
  })

  // ---- following the feed ---------------------------------------------------------------------------------------

  // Reads the item pages after the last one seen, for an item the map does not know.
  const refreshItems = Effect.fnUntraced(function*() {
    while (true) {
      const page = yield* deps.view.items({ after: itemsCursor, limit: 1000 })
      for (const row of page.rows) if (row.itemId !== null) itemContents.set(row.itemId, row.contentId)
      if (page.next <= itemsCursor) return
      itemsCursor = page.next
      if (!page.more) return
    }
  })

  const follow = Effect.fnUntraced(function*(on: Child) {
    while (true) {
      const feed = yield* deps.view.changes(feedPosition, 200).pipe(Effect.result)
      if (feed._tag === "Failure") return
      const page = feed.success
      // A position that went back is a new store: everything is looked at again.
      if (page.next_event < feedPosition) {
        feedReset = true
        return
      }
      const written = new Set<string>()
      for (const event of page.items) if (event.change === "note_written") written.add(event.item_id)
      if ([...written].some((itemId) => !itemContents.has(itemId))) yield* refreshItems().pipe(Effect.ignore)
      const contents = new Set<string>()
      for (const itemId of written) {
        const contentId = itemContents.get(itemId)
        if (contentId !== undefined) contents.add(contentId)
      }
      for (const contentId of contents) pending.set(contentId, { attempts: 0, due: clock() })
      for (const contentId of contents) {
        const result = yield* deliver(on, contentId)
        if (result.kind === "failed" && result.unreachable) break
      }
      feedPosition = page.next_event
      if (!page.more_items) return
    }
  })

  // The notes whose sending failed, tried again when their time comes.
  const retryDue = Effect.fnUntraced(function*(on: Child) {
    const now = clock()
    for (const [contentId, entry] of [...pending]) {
      if (entry.due > now) continue
      const result = yield* deliver(on, contentId)
      if (result.kind === "failed" && result.unreachable) return
    }
  })

  // ---- the loops --------------------------------------------------------------------------------------------------

  const step = Effect.fnUntraced(function*() {
    const on = child
    if (on === undefined) return
    const [availability, health] = yield* Effect.all([deps.view.availability, deps.view.health])
    const key = `${on.generation}:${health.starts}:${health.workerStartedAt ?? ""}`
    currentKey = key
    if (availability.state !== "ready") return
    const now = clock()
    if (reconciledKey !== key || feedReset) {
      if (now < retryAt) return
      const trigger = feedReset ? "feed_reset" : reconciledKey === undefined || !reconciledKey.startsWith(`${on.generation}:`)
        ? "search_ready"
        : "pipeline_ready"
      const done = yield* reconcile(on, trigger)
      if (done) {
        reconciledKey = key
        attemptDelay = 2_000
        retryAt = 0
        nextFollow = clock() + followMs
      } else {
        retryAt = clock() + attemptDelay
        attemptDelay = Math.min(attemptDelay * 2, 30_000)
      }
      return
    }
    yield* retryDue(on)
    if (now >= nextFollow) {
      nextFollow = now + followMs
      yield* follow(on)
    }
  })

  const unexpected = (where: string) => (cause: unknown) =>
    Effect.sync(() => trace("SEARCH_LOOP_FAILED", {
      operation_id: randomUUID(), reason: where, error_class: String(cause instanceof Error ? cause.constructor.name : typeof cause)
    }, 10))

  const forever = (where: string, work: () => Effect.Effect<void>) =>
    Effect.forever(Effect.sleep(tickMs).pipe(
      Effect.andThen(Effect.suspend(work)),
      Effect.catchCause((cause) => unexpected(where)(cause))
    ))

  yield* Effect.forkScoped(forever("sync", () => step()))
  yield* Effect.forkScoped(forever("holders", () => {
    const on = child
    // After a failed send the loop waits before it asks the child again.
    if (clock() < holdersRetryAt) return Effect.void
    return on === undefined ? Effect.void : baselined !== on.generation ? sendAllHolders(on).pipe(Effect.asVoid) : sendChangedHolders(on)
  }))

  // ---- what is read ----------------------------------------------------------------------------------------------

  const progress = Effect.sync((): IndexProgress => ({
    ...lastCounts,
    pendingNotes: pending.size,
    complete: child !== undefined && reconciledKey !== undefined && reconciledKey === currentKey && pending.size === 0
  }))

  const query: SearchApi["query"] = Effect.fnUntraced(function*(operationId, request) {
    const on = child
    if (on === undefined) return yield* new SearchUnavailable({ state: stateNow() })
    const answer = yield* call(on, "POST", "/v1/search", operationId, {
      query: request.query, limit: request.limit, units_per_note: request.unitsPerNote, versions: request.versions,
      filters: childFilters(request.filters)
    }, 60_000).pipe(Effect.result)
    if (answer._tag === "Failure") {
      return yield* new SearchUnavailable({ state: { state: "down", reason: "unreachable" } })
    }
    const { status, json } = answer.success
    if (status === 503) return yield* new SearchUnavailable({ state: { state: "stopping" } })
    if (status !== 200) return yield* new SearchQueryFailed({ reason: `child_status_${status}`, errorClass: "ChildStatus" })
    const decoded = yield* Schema.decodeUnknownEffect(ChildAnswer)(json).pipe(
      Effect.mapError(() => new SearchQueryFailed({ reason: "invalid_answer", errorClass: "ChildAnswer" }))
    )
    lastCounts = decoded.index
    return decoded
  })

  return { state: Effect.sync(stateNow), progress, query }
})

/**
 * The search of this server: the child under its supervisor, fed from the pipeline and the Lake. `SEARCH_DISABLED=true`
 * starts no child; the weights variables of `searchVariables` pass to the child unchanged when set, and its models file's path with them.
 */
export const layer = Layer.effect(Search, Effect.gen(function*() {
  const view = yield* PipelineView
  const store = yield* LakeStore
  const blobs = yield* BlobStore
  const dataDir = yield* DataDir.ensured
  const disabled = yield* Config.Boolean("SEARCH_DISABLED").pipe(Config.withDefault(false))
  return yield* make({ view, store, dataDir, blobDir: blobs.directory, disabled })
}))
