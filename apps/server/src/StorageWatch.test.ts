// What the app does by itself once its disk takes writes again, and what it does not do meanwhile (T-436). Real folders, rights and, on a Mac,
// disks; a full disk is one with less room than the reserve. What the store does while a disk is away is StorageReturns.test.ts.
import { NodeServices } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { LakeStore, type Stopped } from "@knowledge-os/lake/LakeStore"
import { Clock, ConfigProvider, Effect, Layer } from "effect"
import { chmodSync, existsSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs"
import { createServer, request } from "node:http"
import type { AddressInfo } from "node:net"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { vi } from "vitest"
import { BlobStore } from "./BlobStore.ts"
import { diskImages } from "./DiskImages.ts"
import { AfterOutage, stepAfterOutage } from "./Pipeline.ts"
import { attachShutdown } from "./Shutdown.ts"
import { StorageWatch } from "./StorageWatch.ts"

const until = (check: () => boolean) => Effect.gen(function*() {
  for (let i = 0; !check(); i += 1) {
    if (i > 1500) return assert.fail("not reached")
    yield* Effect.sleep(20)
  }
})

interface Stand {
  readonly data: string
  readonly blobs: string
  readonly asked: Array<number>
  readonly begun: () => number
  readonly answer: { ready: boolean }
  readonly lakeEnds: () => void
  /** The disk of this folder leaves and is back at once, before a look can see it (`onDisk` only). */
  readonly blink: () => void
  /** It leaves, and is back only when the function it gives is called (`onDisk` only). */
  readonly leave: () => () => void
}

/** One library in folders of its own, with the watch over it. The Lake and the pipeline are stand-ins that say what they were asked. */
const watched = (name: string, body: (stand: Stand) => Effect.Effect<void, never, StorageWatch>, onDisk?: "data" | "blobs") =>
  it.live.skipIf(onDisk !== undefined && process.platform !== "darwin")(name, () => {
    const base = mkdtempSync(join(tmpdir(), "storage-watch-"))
    const data = join(base, "data")
    const blobs = join(base, "blobs")
    const disk = diskImages(base)
    if (onDisk !== undefined) {
      disk.make("invented")
      disk.attach("invented", join(base, onDisk))
    }
    mkdirSync(join(data, "lake"), { recursive: true })
    writeFileSync(join(data, "sync.sqlite"), "")
    vi.stubEnv("KWIZ_LAUNCHER_BEGINS_AGAIN", "1")
    vi.stubEnv("KWIZ_STORE_RESERVE_BYTES", "1")
    vi.stubEnv("KWIZ_UPDATER_STATE", base)
    let ended = false
    let begun = 0
    const asked: Array<number> = []
    const answer = { ready: true }
    // SQLite's code for a full disk, as LiveStore gives the reason of its stop.
    const why = { _tag: "SqliteError", code: 13, cause: { message: "database or disk is full" } } as unknown as Stopped
    const lake = LakeStore.of({ isStopped: () => ended, stopped: Effect.succeed(why) } as unknown as LakeStore["Service"])
    const layer = StorageWatch.layer({ lookMs: 50, begin: () => { begun += 1 } }).pipe(
      Layer.provide([
        BlobStore.layer(blobs), Layer.succeed(LakeStore)(lake),
        Layer.succeed(AfterOutage)((since) => Effect.sync(() => { asked.push(since); return answer.ready })),
        ConfigProvider.layer(ConfigProvider.fromUnknown({ DATA_DIR: data }))
      ]),
      Layer.provide(NodeServices.layer)
    )
    return body({ data, blobs, asked, begun: () => begun, answer, lakeEnds: () => { ended = true }, blink: () => {
      disk.detach(join(base, onDisk!))
      disk.attach("invented", join(base, onDisk!))
    }, leave: () => {
      disk.detach(join(base, onDisk!))
      return () => disk.attach("invented", join(base, onDisk!))
    } }).pipe(
      Effect.provide(layer),
      Effect.ensuring(Effect.sync(() => {
        vi.unstubAllEnvs()
        chmodSync(blobs, 0o700)
        disk.detachAll()
        rmSync(base, { recursive: true, force: true })
      }))
    )
  }, 600_000)

describe("After the store could not be written", () => {
  watched("the queue goes on once the rights to the originals are back, and the page says what was wrong", ({ answer, asked, blobs, data }) =>
    Effect.gen(function*() {
      const watch = yield* StorageWatch
      yield* Effect.sleep(200)
      const before = yield* Clock.currentTimeMillis
      assert.deepStrictEqual([watch.now().troubles, asked], [[], []])   // a disk that is well is asked nothing of the pipeline
      answer.ready = false
      chmodSync(blobs, 0o500)
      yield* until(() => watch.now().troubles.length > 0)
      const [trouble] = watch.now().troubles
      assert.deepStrictEqual([trouble!.role, trouble!.reason, watch.now().restart], ["originals", "closed", null])
      yield* Effect.sleep(200)
      assert.deepStrictEqual(asked, [])
      chmodSync(blobs, 0o700)
      // The pipeline has no answer yet, as while its worker starts: it is asked again, from the same time on, by a new server too.
      yield* until(() => asked.length > 1)
      assert.deepStrictEqual([watch.now().troubles, new Set(asked).size, asked[0]! <= (yield* Clock.currentTimeMillis)], [[], 1, true])
      assert.isAtMost(asked[0]!, before + 1000)
      const kept = join(data, "operations", "storage-outage.json")
      assert.isTrue(existsSync(kept))
      answer.ready = true
      yield* until(() => !existsSync(kept))
      const times = asked.length
      yield* Effect.sleep(300)
      assert.strictEqual(asked.length, times)
    }))

  watched("a Lake that ended on a full disk is opened by a new server once there is room, and not before", ({ asked, begun, lakeEnds }) =>
    Effect.gen(function*() {
      const watch = yield* StorageWatch
      yield* Effect.sleep(100)
      vi.stubEnv("KWIZ_STORE_RESERVE_BYTES", String(Number.MAX_SAFE_INTEGER))
      lakeEnds()
      yield* until(() => watch.now().troubles.length === 2)
      assert.deepStrictEqual(watch.now().troubles.map((trouble) => trouble.reason), ["full", "full"])
      assert.isAbove(watch.now().troubles[0]!.freeBytes!, 0)
      yield* Effect.sleep(200)
      assert.deepStrictEqual([begun(), watch.now().restart], [0, "by_itself"])
      vi.stubEnv("KWIZ_STORE_RESERVE_BYTES", "1")
      yield* until(() => begun() > 0)
      yield* Effect.sleep(200)
      // Asked once. The pipeline of this server is not asked: the next one's is.
      assert.deepStrictEqual([begun(), asked], [1, []])
    }))

  watched("no new server is asked for while an update has closed the intake or something is being stored", ({ begun, data, lakeEnds }) =>
    Effect.gen(function*() {
      const server = createServer()   // it never answers: the request is on its way
      const detach = attachShutdown(server, { graceMs: 10 })
      yield* Effect.promise(() => new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve)))
      const pause = join(data, "..", "intake-paused")
      writeFileSync(pause, "")
      const sent = request({ port: (server.address() as AddressInfo).port, method: "POST", path: "/files" })
      sent.on("error", () => undefined)
      sent.end("invented")
      yield* Effect.sleep(200)
      lakeEnds()
      yield* Effect.sleep(300)
      assert.strictEqual(begun(), 0)
      rmSync(pause)
      yield* Effect.sleep(300)
      assert.strictEqual(begun(), 0)
      sent.destroy()
      yield* until(() => begun() === 1)
      detach()
      server.close()
    }))

  watched("work that ended while the originals' disk was away for a moment is taken up, though no look saw it", ({ asked, blink }) =>
    Effect.gen(function*() {
      const watch = yield* StorageWatch
      yield* Effect.sleep(200)
      assert.deepStrictEqual(asked, [])
      blink()   // it holds the process, so no look runs meanwhile
      yield* until(() => asked.length > 0)
      assert.deepStrictEqual(watch.now(), { troubles: [], restart: null })
    }), "blobs")

  watched("a new server is asked for when the disk with the data was away for a moment", ({ begun, blink }) =>
    Effect.gen(function*() {
      yield* Effect.sleep(200)
      assert.strictEqual(begun(), 0)
      blink()
      yield* until(() => begun() === 1)
    }), "data")

  // The disk mostly comes back under the number it had, so nothing but the handle kept on it tells that the databases' own are dead.
  watched("a new server is asked for when the disk with the data was away for many looks", ({ begun, leave }) =>
    Effect.gen(function*() {
      const watch = yield* StorageWatch
      yield* Effect.sleep(200)
      const comeBack = leave()
      yield* until(() => watch.now().troubles.length > 0)
      yield* Effect.sleep(300)
      assert.strictEqual(begun(), 0)
      comeBack()
      yield* until(() => begun() === 1)
    }), "data")

  // A server that begins without them ends at once, and after five such starts the launcher gives up.
  watched("no new server is asked for before the originals can be reached too", ({ begun, blink, blobs }) =>
    Effect.gen(function*() {
      const watch = yield* StorageWatch
      yield* Effect.sleep(200)
      chmodSync(blobs, 0o500)
      yield* until(() => watch.now().troubles.length === 1)
      blink()
      yield* until(() => watch.now().restart === "by_itself")
      yield* Effect.sleep(300)
      assert.strictEqual(begun(), 0)
      chmodSync(blobs, 0o700)
      yield* until(() => begun() === 1)
    }), "data")

  watched("without a launcher that starts it again the server stays, and the page says so", ({ begun, lakeEnds }) =>
    Effect.gen(function*() {
      vi.stubEnv("KWIZ_LAUNCHER_BEGINS_AGAIN", "")
      const watch = yield* StorageWatch
      lakeEnds()
      yield* until(() => watch.now().restart === "needed")
      yield* Effect.sleep(200)
      assert.strictEqual(begun(), 0)
    }))
})

