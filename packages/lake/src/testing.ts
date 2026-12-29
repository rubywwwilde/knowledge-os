// Layers and helpers shared by the Lake tests, in this package and in apps/server. Exported for
// tests only: it gives raw access to the store (`commit`, `allRows`), which the apps never get.
import { NodeCrypto } from "@effect/platform-node"
import { assert, vi } from "@effect/vitest"
import { makeAdapter } from "@livestore/adapter-node"
import { IsOfflineError, liveStoreStorageFormatVersion, type SyncBackend } from "@livestore/common"
import type { MockSyncBackend } from "@livestore/common/sync"
import { type LiveStoreEvent, type LiveStoreSchema, StoreInternalsSymbol } from "@livestore/livestore"
import { Clock, Duration, Effect, FileSystem, Layer, Path, Schedule, Stream, SubscriptionRef } from "effect"
import { DatabaseSync } from "node:sqlite"
import { Caller, owner } from "./Caller.ts"
import type { Timestamp } from "./Hlc.ts"
import type { Lake } from "./Lake.ts"
import * as LakeStore from "./LakeStore.ts"
import { clock, files, objects, objectTypes, places, relationEnds, type schema, texts } from "./Schema.ts"
import * as Queries from "./queries/index.ts"
import { Store } from "./Store.ts"

// The tests call as the web app unless a test provides another caller.
export const webApp = Layer.succeed(Caller, { channel: "ui", client: null, person: owner, run: null })

// The Lake on `adapter`, as the server runs it: an operation returns once its events are on disk.
// `schema` adds an app's client documents, as Schema.makeLakeSchema makes it; the Lake's own by default.
export const lakeOn = (adapter: ReturnType<typeof makeAdapter>, schema?: LiveStoreSchema) =>
  LakeStore.layer(adapter, { durability: "disk", schema }).pipe(Layer.provide(NodeCrypto.layer), Layer.merge(webApp))

export type Provided = Lake | LakeStore.LakeStore | Store | Caller

// A fresh Lake in memory for each test.
export const inMemory = <A, E>(effect: Effect.Effect<A, E, Provided>) =>
  Effect.provide(effect, lakeOn(makeAdapter({ storage: { type: "in-memory" } })))

// A Lake in memory as the web app runs it: an operation returns once its events are in the
// tables, and the store has the app's client documents (`schema`, from Schema.makeLakeSchema).
// The web app's screen commands are tested on it; they get Crypto too, as in the browser. `page`
// is how the app's page takes the updates, when a test is about that.
export const asInBrowser = (
  schema: LiveStoreSchema,
  page: Pick<LakeStore.Options, "batchUpdates" | "keepResults"> = {}
) =>
  LakeStore.layer(makeAdapter({ storage: { type: "in-memory" } }), { durability: "local", schema, ...page }).pipe(
    Layer.provideMerge(NodeCrypto.layer),
    Layer.merge(webApp)
  )

// A Lake whose store lives in `dir`. The layer is built and released around
// `effect`, so a second call reads what the first one wrote.
export const onDisk = (dir: string) => <A, E>(effect: Effect.Effect<A, E, Provided>) =>
  Effect.provide(effect, lakeOn(makeAdapter({ storage: { type: "fs", baseDirectory: dir } })))

// A device on `backend`, LiveStore's mock sync backend, that can go offline by itself. While it
// is offline, its pushes fail as a real connection's would, and the events it would pull wait
// until it is back. Its Lake is in memory, or in `dir` when given, where a device started later
// with the same client ID finds it, and its schema is `schema` when given (`lakeOn`). With `online`
// false it starts offline. The device lasts as long as the caller's scope.
export const syncedDevice = Effect.fnUntraced(function*(
  backend: MockSyncBackend,
  clientId: string,
  { dir, online: startsOnline = true, schema }: { readonly dir?: string; readonly online?: boolean; readonly schema?: LiveStoreSchema } = {}
) {
  const online = yield* SubscriptionRef.make(startsOnline)
  const untilOnline = SubscriptionRef.changes(online).pipe(Stream.filter((up) => up), Stream.runHead)
  const connection = (sync: SyncBackend.SyncBackend): SyncBackend.SyncBackend => ({
    ...sync,
    isConnected: online,
    connect: Effect.void,
    push: (batch) =>
      Effect.flatMap(
        SubscriptionRef.get(online),
        (up) => up ? sync.push(batch) : Effect.fail(new IsOfflineError({ cause: "offline" }))
      ),
    pull: (cursor, options) => sync.pull(cursor, options).pipe(Stream.tap(() => untilOnline))
  })
  const adapter = makeAdapter({
    storage: dir === undefined ? { type: "in-memory" } : { type: "fs", baseDirectory: dir },
    clientId,
    sync: { backend: () => Effect.map(backend.makeSyncBackend, connection), onSyncError: "shutdown" }
  })
  const context = yield* Layer.build(lakeOn(adapter, schema))
  return {
    run: <A, E>(effect: Effect.Effect<A, E, Provided>) => Effect.provideContext(effect, context),
    online: (up: boolean) => SubscriptionRef.set(online, up)
  }
})

