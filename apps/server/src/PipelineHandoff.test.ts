import { NodeCrypto, NodeServices } from "@effect/platform-node"
import { assert, it } from "@effect/vitest"
import { Caller, owner } from "@knowledge-os/lake/Caller"
import { inMemory } from "@knowledge-os/lake/testing"
import { Duration, Effect, FileSystem, Layer } from "effect"
import { afterEach, beforeEach, vi } from "vitest"
import { BlobStore } from "./BlobStore.ts"
import * as FolderWatch from "./FolderWatch.ts"
import { makePipelineQueue, noStatusReads, type PipelineClientLike } from "./PipelineQueue.ts"
import { WatchedFiles } from "./WatchedFiles.ts"
import { WatchedFolders } from "./WatchedFolders.ts"

let records: Array<Record<string, unknown>> = []
let spy: ReturnType<typeof vi.spyOn>
beforeEach(() => {
  records = []
  spy = vi.spyOn(process.stderr, "write").mockImplementation((chunk: string | Uint8Array) => {
    for (const line of String(chunk).split("\n")) if (line.startsWith("{")) records.push(JSON.parse(line) as Record<string, unknown>)
    return true
  })
})
afterEach(() => spy.mockRestore())

// A service that takes every submission and never answers.
const silentClient = (submitted: Array<string>): PipelineClientLike => ({
  submit: (_path, ctx) => {
    submitted.push(ctx.digest)
    return new Promise(() => {})
  },
  again: () => new Promise(() => {}),
  recover: () => new Promise(() => {}),
  lookup: () => new Promise(() => {}),
  observeFrom: () => new Promise(() => {}),
  ...noStatusReads
})

it.live("returns from a pass of 40 started versions with all 40 recorded and enqueued while no submission has completed", () =>
  Effect.gen(function*() {
    const fs = yield* FileSystem.FileSystem
    const root = yield* fs.realPath(yield* fs.makeTempDirectoryScoped())
    const store = yield* fs.makeTempDirectoryScoped()
    const watch = yield* fs.makeTempDirectoryScoped()
    const layers = Layer.mergeAll(
      BlobStore.layer(store),
      WatchedFolders.layer(`${watch}/folders.json`),
      WatchedFiles.layer(`${watch}/files.sqlite`)
    ).pipe(Layer.provideMerge(Layer.mergeAll(NodeServices.layer, NodeCrypto.layer)))

    yield* inMemory(Effect.gen(function*() {
      const blobs = yield* BlobStore
      const folders = yield* WatchedFolders
      const caller = { channel: "folder" as const, client: null, person: owner, run: "hand-off" }
      yield* folders.folderAt(root).pipe(Effect.provideService(Caller, caller))
      const submitted: Array<string> = []
      const queue = makePipelineQueue(blobs.pathOf, false, { makeClient: () => silentClient(submitted) })
      queue.ready({ origin: "http://127.0.0.1:1", token: "t" })
      for (let n = 0; n < 40; n++) yield* fs.writeFileString(`${root}/note-${n}.txt`, `Fictional text number ${n}.`)
      const counters = yield* FolderWatch.PassCounters
      const before = { ...counters }
      const pass = yield* FolderWatch.pass(root, Duration.zero).pipe(
        Effect.provideService(FolderWatch.PipelineHandoff, (registration) => Effect.sync(() => queue.enqueue(registration)))
      )
      // Every Lake change of the pass is committed, and every started version is in the intake, though the
      // service has answered nothing: the pass did not wait for it.
      assert.equal(pass.recorded, 40)
      // The pass raised both of its counters: it began its hand-off step and ended it.
      assert.equal(counters.passesStarted, before.passesStarted + 1)
      assert.equal(counters.passesHandedOff, before.passesHandedOff + 1)
      assert.equal(records.filter((record) => record.block === "HANDOFF_ENQUEUED").length, 40)
      assert.equal(records.filter((record) => record.block === "OUTCOME").length, 0)
      assert.isAtMost(submitted.length, 4)
      assert.isAbove(submitted.length, 0)
      assert.equal(records.filter((record) => ["ADMISSION_SUSPENDED", "OFFER_REJECTED"].includes(String(record.block))).length, 0)
      assert.notInclude(JSON.stringify(records), "watch_interrupted")
      assert.notInclude(JSON.stringify(records), "admission_timeout")
      queue.close("host_shutdown")
    }).pipe(Effect.provide(layers)))
  }).pipe(Effect.scoped, Effect.provide(Layer.mergeAll(NodeServices.layer, NodeCrypto.layer))))
