// The queries the web app subscribes to: what they show and leave out, and that they agree with
// the general reads they stand in for.
import { assert, describe, it } from "@effect/vitest"
import { Effect } from "effect"
import { LakeStore } from "./LakeStore.ts"
import { Objects, Properties, Types } from "./operations/index.ts"
import * as Queries from "./queries/index.ts"
import { events } from "./Schema.ts"
import { SystemPropertyId, SystemTypeId } from "./SystemObjects.ts"
import { commit, inMemory, remote } from "./testing.ts"

const run = <Args extends ReadonlyArray<Queries.Argument>, A>(query: Queries.Query<Args, A>, ...args: Args) =>
  LakeStore.use((store) => Effect.sync(() => store.run(query, ...args)))

describe("Queries", () => {
  it.live("thingTypes lists the types people made, in creation order, without relation classes or the trash", () =>
    inMemory(Effect.gen(function*() {
      const resources = yield* Types.create({ name: "resources" })
      const books = yield* Types.create({ name: "books", supertypeId: resources.id })
      const films = yield* Types.create({ name: "films" })
      yield* Properties.create({ id: books.id, name: "Author" })
      yield* Objects.trash({ id: films.id })
      assert.deepStrictEqual(yield* run(Queries.thingTypes), [
        { id: resources.id, name: "resources", supertypeId: SystemTypeId.thing },
        { id: books.id, name: "books", supertypeId: resources.id }
      ])
    })))

  it.live("properties lists every property people made, partners included, without the trash or the built-in ones", () =>
    inMemory(Effect.gen(function*() {
      const dune = yield* Objects.create({ name: "Dune" })
      yield* Properties.create({ id: dune.id, name: "Author" })
      const { property: pages } = yield* Properties.create({ id: dune.id, name: "Pages" })
      yield* Objects.trash({ id: pages.id })
      // A property and its partner are created together, so their order between them follows their IDs.
      assert.deepStrictEqual((yield* run(Queries.properties)).map((property) => property.name).sort(), ["Author", "Author of"])
    })))

  it.live("expectedTypesOf gives a property's expected types in their order, as its values do", () =>
    inMemory(Effect.gen(function*() {
      const dune = yield* Objects.create({ name: "Dune" })
      const people = yield* Types.create({ name: "people" })
      const groups = yield* Types.create({ name: "groups" })
      const { property } = yield* Properties.create({ id: dune.id, name: "Author", expectedTypeIds: [people.id, groups.id] })
      assert.deepStrictEqual(yield* run(Queries.expectedTypesOf, property.id), [people.id, groups.id])
      // The same as the values of its built-in property Expected types.
      const values = yield* Queries.Reads.valuesOf(property.id)
      assert.deepStrictEqual(
        values.fields.find((entry) => entry.property.id === SystemPropertyId.expectedTypes)?.values.map((value) => value.object.id),
        [people.id, groups.id]
      )
      yield* Properties.setExpectedType({ propertyId: property.id, type: { id: groups.id } })
      assert.deepStrictEqual(yield* run(Queries.expectedTypesOf, property.id), [groups.id])
      assert.deepStrictEqual(yield* run(Queries.expectedTypesOf, dune.id), [])
    })))

  // A folder of some tens of thousands of files makes that many objects of `#file`. SQLite takes
  // at most 32,766 values in one statement (Read.ts, `inParts`). The objects arrive as another
  // device's events, a thousand to a commit, since an operation for each would take minutes.
  it.live("elementsOf lists a type's objects when there are more of them than one statement takes values", () =>
    inMemory(Effect.gen(function*() {
      const count = 33_000
      const books = yield* Types.create({ name: "books" })
      const ids = Array.from({ length: count }, (_, i) => `book-${String(i).padStart(5, "0")}`)
      for (let from = 0; from < count; from += 1000) {
        yield* commit(
          ...ids.slice(from, from + 1000).map((id, i) =>
            events.objectCreated({ id, typeId: books.id, name: id, ...remote(from + i) })
          )
        )
      }
      const listed = yield* run(Queries.elementsOf, books.id)
      assert.strictEqual(listed.length, count)
      // In creation order, each with its type.
      assert.deepStrictEqual(listed.slice(0, 2).map((book) => book.id), ids.slice(0, 2))
      assert.deepStrictEqual(listed.at(-1)?.typeIds, [books.id])
      // The objects under `#thing` include them all, as the pickers read them.
      assert.isAtLeast((yield* run(Queries.elementsOf, SystemTypeId.thing)).length, count)
    })), 60_000)
})
