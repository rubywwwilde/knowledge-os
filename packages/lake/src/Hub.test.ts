// One object can gather tens of thousands of links (SPEC-100). A list read uses one SQL text for
// its shape, whatever the list's length, so the statements SQLite prepares stay a fixed few (F1),
// and a new link reads a fixed number of indexed rows, never the values on either side, while it
// gives the keys the earlier code gave (F2). The data is invented; large Lakes are made by
// committing events directly, as another device's events arrive, which is much faster than an
// operation per object.
import { NodeCrypto, NodeFileSystem, NodePath } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { makeAdapter } from "@livestore/adapter-node"
import { makeMockSyncBackend } from "@livestore/common/sync"
import { EventSequenceNumber, type LiveStoreEvent } from "@livestore/livestore"
import { Duration, Effect, FileSystem, Layer, Path, Schedule, Schema } from "effect"
import { Lake } from "./Lake.ts"
import { isValidKey, keysAfter, lastValidKey } from "./Order.ts"
import { lastStoredKeyQuery, listShapes, makeRead, missingKeysQuery, type Read } from "./Read.ts"
import { relationId } from "./RelationId.ts"
import { events, relationEnds, type schema } from "./Schema.ts"
import { Store, StoreStopped } from "./Store.ts"
import { SystemTypeId } from "./SystemObjects.ts"
import { linkEvents } from "./operations/internal/links.ts"
import { Objects, Properties, Relations, Types, Values } from "./operations/index.ts"
import { allRows, commit, inMemory, lakeOn, madeAt, onDisk, type Provided, remote } from "./testing.ts"

// A Lake in memory that syncs with LiveStore's mock backend, for the tests that commit tens of
// thousands of events: without a backend LiveStore 0.5 keeps every event as not yet sent and goes
// through them all at each commit (perf/commits.ts), so each commit would take longer with every
// event in the history.
const syncedInMemory = <A, E>(effect: Effect.Effect<A, E, Provided>) =>
  Effect.gen(function*() {
    const backend = yield* makeMockSyncBackend({ startConnected: true })
    const adapter = makeAdapter({
      storage: { type: "in-memory" },
      sync: { backend: () => backend.makeSyncBackend, onSyncError: "shutdown" }
    })
    return yield* Effect.provide(effect, lakeOn(adapter))
  }).pipe(Effect.scoped)

type Query = Parameters<Store["Service"]["query"]>[0]
type Event = LiveStoreEvent.Input.ForSchema<typeof schema>

// The SQL text of a query, as SQLite prepares it.
const sqlOf = (query: Query): string =>
  typeof query === "object" && query !== null && "asSql" in query && typeof query.asSql === "function"
    ? (query.asSql() as { readonly query: string }).query
    : (query as { readonly query: string }).query

// A store that notes the SQL text of every read, and how many rows each gave.
const noting = (store: Store["Service"]) => {
  const asked: Array<{ readonly sql: string; readonly rows: number }> = []
  const proxy = new Proxy(store, {
    get: (target, property) => {
      if (property === "query") {
        return (query: Query, ...rest: ReadonlyArray<unknown>) => {
          const result: unknown = Reflect.apply(target.query, target, [query, ...rest])
          asked.push({ sql: sqlOf(query), rows: Array.isArray(result) ? result.length : 1 })
          return result
        }
      }
      const value: unknown = Reflect.get(target, property, target)
      return typeof value === "function" ? value.bind(target) : value
    }
  })
  return { store: proxy, asked }
}

// Another device's events, in commits of at most 2,000, stamped one after another from `first`.
const commitAll = Effect.fnUntraced(function*(made: ReadonlyArray<(n: number) => Event>, first = 1) {
  for (let from = 0; from < made.length; from += 2_000) {
    yield* commit(...made.slice(from, from + 2_000).map((make, i) => make(first + from + i)))
  }
})

// `count` new objects of the type, made as another device would.
const manyObjects = (typeId: string, count: number, prefix: string) =>
  Array.from({ length: count }, (_, i) => (n: number) =>
    events.objectCreated({ id: `${prefix}-${i}`, typeId, name: `${prefix} ${i}`, ...remote(n) }))

