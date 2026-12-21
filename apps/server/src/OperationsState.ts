// What the server knows about operations outside its own services (SPEC-324): the update state the updater leaves in its
// state directory, the last cleanup and the release identity. All reads are of files or memory; none starts anything.
import { existsSync, readdirSync, readFileSync, statSync } from "node:fs"
import { join } from "node:path"

const word = /^[a-z_]{1,40}$/

export interface UpdateStatus {
  readonly known: boolean
  readonly incomplete: boolean
  readonly state: string | null
  readonly reason: string | null
  readonly startStopped: string | null
}

/** Reads the updater's journal and markers from its state directory. Only closed words are returned. */
export function readUpdateStatus(stateDir: string | undefined): UpdateStatus {
  const none: UpdateStatus = { known: false, incomplete: false, state: null, reason: null, startStopped: null }
  if (!stateDir || !existsSync(stateDir)) return none
  const incomplete = existsSync(join(stateDir, "update-incomplete"))
  let state: string | null = null
  let reason: string | null = null
  try {
    const folder = join(stateDir, "updates")
    const journals = readdirSync(folder).map((name) => join(folder, name, "journal.json")).filter(existsSync)
      .sort((a, b) => statSync(a).mtimeMs - statSync(b).mtimeMs)
    const last = journals.at(-1)
    if (last) {
      const journal = JSON.parse(readFileSync(last, "utf8")) as { state?: string; history?: Array<[string, string, string]> }
      state = typeof journal.state === "string" && word.test(journal.state) ? journal.state : null
      const why = journal.history?.at(-1)?.[2]
      reason = typeof why === "string" && word.test(why) ? why : null
    }
  } catch {
    // A journal that cannot be read is shown as unknown.
  }
  let startStopped: string | null = null
  try {
    const status = JSON.parse(readFileSync(join(stateDir, "status.json"), "utf8")) as { reason?: string }
    startStopped = typeof status.reason === "string" && word.test(status.reason) ? status.reason : null
  } catch {
    // No stop recorded.
  }
  return { known: true, incomplete, state, reason, startStopped }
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
  for (const dependency of ["container_runtime", "docling_runtime"]) {
    const row = seen[dependency]
    const seenState = typeof row?.state === "string" && dependencyState.has(row.state) ? row.state : "not_observed"
    const state = shown[seenState] ?? seenState
    rows.push({
      dependency, state,
      reason: typeof row?.check === "string" && dependencyName.test(row.check) ? row.check : null,
      observedAt: typeof row?.observed_at === "string" && observedAt.test(row.observed_at) ? row.observed_at : null
    })
  }
  try {
    const path = join(instance, "model-versions.json")
    const at = statSync(path).mtime.toISOString()
    const roles = JSON.parse(readFileSync(path, "utf8")) as Record<string, { version?: unknown; reason?: unknown }>
    for (const [role, entry] of Object.entries(roles)) {
      if (!dependencyName.test(role)) continue
      rows.push({
        dependency: `model_endpoint_${role}`.slice(0, 64), state: entry.version ? "reported" : "unreported",
        reason: typeof entry.reason === "string" && dependencyName.test(entry.reason) ? entry.reason : null, observedAt: at
      })
    }
  } catch { /* the worker has not recorded labels */ }
  return rows
}
