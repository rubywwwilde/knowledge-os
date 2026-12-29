// The directory is trusted when the store opens. A read can compare that
// identity but never establish a replacement or repair a damaged original.
// A disk that was away and is back is no replacement (Intake.ts, `sameFolder`).
import { contentHash } from "@knowledge-os/lake/File"
import { Effect } from "effect"
import { createHash } from "node:crypto"
import { constants } from "node:fs"
import * as fs from "node:fs/promises"
import { sameFolder } from "./Intake.ts"
import * as Look from "./Look.ts"
import type { OriginalRead } from "./OriginalRead.ts"
import { attempt, Unreadable } from "./Unreadable.ts"

export const chunkSize = 128 * 1024
const unavailable = (code: string) => new Unreadable({ code, reason: "The original is unavailable." })

const directory = (root: string) => attempt(async () => {
  const path = await fs.realpath(root)
  const entry = await fs.stat(root, { bigint: true })
  return entry.isDirectory() && entry.ino > 0n ? { path, entry } : undefined
})

// Wait for just one outstanding read on cancellation. The next iteration
// is interruptible and the request scope can safely release the handle.
export const readChunk = Effect.fnUntraced(function*(
  handle: fs.FileHandle, buffer: Buffer, length: number, offset: number
) {
  const { bytesRead } = yield* attempt(() => handle.read(buffer, 0, length, offset)).pipe(Effect.uninterruptible)
  if (bytesRead === 0) return yield* unavailable("SHORT_READ")
  return buffer.subarray(0, bytesRead)
})

const systemCode = (code: string | null) =>
  code === "EACCES" || code === "EPERM" || code === "EIO" || code === "EMFILE" ? code : "UNREADABLE"

const refused = (op: OriginalRead, error: Unreadable) => {
  const code = error.code ?? "UNREADABLE"
  if (code === systemCode(code) || code === "BLOB_READ_FAILED") op.failure(code, "Unreadable", "BLOB_REFUSED")
  else op.log("BLOB_REFUSED", { reason: code, code, error_class: "Unreadable" })
}

export const makeReader = Effect.fnUntraced(function*(root: string, pathOf: (id: string) => string | undefined) {
  const expected = yield* directory(root).pipe(Effect.orElseSucceed(() => undefined))
  const checkRoot = Effect.fnUntraced(function*() {
    if (!expected) return yield* unavailable("STORAGE_UNVERIFIED")
    const current = yield* directory(root).pipe(
      Effect.mapError((error) => unavailable(error.code === "ENOENT" ? "STORAGE_MISSING" : systemCode(error.code)))
    )
    if (!current || current.path !== expected.path || !sameFolder(current.entry, expected.entry)) {
      return yield* unavailable("STORAGE_MISMATCH")
    }
  })

  return Effect.fnUntraced(function*(id: string, op: OriginalRead, maxSize: number | undefined) {
    const blob = pathOf(id)
    if (blob === undefined) return yield* unavailable("INVALID_DIGEST")
    op.step("directory")
    yield* checkRoot()
    op.step("open")
    const handle = yield* Effect.acquireRelease(
      attempt(() => fs.open(blob, constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK)).pipe(
        Effect.mapError((e) => unavailable(e.code === "ENOENT" ? "BLOB_MISSING" :
          e.code === "ELOOP" || e.code === "EISDIR" ? "INVALID_BLOB" : systemCode(e.code)))
      ),
      (file) => attempt(() => file.close()).pipe(Effect.match({
        onSuccess: () => op.log("BLOB_CLOSED", {}, 8),
        onFailure: (error) => op.failure(systemCode(error.code), "Unreadable", "BLOB_CLOSE_FAILED")
      }))
    )
    op.log("BLOB_OPENED", {}, 8)
    const before = yield* attempt(() => handle.stat({ bigint: true })).pipe(Effect.mapError((e) => unavailable(systemCode(e.code))))
    if (!before.isFile() || before.ino <= 0n) return yield* unavailable("INVALID_BLOB")
    if (before.size > BigInt(maxSize ?? Number.MAX_SAFE_INTEGER)) return yield* unavailable("BLOB_TOO_LARGE")
    const size = Number(before.size)
    // Only the size-limited tool needs a copy. Fill it during verification.
    const bytes = maxSize === undefined ? undefined : Buffer.allocUnsafe(size)
    const buffer = Buffer.allocUnsafe(Math.min(size, chunkSize))
    const hash = createHash("sha256")
    op.step("hash")
    for (let offset = 0; offset < size;) {
      const chunk = yield* readChunk(handle, buffer, Math.min(size - offset, chunkSize), offset).pipe(
        Effect.mapError(() => unavailable("BLOB_READ_FAILED"))
      )
      hash.update(chunk)
      bytes?.set(chunk, offset)
      offset += chunk.length
    }
    if (hash.digest("hex") !== contentHash(id)) return yield* unavailable("DIGEST_MISMATCH")
    // The same comparison after the hash and, for a reader that renders from the descriptor, after the rendering (`unchanged`): the
    // directory, the entry's device and inode, its size and both times are those from before the hash. A write in place moves the change time.
    const same = Effect.fnUntraced(function*(stage: string) {
      op.step("directory_" + stage)
      yield* checkRoot()
      op.step("entry_" + stage)
      const after = yield* attempt(() => fs.lstat(blob, { bigint: true })).pipe(
        Effect.mapError((e) => unavailable(e.code === "ENOENT" ? "BLOB_MISSING" : systemCode(e.code)))
      )
      if (!after.isFile() || before.dev !== after.dev || !Look.same(Look.of(before), Look.of(after))) {
        return yield* unavailable("BLOB_CHANGED")
      }
    })
    yield* same("after_hash")
    op.log("BLOB_VERIFIED", { size })
    const unchanged = same("after_render").pipe(
      Effect.tap(() => Effect.sync(() => op.log("BLOB_UNCHANGED", { size }))),
      Effect.tapError((error) => Effect.sync(() => refused(op, error)))
    )
    return { handle, size, bytes, unchanged }
  }, (effect, _, op, _maxSize) => effect.pipe(Effect.tapError((error) => Effect.sync(() => refused(op, error)))))
})
