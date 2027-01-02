// One workspace, one slot for manual and scheduled graph updates and the Inbox.
// Scheduled runs add a local-only constraint to the same staged process command.
// A status read never starts a run or resets the workspace clock.
//
// - One run at a time. The state is one `Ref`: `idle`, `running` (the run in hand) or `closing` (the server is stopping).
//   `start` judges the availability afresh, then in one `Ref.modify` refuses `already_running` or `host_shutdown`, or takes
//   `running`; the spawn follows in the same uninterruptible step. A run typed in a shell meanwhile is refused by the module's
//   store lock (exit 3), as two shell runs are.
// - The child is spawned as `PipelineProcess.ts` spawns a start step: `node:child_process` `spawn`, `detached` (a process group
//   of its own, so uv and its Python are stopped together), stdout and stderr piped and read to their end. Its stdin is ignored on the
//   direct route; on the Harness route it is a pipe the server never writes or closes, with `KOS_GRAPH_HOST_PIPE=1` in the environment
//   (SPEC-096 Amendment (m), m2.6): the module reads it to its end, and the end is the server's death, which the module answers by ending
//   its pass and itself, so a paid run does not outlive the server.
// - Its stderr is relayed into the server's log through `pipelineStderr` with `graphFields`, which judges a line's fields by key
//   and value form; the module's log contract (no note text, quote or name in any event) is what lets it. The relayed events
//   also move the run's phase and its counts.
// - Its one JSON output line on stdout, read to its end and kept to 256 KiB, gives the counts; the server reconciles them with the exit and note events.
//   When the line is lost, the counts come from the relayed `RUN_FINISHED`.
//
// - Each run gets a key of its own for this workspace's `/mcp` (Access.ts, SPEC-362), in `KOS_GRAPH_MCP_KEY`, also while access keys are
//   off, so that it goes on when they are turned on. It is in the memory of the two processes alone and ends with the run.
//
// - SPEC-101: the run is one of two jobs. `process` is the button's; `apply` is the module's `types apply` for the owner's inbox: the
//   same slot, availability, environment, relay, limits and stop, another command line and another output line. The apply's
//   `by` and `basis` are on its command line (as `--by=` and `--basis=`, so a text that starts with `-` is not an option) and
//   are never logged or answered.
//
// Nothing here holds a path, a URL, a key, a variable's value, note text, a name, an alias, a quote or a proposal's name in an
// answer or in the log: only codes, counts, times and identifiers.
import { Clock, Config, Context, Effect, Layer, MutableRef, Option, Ref, Schema, type Scope } from "effect"
import { spawn, type ChildProcess } from "node:child_process"
import { randomUUID } from "node:crypto"
import { realpath, stat } from "node:fs/promises"
import { isAbsolute, join } from "node:path"
import { setTimeout as delay } from "node:timers/promises"
import { fileURLToPath } from "node:url"
import { openRun } from "./Access.ts"
import { updatePaused } from "./UpdatePause.ts"
import { classOf, retrySettingsFrom } from "./FailureClasses.ts"
import { graphInterval, scheduleGraph, type GraphTimer } from "./GraphSchedule.ts"
import { recordDiagnostic, releaseCommit } from "./OperationsDiagnostics.ts"
import { consecutiveFailureBound, registerService } from "./ServiceControl.ts"
import { countNames, ProcessEvidence, noteEvent, scheduleVerdict } from "./GraphProcessResult.ts"
import * as DataDir from "./DataDir.ts"
import type { ExtractGraphJob } from "./ModelConfigCheck.ts"
import { GraphJobCheck } from "./Pipeline.ts"
import { graphEnvironment } from "./PipelineEnvironment.ts"
import {
  type FieldClassifier, pipelineStderr, rejected, traceFor, type TraceFields
} from "./PipelineProcess.ts"
import { PipelineView, type Availability } from "./PipelineView.ts"
import { CurrentWorkspace, unprovidedWorkspaceId } from "./Workspace.ts"

// ---- What the routes and the page read ---------------------------------------------------------------------------------

/** Why a run is not started: a refusal of `start`, mapped to `409` in one place (GraphRunRoutes.ts). */
export class GraphRunRefused extends Schema.TaggedError<GraphRunRefused>()("GraphRunRefused", {
  reason: Schema.String,
  /** The operation ID of the run in hand, for `already_running`. */
  running: Schema.optionalKey(Schema.String)
}) {}

export type Phase = "starting" | "checking" | "listing" | "processing" | "applying" | "backfilling"

/** What a run does: the button's `process`, or the inbox's `types apply` (SPEC-101). */
export type Job = "process" | "apply"
type Trigger = "manual" | "scheduled"
export type ApplyWay = "no_backfill" | "backfill"

/** The apply job's arguments: `preview` the digest the person was shown, `by` and `basis` as the decision records them. */
export interface ApplyJob {
  readonly kind: "apply"
  readonly preview: string
  readonly way: ApplyWay
  readonly maxCalls?: number
  readonly by: string
  readonly basis: string
}
export type StartJob = { readonly kind: "process" } | ApplyJob

/** Which route answers the extraction requests: the instance's models file chooses (SPEC-089, Amendment 1). */
export type Route = "direct" | "harness"

export interface RunningRun {
  readonly operationId: string
  readonly job: Job
  readonly trigger?: Trigger
  readonly way?: ApplyWay
  readonly route: Route
  readonly startedAt: string
  readonly phase: Phase
  readonly notes: { readonly done: number; readonly unchanged: number; readonly skipped: number; readonly notDone: number }
  readonly ms: number
}

export type Outcome = "done" | "done_with_refusals" | "not_done" | "stopped" | "refused" | "failed"

/** What a Harness run says of its notes, passes and cost (SPEC-096, part 12). Numbers only. */
export interface HarnessFigures {
  /** Notes whose passes ended (relayed `HARNESS_PASSES_DECIDED`), and those that published an answer. */
  readonly notes: number
  readonly published: number
  /** Passes by outcome (relayed `HARNESS_PASS_ENDED`). */
  readonly passes: number
  /** Passes that were drafts (described, with no `changed` on them); the rest of `described` are reviews that changed the answer. */
  readonly drafts: number
  readonly described: number
  readonly unchanged: number
  readonly noOutput: number
  readonly costUsd: number
  readonly costFrom: "line" | "log"
  /** The relayed `HARNESS_REFUSED` reasons with their counts. */
  readonly refused: Readonly<Record<string, number>>
}

export interface LastRun {
  readonly operationId: string
  readonly job: Job
  readonly trigger?: Trigger
  readonly way?: ApplyWay
  /** A `process` or an apply run that stopped early, as the module's line says (`quota_exhausted`, `harness_key_refused`, ...); `not_started` is in the counts. */
  readonly stopped?: string
  readonly route: Route
  readonly harness?: HarnessFigures
  readonly startedAt: string
  readonly finishedAt: string
  readonly outcome: Outcome
  readonly reason?: string
  readonly exitCode: number | null
  /** Numbers only; a count the run did not give is absent. */
  readonly counts?: Readonly<Record<string, number>>
  readonly countsFrom?: "line" | "log"
  readonly skippedReasons?: Readonly<Record<string, number>>
  readonly notDoneReasons?: Readonly<Record<string, number>>
}

export interface GraphStatus {
  readonly available: boolean
  readonly reason?: string
  /** The route the button runs, when the server has a check row; `spendCap` is the Harness route's cap in USD. */
  readonly route?: Route
  readonly spendCap?: number
  readonly running?: RunningRun
  readonly last?: LastRun
}

export class GraphRun extends Context.Service<GraphRun, {
  /** Whether the button is offered, the run in hand and the last finished run, from memory and `stat` calls. */
  readonly status: Effect.Effect<GraphStatus>
  readonly readStatus: (client: "http" | "mcp", operationId: string) => Effect.Effect<GraphStatus>
  /** Starts one run under `operationId` (the button's `process` unless `job` says an apply); fails with `GraphRunRefused` when it does not. */
  readonly start: (operationId: string, job?: StartJob) => Effect.Effect<void, GraphRunRefused>
}>()("knowledge-os/server/GraphRun") {
  static readonly layer = Layer.effect(GraphRun, Effect.gen(function*() {
    const view = yield* PipelineView
    const check = yield* GraphJobCheck
    return yield* make({ ...(yield* settings), availability: view.availability, check: check.latest })
  }))
}

