// The compound operations: each makes its whole change in one commit, and a refused one commits
// nothing (MAR-138). The web app and MCP both call them, so they hold for both.
import { assert, describe, it } from "@effect/vitest"
import { Effect } from "effect"
import { LakeStore } from "./LakeStore.ts"
import { Objects, Properties, Types, Values } from "./operations/index.ts"
import * as Queries from "./queries/index.ts"
import { Reads } from "./queries/index.ts"
import { SystemTypeId } from "./SystemObjects.ts"
import { countingCommits, inMemory, names, refusal, unchanged } from "./testing.ts"

const expectedTypes = (propertyId: string) =>
  LakeStore.use((store) => Effect.sync(() => store.run(Queries.expectedTypesOf, propertyId)))

describe("Commits", () => {
  it.live("a live query runs once per commit, so one operation counts as one", () =>
    inMemory(Effect.gen(function*() {
      const { commits } = yield* countingCommits(Objects.create({ name: "Dune" }))
      assert.strictEqual(commits, 1)
      const none = yield* countingCommits(Effect.void)
      assert.strictEqual(none.commits, 0)
      // Two operations in a row are two commits, so the count tells one change from two.
      const two = yield* countingCommits(Effect.andThen(Objects.create({ name: "Emma" }), Objects.create({ name: "Ubik" })))
      assert.strictEqual(two.commits, 2)
    })))
})

describe("Properties.create", () => {
  it.live("makes the property, its partner and the record on a type in one commit", () =>
    inMemory(Effect.gen(function*() {
      const books = yield* Types.create({ name: "books" })
      const people = yield* Types.create({ name: "people" })
      const { commits, result } = yield* countingCommits(
        Properties.create({ id: books.id, name: " Author ", expectedTypeIds: [people.id] })
      )
      assert.strictEqual(commits, 1)
      assert.strictEqual(result.property.name, "Author")
      assert.strictEqual(result.partner.name, "Author of")
      assert.deepStrictEqual(names(yield* Reads.fieldsOf(books.id)), ["Author"])
      assert.deepStrictEqual(yield* expectedTypes(result.property.id), [people.id])
    })))

  it.live("on one object, the property shows as its extra field, even empty", () =>
    inMemory(Effect.gen(function*() {
      const dune = yield* Objects.create({ name: "Dune" })
      yield* Properties.create({ id: dune.id, name: "Author" })
      const values = yield* Reads.valuesOf(dune.id)
      assert.deepStrictEqual(values.extra.map((entry) => [entry.property.name, entry.values.length]), [["Author", 0]])
    })))

  it.live("refuses a target in the trash, a bad name or an expected type that isn't one, committing nothing", () =>
    inMemory(Effect.gen(function*() {
      const dune = yield* Objects.create({ name: "Dune" })
      const emma = yield* Objects.create({ name: "Emma" })
      yield* Objects.trash({ id: emma.id })
      const trashed = yield* refusal(Properties.create({ id: emma.id, name: "Author" }))
      assert.include(trashed.message, "in the trash")
      yield* refusal(Properties.create({ id: dune.id, name: "  " }))
      const notType = yield* refusal(Properties.create({ id: dune.id, name: "Author", expectedTypeIds: [emma.id] }))
      assert.include(notType.message, "Only a type can be an expected type")
      yield* refusal(Properties.create({ id: "nothing", name: "Author" }))
    })))
})

