// The server's own copy of the Lake, syncing with browsers through the history
// in this process, kept on disk across restarts.
import { NodeServices } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { Lake } from "@knowledge-os/lake/Lake"
import * as LakeStore from "@knowledge-os/lake/LakeStore"
import { systemRelationClasses, systemRelations, systemTypes } from "@knowledge-os/lake/SystemObjects"
import { allRows } from "@knowledge-os/lake/testing"
import { Effect, Exit, FileSystem, Scope } from "effect"
import { browser, type Device, eventually, freshHistory, serverCopy, syncEndpoint } from "./testing.ts"
import type { SyncHistory } from "./SyncHistory.ts"

// Each device that boots before it has synced adds one creation event per
// built-in object (LakeStore.ts).
const systemEvents = systemTypes.length + systemRelationClasses.length + systemRelations.length

const eventCount = (history: SyncHistory["Service"]) =>
  history.read(LakeStore.firstSpaceId, 0, 100_000).pipe(Effect.map(({ events }) => events.length))

// Whether the history holds an event about `id`.
const holds = (history: SyncHistory["Service"], id: string) =>
  history.read(LakeStore.firstSpaceId, 0, 100_000).pipe(
    Effect.map(({ events }) => events.some(({ event }) => JSON.stringify(event.args).includes(id)))
  )

const nameOn = (device: Device, id: string) =>
  device(Lake.use((lake) => lake.get(id))).pipe(Effect.map((object) => object.name), Effect.orElseSucceed(() => ""))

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
      const dune = yield* web(Lake.use((lake) => lake.createObject({ name: "Dune" })))
      yield* eventually(Effect.map(nameOn(server.run, dune.id), (name) => name === "Dune"))
      yield* Scope.close(first, Exit.void)

      // The server is down, and the browser goes on.
      yield* web(Lake.use((lake) => lake.rename({ id: dune.id, name: "Dune Messiah" })))
      const solaris = yield* web(Lake.use((lake) => lake.createObject({ name: "Solaris" })))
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
      const dune = yield* second.run(Lake.use((lake) => lake.createObject({ name: "Dune" })))
      yield* eventually(holds(history, dune.id))
      assert.strictEqual(yield* eventCount(history), systemEvents + 1)
    }).pipe(Effect.scoped, Effect.provide(NodeServices.layer)), 60_000)

  it.live("sends its changes to the browsers and takes theirs", () =>
    Effect.gen(function*() {
      const history = yield* freshHistory
      const server = yield* serverCopy(history, yield* tempDirectory, yield* Effect.scope)
      const web = yield* browser(yield* syncEndpoint(history))

      const dune = yield* server.run(Lake.use((lake) => lake.createObject({ name: "Dune" })))
      yield* eventually(Effect.map(nameOn(web, dune.id), (name) => name === "Dune"))
      yield* web(Lake.use((lake) => lake.rename({ id: dune.id, name: "Dune Messiah" })))
      yield* eventually(Effect.map(nameOn(server.run, dune.id), (name) => name === "Dune Messiah"))
    }).pipe(Effect.scoped, Effect.provide(NodeServices.layer)), 60_000)
})
