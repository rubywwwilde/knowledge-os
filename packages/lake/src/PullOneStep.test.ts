// A pull is saved whole or not at all (patches/@livestore__common@0.5.0.patch, `headAndRollback`). LiveStore 0.5
// saved how far the backend's history goes, then deleted the device's own unsent events that a rebase replaces, and only
// then saved the pulled events with the rebased ones. A page closed between those writes, or an event among them that
// this version of the app can't read, lost the unsent events: the next start had nothing left to send.
//
// Restart.test.ts makes by hand the states an earlier version left; these tests run a real pull, stop it before each of
// its writes or make it fail, and start the device on what is on disk then.
import { NodeCrypto, NodeFileSystem, NodePath } from "@effect/platform-node"
import { assert, describe, it, vi } from "@effect/vitest"
import { makeAdapter } from "@livestore/adapter-node"
import { type SqliteDb, SyncBackend as Backend, type SyncBackend } from "@livestore/common"
import { LiveStoreEvent } from "@livestore/common/schema"
import { makeMockSyncBackend, type MockSyncBackend } from "@livestore/common/sync"
import { queryDb, State } from "@livestore/livestore"
import { Deferred, Duration, Effect, Exit, Fiber, FileSystem, Layer, Queue, Scheduler, Schema, Stream } from "effect"
import fs from "node:fs"
import { syncBuiltinESMExports } from "node:module"
import { join } from "node:path"
import * as LakeStore from "./LakeStore.ts"
import { Objects } from "./operations/index.ts"
import { makeLakeSchema } from "./Schema.ts"
import { allRows, eventually, has, lakeOn, type OnDevice, type Provided, settled, storeFile, syncedDevice, timesCreated, webApp } from "./testing.ts"

const services = Layer.merge(NodeFileSystem.layer, NodePath.layer)
const tempDir = Effect.flatMap(FileSystem.FileSystem, (files) => files.makeTempDirectoryScoped({ prefix: "knowledge-os-one-step-" }))

// The laptop has a client document, as the web app has its tabs' state: its events stay on the laptop, among the
// pending ones, and a rebase replaces them too.
const note = State.SQLite.clientDocument({ name: "note", schema: Schema.Struct({ text: Schema.String }), default: { value: { text: "" } } })
const schema = makeLakeSchema({ note })
const writeNote = (on: OnDevice, text: string) =>
  on(LakeStore.LakeStore.use((store) => Effect.sync(() => store.setDocument(note.set({ text }, "laptop")))))

type Sent = Array<LiveStoreEvent.Global.Encoded>

// Everything devices send to `backend`, in order, for as long as the scope lasts.
const sentTo = (backend: MockSyncBackend) =>
  Effect.gen(function*() {
    const sent: Sent = []
    yield* Effect.forkScoped(Stream.runForEach(backend.pushedEvents, (event) => Effect.sync(() => void sent.push(event))))
    return sent
  })

const timesNamed = (sent: Sent, name: string) => sent.filter(({ args }) => (args as { name?: string }).name === name).length

// The files of the Lake in `dir` before each write, truncation and deletion that `effect` makes in the file system,
// which is what a process killed at that moment leaves there, with what the backend had by then. Equal states are kept once.
const stopsOf = <A, E, R>(dir: string, sent: Sent, effect: Effect.Effect<A, E, R>) =>
  Effect.scoped(Effect.gen(function*() {
    const store = join(dir, LakeStore.firstSpaceId)
    const stops = new Map<string, { readonly files: ReadonlyArray<readonly [string, Buffer]>; readonly sent: Sent }>()
    const keep = () => {
      const files = fs.readdirSync(store).sort().map((name) => [name, fs.readFileSync(join(store, name))] as const)
      const key = [sent.length, ...files.map(([name, data]) => `${name}:${data.toString("base64")}`)].join("|")
      if (!stops.has(key)) stops.set(key, { files, sent: [...sent] })
    }
    yield* Effect.acquireRelease(
      Effect.sync(() => {
        const spies = (["writeSync", "ftruncateSync", "unlinkSync"] as const).map((name) => {
          const real = fs[name] as (...args: ReadonlyArray<unknown>) => unknown
          return vi.spyOn(fs, name).mockImplementation(((...args: ReadonlyArray<unknown>) => {
            keep()
            return real(...args)
          }) as never)
        })
        syncBuiltinESMExports()
        return spies
      }),
      (spies) =>
        Effect.sync(() => {
          for (const spy of spies) spy.mockRestore()
          syncBuiltinESMExports()
        })
    )
    yield* effect
    return [...stops.values()]
  }))

