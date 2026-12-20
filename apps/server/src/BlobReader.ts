// The directory is trusted when the store opens. A read can compare that
// identity but never establish a replacement or repair a damaged original.
import { contentHash } from "@knowledge-os/lake/File"
import { Effect } from "effect"
import { createHash } from "node:crypto"
import { constants } from "node:fs"
import * as fs from "node:fs/promises"
import * as Look from "./Look.ts"
import type { OriginalRead } from "./OriginalRead.ts"
import { attempt, Unreadable } from "./Unreadable.ts"

export const chunkSize = 128 * 1024
const unavailable = (code: string) => new Unreadable({ code, reason: "The original is unavailable." })

const directory = (root: string) => attempt(async () => {
  const path = await fs.realpath(root)
  const entry = await fs.stat(root, { bigint: true })
  return entry.isDirectory() && entry.ino > 0n ? { path, device: entry.dev, inode: entry.ino } : undefined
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

export const makeReader = Effect.fnUntraced(function*(root: string, pathOf: (id: string) => string | undefined) {
  const expected = yield* directory(root).pipe(Effect.orElseSucceed(() => undefined))
  const checkRoot = Effect.fnUntraced(function*() {
    if (!expected) return yield* unavailable("STORAGE_UNVERIFIED")
    const current = yield* directory(root).pipe(
      Effect.mapError((error) => unavailable(error.code === "ENOENT" ? "STORAGE_MISSING" : systemCode(error.code)))
    )
    if (!current || current.path !== expected.path || current.device !== expected.device || current.inode !== expected.inode) {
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
    op.step("directory_after_hash")
    yield* checkRoot()
    op.step("entry_after_hash")
    const after = yield* attempt(() => fs.lstat(blob, { bigint: true })).pipe(
      Effect.mapError((e) => unavailable(e.code === "ENOENT" ? "BLOB_MISSING" : systemCode(e.code)))
    )
    if (!after.isFile() || before.dev !== after.dev || !Look.same(Look.of(before), Look.of(after))) {
      return yield* unavailable("BLOB_CHANGED")
    }
    op.log("BLOB_VERIFIED", { size })
    return { handle, size, bytes }
  }, (effect, _, op, _maxSize) => effect.pipe(Effect.tapError((error) => Effect.sync(() => {
    const code = error.code ?? "UNREADABLE"
    if (code === systemCode(code) || code === "BLOB_READ_FAILED") op.failure(code, "Unreadable", "BLOB_REFUSED")
    else op.log("BLOB_REFUSED", { reason: code, code, error_class: "Unreadable" })
  }))))
})
