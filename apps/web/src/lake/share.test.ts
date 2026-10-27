// Structural sharing (share.ts), on its own and on a live query of the Lake across commits: a
// result that didn't change is the value it was, so nothing that reads it runs again; in one that
// did, only the changed rows are new.
import { assert, describe, it } from "@effect/vitest"
import * as LakeStore from "@knowledge-os/lake/LakeStore"
import { Objects, Properties, Types, Values } from "@knowledge-os/lake/operations"
import * as Queries from "@knowledge-os/lake/queries"
import { asInBrowser } from "@knowledge-os/lake/testing"
import { Effect } from "effect"
import { schema } from "./schema.ts"
import { share } from "./share.ts"

describe("share", () => {
  it("gives back the value before when nothing changed", () => {
    const before = [{ id: "a", name: "Dune", typeIds: ["books"] }, { id: "b", name: "Emma", typeIds: [] }]
    const next = [{ id: "a", name: "Dune", typeIds: ["books"] }, { id: "b", name: "Emma", typeIds: [] }]
    assert.strictEqual(share(before, next), before)
  })

  it("keeps every row that didn't change, by ID, even when the rows move", () => {
    const dune = { id: "a", name: "Dune" }
    const emma = { id: "b", name: "Emma" }
    const shared = share([dune, emma], [{ id: "c", name: "Ubik" }, { id: "b", name: "Emma" }, { id: "a", name: "Dune Messiah" }])
    assert.isArray(shared)
    const [ubik, second, third] = shared as Array<{ id: string; name: string }>
    assert.deepStrictEqual(ubik, { id: "c", name: "Ubik" })
    assert.strictEqual(second, emma)
    assert.notStrictEqual(third, dune)
    assert.strictEqual(third?.name, "Dune Messiah")
  })

  it("compares what isn't a plain object by identity", () => {
    const before = new Date(0)
    const next = new Date(1)
    assert.strictEqual(share(before, next), next)
  })
})

describe("a live query's result, shared", () => {
  it.live("stays the same value across a change it doesn't show, and keeps its unchanged rows across one it does", () =>
    Effect.gen(function*() {
      const store = yield* LakeStore.LakeStore
      const books = yield* Types.create({ name: "books" })
      const author = yield* Properties.create({ id: books.id, name: "Author" })
      const pages = yield* Properties.create({ id: books.id, name: "Pages" })
      const dune = yield* Objects.create({ name: "Dune", typeId: books.id })
      let current: unknown
      let changes = -1
      const stop = store.subscribe(store.live(Queries.valuesOf, dune.id), (next) => {
        const shared = share(current, next)
        if (shared !== current) changes++
        current = shared
      })
      const first = current as Queries.ObjectValues

      // Another object's change: Dune's values read again, the same.
      yield* Objects.create({ name: "Emma", typeId: books.id })
      assert.strictEqual(current, first)
      assert.strictEqual(changes, 0)

      // A value on Author: Dune's values change, and Pages' entry is the one before.
      const herbert = yield* Objects.create({ name: "Frank Herbert" })
      yield* Values.add({ id: dune.id, propertyId: author.property.id, value: { objectId: herbert.id } })
      stop()
      const last = current as Queries.ObjectValues
      assert.strictEqual(changes, 1)
      const entry = (values: Queries.ObjectValues, propertyId: string) => values.fields.find((each) => each.property.id === propertyId)
      assert.notStrictEqual(entry(last, author.property.id), entry(first, author.property.id))
      assert.strictEqual(entry(last, pages.property.id), entry(first, pages.property.id))
    }).pipe(Effect.provide(asInBrowser(schema))))
})
