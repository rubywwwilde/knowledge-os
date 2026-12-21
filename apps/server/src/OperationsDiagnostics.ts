/* @effect-diagnostics processEnv:off */
// Retained diagnostics of repeating failures (SPEC-324, B3). One record per stop, appended to a per-workspace file
// bounded by settings; an export holds the records and the current health and nothing that names a person, a path, a
// content, an item, a key or a URL: a record has closed fields only, and every text value must be a short code.
import { appendFileSync, existsSync, mkdirSync, readFileSync, realpathSync, renameSync, writeFileSync } from "node:fs"
import { createHash } from "node:crypto"
import { homedir } from "node:os"
import { dirname, join, resolve } from "node:path"
import { classOf, type FailureClass } from "./FailureClasses.ts"
import { readDependencies } from "./OperationsState.ts"
import { pipelineTrace } from "./PipelineProcess.ts"

const code = /^[a-z][a-z0-9_]{0,63}$/
const releaseId = /^[0-9a-f]{7,40}$/
const timeStamp = /^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?(Z|\+00:00)$/

export interface DiagnosticRecord {
  readonly at: string
  readonly release: string | null
  readonly stage: string
  readonly code: string
  readonly class: FailureClass
  readonly errorClass: string
  readonly counts: Readonly<Record<string, number>>
  readonly attempts: number
  readonly dependencies: Readonly<Record<string, string>>
}

export interface DiagnosticInput {
  readonly at?: string
  readonly release?: string | null | undefined
  readonly stage: string
  readonly code: string
  readonly errorClass?: string
  readonly counts?: Readonly<Record<string, number>>
  readonly attempts?: number
  readonly dependencies?: Readonly<Record<string, string>>
}

const safeCode = (value: string | undefined, fallback: string) => value !== undefined && code.test(value) ? value : fallback

/** Builds a record from caller values: each text value is kept only when it is a short lower-case code. */
export function diagnosticRecord(input: DiagnosticInput): DiagnosticRecord {
  const counts: Record<string, number> = {}
  for (const [key, value] of Object.entries(input.counts ?? {})) {
    if (code.test(key) && Number.isFinite(value) && Object.keys(counts).length < 16) counts[key] = Math.max(0, Math.floor(value))
  }
  const dependencies: Record<string, string> = {}
  for (const [key, value] of Object.entries(input.dependencies ?? {})) {
    if (code.test(key) && code.test(value) && Object.keys(dependencies).length < 16) dependencies[key] = value
  }
  const failure = safeCode(input.code, "unexpected")
  return {
    at: input.at !== undefined && timeStamp.test(input.at) ? input.at : new Date().toISOString(),
    release: input.release !== undefined && input.release !== null && releaseId.test(input.release) ? input.release : null,
    stage: safeCode(input.stage, "unknown"),
    code: failure,
    class: classOf(failure),
    errorClass: safeCode(input.errorClass, "none"),
    counts,
    attempts: Math.max(0, Math.floor(input.attempts ?? 0)),
    dependencies
  }
}

export interface DiagnosticBounds {
  readonly maxRecords: number
  readonly maxBytes: number
}

const updaterState = (): string | undefined => {
  const state = process.env.KWIZ_UPDATER_STATE
  return state === undefined || state === "" ? undefined : state
}

/**
 * Where the server keeps its own records: one home that always exists and lies outside the protected roots (a workspace folder under
 * the protected profile must hold only what the setup wrote, or the inventory refuses the next start). It is the updater's state
 * folder when there is one; in conversion mode without it, a per-install folder beside the app's own support folder, keyed by a
 * hash of the data folder. Outside conversion mode without a state folder the workspace's `operations` folder is used.
 * The file is per workspace (keyed by the hash of its data folder); the launcher's own file describes the install and is read by every workspace.
 */
export const diagnosticsPath = (dataDir: string): string => {
  // The one place that hashes the folder: its real path (a symlink such as /tmp names the same folder), `resolve` while it does not exist.
  const real = (() => { try { return realpathSync(dataDir) } catch { return resolve(dataDir) } })()
  const key = createHash("sha256").update(real).digest("hex").slice(0, 16)
  const state = updaterState()
  if (state !== undefined) return join(state, "diagnostics", key, "diagnostics.jsonl")
  // @effect-diagnostics-next-line processEnv:off
  if (process.env.KWIZ_CONVERSION === undefined) return join(dataDir, "operations", "diagnostics.jsonl")
  return join(homedir(), "Library", "Application Support", "Knowledge OS Diagnostics", key, "diagnostics.jsonl")
}

