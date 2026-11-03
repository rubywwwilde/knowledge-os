import { NodeFileSystem, NodePath } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { Effect, FileSystem, Layer, Path } from "effect"
import type { ObjectValues } from "./queries/index.ts"
import { Store } from "./Store.ts"
import { relationId } from "./RelationId.ts"
import { events, relationEnds } from "./Schema.ts"
import { SystemRelationClassId, SystemTypeId } from "./SystemObjects.ts"
import { allRows, commit, head, inMemory, names, onDisk, refusal, remote, unchanged } from "./testing.ts"
import { Objects, Properties, RelationClasses, Relations, Types, Values } from "./operations/index.ts"
import { Reads } from "./queries/index.ts"

const { fields } = SystemRelationClassId

const fieldNames = (values: ObjectValues) => values.fields.map((entry) => entry.property.name)
const extraNames = (values: ObjectValues) => values.extra.map((entry) => entry.property.name)
const valuesIn = (values: ObjectValues, propertyId: string) =>
  [...values.fields, ...values.extra].find((entry) => entry.property.id === propertyId)?.values.map((value) => value.object.name)

const orderKey = (id: string, place: 0 | 1) =>
  Store.use((store) => Effect.sync(() => store.query(relationEnds.where({ relationId: id, place }).first())?.order))

// Books, a book and a few relation classes whose first place is a value on it.
const shelf = Effect.gen(function*() {
  const books = yield* Types.create({ name: "books" })
  const dune = yield* Objects.create({ name: "Dune", typeId: books.id })
  const relationClass = (name: string) =>
    RelationClasses.create({ name, places: [{ name }, { name: `${name} of` }] })
  const property = (name: string) => Effect.map(relationClass(name), (created) => ({ ...created.properties[0], classId: created.relationClass.id }))
  // Links a new object as a value of `prop` on `on`.
  const value = (prop: { readonly classId: string }, on: { readonly id: string }, name: string) =>
    Effect.gen(function*() {
      const object = yield* Objects.create({ name })
      return yield* Relations.link({ relationClassId: prop.classId, objectIds: [object.id, on.id] })
    })
  const record = (prop: { readonly id: string }, on: { readonly id: string }) =>
    Relations.link({ relationClassId: fields, objectIds: [prop.id, on.id] })
  const values = Effect.suspend(() => Reads.valuesOf(dune.id))
  return { books, dune, property, value, record, values }
})