/**
 * What the run takes from the server and its workspace (SPEC-102): the data directory and `GRAPH_DATA_DIR` through `Config`,
 * which a workspace's stack reads as its own, the address of the workspace's own MCP (`<base>/mcp`), and the environment its
 * child is built from.
 */
export const settings = Effect.gen(function*() {
  const dataDir = yield* DataDir.ensured
  const real = yield* Effect.promise(() => realpath(dataDir))
  const disabled = yield* Config.Boolean("PIPELINE_DISABLED").pipe(Config.withDefault(false))
  const port = yield* Config.Port("PORT").pipe(Config.withDefault(defaultPort))
  const graphDataDir = yield* Config.String("GRAPH_DATA_DIR").pipe(Config.withDefault(""))
  const workspace = yield* CurrentWorkspace
  return {
    dataDir: real, graphDataDir, port, pipelineDisabled: disabled || workspace.checkInput !== undefined, base: workspace.base, env: workspace.env, workspace: workspace.id
  } satisfies Partial<GraphRunDeps>
})

/** The graph's folder: `GRAPH_DATA_DIR` as set, else `graph` in the data folder. */
export const graphDirOf = (dataDir: string, graphDataDir: string) => graphDataDir === "" ? join(dataDir, "graph") : graphDataDir

/** `main.ts`'s default for `PORT`. */
export const defaultPort = 8100

// ---- The launch: what the tests replace with a stub --------------------------------------------------------------------

export interface GraphLaunch {
  /** The pipeline module's folder, where its locked environment is. */
  readonly cwd: string
  /** The module's entry file: a regular file here, else the button is `module_missing`. */
  readonly mainPath: string
  /** The absolute path of `apps/graph/src` in this checkout (`PYTHONPATH`). */
  readonly pythonPath: string
  /** The command and its arguments; the server's port and the graph data directory are the caller's. */
  readonly command: (run: {
    readonly data: string
    readonly mcp: string
    readonly operationId: string
    readonly scheduled?: true
    /** The Harness route's cap as written on the command line (`--route harness --spend-cap X`); absent on the direct route. */
    readonly spendCap?: string
  }) => readonly [string, ...Array<string>]
  /** The inbox's `types apply` (SPEC-101); absent: `defaultApplyCommand`. */
  readonly apply?: (run: {
    readonly data: string
    readonly mcp: string
    readonly operationId: string
    readonly preview: string
    readonly way: ApplyWay
    readonly maxCalls?: number
    readonly by: string
    readonly basis: string
    readonly spendCap?: string
  }) => readonly [string, ...Array<string>]
  /** A direct run is stopped after this long. */
  readonly limitMs: number
  /** After `SIGTERM`, the wait before `SIGKILL`, on the direct route. */
  readonly graceMs: number
  /** The Harness route's limit and grace (defaults: `harnessTiming`). */
  readonly harness?: { readonly limitMs: number; readonly graceMs: number }
}

/** A staged note can take 42 minutes and the spend cap, not the clock, is the bound; the grace is time for the container cleanup. */
export const harnessTiming = { limitMs: 240 * 60_000, graceMs: 30_000 } as const

/** The cap as the command line carries it: six decimal places, trailing zeros removed, never an exponent (`0.08`). */
export const spendCapText = (cap: number): string => cap.toFixed(6).replace(/0+$/, "").replace(/\.$/, "")

const graphSource = fileURLToPath(new URL("../../graph/src/", import.meta.url))

/** `types apply` as the module's command takes it (apps/graph/AGENTS.md): `--by=` and `--basis=` as one argument each. */
export const defaultApplyCommand: NonNullable<GraphLaunch["apply"]> = ({ data, mcp, operationId, preview, way, maxCalls, by, basis, spendCap }) => [
  "uv", "run", "--locked", "--no-sync", "--no-env-file", "python", "-B", "-m", "kos_graph", "types", "apply",
  "--data", data, "--mcp", mcp, "--test-lake", "--preview", preview, `--by=${by}`, `--basis=${basis}`,
  ...(way === "no_backfill" ? ["--no-backfill"] : ["--max-calls", String(maxCalls ?? 0)]),
  "--operation-id", operationId, "--log-level", "6",
  ...(spendCap === undefined ? [] : ["--route", "harness", "--spend-cap", spendCap])
]

export const defaultGraphLaunch: GraphLaunch = {
  cwd: fileURLToPath(new URL("../../mdfy-pipeline/", import.meta.url)),
  mainPath: join(graphSource, "kos_graph", "__main__.py"),
  pythonPath: graphSource.replace(/\/$/, ""),
  // The pipeline's interpreter and locked environment, not synced again (its supervisor syncs at every worker start and the
  // button is offered only while that worker is ready), and no dotenv file loaded by uv.
  command: ({ data, mcp, operationId, spendCap, scheduled }) => [
    "uv", "run", "--locked", "--no-sync", "--no-env-file", "python", "-B", "-m", "kos_graph", "process",
    "--data", data, "--mcp", mcp, "--test-lake", "--all", "--passes", "staged", "--operation-id", operationId, "--log-level", "6",
    ...(spendCap === undefined ? [] : ["--route", "harness", "--spend-cap", spendCap]),
    ...(scheduled ? ["--scheduled-local"] : [])
  ],
  limitMs: 120 * 60_000,
  graceMs: 10_000,
  harness: harnessTiming
}

// ---- The relay's classifier --------------------------------------------------------------------------------------------