describe("A pull stopped halfway", () => {
  // With fewer events pulled than unsent, the saved head used to land among the unsent events, and the next start took
  // those below it for sent.
  it.live.each([
    { unsent: ["Notes on Dune", "More notes on Dune"], pulled: ["Dune Messiah", "Children of Dune", "God Emperor of Dune"] },
    { unsent: ["Notes on Dune", "More notes on Dune", "Last notes on Dune"], pulled: ["Dune Messiah"] }
  ])("loses none of $unsent.length unsent changes and sends each once, whichever write it was stopped before", ({ unsent, pulled }) =>
    Effect.gen(function*() {
      const backend = yield* makeMockSyncBackend({ startConnected: true })
      const sent = yield* sentTo(backend)
      const dir = yield* tempDir
      const phone = yield* syncedDevice(backend, "phone")
      const dune = yield* phone.run(Objects.create({ name: "Dune" }))
      const stops = yield* Effect.scoped(Effect.gen(function*() {
        const laptop = yield* syncedDevice(backend, "laptop", { dir, schema })
        yield* eventually(has(laptop.run, dune.id))
        yield* settled(laptop.run)
        yield* laptop.online(false)
        yield* writeNote(laptop.run, "Reading Dune")
        for (const name of unsent) yield* laptop.run(Objects.create({ name }))
        for (const name of pulled) yield* phone.run(Objects.create({ name }))
        yield* settled(phone.run)
        return yield* stopsOf(dir, sent, Effect.andThen(laptop.online(true), settled(laptop.run)))
      }))

      const lost: Array<string> = []
      yield* Effect.forEach(stops, (stop, at) =>
        Effect.scoped(Effect.gen(function*() {
          const backend = yield* makeMockSyncBackend({ startConnected: true })
          yield* backend.advance(...stop.sent)
          const later = yield* sentTo(backend)
          const dir = yield* tempDir
          fs.mkdirSync(join(dir, LakeStore.firstSpaceId))
          for (const [name, data] of stop.files) fs.writeFileSync(join(dir, LakeStore.firstSpaceId, name), data)
          const laptop = yield* syncedDevice(backend, "laptop", { dir, schema })
          const tablet = yield* syncedDevice(backend, "tablet")
          const same = Effect.gen(function*() {
            yield* settled(laptop.run)
            return JSON.stringify(yield* laptop.run(allRows)) === JSON.stringify(yield* tablet.run(allRows))
          })
          const agree = yield* eventually(same).pipe(Effect.orElseSucceed(() => false))
          const all = [...stop.sent, ...later]
          const wrong = [...unsent, ...pulled].filter((name) => timesNamed(all, name) !== 1).map((name) => `${name} ${timesNamed(all, name)} times`)
          if (!agree || wrong.length > 0) lost.push(`stop ${at}: ${wrong.join(", ") || "the history is whole"}${agree ? "" : ", the laptop and the tablet differ"}`)
        })), { concurrency: 8, discard: true })
      assert.isAtLeast(stops.length, 20, "the pull was stopped at many points")
      assert.deepStrictEqual(lost, [])
    }).pipe(Effect.scoped, Effect.provide(services)), 120_000)
})

// Starts the laptop with the web app's settings, where LiveStore ignores the errors of its sync (apps/web/src/lake/worker.ts),
// and gives what its page hears when the store stops. Its first pull arrives once the store has started. Closing a store
// that stopped at an error may die of the same error, which says nothing new.
const stoppedOf = (backend: MockSyncBackend, dir: string) =>
  Effect.gen(function*() {
    const started = yield* Deferred.make<void>()
    const connection = (sync: SyncBackend.SyncBackend): SyncBackend.SyncBackend => ({
      ...sync,
      pull: (cursor, options) => sync.pull(cursor, options).pipe(Stream.tap(() => Deferred.await(started)))
    })
    const adapter = makeAdapter({
      storage: { type: "fs", baseDirectory: dir },
      clientId: "laptop",
      sync: { backend: () => Effect.map(backend.makeSyncBackend, connection) }
    })
    const why = yield* Deferred.make<unknown>()
    yield* Effect.exit(Effect.scoped(Effect.gen(function*() {
      const context = yield* Layer.build(lakeOn(adapter, schema))
      yield* Deferred.succeed(started, undefined)
      const { stopped } = yield* Effect.provideContext(LakeStore.LakeStore, context)
      yield* Deferred.succeed(why, yield* stopped)
    }).pipe(Effect.timeout(Duration.seconds(5)))))
    return yield* Deferred.await(why).pipe(Effect.timeout(Duration.seconds(1)))
  })

