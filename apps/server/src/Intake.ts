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
export const failure = (code: string) => new Unreadable({ code, reason: retry })
export const sameEntry = (a: BigIntStats, b: BigIntStats) => a.dev === b.dev && a.ino === b.ino && a.ino > 0n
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
export const bind = Effect.fnUntraced(function*(paths: ReadonlyArray<string>, direct: boolean) {
  const read = () => attempt(() => Promise.all(paths.map((path) => inspect(path, direct))))
  const original = yield* read()
  return Effect.gen(function*() {
    const now = yield* read()
    for (const [i, current] of now.entries()) {
      const expected = original[i]
      if (!current || !expected || current.resolved !== expected.resolved ||
        (direct && current.stat.birthtimeNs !== expected.stat.birthtimeNs) ||
        !sameEntry(current.link, expected.link) || !sameEntry(current.stat, expected.stat)) {
        return yield* failure("STORAGE_MISMATCH")
      }
    }
    yield* attempt(() => Promise.all(paths.map((path) =>
      fs.access(path, constants.R_OK | constants.W_OK | constants.X_OK)
    )))
  })
})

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
// extended or replaced entry even if the accessible prefix happens to match.
export const hashFile = async (path: string) => {
  const handle = await fs.open(path, constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK)
  try {
    const before = await handle.stat({ bigint: true })
    if (!before.isFile() || before.size > BigInt(Number.MAX_SAFE_INTEGER)) throw failure("COPY_MISMATCH")
    const hash = createHash("sha256")
    const buffer = Buffer.allocUnsafe(Math.min(128 * 1024, Number(before.size)))
    for (let offset = 0; offset < Number(before.size);) {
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