// Every block commits and waits for the leader to write to disk, which runs on
// the real clock.
describe("Several types per object", () => {
  it.live("adds and removes types, keeps at least one, and commits nothing when nothing changes", () =>
    inMemory(Effect.gen(function*() {
      const books = yield* Types.create({ name: "books" })
      const films = yield* Types.create({ name: "films" })
      const dune = yield* Objects.create({ name: "Dune", typeId: books.id })

      assert.deepStrictEqual((yield* Objects.addType({ id: dune.id, typeId: films.id })).typeIds, [books.id, films.id])
      yield* unchanged(Objects.addType({ id: dune.id, typeId: films.id }))
      assert.deepStrictEqual((yield* Objects.removeType({ id: dune.id, typeId: books.id })).typeIds, [films.id])
      yield* unchanged(Objects.removeType({ id: dune.id, typeId: books.id }))
      assert.include((yield* refusal(Objects.removeType({ id: dune.id, typeId: films.id }))).message, "at least one type")
      // A new type goes at the end.
      assert.deepStrictEqual((yield* Objects.addType({ id: dune.id, typeId: books.id })).typeIds, [films.id, books.id])
      // Both lists show it.
      assert.include(names(yield* Reads.elementsOf(books.id)), "Dune")
      assert.include(names(yield* Reads.elementsOf(films.id)), "Dune")

      yield* refusal(Objects.addType({ id: dune.id, typeId: SystemTypeId.number }))
      yield* refusal(Objects.addType({ id: dune.id, typeId: SystemTypeId.object }))
      yield* refusal(Objects.addType({ id: dune.id, typeId: "missing" }))
      yield* refusal(Objects.addType({ id: books.id, typeId: films.id }))
      yield* refusal(Objects.removeType({ id: books.id, typeId: SystemTypeId.type }))

      // A type in the trash can't be added, but can still be removed.
      yield* Objects.trash({ id: films.id })
      const poems = yield* Types.create({ name: "poems" })
      yield* refusal(Objects.addType({ id: dune.id, typeId: films.id }))
      assert.deepStrictEqual((yield* Objects.removeType({ id: dune.id, typeId: films.id })).typeIds, [books.id])
      yield* refusal(Objects.addType({ id: poems.id, typeId: books.id }))
    })))

  it.live("replaces every type with one", () =>
    inMemory(Effect.gen(function*() {
      const books = yield* Types.create({ name: "books" })
      const films = yield* Types.create({ name: "films" })
      const people = yield* Types.create({ name: "people" })
      const dune = yield* Objects.create({ name: "Dune", typeId: books.id })
      yield* Objects.addType({ id: dune.id, typeId: films.id })
      assert.deepStrictEqual((yield* Objects.setType({ id: dune.id, typeId: people.id })).typeIds, [people.id])
      // Replacing with a type it already has keeps that one and drops the rest.
      yield* Objects.addType({ id: dune.id, typeId: books.id })
      assert.deepStrictEqual((yield* Objects.setType({ id: dune.id, typeId: books.id })).typeIds, [books.id])
      yield* unchanged(Objects.setType({ id: dune.id, typeId: books.id }))
    })))

  // Two devices that each remove a different one of an object's two types.
  it.live("keeps the last type when two merged removals would take both", () =>
    inMemory(Effect.gen(function*() {
      const books = yield* Types.create({ name: "books" })
      const films = yield* Types.create({ name: "films" })
      const dune = yield* Objects.create({ name: "Dune", typeId: books.id })
      yield* Objects.addType({ id: dune.id, typeId: films.id })
      yield* commit(
        events.objectTypeRemoved({ id: dune.id, typeId: books.id, ...remote(1) }),
        events.objectTypeRemoved({ id: dune.id, typeId: films.id, ...remote(2) })
      )
      // Films was removed last, so its removal is the one without effect. It
      // holds whichever removal arrives first.
      assert.deepStrictEqual((yield* Reads.get(dune.id)).typeIds, [films.id])
      const poems = yield* Types.create({ name: "poems" })
      // Adding a type here keeps the one the object shows.
      assert.deepStrictEqual((yield* Objects.addType({ id: dune.id, typeId: poems.id })).typeIds, [films.id, poems.id])
    })))

  it.live("adds a type once when two devices add it, and keeps the later order", () =>
    inMemory(Effect.gen(function*() {
      const books = yield* Types.create({ name: "books" })
      const films = yield* Types.create({ name: "films" })
      const dune = yield* Objects.create({ name: "Dune", typeId: books.id })
      yield* commit(
        events.objectTypeAdded({ id: dune.id, typeId: films.id, order: "Zz", ...remote(4) }),
        events.objectTypeAdded({ id: dune.id, typeId: films.id, order: "a6", ...remote(3) })
      )
      // The add stamped later puts films before books, whichever arrived last.
      assert.deepStrictEqual((yield* Reads.get(dune.id)).typeIds, [films.id, books.id])
      const rows = (yield* allRows).objectTypes.filter((row) => row.objectId === dune.id)
      assert.lengthOf(rows, 2)
    })))

  it.live("shows the fields of each type in the order of the types, each property once", () =>
    inMemory(Effect.gen(function*() {
      const { books, dune, property, record, values } = yield* shelf
      const films = yield* Types.create({ name: "films" })
      const author = yield* property("Author")
      const director = yield* property("Director")
      const year = yield* property("Year")
      yield* record(author, books)
      yield* record(year, books)
      yield* record(director, films)
      yield* record(year, films)
      yield* Objects.addType({ id: dune.id, typeId: films.id })
      assert.deepStrictEqual(fieldNames(yield* values), ["Author", "Year", "Director"])
      yield* Objects.setType({ id: dune.id, typeId: films.id })
      assert.deepStrictEqual(fieldNames(yield* values), ["Director", "Year"])
    })))
})

