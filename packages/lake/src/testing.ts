// Layers and helpers shared by the Lake tests.
import { NodeCrypto } from "@effect/platform-node"
import { assert } from "@effect/vitest"
import { makeAdapter } from "@livestore/adapter-node"
import { Effect, Layer } from "effect"
import { Caller } from "./Caller.ts"
import type { Timestamp } from "./Hlc.ts"
import { Lake } from "./Lake.ts"
import * as LakeStore from "./LakeStore.ts"
import { objects, objectTypes, places, relationEnds } from "./Schema.ts"

// The tests call as the web app unless a test provides another caller.
export const webApp = Layer.succeed(Caller, { channel: "ui", client: null })

const lakeOn = (adapter: ReturnType<typeof makeAdapter>) =>
  Lake.layer.pipe(Layer.provideMerge(LakeStore.layer(adapter)), Layer.provide(NodeCrypto.layer), Layer.merge(webApp))

type Provided = Lake | LakeStore.LakeStore | Caller

// A fresh Lake in memory for each test.
export const inMemory = <A, E>(effect: Effect.Effect<A, E, Provided>) =>
  Effect.provide(effect, lakeOn(makeAdapter({ storage: { type: "in-memory" } })))

// A Lake whose store lives in `dir`. The layer is built and released around
// `effect`, so a second call reads what the first one wrote.
export const onDisk = (dir: string) => <A, E>(effect: Effect.Effect<A, E, Provided>) =>
  Effect.provide(effect, lakeOn(makeAdapter({ storage: { type: "fs", baseDirectory: dir } })))

// The metadata of an event from another device, made at `at`.
export const madeAt = (at: Timestamp, channel = "ui", client: string | null = null) => ({ at, channel, client })

// An event from another device whose clock runs far ahead, so it is later than
// anything this device has made. `n` orders such events among themselves.
export const remote = (n: number) => madeAt({ time: 4_000_000_000_000, counter: n, device: "other" })

const sorted = <A>(rows: ReadonlyArray<A>) =>
  rows.map((row) => ({ ...row })).sort((a, b) => JSON.stringify(a) < JSON.stringify(b) ? -1 : 1)

// Every row of every table, in a fixed order, so two states compare equal
// exactly when the tables hold the same rows.
export const allRows = LakeStore.LakeStore.use(({ store }) =>
  Effect.sync(() => ({
    objects: sorted(store.query(objects)),
    objectTypes: sorted(store.query(objectTypes)),
    places: sorted(store.query(places)),
    relationEnds: sorted(store.query(relationEnds))
  })))

// The same rows without `seq`, the one column that records where an event
// landed in this device's history rather than what it says.
export const rowsWithoutSeq = Effect.map(allRows, (rows) => ({
  ...rows,
  objects: rows.objects.map(({ seq: _seq, ...row }) => row)
}))

// The local head moves with every committed event, so an unchanged head means
// the operation committed nothing.
export const head = LakeStore.LakeStore.use(({ store }) => Effect.sync(() => store.syncStatus().localHead))

// Commits events directly, as another device's events arrive.
export const { commit } = LakeStore.LakeStore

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

export const names = (rows: ReadonlyArray<{ readonly name: string }>) => rows.map((row) => row.name)
export const ids = (rows: ReadonlyArray<{ readonly id: string }>) => rows.map((row) => row.id)
