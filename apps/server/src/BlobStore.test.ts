// The blob store keeps the bytes of a file only when nothing changed the file while they were
// copied, which it tells by how the file looks (MAR-175). FolderWatch.test.ts covers what it
// keeps of the files of a folder.
import { NodeServices } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { contentId } from "@knowledge-os/lake/File"
import { Effect, FileSystem } from "effect"
import { createHash } from "node:crypto"
import { lstat } from "node:fs/promises"
import { BlobStore } from "./BlobStore.ts"
import * as Look from "./Look.ts"

// A test with an empty blob store and an empty folder for the files it stores.
const withStore = <E>(name: string, body: (folder: string) => Effect.Effect<void, E, BlobStore | FileSystem.FileSystem>) =>
  it.live(name, () =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const folder = yield* fs.makeTempDirectoryScoped()
      const store = yield* fs.makeTempDirectoryScoped()
      yield* body(folder).pipe(Effect.provide(BlobStore.layer(store)))
    }).pipe(Effect.scoped, Effect.provide(NodeServices.layer)))

// How the file looks now, as the folder watch's listing sees it.
const look = (path: string) => Effect.promise(async () => Look.of(await lstat(path, { bigint: true })))

const sha256 = (text: string) => contentId(createHash("sha256").update(text).digest("hex"))

// What the store holds: its blobs, and the copies on their way in.
const held = Effect.gen(function*() {
  const fs = yield* FileSystem.FileSystem
  const blobs = yield* BlobStore
  return {
    blobs: (yield* fs.readDirectory(blobs.directory)).filter((name) => name !== "incoming"),
    incoming: yield* fs.readDirectory(`${blobs.directory}/incoming`)
  }
})

describe("The blob store", () => {
  withStore("keeps the bytes of a file that looks as it did when it was listed", (folder) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const blobs = yield* BlobStore
      yield* fs.writeFileString(`${folder}/notes.md`, "# Notes")
      const stored = yield* blobs.put(`${folder}/notes.md`, yield* look(`${folder}/notes.md`))
      assert.deepStrictEqual(stored, { contentId: sha256("# Notes"), size: 7 })
      assert.strictEqual(yield* fs.readFileString(blobs.pathOf(stored.contentId) ?? ""), "# Notes")
      assert.deepStrictEqual((yield* held).incoming, [])
    }))

  withStore("keeps nothing of a file that was written to after it was listed", (folder) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const blobs = yield* BlobStore
      yield* fs.writeFileString(`${folder}/download.zip`, "half of a")
      const listed = yield* look(`${folder}/download.zip`)
      yield* fs.writeFileString(`${folder}/download.zip`, " download", { flag: "a" })
      const error = yield* Effect.flip(blobs.put(`${folder}/download.zip`, listed))
      assert.strictEqual(error._tag, "Changed")
      // It says how the file looks now.
      assert.deepStrictEqual(error._tag === "Changed" && error.now, yield* look(`${folder}/download.zip`))
      assert.deepStrictEqual(yield* held, { blobs: [], incoming: [] })
    }))

  withStore("keeps nothing of a file that was written to, though its size and modification time are as they were", (folder) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const blobs = yield* BlobStore
      yield* fs.writeFileString(`${folder}/table.xls`, "a table")
      yield* fs.utimes(`${folder}/table.xls`, 1_800_000_000, 1_800_000_000)
      const listed = yield* look(`${folder}/table.xls`)
      // A program that writes other bytes of the same length and puts the modification time back.
      // Only the change time tells: no program can set that one.
      yield* fs.writeFileString(`${folder}/table.xls`, "b table")
      yield* fs.utimes(`${folder}/table.xls`, 1_800_000_000, 1_800_000_000)
      const now = yield* look(`${folder}/table.xls`)
      assert.deepStrictEqual({ ...now, changed: listed.changed }, listed)
      const error = yield* Effect.flip(blobs.put(`${folder}/table.xls`, listed))
      assert.strictEqual(error._tag, "Changed")
      assert.deepStrictEqual(yield* held, { blobs: [], incoming: [] })
    }))

  withStore("keeps nothing of a file that another was put in the place of, even one of the same size", (folder) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const blobs = yield* BlobStore
      yield* fs.writeFileString(`${folder}/report.docx`, "a report")
      const listed = yield* look(`${folder}/report.docx`)
      // As a program saves: it writes another file and renames it over this one.
      yield* fs.writeFileString(`${folder}/report.docx.new`, "b report")
      yield* fs.rename(`${folder}/report.docx.new`, `${folder}/report.docx`)
      const error = yield* Effect.flip(blobs.put(`${folder}/report.docx`, listed))
      assert.strictEqual(error._tag, "Changed")
      assert.deepStrictEqual(yield* held, { blobs: [], incoming: [] })
    }))
})

describe("How a file looks", () => {
  const seen: Look.Look = { inode: 12n, size: 7n, modified: 1_800_000_000_000_000_000n, changed: 1_800_000_000_000_002_000n }

  it("is the same only when the inode, the size and both times are", () => {
    assert.isTrue(Look.same(seen, { ...seen }))
    // Another file renamed over it, more bytes, a write, and a write with the modification time
    // put back, two microseconds after the look before.
    assert.isFalse(Look.same(seen, { ...seen, inode: 13n }))
    assert.isFalse(Look.same(seen, { ...seen, size: 8n }))
    assert.isFalse(Look.same(seen, { ...seen, modified: seen.modified + 1n }))
    assert.isFalse(Look.same(seen, { ...seen, changed: seen.changed + 2_000n }))
  })

  it("says the bytes were written at the earlier of the two times", () => {
    // Written, and renamed or tagged later: the change time moved alone.
    assert.strictEqual(Look.writtenAt(seen), 1_800_000_000_000)
    // Written just now by a program that then set the modification time to a later one.
    assert.strictEqual(Look.writtenAt({ ...seen, modified: seen.changed + 5_000_000_000n }), 1_800_000_000_000)
    // Written long ago by the modification time a program gave it: taken as written then.
    assert.strictEqual(Look.writtenAt({ ...seen, modified: 1_600_000_000_000_000_000n }), 1_600_000_000_000)
  })
})
