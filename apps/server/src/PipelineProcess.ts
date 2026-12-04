import { execFile, spawn, type ChildProcess } from "node:child_process"
import { constants as osConstants } from "node:os"
import { randomBytes, randomUUID } from "node:crypto"
import { mkdir, realpath, stat } from "node:fs/promises"
import { dirname, join } from "node:path"
import { setTimeout as delay } from "node:timers/promises"
import { fileURLToPath } from "node:url"
import { promisify } from "node:util"
import { Schema } from "effect"
import { checkOutputLimit, decodeModelConfigCheck } from "./ModelConfigCheck.ts"
import { stepEnvironment, type Step, type StepExtras } from "./PipelineEnvironment.ts"

const ps = promisify(execFile)
const contract = "memory-os-door/2"
const readyLineFor = (expected: string) => Schema.decodeUnknownSync(Schema.Struct({
  ready: Schema.Literal(true),
  url: Schema.String,
  pid: Schema.Int,
  contract: Schema.Literal(expected)
}))
const ModelRoles = Schema.Struct({ text: Schema.Boolean, page: Schema.Boolean, flag: Schema.Literal(false) })
const statusBody = Schema.decodeUnknownSync(Schema.Struct({
  contract: Schema.Literal(contract),
  workers: Schema.Tuple([Schema.Struct({ state: Schema.Literals(["idle", "working"]) })]),
  // When this worker started, on the service's clock.
  started_at: Schema.optionalKey(Schema.String),
  models: ModelRoles
}))

export type TraceFields = Record<string, string | number | boolean | null | undefined>

export function pipelineTrace(fn: string, block: string, fields: TraceFields, importance = 8) {
  // The record's own keys come after the facts: no fact can replace the event's name, time or importance.
  process.stderr.write(JSON.stringify({
    ...fields, timestamp: new Date().toISOString(), importance, function: fn, block
  }) + "\n")
}

