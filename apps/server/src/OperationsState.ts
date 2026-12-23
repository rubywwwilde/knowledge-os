// What the server knows about operations outside its own services (SPEC-324): the update state the updater leaves in its
// state directory, the last cleanup and the release identity. All reads are of files or memory; none starts anything.
import { existsSync, readdirSync, readFileSync, statSync } from "node:fs"
import { join } from "node:path"

const word = /^[a-z_]{1,40}$/

/** Why a part could not be read: a closed list (the service's and the queue's codes, and `unreadable` for a file). */
export const unreadReasons = ["unreadable", "status_timeout", "status_unavailable", "invalid_status", "worker_unavailable", "not_observed",
  "generation_changed", "observation_limit", "not_provided", "restart_required"] as const
export type UnreadReason = typeof unreadReasons[number]
/** A code outside the list is said as `unreadable`: the entry stays and its reason stays a word of the list. */
export const unreadReason = (code: string | null | undefined): UnreadReason =>
  (unreadReasons as ReadonlyArray<string>).includes(code ?? "") ? code as UnreadReason : "unreadable"

export interface Unread {
  readonly part: "search" | "pipeline_groups" | "update" | "files"
  readonly reason: UnreadReason
}

export interface UpdateStatus {
  readonly known: boolean
  readonly incomplete: boolean
  readonly state: string | null
  readonly reason: string | null
  readonly startStopped: string | null
  /** `update` with the reason `unreadable`: the journal was there without a readable, valid `state`, or the status file without a readable,
   * valid `reason`. Only an unreadable journal makes `state` null; for the status file only `startStopped` is null (SPEC-324, C3). */
  readonly unread: ReadonlyArray<Unread>
  /** The journal was there and could not be read: the only case in which the update is "not known" (a missing journal is "none yet"). */
  readonly journalUnreadable: boolean
}

/** Reads the updater's journal and markers from its state directory. Only closed words are returned. A file or folder that does not exist
 * is no error ("none yet"); one that is there and cannot be read is `unread`. */
export function readUpdateStatus(stateDir: string | undefined): UpdateStatus {
  const none: UpdateStatus = { known: false, incomplete: false, state: null, reason: null, startStopped: null, unread: [], journalUnreadable: false }
  if (!stateDir || !existsSync(stateDir)) return none
  const incomplete = existsSync(join(stateDir, "update-incomplete"))
  let state: string | null = null
  let reason: string | null = null
  const unread: Array<Unread> = []
  let journalUnreadable = false
  const folder = join(stateDir, "updates")
  if (existsSync(folder)) {
    try {
      const journals = readdirSync(folder).map((name) => join(folder, name, "journal.json")).filter(existsSync)
        .sort((a, b) => statSync(a).mtimeMs - statSync(b).mtimeMs)
      const last = journals.at(-1)
      if (last) {
        const journal = JSON.parse(readFileSync(last, "utf8")) as { state?: unknown; history?: Array<[string, string, string]> }
        if (typeof journal.state === "string" && word.test(journal.state)) {
          state = journal.state
          const why = journal.history?.at(-1)?.[2]
          reason = typeof why === "string" && word.test(why) ? why : null
        } else { journalUnreadable = true; unread.push({ part: "update", reason: "unreadable" }) }
      }
    } catch {
      journalUnreadable = true
      unread.push({ part: "update", reason: "unreadable" })       // a journal cut in the middle, or a folder that cannot be listed
    }
  }
  let startStopped: string | null = null
  const marker = join(stateDir, "status.json")
  if (existsSync(marker)) {
    try {
      const status = JSON.parse(readFileSync(marker, "utf8")) as { reason?: unknown }
      if (typeof status.reason === "string" && word.test(status.reason)) startStopped = status.reason
      else if (!unread.some((entry) => entry.part === "update")) unread.push({ part: "update", reason: "unreadable" })
    } catch {
      if (!unread.some((entry) => entry.part === "update")) unread.push({ part: "update", reason: "unreadable" })
    }
  }
  return { known: true, incomplete, state, reason, startStopped, unread, journalUnreadable }
}