// Waits until `check` holds, for at most ten seconds.
export const eventually = <E, R>(check: Effect.Effect<boolean, E, R>) =>
  check.pipe(
    Effect.repeat({ until: (holds) => holds, schedule: Schedule.spaced(Duration.millis(10)) }),
    Effect.timeout(Duration.seconds(10))
  )

// Runs effects on one device, as `syncedDevice` and apps/server's sync tests make them.
export type OnDevice = <A, E>(effect: Effect.Effect<A, E, Provided>) => Effect.Effect<A, E>

// The sync state of the device's leader, which writes its Lake and syncs with the backend: its
// pending events are those the backend hasn't confirmed yet, and its upstream head is the backend's
// head as the device last pulled it. This tab's own state counts as pending only what the leader
// hasn't taken yet.
const syncStates = (on: OnDevice) =>
  on(Store.use((store) =>
    Effect.all([
      store[StoreInternalsSymbol].syncProcessor.syncState,
      store[StoreInternalsSymbol].clientSession.leaderThread.syncState.get
    ])
  ))

// Whether the device has the object `id`.
export const has = (on: OnDevice, id: string) =>
  on(Queries.Reads.get(id)).pipe(Effect.as(true), Effect.orElseSucceed(() => false))

// Waits until the backend has confirmed everything the device made, and returns the leader's sync
// state then.
export const settled = (on: OnDevice) =>
  eventually(Effect.map(syncStates(on), ([tab, leader]) => tab.pending.length === 0 && leader.pending.length === 0)).pipe(
    Effect.andThen(Effect.map(syncStates(on), ([, leader]) => leader))
  )

// A device whose pull was stopped halfway (patches/@livestore__common@0.5.0.patch,
// packages/lake/src/Restart.test.ts). The helpers below work on the files of a device whose Lake is
// in `dir`, while it is stopped.

// One of the device's two SQLite files.
export const storeFile = Effect.fnUntraced(function*(dir: string, kind: "eventlog" | "state") {
  const fs = yield* FileSystem.FileSystem
  const path = yield* Path.Path
  const store = path.join(dir, LakeStore.firstSpaceId)
  const file = (yield* fs.readDirectory(store))
    .find((name) => name.startsWith(kind) && name.endsWith(`@${liveStoreStorageFormatVersion}.db`))
  assert.isDefined(file, `the device's ${kind} file`)
  return yield* Effect.acquireRelease(
    Effect.sync(() => new DatabaseSync(path.join(store, file))),
    (db) => Effect.sync(() => db.close())
  )
})

// What a pull stopped after saving the backend head and before saving its events leaves on disk.
export const stopPullHalfway = (dir: string, head: number) =>
  Effect.scoped(Effect.gen(function*() {
    const eventlog = yield* storeFile(dir, "eventlog")
    const local = eventlog.prepare("SELECT max(seqNumGlobal) AS head FROM eventlog").get()
    assert.isAbove(head, Number(local?.["head"]), "the backend head is ahead of the eventlog")
    eventlog.prepare("UPDATE __livestore_sync_status SET head = ?").run(head)
  }))

// How many events of the history, as the stopped device has it, created an object named `name`. A
// change sent twice is in the history twice; a device that pulled the whole history has both, but
// the device that sent it may have kept only one, so count on another device.
export const timesCreated = (dir: string, name: string) =>
  Effect.scoped(Effect.map(storeFile(dir, "eventlog"), (eventlog) =>
    Number(
      eventlog.prepare(
        "SELECT count(*) AS count FROM eventlog WHERE name = 'v1.ObjectCreated' AND json_extract(argsJson, '$.name') = ?"
      ).get(name)?.["count"]
    )))

