// The server's own copy of the Lake, syncing with browsers through the history
// in this process, kept on disk across restarts.
import { NodeServices } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import * as LakeStore from "@knowledge-os/lake/LakeStore"
import { movedSystemTypes, systemRelationClasses, systemRelations, systemTypes } from "@knowledge-os/lake/SystemObjects"
import { allRows } from "@knowledge-os/lake/testing"
import { Caller, owner } from "@knowledge-os/lake/Caller"
import { Clock, ConfigProvider, Context, Duration, Effect, Exit, FileSystem, Layer, Option, Scope, Stream } from "effect"
import { existsSync } from "node:fs"
import { afterEach, beforeEach, vi } from "vitest"
import * as ServerLake from "./ServerLake.ts"
import { SyncHistory } from "./SyncHistory.ts"
import { browser, type Device, eventually, freshHistory, serverCopy, syncEndpoint } from "./testing.ts"
import { Objects } from "@knowledge-os/lake/operations"
import { Reads } from "@knowledge-os/lake/queries"

// Each device that boots before it has synced adds one creation event per
// built-in object, and one move per system type that moved (LakeStore.ts).
const systemEvents = systemTypes.length + systemRelationClasses.length + systemRelations.length + movedSystemTypes.length

const eventCount = (history: SyncHistory["Service"]) =>
  history.read(LakeStore.firstSpaceId, 0, 100_000).pipe(Effect.map(({ events }) => events.length))

// Whether the history holds an event about `id`.
const holds = (history: SyncHistory["Service"], id: string) =>
  history.read(LakeStore.firstSpaceId, 0, 100_000).pipe(
    Effect.map(({ events }) => events.some(({ event }) => JSON.stringify(event.args).includes(id)))
  )

const nameOn = (device: Device, id: string) =>
  device(Reads.get(id)).pipe(Effect.map((object) => object.name), Effect.orElseSucceed(() => ""))

const tempDirectory = Effect.gen(function*() {
  const fs = yield* FileSystem.FileSystem
  return yield* fs.makeTempDirectoryScoped()
})