// A hub: an object with a property whose values are `degree` new objects, linked by another
// device's events with the keys a new link would give them, in order. Returns what a new link to
// the hub needs.
const hub = Effect.fnUntraced(function*(degree: number) {
  const store = yield* Store
  const center = yield* Objects.create({ name: "Hub" })
  const { property } = yield* Properties.create({ id: center.id, name: "Assertions" })
  const place = makeRead(store).placeOf(property.id)!
  const valuePlace = place.place as 0 | 1
  const keys = keysAfter(null, degree)
  const ends = (value: string): readonly [string, string] => valuePlace === 0 ? [value, center.id] : [center.id, value]
  const made: Array<(n: number) => Event> = []
  for (let i = 0; i < degree; i++) {
    const value = `value-${i}`
    const objects = ends(value)
    made.push((n) => events.objectCreated({ id: value, typeId: SystemTypeId.thing, name: `Value ${i}`, ...remote(n) }))
    made.push((n) =>
      events.objectCreated({
        id: relationId(place.relationClassId, objects[0], objects[1]),
        typeId: place.relationClassId,
        objects,
        order: valuePlace === 0 ? [keys[i]!, "a0"] : ["a0", keys[i]!],
        ...remote(n)
      })
    )
  }
  yield* commitAll(made)
  // Until the leader has them all: otherwise the next commit's wait for the disk takes in the
  // backlog, and a measurement after it with it.
  const global = (head: string) => EventSequenceNumber.Client.fromString(head).global
  yield* Effect.sync(() => global(store.syncStatus().upstreamHead) >= global(store.syncStatus().localHead)).pipe(
    Effect.repeat({ until: (caughtUp) => caughtUp, schedule: Schedule.spaced(Duration.millis(5)) }),
    Effect.timeout(Duration.minutes(1)),
    Effect.orDie
  )
  return { center, property, relationClassId: place.relationClassId, valuePlace, ends }
})

// The keys the code before SPEC-100 gave a new link on one side: it read every value there
// (`siblings`), gave the ones whose key counts as missing fresh keys in the order they show in,
// and the new link the key after them.
const keysBefore = (read: Read, relationClassId: string, place: 0 | 1, other: string) => {
  const siblings = read.siblings(relationClassId, place, other)
  const missing = siblings.filter((sibling) => !isValidKey(sibling.order))
  const fresh = keysAfter(lastValidKey(siblings.map((sibling) => sibling.order)), missing.length + 1)
  return { moved: missing.map((sibling, i) => [sibling.relationId, fresh[i]!]), key: fresh[missing.length]! }
}

// What linkEvents gives for a new link: the moves on each side and the new relation's keys.
const keysNow = (read: Read, relationClassId: string, objectIds: readonly [string, string]) => {
  const { events: drafts } = linkEvents(read, relationClassId, objectIds, new Map())
  const moved: Array<[number, string, string]> = []
  let order: readonly [string, string] | undefined
  for (const draft of drafts) {
    const args = draft.args as { readonly id: string; readonly place?: 0 | 1; readonly order: string | readonly [string, string] }
    if (draft.name === "v1.RelationMoved") moved.push([args.place!, args.id, args.order as string])
    if (draft.name === "v1.ObjectCreated") order = args.order as readonly [string, string]
  }
  return { moved, order: order! }
}

const expectSameKeys = (read: Read, relationClassId: string, objectIds: readonly [string, string]) => {
  const now = keysNow(read, relationClassId, objectIds)
  const before = ([0, 1] as const).map((place) => keysBefore(read, relationClassId, place, objectIds[1 - place]!))
  assert.deepStrictEqual(now.order, [before[0]!.key, before[1]!.key])
  assert.deepStrictEqual(
    now.moved,
    before.flatMap(({ moved }, place) => moved.map(([id, key]) => [place, id, key] as [number, string, string]))
  )
  return now
}

const endOf = (id: string, place: number) =>
  Store.use((store) => Effect.sync(() => store.query(relationEnds.where({ id: `${id}/${place}` }).first())))