// Runs `effect`, and returns its result with what the patched LiveStore said meanwhile about the
// backend head, when it found it ahead of the eventlog at a start, and how many times it rebuilt the tables from the eventlog.
export const sayingOfBackendHead = <A, E, R>(effect: Effect.Effect<A, E, R>) =>
  Effect.scoped(Effect.gen(function*() {
    const warn = yield* Effect.acquireRelease(
      Effect.sync(() => vi.spyOn(console, "warn")),
      (spy) => Effect.sync(() => spy.mockRestore())
    )
    const result = yield* effect
    const said = warn.mock.calls.map((call) => String(call[0])).filter((message) => message.includes("backend head"))
    const rebuilt = warn.mock.calls.filter((call) => String(call[0]).includes("rebuilding it from the eventlog")).length
    return { result, said, rebuilt }
  }))

// Runs `effect` on a device whose clock reads `time`, so the timestamps it makes say so.
// Everything else, such as how long a wait takes, stays the real clock's.
export const reading = (time: number) => <A, E, R>(effect: Effect.Effect<A, E, R>) =>
  Effect.clockWith((real) =>
    Effect.provideService(effect, Clock.Clock, {
      currentTimeMillisUnsafe: () => time,
      currentTimeMillis: Effect.succeed(time),
      currentTimeNanosUnsafe: () => real.currentTimeNanosUnsafe(),
      currentTimeNanos: real.currentTimeNanos,
      monotonicTimeNanosUnsafe: () => real.monotonicTimeNanosUnsafe(),
      monotonicTimeNanos: real.monotonicTimeNanos,
      sleep: (duration) => real.sleep(duration)
    })
  )

// The metadata of an event from another device, made at `at`.
export const madeAt = (at: Timestamp, channel = "ui", client: string | null = null) => ({
  at,
  channel,
  client,
  person: owner
})

// An event from another device whose clock runs far ahead, so it is later than
// anything this device has made. `n` orders such events among themselves.
export const remote = (n: number) => madeAt({ time: 4_000_000_000_000, counter: n, device: "other" })

const sorted = <A>(rows: ReadonlyArray<A>) =>
  rows.map((row) => ({ ...row })).sort((a, b) => JSON.stringify(a) < JSON.stringify(b) ? -1 : 1)

// Every row of every table, the clock's included, in a fixed order, so two states compare equal
// exactly when the tables hold the same rows.
export const allRows = Store.use((store) =>
  Effect.sync(() => ({
    objects: sorted(store.query(objects)),
    objectTypes: sorted(store.query(objectTypes)),
    places: sorted(store.query(places)),
    relationEnds: sorted(store.query(relationEnds)),
    texts: sorted(store.query(texts)),
    files: sorted(store.query(files)),
    clock: sorted(store.query(clock))
  })))

// The local head moves with every committed event, so an unchanged head means
// the operation committed nothing.
export const head = Store.use((store) => Effect.sync(() => store.syncStatus().localHead))

// Commits events directly, as another device's events arrive.
export const commit = (...events: ReadonlyArray<LiveStoreEvent.Input.ForSchema<typeof schema>>) =>
  Store.use((store) => Effect.sync(() => store.commit(...(events as Array<never>))))

// Runs an operation that must be refused and returns its error.
export const refusal = <A, E, R>(effect: Effect.Effect<A, E, R>) =>
  Effect.gen(function*() {
    const before = yield* head
    const error = yield* Effect.flip(effect)
    assert.strictEqual(yield* head, before, "a refused operation commits nothing")
    return error
  })

// Runs an operation that must change nothing and returns its result.
export const unchanged = <A, E, R>(effect: Effect.Effect<A, E, R>) =>
  Effect.gen(function*() {
    const before = yield* head
    const result = yield* effect
    assert.strictEqual(yield* head, before, "the operation commits nothing")
    return result
  })

// Runs `effect` and returns its result with the number of commits it made to the Lake's tables,
// counted by a live query (LakeStore.ts, `live`), which runs once per commit.
export const countingCommits = <A, E, R>(effect: Effect.Effect<A, E, R>) =>
  Effect.gen(function*() {
    const store = yield* LakeStore.LakeStore
    let runs = -1
    const stop = store.subscribe(store.live(Queries.properties), () => runs++)
    const result = yield* effect.pipe(Effect.ensuring(Effect.sync(stop)))
    return { result, commits: runs }
  })

export const names = (rows: ReadonlyArray<{ readonly name: string }>) => rows.map((row) => row.name)
export const ids = (rows: ReadonlyArray<{ readonly id: string }>) => rows.map((row) => row.id)