const integer = /^\d{1,15}$/
const decimal = /^\d{1,9}(?:\.\d{1,9})?$/
const digest = /^(?:sha256:)?[a-f0-9]{64}$/
const uuid = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/
const code = /^[a-z][a-z0-9_.:-]{0,63}$/
const errorClass = /^[A-Za-z][A-Za-z0-9_]{0,63}$/
// A host name or a loopback address: no port, no path.
const hostName = /^(?:[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?|\[?::1\]?)$/
// `charged`, `seconds`, `spend_cap` and `harness_cost` are the Harness route's (SPEC-089, "Log"); the budgets and `note_cap` are SPEC-096's;
// `ceiling_usd` (the spend of a pass's requests booked at their reservation) is its Amendment (g)'s; `share_usd` (a pass's own share, held on
// settled spend) its Amendment (h)'s.
// `allowance` and `allowance_usd` are the USD a provider's subscription allowance was drawn (SPEC-096 amendment (j), j6).
// `held_seconds` (the seconds a reply was held before it was written to the worker, `HARNESS_MODEL_OUTCOME`) is SPEC-104 C12's.
const decimalKeys = new Set(["cost", "cost_usd", "minutes", "charged", "seconds", "spend_cap", "harness_cost",
  "budget_usd", "note_left_usd", "command_left_usd", "note_cap", "ceiling_usd", "share_usd", "allowance", "allowance_usd", "held_seconds"])
// A version is dotted numbers (`0.1.0`, `2.8`), which a code, starting with a letter, is not.
const versionKeys = new Set(["version", "extractor_version", "registry_version", "files_version"])
const version = /^\d{1,6}(?:\.\d{1,6}){0,3}$/
const day = /^\d{4}-\d{2}-\d{2}$/
// `today` is the run's UTC date, `as_of` a history's date, `protocol` the MCP protocol's date (a list of two in `MCP_SERVER_READY`).
const dayKeys = new Set(["today", "as_of", "protocol"])
// An assertion's short key, its first 16 hex digits (`log.short`), and a digest's first 16 hex digits.
const shortKey = /^[a-f0-9]{16}$/
const shortKeys = new Set(["key", "write_key", "winner", "keys", "digest", "sha256", "image", "prompt_sha256"])
// The Harness package's version (`HARNESS_CONFIGURED package=`): dotted numbers with an optional pre-release tag.
const packageVersion = /^\d{1,6}(?:\.\d{1,6}){2}(?:-[a-z]{1,8}(?:\.\d{1,6})?)?$/
// One file of a Harness pass's input and its bytes (`HARNESS_PASS_STARTED files=`): only the names the module gives its input
// files (SPEC-096, part 2), never a note's own file name.
const harnessFile =
  /^(?:REGISTRY\.md|CANDIDATES\.md|KNOWN\.tsv|OTHERS\.tsv|PREVIOUS\.json|REMARKS\.json|note\/(?:SOURCE\.md|FACTS\.json|HEADER_DRAFT\.json)):\d{1,9}$/
// An item remark's place in the answer (`HARNESS_ITEM_REMARK item=`): `items[N]` or `answer`, never an id the agent wrote.
const itemPlace = /^(?:answer|items\[\d{1,5}\])$/
// A registry key as the registry's own rules write it (`REGISTRY_REFUSED key=`): no hyphen, no path, no space.
const registryKey = /^[a-z][a-z0-9_]{0,63}(?:\.[a-z][a-z0-9_]{0,63})?$/
// A store identifier: an inbox entry `P-nnnn`, a registry file `F-n`.
const storeId = /^[A-Z]-\d{1,6}$/
const storeIdKeys = new Set(["entry", "file", "files"])
// A Lake ID that is not a UUID: `system:thing`.
const systemId = /^system:[a-z][a-z0-9_.-]{0,55}$/
const systemIdKeys = new Set(["lake_id", "subject", "object"])
// The Lake client's name: `kos-graph`, or `kos-graph/<run_id>`.
const clientName = new RegExp(`^kos-graph(?:/${uuid.source.slice(1, -1)})?$`)
// A number a projection replaced or added (`PROJECTION_WRITTEN old=`, `new=`): an integer or a decimal, signed (a canonical number may have many digits).
const signedNumber = /^-?\d{1,40}(?:\.\d{1,40})?$/
// A protocol error's code is a signed integer (JSON-RPC), a quota refusal's a code.
const signedInteger = /^-?\d{1,15}$/
// The module's quota sentence exactly as `log.py` writes it (spaces as `_`).
const quotaMessage = "The_model_provider_reports_that_this_account_has_no_credit;_no_further_note_was_read."
// The sentence of an exhausted subscription allowance (SPEC-096 amendment (j), j4), as `log.py` writes it.
const allowanceMessage =
  "The_model_provider_reports_that_the_subscription's_allowance_for_this_period_is_used_up;_it_resets_later;_no_further_note_was_read."
// The keys that may hold a code (SPEC-069, amendment 32, "The relay of the child's log"): the list is complete for every field a
// `log.event` call of `apps/graph/src` writes; `apps/graph/tests/test_graph_run_lines.py` keeps the two in step.
const codeKeys = new Set([
  "action", "class", "code", "command", "doc_type", "document", "fault", "finish", "job", "kind", "layer",
  "live_pass", "locality", "material", "meeting", "mode", "modified", "new", "old", "outcome", "phase", "precision", "provider",
  "reason", "reference_rule", "result", "retry", "role", "scope", "stage", "state", "status", "step", "time_kind",
  "tool", "trigger", "type", "variant", "extractor_version", "registry_version", "version", "root",
  // The Harness route's (SPEC-089, "Log"): `tool_calls` and `child_tool_calls` are `name:count` lists.
  "route", "thinking", "child_tools", "tool_calls", "child_tool_calls", "provider_order", "changed", "design", "header_from",
  // SPEC-096 Amendment (c): why a worker ended (`exit_status` is an unsigned integer and needs no key here).
  "exit_stage", "final_kind", "stderr_cause",
  // SPEC-096 Amendment (g): what bound a pass, and the collection after the host stopped a draft's agent (`kept_parts` is a count).
  "bound", "collect",
  // SPEC-096 amendment (j), j6: the provider's error code of a refusal (`cause`).
  "cause",
  // SPEC-104 C12.5: what became of a reply cut at the output cap (`-`, `retry`, `stop`, `denied_provider`) and whether the worker's socket took the reply (`ok`, `closed`, `-`).
  "withheld", "delivered",
  // T-389: a refused Docker connection (`HARNESS_DOCKER_REFUSED`): `retry` or `stop`, and why a step stopped (`try` is an unsigned integer).
  "next", "why",
  // How a Lake was marked (`TEST_LAKE_MARKED how=`): `new`, `resumed`, `adopted` or `already`.
  "how"
])

// New observations have a closed vocabulary. Apply it before the
// historical classifier can accept e.g. a numeric value under any key.
const observationId = /^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/
const observationIds = new Set(["request_id", "attempt_id", "parent_attempt_id", "winner_id"])
const providerBlocks: Readonly<Record<string, ReadonlySet<string>>> = {
  PROVIDER_REQUESTED: new Set<string>(),
  PROVIDER_DISPATCHED: new Set(["attempt_id", "attempt_kind", "parent_attempt_id", "request"]),
  PROVIDER_FINISHED: new Set(["attempt_id", "provider_outcome", "provider_reason", "http_status", "request"]),
  PROVIDER_CLOSED: new Set(["dispatch_count", "provider_outcome", "provider_reason", "winner_id"])
}
const providerScope = new Set(["provider_stage", "request_id", "attempt", "stage_attempt", "root", "pass"])
const claimMarks = /^[a-z_]{3,40}(?:,[a-z_]{3,40}){0,11}$/
const withheldReasons = new Set(["span_missing", "span_ambiguous", "identity_uncertain", "actor_uncertain", "relationship_uncertain", "date_conflict"])
const providerReasons = new Set([
  "preflight", "budget", "requests", "share", "size", "repeat", "key_refused", "provider_refused", "provider_allowance",
  "timeout", "http_status", "stream_invalid", "stream_cut", "worker_closed", "transport", "unknown",
  "late_reply", "invalid_reply", "scheduled_local_required"
])
const providerOrdinals = new Set(["attempt", "stage_attempt", "root", "pass", "request", "dispatch_count"])
const graphStage = /^(?:single|roots|subtypes|links|second_look|extract|backfill)$/
const headerIds = new Set(["run_id", "operation_id", "run"])

/**
 * Decides, for one `key=value` of a line the module wrote, the value to keep, or `rejected`: by the key and the form of the
 * value, not by a closed list of events. `models` are the names the pipeline's models check listed.
 */
export function graphFields(models: ReadonlySet<string>): FieldClassifier {
  const one = (key: string, value: string): TraceFields[string] | typeof rejected => {
    if (key === "model") return value === "-" || value === "none" || models.has(value) ? value : rejected
    if (key === "host") return hostName.test(value) ? value : rejected
    if (key === "key" && (value === "found" || registryKey.test(value))) return value
    if (integer.test(value)) return Number(value)
    if (decimalKeys.has(key) && decimal.test(value)) return Number(value)
    if (value === "-" || value === "none") return value
    if (value === "true") return true
    if (value === "false") return false
    if (shortKeys.has(key) && shortKey.test(value)) return value
    if (digest.test(value) || uuid.test(value)) return value
    if (versionKeys.has(key) && version.test(value)) return value
    if (dayKeys.has(key) && day.test(value)) return value
    if (storeIdKeys.has(key) && storeId.test(value)) return value
    if (systemIdKeys.has(key) && systemId.test(value)) return value
    if (key === "message") return value === quotaMessage || value === allowanceMessage ? value : rejected
    if (key === "client") return clientName.test(value) ? value : rejected
    if (key === "error_class") return errorClass.test(value) ? value : rejected
    if (key === "code" && signedInteger.test(value)) return Number(value)
    if (key === "package") return packageVersion.test(value) ? value : rejected
    if (key === "files" && harnessFile.test(value)) return value
    if (key === "item") return itemPlace.test(value) ? value : rejected
    if ((key === "old" || key === "new") && (signedNumber.test(value) || day.test(value))) return value
    if (codeKeys.has(key) && code.test(value)) return value
    return rejected
  }
  return (key, value, block) => {
    if (block === "GRAPH_HOLDER_OBSERVED") {
      if (headerIds.has(key)) return uuid.test(value) ? value : rejected
      if (key === "content_id") return digest.test(value) ? value : rejected
      if (key !== "file_id") return rejected
    }
    if (block === "GRAPH_CLAIM_DECISION") {
      if (headerIds.has(key)) return uuid.test(value) ? value : rejected
      if (key === "action") return value === "offered" || value === "withheld" || value === "kept_marked" ? value : rejected
      if (key === "reason") return value === "-" || withheldReasons.has(value) ? value : rejected
      // SPEC-326 B4: the marks the reader put on a kept claim (codes only), the model's modality, the registry key and whether the context span was dropped
      if (key === "marks") return value === "-" || claimMarks.test(value) ? value : rejected
      if (key === "modality") return value === "-" || /^[a-z]{4,16}$/.test(value) ? value : rejected
      if (key === "relation") return registryKey.test(value) ? value : rejected
      if (key === "context_dropped") return value === "true" || value === "false" ? value === "true" : rejected
      return ["claim", "original_claim", "from", "bytes", "quotes_repeated"].includes(key) && integer.test(value) ? Number(value) : rejected
    }
    if (block === "GRAPH_ASSERTION_RESULT") {
      if (headerIds.has(key)) return uuid.test(value) ? value : rejected
      if (key === "batch" || key === "claim") return integer.test(value) ? Number(value) : rejected
      if (key === "key") return value === "-" || shortKey.test(value) ? value : rejected
      if (key === "lake_id") return value === "-" || uuid.test(value) || digest.test(value) ? value : rejected
      if (key === "outcome") return /^(?:recorded|unchanged|refused)$/.test(value) ? value : rejected
      if (key === "action") return /^(?:written|resumed|remade|known|-)$/.test(value) ? value : rejected
      if (key !== "assertion_sha256") return rejected
    }
    if (block !== undefined && (block.startsWith("PROVIDER_") || block === "GRAPH_PROVIDER_GAP")) {
      if (!Object.hasOwn(providerBlocks, block) && block !== "GRAPH_PROVIDER_GAP") return rejected
      if (headerIds.has(key)) return uuid.test(value) ? value : rejected
      if (key === "stage") return graphStage.test(value) ? value : rejected
      if (block === "GRAPH_PROVIDER_GAP") {
        if (key === "pass" && integer.test(value)) return Number(value)
        return key === "reason" && /^(?:malformed|overflow)$/.test(value) ? value : rejected
      }
      if (!providerScope.has(key) && !providerBlocks[block]!.has(key)) return rejected
      if (providerOrdinals.has(key)) return integer.test(value) ? Number(value) : rejected
    }
    if (observationIds.has(key)) return observationId.test(value) ? value : rejected
    if (key === "provider_stage") return value === "graph_direct" || value === "graph_harness" ? value : rejected
    if (key === "attempt_kind") return value === "initial" || value === "retry" ? value : rejected
    if (key === "provider_outcome") return /^(?:ok|refused|failed|timeout|cancelled|cut|unknown)$/.test(value) ? value : rejected
    if (key === "provider_reason") return providerReasons.has(value) ? value : rejected
    if (key === "http_status") return /^[1-5][0-9]{2}$/.test(value) ? Number(value) : rejected
    if (key === "reserved_usd") return decimal.test(value) ? Number(value) : rejected
    if (key === "assertion_sha256") return /^[a-f0-9]{64}$/.test(value) ? value : rejected
    if (key === "file_id") return value === "-" || uuid.test(value) || digest.test(value) ? value : rejected
    if (!value.includes(",")) return one(key, value)
    // A comma-joined list only of values each of which its key accepts; it is kept as the text it was.
    for (const part of value.split(",")) if (part === "" || one(key, part) === rejected) return rejected
    return value
  }
}

// ---- The output line ---------------------------------------------------------------------------------------------------

/** The most a stdout line may hold and still be read. */
export const outputLimit = 256 * 1024

const Count = Schema.optionalKey(Schema.Number)
// Every field is optional: a refused run's line holds only `run_id`, `command`, `outcome`, `reason` and a few others. Fields not
// named here, each proposal's `name` among them, are not decoded and so are never kept, logged or answered.
const OutputLine = Schema.Struct({
  command: Schema.optionalKey(Schema.String), outcome: Schema.optionalKey(Schema.String),
  reason: Schema.optionalKey(Schema.String),
  notes: Count, done: Count, unchanged: Count, skipped: Count, not_done: Count, claims_refused: Count,
  stopped: Schema.optionalKey(Schema.String), not_started: Count, objects_created: Count, aliases_added: Count, claims: Count, refused: Count, assertions_written: Count,
  assertions_known: Count, withdrawn: Count, cost_usd: Count, cost_unknown: Count, proposals_suppressed: Count,
  proposals_existing_type: Count, harness_cost_usd: Count,
  contradictions: Schema.optionalKey(Schema.Array(Schema.Unknown)),
  proposals: Schema.optionalKey(Schema.Array(Schema.Struct({ new: Schema.optionalKey(Schema.Boolean) })))
})
const decodeLine = Schema.decodeUnknownOption(Schema.fromJsonString(OutputLine))

// An apply's line (`types apply`): the release number or null, the fills and the backfills as counts, `stopped` a reason. Fields not named
// here are not decoded and so never kept.
const ApplyLine = Schema.Struct({
  reason: Schema.optionalKey(Schema.String),
  release: Schema.optionalKey(Schema.NullOr(Schema.Number)),
  fills: Schema.optionalKey(Schema.Struct({ runs: Count, new: Count, links: Count })),
  backfills: Schema.optionalKey(Schema.Struct({ done: Count, not_done: Count, requests: Count, cost_usd: Count })),
  claims_refused: Count, not_started: Count,
  stopped: Schema.optionalKey(Schema.String)
})
const decodeApplyLine = Schema.decodeUnknownOption(Schema.fromJsonString(ApplyLine))

export interface ReadApply {
  readonly reason: string | undefined
  readonly counts: Record<string, number>
  readonly stopped: string | undefined
}

/** What the server keeps of an apply's output line, or undefined for a line that is over the limit, not JSON or absent. */
export function readApplyLine(stdout: string, overflowed: boolean): ReadApply | undefined {
  if (overflowed) return undefined
  const text = stdout.split("\n").map((part) => part.trim()).filter((part) => part !== "").at(-1)
  if (text === undefined) return undefined
  const decoded = decodeApplyLine(text)
  if (Option.isNone(decoded)) return undefined
  const line = decoded.value
  const counts: Record<string, number> = {}
  const put = (name: string, value: number | null | undefined) => { if (typeof value === "number") counts[name] = value }
  put("release", line.release)
  put("fillRuns", line.fills?.runs)
  put("fillsNew", line.fills?.new)
  put("fillsLinks", line.fills?.links)
  put("backfillsDone", line.backfills?.done)
  put("backfillsNotDone", line.backfills?.not_done)
  put("backfillRequests", line.backfills?.requests)
  put("costUsd", line.backfills?.cost_usd)
  put("claimsRefused", line.claims_refused)
  put("notStarted", line.not_started)
  return { reason: line.reason, counts, stopped: line.stopped !== undefined && reasonCode.test(line.stopped) ? line.stopped : undefined }
}

const reasonCode = /^[a-z_]{1,40}$/
const safeReason = (text: string | undefined) => text !== undefined && reasonCode.test(text) ? text : "unknown"

export interface ReadLine {
  readonly incomplete?: boolean
  readonly conflicting?: boolean
  readonly reason: string | undefined
  readonly counts: Record<string, number>
  /** Why the run stopped early, when its line says (a reason code). */
  readonly stopped: string | undefined
  /** The Harness route's total cost, rounded to six places by the module. */
  readonly harnessCostUsd: number | undefined
}

/** What the server keeps of the output line, or undefined for a line that is over the limit, not JSON or absent. */
export function readOutputLine(stdout: string, overflowed: boolean): ReadLine | undefined {
  if (overflowed) return undefined
  const parts = stdout.split("\n").map((part) => part.trim()).filter((part) => part !== "")
  const text = parts.pop()
  if (text === undefined) return undefined
  const decoded = decodeLine(text)
  if (Option.isNone(decoded)) return undefined
  const line = decoded.value
  const counts: Record<string, number> = {}
  for (const [name, as] of Object.entries(countNames)) {
    const value = line[name as keyof typeof countNames]
    if (value !== undefined) counts[as] = value
  }
  if (line.cost_usd !== undefined) counts["costUsd"] = line.cost_usd
  if (line.cost_unknown !== undefined) counts["costUnknown"] = line.cost_unknown
  if (line.contradictions !== undefined) counts["contradictions"] = line.contradictions.length
  if (line.proposals !== undefined) {
    counts["proposals"] = line.proposals.length
    counts["proposalsNew"] = line.proposals.filter((each) => each.new === true).length
  }
  return {
    reason: line.reason, counts, harnessCostUsd: line.harness_cost_usd,
    ...(line.outcome !== undefined && line.outcome !== "done" ? { incomplete: true } : {}),
    ...((line.command !== undefined && line.command !== "process") || parts.some((part) => {
      const prior = decodeLine(part)
      return Option.isSome(prior) && prior.value.notes !== undefined
    }) ? { conflicting: true } : {}),
    stopped: line.stopped !== undefined && reasonCode.test(line.stopped) ? line.stopped : undefined
  }
}

// ---- One run -----------------------------------------------------------------------------------------------------------

type Machine =
  | { readonly tag: "idle" }
  | { readonly tag: "running"; readonly run: Run }
  | { readonly tag: "closing"; readonly run: Run | undefined }

interface Run {
  readonly operationId: string
  readonly job: StartJob
  readonly trigger: Trigger
  readonly route: Route
  /** The Harness route's cap in USD, as the command line carries it. */
  readonly spendCap: string | undefined
  readonly graceMs: number
  readonly harness: {
    notes: number
    published: number
    passes: number
    drafts: number
    described: number
    unchanged: number
    noOutput: number
    costLog: number
    readonly refused: Map<string, number>
  }
  readonly startedAt: number
  phase: Phase
  done: number
  unchanged: number
  skipped: number
  notDone: number
  enriched: number
  enrichmentReports: number
  readonly notDoneReasons: Map<string, number>
  readonly evidence: ProcessEvidence
  group: number | undefined
  /** Why this server is stopping the run, once it has begun to. */
  ending: "host_shutdown" | "time_limit" | undefined
  /** Ends the run's access key. */
  forgetKey: () => void
  /** Settled when the run has ended and its outcome is recorded. */
  readonly settled: Promise<void>
  settle: () => void
}

const phaseOrder: ReadonlyArray<Phase> = ["starting", "checking", "listing", "processing"]
const applyPhaseOrder: ReadonlyArray<Phase> = ["starting", "checking", "applying", "backfilling"]

function signalGroup(group: number, signal: NodeJS.Signals | 0) {
  try {
    process.kill(-group, signal)
    return true
  } catch (error) {
    // A group whose last process has exited but is not yet reaped refuses the signal with EPERM on macOS.
    const errno = (error as NodeJS.ErrnoException).code
    if (errno === "ESRCH" || errno === "EPERM") return false
    throw error
  }
}

const isFile = (path: string) => stat(path).then((entry) => entry.isFile(), () => false)

export interface GraphRunDeps {
  /** The data directory, as a real path. */
  readonly dataDir: string
  /** `GRAPH_DATA_DIR` as set, or "" for the default `<DATA_DIR>/graph`. */
  readonly graphDataDir: string
  /** The port the server listens on: the child's `--mcp` is this server's own `/mcp`, under `base`. */
  readonly port: number
  /** The prefix of the workspace's addresses (`/w/<id>`), "" for the default workspace: the child writes into that workspace's Lake. */
  readonly base?: string
  /** The workspace the run belongs to: every line of the run and of its child's relay names it (SPEC-102). */
  readonly workspace?: string
  readonly pipelineDisabled: boolean
  readonly availability: Effect.Effect<Availability>
  /** The `extract_graph` row of the pipeline's last models check and the model names it listed. */
  readonly check: Effect.Effect<{ readonly row: ExtractGraphJob | undefined; readonly models: ReadonlySet<string> }>
  readonly launch?: GraphLaunch
  readonly timer?: GraphTimer
  /** The server's environment, from which the child's is built. */
  readonly env?: NodeJS.ProcessEnv
  /** At most how often the relay reports the lines it dropped: once a minute unless a test says otherwise. */
  readonly relayEveryMs?: number
}

export const make = Effect.fnUntraced(function*(deps: GraphRunDeps): Effect.fn.Return<GraphRun["Service"], never, Scope.Scope> {
  const launch = deps.launch ?? defaultGraphLaunch
  const graphDir = graphDirOf(deps.dataDir, deps.graphDataDir)
  const state = Ref.makeUnsafe<Machine>({ tag: "idle" })
  let last: LastRun | undefined
  let reported: string | undefined
  const log = traceFor(deps.workspace)
  const trace = (block: string, fields: TraceFields, importance = 8) => log("GraphRun", block, fields, importance)

  // ---- availability ---------------------------------------------------------------------------------------------------

  // What the Harness route's cap in the check row says (SPEC-089, Amendment 1): the cap is the switch, and it is read apart from the
  // row's codes, so a row that does not decode never turns a chosen Harness into a silent direct run.
  const routeOf = (row: ExtractGraphJob | undefined): Route => row?.harness?.chosen === true ? "harness" : "direct"

  // The reasons of the Harness route, the first that fails; the server judges the row's codes and the cap, never Docker or the image.
  const judgeHarness = (row: ExtractGraphJob): string | undefined => {
    const harness = row.harness
    if (harness === undefined || !harness.decoded || harness.state !== "configured") return "harness_not_configured"
    if (harness.keySource === "env") return "harness_key_by_variable"
    if (harness.key === "missing" || harness.key === "waiting") return "harness_key_missing"
    if (harness.key === "unsafe") return "key_file_unsafe"
    if (harness.egress === "none") return "harness_egress_none"
    if (row.layer !== "synthetic" && row.layer !== "owner") return "harness_profile_refused"
    const cap = harness.appSpendCap
    if (cap === undefined || cap < 0.000001 || cap > 1) return "spend_cap_invalid"
    return undefined
  }

  // The first reason of the list, or undefined when the button is offered, with the route the check row chooses. Judged from memory and
  // `stat` calls, never by spawning.
  const judge = Effect.gen(function*() {
    const { row, models } = yield* deps.check
    const route = row === undefined ? undefined : routeOf(row)
    const spendCap = route === "harness" ? row?.harness?.appSpendCap : undefined
    const reason = yield* Effect.gen(function*() {
      if (!(yield* Effect.promise(() => isFile(launch.mainPath)))) return "module_missing"
      if (!isAbsolute(graphDir)) return "graph_data_dir_not_absolute"
      if (deps.pipelineDisabled) return "pipeline_disabled"
      if ((yield* deps.availability).state !== "ready") return "pipeline_not_ready"
      if (row === undefined) return "model_not_configured"
      if (row.state !== "configured") return row.reason ?? (row.state === "off" ? "off" : "model_not_configured")
      if (row.keySource === "env") return "key_by_variable"
      if (row.key === "missing" || row.key === "waiting") return "key_missing"
      if (row.key === "unsafe") return "key_file_unsafe"
      if (row.egress === "none") return "egress_none"
      if (route === "harness") {
        const refused = judgeHarness(row)
        if (refused !== undefined) return refused
      }
      if (!(yield* Effect.promise(() => isFile(join(graphDir, "graph.sqlite"))))) return "graph_not_set_up"
      return undefined
    })
    return { reason, route, spendCap, row, models }
  })

  // The answer is logged when the reason, the route or the cap changes, not at every `status`.
  const noteAvailability = (judged: { readonly reason: string | undefined; readonly route: Route | undefined; readonly spendCap: number | undefined }) => {
    const key = `${judged.reason ?? "-"}|${judged.route ?? "-"}|${judged.spendCap ?? "-"}`
    if (key === reported) return
    reported = key
    trace("GRAPH_RUN_AVAILABILITY", {
      available: judged.reason === undefined, reason: judged.reason ?? "-",
      ...(judged.route === undefined ? {} : { route: judged.route }),
      ...(judged.spendCap === undefined ? {} : { spend_cap: judged.spendCap })
    })
  }

  // ---- the run ----------------------------------------------------------------------------------------------------------

  const advance = (run: Run, to: Phase) => {
    const order = run.job.kind === "apply" ? applyPhaseOrder : phaseOrder
    if (order.indexOf(to) <= order.indexOf(run.phase)) return
    run.phase = to
    trace("GRAPH_RUN_PHASE", { operation_id: run.operationId, phase: to }, 6)
  }

  // What a relayed line says of the run: its phase and its counts.
  const observe = (run: Run, block: string, fields: TraceFields) => {
    if (run.job.kind === "apply") {
      // An apply's phases: the checks, then the release and the fills, then the backfill's notes.
      if (block === "RUN_STARTED") advance(run, "checking")
      else if (block === "RELEASE_APPLIED") advance(run, "applying")
      else if (block === "NOTE_RUN_STARTED") advance(run, fields["trigger"] === "backfill" ? "backfilling" : "applying")
      else if (block === "BACKFILL_SELECTED") advance(run, "backfilling")
      return
    }
    run.evidence.observe(block, fields)
    if (block === "RUN_STARTED") advance(run, "checking")
    else if (block === "TEST_LAKE_CONFIRMED") advance(run, "listing")
    else if (block === "NOTE_RUN_STARTED") advance(run, "processing")
    else if (block === "NOTE_RUN_SKIPPED") {
      advance(run, "processing")
      if (fields["reason"] === "unchanged" || fields["reason"] === "epoch_updated") run.unchanged += 1
      else run.skipped += 1
    } else if (block === "NOTE_RUN_FINISHED") {
      if (typeof fields["enriched"] === "number") {
        run.enriched += fields["enriched"]
        run.enrichmentReports += 1
      }
      if (typeof fields["harness_cost"] === "number") run.harness.costLog += fields["harness_cost"]
      if (fields["result"] === "done") run.done += 1
      else if (fields["result"] === "not_done") {
        run.notDone += 1
        const reason = typeof fields["reason"] === "string" && fields["reason"] !== "-" ? fields["reason"] : "unknown"
        run.notDoneReasons.set(reason, (run.notDoneReasons.get(reason) ?? 0) + 1)
      }
    } else if (block === "HARNESS_PASSES_DECIDED" && fields["stage"] === "extract") {
      // One per note run (SPEC-096 part 12, stage `extract` only: a backfill's passes are not the button's notes): `published` is the pass whose answer went on, 0 when none.
      const h = run.harness
      h.notes += 1
      if (typeof fields["published"] === "number" && fields["published"] > 0) h.published += 1
    } else if (block === "HARNESS_PASS_ENDED" && fields["stage"] === "extract") {
      const h = run.harness
      h.passes += 1
      const outcome = fields["outcome"]
      if (outcome === "described") {
        h.described += 1
        if (fields["changed"] === "-") h.drafts += 1
      }
      else if (outcome === "unchanged") h.unchanged += 1
      else h.noOutput += 1
    } else if (block === "HARNESS_REFUSED") {
      const reason = typeof fields["reason"] === "string" && fields["reason"] !== "-" ? fields["reason"] : "unknown"
      run.harness.refused.set(reason, (run.harness.refused.get(reason) ?? 0) + 1)
    }
  }

  const finish = (run: Run, ended: {
    readonly code: number | null
    readonly signal: string | null
    readonly spawnFailed: boolean
    readonly stdout: string
    readonly overflowed: boolean
  }) => {
    run.forgetKey()
    const finishedAt = Date.now()
    const closing = MutableRef.get(state.ref).tag === "closing"
    const applying = run.job.kind === "apply"
    const line = applying ? undefined : readOutputLine(ended.stdout, ended.overflowed)
    const applied = applying ? readApplyLine(ended.stdout, ended.overflowed) : undefined
    const lineReason = applying ? applied?.reason : line?.reason
    let outcome: Outcome
    let reason: string | undefined
    if (closing) [outcome, reason] = ["stopped", "host_shutdown"]
    else if (ended.spawnFailed) [outcome, reason] = ["failed", "spawn_failed"]
    else if (run.ending === "time_limit") [outcome, reason] = ["failed", "time_limit"]
    else {
      switch (ended.code) {
        case 0: outcome = "done"; break
        case 1: outcome = "done_with_refusals"; break
        case 7: outcome = "not_done"; break
        // The module's line names `allowance_exhausted` when the quota that stopped the run was a subscription's allowance (j4, j6).
        case 8: [outcome, reason] = ["stopped", lineReason === "allowance_exhausted" ? "allowance_exhausted" : "quota_exhausted"]; break
        case 3: [outcome, reason] = ["refused", "store_in_use"]; break
        case 2: case 4: case 6: [outcome, reason] = ["refused", safeReason(lineReason)]; break
        case 5: [outcome, reason] = ["failed", safeReason(lineReason)]; break
        default: [outcome, reason] = ["failed", "exited"]
      }
    }
    const processResult = applying ? undefined : run.evidence.finish(line, run, outcome)
    let counts = processResult?.counts
    let countsFrom = processResult?.countsFrom
    const skippedReasons = processResult?.skippedReasons
    if (processResult !== undefined) {
      outcome = processResult.outcome
      reason ??= processResult.reason
    } else if (applied !== undefined && Object.keys(applied.counts).length > 0) {
      counts = { ...applied.counts }
      countsFrom = "line"
    }
    // The sum of the relayed `NOTE_RUN_FINISHED` events' `enriched`, which the output line does not carry.
    if (!applying && (counts?.notes === run.enrichmentReports || run.enriched > 0)) (counts ??= {})["enriched"] = run.enriched
    const notDoneReasons = Object.fromEntries(run.notDoneReasons)
    // The Harness figures: the cost is the output line's, else the sum of the relayed notes' (to eight places, as the log writes it).
    const harness: HarnessFigures | undefined = run.route !== "harness" || applying ? undefined : {
      notes: run.harness.notes, published: run.harness.published, passes: run.harness.passes, drafts: run.harness.drafts, described: run.harness.described,
      unchanged: run.harness.unchanged, noOutput: run.harness.noOutput,
      costUsd: line?.harnessCostUsd ?? Math.round(run.harness.costLog * 1e8) / 1e8,
      costFrom: line?.harnessCostUsd !== undefined ? "line" : "log",
      refused: Object.fromEntries(run.harness.refused)
    }
    const stoppedEarly = applying ? applied?.stopped : processResult?.stopped
    const result: LastRun = {
      operationId: run.operationId,
      job: run.job.kind,
      ...(run.job.kind === "apply" ? { way: run.job.way } : { trigger: run.trigger }),
      ...(stoppedEarly === undefined ? {} : { stopped: stoppedEarly }),
      route: run.route,
      ...(harness === undefined ? {} : { harness }),
      startedAt: new Date(run.startedAt).toISOString(),
      finishedAt: new Date(finishedAt).toISOString(),
      outcome,
      ...(reason === undefined ? {} : { reason }),
      exitCode: ended.code,
      ...(counts === undefined ? {} : { counts }),
      ...(countsFrom === undefined ? {} : { countsFrom }),
      ...(skippedReasons === undefined ? {} : { skippedReasons }),
      ...(Object.keys(notDoneReasons).length === 0 ? {} : { notDoneReasons })
    }
    // SPEC-324, Amendment 1, C2: the schedule's bound judges what happened to the notes, not the process outcome alone.
    const verdict = run.trigger === "scheduled" && run.job.kind === "process" ? scheduleVerdict({
      failedReversible: outcome === "failed" && reason !== undefined && classOf(reason) === "reversible" ? reason : undefined,
      stopped: stoppedEarly,
      notes: counts?.["notes"] ?? run.done + run.notDone + run.unchanged + run.skipped,
      done: counts?.["done"] ?? run.done,
      notDone: counts?.["notDone"] ?? run.notDone,
      notDoneReasons
    }) : undefined
    last = result
    MutableRef.update(state.ref, (machine): Machine => machine.tag === "closing" ? { tag: "closing", run: undefined } : { tag: "idle" })
    const ms = finishedAt - run.startedAt
    trace("GRAPH_RUN_FINISHED", {
      operation_id: run.operationId, job: run.job.kind, trigger: run.trigger, outcome, reason: reason ?? "-", exit_code: ended.code, signal: ended.signal, route: run.route,
      ...(harness === undefined ? {} : { harness_passes: harness.passes, harness_cost: harness.costUsd }),
      ...(run.job.kind === "apply"
        ? {
          way: run.job.way, max_calls: run.job.maxCalls, release: counts?.["release"], fills: counts?.["fillRuns"],
          backfill_requests: counts?.["backfillRequests"], cost_usd: counts?.["costUsd"], stopped: applied?.stopped
        }
        : {
          ...counts, stopped: stoppedEarly, evidence_issue: processResult?.issue,
          ...(verdict === undefined ? {} : { counted: verdict.kind === "count" }),
          ...Object.fromEntries(Object.entries(skippedReasons ?? {}).map(([code, count]) => [`skipped_${code}`, count]))
        }),
      counts_from: countsFrom ?? "-", ms
    }, 9)
    if (verdict !== undefined) {
      if (verdict.kind === "reset") scheduleBound?.record(null)
      else if (verdict.kind === "count" && scheduleBound?.record(verdict.code)) {
        const stopped = scheduleBound.stopped()
        trace("SERVICE_STOPPED_REPEATING", { service: "graph", trigger: "scheduled", code: stopped?.code, failed_runs: stopped?.count }, 10)
        try {
          recordDiagnostic(deps.dataDir, { stage: "graph", code: stopped?.code ?? "unexpected", counts: { failed_runs: stopped?.count ?? 0 }, release: releaseCommit() },
            { maxRecords: scheduleSettings.diagnosticsMaxRecords, maxBytes: scheduleSettings.diagnosticsMaxBytes }, run.operationId)
        } catch {
          trace("DIAGNOSTIC_FAILED", { reason: "unwritable" }, 10)
        }
      }
    }
    if (outcome === "failed" && (reason === "spawn_failed" || reason === "time_limit" || reason === "exited")) {
      trace("GRAPH_RUN_FAILED", { operation_id: run.operationId, reason, exit_code: ended.code, ms }, 10)
    }
    run.settle()
  }

  // Stop the run's group: `SIGTERM`, then `SIGKILL` after the grace; the wait for the group to be gone is the caller's.
  const stopRun = (run: Run, why: "host_shutdown" | "time_limit") => {
    if (run.group === undefined || run.ending !== undefined && why === "time_limit") return
    run.ending ??= why
    trace("GRAPH_RUN_STOPPING", { operation_id: run.operationId, reason: why, launcher_pid: run.group }, 8)
    signalGroup(run.group, "SIGTERM")
    const group = run.group
    setTimeout(() => { signalGroup(group, "SIGKILL") }, run.graceMs).unref()
  }

  // Wait, up to the grace and a little more, for the group to be gone, ending it with `SIGKILL` at the grace.
  const groupGone = async (group: number, graceMs: number) => {
    const started = performance.now()
    let killed = false
    while (signalGroup(group, 0) && performance.now() - started < graceMs + 3_000) {
      if (!killed && performance.now() - started >= graceMs) {
        killed = true
        signalGroup(group, "SIGKILL")
      }
      await delay(20)
    }
  }

  const launchRun = (run: Run, models: ReadonlySet<string>): void => {
    const real = { ...(deps.env ?? process.env) }
    const { env, names } = graphEnvironment(real, {
      pythonPath: launch.pythonPath, configPath: join(deps.dataDir, "models.toml"), harness: run.route === "harness"
    })
    const access = openRun(deps.workspace ?? unprovidedWorkspaceId)
    run.forgetKey = access.forget
    env["KOS_GRAPH_MCP_KEY"] = access.key
    const job = run.job
    const where = { data: graphDir, mcp: `http://127.0.0.1:${deps.port}${deps.base ?? ""}/mcp`, operationId: run.operationId }
    const [command, ...args] = job.kind === "apply"
      ? (launch.apply ?? defaultApplyCommand)({
        ...where, preview: job.preview, way: job.way, by: job.by, basis: job.basis,
        ...(job.maxCalls === undefined ? {} : { maxCalls: job.maxCalls }), ...(run.spendCap === undefined ? {} : { spendCap: run.spendCap })
      })
      : launch.command({ ...where, ...(run.trigger === "scheduled" ? { scheduled: true } : {}), ...(run.spendCap === undefined ? {} : { spendCap: run.spendCap }) })
    let child: ChildProcess
    try {
      // The Harness route's command gets a pipe it holds open for as long as this server lives (m2.6); the direct route's has none.
      const hostPipe = run.route === "harness"
      if (hostPipe) env["KOS_GRAPH_HOST_PIPE"] = "1"
      child = spawn(command, args, { cwd: launch.cwd, detached: true, env, stdio: [hostPipe ? "pipe" : "ignore", "pipe", "pipe"] })
    } catch {
      finish(run, { code: null, signal: null, spawnFailed: true, stdout: "", overflowed: false })
      return
    }
    run.group = child.pid
    // the log names the variables given, never a value
    const startedNames = [...names, "KOS_GRAPH_MCP_KEY", ...(run.route === "harness" ? ["KOS_GRAPH_HOST_PIPE"] : [])]
    child.stdin?.on("error", () => {})   // the module may end before anything is written: nothing is ever written
    trace("GRAPH_RUN_STARTED", {
      operation_id: run.operationId, job: run.job.kind, trigger: run.trigger,
      ...(run.job.kind === "apply" ? { way: run.job.way, max_calls: run.job.maxCalls } : {}), launcher_pid: child.pid, names: `[${startedNames.join(",")}]`, data: deps.graphDataDir === "" ? "default" : "set",
      route: run.route, ...(run.spendCap === undefined ? {} : { spend_cap: Number(run.spendCap) })
    })
    // A line that holds the run's key is dropped, as the pipeline's relay does with its token.
    const relay = pipelineStderr(access.key, (fn, block, fields, importance) => {
      const safe = run.job.kind === "process" ? noteEvent(block, fields) : fields
      log(fn, block, safe, importance)
      observe(run, block, safe)
    }, models, {
      operationId: run.operationId, classify: graphFields(models), ...(deps.relayEveryMs === undefined ? {} : { everyMs: deps.relayEveryMs })
    })
    child.stderr?.on("data", (chunk: Buffer) => relay(chunk))
    // The output line, read to its end; kept to the limit, and a longer one is discarded as it comes.
    let stdout = ""
    let overflowed = false
    child.stdout?.on("data", (chunk: Buffer) => {
      if (overflowed) return
      stdout += chunk.toString("utf8")
      if (stdout.length > outputLimit) {
        overflowed = true
        stdout = ""
      }
    })
    const streamsEnded = Promise.all([child.stdout, child.stderr].map((stream) =>
      stream === null ? Promise.resolve() : new Promise<void>((resolve) => { stream.once("close", () => resolve()) })))
    let over = false
    const limit = setTimeout(() => {
      stopRun(run, "time_limit")
    }, run.route === "harness" ? (launch.harness ?? harnessTiming).limitMs : launch.limitMs)
    child.once("error", () => {
      if (over) return
      over = true
      clearTimeout(limit)
      finish(run, { code: null, signal: null, spawnFailed: true, stdout: "", overflowed: false })
    })
    child.once("exit", (code, signal) => {
      if (over) return
      over = true
      clearTimeout(limit)
      void (async () => {
        // The last of the output is read before the run is judged; a stream held open by a stray process does not wait forever.
        await Promise.race([streamsEnded, delay(2_000)])
        if (run.group !== undefined && run.ending !== undefined) await groupGone(run.group, run.graceMs)
        finish(run, { code, signal, spawnFailed: false, stdout, overflowed })
      })()
    })
  }

  let stopSchedule: (() => void) | undefined
  let scheduleBound: ReturnType<typeof consecutiveFailureBound> | undefined
  let unregisterControl: (() => void) | undefined
  const close = async () => {
    const machine = MutableRef.get(state.ref)
    if (machine.tag === "closing") {
      await machine.run?.settled
      return
    }
    const run = machine.tag === "running" ? machine.run : undefined
    MutableRef.set(state.ref, { tag: "closing", run })
    stopSchedule?.()
    unregisterControl?.()
    trace("GRAPH_SCHEDULE_STOPPED", { trigger: "scheduled", enabled: stopSchedule !== undefined })
    if (run !== undefined) {
      stopRun(run, "host_shutdown")
      await Promise.race([run.settled, delay(run.graceMs + 5_000)])
    }
  }
  const onSignal = () => { void close() }
  process.once("SIGINT", onSignal)
  process.once("SIGTERM", onSignal)
  yield* Effect.addFinalizer(() => Effect.promise(() => {
    process.removeListener("SIGINT", onSignal)
    process.removeListener("SIGTERM", onSignal)
    return close()
  }))

  // ---- the service ---------------------------------------------------------------------------------------------------

  const view = (run: Run): RunningRun => ({
    operationId: run.operationId,
    job: run.job.kind,
    ...(run.job.kind === "apply" ? { way: run.job.way } : { trigger: run.trigger }),
    route: run.route,
    startedAt: new Date(run.startedAt).toISOString(),
    phase: run.phase,
    notes: { done: run.done, unchanged: run.unchanged, skipped: run.skipped, notDone: run.notDone },
    ms: Date.now() - run.startedAt
  })

  const status = Effect.gen(function*() {
    const judged = yield* judge
    noteAvailability(judged)
    const reason = judged.reason
    const machine = MutableRef.get(state.ref)
    const running = machine.tag === "running" ? view(machine.run) : undefined
    return {
      available: reason === undefined,
      ...(reason === undefined ? {} : { reason }),
      ...(judged.route === undefined ? {} : { route: judged.route }),
      ...(judged.spendCap === undefined ? {} : { spendCap: judged.spendCap }),
      ...(running === undefined ? {} : { running }),
      ...(last === undefined ? {} : { last })
    } satisfies GraphStatus
  })

  const admit = Effect.fn("GraphRun.start")(function*(operationId: string, job: StartJob, trigger: Trigger) {
    const refuse = (reason: string, running?: string) => {
      trace("GRAPH_RUN_REFUSED", { operation_id: operationId, trigger, reason, running: running ?? "-" }, 9)
      return new GraphRunRefused({ reason, ...(running === undefined ? {} : { running }) })
    }
    trace("GRAPH_RUN_REQUESTED", { operation_id: operationId, trigger }, 6)
    // A server that is stopping, and a run in hand, are answered first: neither depends on whether the module could start.
    const before = MutableRef.get(state.ref)
    if (before.tag === "closing") return yield* refuse("host_shutdown")
    if (updatePaused()) return yield* refuse("update_in_progress")
    if (before.tag === "running") return yield* refuse("already_running", before.run.operationId)
    const judged = yield* judge
    noteAvailability(judged)
    if (judged.reason !== undefined) return yield* refuse(judged.reason)
    const { row, models } = judged
    if (trigger === "scheduled" && (judged.route !== "direct" || row?.locality !== "local" || row.egress !== "local" ||
      (row.layer !== "synthetic" && row.layer !== "owner") || row.key !== "found" && !(row.key === "none" && row.keySource === "none") ||
      (row.keySource !== "file" && row.keySource !== "keychain" && !(row.key === "none" && row.keySource === "none")))) return yield* refuse("scheduled_local_required")
    const route: Route = judged.route ?? "direct"
    const timing = route === "harness" ? (launch.harness ?? harnessTiming) : launch
    let settle: () => void = () => undefined
    const settled = new Promise<void>((resolve) => { settle = resolve })
    const run: Run = {
      operationId, job, trigger, route, graceMs: timing.graceMs,
      spendCap: route === "harness" && judged.spendCap !== undefined ? spendCapText(judged.spendCap) : undefined,
      harness: { notes: 0, published: 0, passes: 0, drafts: 0, described: 0, unchanged: 0, noOutput: 0, costLog: 0, refused: new Map() },
      startedAt: yield* Clock.currentTimeMillis, phase: "starting", done: 0, unchanged: 0, skipped: 0, notDone: 0, enriched: 0, enrichmentReports: 0,
      notDoneReasons: new Map(), evidence: new ProcessEvidence(), group: undefined, ending: undefined, forgetKey: () => undefined, settled, settle
    }
    // The check and the take are one step, and the spawn follows in the same one.
    const refused = yield* Effect.uninterruptible(Effect.gen(function*() {
      const taken = yield* Ref.modify(state, (machine): readonly [{ readonly reason: string; readonly running?: string } | undefined, Machine] =>
        machine.tag === "idle" ? [undefined, { tag: "running", run }]
          : machine.tag === "running" ? [{ reason: "already_running", running: machine.run.operationId }, machine]
          : [{ reason: "host_shutdown" }, machine])
      if (taken === undefined) launchRun(run, models)
      return taken
    }))
    if (refused !== undefined) return yield* refuse(refused.reason, refused.running)
  })

  const start = (operationId: string, job: StartJob = { kind: "process" }) => admit(operationId, job, "manual")

  // SPEC-324, B2: a schedule whose runs end three times running with the same reversible code stops until it is resumed.
  const scheduleSettings = retrySettingsFrom(deps.env ?? {})
  scheduleBound = consecutiveFailureBound(scheduleSettings.graphConsecutiveFailures)
  const unregister = registerService(deps.workspace ?? "-", "graph", {
    stopped: () => scheduleBound?.stopped() ?? null,
    resume: () => {
      const resumed = scheduleBound?.resume() ?? false
      if (resumed) trace("SERVICE_RESUMED", { service: "graph", trigger: "scheduled" }, 9)
      return resumed
    }
  })
  unregisterControl = unregister

  const schedule = graphInterval(deps.env?.["MEMORY_OS_GRAPH_INTERVAL_MINUTES"], deps.pipelineDisabled)
  trace("GRAPH_SCHEDULE_CONFIGURED", { trigger: "scheduled", ...schedule })
  if (schedule.minutes > 0) {
    const runAdmission = Effect.runPromiseWith(yield* Effect.context<Scope.Scope>())
    stopSchedule = scheduleGraph(schedule.minutes, async () => {
      const operationId = randomUUID()
      trace("GRAPH_SCHEDULE_DUE", { trigger: "scheduled", operation_id: operationId })
      const held = scheduleBound?.stopped()
      if (held) {
        trace("GRAPH_SCHEDULE_HELD", { trigger: "scheduled", operation_id: operationId, reason: "repeating_failure", code: held.code }, 8)
        return
      }
      try {
        // Accepted and refused operations have their own terminal events in the shared path.
        await runAdmission(admit(operationId, { kind: "process" }, "scheduled").pipe(Effect.result))
      } catch {
        trace("GRAPH_SCHEDULE_FAILED", { trigger: "scheduled", operation_id: operationId, reason: "admission_failed" }, 10)
      }
    }, deps.timer)
  }

  const readStatus = (client: "http" | "mcp", operationId: string) => status.pipe(Effect.tap((answer) =>
    Effect.sync(() => trace("GRAPH_RUN_STATUS", {
      operation_id: operationId, client, available: answer.available,
      running: answer.running?.operationId, last: answer.last?.operationId,
      running_trigger: answer.running?.trigger, last_trigger: answer.last?.trigger
    }, 6))))
  return GraphRun.of({ status, readStatus, start })
})
