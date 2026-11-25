// A live query that the app has keep its result for now (LakeStore.ts, `keepResults` and
// `refresh`): it doesn't run while the app says so, however often the Lake changes, and runs once
// when the app asks for current results. The web app rests on this while a folder watch records
// thousands of files (apps/web/src/lake/pace.ts).
import { assert, describe, it } from "@effect/vitest"
import { Effect } from "effect"
import * as LakeStore from "./LakeStore.ts"
import { Objects, Types } from "./operations/index.ts"
import * as Queries from "./queries/index.ts"
import { query } from "./queries/query.ts"
import { schema } from "./Schema.ts"
import { asInBrowser, names } from "./testing.ts"

// A Lake whose live queries keep their results while `page.keep` is true, and a query of a
// type's elements that counts how often it ran.
const setup = Effect.gen(function*() {
  const store = yield* LakeStore.LakeStore
  const books = yield* Types.create({ name: "books" })
  const counted = { runs: 0 }
  const elements = query("elements, counted", (read, typeId: string) => {
    counted.runs++
    return Queries.elementsOf.run(read, typeId)
  })
  const add = (name: string) => Objects.create({ name, typeId: books.id })
  return { store, books, counted, elements, add }
})

const keeping = () => {
  const page = { keep: false }
  return { page, layer: asInBrowser(schema, { keepResults: () => page.keep }) }
}

describe("a live query that may keep its result", () => {
  it.live("keeps it while the app says so, however often the Lake changes, and runs once on refresh", () => {
    const { layer, page } = keeping()
    return Effect.gen(function*() {
      const { add, books, counted, elements, store } = yield* setup
      const given: Array<ReadonlyArray<Queries.LakeObject>> = []
      const stop = store.subscribe(store.live(elements, books.id), (result) => void given.push(result))
      yield* add("Dune")
      assert.strictEqual(counted.runs, 2)
      assert.deepStrictEqual(given.map(names), [[], ["Dune"]])

      page.keep = true
      yield* add("Emma")
      yield* add("Ubik")
      yield* add("Solaris")
      assert.strictEqual(counted.runs, 2)
      // Its subscriber still hears of every change, with the very result it had.
      assert.strictEqual(given.length, 5)
      assert.strictEqual(given[4], given[1])
      // A read that isn't live gives the Lake as it is.
      assert.deepStrictEqual(names(store.run(Queries.elementsOf, books.id)), ["Dune", "Emma", "Ubik", "Solaris"])

      page.keep = false
      store.refresh()
      assert.strictEqual(counted.runs, 3)
      assert.deepStrictEqual(names(given.at(-1) ?? []), ["Dune", "Emma", "Ubik", "Solaris"])

      // Nothing kept a result now, so there is nothing to run.
      store.refresh()
      assert.strictEqual(counted.runs, 3)
      assert.strictEqual(given.length, 6)
      stop()
    }).pipe(Effect.provide(layer))
  })

  it.live("runs for a change that comes once the app stops saying so, and then has nothing to refresh", () => {
    const { layer, page } = keeping()
    return Effect.gen(function*() {
      const { add, books, counted, elements, store } = yield* setup
      let current: ReadonlyArray<Queries.LakeObject> = []
      const stop = store.subscribe(store.live(elements, books.id), (result) => {
        current = result
      })
      page.keep = true
      yield* add("Dune")
      page.keep = false
      yield* add("Emma")
      assert.strictEqual(counted.runs, 2)
      assert.deepStrictEqual(names(current), ["Dune", "Emma"])
      store.refresh()
      assert.strictEqual(counted.runs, 2)
      stop()
    }).pipe(Effect.provide(layer))
  })

  it.live("doesn't run on a refresh when its result is current, though another kept one", () => {
    const { layer, page } = keeping()
    return Effect.gen(function*() {
      const { add, books, counted, elements, store } = yield* setup
      const counter = { runs: 0 }
      const other = query("elements, counted apart", (read, typeId: string) => {
        counter.runs++
        return Queries.elementsOf.run(read, typeId)
      })
      const stopKept = store.subscribe(store.live(other, books.id), () => undefined)
      let current: ReadonlyArray<Queries.LakeObject> = []
      const stop = store.subscribe(store.live(elements, books.id), (result) => {
        current = result
      })
      page.keep = true
      yield* add("Dune")
      // The other query ends while it keeps its result, so a refresh has something to do.
      stopKept()
      page.keep = false
      // A change once the app stops keeping, as this tab's own commit: the query runs for it.
      yield* add("Emma")
      assert.strictEqual(counted.runs, 2)
      assert.deepStrictEqual(names(current), ["Dune", "Emma"])
      store.refresh()
      assert.strictEqual(counted.runs, 2)
      assert.strictEqual(counter.runs, 1)
      assert.deepStrictEqual(names(current), ["Dune", "Emma"])
      stop()
    }).pipe(Effect.provide(layer))
  })

  it.live("reads the Lake as it is when it starts while others keep their results", () => {
    const { layer, page } = keeping()
    return Effect.gen(function*() {
      const { add, books, elements, store } = yield* setup
      let kept: ReadonlyArray<Queries.LakeObject> = []
      const stopKept = store.subscribe(store.live(elements, books.id), (result) => {
        kept = result
      })
      page.keep = true
      yield* add("Dune")
      let started: ReadonlyArray<Queries.LakeObject> = []
      const stopStarted = store.subscribe(store.live(Queries.elementsOf, books.id), (result) => {
        started = result
      })
      assert.deepStrictEqual(names(kept), [])
      assert.deepStrictEqual(names(started), ["Dune"])
      stopKept()
      stopStarted()
    }).pipe(Effect.provide(layer))
  })

  it.live("can end while it keeps its result: a refresh and a later change still work", () => {
    const { layer, page } = keeping()
    return Effect.gen(function*() {
      const { add, books, counted, elements, store } = yield* setup
      const stop = store.subscribe(store.live(elements, books.id), () => undefined)
      const other = store.subscribe(store.live(Queries.elementsOf, books.id), () => undefined)
      page.keep = true
      yield* add("Dune")
      stop()
      page.keep = false
      store.refresh()
      yield* add("Emma")
      assert.strictEqual(counted.runs, 1)
      // Subscribed again, it is a new live query, which reads the Lake.
      let current: ReadonlyArray<Queries.LakeObject> = []
      const again = store.subscribe(store.live(elements, books.id), (result) => {
        current = result
      })
      assert.deepStrictEqual(names(current), ["Dune", "Emma"])
      again()
      other()
    }).pipe(Effect.provide(layer))
  })
})