// Python and uv share stderr. Accept only the service's trace envelope and known
// fields, and reconstruct the event instead of writing subprocess output verbatim.
const reservedKeys = new Set(["timestamp", "importance", "function", "block", "source", "child_timestamp"])
const childEvent = /^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d{3}) \[IMP:(\d{1,2})\]\[([a-z_]{1,32})\]\[([A-Z_]{1,32})\] (.+?) *$/
const operation = /^(?:[a-f0-9]{32}|[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12})$/
const identifiers = new Set(["operation", "operation_id", "worker_operation", "queued_operation", "reader_operation", "item_id", "unit", "submission_id"])
const digests = new Set(["config_sha256", "request_sha256", "sha256", "verified", "note_sha256", "base_note_sha256", "body_sha256", "unmarked_body_sha256", "model_sha256"])
const counters = new Set([
  "call", "window", "candidates", "sections", "total_sections", "source_characters", "stream_start", "stream_end",
  "claims", "credits", "dropped_claims", "dropped_credits", "grounded_credits", "grounded_claims",
  "split_after", "limit", "fragments", "total_fragments", "chapters", "overview", "outcomes", "signals", "mentions", "concepts",
  "time_cues", "passages", "available_evidence", "cited_evidence", "omitted_evidence", "omitted_concepts",
  "omitted_outcomes", "omitted_optional_fields", "agreement", "proposal", "goal", "action", "open_question",
  "body_bytes", "eligible_bytes", "local_bytes", "eligible_characters", "first_page", "last_page", "spans",
  "level", "first", "last", "records", "record", "final_round", "editorial", "source_review", "agreement_check", "attempt", "catalog_changed", "windows", "reviewed_bytes",
  "chapters_candidates", "overview_candidates", "outcomes_candidates", "reviewed_outcomes_candidates", "concept_support_candidates",
  "anchors", "unique_spans", "field_references", "index_lines", "markdown_bytes", "markdown_lines", "guide_heading_line",
  "after_event", "baseline", "bytes", "bytes_read", "characters", "count", "due", "duration_ms", "epoch", "raw_bytes", "frontmatter_unclosed", "total",
  "event", "extracted_characters", "head", "layer_characters", "ms", "next_event", "not_final", "page",
  "core", "cores", "context_start_ms", "context_end_ms", "elapsed_ms", "end_ms", "end_us", "gap_ms", "pcm_buffer_bytes", "max_asr_input_bytes",
  "recognition_calls", "seam_rereads", "rows", "samples", "segments", "silent_cores", "start_ms", "start_us", "stream", "streams",
  "suppressed", "tail_ms", "transcript_bytes", "vad_suppressed",
  "reached_segments", "shown", "max_shown_row", "longest_shown_ms", "typed_brief", "brief_kind_unmatched",
  "duplicate_rows_dropped", "guide_version", "from_epoch", "facts", "omitted_facts", "facts_offered", "facts_discovered", "facts_chosen", "facts_dropped", "facts_trimmed",
  "facts_cap", "facts_event", "facts_quantity", "facts_requirement", "facts_target", "facts_identity",
  "offered_requirement", "offered_quantity", "offered_event", "offered_target",
  "chosen_requirement", "chosen_quantity", "chosen_event", "chosen_target", "identity_rows", "identity_conflict",
  "identity_dropped", "lines", "line_cuts", "line_candidates", "cap", "longest_line", "part", "passage", "start_byte", "end_byte", "unreviewed_passages", "unreviewed_bytes", "withheld_chapters",
  "withheld_overview", "withheld_outcomes", "withheld_fields", "clipped_ends", "dropped_after_end", "alignments_dropped",
  "pages", "port", "visible_characters", "hidden_characters", "raster_count", "vector_count",
  "raster_ppm", "vector_ppm", "width", "height", "bytes_count", "input_length", "text", "mixed", "scan", "blank", "unread", "model_read", "visual_unread", "queued", "schema_version", "from_version", "to_version", "items", "version", "size_bytes", "status", "wait_seconds",
  // The counters of the five formats (SPEC-022).
  "alt_chunks_omitted", "blocks", "budget", "callouts", "capture_invalid", "captured", "cells", "charts",
  "charts_omitted", "columns", "comments_omitted", "controls_removed", "date_system", "declared_bytes",
  "decoder_stderr_bytes", "decoder_warnings", "diagrams_omitted", "dropped_callouts", "dropped_edges",
  "dropped_labels", "dropped_nodes", "dropped_values", "edges", "embedded_objects_omitted", "entries",
  "equations_omitted", "exif_tags_dropped", "external_relationships", "fields", "first_picture", "formulas",
  "frames_ignored", "groups", "header_footer_parts_omitted", "hidden", "hidden_runs", "hyperlinks", "kept_blocks",
  "kept_candidates", "kept_units", "legend_lines_merged", "legend_rows_unmerged", "long_cells", "max_depth",
  "members", "merge_dropped_claims", "merge_dropped_credits", "merges", "native_bytes", "nodes", "notes",
  "number_lines_merged", "numbered_paragraphs", "omitted_units", "parts", "picture", "pictures", "pictures_missing",
  "pictures_read", "pictures_remote", "pictures_unread", "placements", "quote_irregular", "ragged_rows",
  "reading_ranges", "readings", "records_sampled", "relations", "reused", "score", "sep_line", "sheet", "sheets",
  "slide", "slides", "smartart", "steps", "streamed_parts", "strings", "tables", "text_boxes", "titled",
  "tracked_deletions", "tracked_insertions", "uncompressed_bytes", "units", "values", "warnings", "xml_bytes",
  // The weighing of two older text encodings (SPEC-023); a reading that does not decode has `-`.
  "words_1251", "odd_1251", "words_1252", "odd_1252",
  // The models file's start lines (SPEC-064).
  "config_version", "jobs", "cloud_jobs", "env_overrides", "request_params", "line",
  // The note header that holds everything Enrich knows (SPEC-073): counts of its items and bytes.
  "summary_points", "topics", "dates", "header_bytes", "header_lines", "quoted", "summary_line",
  // Part evidence spans dropped as outside their part (SPEC-076).
  "part_spans_dropped",
  // The decision of the document type (SPEC-071): counts of the pieces of evidence of the meeting claim, never their words,
  // and the rows of the type request that were not sent.
  "meeting_refs", "meeting_refs_dropped", "rows_cut", "evidence_gathering", "evidence_people", "evidence_date"
])
const codes = new Set(["address", "error_class", "kind", "outcome", "reader", "reason", "route", "stage", "step", "worker", "phase", "check", "field", "rule", "child_end", "transport_error", "language", "cause", "block_type", "mode", "role", "recipient",
  // The codes of the five formats (SPEC-022).
  "decision", "delimiter", "description", "fallback", "form", "format", "limit_kind", "main_type", "memory_guard",
  "transcription", "type",
  // The text encodings' basis and the veto on the Windows-1251 reading (SPEC-023).
  "basis", "veto_1251",
  // The models file's start lines (SPEC-064): which job, which provider, where it runs, where its key comes from.
  "job", "provider", "locality", "key_source", "egress", "layer", "same_as",
  // The family of a note header (SPEC-073): compact, speech or pdf.
  "family",
  // The document type as proposed by the model and as decided by code (SPEC-071): both are `doc_type` values.
  "proposed", "decided"
])
const flags = new Set(["final", "more", "recovering", "page_configured", "text_configured", "describe_due", "text_hint", "promoted", "recovered", "voiced", "key_sent", "released"])
// Keys of the five formats whose values have a form of their own (SPEC-022): each is matched in full.
const keyForms: Readonly<Record<string, RegExp>> = {
  declared_matches: /^(?:0|1|none)$/,
  encoding: /^(?:utf-8|utf-8-bom|utf-16-le|utf-16-be|windows-1251|windows-1252)$/,
  media_type: /^(?:[a-z0-9][a-z0-9.+-]{0,60}\/[a-z0-9][a-z0-9.+-]{0,60}|other)$/,
  pixel_mode: /^[A-Za-z0-9;]{1,8}$/,
  state: /^(?:visible|hidden|veryHidden|other)$/,
  // The models file's refusals (SPEC-064): where in the file, and which environment variable.
  config_path: /^[a-z?][a-z0-9_.?[\]]{0,99}$/,
  variable: /^[A-Za-z_][A-Za-z0-9_]{0,63}$/
}
const nullableCounters = new Set(["duration_ms", "previous_epoch", "words_1251", "odd_1251", "words_1252", "odd_1252"])
const versions = new Set(["binding", "ffprobe_version", "ffmpeg_version"])
const mediaFacts: Readonly<Record<string, ReadonlySet<string>>> = {
  container: new Set(["ogg", "wav", "mp3", "mov", "aac", "flac", "matroska"]),
  media_kind: new Set(["audio", "video"]),
  origin: new Set(["format", "stream", "sample_clock", "opus_packet_clock", "file", "env", "built_in"])
}

type Decoded =
  | { readonly event: { readonly fn: string; readonly block: string; readonly fields: TraceFields; readonly importance: number } }
  | { readonly dropped: string }

/** What a classifier answers for a field it does not accept: the whole line is then dropped. */
export const rejected = Symbol("rejected")

/** Decides, for one `key=value` of a relayed line, the value to keep, or `rejected`. */
export type FieldClassifier = (key: string, value: string) => TraceFields[string] | typeof rejected