// Everything the two files of the Lake in `dir` hold: the backend head, the events and every table with its rows.
const contents = (dir: string) =>
  Effect.scoped(Effect.gen(function*() {
    const all: Record<string, unknown> = {}
    for (const kind of ["eventlog", "state"] as const) {
      const db = yield* storeFile(dir, kind)
      for (const { name } of db.prepare("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name").all() as Array<{ name: string }>) {
        all[`${kind}.${name}`] = db.prepare(`SELECT * FROM "${name}"`).all().map((row) => JSON.stringify(row)).sort()
      }
    }
    return all
  }))

// The laptop on disk with one unsent change, and an event of the phone's that takes its number.
const behind = Effect.gen(function*() {
  const backend = yield* makeMockSyncBackend({ startConnected: true })
  const sent = yield* sentTo(backend)
  const dir = yield* tempDir
  const phone = yield* syncedDevice(backend, "phone")
  const dune = yield* phone.run(Objects.create({ name: "Dune" }))
  const notes = yield* Effect.scoped(Effect.gen(function*() {
    const laptop = yield* syncedDevice(backend, "laptop", { dir, schema })
    yield* eventually(has(laptop.run, dune.id))
    yield* settled(laptop.run)
    yield* laptop.online(false)
    yield* writeNote(laptop.run, "Reading Dune")
    return yield* laptop.run(Objects.create({ name: "Notes on Dune" }))
  }))
  const messiah = yield* phone.run(Objects.create({ name: "Dune Messiah" }))
  const { upstreamHead } = yield* settled(phone.run)
  return { backend, sent, dir, notes, messiah, head: upstreamHead.global }
})

// The laptop starts once more, now able to save the pull: it has both changes, and its own was sent once. A new device
// shows the history: in one process a store that stops takes every other store with its ID along, the phone's too.
const startsAgain = ({ backend, dir, messiah, notes, sent }: Effect.Success<typeof behind>) =>
  Effect.scoped(Effect.gen(function*() {
    const laptop = yield* syncedDevice(backend, "laptop", { dir, schema })
    const tablet = yield* syncedDevice(backend, "tablet")
    yield* eventually(has(tablet.run, notes.id))
    yield* settled(laptop.run)
    assert.isTrue(yield* has(laptop.run, messiah.id))
    assert.strictEqual(JSON.stringify(yield* laptop.run(allRows)), JSON.stringify(yield* tablet.run(allRows)))
    assert.strictEqual(timesNamed(sent, "Notes on Dune"), 1)
  }))

// The names and messages of an error and of what caused it.
const chainOf = (error: unknown): ReadonlyArray<string> => {
  const chain: Array<string> = []
  for (let value = error as { name?: string; message?: string; cause?: unknown } | undefined; value !== undefined && value !== null && chain.length < 16; value = value.cause as typeof value) {
    chain.push(String(value.name), String(value.message))
  }
  return chain
}

describe("A pull that can't be saved", () => {
  it.live("changes nothing on the device and stops its store, when the database refuses one of its events", () =>
    Effect.gen(function*() {
      const setup = yield* behind
      const { backend, dir, sent } = setup
      const refuse = (sql: string) => Effect.scoped(Effect.map(storeFile(dir, "state"), (state) => state.exec(sql)))
      yield* refuse("CREATE TRIGGER refuse BEFORE INSERT ON objects WHEN NEW.name = 'Notes on Dune' BEGIN SELECT RAISE(ABORT, 'refused'); END")
      const before = yield* contents(dir)
      assert.include(chainOf(yield* stoppedOf(backend, dir)).join(), "refused")
      assert.deepStrictEqual(yield* contents(dir), before)
      assert.strictEqual(timesNamed(sent, "Notes on Dune"), 0, "nothing of a pull that wasn't saved is sent")
      yield* refuse("DROP TRIGGER refuse")
      yield* startsAgain(setup)
    }).pipe(Effect.scoped, Effect.provide(services)), 30_000)

  it.live("keeps a change of its own that this version of the app can't read, for the version that can", () =>
    Effect.gen(function*() {
      const setup = yield* behind
      const { backend, dir, notes } = setup
      // A newer version's shape of the event, then the version that knows it.
      const rewrite = (from: string, to: string) =>
        Effect.scoped(Effect.map(storeFile(dir, "eventlog"), (eventlog) =>
          eventlog.prepare("UPDATE eventlog SET argsJson = replace(argsJson, ?, ?) WHERE json_extract(argsJson, '$.id') = ?").run(from, to, notes.id)))
      yield* rewrite('"name":', '"newer":')
      const before = yield* contents(dir)
      for (const _ of [1, 2]) {
        assert.include(chainOf(yield* stoppedOf(backend, dir)), "SchemaError")
        assert.deepStrictEqual(yield* contents(dir), before)
      }
      yield* rewrite('"newer":', '"name":')
      yield* startsAgain(setup)
    }).pipe(Effect.scoped, Effect.provide(services)), 30_000)

  it.live("keeps its unsent changes when another device made an event it can't read", () =>
    Effect.gen(function*() {
      const { backend, dir, head, sent } = yield* behind
      const last = sent.at(-1)!
      yield* backend.advance(LiveStoreEvent.Global.Encoded.make({ ...last, args: { newer: true }, seqNum: (head + 1) as never, parentSeqNum: head as never }))
      const before = yield* contents(dir)
      assert.include(chainOf(yield* stoppedOf(backend, dir)), "SchemaError")
      assert.deepStrictEqual(yield* contents(dir), before)
    }).pipe(Effect.scoped, Effect.provide(services)), 30_000)
})