describe("Linking and the trash", () => {
  it.live("refuses a link to an object in the trash, and applies one from another device", () =>
    inMemory(Effect.gen(function*() {
      const { dune, property, values } = yield* shelf
      const author = yield* property("Author")
      const herbert = yield* Objects.create({ name: "Frank Herbert" })
      yield* Objects.trash({ id: herbert.id })
      const error = yield* refusal(Relations.link({ relationClassId: author.classId, objectIds: [herbert.id, dune.id] }))
      assert.include(error.message, "in the trash")
      yield* refusal(Relations.link({ relationClassId: author.classId, objectIds: [dune.id, herbert.id] }))

      // The other device linked before it saw the trashing.
      const id = relationId(author.classId, herbert.id, dune.id)
      yield* commit(events.objectCreated({ id, typeId: author.classId, objects: [herbert.id, dune.id], order: ["a0", "a0"], ...remote(5) }))
      const shown = (yield* values).extra[0]!.values[0]!
      assert.strictEqual(shown.object.id, herbert.id)
      assert.isTrue(shown.object.trashed)
    })))
})

describe("Field records and extra fields", () => {
  it.live("records nothing when a value goes into a field its type records", () =>
    inMemory(Effect.gen(function*() {
      const { books, dune, property, record, value, values } = yield* shelf
      const author = yield* property("Author")
      yield* record(author, books)
      const only = yield* value(author, dune, "Frank Herbert")
      yield* Values.remove({ id: dune.id, relationId: only.id })
      assert.isUndefined(yield* Store.use((store) => Effect.sync(() =>
        store.query(relationEnds.where({ relationId: relationId(fields, author.id, dune.id) }).first()))))
      // The type's field stays, empty.
      assert.deepStrictEqual(valuesIn(yield* values, author.id), [])
    })))

  it.live("shows an empty extra field once it has a record, and keeps a field with values when its record is trashed", () =>
    inMemory(Effect.gen(function*() {
      const { dune, property, record, value, values } = yield* shelf
      const rating = yield* property("Rating")
      const recordRelation = yield* record(rating, dune)
      const shown = (yield* values).extra
      assert.deepStrictEqual(shown.map((extra) => [extra.property.name, extra.values.length, extra.recordId]), [["Rating", 0, recordRelation.id]])
      // The record is layout, not a value of the object's own field *Fields*.
      assert.deepStrictEqual(fieldNames(yield* values), [])

      yield* value(rating, dune, "5 stars")
      yield* Objects.trash({ id: recordRelation.id })
      const after = (yield* values).extra
      assert.deepStrictEqual(after.map((extra) => [extra.property.name, extra.recordId]), [["Rating", null]])
      assert.deepStrictEqual(valuesIn(yield* values, rating.id), ["5 stars"])
    })))

  it.live("keeps an extra field without a record in its place when its only value is replaced, recording nothing", () =>
    inMemory(Effect.gen(function*() {
      const { dune, property, value, values } = yield* shelf
      const a = yield* property("A")
      const b = yield* property("B")
      const only = yield* value(a, dune, "a1")
      yield* value(b, dune, "b1")
      const other = yield* Objects.create({ name: "a2" })
      yield* Values.replace({ id: dune.id, relationId: only.id, value: { objectId: other.id } })
      const after = (yield* values).extra
      assert.deepStrictEqual(after.map((extra) => [extra.property.name, extra.recordId]), [["A", null], ["B", null]])
      assert.deepStrictEqual(valuesIn(yield* values, a.id), ["a2"])
    })))

  it.live("orders extra fields: recorded ones by key, then the rest by their earliest relation, trash included", () =>
    inMemory(Effect.gen(function*() {
      const { dune, property, record, value, values } = yield* shelf
      const a = yield* property("A")
      const b = yield* property("B")
      const c = yield* property("C")
      const d = yield* property("D")
      // C's first relation is created first, then trashed and replaced: it
      // keeps its place by the earliest one.
      const oldC = yield* value(c, dune, "c1")
      yield* value(b, dune, "b1")
      yield* value(c, dune, "c2")
      yield* Objects.trash({ id: oldC.id })
      yield* value(a, dune, "a1")
      assert.deepStrictEqual(extraNames(yield* values), ["C", "B", "A"])
      // A recorded extra field comes first.
      yield* record(d, dune)
      assert.deepStrictEqual(extraNames(yield* values), ["D", "C", "B", "A"])
    })))

  // Every relation has its own creation time, so two properties tie only when one
  // relation has the object in both places: both of its properties then share
  // the same earliest relation.
  it.live("breaks a tie in first relations by the lower property ID", () =>
    inMemory(Effect.gen(function*() {
      const { dune, values } = yield* shelf
      const { properties, relationClass } = yield* RelationClasses.create({
        name: "sequel",
        places: [{ name: "Sequel" }, { name: "Prequel" }]
      })
      yield* Relations.link({ relationClassId: relationClass.id, objectIds: [dune.id, dune.id] })
      const byId = [...properties].sort((a, b) => (a.id < b.id ? -1 : 1))
      assert.deepStrictEqual(extraNames(yield* values), names(byId))
    })))

  it.live("moves an extra field, recording the unrecorded ones at their current positions first", () =>
    inMemory(Effect.gen(function*() {
      const { dune, property, record, value, values } = yield* shelf
      const a = yield* property("A")
      const b = yield* property("B")
      const c = yield* property("C")
      const d = yield* property("D")
      yield* record(d, dune)
      yield* value(a, dune, "a1")
      yield* value(b, dune, "b1")
      yield* value(c, dune, "c1")
      assert.deepStrictEqual(extraNames(yield* values), ["D", "A", "B", "C"])

      yield* Properties.moveExtra({ id: dune.id, propertyId: c.id, after: d.id })
      const moved = (yield* values).extra
      assert.deepStrictEqual(moved.map((extra) => extra.property.name), ["D", "C", "A", "B"])
      assert.isTrue(moved.every((extra) => extra.recordId !== null))
      // Already there: nothing to commit.
      yield* unchanged(Properties.moveExtra({ id: dune.id, propertyId: c.id, after: d.id }))
      yield* Properties.moveExtra({ id: dune.id, propertyId: d.id, after: b.id })
      assert.deepStrictEqual(extraNames(yield* values), ["C", "A", "B", "D"])

      yield* refusal(Properties.moveExtra({ id: dune.id, propertyId: "missing", after: null }))
      yield* refusal(Properties.moveExtra({ id: dune.id, propertyId: c.id, after: c.id }))
      yield* refusal(Properties.moveExtra({ id: dune.id, propertyId: c.id, after: "missing" }))
      yield* refusal(Properties.moveExtra({ id: SystemTypeId.thing, propertyId: c.id, after: null }))
    })))

  it.live("refuses to move a type's field on the object", () =>
    inMemory(Effect.gen(function*() {
      const { books, dune, property, record, value } = yield* shelf
      const author = yield* property("Author")
      const extra = yield* property("Extra")
      yield* record(author, books)
      yield* value(extra, dune, "e")
      yield* refusal(Properties.moveExtra({ id: dune.id, propertyId: author.id, after: null }))
      yield* refusal(Properties.moveExtra({ id: dune.id, propertyId: extra.id, after: author.id }))
    })))

  it.live("keeps an extra field, empty and in place, when its last value is removed", () =>
    inMemory(Effect.gen(function*() {
      const { dune, property, value, values } = yield* shelf
      const a = yield* property("A")
      const b = yield* property("B")
      const c = yield* property("C")
      yield* value(a, dune, "a1")
      const onlyB = yield* value(b, dune, "b1")
      yield* value(c, dune, "c1")
      const secondA = yield* value(a, dune, "a2")

      // Not the last value: nothing is recorded.
      yield* Values.remove({ id: dune.id, relationId: secondA.id })
      assert.isTrue((yield* values).extra.every((extra) => extra.recordId === null))

      yield* Values.remove({ id: dune.id, relationId: onlyB.id })
      const after = (yield* values).extra
      assert.deepStrictEqual(after.map((extra) => [extra.property.name, extra.values.length]), [["A", 1], ["B", 0], ["C", 1]])
      // B and every unrecorded field before it got a record; C didn't need one.
      assert.deepStrictEqual(after.map((extra) => extra.recordId !== null), [true, true, false])
      assert.isTrue((yield* Reads.get(onlyB.id)).trashed)
      // Removing it again changes nothing.
      yield* unchanged(Values.remove({ id: dune.id, relationId: onlyB.id }))
    })))

  it.live("doesn't keep the field on the other object, and refuses what isn't a value on the object", () =>
    inMemory(Effect.gen(function*() {
      const { dune, property, value } = yield* shelf
      const author = yield* property("Author")
      const relation = yield* value(author, dune, "Frank Herbert")
      const herbert = (yield* Reads.valuesOf(dune.id)).extra[0]!.values[0]!.object
      // Removed from Herbert's side, so Herbert's field goes, and Dune's
      // field, on the other side, goes too.
      yield* Values.remove({ id: herbert.id, relationId: relation.id })
      assert.deepStrictEqual((yield* Reads.valuesOf(herbert.id)).extra.map((extra) => extra.property.name), ["Author of"])
      assert.deepStrictEqual((yield* Reads.valuesOf(dune.id)).extra, [])

      const other = yield* Objects.create({ name: "Other" })
      yield* refusal(Values.remove({ id: other.id, relationId: relation.id }))
      yield* refusal(Values.remove({ id: dune.id, relationId: dune.id }))
      yield* refusal(Values.remove({ id: dune.id, relationId: "missing" }))
    })))
})