describe("Properties.setExpectedType", () => {
  it.live("replaces the expected types with one that exists, a new one, or none, one commit each", () =>
    inMemory(Effect.gen(function*() {
      const dune = yield* Objects.create({ name: "Dune" })
      const people = yield* Types.create({ name: "people" })
      const { property } = yield* Properties.create({ id: dune.id, name: "Author", expectedTypeIds: [SystemTypeId.date] })

      const toPeople = yield* countingCommits(Properties.setExpectedType({ propertyId: property.id, type: { id: people.id } }))
      assert.strictEqual(toPeople.commits, 1)
      assert.deepStrictEqual(yield* expectedTypes(property.id), [people.id])

      const toNew = yield* countingCommits(Properties.setExpectedType({ propertyId: property.id, type: { name: "writers" } }))
      assert.strictEqual(toNew.commits, 1)
      const [writers] = yield* expectedTypes(property.id)
      const created = yield* Reads.get(writers ?? "")
      assert.strictEqual(created.name, "writers")
      assert.strictEqual(created.supertypeId, SystemTypeId.thing)

      yield* Properties.setExpectedType({ propertyId: property.id, type: null })
      assert.deepStrictEqual(yield* expectedTypes(property.id), [])
    })))

  it.live("taking the type it has already changes nothing", () =>
    inMemory(Effect.gen(function*() {
      const dune = yield* Objects.create({ name: "Dune" })
      const people = yield* Types.create({ name: "people" })
      const { property } = yield* Properties.create({ id: dune.id, name: "Author", expectedTypeIds: [people.id] })
      const again = yield* countingCommits(Properties.setExpectedType({ propertyId: property.id, type: { id: people.id } }))
      assert.strictEqual(again.commits, 0)
    })))

  it.live("a refused new type leaves the property as it was", () =>
    inMemory(Effect.gen(function*() {
      const dune = yield* Objects.create({ name: "Dune" })
      const { property } = yield* Properties.create({ id: dune.id, name: "Pages", expectedTypeIds: [SystemTypeId.number] })
      const tooLong = yield* refusal(Properties.setExpectedType({ propertyId: property.id, type: { name: "x".repeat(101) } }))
      assert.include(tooLong.message, "100")
      assert.deepStrictEqual(yield* expectedTypes(property.id), [SystemTypeId.number])
      yield* refusal(Properties.setExpectedType({ propertyId: dune.id, type: null }))
    })))
})