// A connection that gives what is longer than `size` in pages, as the sync server does, each once the test lets it through.
const inPages = (size: number, through: Queue.Dequeue<void>) => (sync: SyncBackend.SyncBackend): SyncBackend.SyncBackend => ({
  ...sync,
  pull: (cursor, options) =>
    sync.pull(cursor, options).pipe(
      Stream.flatMap((item) => {
        if (item.batch.length <= size) return Stream.make(item)
        return Stream.fromIterable(Array.from({ length: Math.ceil(item.batch.length / size) }, (_, page) => {
          const remaining = item.batch.length - (page + 1) * size
          return {
            batch: item.batch.slice(page * size, (page + 1) * size),
            pageInfo: remaining > 0 ? Backend.pageInfoMoreKnown(remaining) : Backend.pageInfoNoMore
          }
        })).pipe(Stream.tap(() => Queue.take(through)))
      })
    )
})

// The laptop as a browser runs it: an operation doesn't wait for the disk, LiveStore ignores the errors of its sync, and the
// leader is in a worker, so that a push which the tab gives up arrives all the same.
const inBrowser = Effect.fnUntraced(function*(
  backend: MockSyncBackend, dir: string, connection: (sync: SyncBackend.SyncBackend) => SyncBackend.SyncBackend = (sync) => sync,
  // Milliseconds that a change takes to get to the leader.
  away = 0
) {
  const adapter = makeAdapter({
    storage: { type: "fs", baseDirectory: dir },
    clientId: "laptop",
    sync: { backend: () => Effect.map(backend.makeSyncBackend, connection) },
    testing: {
      overrides: {
        clientSession: {
          leaderThreadProxy: ({ events }) => ({
            events: { ...events, push: (batch) => Effect.flatMap(Effect.forkDetach(Effect.andThen(Effect.sleep(away), events.push(batch))), Fiber.join) }
          })
        }
      }
    }
  })
  const context = yield* Layer.build(LakeStore.layer(adapter, { durability: "local", builtIns: "receive", schema }).pipe(Layer.provideMerge(NodeCrypto.layer), Layer.merge(webApp)))
  const run = <A, E>(effect: Effect.Effect<A, E, Provided>) => Effect.provideContext(effect, context)
  return { run, store: yield* run(LakeStore.LakeStore) }
})

// Closing a store that stopped at an error may die of the same error, which says nothing new: `effect` gives its result first.
const closing = <A, E, R>(effect: Effect.Effect<A, E, R>) =>
  Effect.gen(function*() {
    const result = yield* Deferred.make<A, E>()
    yield* Effect.exit(Effect.scoped(Effect.onExit(effect, (exit) => Deferred.done(result, exit))))
    return yield* Deferred.await(result)
  })

// `count` more changes that another device makes after `last`, the last one of the history, which created an object.
const chaptersAfter = (last: LiveStoreEvent.Global.Encoded, count: number) =>
  Array.from({ length: count }, (_, i) =>
    LiveStoreEvent.Global.Encoded.make({
      ...last,
      args: { ...last.args as object, id: `chapter-${i}`, name: `Chapter ${i}` },
      seqNum: (last.seqNum + i + 1) as never,
      parentSeqNum: (last.seqNum + i) as never
    }))

const refuseOneCommit = (db: SqliteDb) => {
  const execute = db.execute.bind(db) as (...args: ReadonlyArray<unknown>) => void
  let refused = false
  const refusing = (...args: ReadonlyArray<unknown>) => {
    if (args[0] === "COMMIT" && !refused) {
      refused = true
      throw new Error("disk I/O error")
    }
    execute(...args)
  }
  Object.assign(db, { execute: refusing })
}