describe("The server's copy of the Lake", () => {
  it.live("keeps its copy across a restart and is current as soon as it opens again", () =>
    Effect.gen(function*() {
      const history = yield* freshHistory
      const web = yield* browser(yield* syncEndpoint(history))
      const directory = yield* tempDirectory

      const first = yield* Scope.make()
      const server = yield* serverCopy(history, directory, first)
      const dune = yield* web(Objects.create({ name: "Dune" }))
      yield* eventually(Effect.map(nameOn(server.run, dune.id), (name) => name === "Dune"))
      yield* Scope.close(first, Exit.void)

      // The server is down, and the browser goes on.
      yield* web(Objects.rename({ id: dune.id, name: "Dune Messiah" }))
      const solaris = yield* web(Objects.create({ name: "Solaris" }))
      yield* eventually(holds(history, solaris.id))

      const restarted = yield* serverCopy(history, directory, yield* Effect.scope)
      // No waiting: the copy opens only once it has pulled what it missed.
      assert.strictEqual(yield* nameOn(restarted.run, dune.id), "Dune Messiah")
      assert.strictEqual(yield* nameOn(restarted.run, solaris.id), "Solaris")
      assert.deepStrictEqual(yield* restarted.run(allRows), yield* web(allRows))
    }).pipe(Effect.scoped, Effect.provide(NodeServices.layer)), 60_000)

  it.live("adds the built-in objects to an empty history, and none to a history that has them", () =>
    Effect.gen(function*() {
      const history = yield* freshHistory
      yield* serverCopy(history, yield* tempDirectory, yield* Effect.scope)
      yield* eventually(Effect.map(eventCount(history), (count) => count === systemEvents))
      // A device pushes in order, so once its first object has arrived, any
      // built-in objects it had added would have arrived before it.
      const second = yield* serverCopy(history, yield* tempDirectory, yield* Effect.scope)
      const dune = yield* second.run(Objects.create({ name: "Dune" }))
      yield* eventually(holds(history, dune.id))
      assert.strictEqual(yield* eventCount(history), systemEvents + 1)
    }).pipe(Effect.scoped, Effect.provide(NodeServices.layer)), 60_000)

  it.live("sends its changes to the browsers and takes theirs", () =>
    Effect.gen(function*() {
      const history = yield* freshHistory
      const server = yield* serverCopy(history, yield* tempDirectory, yield* Effect.scope)
      const web = yield* browser(yield* syncEndpoint(history))

      const dune = yield* server.run(Objects.create({ name: "Dune" }))
      yield* eventually(Effect.map(nameOn(web, dune.id), (name) => name === "Dune"))
      yield* web(Objects.rename({ id: dune.id, name: "Dune Messiah" }))
      yield* eventually(Effect.map(nameOn(server.run, dune.id), (name) => name === "Dune Messiah"))
    }).pipe(Effect.scoped, Effect.provide(NodeServices.layer)), 60_000)

  // SPEC-116, AC-4. A history of three pages (300 events), made by a browser and a first copy, which stay open.
  describe("the copy is carried over and given out only once it holds the history", () => {
    let records: Array<Record<string, unknown>> = []
    let spy: ReturnType<typeof vi.spyOn>
    beforeEach(() => {
      records = []
      spy = vi.spyOn(process.stderr, "write").mockImplementation((chunk: string | Uint8Array) => {
        for (const line of String(chunk).split("\n")) {
          if (line.startsWith("{")) records.push(JSON.parse(line) as Record<string, unknown>)
        }
        return true
      })
    })
    afterEach(() => spy.mockRestore())
    const blocks = (...names: ReadonlyArray<string>) => records.filter((record) => names.includes(String(record.block)))

    // At least 300 events, so three pages of 100. The first copy adds the built-in objects, and the rest are the browser's.
    const largeHistory = Effect.gen(function*() {
      const history = yield* freshHistory
      const web = yield* browser(yield* syncEndpoint(history))
      yield* serverCopy(history, yield* tempDirectory, yield* Effect.scope)
      yield* eventually(Effect.map(eventCount(history), (count) => count >= systemEvents))
      for (let n = 0; (yield* eventCount(history)) < 300; n++) yield* web(Objects.create({ name: `Object ${n}` }))
      // Until two reads of the count, a moment apart, agree: the browser's last pushes have reached the history.
      let total = yield* eventCount(history)
      for (;;) {
        yield* Effect.sleep(Duration.millis(100))
        const again = yield* eventCount(history)
        if (again === total) break
        total = again
      }
      assert.isAtLeast(total, 300)
      return { history, web, total }
    })

    const build = (history: SyncHistory["Service"], directory: string, timeout?: Duration.Duration) =>
      Effect.gen(function*() {
        const scope = yield* Effect.scope
        return yield* Layer.buildWithScope(
          ServerLake.layer(directory, LakeStore.firstSpaceId, timeout === undefined ? {} : { timeout }).pipe(
            Layer.provide(Layer.succeed(SyncHistory, history))
          ),
          scope
        )
      })

    const caller = Context.make(Caller, { channel: "ui", client: null, person: owner, run: null })

    it.live("fails rather than give out a copy whose last page has not gone out, and removes it", () =>
      Effect.gen(function*() {
        const { history } = yield* largeHistory
        // The first page goes out at once, the rest slowly, and the timeout falls between the two.
        const slow: SyncHistory["Service"] = {
          ...history,
          pull: (storeId, after, live) => {
            let pages = 0
            return history.pull(storeId, after, live).pipe(
              Stream.tap(() => pages++ === 0 ? Effect.void : Effect.sleep(Duration.seconds(2)))
            )
          }
        }
        const directory = `${yield* tempDirectory}/copy`
        records = []
        const exit = yield* Effect.exit(build(slow, directory, Duration.millis(500)))
        assert.isTrue(Exit.isFailure(exit))
        assert.deepStrictEqual(blocks("SERVER_LAKE_NOT_CAUGHT_UP").map((record) => record.failed), ["last_page_not_handed"])
        assert.deepStrictEqual(blocks("SERVER_LAKE_READY"), [])
        // The partial copy is gone, so the next start builds it afresh.
        assert.isFalse(existsSync(directory))
      }).pipe(Effect.scoped, Effect.provide(NodeServices.layer)), 60_000)

    it.live("gives out a copy that holds every event of the history, with the default timeout", () =>
      Effect.gen(function*() {
        const { history, total, web } = yield* largeHistory
        records = []
        const context = yield* build(history, yield* tempDirectory)
        assert.strictEqual(yield* LakeStore.appliedHead.pipe(Effect.provideContext(context)), total)
        const rows = yield* allRows.pipe(Effect.provideContext(Context.merge(context, caller)))
        assert.deepStrictEqual(rows, yield* web(allRows))
        const [ready] = blocks("SERVER_LAKE_READY")
        assert.deepStrictEqual([ready?.from, ready?.start, ready?.applied], ["new", 0, total])
      }).pipe(Effect.scoped, Effect.provide(NodeServices.layer)), 60_000)

    it.live("fails at once when the pull fails", () =>
      Effect.gen(function*() {
        const { history } = yield* largeHistory
        const failing: SyncHistory["Service"] = {
          ...history,
          pull: (storeId, after, live) =>
            history.pull(storeId, after, live).pipe(
              Stream.take(1),
              Stream.concat(Stream.fromEffect(Effect.die(new Error("the pull failed"))))
            )
        }
        const directory = yield* tempDirectory
        records = []
        const began = yield* Clock.currentTimeMillis
        const exit = yield* Effect.exit(build(failing, directory))
        const took = (yield* Clock.currentTimeMillis) - began
        assert.isTrue(Exit.isFailure(exit))
        assert.isBelow(took, 5_000)
        assert.deepStrictEqual(blocks("SERVER_LAKE_FAILED").map((record) => record.reason), ["shutdown_during_boot"])
      }).pipe(Effect.scoped, Effect.provide(NodeServices.layer)), 60_000)

    // The data directory's own stack, as a workspace builds it.
    const stack = (dataDir: string) =>
      ServerLake.layerConfig.pipe(
        Layer.provideMerge(SyncHistory.layerConfig),
        Layer.provide(NodeServices.layer),
        Layer.provide(ConfigProvider.layer(ConfigProvider.fromUnknown({ DATA_DIR: dataDir })))
      )

    // A data directory whose history holds a few events and whose copy is on disk, closed. Returns the objects its copy
    // reads and its directory.
    const closedDataDirectory = Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const dataDir = yield* tempDirectory
      const first = yield* Scope.make()
      const context = yield* Layer.buildWithScope(stack(dataDir), first)
      const history = Context.get(context, SyncHistory)
      const web = yield* browser(yield* syncEndpoint(history))
      const dune = yield* web(Objects.create({ name: "Dune" }))
      yield* eventually(Effect.map(nameOn((effect) => Effect.provideContext(effect, Context.merge(context, caller)), dune.id), (name) => name === "Dune"))
      const rows = yield* allRows.pipe(Effect.provideContext(Context.merge(context, caller)))
      yield* Scope.close(first, Exit.void)
      assert.isTrue(yield* fs.exists(`${dataDir}/lake`))
      return { dataDir, rows }
    })

    const filesOf = (directory: string) =>
      Effect.gen(function*() {
        const fs = yield* FileSystem.FileSystem
        const found: Record<string, number> = {}
        for (const file of yield* fs.readDirectory(directory, { recursive: true })) {
          const info = yield* fs.stat(`${directory}/${file}`)
          if (info.type === "File") found[file] = Option.getOrThrow(info.ino)
        }
        return found
      })

    it.live("carries the copy over to the new ID when the data directory is copied as a whole", () =>
      Effect.gen(function*() {
        const fs = yield* FileSystem.FileSystem
        const { dataDir, rows } = yield* closedDataDirectory
        const copied = yield* tempDirectory
        yield* fs.remove(copied, { recursive: true })
        yield* fs.copy(dataDir, copied)
        const [oldId] = yield* fs.readDirectory(`${copied}/lake`)
        const before = yield* filesOf(`${copied}/lake/${oldId}`)
        assert.isAbove(Object.keys(before).length, 0)
        records = []

        const context = yield* Layer.buildWithScope(stack(copied), yield* Effect.scope)
        const [newId, ...others] = yield* fs.readDirectory(`${copied}/lake`)
        assert.deepStrictEqual(others, [])
        assert.notStrictEqual(newId, oldId)
        assert.strictEqual(newId, yield* Context.get(context, SyncHistory).backendId(LakeStore.firstSpaceId))
        // The store's files are the ones copied, renamed with their directory, not built again.
        assert.deepStrictEqual(yield* filesOf(`${copied}/lake/${newId}`), before)
        assert.deepStrictEqual(yield* allRows.pipe(Effect.provideContext(Context.merge(context, caller))), rows)
        assert.deepStrictEqual(
          blocks("SYNC_BACKEND_ID_NEW", "SERVER_LAKE_READY").map(({ block, reason, from }) => ({ block, reason, from })),
          [
            { block: "SYNC_BACKEND_ID_NEW", reason: "file_copied", from: oldId },
            { block: "SERVER_LAKE_READY", reason: undefined, from: "carried" }
          ]
        )
      }).pipe(Effect.scoped, Effect.provide(NodeServices.layer)), 60_000)

    it.live("builds the copy afresh when the copied data directory has no lake folder", () =>
      Effect.gen(function*() {
        const fs = yield* FileSystem.FileSystem
        const { dataDir, rows } = yield* closedDataDirectory
        const copied = yield* tempDirectory
        yield* fs.remove(copied, { recursive: true })
        yield* fs.copy(dataDir, copied)
        yield* fs.remove(`${copied}/lake`, { recursive: true })
        records = []

        const context = yield* Layer.buildWithScope(stack(copied), yield* Effect.scope)
        assert.deepStrictEqual(yield* fs.readDirectory(`${copied}/lake`), [yield* Context.get(context, SyncHistory).backendId(LakeStore.firstSpaceId)])
        assert.deepStrictEqual(yield* allRows.pipe(Effect.provideContext(Context.merge(context, caller))), rows)
        assert.deepStrictEqual(blocks("SERVER_LAKE_READY").map((record) => record.from), ["new"])
      }).pipe(Effect.scoped, Effect.provide(NodeServices.layer)), 60_000)
  })
})
