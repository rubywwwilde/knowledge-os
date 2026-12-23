import { Schema } from "effect"
import { constants } from "node:fs"
import { lstat, open, readFile, stat as statFile, statfs } from "node:fs/promises"
import { join } from "node:path"
import { type BackupRoot, digest, identity, requireMatch } from "./KwizProfile.ts"
import type { Workspace } from "./Workspace.ts"

const Uuid = Schema.String.check(Schema.isPattern(/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/))
const Hash = Schema.String.check(Schema.isPattern(/^[0-9a-f]{64}$/))
const Stamp = Schema.String.check(Schema.isPattern(/^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z$/))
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
const lastCopy = Schema.decodeUnknownSync(Schema.Struct({
  format: Schema.Literal(1), id: Schema.String.check(Schema.isPattern(/^[0-9A-Za-z-]{1,64}$/)), finished: Stamp, complete: Schema.Boolean,
  originals_missing: Schema.Int, originals_damaged: Schema.Int
}), { onExcessProperty: "ignore" })

async function readJson(path: string): Promise<unknown> {
  return JSON.parse(await readFile(path, "utf8"))
}

export async function wholeStoreCopyEvidence(stateDir: string | undefined) {
  const none = (reason: string) => ({ source: "whole_store_copy", verifiedAt: null, capturedAt: null, ageMs: null, freshness: "unknown",
    freshnessReason: "no_policy", restorability: "unknown", restoreReason: "not_checked", reason })
  if (!stateDir) return none("not_set_up")
  let setup: { backups?: unknown }
  try { setup = (await readJson(join(stateDir, "setup.json"))) as { backups?: unknown } } catch { return none("not_set_up") }
  let record
  try { record = lastCopy(await readJson(join(stateDir, "last-copy.json"))) } catch { return none("no_copy") }
  const copyFile = typeof setup.backups === "string" ? join(setup.backups, record.id, "copy.json") : null
  if (!copyFile || !(await statFile(copyFile).then((entry) => entry.isFile(), () => false))) return none("copy_missing")
  let days = 7
  try {
    const ops = (await readJson(join(stateDir, "ops.json"))) as { notice_after_days?: unknown }
    if (typeof ops.notice_after_days === "number" && ops.notice_after_days > 0) days = ops.notice_after_days
  } catch { /* the default stands */ }
  const finished = Date.parse(record.finished)
  const age = Date.now() - finished
  const incomplete = !record.complete
  return {
    source: "whole_store_copy", verifiedAt: record.finished, capturedAt: record.finished, ageMs: age,
    freshness: age > days * 86_400_000 ? "old" : "current", freshnessReason: age > days * 86_400_000 ? "older_than_limit" : null,
    restorability: incomplete ? "incomplete" : "checksums_verified", restoreReason: incomplete ? "originals_missing" : "verified_at_capture",
    reason: null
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
