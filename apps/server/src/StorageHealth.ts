import { Schema } from "effect"
import { constants } from "node:fs"
import { lstat, open, readFile, stat as statFile, statfs } from "node:fs/promises"
import { join } from "node:path"
import { type BackupRoot, digest, identity, requireMatch } from "./KwizProfile.ts"
import type { Workspace } from "./Workspace.ts"

const Uuid = Schema.String.check(Schema.isPattern(/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/))
const Hash = Schema.String.check(Schema.isPattern(/^[0-9a-f]{64}$/))
const Stamp = Schema.String.check(Schema.isPattern(/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$/),
  Schema.makeFilter((text) => !Number.isNaN(Date.parse(text))))
const receipt = Schema.decodeUnknownSync(Schema.Struct({
  format: Schema.Literal(1), snapshot: Uuid, digest: Hash, captured: Stamp, verified: Stamp,
  setup: Uuid, profile: Hash, workspace: Schema.String
}), { onExcessProperty: "error" })

async function privateBytes(path: string, limit: number) {
  const handle = await open(path, constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK)
  try {
    const stat = await handle.stat()
    requireMatch(stat.isFile() && stat.nlink === 1 && stat.uid === process.getuid?.() && (stat.mode & 0o077) === 0 && stat.size <= limit)
    const buffer = Buffer.alloc(stat.size + 1)
    requireMatch((await handle.read(buffer, 0, buffer.length, 0)).bytesRead === stat.size)
    return buffer.subarray(0, stat.size)
  } finally {
    await handle.close()
  }
}

async function verify(root: BackupRoot, setup: string, workspace: string) {
  requireMatch(Schema.is(Uuid)(setup) && identity(root.path) === root.identity && (await lstat(root.path)).isDirectory())
  const raw = await privateBytes(join(root.path, ".kwiz-verified-" + setup + ".json"), 4096)
  const record = receipt(JSON.parse(raw.toString("utf8")))
  requireMatch(JSON.stringify(record) === raw.toString("utf8") && record.setup === setup &&
    record.profile === root.profileHash && record.workspace === workspace)
  const dir = join(root.path, record.snapshot)
  const stat = await lstat(dir)
  requireMatch(stat.isDirectory() && stat.uid === process.getuid?.() && (stat.mode & 0o077) === 0)
  const bytes = await privateBytes(join(dir, "manifest.json"), 4 * 1024 * 1024)
  requireMatch(digest(bytes) === record.digest)
  const manifest = JSON.parse(bytes.toString("utf8"))
  // This check covers the private publication record only. Restoring a
  // snapshot still requires the CLI's complete replay and payload checks.
  const counts = manifest.counts
  requireMatch(counts && ["events", "versions", "blobs", "receipts", "folders", "files"].every(
    (name) => Number.isSafeInteger(counts[name]) && counts[name] >= 0
  ) && counts.files === Object.keys(manifest.files).length)
  for (const [name, role] of [["sync.sqlite", "history"], ["graph.sqlite", "graph"], ["mention-types.json", "registry"]] as const) {
    const entry = manifest.files[name]
    requireMatch(entry?.role === role && Number.isSafeInteger(entry.size) && entry.size > 0 && Schema.is(Hash)(entry.sha256))
  }
  requireMatch(manifest.format === 1 && manifest.snapshot_id === record.snapshot && manifest.workspace === workspace &&
    manifest.source?.state?.stage === "ready" && manifest.source.state.id === setup && manifest.source?.state?.binding?.hash === root.profileHash &&
    manifest.captured === record.captured)
  const captured = Date.parse(record.captured)
  const verified = Date.parse(record.verified)
  requireMatch(new Date(captured).toISOString() === record.captured && new Date(verified).toISOString() === record.verified &&
    captured <= verified && verified <= Date.now())
  return record
}

// SPEC-329, B2: an install without the protected profile keeps `last-copy.json` in the updater's state folder, written by `store backup`
// after the copy was made and checked. This reads that record and the copy's own `copy.json` by name only: it hashes nothing.
const originalCount = Schema.Int.check(Schema.isBetween({ minimum: 0, maximum: Number.MAX_SAFE_INTEGER }))
const lastCopy = Schema.decodeUnknownSync(Schema.Struct({
  format: Schema.Literal(1), id: Schema.String.check(Schema.isPattern(/^[0-9A-Za-z-]{1,64}$/)), finished: Stamp, complete: Schema.Boolean,
  originals_missing: originalCount, originals_damaged: originalCount
}), { onExcessProperty: "ignore" })

async function readJson(path: string): Promise<unknown> {
  return JSON.parse(await readFile(path, "utf8"))
}
const absent = (error: unknown) => (error as { code?: unknown }).code === "ENOENT"

