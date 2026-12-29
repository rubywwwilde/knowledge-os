// The check of a watched folder against the server's own storage: what it writes to the log. What it refuses is
// tested where it is used (FolderWatches.test.ts, FolderWatch.test.ts).
import { NodeCrypto, NodeServices } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { ConfigProvider, Effect, FileSystem, Layer } from "effect"
import { vi } from "vitest"
import { BlobStore } from "./BlobStore.ts"
import { checkStorage } from "./FolderWatchStorage.ts"

const services = Layer.mergeAll(NodeServices.layer, NodeCrypto.layer)

describe("The check of a watched folder against the server's storage", () => {
  it.live("writes its line again only when it comes to something else than the line before", () =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const parent = yield* fs.realPath(yield* fs.makeTempDirectoryScoped())
      const root = `${parent}/watched`
      yield* fs.makeDirectory(root)
      const written: Array<string> = []
      const spy = vi.spyOn(process.stderr, "write").mockImplementation((chunk: string | Uint8Array) => {
        written.push(String(chunk))
        return true
      })
      yield* Effect.addFinalizer(() => Effect.sync(() => spy.mockRestore()))
      const reasons = () =>
        written.filter((line) => line.includes("WATCH_STORAGE_CHECK")).map((line) => (JSON.parse(line) as { readonly reason: string }).reason)
      const check = (said?: Parameters<typeof checkStorage>[3]) =>
        checkStorage(root, "a-folder", "scan", said).pipe(
          Effect.provide(Layer.merge(
            BlobStore.layer(`${parent}/blobs`),
            ConfigProvider.layer(ConfigProvider.fromUnknown({ DATA_DIR: `${parent}/data` }))
          ))
        )

      const clear = yield* check()
      const again = yield* check(clear.said)
      assert.deepStrictEqual(reasons(), ["clear"])
      // It is made all the same, and is a run of its own.
      assert.deepStrictEqual([again.problem, again.said], [null, clear.said])
      assert.notStrictEqual(again.run, clear.run)

      yield* fs.remove(root, { recursive: true })
      const missing = yield* check(again.said)
      assert.strictEqual(missing.problem, "It isn't there.")
      yield* check(missing.said)
      yield* fs.makeDirectory(root)
      yield* check(missing.said)
      assert.deepStrictEqual(reasons(), ["clear", "missing_root", "clear"])
      // One that is given nothing to compare with always writes it.
      yield* check()
      assert.strictEqual(reasons().length, 4)
    }).pipe(Effect.scoped, Effect.provide(services)))
})
