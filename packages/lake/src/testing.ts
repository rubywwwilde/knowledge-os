// Layers and helpers shared by the Lake tests, in this package and in apps/server. Exported for
// tests only: it gives raw access to the store (`commit`, `allRows`), which the apps never get.
import { NodeCrypto } from "@effect/platform-node"
import { assert } from "@effect/vitest"
import { makeAdapter } from "@livestore/adapter-node"
import type { LiveStoreEvent, LiveStoreSchema } from "@livestore/livestore"
import { Clock, Effect, Layer } from "effect"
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
export const lakeOn = (adapter: ReturnType<typeof makeAdapter>) =>
  LakeStore.layer(adapter, { durability: "disk" }).pipe(Layer.provide(NodeCrypto.layer), Layer.merge(webApp))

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
