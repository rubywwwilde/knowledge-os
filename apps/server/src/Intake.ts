// A workspace binds once, at service construction. The pass and upload route
// retain a proof of the published entry until the operation that records it.
import { Effect } from "effect"
import { createHash, randomUUID } from "node:crypto"
import { type BigIntStats, constants } from "node:fs"
import * as fs from "node:fs/promises"
import { dirname } from "node:path"
import * as Look from "./Look.ts"
import { pipelineTrace } from "./PipelineProcess.ts"
import { attempt, Unreadable } from "./Unreadable.ts"

export const retry = "The server couldn't save the file. Restore the original storage, check permissions and free space, then retry."

// What is wrong with the app's own storage, by the code of the error, and what a person can do about it.
const storageFaults = {
  no_room: "There is no room left on the disk of the app's own storage. Free some room there.",
  storage_denied: "The app isn't allowed to write to its own storage. Give it back the permission.",
  storage_readonly: "The disk of the app's own storage can only be read.",
  storage_missing: "The app's own storage isn't there. Connect its disk or put the folder back.",
  storage_changed: "The app's own storage isn't the disk or folder it started with. If the right disk is connected, restart the app; " +
    "restarting the Mac does it too.",
  storage_failed: "The app couldn't save to its own storage. The server's log has the reason."
}
export type StorageFault = keyof typeof storageFaults
export const storageFault = (code: string | null): StorageFault => {
  switch (code) {
    case "ENOSPC": case "EDQUOT": return "no_room"
    case "EACCES": case "EPERM": return "storage_denied"
    case "EROFS": return "storage_readonly"
    case "ENOENT": return "storage_missing"
    case "STORAGE_MISMATCH": return "storage_changed"
    default: return "storage_failed"
  }
}
export const storageWords = (code: string | null): string => storageFaults[storageFault(code)]
export const failure = (code: string) => new Unreadable({ code, reason: storageWords(code), store: "files" })
// An error that the app's own storage gave, told as one: by itself it reads like a fault of the file or folder that was being read.
export const ofStorage = (error: Unreadable) =>
  error.store !== undefined ? error : new Unreadable({ code: error.code, reason: storageWords(error.code), store: "files" })
export const sameEntry = (a: BigIntStats, b: BigIntStats) => a.dev === b.dev && a.ino === b.ino && a.ino > 0n
// Whether two looks at a path found the same folder, for one that may lie on a disk that leaves and comes back: macOS gives a disk a new
// device number each time it is attached, and gives the number of one that left to the next. The folder's entry and the time it was made
// stay with it and are not another disk's. A file system that keeps no such time has the number only.
export const sameFolder = (a: BigIntStats, b: BigIntStats) =>
  a.ino === b.ino && a.ino > 0n && a.birthtimeNs === b.birthtimeNs && (a.birthtimeNs > 0n || a.dev === b.dev)
export const unchanged = (a: BigIntStats, b: BigIntStats) =>
  a.isFile() && b.isFile() && sameEntry(a, b) && Look.same(Look.of(a), Look.of(b))

const inspect = async (path: string, direct: boolean) => {
  if (direct) {
    for (let dir = path; dir !== dirname(dir); dir = dirname(dir)) {
      if (!(await fs.lstat(dir)).isDirectory()) return undefined
    }
  }
  const link = await fs.lstat(path, { bigint: true })
  const resolved = await fs.realpath(path)
  const stat = await fs.stat(path, { bigint: true })
  if (!stat.isDirectory()) return undefined
  return { stat, link, resolved }
}

export type Guard = Effect.Effect<void, Unreadable>
// `returns`: the folders are the same ones when their disk was away and is back. Only for folders nothing is kept open in: a database of
// this process stays dead after its disk left, so the data folder is another matter until the server starts again.
export const bind = Effect.fnUntraced(function*(paths: ReadonlyArray<string>, direct: boolean, returns = false) {
  // The first folder is told by the time it was made too. A folder inside it (the store's `incoming`, made anew at every start) is not: a copy put
  // back over the store by `rsync -a` or `cp -Rp` sets its time to one before that, and macOS moves the time it was made with it.
  const same = (a: BigIntStats, b: BigIntStats, i: number) => !returns || direct ? sameEntry(a, b) : i === 0 ? sameFolder(a, b) : a.ino === b.ino && a.ino > 0n
  const read = () => attempt(() => Promise.all(paths.map((path) => inspect(path, direct))))
  const original = yield* read()
  return Effect.gen(function*() {
    const now = yield* read()
    for (const [i, current] of now.entries()) {
      const expected = original[i]
      if (!current || !expected || current.resolved !== expected.resolved ||
        (direct && current.stat.birthtimeNs !== expected.stat.birthtimeNs) ||
        !same(current.link, expected.link, i) || !same(current.stat, expected.stat, i)) {
        return yield* failure("STORAGE_MISMATCH")
      }
    }
    yield* attempt(() => Promise.all(paths.map((path) =>
      fs.access(path, constants.R_OK | constants.W_OK | constants.X_OK)
    )))
  }).pipe(Effect.mapError(ofStorage))
})