describe("A list read", () => {
  // AC-1. The lists are of IDs: some name objects, relations or types that exist, the rest
  // nothing, and some are named twice.
  it.live("prepares one SQL text for each shape, whatever the list's length, and gives the same rows", () =>
    syncedInMemory(Effect.gen(function*() {
      const books = yield* Types.create({ name: "books" })
      const { center, property } = yield* hub(300)
      // After the operations: each waits for the disk, which then has these to write first.
      yield* commitAll(manyObjects(books.id, 30_001, "book"), 1_000)
      const store = yield* Store
      const relations = makeRead(store).valuesOf(center).extra.flatMap((entry) =>
        entry.property.id === property.id ? entry.values.map((value) => value.relationId) : []
      )
      assert.lengthOf(relations, 300)

      const { asked, store: counting } = noting(store)
      const read = makeRead(counting)
      const byLength = new Map<number, Set<string>>()
      for (const length of [1, 2, 3, 1_000, 30_001, 100_000]) {
        const ids = Array.from({ length }, (_, i) => i % 3 === 0 ? `book-${i % 30_001}` : `missing-${i}`)
        // A duplicated ID is asked once.
        if (length > 1) ids[1] = ids[0]!
        const found = read.findAll(ids)
        const expected = new Set(ids.filter((id) => id.startsWith("book-")))
        assert.strictEqual(found.size, expected.size)
        // Each row as `find` reads it, one by one, for a sample.
        for (const id of [...expected].filter((_, i) => i % 97 === 0)) assert.deepStrictEqual(found.get(id), makeRead(store).find(id))

        const relationIds = Array.from({ length }, (_, i) => i % 2 === 0 ? relations[i % relations.length]! : `missing-${i}`)
        const ends = read.endsOf(relationIds)
        const expectedEnds = [...new Set(relationIds)].flatMap((id) => store.query(relationEnds.where({ relationId: id })))
        assert.sameDeepMembers([...ends], expectedEnds)

        byLength.set(length, new Set(asked.map((entry) => entry.sql)))
      }
      // allElementsOf reads the type's 30,001 objects by two lists, and finds them all.
      const elements = read.elementsOf(books.id)
      assert.lengthOf(elements, 30_001)
      assert.deepStrictEqual(elements.slice(0, 2).map((book) => book.name), ["book 0", "book 1"])
      const afterAll = new Set(asked.map((entry) => entry.sql))

      // The same texts after the reads of 100,000 IDs as after those of one: one for each shape.
      assert.deepStrictEqual([...byLength.get(100_000)!].sort(), [...byLength.get(1)!].sort())
      assert.sameMembers([...byLength.get(1)!], [
        listShapes.objectsById.query,
        listShapes.objectTypesByObject.query,
        listShapes.textsById.query,
        listShapes.relationEndsByRelation.query
      ])
      assert.isTrue([...afterAll].filter((sql) => sql.includes("json_each")).length <= Object.keys(listShapes).length)

      // A list of 100,000 IDs is read in one statement.
      const before = asked.length
      read.findAll(Array.from({ length: 100_000 }, (_, i) => `book-${i % 30_001}`))
      assert.lengthOf(asked.slice(before).filter((entry) => entry.sql === listShapes.objectsById.query), 1)
    })), { timeout: 120_000 })

  it.live("reads people's types and properties by their narrower shapes, booleans included", () =>
    inMemory(Effect.gen(function*() {
      const books = yield* Types.create({ name: "books" })
      const novels = yield* Types.create({ name: "novels", supertypeId: books.id })
      yield* Objects.trash({ id: novels.id })
      const { property } = yield* Properties.create({ id: books.id, name: "Author" })
      const read = makeRead(yield* Store)
      assert.deepStrictEqual(read.thingTypes(), [{ id: books.id, name: "books", supertypeId: SystemTypeId.thing }])
      assert.deepStrictEqual(read.propertyNames().filter((named) => named.id === property.id), [{ id: property.id, name: "Author" }])
    })))
})