/** Reads one JSON-lines file of records; a torn line is dropped. */
const readRecords = (path: string): Array<DiagnosticRecord> => {
  const records: Array<DiagnosticRecord> = []
  if (!existsSync(path)) return records
  for (const line of readFileSync(path, "utf8").split("\n")) {
    if (line === "") continue
    try {
      records.push(JSON.parse(line) as DiagnosticRecord)
    } catch {
      // A torn last line is dropped.
    }
  }
  return records
}

/** The launcher's records (a stop before the server ever listened) pass the same validation and redaction as the server's own. */
const launcherRecords = (): Array<DiagnosticRecord> => {
  const state = updaterState()
  if (state === undefined) return []
  return readRecords(join(state, "launcher-diagnostics.jsonl")).map((raw) =>
    diagnosticRecord({ at: raw.at, release: raw.release, stage: raw.stage, code: raw.code, errorClass: raw.errorClass, counts: raw.counts,
      attempts: raw.attempts, dependencies: raw.dependencies }))
}

/** The retained records: the server's own and the launcher's, in time order, each once. */
export function readDiagnostics(dataDir: string): ReadonlyArray<DiagnosticRecord> {
  const own = readRecords(diagnosticsPath(dataDir))
  const seen = new Set(own.map((record) => JSON.stringify(record)))
  const merged = [...own]
  for (const record of launcherRecords()) {
    const key = JSON.stringify(record)
    if (!seen.has(key)) { seen.add(key); merged.push(record) }   // a launcher record once, however often the file is read
  }
  return merged.sort((a, b) => String(a.at ?? "").localeCompare(String(b.at ?? "")))
}

/** Appends one record; the oldest of the server's own are dropped until its file holds at most the bounds. */
export function recordDiagnostic(dataDir: string, input: DiagnosticInput, bounds: DiagnosticBounds, operationId?: string) {
  const states: Record<string, string> = {}
  for (const row of readDependencies(dataDir)) states[row.dependency] = row.state
  const record = diagnosticRecord({ dependencies: states, ...input })   // the dependency states as the worker last saw them
  const path = diagnosticsPath(dataDir)
  let retained = 0
  {
    mkdirSync(dirname(path), { recursive: true, mode: 0o700 })
    appendFileSync(path, JSON.stringify(record) + "\n", { mode: 0o600 })
    const records = readRecords(path)   // only the server's own file is trimmed and rewritten
    let kept = records.slice(-bounds.maxRecords)
    const size = (list: ReadonlyArray<DiagnosticRecord>) => list.reduce((sum, item) => sum + Buffer.byteLength(JSON.stringify(item)) + 1, 0)
    while (kept.length > 1 && size(kept) > bounds.maxBytes) kept = kept.slice(1)
    if (kept.length !== records.length) {
      const temporary = path + ".tmp"
      writeFileSync(temporary, kept.map((item) => JSON.stringify(item)).join("\n") + "\n", { mode: 0o600 })
      renameSync(temporary, path)
    }
    retained = kept.length
  }
  pipelineTrace("OperationsDiagnostics", "DIAGNOSTIC_RECORDED", {
    operation_id: operationId, stage: record.stage, code: record.code, class: record.class, retained
  }, 9)
  return record
}

/** The export: the retained records and the current health, as one JSON text within the bounds. */
export function exportDiagnostics(dataDir: string, health: unknown, bounds: DiagnosticBounds, operationId?: string): string {
  let records = readDiagnostics(dataDir).slice(-bounds.maxRecords)
  const build = () => JSON.stringify({ format: 1, records, health: scrub(health) })
  let text = build()
  while (Buffer.byteLength(text) > bounds.maxBytes && records.length > 0) {
    records = records.slice(1)
    text = build()
  }
  pipelineTrace("OperationsDiagnostics", "DIAGNOSTICS_EXPORTED", {
    operation_id: operationId, records: records.length, bytes: Buffer.byteLength(text)
  }, 9)
  return text
}

/** Keeps numbers, booleans, null and short code strings or timestamps; everything else becomes null. */
export function scrub(value: unknown, depth = 0): unknown {
  if (value === null || typeof value === "boolean") return value
  if (typeof value === "number") return Number.isFinite(value) ? value : null
  if (typeof value === "string") return code.test(value) || timeStamp.test(value) || releaseId.test(value) ? value : null
  if (depth > 6) return null
  if (Array.isArray(value)) return value.slice(0, 128).map((item) => scrub(item, depth + 1))
  if (typeof value === "object") {
    const out: Record<string, unknown> = {}
    for (const [key, item] of Object.entries(value)) if (/^[A-Za-z][A-Za-z0-9_]{0,63}$/.test(key)) out[key] = scrub(item, depth + 1)
    return out
  }
  return null
}

/** The commit of the installed release, as the launcher passes it to the server; null when it is not known. */
export const releaseCommit = (): string | undefined =>
  // @effect-diagnostics-next-line processEnv:off
  process.env.KWIZ_RELEASE_COMMIT