// What stays free on a disk this app writes to. A disk filled to the last byte ends the databases on it, and a file that does not fit would
// fill it again at every try: so a copy that would leave less is refused before it is begun, as the system refuses one on a full disk.
// @effect-diagnostics-next-line processEnv:off
export const reserveBytes = () => Number(process.env.KWIZ_STORE_RESERVE_BYTES) || 64 * 1024 * 1024
/** What is free on the disk of this folder; undefined where the file system does not say. */
export const freeBytes = async (folder: string): Promise<number | undefined> => {
  const found = await fs.statfs(folder, { bigint: true })
  return found.blocks > 0n ? Number(found.bavail * found.bsize) : undefined
}
export const room = (folder: string, size: number) => attempt(() => freeBytes(folder)).pipe(
  Effect.flatMap((free) => free !== undefined && free - size < reserveBytes()
    ? new Unreadable({ code: "ENOSPC", reason: "The disk that holds the blob store is full." })
    : Effect.void)
)

// A failed or interrupted operation may leave an orphan. Never remove
// somebody else's entry from a replacement directory.
export const cleanup = (guard: Guard, path: string, owned: () => BigIntStats | undefined) =>
  Effect.gen(function*() {
    const before = owned()
    if (before === undefined) return
    yield* guard
    const now = yield* attempt(() => fs.lstat(path, { bigint: true }))
    if (now.isFile() && sameEntry(before, now)) yield* attempt(() => fs.unlink(path))
  }).pipe(Effect.catch((error) => error.code === "ENOENT" ? Effect.void :
    Effect.logWarning(`Storage: a copy that wasn't kept, can't be removed (${reason(error.code)}). It stays there.`)))

export const reason = (code: string | null) => {
  switch (code) {
    case "ENOENT": return "STORAGE_MISSING"
    case "ENOTDIR": case "ELOOP": case "EISDIR": case "EINVAL": return "STORAGE_MISMATCH"
    case "EACCES": case "EPERM": case "EROFS": case "ENOSPC": case "EDQUOT":
    case "STORAGE_MISMATCH": case "COPY_MISMATCH": case "FINAL_MISMATCH": case "STAGING_MISMATCH":
    case "SOURCE_CHANGED": return code
    default: return "IO_ERROR"
  }
}

export class Intake {
  readonly id = randomUUID()
  stage = "request"
  digest: string | undefined
  fileId: string | undefined
  proof: BigIntStats | undefined
  additional: Guard = Effect.void
  // Awaited after every so many bytes of a file that is read. Whoever limits the reading lets others go first then.
  between: (() => Promise<void>) | undefined
  readonly folder: string | undefined
  readonly run: string | undefined
  constructor(folder?: string, run?: string) {
    this.folder = folder
    this.run = run
  }
  log(code?: string) {
    pipelineTrace("Intake", "INTAKE_STORAGE", {
      operation_id: this.id, channel: this.folder === undefined ? "upload" : "watch",
      folder_id: this.folder, pass_run: this.run, stage: this.stage, digest: this.digest,
      outcome: code ? "refused" : "verified", reason: code ?? "ok", code
    }, code ? 9 : 8)
  }
}

// Hash through a single descriptor. Bound the buffer and refuse a short,
// extended or replaced entry even if the accessible prefix happens to match. A file
// written to during a wait (`between`) is one that changed while it was read.
const restEvery = 64 * 1024 * 1024
export const hashFile = async (path: string, between?: () => Promise<void>) => {
  const handle = await fs.open(path, constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK)
  try {
    const before = await handle.stat({ bigint: true })
    if (!before.isFile() || before.size > BigInt(Number.MAX_SAFE_INTEGER)) throw failure("COPY_MISMATCH")
    const hash = createHash("sha256")
    const buffer = Buffer.allocUnsafe(Math.min(128 * 1024, Number(before.size)))
    let rest = restEvery
    for (let offset = 0; offset < Number(before.size);) {
      if (offset >= rest) {
        rest += restEvery
        await between?.()
      }
      const { bytesRead } = await handle.read(buffer, 0, Math.min(buffer.length, Number(before.size) - offset), offset)
      if (!bytesRead) throw failure("COPY_MISMATCH")
      hash.update(buffer.subarray(0, bytesRead))
      offset += bytesRead
    }
    return { hash: hash.digest("hex"), before }
  } finally {
    await handle.close()
  }
}

// The file's bytes, its name and its folder's entry are written to the disk itself, past its own cache where the system can ask for that.
export const onDisk = async (path: string) => {
  const handle = await fs.open(path, constants.O_RDONLY | constants.O_NOFOLLOW)
  try {
    await handle.sync()
  } finally {
    await handle.close()
  }
}