describe("Order keys from another device", () => {
  it.live("counts a key fractional indexing doesn't accept as missing, and gives fresh keys on the next link or move", () =>
    inMemory(Effect.gen(function*() {
      const { dune, property, value, values } = yield* shelf
      const author = yield* property("Author")
      const a = yield* value(author, dune, "A")
      const b = yield* value(author, dune, "B")
      yield* commit(events.relationMoved({ id: a.id, place: 0, order: "not a key!", ...remote(6) }))
      // It sorts last, and nothing fails.
      assert.deepStrictEqual(valuesIn(yield* values, author.id), ["B", "A"])

      yield* value(author, dune, "C")
      assert.deepStrictEqual(valuesIn(yield* values, author.id), ["B", "A", "C"])
      const fixed = yield* orderKey(a.id, 0)
      assert.notStrictEqual(fixed, "not a key!")

      yield* commit(events.relationMoved({ id: b.id, place: 0, order: "", ...remote(7) }))
      assert.deepStrictEqual(valuesIn(yield* values, author.id), ["A", "C", "B"])
      yield* Relations.move({ id: b.id, place: 0, after: a.id })
      assert.deepStrictEqual(valuesIn(yield* values, author.id), ["A", "B", "C"])
    })))

  it.live("counts a bad key among an object's types as missing", () =>
    inMemory(Effect.gen(function*() {
      const books = yield* Types.create({ name: "books" })
      const films = yield* Types.create({ name: "films" })
      const poems = yield* Types.create({ name: "poems" })
      const dune = yield* Objects.create({ name: "Dune", typeId: books.id })
      yield* commit(events.objectTypeAdded({ id: dune.id, typeId: films.id, order: "??", ...remote(8) }))
      assert.deepStrictEqual((yield* Reads.get(dune.id)).typeIds, [books.id, films.id])
      assert.deepStrictEqual((yield* Objects.addType({ id: dune.id, typeId: poems.id })).typeIds, [books.id, poems.id, films.id])
    })))
})