describe("Values.add", () => {
  it.live("adds an object, a number, a date or a new object, one commit each", () =>
    inMemory(Effect.gen(function*() {
      const books = yield* Types.create({ name: "books" })
      const people = yield* Types.create({ name: "people" })
      const dune = yield* Objects.create({ name: "Dune", typeId: books.id })
      const herbert = yield* Objects.create({ name: "Frank Herbert", typeId: people.id })
      const { property: author } = yield* Properties.create({ id: books.id, name: "Author", expectedTypeIds: [people.id] })
      const { property: pages } = yield* Properties.create({ id: books.id, name: "Pages", expectedTypeIds: [SystemTypeId.number] })
      const { property: published } = yield* Properties.create({ id: books.id, name: "Published", expectedTypeIds: [SystemTypeId.date] })

      const byObject = yield* countingCommits(Values.add({ id: dune.id, propertyId: author.id, value: { objectId: herbert.id } }))
      assert.strictEqual(byObject.commits, 1)
      const byNumber = yield* countingCommits(Values.add({ id: dune.id, propertyId: pages.id, value: { number: "0412.0" } }))
      assert.strictEqual(byNumber.commits, 1)
      assert.strictEqual(byNumber.result.value.name, "412")
      yield* Values.add({ id: dune.id, propertyId: published.id, value: { date: "1965-08-01" } })
      const byNew = yield* countingCommits(Values.add({ id: dune.id, propertyId: author.id, value: { newObject: " Brian Herbert " } }))
      assert.strictEqual(byNew.commits, 1)
      // A new value gets the property's expected type.
      assert.deepStrictEqual(byNew.result.value.typeIds, [people.id])
      assert.strictEqual(byNew.result.value.name, "Brian Herbert")

      const values = yield* Reads.valuesOf(dune.id)
      assert.deepStrictEqual(
        values.fields.map((entry) => [entry.property.name, entry.values.map((value) => value.object.name)]),
        [["Author", ["Frank Herbert", "Brian Herbert"]], ["Pages", ["412"]], ["Published", ["1965-08-01"]]]
      )
      // Adding a number another object already has creates nothing more.
      const emma = yield* Objects.create({ name: "Emma", typeId: books.id })
      const again = yield* countingCommits(Values.add({ id: emma.id, propertyId: pages.id, value: { number: "412" } }))
      assert.strictEqual(again.result.value.id, byNumber.result.value.id)
    })))

  it.live("a new object gets #thing when the property expects no type of objects", () =>
    inMemory(Effect.gen(function*() {
      const dune = yield* Objects.create({ name: "Dune" })
      const { property } = yield* Properties.create({ id: dune.id, name: "Sequel" })
      const { value } = yield* Values.add({ id: dune.id, propertyId: property.id, value: { newObject: "Dune Messiah" } })
      assert.deepStrictEqual(value.typeIds, [SystemTypeId.thing])
    })))

  it.live("refuses a value that isn't a number, a property that isn't one, or an object in the trash, committing nothing", () =>
    inMemory(Effect.gen(function*() {
      const dune = yield* Objects.create({ name: "Dune" })
      const emma = yield* Objects.create({ name: "Emma" })
      const { property } = yield* Properties.create({ id: dune.id, name: "Pages", expectedTypeIds: [SystemTypeId.number] })
      const notNumber = yield* refusal(Values.add({ id: dune.id, propertyId: property.id, value: { number: "many" } }))
      assert.include(notNumber.message, "isn't a number")
      yield* refusal(Values.add({ id: dune.id, propertyId: emma.id, value: { objectId: emma.id } }))
      yield* Objects.trash({ id: emma.id })
      yield* refusal(Values.add({ id: dune.id, propertyId: property.id, value: { objectId: emma.id } }))
    })))

  it.live("puts a value right after another, or first, in one commit", () =>
    inMemory(Effect.gen(function*() {
      const dune = yield* Objects.create({ name: "Dune" })
      const { property: pages } = yield* Properties.create({ id: dune.id, name: "Pages", expectedTypeIds: [SystemTypeId.number] })
      const add = (number: string, after?: string | null) =>
        Effect.map(Values.add({ id: dune.id, propertyId: pages.id, value: { number }, after }), (added) => added.relation)
      const shown = Effect.map(
        Reads.valuesOf(dune.id),
        (values) => names(values.extra.find((entry) => entry.property.id === pages.id)!.values.map((value) => value.object))
      )
      const one = yield* add("1")
      const three = yield* add("3")
      const { commits } = yield* countingCommits(add("2", one.id))
      assert.strictEqual(commits, 1)
      assert.deepStrictEqual(yield* shown, ["1", "2", "3"])
      yield* add("0", null)
      assert.deepStrictEqual(yield* shown, ["0", "1", "2", "3"])
      // After the last value is the end, as without `after`.
      yield* add("4", three.id)
      assert.deepStrictEqual(yield* shown, ["0", "1", "2", "3", "4"])
      // A value the property already has moves there; already there, nothing changes.
      yield* add("4", null)
      assert.deepStrictEqual(yield* shown, ["4", "0", "1", "2", "3"])
      yield* unchanged(add("4", null))
      yield* unchanged(add("4"))
      // A removed value comes back where it is put.
      yield* Values.remove({ id: dune.id, relationId: one.id })
      yield* add("1", three.id)
      assert.deepStrictEqual(yield* shown, ["4", "0", "2", "3", "1"])
    })))

  it.live("refuses to put a value after one that isn't a value of the property on the object", () =>
    inMemory(Effect.gen(function*() {
      const dune = yield* Objects.create({ name: "Dune" })
      const emma = yield* Objects.create({ name: "Emma" })
      const { property: pages } = yield* Properties.create({ id: dune.id, name: "Pages", expectedTypeIds: [SystemTypeId.number] })
      const theirs = yield* Values.add({ id: emma.id, propertyId: pages.id, value: { number: "7" } })
      const ours = yield* Values.add({ id: dune.id, propertyId: pages.id, value: { number: "1" } })
      yield* Values.remove({ id: dune.id, relationId: ours.relation.id })
      for (const after of [theirs.relation.id, ours.relation.id, "missing"]) {
        const refused = yield* refusal(Values.add({ id: dune.id, propertyId: pages.id, value: { number: "2" }, after }))
        assert.include(refused.message, "can't go after it")
      }
    })))
})