describe("A new link", () => {
  // AC-2: the cost does not depend on the hub's degree.
  it.live("reads the same few rows on a hub of 10 values as on one of 10,000", () =>
    Effect.gen(function*() {
      // Each degree on a Lake of its own, so the two differ in the hub's degree alone.
      const measure = (degree: number) => syncedInMemory(Effect.gen(function*() {
        const { center, property, relationClassId, valuePlace, ends } = yield* hub(degree)
        const store = yield* Store
        // linkEvents alone: its Read calls and the store's queries.
        const { asked, store: counting } = noting(store)
        const read = makeRead(counting)
        const calls: Array<string> = []
        const countingRead = new Proxy(read, {
          get: (target, name) => {
            const value: unknown = Reflect.get(target, name)
            return typeof value === "function"
              ? (...args: ReadonlyArray<unknown>) => {
                calls.push(String(name))
                return Reflect.apply(value, target, args)
              }
              : value
          }
        })
        linkEvents(countingRead, relationClassId, ends("a-new-value"), new Map())
        const link = { readCalls: calls.length, queries: asked.length, rows: asked.reduce((sum, entry) => sum + entry.rows, 0) }

        // Values.add as a whole, through its own Lake over the counting store.
        const whole = noting(store)
        yield* Values.add({ id: center.id, propertyId: property.id, value: { newObject: "New value" } }).pipe(
          Effect.provide(Lake.layer("disk").pipe(Layer.provide([Layer.succeed(Store, whole.store), Layer.succeed(StoreStopped, { isStopped: () => false }), NodeCrypto.layer])))
        )
        const valuesOnHub = makeRead(store).siblings(relationClassId, valuePlace, center.id).length
        assert.strictEqual(valuesOnHub, degree + 1)
        return { link, add: { queries: whole.asked.length, rows: whole.asked.reduce((sum, entry) => sum + entry.rows, 0) } }
      }))
      const small = yield* measure(10)
      const large = yield* measure(10_000)
      assert.isAtMost(small.link.readCalls, 5)
      assert.isAtMost(small.link.queries, 7)
      assert.deepStrictEqual(large.link, small.link)
      assert.deepStrictEqual(large.add, small.add)
    }), { timeout: 120_000 })

  it.live("finds the last key and the missing ones through one index, reading no table from end to end", () =>
    inMemory(Effect.gen(function*() {
      const store = yield* Store
      const Plan = Schema.Array(Schema.Struct({ detail: Schema.String }))
      for (const query of [lastStoredKeyQuery, missingKeysQuery]) {
        const plan = store.query({
          query: `EXPLAIN QUERY PLAN ${query}`,
          bindValues: { otherObjectId: "x", place: 0, relationClassId: "y" },
          schema: Plan
        }).map((step) => step.detail)
        assert.isTrue(plan.every((step) => !step.startsWith("SCAN")), plan.join("; "))
        assert.isTrue(plan.some((step) => step.includes("relation_ends_by_value_order")), plan.join("; "))
      }
    })))

  it.live("gives the keys the earlier code gave, after moves, removals and keys that count as missing", () =>
    inMemory(Effect.gen(function*() {
      const { center, property, relationClassId, valuePlace, ends } = yield* hub(40)
      const store = yield* Store
      const values = () =>
        makeRead(store).siblings(relationClassId, valuePlace, center.id).filter((sibling) => !sibling.trashed)
      // Moves and removals made here.
      const [first, second, third] = values()
      yield* Relations.move({ id: first!.relationId, place: valuePlace, after: values().at(-1)!.relationId })
      yield* Relations.move({ id: second!.relationId, place: valuePlace, after: null })
      yield* Values.remove({ id: center.id, relationId: third!.relationId })
      // Three keys from another device that count as missing.
      const odd = values().slice(5, 8).map((sibling) => sibling.relationId)
      yield* commit(...odd.map((id, i) => events.relationMoved({ id, place: valuePlace, order: `not a key ${i}`, ...remote(100_000 + i) })))
      for (const id of odd) assert.isFalse((yield* endOf(id, valuePlace))!.orderValid)

      const now = expectSameKeys(makeRead(store), relationClassId, ends("another-value"))
      // The three get fresh keys after the last valid key, by relation ID, and the new link follows them.
      assert.deepStrictEqual(now.moved.map(([, id]) => id), [...odd].sort())
      const freshKeys = now.moved.map(([, , key]) => key)
      assert.deepStrictEqual([...freshKeys].sort(), freshKeys)
      assert.isTrue(now.order[valuePlace]! > freshKeys.at(-1)!)

      // Committed, the hub shows them in that order, then the new value.
      const added = yield* Values.add({ id: center.id, propertyId: property.id, value: { objectId: "value-39" } })
      assert.strictEqual(added.relation.id, relationId(relationClassId, ...ends("value-39")))
      yield* Values.add({ id: center.id, propertyId: property.id, value: { newObject: "Last" } })
      const shown = values().map((sibling) => sibling.relationId)
      assert.deepStrictEqual(shown.slice(-4, -1), [...odd].sort())
      for (const id of odd) assert.isTrue((yield* endOf(id, valuePlace))!.orderValid)
      // Every later link still agrees with the earlier code.
      for (let i = 0; i < 5; i++) {
        expectSameKeys(makeRead(store), relationClassId, ends(`later-${i}`))
        yield* Values.add({ id: center.id, propertyId: property.id, value: { newObject: `Later ${i}` } })
      }
    })))

  // R7-S2 and R7-N1: the same relation created on two devices, the later with a key that counts
  // as missing, and a move older than the end's key, which changes nothing.
  for (const odd of ["not a key", "a0é"]) {
    it.live(`keeps orderValid with the key a second creation leaves (${odd === "a0é" ? "a non-ASCII key" : "an invalid key"})`, () =>
      inMemory(Effect.gen(function*() {
        const { center, property, relationClassId, valuePlace, ends } = yield* hub(3)
        const objects = ends("twice")
        const id = relationId(relationClassId, objects[0], objects[1])
        const order = (key: string): readonly [string, string] => valuePlace === 0 ? [key, "a0"] : ["a0", key]
        yield* commit(events.objectCreated({ id: "twice", typeId: SystemTypeId.thing, name: "Twice", ...remote(10) }))
        yield* commit(events.objectCreated({ id, typeId: relationClassId, objects, order: order("a4"), ...remote(11) }))
        assert.isTrue((yield* endOf(id, valuePlace))!.orderValid)
        yield* commit(events.objectCreated({ id, typeId: relationClassId, objects, order: order(odd), ...remote(12) }))
        const end = yield* endOf(id, valuePlace)
        assert.strictEqual(end!.order, odd)
        assert.isFalse(end!.orderValid)
        // An older move changes neither the key nor orderValid.
        yield* commit(events.relationMoved({ id, place: valuePlace, order: "a5", ...madeAt({ time: 1, counter: 0, device: "other" }) }))
        assert.deepStrictEqual(yield* endOf(id, valuePlace), end)

        // The new link gives it a fresh key, after the last valid one.
        const now = keysNow(makeRead(yield* Store), relationClassId, ends("after-twice"))
        assert.deepStrictEqual(now.moved.map(([place, moved]) => [place, moved]), [[valuePlace, id]])
        yield* Values.add({ id: center.id, propertyId: property.id, value: { newObject: "After" } })
        const moved = yield* endOf(id, valuePlace)
        assert.isTrue(moved!.orderValid)
        assert.notStrictEqual(moved!.order, odd)
      })))
  }

  it.live("rebuilds the derived columns from the history alone, as they were", () =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const path = yield* Path.Path
      const dir = yield* fs.makeTempDirectoryScoped({ prefix: "knowledge-os-hub-" })
      const written = yield* onDisk(dir)(Effect.gen(function*() {
        const { center, property, relationClassId, valuePlace, ends } = yield* hub(20)
        const objects = ends("value-3")
        const id = relationId(relationClassId, objects[0], objects[1])
        yield* commit(events.objectCreated({
          id,
          typeId: relationClassId,
          objects,
          order: valuePlace === 0 ? ["a0é", "a0"] : ["a0", "a0é"],
          ...remote(1_000)
        }))
        yield* commit(events.relationMoved({ id: relationId(relationClassId, ...ends("value-4")), place: valuePlace, order: "?", ...remote(1_001) }))
        yield* Values.add({ id: center.id, propertyId: property.id, value: { newObject: "New" } })
        return yield* allRows
      }))
      const store = path.join(dir, (yield* fs.readDirectory(dir))[0]!)
      for (const file of (yield* fs.readDirectory(store)).filter((name) => name.startsWith("state"))) {
        yield* fs.remove(path.join(store, file))
      }
      const replayed = yield* onDisk(dir)(allRows)
      assert.deepStrictEqual(replayed, written)
      assert.isTrue(written.relationEnds.some((end) => end.otherObjectId !== "" && end.relationClassId !== ""))
    }).pipe(Effect.scoped, Effect.provide(Layer.merge(NodeFileSystem.layer, NodePath.layer))))
})