/** The pipeline's own fields (the sets above); `configuredModels` are the model names a line may carry. */
function pipelineFields(configuredModels: ReadonlySet<string>): FieldClassifier {
  return (key, value) => {
    if (identifiers.has(key) && (operation.test(value) || (key === "item_id" || key === "submission_id") && value === "-")) {
      return value
    } else if (digests.has(key) && /^(?:[a-f0-9]{64}|-)$/.test(value)) {
      return value
    } else if ((counters.has(key) || key === "previous_epoch") && /^\d{1,15}$/.test(value)) {
      return Number(value)
    } else if (nullableCounters.has(key) && (value === "-" || value === "None")) {
      return null
    } else if (versions.has(key) && /^[A-Za-z0-9._+-]{1,80}$/.test(value)) {
      return value
    } else if (Object.hasOwn(mediaFacts, key) && mediaFacts[key]!.has(value)) {
      return value
    } else if (key === "stage" && /^speech_description_(?:authorization|base|discovery|synthesis|packaging|final_identity)$/.test(value)) {
      return value
    } else if (Object.hasOwn(keyForms, key) && keyForms[key]!.test(value)) {
      return value
    } else if (codes.has(key) && /^(?:[A-Za-z][A-Za-z0-9_]{0,29}|-)$/.test(value)) {
      return value
    } else if (key === "model" && /^(?:[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}|-)$/.test(value) &&
        (value === "-" || configuredModels.has(value))) {
      return value
    } else if (flags.has(key) && (value === "True" || value === "False")) {
      return value === "True"
    }
    return rejected
  }
}

/**
 * A line in the trace format is relayed whole or dropped whole. A line that is not in the format at
 * all (uv's own output, a Python warning) gives undefined and is ignored, not counted.
 */
function decodePipelineTrace(line: string, token: string, classify: FieldClassifier): Decoded | undefined {
  const match = childEvent.exec(line)
  if (match === null) return undefined
  const [, timestamp, importance, fn, block, details] = match
  if (timestamp === undefined || importance === undefined || fn === undefined || block === undefined || details === undefined) {
    return undefined
  }
  const dropped = { dropped: block }
  if (line.includes(token)) return dropped
  const fields: TraceFields = { source: "python", child_timestamp: timestamp }
  for (const fact of details.split(" ")) {
    const [key, value, extra] = fact.split("=")
    if (key === undefined || value === undefined || extra !== undefined || reservedKeys.has(key) || Object.hasOwn(fields, key)) {
      return dropped
    }
    const accepted = classify(key, value)
    if (accepted === rejected) return dropped
    fields[key] = accepted
  }
  if (!fields.operation && !fields.operation_id) return dropped
  return { event: { fn, block, fields, importance: Number(importance) } }
}

/** When dropped lines are reported: the first at once, later ones at most once in `everyMs`. */
export interface RelayOptions {
  readonly operationId?: string
  /** The fields a line may carry; the pipeline's own when absent. */
  readonly classify?: FieldClassifier
  readonly everyMs?: number
  readonly now?: () => number
  readonly later?: (run: () => void, ms: number) => void
}

export function pipelineStderr(token: string, write: typeof pipelineTrace = pipelineTrace,
  configuredModels: ReadonlySet<string> = new Set(), relay: RelayOptions = {}) {
  const classify = relay.classify ?? pipelineFields(configuredModels)
  const everyMs = relay.everyMs ?? 60_000
  const now = relay.now ?? (() => Date.now())
  const later = relay.later ?? ((run: () => void, ms: number) => { setTimeout(run, ms).unref() })
  let partial = ""
  let overlong = false
  let held = 0
  let lastBlock = ""
  let lastReport: number | undefined
  let scheduled = false

  // The count of lines dropped since the last report, and the block of the last one: no key and no value.
  const report = () => {
    if (held === 0) return
    write("PipelineProcess", "RELAY_DROPPED", {
      ...(relay.operationId === undefined ? {} : { operation_id: relay.operationId }),
      dropped_lines: held, block: lastBlock
    }, 9)
    held = 0
    lastReport = now()
  }
  const dropOne = (block: string) => {
    held += 1
    lastBlock = block
    if (lastReport === undefined || now() - lastReport >= everyMs) return report()
    if (!scheduled) {
      scheduled = true
      later(() => {
        scheduled = false
        report()
      }, Math.max(0, everyMs - (now() - lastReport)))
    }
  }

  return (chunk: Buffer) => {
    // Invalid Unicode is discarded by the event decoder's ASCII envelope and field checks.
    const lines = chunk.toString("utf8").split("\n")
    for (const [index, part] of lines.entries()) {
      if (partial.length + part.length > 4096) {
        overlong = true
        partial = ""
      }
      if (!overlong) partial += part
      if (index === lines.length - 1) break
      if (!overlong) {
        const decoded = decodePipelineTrace(partial, token, classify)
        if (decoded !== undefined && "event" in decoded) {
          write(decoded.event.fn, decoded.event.block, decoded.event.fields, decoded.event.importance)
        } else if (decoded !== undefined) {
          dropOne(decoded.dropped)
        }
      }
      partial = ""
      overlong = false
    }
  }
}

/** One thing the supervisor did, for a status screen: the last 50 are kept in memory. */
export interface SupervisorEvent {
  readonly at: string
  readonly event: "start_began" | "ready" | "start_failed" | "exited" | "stopping"
  readonly reason?: string
  readonly exitCode?: number | null
  readonly signal?: string | null
  /** Where `signal` came from: Node's report for the process started, or the wrapper's exit status 128 + a signal. */
  readonly signalFrom?: "process" | "exit_code" | null
}

/**
 * Which signal ended a process (SPEC-031), on POSIX only: the worker runs under `uv run`, so a signal that kills it
 * reaches the host as the wrapper's exit status 128 + the signal's number and Node reports no signal. `exitCode` stays
 * the status as received. Node's own report wins; otherwise a status from 129 to 128 + the highest signal number the
 * platform defines names the signal; otherwise none. The service's own statuses are all below 128 (a module test
 * keeps them so), which makes the reading exact. Windows has no such statuses and is not covered.
 */
export function exitReading(code: number | null, signal: NodeJS.Signals | string | null): Pick<SupervisorEvent, "exitCode" | "signal" | "signalFrom"> {
  if (signal !== null) return { exitCode: code, signal, signalFrom: "process" }
  if (code !== null && code > 128) {
    const numbers = Object.values(osConstants.signals)
    if (code <= 128 + Math.max(...numbers)) {
      const name = Object.entries(osConstants.signals).find(([, number]) => number === code - 128)?.[0]
      if (name !== undefined) return { exitCode: code, signal: name, signalFrom: "exit_code" }
    }
  }
  return { exitCode: code, signal: null, signalFrom: null }
}