describe("A change made while a pull goes on", () => {
  // Two pages of 60 changes of the phone's for the laptop, which has everything before them, and the laptop's own change
  // between the two. The second page can't be saved when `failing`: its last event is "unreadable" for this version of the app,
  // or the eventlog refuses the "commit", after the tables have committed.
  const between = <A, E, R>(
    failing: "unreadable" | "commit" | undefined,
    then: (laptop: Effect.Success<ReturnType<typeof inBrowser>>) => Effect.Effect<A, E, R>
  ) =>
    Effect.gen(function*() {
      const backend = yield* makeMockSyncBackend({ startConnected: true })
      const sent = yield* sentTo(backend)
      const dir = yield* tempDir
      // The phone is closed by then: in one process a store that stops takes every other store with its ID along.
      const dune = yield* Effect.scoped(Effect.flatMap(syncedDevice(backend, "phone"), (phone) =>
        Effect.tap(phone.run(Objects.create({ name: "Dune" })), settled(phone.run))))
      const pages = chaptersAfter(sent.at(-1)!, 120)
      const received = failing === "unreadable" ? [...pages.slice(0, -1), { ...pages.at(-1)!, args: { newer: true } }] : pages
      const result = yield* closing(Effect.gen(function*() {
        const through = yield* Queue.unbounded<void>()
        const laptop = yield* inBrowser(backend, dir, inPages(60, through))
        // LiveStore leaves the leader it started last here.
        const eventlog = (globalThis as unknown as { __leaderThreadCtx: { dbEventlog: SqliteDb } }).__leaderThreadCtx.dbEventlog
        yield* eventually(has(laptop.run, dune.id))
        yield* settled(laptop.run)
        yield* backend.advance(...received)
        yield* Queue.offer(through, undefined)
        yield* eventually(has(laptop.run, "chapter-59"))
        yield* laptop.run(Objects.create({ name: "Notes on Dune" }))
        yield* Effect.sleep(Duration.millis(50))
        if (failing === "commit") refuseOneCommit(eventlog)
        yield* Queue.offer(through, undefined)
        return yield* then(laptop)
      }))
      return { result, dir, sent, before: [...sent, ...pages] }
    })

  // LiveStore 0.5 refused the renumbered change against an admission fence that the pull had overtaken, and the tab then
  // waited for a next pull: this change, and every later one, was sent only once another device had made one.
  it.live("is sent when the pull ends, and doesn't wait for another device", () =>
    Effect.gen(function*() {
      const { sent } = yield* between(undefined, (laptop) => settled(laptop.run))
      assert.strictEqual(timesNamed(sent, "Notes on Dune"), 1)
    }).pipe(Effect.scoped, Effect.provide(services)), 30_000)

  it.live("is saved before the store stops at a page it can't save, and is sent once by the version that can", () =>
    Effect.gen(function*() {
      const { before, dir, result, sent } = yield* between("unreadable", ({ store }) =>
        Effect.map(store.stopped, (stopped) => ({ stopped, unsaved: store.unsaved() })))
      assert.include(chainOf(result.stopped), "SchemaError")
      assert.strictEqual(result.unsaved, 0)
      assert.strictEqual(yield* timesCreated(dir, "Notes on Dune"), 1)
      assert.strictEqual(timesNamed(sent, "Notes on Dune"), 0, "the history goes on past what the laptop has")
      const backend = yield* makeMockSyncBackend({ startConnected: true })
      yield* backend.advance(...before)
      const later = yield* sentTo(backend)
      const laptop = yield* inBrowser(backend, dir)
      const tablet = yield* syncedDevice(backend, "tablet")
      yield* settled(laptop.run)
      yield* eventually(Effect.map(tablet.run(allRows), (rows) => JSON.stringify(rows).includes("Notes on Dune")))
      assert.strictEqual(timesNamed(later, "Notes on Dune"), 1)
      assert.strictEqual(JSON.stringify(yield* laptop.run(allRows)), JSON.stringify(yield* tablet.run(allRows)))
    }).pipe(Effect.scoped, Effect.provide(services)), 30_000)

  // More of them than the leader takes at once (10), made one after another while more pages come. After each page the tab gives
  // them new numbers and sends them again, and the leader still holds those it was sent before: they must not stand in the way
  // of the new ones, or the tab waits for a page that never comes.
  it.live("is saved before the store stops, as is every other one made since the pull began", () =>
    Effect.gen(function*() {
      const [pages, size, changes] = [5, 20, 60]
      const backend = yield* makeMockSyncBackend({ startConnected: true })
      const sent = yield* sentTo(backend)
      const dir = yield* tempDir
      const dune = yield* Effect.scoped(Effect.flatMap(syncedDevice(backend, "phone"), (phone) =>
        Effect.tap(phone.run(Objects.create({ name: "Dune" })), settled(phone.run))))
      yield* Effect.scoped(Effect.flatMap(inBrowser(backend, dir), (laptop) => Effect.andThen(eventually(has(laptop.run, dune.id)), settled(laptop.run))))
      const chapters = chaptersAfter(sent.at(-1)!, pages * size)
      yield* backend.advance(...chapters.slice(0, -1), { ...chapters.at(-1)!, args: { newer: true } })
      const names = Array.from({ length: changes }, (_, i) => `Note ${i}`)
      const { stopped, unsaved } = yield* closing(Effect.gen(function*() {
        const through = yield* Queue.unbounded<void>()
        const { run, store } = yield* inBrowser(backend, dir, inPages(size, through))
        for (let page = 1; page < pages; page++) {
          yield* Queue.offer(through, undefined)
          yield* eventually(has(run, `chapter-${page * size - 1}`))
          for (const name of names.filter((_, i) => i % (pages - 1) === page - 1)) yield* run(Objects.create({ name }))
        }
        yield* Queue.offer(through, undefined)
        return { stopped: yield* store.stopped, unsaved: store.unsaved() }
      }))
      assert.include(chainOf(stopped), "SchemaError")
      assert.strictEqual(unsaved, 0)
      const saved = yield* Effect.forEach(names, (name) => timesCreated(dir, name))
      assert.deepStrictEqual(names.filter((_, i) => saved[i] !== 1), [])
      assert.deepStrictEqual(names.filter((name) => timesNamed(sent, name) !== 0), [])
    }).pipe(Effect.scoped, Effect.provide(services)), 60_000)

  // The tables are then ahead of the eventlog, and the next start builds them again when it finds that the two end at
  // different events. The change that waited, saved on top, could bring the two to the same end.
  it.live("is not saved on tables that are ahead of their eventlog, and counts as unsaved", () =>
    Effect.gen(function*() {
      const { dir, result } = yield* between("commit", ({ store }) =>
        Effect.map(store.stopped, (stopped) => ({ stopped, unsaved: store.unsaved() })))
      assert.include(chainOf(result.stopped).join(), "disk I/O error")
      assert.strictEqual(result.unsaved, 1)
      // Without a connection, so that what the tables have comes from this device's own files.
      const laptop = yield* inBrowser(yield* makeMockSyncBackend({ startConnected: false }), dir)
      const rows = JSON.stringify(yield* laptop.run(allRows))
      const inBoth = Effect.fnUntraced(function*(name: string) {
        return [rows.includes(`"${name}"`), (yield* timesCreated(dir, name)) === 1]
      })
      assert.deepStrictEqual(yield* inBoth("Chapter 59"), [true, true])
      assert.deepStrictEqual(yield* inBoth("Chapter 60"), [false, false])
      assert.deepStrictEqual(yield* inBoth("Notes on Dune"), [false, false])
    }).pipe(Effect.scoped, Effect.provide(services)), 30_000)
})

