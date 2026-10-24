import { NodeCrypto, NodeFileSystem, NodePath } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { EventSequenceNumber, type LiveStoreEvent } from "@livestore/common/schema"
import { Effect, FileSystem, Layer, Path, Stream } from "effect"
import { SyncHistory } from "./SyncHistory.ts"

const event = (seqNum: number, name = "v1.ObjectRenamed"): LiveStoreEvent.Global.Encoded => ({
  name,
  args: { id: "dune", name: `name ${seqNum}` },
  seqNum: EventSequenceNumber.Global.make(seqNum),
  parentSeqNum: EventSequenceNumber.Global.make(seqNum - 1),
  clientId: "laptop",
  sessionId: "tab"
})
const events = (from: number, to: number) => Array.from({ length: to - from + 1 }, (_, i) => event(from + i))

const at = (filename: string) => <A, E>(effect: Effect.Effect<A, E, SyncHistory>) =>
  Effect.provide(effect, SyncHistory.layer(filename).pipe(Layer.provide(NodeCrypto.layer)))
const inMemory = at(":memory:")

const seqNums = (received: ReadonlyArray<{ readonly event: LiveStoreEvent.Global.Encoded }>) =>
  received.map(({ event }) => event.seqNum)

describe("Sync history", () => {
  it.effect("appends events after the last one and refuses a push whose parent is older", () =>
    inMemory(Effect.gen(function*() {
      const history = yield* SyncHistory
      yield* history.append("store", events(1, 3))
      // Another device pushes events it made on top of event 2, before it
      // pulled event 3.
      const refused = yield* Effect.flip(history.append("store", events(3, 4)))
      assert.strictEqual(refused._tag, "ServerAheadError")
      assert.strictEqual(refused.minimumExpectedNum, 3)
      yield* history.append("store", events(4, 5))
      assert.deepStrictEqual(seqNums((yield* history.read("store", 0, 100)).events), [1, 2, 3, 4, 5])
      // Each store has its own history.
      assert.deepStrictEqual((yield* history.read("other", 0, 100)).events, [])
      yield* history.append("other", events(1, 1))
    })))

  it.effect("reads the events after a cursor in pages and says how many follow", () =>
    inMemory(Effect.gen(function*() {
      const history = yield* SyncHistory
      yield* history.append("store", events(1, 250))
      const first = yield* history.read("store", 0, 100)
      assert.deepStrictEqual([first.events.length, first.remaining], [100, 150])
      const last = yield* history.read("store", 200, 100)
      assert.deepStrictEqual([seqNums(last.events)[0], last.events.length, last.remaining], [201, 50, 0])
      assert.deepStrictEqual(last.events[0]!.event, event(201))
    })))

  it.effect("tells subscribers about each batch appended after they subscribed", () =>
    inMemory(Effect.gen(function*() {
      const history = yield* SyncHistory
      yield* history.append("store", events(1, 1))
      const appended = yield* history.subscribe("store")
      yield* history.append("other", events(1, 1))
      yield* history.append("store", events(2, 3))
      const [batch] = yield* appended.pipe(Stream.take(1), Stream.runCollect)
      assert.deepStrictEqual(seqNums(batch!), [2, 3])
    }).pipe(Effect.scoped)))

  it.effect("keeps the history and the backend ID in its file across restarts", () =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const path = yield* Path.Path
      const file = path.join(yield* fs.makeTempDirectoryScoped({ prefix: "knowledge-os-sync-" }), "sync.sqlite")
      const before = yield* at(file)(Effect.gen(function*() {
        const history = yield* SyncHistory
        yield* history.append("store", events(1, 2))
        return yield* history.backendId("store")
      }))
      yield* at(file)(Effect.gen(function*() {
        const history = yield* SyncHistory
        assert.strictEqual(yield* history.backendId("store"), before)
        assert.deepStrictEqual(seqNums((yield* history.read("store", 0, 100)).events), [1, 2])
        yield* history.append("store", events(3, 3))
      }))
      // A store the server hasn't seen gets a backend ID of its own.
      assert.notStrictEqual(yield* at(file)(SyncHistory.use((history) => history.backendId("new"))), before)
    }).pipe(Effect.scoped, Effect.provide(Layer.merge(NodeFileSystem.layer, NodePath.layer))))
})
