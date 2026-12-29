import { NodeCrypto, NodeFileSystem, NodePath } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { EventSequenceNumber, type LiveStoreEvent } from "@livestore/common/schema"
import { SqliteClient } from "@effect/sql-sqlite-node"
import { Deferred, Effect, Fiber, FileSystem, Layer, Option, Path, Stream } from "effect"
import { SqlClient } from "effect/sql"
import { afterEach, beforeEach, vi } from "vitest"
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
const checkedAt = (filename: string) => <A, E>(effect: Effect.Effect<A, E, SyncHistory>) =>
  Effect.provide(effect, SyncHistory.layerChecked(filename).pipe(Layer.provide([NodeCrypto.layer, NodeFileSystem.layer])))

// The server's log, as Workspaces.test.ts captures it.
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
const blocks = (block: string) => records.filter((record) => record.block === block)

const seqNums = (received: ReadonlyArray<{ readonly event: LiveStoreEvent.Global.Encoded }>) =>
  received.map(({ event }) => event.seqNum)

describe("Sync history", () => {
  it.effect("a queued browser push cannot overtake the guarded local push", () =>
    inMemory(Effect.gen(function*() {
      const history = yield* SyncHistory
      const admitted = yield* Deferred.make<void>()
      const finish = yield* Deferred.make<void>()
      const writing = yield* Effect.forkChild(history.withHead!("store", 0, Effect.gen(function*() {
        yield* Deferred.succeed(admitted, undefined)
        yield* Deferred.await(finish)
        return "written"
      })))
      yield* Deferred.await(admitted)
      const pending = yield* Effect.forkChild(Effect.flip(history.append("store", [event(1)])), { startImmediately: true })
      yield* Effect.yieldNow
      assert.strictEqual(yield* history.head("store"), 0)
      yield* Deferred.succeed(finish, undefined)
      yield* Effect.yieldNow
      yield* history.appendLocal!("store", [event(1, "v1.ObjectCreated")])
      assert.deepStrictEqual(yield* Fiber.join(writing), Option.some("written"))
      assert.strictEqual((yield* Fiber.join(pending))._tag, "ServerAheadError")
      assert.isTrue(Option.isNone(yield* history.withHead!("store", 0, Effect.die("stale write"))))
      assert.strictEqual(yield* Effect.flip(history.withHead!("store", 1, Effect.fail("refused"))), "refused")
      assert.strictEqual(yield* history.head("store"), 1)
      yield* history.append("store", [event(2)])
    })))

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

  it.effect("reads one object's own events in one step, and names the files that ever had a content", () =>
    inMemory(Effect.gen(function*() {
      const history = yield* SyncHistory
      const a = "sha256:" + "a".repeat(64), b = "sha256:" + "b".repeat(64)
      const make = (seqNum: number, name: string, args: object): LiveStoreEvent.Global.Encoded => ({
        ...event(seqNum, name), args
      })
      yield* history.append("store", [
        make(1, "v1.ObjectCreated", { id: "one", name: "one.txt" }),
        make(2, "v1.FileVersionStarted", { id: "one", contentId: a }),
        make(3, "v1.ObjectCreated", { id: "two", name: "two.txt" }),
        make(4, "v1.FileVersionStarted", { id: "two", contentId: b }),
        make(5, "v1.FileVersionStarted", { id: "one", contentId: b }),
        make(6, "v1.ObjectRenamed", { id: "one", name: "renamed.txt" })
      ])
      yield* history.append("other", [make(1, "v1.FileVersionStarted", { id: "other-file", contentId: a })])
      assert.deepStrictEqual(seqNums(yield* history.about("store", "one")), [1, 2, 5, 6])
      assert.deepStrictEqual(seqNums(yield* history.about("store", "two")), [3, 4])
      assert.deepStrictEqual(yield* history.about("store", "none"), [])
      // A content a file held before and one it holds now; another store's history is not read.
      assert.deepStrictEqual([...(yield* history.holding("store", a))], ["one"])
      assert.deepStrictEqual([...(yield* history.holding("store", b))].sort(), ["one", "two"])
      assert.deepStrictEqual([...(yield* history.holding("store", "sha256:" + "c".repeat(64)))], [])
      yield* history.append("store", [make(7, "v1.FileVersionStarted", { id: "one", contentId: a })])
      assert.deepStrictEqual((yield* history.versionFiles("store")).map(({ contentId, fileId }) => [contentId, fileId]).sort(), [
        [a, "one"], [b, "one"], [b, "two"]
      ])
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

  // SPEC-116, AC-1.
  it.effect("gives a copy of the history file new backend IDs and leaves the original its own", () =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const path = yield* Path.Path
      const directory = yield* fs.makeTempDirectoryScoped({ prefix: "knowledge-os-sync-" })
      const original = path.join(directory, "original.sqlite")
      const copy = path.join(directory, "copy.sqlite")
      const first = yield* checkedAt(original)(Effect.gen(function*() {
        const history = yield* SyncHistory
        yield* history.append("one", events(1, 3))
        yield* history.append("two", events(1, 2))
        return { one: yield* history.backendId("one"), two: yield* history.backendId("two") }
      }))
      assert.strictEqual(blocks("SYNC_HISTORY_OPENED").at(-1)?.identity, "recorded")
      yield* fs.copyFile(original, copy)
      records = []

      const copied = yield* checkedAt(copy)(Effect.gen(function*() {
        const history = yield* SyncHistory
        const ids = { one: yield* history.backendId("one"), two: yield* history.backendId("two") }
        assert.deepStrictEqual(seqNums((yield* history.read("one", 0, 100)).events), [1, 2, 3])
        assert.deepStrictEqual(seqNums((yield* history.read("two", 0, 100)).events), [1, 2])
        assert.deepStrictEqual(history.rotatedFrom("one"), Option.some(first.one))
        assert.deepStrictEqual(history.rotatedFrom("two"), Option.some(first.two))
        return ids
      }))
      assert.notStrictEqual(copied.one, first.one)
      assert.notStrictEqual(copied.two, first.two)
      assert.notStrictEqual(copied.one, copied.two)
      assert.deepStrictEqual(blocks("SYNC_HISTORY_OPENED").map(({ identity, stores }) => ({ identity, stores })), [
        { identity: "copied", stores: 2 }
      ])
      const renewed = blocks("SYNC_BACKEND_ID_NEW")
      assert.deepStrictEqual(
        renewed.map(({ store, backend, reason, from }) => ({ store, backend, reason, from })).sort((a, b) => String(a.store).localeCompare(String(b.store))),
        [
          { store: "one", backend: copied.one, reason: "file_copied", from: first.one },
          { store: "two", backend: copied.two, reason: "file_copied", from: first.two }
        ]
      )
      assert.strictEqual(new Set(renewed.map((record) => record.operation_id)).size, 1)
      records = []

      yield* checkedAt(original)(Effect.gen(function*() {
        const history = yield* SyncHistory
        assert.strictEqual(yield* history.backendId("one"), first.one)
        assert.strictEqual(yield* history.backendId("two"), first.two)
        assert.deepStrictEqual(history.rotatedFrom("one"), Option.none())
      }))
      assert.deepStrictEqual(blocks("SYNC_HISTORY_OPENED").map(({ identity }) => identity), ["unchanged"])
      assert.deepStrictEqual(blocks("SYNC_BACKEND_ID_NEW"), [])

      yield* checkedAt(copy)(Effect.gen(function*() {
        const history = yield* SyncHistory
        assert.strictEqual(yield* history.backendId("one"), copied.one)
        assert.strictEqual(yield* history.backendId("two"), copied.two)
        assert.deepStrictEqual(history.rotatedFrom("one"), Option.none())
      }))
    }).pipe(Effect.scoped, Effect.provide(Layer.merge(NodeFileSystem.layer, NodePath.layer))))

  // SPEC-116, AC-2.
  it.effect("records the file of a history made before the record and rotates nothing", () =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const path = yield* Path.Path
      const directory = yield* fs.makeTempDirectoryScoped({ prefix: "knowledge-os-sync-" })
      const old = path.join(directory, "old.sqlite")
      const copy = path.join(directory, "copy.sqlite")
      // A file as a build before this version leaves it: no table, and no row of its migration.
      const id = yield* at(old)(Effect.gen(function*() {
        const history = yield* SyncHistory
        yield* history.append("store", events(1, 2))
        return yield* history.backendId("store")
      }))
      yield* Effect.gen(function*() {
        const sql = yield* SqlClient.SqlClient
        yield* sql`DROP TABLE history_file`
        yield* sql`DELETE FROM effect_sql_migrations WHERE migration_id = 2`
      }).pipe(Effect.provide(SqliteClient.layer({ filename: old })))
      yield* fs.copyFile(old, copy)
      const inode = (yield* fs.stat(copy)).ino
      records = []

      for (const identity of ["recorded", "unchanged"]) {
        yield* checkedAt(copy)(Effect.gen(function*() {
          const history = yield* SyncHistory
          assert.strictEqual(yield* history.backendId("store"), id)
          assert.deepStrictEqual(seqNums((yield* history.read("store", 0, 100)).events), [1, 2])
        }))
        assert.strictEqual(blocks("SYNC_HISTORY_OPENED").at(-1)?.identity, identity)
        const recorded = yield* Effect.gen(function*() {
          const sql = yield* SqlClient.SqlClient
          return yield* sql<{ inode: number }>`SELECT inode FROM history_file`
        }).pipe(Effect.provide(SqliteClient.layer({ filename: copy })))
        assert.deepStrictEqual(recorded.map((row) => Option.some(row.inode)), [inode])
      }
      assert.deepStrictEqual(blocks("SYNC_BACKEND_ID_NEW"), [])
    }).pipe(Effect.scoped, Effect.provide(Layer.merge(NodeFileSystem.layer, NodePath.layer))))

  // SPEC-116, part D: the line a customer's agent reads to learn that every browser of a store will stop.
  it.effect("says once, when it makes a store's backend ID, that the store has a new one", () =>
    inMemory(Effect.gen(function*() {
      const history = yield* SyncHistory
      const id = yield* history.backendId("store")
      yield* history.backendId("store")
      yield* history.append("store", events(1, 1))
      assert.deepStrictEqual(
        blocks("SYNC_BACKEND_ID_NEW").map(({ store, backend, reason }) => ({ store, backend, reason })),
        [{ store: "store", backend: id, reason: "new_store" }]
      )
      assert.strictEqual(blocks("SYNC_BACKEND_ID_NEW")[0]?.importance, 8)
    })))
})