describe("Field records on disk", () => {
  it.live("rebuilds the same tables from the history alone", () =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const path = yield* Path.Path
      const dir = yield* fs.makeTempDirectoryScoped({ prefix: "knowledge-os-lake-" })

      const written = yield* onDisk(dir)(Effect.gen(function*() {
        const { dune, property, record, value, values } = yield* shelf
        const films = yield* Types.create({ name: "films" })
        yield* Objects.addType({ id: dune.id, typeId: films.id })
        const a = yield* property("A")
        const b = yield* property("B")
        yield* record(a, films)
        yield* value(b, dune, "b1")
        const c = yield* property("C")
        const onlyC = yield* value(c, dune, "c1")
        yield* Properties.moveExtra({ id: dune.id, propertyId: c.id, after: null })
        yield* Values.remove({ id: dune.id, relationId: onlyC.id })
        yield* Objects.removeType({ id: dune.id, typeId: films.id })
        return { dune: dune.id, rows: yield* allRows, head: yield* head, values: yield* values }
      }))
      // A was recorded only on #films. Once #films is removed, nothing records
      // the empty field, so it disappears.
      assert.deepStrictEqual(extraNames(written.values), ["C", "B"])

      const reopened = yield* onDisk(dir)(Effect.gen(function*() {
        return { dune: written.dune, rows: yield* allRows, head: yield* head, values: yield* Reads.valuesOf(written.dune) }
      }))
      assert.deepStrictEqual(reopened, written)

      const store = path.join(dir, (yield* fs.readDirectory(dir))[0]!)
      for (const file of (yield* fs.readDirectory(store)).filter((name) => name.startsWith("state"))) {
        yield* fs.remove(path.join(store, file))
      }
      assert.deepStrictEqual(yield* onDisk(dir)(allRows), written.rows)
    }).pipe(Effect.scoped, Effect.provide(Layer.merge(NodeFileSystem.layer, NodePath.layer))))
})