type ExitKeys = Pick<SupervisorEvent, "exitCode" | "signal" | "signalFrom">

/** The three keys of a process that has not exited, or never spawned. */
const noExit: ExitKeys = { exitCode: null, signal: null, signalFrom: null }

/** How long a failed start waits for the process it started to be seen exiting (not counted in the backoff). */
const EXIT_WAIT_MS = 1_000

/** Whether the pipeline can be asked: what the supervisor is doing now, kept in memory (SPEC-030, N1). */
export type Phase =
  | { readonly state: "starting" }
  | { readonly state: "ready" }
  | { readonly state: "down"; readonly reason: string }
  | { readonly state: "stopping" }

export interface ReadyPipeline {
  readonly origin: string
  readonly token: string
  readonly pid: number
  readonly launcherPid: number
  readonly models: typeof ModelRoles.Type
  readonly startedAt?: string | undefined
}

const moduleDir = fileURLToPath(new URL("../../mdfy-pipeline/", import.meta.url))

// Compare real directory identities along the ancestor chain, including on case-insensitive volumes.
async function contains(parent: string, child: string) {
  const target = await stat(parent, { bigint: true })
  for (let current = child; ; current = dirname(current)) {
    const here = await stat(current, { bigint: true })
    if (here.dev === target.dev && here.ino === target.ino) return true
    if (current === dirname(current)) return false
  }
}

async function ownsProcess(pid: number, group: number, signal: AbortSignal) {
  if (pid <= 0 || pid === process.pid) return false
  const { stdout } = await ps("/bin/ps", ["-o", "pgid=", "-p", String(pid)], { signal, timeout: 2000 })
  return Number(stdout.trim()) === group
}

function signalGroup(group: number, signal: NodeJS.Signals | 0) {
  try {
    process.kill(-group, signal)
    return true
  } catch (error) {
    // A group whose last process has exited but is not yet reaped refuses the signal with EPERM on macOS.
    const code = (error as NodeJS.ErrnoException).code
    if (code === "ESRCH" || code === "EPERM") return false
    throw error
  }
}

/**
 * The last line of what a failed `uv sync` said, for the log: no path, no long token, no control character, at
 * most 160 characters.
 */
