import { execFile, spawn, type ChildProcess } from "node:child_process"
import { randomBytes, randomUUID } from "node:crypto"
import { mkdir, realpath, stat } from "node:fs/promises"
import { dirname, join } from "node:path"
import { setTimeout as delay } from "node:timers/promises"
import { fileURLToPath } from "node:url"
import { promisify } from "node:util"
import { Schema } from "effect"

const ps = promisify(execFile)
const contract = "memory-os-door/2"
const readyLine = Schema.decodeUnknownSync(Schema.Struct({
  ready: Schema.Literal(true),
  url: Schema.String,
  pid: Schema.Int,
  contract: Schema.Literal(contract)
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
const digests = new Set(["sha256", "verified", "note_sha256", "base_note_sha256", "body_sha256", "unmarked_body_sha256", "model_sha256"])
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
  "after_event", "baseline", "bytes", "bytes_read", "characters", "count", "due", "duration_ms", "epoch", "raw_bytes", "frontmatter_unclosed",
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
  "raster_ppm", "vector_ppm", "width", "height", "bytes_count", "input_length", "text", "mixed", "scan", "blank", "unread", "model_read", "visual_unread", "queued", "schema_version", "size_bytes", "status", "wait_seconds",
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
  "words_1251", "odd_1251", "words_1252", "odd_1252"
])
const codes = new Set(["address", "error_class", "kind", "outcome", "reader", "reason", "route", "stage", "step", "worker", "phase", "check", "field", "rule", "child_end", "transport_error", "language", "cause", "block_type", "mode", "role", "recipient",
  // The codes of the five formats (SPEC-022).
  "decision", "delimiter", "description", "fallback", "form", "format", "limit_kind", "main_type", "memory_guard",
  "transcription", "type",
  // The text encodings' basis and the veto on the Windows-1251 reading (SPEC-023).
  "basis", "veto_1251"
])
const flags = new Set(["final", "more", "recovering", "page_configured", "text_configured", "describe_due", "text_hint", "promoted", "recovered", "voiced", "key_sent", "released"])
// Keys of the five formats whose values have a form of their own (SPEC-022): each is matched in full.
const keyForms: Readonly<Record<string, RegExp>> = {
  declared_matches: /^(?:0|1|none)$/,
  encoding: /^(?:utf-8|utf-8-bom|utf-16-le|utf-16-be|windows-1251|windows-1252)$/,
  media_type: /^(?:[a-z0-9][a-z0-9.+-]{0,60}\/[a-z0-9][a-z0-9.+-]{0,60}|other)$/,
  pixel_mode: /^[A-Za-z0-9;]{1,8}$/,
  state: /^(?:visible|hidden|veryHidden|other)$/
}
const nullableCounters = new Set(["duration_ms", "previous_epoch", "words_1251", "odd_1251", "words_1252", "odd_1252"])
const versions = new Set(["binding", "ffprobe_version", "ffmpeg_version"])
const mediaFacts: Readonly<Record<string, ReadonlySet<string>>> = {
  container: new Set(["ogg", "wav", "mp3", "mov", "aac", "flac", "matroska"]),
  media_kind: new Set(["audio", "video"]),
  origin: new Set(["format", "stream", "sample_clock", "opus_packet_clock"])
}

type Decoded =
  | { readonly event: { readonly fn: string; readonly block: string; readonly fields: TraceFields; readonly importance: number } }
  | { readonly dropped: string }

/**
 * A line in the trace format is relayed whole or dropped whole. A line that is not in the format at
 * all (uv's own output, a Python warning) gives undefined and is ignored, not counted.
 */
function decodePipelineTrace(line: string, token: string, configuredModels: ReadonlySet<string>): Decoded | undefined {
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
    if (identifiers.has(key) && (operation.test(value) || (key === "item_id" || key === "submission_id") && value === "-")) {
      fields[key] = value
    } else if (digests.has(key) && /^(?:[a-f0-9]{64}|-)$/.test(value)) {
      fields[key] = value
    } else if ((counters.has(key) || key === "previous_epoch") && /^\d{1,15}$/.test(value)) {
      fields[key] = Number(value)
    } else if (nullableCounters.has(key) && (value === "-" || value === "None")) {
      fields[key] = null
    } else if (versions.has(key) && /^[A-Za-z0-9._+-]{1,80}$/.test(value)) {
      fields[key] = value
    } else if (Object.hasOwn(mediaFacts, key) && mediaFacts[key]!.has(value)) {
      fields[key] = value
    } else if (key === "stage" && /^speech_description_(?:authorization|base|discovery|synthesis|packaging|final_identity)$/.test(value)) {
      fields[key] = value
    } else if (Object.hasOwn(keyForms, key) && keyForms[key]!.test(value)) {
      fields[key] = value
    } else if (codes.has(key) && /^(?:[A-Za-z][A-Za-z0-9_]{0,29}|-)$/.test(value)) {
      fields[key] = value
    } else if (key === "model" && /^(?:[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}|-)$/.test(value) &&
        (value === "-" || configuredModels.has(value))) {
      fields[key] = value
    } else if (flags.has(key) && (value === "True" || value === "False")) {
      fields[key] = value === "True"
    } else {
      return dropped
    }
  }
  if (!fields.operation && !fields.operation_id) return dropped
  return { event: { fn, block, fields, importance: Number(importance) } }
}