// SPEC-357, AC-3: once a disk is chosen, an agent of this Mac looks every hour whether a copy is due and leaves in `care.json` what it
// found. The words of a cause are the page's (apps/web/src/copyAge.ts). Only a recent look proves that the agent runs.
const silentAfterMs = 3 * 3_600_000
const lastLook = Schema.decodeUnknownSync(Schema.Struct({
  format: Schema.Literal(1), lookedAt: Stamp, causeSince: Schema.optionalKey(Schema.Unknown), reason: Schema.optionalKey(Schema.Unknown),
  closedAt: Schema.optionalKey(Schema.Unknown),
  cause: Schema.NullOr(Schema.Literals(["disk_away", "disk_refused", "disk_rights", "disk_readonly", "no_room", "disk_silent",
    "tab_open", "graph_running", "app_not_running", "copy_failed"]))
}), { onExcessProperty: "ignore" })
// Why a copy failed, as the updater's code. The page takes no longer one (apps/web/src/healthSchema.ts).
const ReasonCode = Schema.String.check(Schema.isPattern(/^[a-z]+(_[a-z]+)*$/), Schema.isMaxLength(48))

/** When a disk was chosen, for a schedule that has left no `care.json` yet, or undefined without one. «Копия на диск» writes the wish, the
 * agent opens the lock and writes nothing into it, and a look ends with its own record. A limit set by hand in `ops.json` is no schedule. */
async function chosenAt(stateDir: string): Promise<string | undefined> {
  const wish = await readJson(join(stateDir, "care-request.json")).catch(() => null) as { at?: unknown } | null
  if (Schema.is(Stamp)(wish?.at)) return wish.at
  for (const name of ["care-own.json", "care.lock", "care-request.json"]) {
    const entry = await statFile(join(stateDir, name)).catch(() => undefined)
    if (entry) return entry.mtime.toISOString()
  }
  return undefined
}

interface Held { readonly cause: string | null; readonly causeSince: string | null; readonly causeReason?: string; readonly nextWaits?: boolean }

/** What keeps the next copy from being made and since when; the cause is null when nothing does. Undefined without a schedule. `copyEveryMs`:
 * the schedule closes the app no more often, so after a failure that had closed it the next copy waits. */
async function lookedAfter(stateDir: string, now: number, copyEveryMs: number): Promise<Held | undefined> {
  const care = join(stateDir, "care.json")
  /** For a `care.json` that says nothing: when it was written still tells whether the agent runs. */
  const unknown = async (): Promise<Held> => {
    const written = await statFile(care).then((entry) => entry.mtime, () => undefined)
    return written && now - written.getTime() > silentAfterMs ? { cause: "schedule_silent", causeSince: written.toISOString() }
      : { cause: "cause_unknown", causeSince: null }
  }
  let look: ReturnType<typeof lastLook>
  try { look = lastLook(await readJson(care)) } catch (error) {
    if (!absent(error)) return unknown()
    const chosen = await chosenAt(stateDir)
    if (chosen === undefined) return undefined
    look = { format: 1, lookedAt: chosen, cause: null }     // the first look is still to come, or at work
  }
  const age = now - Date.parse(look.lookedAt)
  if (age > silentAfterMs) return { cause: "schedule_silent", causeSince: look.lookedAt }
  if (age < -silentAfterMs) return unknown()     // the clock was set back: nobody can say how old this look is
  if (look.cause === null) return { cause: null, causeSince: null }
  const past = (value: unknown) => Schema.is(Stamp)(value) && Date.parse(value) <= now ? value : null
  const closed = past(look.closedAt)
  // Beside another cause the reason tells of a copy that failed before it: what holds the next one back now is the cause. Only a disk that is
  // plugged in but not open has a reason of its own.
  return { cause: look.cause, causeSince: past(look.causeSince),
    ...((look.cause === "copy_failed" || (look.cause === "disk_away" && look.reason === "disk_not_mounted")) && Schema.is(ReasonCode)(look.reason)
      ? { causeReason: look.reason } : {}),
    ...(closed !== null && now - Date.parse(closed) < copyEveryMs ? { nextWaits: true } : {}) }
}