export interface CleanupCounts {
  readonly at: string
  readonly removed: number
  readonly kept: number
  readonly failed: number
}

let lastCleanup: CleanupCounts | null = null
export const recordCleanup = (counts: CleanupCounts) => { lastCleanup = counts }
export const readCleanup = (): CleanupCounts | null => lastCleanup

const dependencyName = /^[a-z][a-z_]{0,47}$/
const dependencyState = new Set(["up", "down", "failing"])
const shown: Record<string, string> = { up: "ok" }
const observedAt = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}/

export interface DependencyRow {
  readonly dependency: string
  readonly state: string
  readonly reason: string | null
  readonly observedAt: string | null
}

/** One row per dependency from the worker's last own observation, with its time (SPEC-324, B1). A read never probes: a dependency
 * the worker has not looked at is `not_observed`. The local model endpoints come from the labels the worker recorded at start. */
export function readDependencies(dataDir: string): ReadonlyArray<DependencyRow> {
  const instance = join(dataDir, "mdfy-pipeline")
  const rows: Array<DependencyRow> = []
  let seen: Record<string, { state?: unknown; check?: unknown; observed_at?: unknown }> = {}
  try {
    seen = JSON.parse(readFileSync(join(instance, "dependencies.json"), "utf8"))
  } catch { /* nothing observed yet */ }
  // The speech weights have a row only where recordings are set up, so it appears once the worker has looked (SPEC-327 B4, D4).
  for (const dependency of ["container_runtime", "docling_runtime", "speech_weights"]) {
    const row = seen[dependency]
    if (row === undefined && dependency === "speech_weights") continue
    const seenState = typeof row?.state === "string" && dependencyState.has(row.state) ? row.state : "not_observed"
    const state = shown[seenState] ?? seenState
    rows.push({
      dependency, state,
      reason: typeof row?.check === "string" && dependencyName.test(row.check) ? row.check : null,
      observedAt: typeof row?.observed_at === "string" && observedAt.test(row.observed_at) ? row.observed_at : null
    })
  }
  const endpoint = (role: string, at: string | null, reported: boolean | null, why: unknown) => {
    // What the worker's own check found (up, down), else what the start recorded. A read never probes (Amendment 1, C1).
    const found = seen[`model_endpoint_${role}`]
    const seenState = typeof found?.state === "string" && dependencyState.has(found.state) ? found.state : null
    rows.push({
      dependency: `model_endpoint_${role}`.slice(0, 64),
      state: seenState !== null ? shown[seenState] ?? seenState : reported === null ? "not_observed" : reported ? "reported" : "unreported",
      reason: typeof found?.check === "string" && dependencyName.test(found.check) ? found.check
        : typeof why === "string" && dependencyName.test(why) ? why : null,
      observedAt: typeof found?.observed_at === "string" && observedAt.test(found.observed_at) ? found.observed_at : at
    })
  }
  const roles = new Set<string>()
  try {
    const path = join(instance, "model-versions.json")
    const at = statSync(path).mtime.toISOString()
    const versions = JSON.parse(readFileSync(path, "utf8")) as Record<string, { version?: unknown; reason?: unknown }>
    for (const [role, entry] of Object.entries(versions)) {
      if (!dependencyName.test(role)) continue
      roles.add(role)
      endpoint(role, at, Boolean(entry.version), entry.reason)
    }
  } catch { /* the worker has not recorded labels */ }
  for (const name of Object.keys(seen)) {
    const role = name.startsWith("model_endpoint_") ? name.slice("model_endpoint_".length) : null
    if (role !== null && dependencyName.test(role) && !roles.has(role)) endpoint(role, null, null, null)
  }
  return rows
}