describe("What is started again after it", () => {
  const at = (ms: number) => new Date(ms).toISOString()
  const row = (convert: object, describe: object) => ({ convert, describe }) as Parameters<typeof stepAfterOutage>[0]
  const done = { state: "done", at: at(5000) }
  it("a conversion that ended meanwhile, and a description only for a cause that passes", () => {
    const step = (convert: object, describe: object) => stepAfterOutage(row(convert, describe), 1000)
    assert.strictEqual(step({ state: "failed", reason: "source_missing", at: at(2000) }, { state: "waiting" }), "full")
    assert.strictEqual(step(done, { state: "failed", reason: "source_missing", at: at(6000) }), "describe")
    assert.strictEqual(step(done, { state: "failed", reason: "source_changed", at: at(6000) }), "describe")
    assert.strictEqual(step(done, { state: "failed", reason: "unexpected", at: at(6000) }), "describe")
    // Ended before it, the owner's to settle, or done: nothing is read, described or paid for again.
    assert.isUndefined(step({ state: "failed", reason: "source_missing", at: at(500) }, { state: "waiting" }))
    assert.isUndefined(step(done, { state: "failed", reason: "quota_exhausted", at: at(6000) }))
    assert.isUndefined(step(done, { state: "done", at: at(6000) }))
  })
})