export async function wholeStoreCopyEvidence(stateDir: string | undefined) {
  const none = (reason: string) => ({ source: "whole_store_copy", verifiedAt: null, capturedAt: null, ageMs: null, freshness: "unknown",
    freshnessReason: "no_policy", restorability: "unknown", restoreReason: "not_checked", reason })
  if (!stateDir) return none("not_set_up")
  const now = Date.now()
  const ops = await readJson(join(stateDir, "ops.json")).catch(() => null) as { notice_after_days?: unknown; copy_after_hours?: unknown } | null
  const set = (value: unknown, otherwise: number) => typeof value === "number" && value > 0 ? value : otherwise
  // Twenty hours and, with a schedule, two days are the schedule's own defaults (apps/updater/care.py).
  const schedule = await lookedAfter(stateDir, now, set(ops?.copy_after_hours, 20) * 3_600_000)
  const limitMs = set(ops?.notice_after_days, schedule ? 2 : 7) * 86_400_000
  let setup: { backups?: unknown } | null = null
  try { setup = (await readJson(join(stateDir, "setup.json"))) as { backups?: unknown } | null } catch { if (!schedule) return none("not_set_up") }
  // `noticeDue`: the page says it above every page. Without a schedule it stays on the Models page, as before.
  const care = { ...(schedule ?? { cause: "no_schedule", causeSince: null }), noticeDue: schedule !== undefined }
  let record
  try { record = lastCopy(await readJson(join(stateDir, "last-copy.json"))) } catch (error) {
    return { ...none(schedule && !absent(error) ? "copy_record_unreadable" : "no_copy"), ...care }
  }
  // With a schedule the disk itself is never asked, not even whether it is there: a silent one would hold a file thread for good.
  if (!schedule) {
    const copyFile = typeof setup?.backups === "string" ? join(setup.backups, record.id, "copy.json") : null
    if (!copyFile || !(await statFile(copyFile).then((entry) => entry.isFile(), () => false))) return { ...none("copy_missing"), ...care }
  }
  const age = now - Date.parse(record.finished)
  const undated = schedule !== undefined && age < -limitMs     // later than this Mac's clock by more than the limit
  const old = age > limitMs
  // Counts override a contradictory flag. Other causes of incompleteness are absent from last-copy.json.
  const missing = record.originals_missing > 0
  const damaged = record.originals_damaged > 0
  const issue = missing && damaged ? "originals_missing_and_damaged"
    : missing ? "originals_missing"
    : damaged ? "originals_damaged"
    : record.complete ? null : "inventory_incomplete"
  return {
    source: "whole_store_copy", verifiedAt: record.finished, capturedAt: record.finished, ageMs: age < 0 ? null : age,
    freshness: undated ? "unknown" : old ? "old" : "current",
    freshnessReason: undated ? "date_in_future" : old ? schedule?.cause ?? "older_than_limit" : null,
    restorability: issue ? "incomplete" : "checksums_verified", restoreReason: issue ?? "verified_at_capture",
    reason: null, originalsMissing: record.originals_missing, originalsDamaged: record.originals_damaged,
    ...care, noticeDue: care.noticeDue && (old || undated)
  }
}

export async function backupEvidence(workspace: Workspace) {
  if (!workspace.checkInput?.backupRoots && !workspace.checkInput?.setupId) {
    // @effect-diagnostics-next-line processEnv:off
    return wholeStoreCopyEvidence(process.env.KWIZ_UPDATER_STATE)
  }
  const roots = workspace.checkInput?.backupRoots
  const setup = workspace.checkInput?.setupId
  const base = { source: "snapshot_receipt", freshness: "unknown", freshnessReason: "no_policy",
    restorability: "unknown", restoreReason: "not_checked" }
  let latest
  if (setup && roots && roots.length <= 8) {
    for (const root of roots.slice(0, 8)) {
      const record = await verify(root, setup, workspace.storeId).catch(() => null)
      if (record && (!latest || latest.verified < record.verified)) latest = record
    }
  }
  return latest
    ? { ...base, verifiedAt: latest.verified, capturedAt: latest.captured, ageMs: Date.now() - Date.parse(latest.captured),
        reason: null }
    : { ...base, verifiedAt: null, capturedAt: null, ageMs: null, reason: !roots ? "no_profile"
        : roots.length > 8 ? "observation_limit" : "no_verified_receipt" }
}

export async function storageHealth(workspace: Workspace) {
  const data = workspace.dataDir
  const paths = [
    ["data", data], ["blobs", workspace.env.BLOB_DIR ?? join(data, "blobs")],
    ["graph", workspace.env.GRAPH_DATA_DIR || join(data, "graph")],
    ...((workspace.checkInput?.backupRoots ?? []).slice(0, 8).map((root, index) => ["backup_" + (index + 1), root.path] as const))
  ] as const
  const storage = await Promise.all(paths.map(async ([role, path]) => {
    try {
      requireMatch(data && (await lstat(path)).isDirectory())
      const stat = await statfs(path, { bigint: true })
      const freeBytes = Number(stat.bavail * stat.bsize)
      requireMatch(Number.isSafeInteger(freeBytes) && freeBytes >= 0)
      return { role, freeBytes, reason: null }
    } catch {
      return { role, freeBytes: null, reason: "storage_unavailable" }
    }
  }))
  return { storage, backup: await backupEvidence(workspace) }
}