// A push that a device gives up arrives all the same, as at a server. The mock backend would stop in the middle of it, with the
// events already on their way to the other devices.
const arriving = (backend: MockSyncBackend): MockSyncBackend => ({
  ...backend,
  makeSyncBackend: Effect.map(backend.makeSyncBackend, (sync) => ({
    ...sync,
    push: (batch) => Effect.flatMap(Effect.forkDetach(sync.push(batch)), Fiber.join)
  }))
})

// As the page runs a handler: nothing else runs before it has ended.
const atOnce = <A, E>(effect: Effect.Effect<A, E>) => Effect.map(Effect.context<never>(), (context) => Effect.runSyncWith(context)(effect))

describe("Changes made at the moment the tab takes in what was pulled", () => {
  // A fiber gives way after a number of steps, here after three, wherever that falls. LiveStore 0.5 lost the changes that
  // the tab committed then in the middle of a merge: they showed on the page and never left it.
  it.live("are all sent, each once", () =>
    Effect.gen(function*() {
      const backend = arriving(yield* makeMockSyncBackend({ startConnected: true }))
      const sent = yield* sentTo(backend)
      const phone = yield* syncedDevice(backend, "phone")
      const laptop = yield* inBrowser(backend, yield* tempDir)
      const dune = yield* phone.run(Objects.create({ name: "Dune" }))
      yield* eventually(has(laptop.run, dune.id))
      yield* settled(laptop.run)
      const names = Array.from({ length: 150 }, (_, i) => `Note ${i}`)
      // As a page does it: each in one go, between two steps of whatever else runs.
      const typing = yield* Effect.forkChild(Effect.forEach(names, (name) =>
        Effect.andThen(Effect.sync(() => Effect.runSync(laptop.run(Objects.create({ name })))), Effect.sleep(Duration.millis(1)))))
      for (let i = 0; i < 60; i++) yield* phone.run(Objects.create({ name: `Chapter ${i}` }))
      yield* Fiber.join(typing)
      // On a busy machine this takes longer than the ten seconds for which `settled` waits, as each step is so short.
      yield* settled(laptop.run).pipe(Effect.retry({ times: 8 }))
      assert.deepStrictEqual(names.filter((name) => timesNamed(sent, name) !== 1), [])
    }).pipe(Effect.scoped, Effect.provide(services), Effect.provideService(Scheduler.MaxOpsBeforeYield, 3)), 120_000)

  // A tab that takes in other changes while its own aren't saved takes its own out of the tables, and puts them on top again.
  // LiveStore 0.5 gave way in between, so a command of the page found an object that was just made gone and was refused, and what
  // it wrote was overwritten by the tab's earlier changes: the page forgot a row that the person had just opened.
  it.live("find what the tab made before, and stay on top of it", () =>
    Effect.gen(function*() {
      const backend = arriving(yield* makeMockSyncBackend({ startConnected: true }))
      const phone = yield* syncedDevice(backend, "phone")
      const laptop = yield* inBrowser(backend, yield* tempDir, undefined, 20)
      const dune = yield* phone.run(Objects.create({ name: "Dune" }))
      yield* eventually(has(laptop.run, dune.id)).pipe(Effect.retry({ times: 8 }))
      yield* settled(laptop.run).pipe(Effect.retry({ times: 8 }))
      const wrong = new Set<string>()
      let last = ""
      const inOneGo = <A, E>(effect: Effect.Effect<A, E, Provided>) => atOnce(laptop.run(effect))
      const written = queryDb(note.select("value").where("id", "=", "laptop").first({ behaviour: "fallback", fallback: () => ({ text: "" }) }))
      const readNote = LakeStore.LakeStore.use((store) => Effect.sync(() => store.read(written).text))
      const typing = yield* Effect.forkChild(Effect.gen(function*() {
        for (let i = 0; i < 12; i++) {
          const made = yield* inOneGo(Objects.create({ name: `Note ${i}` }))
          for (let step = 0; step < 60; step++) {
            const found = yield* inOneGo(readNote)
            if (found !== last) wrong.add(`the note says "${found}" instead of "${last}"`)
            if (step % 6 === 0) {
              last = `${i}, ${step}`
              yield* inOneGo(LakeStore.LakeStore.use((store) => Effect.sync(() => store.setDocument(note.set({ text: last }, "laptop")))))
              const renamed = yield* inOneGo(Effect.exit(Objects.rename({ id: made.id, name: `Note ${last}` })))
              if (Exit.isFailure(renamed)) wrong.add(`Note ${i} is not renamed: ${renamed.cause}`)
            }
            yield* Effect.yieldNow
          }
        }
      }))
      const others = yield* Effect.forkChild(Effect.forever(Effect.andThen(phone.run(Objects.create({ name: "Chapter" })), Effect.sleep(5))))
      yield* Fiber.join(typing)
      yield* Fiber.interrupt(others)
      yield* settled(laptop.run).pipe(Effect.retry({ times: 8 }))
      assert.deepStrictEqual([...wrong], [])
      assert.strictEqual(yield* laptop.run(readNote), last)
    }).pipe(Effect.scoped, Effect.provide(services), Effect.provideService(Scheduler.MaxOpsBeforeYield, 3)), 120_000)

  // What the tab made and the leader has saved, but not sent, comes back to the tab in a pull too: under new numbers, after the
  // pulled events. The tab takes the old ones out first, so nobody may look before the last one is in.
  it.live("find what the leader saved for the tab and hasn't sent, however much it is", () =>
    Effect.gen(function*() {
      const backend = arriving(yield* makeMockSyncBackend({ startConnected: true }))
      const phone = yield* syncedDevice(backend, "phone")
      const laptop = yield* inBrowser(backend, yield* tempDir, (sync) => ({ ...sync, push: () => Effect.never }))
      const dune = yield* phone.run(Objects.create({ name: "Dune" }))
      yield* eventually(has(laptop.run, dune.id)).pipe(Effect.retry({ times: 8 }))
      const made = yield* Effect.forEach(Array.from({ length: 150 }, (_, i) => `Note ${i}`), (name) => laptop.run(Objects.create({ name })))
      const waiting = laptop.run(LakeStore.LakeStore.use((store) => Effect.sync(() => store.unsaved())))
      yield* eventually(Effect.map(waiting, (unsaved) => unsaved === 0)).pipe(Effect.retry({ times: 8 }))
      const hobbit = yield* phone.run(Objects.create({ name: "The Hobbit" }))
      const seen = new Set<boolean>()
      for (let arrived = false; !arrived;) {
        const [latest, others] = yield* atOnce(Effect.all([has(laptop.run, made.at(-1)!.id), has(laptop.run, hobbit.id)]))
        seen.add(latest)
        arrived = others
        yield* Effect.yieldNow
      }
      assert.deepStrictEqual([...seen], [true])
    }).pipe(Effect.scoped, Effect.provide(services)), 120_000)
})