describe("Values.replace", () => {
  // A book with Pages, a property of numbers recorded on it, so an extra property.
  const book = Effect.gen(function*() {
    const dune = yield* Objects.create({ name: "Dune" })
    const { property: pages } = yield* Properties.create({ id: dune.id, name: "Pages", expectedTypeIds: [SystemTypeId.number] })
    const add = (number: string) => Effect.map(Values.add({ id: dune.id, propertyId: pages.id, value: { number } }), (added) => added.relation)
    const shown = Effect.map(
      Reads.valuesOf(dune.id),
      (values) => names(values.extra.find((entry) => entry.property.id === pages.id)!.values.map((value) => value.object))
    )
    return { dune, pages, add, shown }
  })

  it.live("puts the new value in the old one's place and trashes the old relation, in one commit", () =>
    inMemory(Effect.gen(function*() {
      const { add, dune, shown } = yield* book
      yield* add("1")
      const middle = yield* add("2")
      yield* add("3")
      const { commits, result } = yield* countingCommits(Values.replace({ id: dune.id, relationId: middle.id, value: { number: "5" } }))
      assert.strictEqual(commits, 1)
      assert.strictEqual(result.value.name, "5")
      assert.deepStrictEqual(yield* shown, ["1", "5", "3"])
      assert.isTrue((yield* Reads.get(middle.id)).trashed)
      // The new value has a key of its own: the old one, restored, stands just before it.
      yield* Objects.restore({ id: middle.id })
      assert.deepStrictEqual(yield* shown, ["1", "2", "5", "3"])
    })))

  it.live("changes nothing for the same value, and moves a value the property already has into the old place", () =>
    inMemory(Effect.gen(function*() {
      const { add, dune, shown } = yield* book
      const first = yield* add("1")
      yield* add("2")
      yield* add("3")
      const same = yield* unchanged(Values.replace({ id: dune.id, relationId: first.id, value: { number: "01.0" } }))
      assert.strictEqual(same.relation.id, first.id)
      yield* Values.replace({ id: dune.id, relationId: first.id, value: { number: "3" } })
      assert.deepStrictEqual(yield* shown, ["3", "2"])
    })))

  it.live("refuses a relation in the trash, one that isn't a value on the object, and a bad number, committing nothing", () =>
    inMemory(Effect.gen(function*() {
      const { add, dune, pages } = yield* book
      const removed = yield* add("1")
      const kept = yield* add("2")
      yield* Values.remove({ id: dune.id, relationId: removed.id })
      assert.include(
        (yield* refusal(Values.replace({ id: dune.id, relationId: removed.id, value: { number: "5" } }))).message,
        "is in the trash, so it can't be replaced"
      )
      const emma = yield* Objects.create({ name: "Emma" })
      assert.include((yield* refusal(Values.replace({ id: emma.id, relationId: kept.id, value: { number: "5" } }))).message, "isn't a value on")
      assert.include((yield* refusal(Values.replace({ id: dune.id, relationId: pages.id, value: { number: "5" } }))).message, "isn't a relation")
      assert.include((yield* refusal(Values.replace({ id: dune.id, relationId: kept.id, value: { number: "many" } }))).message, "isn't a number")
      yield* refusal(Values.replace({ id: dune.id, relationId: "missing", value: { number: "5" } }))
    })))

  it.live("refuses an object in the trash; the new value goes at the end on its own side", () =>
    inMemory(Effect.gen(function*() {
      const books = yield* Types.create({ name: "books" })
      const people = yield* Types.create({ name: "people" })
      const dune = yield* Objects.create({ name: "Dune", typeId: books.id })
      const emma = yield* Objects.create({ name: "Emma", typeId: books.id })
      const herbert = yield* Objects.create({ name: "Frank Herbert", typeId: people.id })
      const brian = yield* Objects.create({ name: "Brian Herbert", typeId: people.id })
      const { partner, property: author } = yield* Properties.create({ id: books.id, name: "Author", expectedTypeIds: [people.id] })
      const authored = (id: string) =>
        Effect.map(Reads.valuesOf(id), (values) => values.extra.flatMap((entry) => entry.property.id === partner.id ? names(entry.values.map((value) => value.object)) : []))
      const byFrank = yield* Values.add({ id: dune.id, propertyId: author.id, value: { objectId: herbert.id } })
      yield* Values.add({ id: emma.id, propertyId: author.id, value: { objectId: brian.id } })

      const ghost = yield* Objects.create({ name: "Ghost", typeId: people.id })
      yield* Objects.trash({ id: ghost.id })
      assert.include(
        (yield* refusal(Values.replace({ id: dune.id, relationId: byFrank.relation.id, value: { objectId: ghost.id } }))).message,
        "in the trash"
      )

      yield* Values.replace({ id: dune.id, relationId: byFrank.relation.id, value: { objectId: brian.id } })
      assert.deepStrictEqual(yield* authored(brian.id), ["Emma", "Dune"])
      assert.deepStrictEqual(yield* authored(herbert.id), [])
      // A new object as the value gets the property's expected type.
      const { relation } = yield* Values.add({ id: emma.id, propertyId: author.id, value: { objectId: herbert.id } })
      const made = yield* Values.replace({ id: emma.id, relationId: relation.id, value: { newObject: "Kevin J. Anderson" } })
      assert.deepStrictEqual(made.value.typeIds, [people.id])
    })))
})
