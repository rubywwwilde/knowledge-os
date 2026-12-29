// The disk with the originals leaves while the app runs and comes back (T-436). Real disks, as macOS gives them: a small disk image that
// is attached and detached, so that a return has a device number of its own. Elsewhere the file is skipped.
import { NodeServices } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { Effect, Layer, type Path, Result, Schema } from "effect"
import { execFileSync } from "node:child_process"
import { mkdirSync, mkdtempSync, readdirSync, realpathSync, rmSync, statfsSync, statSync, truncateSync, utimesSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { afterAll, beforeAll } from "vitest"
import { BlobStore } from "./BlobStore.ts"
import { diskImages } from "./DiskImages.ts"
import * as Look from "./Look.ts"
import { beginRead } from "./OriginalRead.ts"

const slow = 600_000

describe.skipIf(process.platform !== "darwin")("The disk with the originals comes back", () => {
  let base = ""
  let disk: ReturnType<typeof diskImages>
  beforeAll(() => {
    base = realpathSync(mkdtempSync(join(tmpdir(), "returns-")))
    disk = diskImages(base)
    disk.make("originals")
    disk.make("another")
  }, slow)
  afterAll(() => {
    disk?.detachAll()
    rmSync(base, { recursive: true, force: true })
  }, slow)

  const file = (name: string) => {
    const path = join(base, name)
    writeFileSync(path, `Invented note ${name}`)
    return path
  }
  const put = (path: string) => Effect.gen(function*() {
    const store = yield* BlobStore
    const listed = Look.of(statSync(path, { bigint: true }))
    return yield* store.put(path, listed)
  })
  const read = (id: string) => Effect.scoped(Effect.gen(function*() {
    const store = yield* BlobStore
    return (yield* store.open(id, yield* beginRead("http"), undefined)).size
  }))
  const refusal = <A, E, R>(effect: Effect.Effect<A, E, R>) => Effect.gen(function*() {
    const done = yield* Effect.result(effect)
    return Result.isFailure(done) ? Schema.is(Schema.Struct({ code: Schema.String }))(done.failure) ? done.failure.code : "other" : "none"
  })

  const names = (root: string) => readdirSync(root, { recursive: true }).sort()
  // The app runs on the originals' disk at a mount point of its own; the disk leaves whatever becomes of the test.
  const running = <E>(name: string, body: (mount: string, root: string) => Effect.Effect<void, E, BlobStore | Path.Path>) =>
    it.live(name, () => {
      const mount = join(base, name.split(" ").join("-"))
      disk.attach("originals", mount)
      return body(mount, join(mount, "blobs")).pipe(
        Effect.provide(BlobStore.layer(join(mount, "blobs"))),
        Effect.ensuring(Effect.sync(() => disk.detachAll())),
        Effect.provide(NodeServices.layer)
      )
    }, slow)

  running("new files are kept and stored originals open again once the disk is back, without a restart", (mount, root) =>
    Effect.gen(function*() {
      const number = statSync(root).dev
      const first = yield* put(file("first"))
      disk.detach(mount)
      // An empty folder is left at the mount point: nothing is made in it.
      assert.strictEqual(yield* refusal(put(file("while away"))), "ENOENT")
      assert.deepStrictEqual(readdirSync(mount), [])
      // Another disk has the number meanwhile, so the originals come back under a new one.
      disk.attach("another", join(base, "elsewhere"))
      disk.attach("originals", mount)
      assert.notStrictEqual(statSync(root).dev, number)
      const second = yield* put(file("second"))
      assert.deepStrictEqual([yield* read(first.contentId), yield* read(second.contentId)], [19, 20])
    }))

  running("another disk at the same place never gets the person's files, whatever number it has", (mount, root) =>
    Effect.gen(function*() {
      const first = yield* put(file("first"))
      disk.detach(mount)
      // A store of its own, made in the same order as this one: its folders have the same entry numbers.
      disk.attach("another", mount)
      yield* Effect.provide(put(file("theirs")), BlobStore.layer(root))
      const theirs = names(root)
      assert.strictEqual(yield* refusal(put(file("ours"))), "STORAGE_MISMATCH")
      assert.strictEqual(yield* refusal(read(first.contentId)), "STORAGE_MISMATCH")
      assert.deepStrictEqual(names(root), theirs)
    }))

  running("an older copy of the disk never gets the person's files", (mount, root) =>
    Effect.gen(function*() {
      yield* put(file("before the copy"))
      disk.detach(mount)
      disk.copy("originals", "older")
      disk.attach("originals", mount)
      yield* put(file("after the copy"))
      disk.detach(mount)
      // The same folders, made at the same times, without what the library has recorded since.
      disk.attach("older", mount)
      const older = names(root)
      assert.strictEqual(yield* refusal(put(file("ours"))), "STORAGE_MISMATCH")
      assert.deepStrictEqual(names(root), older)
      disk.detach(mount)
      disk.attach("originals", mount)
      yield* put(file("on the disk itself"))
    }))

  running("the folder's own time proves no older copy while the last stored original is there", (mount, root) =>
    Effect.gen(function*() {
      const first = yield* put(file("first"))
      // Not before the folder was made: macOS would move that time too, and a folder made at another time is another one.
      const before = statSync(root).birthtimeMs / 1000 + 0.001
      const second = yield* put(file("second"))
      // Pulled out right after a file was stored: the file is on the disk, the time of its folder is not.
      disk.detach(mount)
      disk.attach("originals", mount)
      utimesSync(root, before, before)
      const third = yield* put(file("third"))
      // No disk left: the person put a lost original back with `rsync -a`, which sets the folder's time to that of the copy.
      utimesSync(root, before, before)
      yield* put(file("fourth"))
      assert.deepStrictEqual([yield* read(first.contentId), yield* read(second.contentId), yield* read(third.contentId)], [19, 20, 19])
    }))

  // The way a person or an agent brings a lost original back: a whole copy over the store. `incoming` is made anew at every start, so it is
  // younger than the copy's, and macOS moves the time a folder was made back with the time it was changed.
  for (const [tool, args] of [["rsync", ["-a", "copy/", "blobs/"]], ["cp", ["-Rp", "copy/.", "blobs/"]]] as const) {
    it.live(`a copy from before the last start, put back with ${tool}, leaves the store open for new files`, () => {
      const dir = mkdtempSync(join(base, `${tool}-`))
      const root = join(dir, "blobs")
      const run = (command: string, list: ReadonlyArray<string>) => execFileSync(command, list, { cwd: dir })
      const start = <A, E>(body: Effect.Effect<A, E, BlobStore | Path.Path>) =>
        body.pipe(Effect.provide(BlobStore.layer(root).pipe(Layer.provideMerge(NodeServices.layer))))
      return Effect.gen(function*() {
        const lost = yield* start(Effect.sleep(1_100).pipe(Effect.andThen(put(file(`${tool} lost`)))))
        mkdirSync(join(dir, "copy"))
        run("rsync", ["-a", "blobs/", "copy/"])      // keeps whole seconds only
        yield* Effect.sleep(1_100)
        yield* start(Effect.gen(function*() {
          yield* put(file(`${tool} since`))
          rmSync(join(root, lost.contentId.slice("sha256:".length)))
          assert.strictEqual(yield* refusal(read(lost.contentId)), "BLOB_MISSING")
          run(tool, args)
          assert.isAbove(yield* read(lost.contentId), 0)
          assert.strictEqual(yield* refusal(put(file(`${tool} next`))), "none")
        }))
      })
    }, slow)
  }

  running("a file that does not fit is refused before it fills the disk the databases may be on", (mount, root) =>
    Effect.gen(function*() {
      yield* put(file("fits"))
      const large = join(base, "large")
      writeFileSync(large, "")
      truncateSync(large, 150 * 1024 * 1024)
      const free = statfsSync(root).bavail
      assert.strictEqual(yield* refusal(put(large)), "ENOSPC")
      assert.deepStrictEqual(readdirSync(join(mount, "blobs", "incoming")), [])
      assert.isAtMost(Math.abs(free - statfsSync(root).bavail) * statfsSync(root).bsize, 1024 * 1024)
      yield* put(file("still fits"))
    }))
})