/** When dropped lines are reported: the first at once, later ones at most once in `everyMs`. */
export interface RelayOptions {
  readonly operationId?: string
  readonly everyMs?: number
  readonly now?: () => number
  readonly later?: (run: () => void, ms: number) => void
}

export function pipelineStderr(token: string, write: typeof pipelineTrace = pipelineTrace,
  configuredModels: ReadonlySet<string> = new Set(), relay: RelayOptions = {}) {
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
        const decoded = decodePipelineTrace(partial, token, configuredModels)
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
export interface Launch {
  readonly cwd: string
  /** The environment sync, before every start (uv: `uv sync --locked`). */
  readonly sync: readonly [string, ...Array<string>]
  /** The service itself (uv: `uv run --locked --no-sync memory-os serve --instance …`). */
  readonly serve: (instance: string) => readonly [string, ...Array<string>]
  readonly syncLimitMs: number
  readonly startupMs: number
}

export const defaultLaunch: Launch = {
  cwd: moduleDir,
  // The sync first, with a limit of its own, so that a first environment sync is not cut by the service's
  // 30-second window; then the service without a second sync.
  sync: ["uv", "sync", "--locked"],
  serve: (instance) => ["uv", "run", "--locked", "--no-sync", "memory-os", "serve", "--instance", instance],
  syncLimitMs: 10 * 60_000,
  startupMs: 30_000
}

/** The wait before a restart: it doubles after each failed start or exit, and returns to the first after a stable run. */
export interface Backoff {
  readonly firstMs: number
  readonly maxMs: number
  readonly stableMs: number
}

export const defaultBackoff: Backoff = { firstMs: 1_000, maxMs: 60_000, stableMs: 10 * 60_000 }

export function startPipelineProcess(options: {
  readonly dataDir: string
  readonly blobDir: string
  readonly modelNames: ReadonlySet<string>
  readonly ready: (ready: ReadyPipeline) => void
  /** The worker is gone: it exited after it was ready, or it failed to start. A restart follows. */
  readonly exited: (reason: string) => void
  readonly launch?: Launch
  readonly backoff?: Backoff
  readonly sleep?: (ms: number, signal: AbortSignal) => Promise<void>
  readonly env?: NodeJS.ProcessEnv
}) {
  const launch = options.launch ?? defaultLaunch
  const backoff = options.backoff ?? defaultBackoff
  const sleep = options.sleep ?? ((ms: number, signal: AbortSignal) => delay(ms, undefined, { signal }).then(() => undefined))
  const operationId = randomUUID()
  const stop = new AbortController()
  const trace = (block: string, fields: TraceFields = {}, importance = 8) =>
    pipelineTrace("PipelineProcess", block, { operation_id: operationId, ...fields }, importance)
  const groups = new Map<number, Promise<void>>()
  // The process groups that run now: shutdown stops them.
  const live = new Set<number>()
  let stopping = false
  let starts = 0
  // `starting` until the first start ends and again from a ready worker's exit; `down` with the latest failed
  // start's reason through the waits and retries until a start reaches `ready`.
  let phase: Phase = { state: "starting" }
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

  const environment = () => ({ ...(options.env ?? process.env), PYTHONDONTWRITEBYTECODE: "1" })

  // `uv sync --locked`, in a process group of its own, with a limit of its own. Resolves to the reason it failed, or undefined.
  const syncEnvironment = async (): Promise<string | undefined> => {
    const started = performance.now()
    syncDetail = undefined
    const [command, ...args] = launch.sync
    const child = spawn(command, args, {
      cwd: launch.cwd, detached: true, env: environment(), stdio: ["ignore", "ignore", "pipe"]
    })
    // The last of uv's own words says why a sync failed (a lock that is out of date, no network); only a bounded,
    // cleaned tail is ever logged.
    let tail = ""
    child.stderr?.on("data", (chunk: Buffer) => { tail = (tail + chunk.toString("utf8")).slice(-2_000) })
    const group = child.pid
    if (group !== undefined) live.add(group)
    trace("ENVIRONMENT_SYNC_STARTED", { launcher_pid: group })
    const limit = AbortSignal.any([stop.signal, AbortSignal.timeout(launch.syncLimitMs)])
    const outcome = await new Promise<string | undefined>((resolve) => {
      child.once("error", () => resolve("environment_sync_failed"))
      child.once("exit", (code, signal) => {
        if (code === 0) return resolve(undefined)
        syncDetail = syncReason(tail)
        trace("ENVIRONMENT_SYNC_EXIT", { launcher_pid: group, exit_code: code, signal, detail: syncDetail }, 10)
        resolve("environment_sync_failed")
      })
      const cancel = () => resolve(stop.signal.aborted ? "stopped" : "environment_sync_failed")
      if (limit.aborted) cancel()
      else limit.addEventListener("abort", cancel, { once: true })
    })
    if (group !== undefined) {
      // A sync that ended cleanly has nothing left to stop.
      if (outcome !== undefined) await terminate(group)
      live.delete(group)
    }
    if (outcome === undefined) trace("ENVIRONMENT_SYNCED", { launcher_pid: group, elapsed_ms: Math.round(performance.now() - started) })
    return outcome
  }

  // One start of the service. Resolves to how long it was ready (undefined when it never was).
  const startService = async (): Promise<number | undefined> => {
    const startup = AbortSignal.any([stop.signal, AbortSignal.timeout(launch.startupMs)])
    const token = randomBytes(32).toString("hex")
    let group: number | undefined
    let workerPid: number | undefined
    let ready = false
    let readyAt: number | undefined
    let reason = "instance_setup_failed"
    try {
      const instancePath = join(await realpath(options.dataDir), "mdfy-pipeline")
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
      reason = "spawn_failed"
      // A separate POSIX process group lets us stop both uv and its Python descendants.
      const [command, ...args] = launch.serve(instance)
      const child: ChildProcess = spawn(command, args, {
        cwd: launch.cwd,
        detached: true,
        env: { ...environment(), MEMORY_OS_DOOR_TOKEN: token },
        stdio: ["ignore", "pipe", "pipe"]
      })
      group = child.pid
      if (group !== undefined) live.add(group)
      trace("SPAWN", { launcher_pid: group })
      const exited = new Promise<string>((resolve) => {
        child.once("error", () => resolve("spawn_failed"))
        child.once("exit", (code, signal) => {
          trace("CHILD_EXIT", { launcher_pid: group, worker_pid: workerPid, exit_code: code, signal })
          resolve(code === 3 && !ready ? "instance_in_use" : code === 4 ? "worker_aborted" : "child_exited")
        })
      })
      child.stderr!.on("data", pipelineStderr(token, pipelineTrace, options.modelNames, { operationId }))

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
        const status = statusBody(await response.json())
        trace("WORKER_STATUS", {
          launcher_pid: group, worker_pid: workerPid, status: response.status, models: Number(status.models.page) + Number(status.models.text),
          page_model: status.models.page, text_model: status.models.text, worker_state: status.workers[0].state
        })
        return { origin: record.url, token, pid: record.pid, launcherPid: group, models: status.models, startedAt: status.started_at }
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
      readyAt = performance.now()
      if (!stopping) phase = { state: "ready" }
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
        trace("STARTUP_FAILED", { reason, launcher_pid: group, worker_pid: workerPid }, 10)
        options.exited(reason)
      }
    } finally {
      if (group !== undefined) {
        await terminate(group, workerPid)
        live.delete(group)
      }
    }
    return readyAt === undefined ? undefined : performance.now() - readyAt
  }

  // Start, and start again after every failed start or exit, with a wait that doubles up to a limit.
  const supervise = async () => {
    let wait = backoff.firstMs
    while (!stopping) {
      starts += 1
      trace("START_BEGUN", { start: starts })
      const failed = await syncEnvironment()
      let readyFor: number | undefined
      if (failed === undefined) readyFor = await startService()
      else if (!stopping) {
        phase = { state: "down", reason: failed }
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
    /** The supervisor's phase, from memory. */
    phase: (): Phase => phase,
    async close() {
      stopping = true
      phase = { state: "stopping" }
      stop.abort()
      await Promise.all([...live].map((group) => terminate(group)))
      await running
      await Promise.all([...groups.values()])
    }
  }
}