describe("The laptop's own changes", () => {
  // An event that was sent before it was saved could come back from the backend while the device, started again, sends
  // it once more under another number.
  it.live("are in its eventlog, under the same number, before they are sent", () =>
    Effect.gen(function*() {
      const backend = yield* makeMockSyncBackend({ startConnected: true })
      const sent = yield* sentTo(backend)
      const dir = yield* tempDir
      const phone = yield* syncedDevice(backend, "phone")
      const dune = yield* phone.run(Objects.create({ name: "Dune" }))
      const early: Array<string> = []
      let checked = 0
      const connected = yield* Deferred.make<void>()
      const laptop = yield* inBrowser(backend, dir, (sync) => ({
        ...sync,
        pull: (cursor, options) => sync.pull(cursor, options).pipe(Stream.tap(({ batch }) => batch.length < 100 ? Effect.void : Deferred.await(connected))),
        push: (batch) =>
          Effect.scoped(Effect.map(storeFile(dir, "eventlog"), (eventlog) => {
            for (const { args, name, seqNum } of batch) {
              const row = eventlog.prepare("SELECT argsJson FROM eventlog WHERE seqNumGlobal = ? AND seqNumClient = 0 AND name = ?").get(seqNum, name)
              checked++
              if (row?.["argsJson"] !== JSON.stringify(args)) early.push(`${name} ${seqNum}`)
            }
          })).pipe(Effect.provide(services), Effect.orDie, Effect.andThen(sync.push(batch)))
      }))
      yield* eventually(has(laptop.run, dune.id))
      yield* settled(laptop.run)
      yield* backend.advance(...chaptersAfter(sent.at(-1)!, 120))
      for (const name of ["Notes on Dune", "More notes on Dune"]) yield* laptop.run(Objects.create({ name }))
      yield* Effect.sleep(Duration.millis(50))
      yield* Deferred.succeed(connected, undefined)
      yield* eventually(has(laptop.run, "chapter-119"))
      yield* settled(laptop.run)
      assert.isAtLeast(checked, 2)
      assert.deepStrictEqual(early, [])
    }).pipe(Effect.scoped, Effect.provide(services)), 30_000)

  // With the web app's settings LiveStore 0.5 ignored it: every later change looked made and was never saved.
  it.live("stop the store with a reason when one can't be saved, and count as unsaved", () =>
    Effect.gen(function*() {
      const backend = yield* makeMockSyncBackend({ startConnected: true })
      const sent = yield* sentTo(backend)
      const dir = yield* tempDir
      const phone = yield* syncedDevice(backend, "phone")
      const dune = yield* phone.run(Objects.create({ name: "Dune" }))
      yield* Effect.scoped(Effect.flatMap(inBrowser(backend, dir), (laptop) => Effect.andThen(eventually(has(laptop.run, dune.id)), settled(laptop.run))))
      yield* Effect.scoped(Effect.map(storeFile(dir, "eventlog"), (eventlog) =>
        eventlog.exec("CREATE TRIGGER refuse BEFORE INSERT ON eventlog WHEN NEW.argsJson LIKE '%Notes on Dune%' BEGIN SELECT RAISE(ABORT, 'refused'); END")))
      const { later, stopped, unsaved } = yield* closing(Effect.gen(function*() {
        const { run, store } = yield* inBrowser(backend, dir)
        yield* run(Objects.create({ name: "Notes on Dune" }))
        const stopped = yield* store.stopped.pipe(Effect.timeout(Duration.seconds(5)))
        const unsaved = store.unsaved()
        return { stopped, unsaved, later: yield* Effect.exit(run(Objects.create({ name: "More notes on Dune" }))) }
      }))
      assert.include(chainOf(stopped).join(), "refused")
      assert.strictEqual(unsaved, 1)
      assert.isTrue(Exit.isFailure(later), "a later change doesn't look made")
      assert.strictEqual(timesNamed(sent, "Notes on Dune"), 0)
    }).pipe(Effect.scoped, Effect.provide(services)), 30_000)
})