export function syncReason(output: string) {
  const line = output.split("\n").map((part) => part.trim()).filter((part) => part !== "").at(-1)
  if (line === undefined) return undefined
  return line
    .replace(/[^\x20-\x7e]/g, "?")
    .replace(/(?:~|\.{0,2})?\/[^\s:'"]*/g, "<path>")
    .replace(/[A-Za-z0-9_\-+=]{32,}/g, "<redacted>")
    .slice(0, 160)
}

/** The commands that start the worker, and how long each step may take. The tests replace them with stubs. */
export interface BaseLaunch {
  readonly cwd: string
  /** The environment sync, before every start (uv: `uv sync --locked`). */
  readonly sync: readonly [string, ...Array<string>]
  /** The service itself (uv: `uv run --locked --no-sync memory-os serve --instance …`). */
  readonly serve: (instance: string) => readonly [string, ...Array<string>]
  /** The store's migration, between the sync and the service (uv: `uv run --locked --no-sync memory-os migrate --instance …`). */
  readonly migrate: (instance: string) => readonly [string, ...Array<string>]
  readonly syncLimitMs: number
  /** The migration's own limit; it reads every stored note once, so it must not count against `startupMs`. */
  readonly migrateLimitMs: number
  /** The window of `serve` alone, from its spawn to a valid status. */
  readonly startupMs: number
  /** How long a failed step waits to see the process it started exit; a test shortens or lengthens it. */
  readonly exitWaitMs?: number
}

/**
 * The pipeline's launch: the base and the models file's check, which the pipeline's start cannot go without (uv: `uv run
 * --locked --no-sync memory-os config check --json --defer-env-keys`) and its own limit. The type keeps both required.
 */
export interface Launch extends BaseLaunch {
  readonly check: readonly [string, ...Array<string>]
  readonly checkLimitMs: number
}

/**
 * A child without the models file's check (the search module) is a base launch and nothing more: it reads the file itself
 * through `model_config.py` (SPEC-067), and the pipeline's own check shows its jobs beside the pipeline's.
 */
export type ChildLaunch = BaseLaunch & { readonly check?: undefined; readonly checkLimitMs?: undefined }

export const defaultLaunch: Launch = {
  cwd: moduleDir,
  // The sync first, then the store's migration, each with a limit of its own, so that neither is cut by the service's
  // 30-second window; then the service without a second sync.
  sync: ["uv", "sync", "--locked"],
  serve: (instance) => ["uv", "run", "--locked", "--no-sync", "memory-os", "serve", "--instance", instance],
  migrate: (instance) => ["uv", "run", "--locked", "--no-sync", "memory-os", "migrate", "--instance", instance],
  check: ["uv", "run", "--locked", "--no-sync", "memory-os", "config", "check", "--json", "--defer-env-keys"],
  syncLimitMs: 10 * 60_000,
  checkLimitMs: 60_000,
  migrateLimitMs: 10 * 60_000,
  startupMs: 30_000
}

/** The wait before a restart: it doubles after each failed start or exit, and returns to the first after a stable run. */
export interface Backoff {
  readonly firstMs: number
  readonly maxMs: number
  readonly stableMs: number
}

export const defaultBackoff: Backoff = { firstMs: 1_000, maxMs: 60_000, stableMs: 10 * 60_000 }

/**
 * What differs between the children this supervisor can run (the pipeline's worker, the search module): where its
 * instance lives under the data directory, its contract and the variable that carries its token, how its status
 * answer is read, which fields of its log lines are relayed, and the environment it is given. The pipeline's values
 * are the defaults; a second child gives its own through `child`.
 */
export interface ChildKind {
  /** Added to the supervisor's own events as `child`, to tell two supervisors apart in one log. */
  readonly label?: string
  /** The instance's directory under the data directory. */
  readonly directory: string
  readonly contract: string
  readonly tokenVariable: string
  /** Reads the child's status answer; throws when it is not the contract's. `trace` is what the log says of it. */
  readonly status: (body: unknown) => {
    readonly startedAt?: string | undefined
    readonly models: typeof ModelRoles.Type
    readonly trace: TraceFields
  }
  /** The fields a relayed line may carry; the pipeline's own when absent. */
  readonly classify?: FieldClassifier
  /**
   * The steps of one start, in order: `sync`, `config_check` (only a child that reads the models file has it), `migrate`
   * (the child's preparation of its store) and `serve`. A child without `config_check` goes from the sync to its
   * preparation and relays through its own classifier alone.
   */
  readonly steps: ReadonlyArray<Step>
  /**
   * The environment of one step, from the host's: a pure function that returns the names it holds with it. The door
   * token reaches `serve` alone, as `extras.doorToken`; the child's kind puts it in its own variable.
   */
  readonly environment: (
    step: Step, source: NodeJS.ProcessEnv, extras?: StepExtras
  ) => { readonly env: Record<string, string>; readonly names: ReadonlyArray<string> }
  /** Called once for each spawn of the service, just before it, with the host's environment; the pipeline's has none. */
  readonly onSpawn?: (source: NodeJS.ProcessEnv) => void
}

export const pipelineChild: ChildKind = {
  directory: "mdfy-pipeline",
  contract,
  tokenVariable: "MEMORY_OS_DOOR_TOKEN",
  status: (body) => {
    const status = statusBody(body)
    return {
      startedAt: status.started_at,
      models: status.models,
      trace: {
        models: Number(status.models.page) + Number(status.models.text),
        page_model: status.models.page, text_model: status.models.text, worker_state: status.workers[0].state
      }
    }
  },
  steps: ["sync", "config_check", "migrate", "serve"],
  // The allow-list of PipelineEnvironment.ts holds no `SEARCH_*` name for any step.
  environment: stepEnvironment
}

/** What the host holds of the worker's supervisor: its phase, and a close that ends it. */
export interface PipelineProcess {
  /** The supervisor's phase, from memory. */
  readonly phase: () => Phase
  /** This server process's start, the current worker's, how many workers it started and the last 50 events. */
  readonly health: () => {
    readonly serverStartedAt: string
    readonly workerStartedAt: string | null
    readonly starts: number
    readonly events: ReadonlyArray<SupervisorEvent>
  }
  readonly close: () => Promise<void>
}

/**
 * The supervisor of a pipeline the host was told not to run (`PIPELINE_DISABLED`): it starts nothing, spawns nothing
 * and waits for nothing. Its phase is `down` with the reason `disabled` for as long as the host runs, and it says so
 * in the log once.
 */
export function disabledPipelineProcess(): PipelineProcess {
  pipelineTrace("PipelineProcess", "PIPELINE_DISABLED", { operation_id: randomUUID(), reason: "disabled" })
  let phase: Phase = { state: "down", reason: "disabled" }
  const serverStartedAt = new Date().toISOString()
  return {
    phase: () => phase,
    health: () => ({ serverStartedAt, workerStartedAt: null, starts: 0, events: [] }),
    close: async () => { phase = { state: "stopping" } }
  }
}

/**
 * The pipeline's worker (no `child`) is started with the pipeline's `Launch`, whose check is required by the type. A
 * child given brings its own kind and a launch that may have no check; the start refuses one whose steps need it.
 */
export type StartLaunch =
  | { readonly child?: undefined; readonly launch?: Launch }
  | { readonly child: ChildKind; readonly launch: Launch | ChildLaunch }

export function startPipelineProcess(options: StartLaunch & {
  readonly dataDir: string
  readonly blobDir: string
  /** The models file's check has been read at a start: whether a page or text job is configured (the queue's document limit). */
  readonly configured?: (modelsConfigured: boolean) => void
  readonly ready: (ready: ReadyPipeline) => void
  /** The worker is gone: it exited after it was ready, or it failed to start. A restart follows. */
  readonly exited: (reason: string) => void
  readonly backoff?: Backoff
  readonly sleep?: (ms: number, signal: AbortSignal) => Promise<void>
  readonly env?: NodeJS.ProcessEnv
  /** The clock that measures how long a worker stayed ready, in milliseconds; a test gives its own. */
  readonly now?: () => number
}): PipelineProcess {
  const now = options.now ?? (() => performance.now())
  const launch: Launch | ChildLaunch = options.launch ?? defaultLaunch
  const kind = options.child ?? pipelineChild
  if (kind.steps.includes("config_check") && launch.check === undefined) throw new Error("a child with a config_check step needs a launch with the check")
  const readyLine = readyLineFor(kind.contract)
  const backoff = options.backoff ?? defaultBackoff
  const sleep = options.sleep ?? ((ms: number, signal: AbortSignal) => delay(ms, undefined, { signal }).then(() => undefined))
  const operationId = randomUUID()
  const stop = new AbortController()
  const trace = (block: string, fields: TraceFields = {}, importance = 8) =>
    pipelineTrace("PipelineProcess", block, {
      operation_id: operationId, ...(kind.label === undefined ? {} : { child: kind.label }), ...fields
    }, importance)
  const groups = new Map<number, Promise<void>>()
  // The process groups that run now: shutdown stops them.
  const live = new Set<number>()
  let stopping = false
  let starts = 0
  // `starting` until the first start ends and again from a ready worker's exit; `down` with the latest failed
  // start's reason through the waits and retries until a start reaches `ready`.
  let phase: Phase = { state: "starting" }
  const serverStartedAt = new Date().toISOString()
  const history: Array<SupervisorEvent> = []
  let workerStartedAt: string | null = null
  const note = (event: SupervisorEvent["event"], more: Omit<SupervisorEvent, "at" | "event"> = {}) => {
    history.push({ at: new Date().toISOString(), event, ...more })
    if (history.length > 50) history.shift()
  }
  let syncDetail: string | undefined

  // Stop one process group the way the host always has: SIGTERM, ten seconds of grace, then SIGKILL.
  const terminate = (group: number, workerPid?: number) => {
    const known = groups.get(group)
    if (known !== undefined) return known
    const done = (async () => {
      const started = performance.now()
      if (signalGroup(group, "SIGTERM")) {
        trace("TERMINATE", { launcher_pid: group, worker_pid: workerPid, signal: "SIGTERM" })
      }
      while (signalGroup(group, 0) && performance.now() - started < 10_000) await delay(25)
      if (signalGroup(group, "SIGKILL")) {
        trace("FORCED_CLEANUP", { launcher_pid: group, worker_pid: workerPid, signal: "SIGKILL" }, 10)
        while (signalGroup(group, 0) && performance.now() - started < 12_000) await delay(25)
      }
      const surviving = signalGroup(group, 0)
      trace(surviving ? "CLEANUP_FAILED" : "TEARDOWN", {
        launcher_pid: group, worker_pid: workerPid,
        elapsed_ms: Math.round(performance.now() - started),
        reason: surviving ? "group_survived" : undefined
      }, surviving ? 10 : 8)
    })().catch(() => trace("CLEANUP_FAILED", { launcher_pid: group, worker_pid: workerPid, reason: "signal_failed" }, 10))
    groups.set(group, done)
    void done.finally(() => groups.delete(group))
    return done
  }

  // One named environment per step, from the child's kind; the names it holds, never a value, go to the log.
  const environment = (step: Step, extras: StepExtras = {}) => {
    const { env, names } = kind.environment(step, options.env ?? process.env, extras)
    trace("STEP_ENVIRONMENT", { step, names: `[${names.join(",")}]` })
    return env
  }

  // Wait up to `EXIT_WAIT_MS` for `seen` (the exit of the process a failed step started), unless the host is stopping.
  const awaitExit = async (seen: Promise<unknown>) => {
    if (stopping || stop.signal.aborted) return
    const cancel = new AbortController()
    await Promise.race([
      seen,
      delay(launch.exitWaitMs ?? EXIT_WAIT_MS, undefined, { signal: AbortSignal.any([stop.signal, cancel.signal]) }).catch(() => undefined)
    ])
    cancel.abort()
  }

  // A start step that must end before the next begins (`uv sync --locked`, then the migration), in a process group of
  // its own, with a limit of its own. Resolves to the reason it failed, or undefined, with the exit of that process (all
  // null when it has not exited by the time of the report or never spawned).
  const runStep = async (step: {
    readonly command: readonly [string, ...Array<string>]
    readonly limitMs: number
    readonly name: "ENVIRONMENT_SYNC" | "CONFIG_CHECK" | "MIGRATE"
    /** The event of a step that ended cleanly. */
    readonly done: "ENVIRONMENT_SYNCED" | "CONFIG_CHECKED" | "MIGRATED"
    readonly env: Record<string, string>
    /** Read the step's stdout (at most `checkOutputLimit` bytes; more fails the step) and return it. */
    readonly capture?: boolean
    readonly failed: string
    readonly timedOut: string
    /** A reason for a particular exit status, where it is not the general one (the migration's 3: instance in use). */
    readonly byStatus?: Readonly<Record<number, string>>
    /** Relay the step's own trace lines (the migration's `MIGRATION_*` events) into the server log, as for `serve`. */
    readonly relay?: boolean
  }): Promise<{ readonly failed: string | undefined; readonly exit: ExitKeys; readonly stdout: string }> => {
    const started = performance.now()
    syncDetail = undefined
    const [command, ...args] = step.command
    const child = spawn(command, args, {
      cwd: launch.cwd, detached: true, env: step.env, stdio: ["ignore", step.capture === true ? "pipe" : "ignore", "pipe"]
    })
    // The last of the tool's own words says why a step failed (a lock that is out of date, no network); only a
    // bounded, cleaned tail is ever logged.
    let tail = ""
    child.stderr?.on("data", (chunk: Buffer) => { tail = (tail + chunk.toString("utf8")).slice(-2_000) })
    // The migration has no token to keep out of the log; the relay's check needs one, so it gets a fresh unused one.
    if (step.relay === true) {
      child.stderr?.on("data", pipelineStderr(randomBytes(32).toString("hex"), pipelineTrace, new Set(), {
        operationId, ...(kind.classify === undefined ? {} : { classify: kind.classify })
      }))
    }
    const group = child.pid
    if (group !== undefined) live.add(group)
    trace(`${step.name}_STARTED`, { launcher_pid: group })
    const limit = AbortSignal.any([stop.signal, AbortSignal.timeout(step.limitMs)])
    let exit: ExitKeys | undefined
    let seenExit: () => void = () => undefined
    const exitSeen = new Promise<void>((resolve) => { seenExit = resolve })
    let output = Buffer.alloc(0)
    let overflowed = false
    // The exit can be seen before the last of the output is read: a clean exit waits for the stream to end.
    const drained = new Promise<void>((resolve) => {
      if (child.stdout === null) return resolve()
      child.stdout.once("close", () => resolve())
    })
    const outcome = await new Promise<string | undefined>((resolve) => {
      const onOutput = (chunk: Buffer) => {
        output = Buffer.concat([output, chunk])
        if (output.length <= checkOutputLimit) return
        // Once: stop reading, say so, and end the step at once; its process is stopped with the group below, without the
        // wait a failed step gives to be seen exiting.
        output = Buffer.alloc(0)
        overflowed = true
        child.stdout?.off("data", onOutput)
        child.stdout?.destroy()
        trace(`${step.name}_OUTPUT_TOO_LONG`, { launcher_pid: group, limit: checkOutputLimit }, 10)
        resolve(step.failed)
      }
      child.stdout?.on("data", onOutput)
      child.once("error", () => resolve(step.failed))
      child.once("exit", (code, signal) => {
        exit = exitReading(code, signal)
        seenExit()
        if (code === 0) return void drained.then(() => resolve(undefined))
        // The models file's check says why in its own relayed lines; the tail of its stderr is not logged.
        syncDetail = step.name === "CONFIG_CHECK" ? undefined : syncReason(tail)
        trace(`${step.name}_EXIT`, { launcher_pid: group, exit_code: code, signal, detail: syncDetail }, 10)
        resolve(code !== null ? step.byStatus?.[code] ?? step.failed : step.failed)
      })
      const cancel = () => resolve(stop.signal.aborted ? "stopped" : step.timedOut)
      if (limit.aborted) cancel()
      else limit.addEventListener("abort", cancel, { once: true })
    })
    // A step that failed without its exit seen yet (a limit reached, a process still running) gets a moment to be
    // seen exiting, before the host's own termination of it, which is part of the stop and is not recorded.
    if (outcome !== undefined && exit === undefined && group !== undefined && !overflowed) await awaitExit(exitSeen)
    // What the report says is fixed here, before the host ends the process itself.
    const reported: ExitKeys = exit ?? noExit
    if (group !== undefined) {
      // A step that ended cleanly has nothing left to stop.
      if (outcome !== undefined) await terminate(group)
      live.delete(group)
    }
    if (outcome === undefined) {
      trace(step.done, { launcher_pid: group, elapsed_ms: Math.round(performance.now() - started) })
    }
    return { failed: outcome, exit: reported, stdout: output.toString("utf8") }
  }

  const syncEnvironment = () => runStep({
    command: launch.sync, limitMs: launch.syncLimitMs, name: "ENVIRONMENT_SYNC", done: "ENVIRONMENT_SYNCED", env: environment("sync"),
    failed: "environment_sync_failed", timedOut: "environment_sync_failed"
  })

  // One start of the service. Resolves to how long it was ready (undefined when it never was).
  const startService = async (): Promise<number | undefined> => {
    // The window of `serve` alone: it opens after the migration, which has its own limit.
    let startup: AbortSignal = stop.signal
    const token = randomBytes(32).toString("hex")
    let group: number | undefined
    let workerPid: number | undefined
    let ready = false
    let readyAt: number | undefined
    let reason = "instance_setup_failed"
    let exitedWith: ExitKeys | undefined
    let exitedSeen: Promise<unknown> | undefined
    // The model names the relay may show: what the check of this start said, none before it.
    let models: ReadonlySet<string> = new Set()
    try {
      const instancePath = join(await realpath(options.dataDir), kind.directory)
      const blobDir = await realpath(options.blobDir)
      // Resolve before creation to catch a blob store that owns the proposed instance path.
      const parent = dirname(instancePath)
      if (await contains(blobDir, parent)) {
        reason = "overlapping_storage"
        throw new Error(reason)
      }
      await mkdir(instancePath, { recursive: true })
      const instance = await realpath(instancePath)
      if (await contains(blobDir, instance) || await contains(instance, blobDir)) {
        reason = "overlapping_storage"
        throw new Error(reason)
      }
      startup.throwIfAborted()
      // What the models file says, read by the pipeline itself (SPEC-064): exit 2 is a refusal of the file, which the
      // step's relayed stderr has already named; any other failure, or an answer that is not the one JSON object, is
      // `model_config_check_failed`. The host never parses the file and never resolves a key.
      const configPath = join(await realpath(options.dataDir), "models.toml")
      // A child without the step (the search module reads the file itself, through `model_config.py`) goes straight to its
      // preparation; both children get the same `configPath`.
      let envNames: ReadonlyArray<string> = []
      if (kind.steps.includes("config_check")) {
        const checking = await runStep({
          command: launch.check as NonNullable<typeof launch.check>, limitMs: launch.checkLimitMs ?? 0, name: "CONFIG_CHECK", done: "CONFIG_CHECKED",
          env: environment("config_check", { configPath }), capture: true,
          failed: "model_config_check_failed", timedOut: "model_config_check_failed", byStatus: { 2: "invalid_model_config" }, relay: true
        })
        if (checking.failed !== undefined) {
          reason = checking.failed
          exitedWith = checking.exit
          throw new Error(reason)
        }
        const checked = decodeModelConfigCheck(checking.stdout)
        if (checked === undefined) {
          reason = "model_config_check_failed"
          trace("CONFIG_CHECK_INVALID", { reason }, 10)
          throw new Error(reason)
        }
        models = checked.models
        options.configured?.(checked.modelsConfigured)
        envNames = checked.envNames
        // A key the file refers to by name must be in this server's environment before `serve` is spawned (names only).
        const hostEnvironment = options.env ?? process.env
        const missing = checked.envNames.find((name) => (hostEnvironment[name] ?? "") === "")
        if (missing !== undefined) {
          reason = "invalid_model_config"
          trace("MODEL_CONFIG_REFUSED", { reason: "key_missing", variable: missing }, 10)
          throw new Error(reason)
        }
      }
      // The store's migration, outside the service's window. A failure or timeout is this start's failure, with the
      // exit of the migrate process.
      const migration = await runStep({
        command: launch.migrate(instance), limitMs: launch.migrateLimitMs, name: "MIGRATE", done: "MIGRATED", env: environment("migrate"),
        failed: "migration_failed", timedOut: "migration_timeout", byStatus: { 3: "instance_in_use" }, relay: true
      })
      if (migration.failed !== undefined) {
        reason = migration.failed
        exitedWith = migration.exit
        throw new Error(reason)
      }
      startup = AbortSignal.any([stop.signal, AbortSignal.timeout(launch.startupMs)])
      reason = "spawn_failed"
      // A separate POSIX process group lets us stop both uv and its Python descendants.
      const [command, ...args] = launch.serve(instance)
      const child: ChildProcess = spawn(command, args, {
        cwd: launch.cwd,
        detached: true,
        env: environment("serve", { configPath, doorToken: token, envNames }),
        stdio: ["ignore", "pipe", "pipe"]
      })
      group = child.pid
      if (group !== undefined) live.add(group)
      kind.onSpawn?.(options.env ?? process.env)
      trace("SPAWN", { launcher_pid: group })
      const exited = new Promise<string>((resolve) => {
        child.once("error", () => resolve("spawn_failed"))
        child.once("exit", (code, signal) => {
          trace("CHILD_EXIT", { launcher_pid: group, worker_pid: workerPid, exit_code: code, signal })
          exitedWith = exitReading(code, signal)
          if (ready && !stopping) {
            note("exited", { reason: code === 4 ? "worker_aborted" : "child_exited", ...exitedWith })
            workerStartedAt = null
          }
          resolve(code === 3 && !ready ? "instance_in_use" : code === 6 && !ready ? "invalid_model_config" : code === 4 ? "worker_aborted" : "child_exited")
        })
      })
      exitedSeen = exited
      child.stderr!.on("data", pipelineStderr(token, pipelineTrace, models, {
        operationId, ...(kind.classify === undefined ? {} : { classify: kind.classify })
      }))

      reason = "invalid_readiness"
      const line = new Promise<string>((resolve, reject) => {
        let buffer = ""
        const output = (chunk: Buffer) => {
          buffer += chunk.toString("utf8")
          if (buffer.length > 4096) {
            child.stdout!.off("data", output)
            reject(new Error("ready_line_too_long"))
          } else if (buffer.includes("\n")) {
            child.stdout!.off("data", output)
            resolve(buffer.slice(0, buffer.indexOf("\n")))
          }
        }
        child.stdout!.on("data", output)
      })
      const readReady = async () => {
        const record = readyLine(JSON.parse(await line))
        const port = /^http:\/\/127\.0\.0\.1:([1-9][0-9]{0,4})$/.exec(record.url)?.[1]
        if (port === undefined || Number(port) > 65535 || group === undefined ||
          !await ownsProcess(record.pid, group, startup)) throw new Error("invalid_ready")
        startup.throwIfAborted()
        workerPid = record.pid
        trace("READY_VALIDATED", { launcher_pid: group, worker_pid: workerPid, port: Number(port) })
        reason = "status_failed"
        const response = await fetch(new URL("/v1/status", record.url), {
          headers: { Authorization: `Bearer ${token}` }, redirect: "error",
          signal: AbortSignal.any([startup, AbortSignal.timeout(10_000)])
        })
        if (!response.ok) throw new Error("status_unavailable")
        const status = kind.status(await response.json())
        trace("WORKER_STATUS", { launcher_pid: group, worker_pid: workerPid, status: response.status, ...status.trace })
        return { origin: record.url, token, pid: record.pid, launcherPid: group, models: status.models, startedAt: status.startedAt }
      }
      const bounded = new Promise<string>((resolve) => {
        const cancel = () => resolve(stop.signal.aborted ? "stopped" : "startup_timeout")
        if (startup.aborted) cancel()
        else startup.addEventListener("abort", cancel, { once: true })
      })
      const origin = await Promise.race([readReady(), bounded, exited])
      if (typeof origin === "string") {
        reason = origin
        throw new Error(reason)
      }
      ready = true
      readyAt = now()
      if (!stopping) {
        phase = { state: "ready" }
        workerStartedAt = origin.startedAt ?? null
        note("ready")
      }
      options.ready(origin)
      reason = await exited
      if (!stopping) {
        phase = { state: "starting" }
        options.exited(reason)
      }
    } catch {
      if (startup.aborted && !stop.signal.aborted) reason = "startup_timeout"
      if (!stopping) {
        phase = { state: "down", reason }
        // The worker may have died just before the failure was seen (a status read that failed, a start that timed
        // out): give its exit up to a second to be seen, so the event carries it. All three keys are null for a worker
        // that is still running or never spawned. The wait is not part of the backoff delay.
        if (exitedWith === undefined && group !== undefined && exitedSeen !== undefined) await awaitExit(exitedSeen)
      }
      if (!stopping) {
        note("start_failed", { reason, ...(exitedWith ?? noExit) })
        trace("STARTUP_FAILED", { reason, launcher_pid: group, worker_pid: workerPid }, 10)
        options.exited(reason)
      }
    } finally {
      if (group !== undefined) {
        await terminate(group, workerPid)
        live.delete(group)
      }
    }
    return readyAt === undefined ? undefined : now() - readyAt
  }

  // Start, and start again after every failed start or exit, with a wait that doubles up to a limit.
  const supervise = async () => {
    let wait = backoff.firstMs
    while (!stopping) {
      starts += 1
      trace("START_BEGUN", { start: starts })
      note("start_began")
      const { failed, exit } = await syncEnvironment()
      let readyFor: number | undefined
      if (failed === undefined) readyFor = await startService()
      else if (!stopping) {
        phase = { state: "down", reason: failed }
        note("start_failed", { reason: failed, ...exit })
        trace("STARTUP_FAILED", { reason: failed, detail: syncDetail }, 10)
        options.exited(failed)
      }
      if (stopping) return
      if (readyFor !== undefined && readyFor >= backoff.stableMs) wait = backoff.firstMs
      trace("CHILD_RESTART_SCHEDULED", { delay_ms: wait, start: starts })
      try {
        await sleep(wait, stop.signal)
      } catch {
        return
      }
      wait = Math.min(wait * 2, backoff.maxMs)
    }
  }
  const running = supervise().catch(() => trace("SUPERVISOR_FAILED", { reason: "unexpected" }, 10))

  return {
    phase: (): Phase => phase,
    /** This server process's start, the current worker's, how many workers it started and the last 50 events. */
    health: () => ({ serverStartedAt, workerStartedAt, starts, events: history.map((event) => ({ ...event })) }),
    async close() {
      stopping = true
      phase = { state: "stopping" }
      note("stopping")
      stop.abort()
      await Promise.all([...live].map((group) => terminate(group)))
      await running
      await Promise.all([...groups.values()])
    }
  }
}
