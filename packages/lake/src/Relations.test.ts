import { NodeFileSystem, NodePath } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { Effect, FileSystem, Layer, Path } from "effect"
import { Lake, type ObjectValues } from "./Lake.ts"
import { LakeStore } from "./LakeStore.ts"
import { relationId } from "./RelationId.ts"
import { events, relationEnds } from "./Schema.ts"
import { SystemPropertyId, SystemRelationClassId, systemRelations, SystemTypeId } from "./SystemObjects.ts"
import { allRows, commit, head, ids, inMemory, names, onDisk, refusal, remote, unchanged } from "./testing.ts"
import { normalizeDate, normalizeNumber } from "./Value.ts"

const { fields, expectedTypes } = SystemRelationClassId

// The names of the values a property shows on an object, or undefined when
// the object doesn't show the property at all.
const valuesIn = (values: ObjectValues, propertyId: string) =>
  [...values.fields, ...values.extra].find((entry) => entry.property.id === propertyId)?.values.map((value) => value.object.name)

const fieldNames = (values: ObjectValues) => values.fields.map((entry) => entry.property.name)
const extraNames = (values: ObjectValues) => values.extra.map((entry) => entry.property.name)

// Books, people and the relation class *authorship* between them.
const library = Effect.gen(function*() {
  const lake = yield* Lake
  const books = yield* lake.createType({ name: "books" })
  const people = yield* lake.createType({ name: "people" })
  const { properties: [author, writings], relationClass: authorship } = yield* lake.createRelationClass({
    name: "authorship",
    places: [{ name: "Author", expectedTypeIds: [people.id] }, { name: "Books", expectedTypeIds: [books.id] }]
  })
  const dune = yield* lake.createObject({ name: "Dune", typeId: books.id })
  const herbert = yield* lake.createObject({ name: "Frank Herbert", typeId: people.id })
  const person = (name: string) => lake.createObject({ name, typeId: people.id })
  const writes = (writer: { readonly id: string }, book: { readonly id: string }) =>
    lake.link({ relationClassId: authorship.id, objectIds: [writer.id, book.id] })
  return { lake, books, people, authorship, author, writings, dune, herbert, person, writes }
})

const orderKey = (id: string, place: 0 | 1) =>
  LakeStore.use(({ store }) => Effect.sync(() => store.query(relationEnds.where({ relationId: id, place }).first())?.order))

describe("Relation IDs and values", () => {
  it("computes a relation's ID as a UUIDv5 of its class and its two objects", () => {
    // Computed independently with Python's uuid.uuid5 under the same namespace.
    assert.strictEqual(relationId(fields, SystemPropertyId.fields, SystemTypeId.type), "634b8ec4-3891-55af-85b1-a590784d173b")
    assert.notStrictEqual(relationId(expectedTypes, SystemPropertyId.fields, SystemTypeId.type), relationId(fields, SystemPropertyId.fields, SystemTypeId.type))
    assert.notStrictEqual(relationId(fields, SystemTypeId.type, SystemPropertyId.fields), relationId(fields, SystemPropertyId.fields, SystemTypeId.type))
  })

  it("writes numbers in their shortest exact decimal form and accepts only real calendar days", () => {
    assert.strictEqual(normalizeNumber("007.50"), "7.5")
    assert.strictEqual(normalizeNumber(" 0.1 "), "0.1")
    assert.strictEqual(normalizeNumber("-3.000"), "-3")
    assert.strictEqual(normalizeNumber("-0.0"), "0")
    assert.strictEqual(normalizeNumber("0012"), "12")
    for (const bad of ["1e3", ".5", "5.", "+5", "abc", "", "1,5"]) assert.isUndefined(normalizeNumber(bad), bad)
    assert.strictEqual(normalizeDate("1965-08-01"), "1965-08-01")
    assert.strictEqual(normalizeDate("2024-02-29"), "2024-02-29")
    for (const bad of ["2026-02-29", "1900-02-29", "2026-13-01", "2026-04-31", "2026-00-10", "1965-8-1"]) {
      assert.isUndefined(normalizeDate(bad), bad)
    }
  })
})

// Every block commits and waits for the leader to write to disk, which runs on
// the real clock.
describe("Lake relations", () => {
  it.live("creates the built-in relation classes, properties and relations on boot", () =>
    inMemory(Effect.gen(function*() {
      const lake = yield* Lake
      assert.deepStrictEqual(names(yield* lake.fieldsOf(SystemTypeId.type)), ["Fields", "Expected in"])
      assert.deepStrictEqual(names(yield* lake.fieldsOf(SystemTypeId.property)), ["Field of", "Expected types"])
      // A relation class is a type, so it shows the fields of #type.
      assert.deepStrictEqual(names(yield* lake.fieldsOf(SystemTypeId.relationClass)), ["Fields", "Expected in"])

      const property = yield* lake.valuesOf(SystemTypeId.property)
      assert.deepStrictEqual(valuesIn(property, SystemPropertyId.fields), ["Field of", "Expected types"])
      assert.deepStrictEqual(valuesIn(property, SystemPropertyId.expectedIn), ["Fields", "Expected in"])
      const fieldsProperty = yield* lake.valuesOf(SystemPropertyId.fields)
      assert.deepStrictEqual(fieldNames(fieldsProperty), ["Field of", "Expected types"])
      assert.deepStrictEqual(valuesIn(fieldsProperty, SystemPropertyId.fieldOf), ["type"])
      assert.deepStrictEqual(valuesIn(fieldsProperty, SystemPropertyId.expectedTypes), ["property"])

      const fieldsClass = yield* lake.get(fields)
      assert.deepStrictEqual(fieldsClass.typeIds, [SystemTypeId.relationClass])
      assert.strictEqual(fieldsClass.supertypeId, SystemTypeId.relation)

      yield* refusal(lake.rename({ id: SystemPropertyId.fields, name: "Columns" }))
      yield* refusal(lake.trash({ id: fields }))
      yield* refusal(lake.trash({ id: SystemPropertyId.expectedIn }))
      yield* refusal(lake.trash({ id: systemRelations[0]!.id }))
    })))

  it.live("creates a relation class with both properties and links their expected types", () =>
    inMemory(Effect.gen(function*() {
      const { author, authorship, books, lake, people, writings } = yield* library
      assert.deepStrictEqual(authorship.typeIds, [SystemTypeId.relationClass])
      assert.strictEqual(authorship.supertypeId, SystemTypeId.relation)
      assert.deepStrictEqual(names([author, writings]), ["Author", "Books"])
      assert.deepStrictEqual(author.typeIds, [SystemTypeId.property])
      assert.deepStrictEqual(valuesIn(yield* lake.valuesOf(author.id), SystemPropertyId.expectedTypes), ["people"])
      assert.deepStrictEqual(valuesIn(yield* lake.valuesOf(writings.id), SystemPropertyId.expectedTypes), ["books"])
      assert.deepStrictEqual(valuesIn(yield* lake.valuesOf(people.id), SystemPropertyId.expectedIn), ["Author"])
      assert.deepStrictEqual(valuesIn(yield* lake.valuesOf(books.id), SystemPropertyId.expectedIn), ["Books"])

      // Both places expecting the same type give it two values in order.
      const { properties: [left, right] } = yield* lake.createRelationClass({
        name: "friendship",
        places: [{ name: "Friend", expectedTypeIds: [people.id] }, { name: "Friend of", expectedTypeIds: [people.id] }]
      })
      assert.deepStrictEqual(valuesIn(yield* lake.valuesOf(people.id), SystemPropertyId.expectedIn), ["Author", left.name, right.name])

      const dune = yield* lake.createObject({ name: "Dune" })
      assert.strictEqual((yield* refusal(lake.createRelationClass({ name: " ", places: [{ name: "A" }, { name: "B" }] }))).message, "Enter a name.")
      yield* refusal(lake.createRelationClass({ name: "x", places: [{ name: "" }, { name: "B" }] }))
      yield* refusal(lake.createRelationClass({ name: "x", places: [{ name: "A", expectedTypeIds: [dune.id] }, { name: "B" }] }))
      yield* refusal(lake.createRelationClass({ name: "x", places: [{ name: "A", expectedTypeIds: ["missing"] }, { name: "B" }] }))
    })))

  it.live("links values on both sides, in the order they were added, and links a pair once", () =>
    inMemory(Effect.gen(function*() {
      const { author, books, dune, herbert, lake, person, writes, writings } = yield* library
      const first = yield* writes(herbert, dune)
      assert.deepStrictEqual(first.typeIds, [first.typeIds[0]!])
      assert.strictEqual(first.name, "")
      // `#books` doesn't show Author yet, so it is an extra field.
      assert.deepStrictEqual(valuesIn(yield* lake.valuesOf(dune.id), author.id), ["Frank Herbert"])
      assert.deepStrictEqual(extraNames(yield* lake.valuesOf(dune.id)), ["Author"])
      assert.deepStrictEqual(valuesIn(yield* lake.valuesOf(herbert.id), writings.id), ["Dune"])

      yield* lake.link({ relationClassId: fields, objectIds: [author.id, books.id] })
      const withField = yield* lake.valuesOf(dune.id)
      assert.deepStrictEqual(fieldNames(withField), ["Author"])
      assert.deepStrictEqual(withField.extra, [])

      const anderson = yield* person("Kevin J. Anderson")
      yield* writes(anderson, dune)
      assert.deepStrictEqual(valuesIn(yield* lake.valuesOf(dune.id), author.id), ["Frank Herbert", "Kevin J. Anderson"])

      // Linking the same pair again is the same relation and commits nothing.
      assert.strictEqual((yield* unchanged(writes(herbert, dune))).id, first.id)
      assert.strictEqual(first.id, relationId(first.typeIds[0]!, herbert.id, dune.id))

      // A field shows on every element of the type, empty when it has no value.
      const emptyBook = yield* lake.createObject({ name: "Untitled draft", typeId: books.id })
      assert.deepStrictEqual(valuesIn(yield* lake.valuesOf(emptyBook.id), author.id), [])
    })))

  it.live("adds a value to a field by its property, from either side of the relation class", () =>
    inMemory(Effect.gen(function*() {
      const { author, authorship, dune, herbert, lake, person, writings } = yield* library
      // Author names place 0, so Frank Herbert goes in place 0 and Dune in place 1.
      const relation = yield* lake.addValue({ id: dune.id, propertyId: author.id, valueId: herbert.id })
      assert.strictEqual(relation.id, relationId(authorship.id, herbert.id, dune.id))
      // Books names place 1: the same pair from Frank Herbert's side is the same relation.
      assert.strictEqual((yield* unchanged(lake.addValue({ id: herbert.id, propertyId: writings.id, valueId: dune.id }))).id, relation.id)
      const anderson = yield* person("Kevin J. Anderson")
      yield* lake.addValue({ id: anderson.id, propertyId: writings.id, valueId: dune.id })
      assert.deepStrictEqual(valuesIn(yield* lake.valuesOf(dune.id), author.id), ["Frank Herbert", "Kevin J. Anderson"])

      assert.include((yield* refusal(lake.addValue({ id: dune.id, propertyId: authorship.id, valueId: herbert.id }))).message, "isn't a property")
      yield* refusal(lake.addValue({ id: dune.id, propertyId: "missing", valueId: herbert.id }))
      yield* refusal(lake.addValue({ id: dune.id, propertyId: author.id, valueId: "missing" }))
    })))

  it.live("removes a value by trashing its relation, and restores it in its old place on a new link", () =>
    inMemory(Effect.gen(function*() {
      const { author, dune, herbert, lake, person, writes, writings } = yield* library
      const anderson = yield* person("Kevin J. Anderson")
      const third = yield* person("Brian Herbert")
      yield* writes(herbert, dune)
      const middle = yield* writes(anderson, dune)
      yield* writes(third, dune)

      yield* lake.trash({ id: middle.id })
      // Gone from both sides. The extra field with no values left disappears.
      assert.deepStrictEqual(valuesIn(yield* lake.valuesOf(dune.id), author.id), ["Frank Herbert", "Brian Herbert"])
      assert.isUndefined(valuesIn(yield* lake.valuesOf(anderson.id), writings.id))

      const relinked = yield* writes(anderson, dune)
      assert.strictEqual(relinked.id, middle.id)
      assert.isFalse(relinked.trashed)
      assert.deepStrictEqual(valuesIn(yield* lake.valuesOf(dune.id), author.id), ["Frank Herbert", "Kevin J. Anderson", "Brian Herbert"])

      // A value whose object is in the trash stays, marked.
      yield* lake.trash({ id: herbert.id })
      const marked = (yield* lake.valuesOf(dune.id)).extra[0]!.values[0]!
      assert.strictEqual(marked.object.id, herbert.id)
      assert.isTrue(marked.object.trashed)
    })))

  it.live("refuses a field that isn't a property and an expected type that isn't a type; expected types refuse nothing", () =>
    inMemory(Effect.gen(function*() {
      const { author, authorship, books, dune, lake, writes } = yield* library
      assert.include((yield* refusal(lake.link({ relationClassId: fields, objectIds: [dune.id, books.id] }))).message, "Only a property")
      assert.include((yield* refusal(lake.link({ relationClassId: expectedTypes, objectIds: [dune.id, author.id] }))).message, "Only a type")
      // A book as its own author is odd, but Author only expects people.
      yield* writes(dune, dune)
      yield* refusal(lake.link({ relationClassId: books.id, objectIds: [dune.id, dune.id] }))
      yield* refusal(lake.link({ relationClassId: authorship.id, objectIds: ["missing", dune.id] }))
      yield* refusal(lake.link({ relationClassId: "missing", objectIds: [dune.id, dune.id] }))
    })))

  it.live("shows a type's fields from #object down, then its own, each property once", () =>
    inMemory(Effect.gen(function*() {
      const lake = yield* Lake
      const resources = yield* lake.createType({ name: "resources" })
      const books = yield* lake.createType({ name: "books", supertypeId: resources.id })
      const relationClass = (name: string) => lake.createRelationClass({ name, places: [{ name }, { name: `${name} of` }] })
      const [published] = (yield* relationClass("Published")).properties
      const [author] = (yield* relationClass("Author")).properties
      const genreClass = yield* relationClass("Genre")
      const [genre] = genreClass.properties
      const field = (propertyId: string, typeId: string) => lake.link({ relationClassId: fields, objectIds: [propertyId, typeId] })
      yield* field(published.id, resources.id)
      yield* field(author.id, books.id)
      const genreField = yield* field(genre.id, books.id)
      yield* field(published.id, books.id)
      assert.deepStrictEqual(names(yield* lake.fieldsOf(books.id)), ["Published", "Author", "Genre"])
      assert.deepStrictEqual(names(yield* lake.fieldsOf(resources.id)), ["Published"])

      // A type's fields are reordered like any values.
      yield* lake.moveRelation({ id: genreField.id, place: 0, after: null })
      assert.deepStrictEqual(names(yield* lake.fieldsOf(books.id)), ["Published", "Genre", "Author"])

      // Removing a field keeps the values, which then show as extra.
      const dune = yield* lake.createObject({ name: "Dune", typeId: books.id })
      const sciFi = yield* lake.createObject({ name: "Science fiction" })
      yield* lake.link({ relationClassId: genreClass.relationClass.id, objectIds: [sciFi.id, dune.id] })
      yield* lake.trash({ id: genreField.id })
      const values = yield* lake.valuesOf(dune.id)
      assert.deepStrictEqual(fieldNames(values), ["Published", "Author"])
      assert.deepStrictEqual(extraNames(values), ["Genre"])
      assert.deepStrictEqual(valuesIn(values, genre.id), ["Science fiction"])

      yield* refusal(lake.fieldsOf(dune.id))
    })))

  it.live("moves a value, and commits nothing when it is already there", () =>
    inMemory(Effect.gen(function*() {
      const { author, dune, herbert, lake, person, writes } = yield* library
      const a = yield* writes(herbert, dune)
      const b = yield* writes(yield* person("B"), dune)
      const c = yield* writes(yield* person("C"), dune)
      const authors = Effect.map(lake.valuesOf(dune.id), (values) => valuesIn(values, author.id))

      yield* lake.moveRelation({ id: c.id, place: 0, after: null })
      assert.deepStrictEqual(yield* authors, ["C", "Frank Herbert", "B"])
      yield* lake.moveRelation({ id: a.id, place: 0, after: b.id })
      assert.deepStrictEqual(yield* authors, ["C", "B", "Frank Herbert"])
      yield* unchanged(lake.moveRelation({ id: a.id, place: 0, after: b.id }))
      yield* unchanged(lake.moveRelation({ id: c.id, place: 0, after: null }))

      yield* refusal(lake.moveRelation({ id: a.id, place: 0, after: "missing" }))
      yield* refusal(lake.moveRelation({ id: a.id, place: 0, after: a.id }))
      yield* refusal(lake.moveRelation({ id: dune.id, place: 0, after: null }))
      yield* lake.trash({ id: b.id })
      yield* refusal(lake.moveRelation({ id: b.id, place: 0, after: null }))
      // The other side keeps its own order: Dune is still Herbert's first book.
      assert.isDefined(yield* orderKey(a.id, 1))
    })))

  // Two devices adding values offline can give two of them the same key.
  it.live("gives every value a fresh key when a move lands between two equal keys", () =>
    inMemory(Effect.gen(function*() {
      const { author, dune, herbert, lake, person, writes } = yield* library
      const a = yield* writes(herbert, dune)
      const b = yield* writes(yield* person("B"), dune)
      const c = yield* writes(yield* person("C"), dune)
      yield* commit(events.relationMoved({ id: b.id, place: 0, order: (yield* orderKey(a.id, 0))!, ...remote(1) }))
      // Equal keys sort by relation ID.
      const tied = [a, b].sort((x, y) => (x.id < y.id ? -1 : 1))
      const values = (yield* lake.valuesOf(dune.id)).extra[0]!.values
      assert.deepStrictEqual(values.map((value) => value.relationId), [...tied.map((r) => r.id), c.id])

      yield* lake.moveRelation({ id: c.id, place: 0, after: tied[0]!.id })
      const moved = (yield* lake.valuesOf(dune.id)).extra.find((entry) => entry.property.id === author.id)!.values
      assert.deepStrictEqual(moved.map((value) => value.relationId), [tied[0]!.id, c.id, tied[1]!.id])
      const keys = [yield* orderKey(a.id, 0), yield* orderKey(b.id, 0), yield* orderKey(c.id, 0)]
      assert.strictEqual(new Set(keys).size, 3)
    })))

  it.live("creates numbers and dates once, named by their value, and never renames or trashes them", () =>
    inMemory(Effect.gen(function*() {
      const { dune, lake } = yield* library
      const pages = yield* lake.number({ value: "0412.0" })
      assert.strictEqual(pages.id, "number:412")
      assert.strictEqual(pages.name, "412")
      assert.deepStrictEqual(pages.typeIds, [SystemTypeId.number])
      assert.strictEqual((yield* unchanged(lake.number({ value: "412" }))).id, pages.id)
      const day = yield* lake.date({ value: "1965-08-01" })
      assert.strictEqual(day.id, "date:1965-08-01")
      assert.strictEqual(day.name, "1965-08-01")

      yield* refusal(lake.number({ value: "1e3" }))
      yield* refusal(lake.date({ value: "1965-02-30" }))
      yield* refusal(lake.rename({ id: pages.id, name: "413" }))
      yield* refusal(lake.trash({ id: day.id }))
      yield* refusal(lake.replaceType({ id: day.id, typeId: SystemTypeId.thing }))

      const { properties: [published], relationClass: publication } = yield* lake.createRelationClass({
        name: "publication",
        places: [{ name: "Published", expectedTypeIds: [SystemTypeId.date] }, { name: "Published works" }]
      })
      yield* lake.link({ relationClassId: publication.id, objectIds: [day.id, dune.id] })
      assert.deepStrictEqual(valuesIn(yield* lake.valuesOf(dune.id), published.id), ["1965-08-01"])
      assert.include(ids(yield* lake.elementsOf(SystemTypeId.date)), day.id)
    })))

  it.live("trashes a relation class with both its properties, whichever is asked for, and restores them together", () =>
    inMemory(Effect.gen(function*() {
      const { author, authorship, books, dune, herbert, lake, person, writes, writings } = yield* library
      yield* lake.link({ relationClassId: fields, objectIds: [author.id, books.id] })
      yield* writes(herbert, dune)
      const removed = yield* writes(yield* person("B"), dune)
      yield* lake.trash({ id: removed.id })

      yield* lake.trash({ id: author.id })
      for (const id of [authorship.id, author.id, writings.id]) assert.isTrue((yield* lake.get(id)).trashed)
      assert.deepStrictEqual(yield* lake.fieldsOf(books.id), [])
      const duneValues = yield* lake.valuesOf(dune.id)
      assert.deepStrictEqual([duneValues.fields, duneValues.extra], [[], []])
      assert.isUndefined(valuesIn(yield* lake.valuesOf(herbert.id), writings.id))
      // The relations keep their own mark; only the class has one.
      yield* unchanged(lake.trash({ id: writings.id }))
      yield* refusal(writes(herbert, dune))

      // Restoring through the partner brings all three back, with the values
      // and the field. The value removed before stays removed.
      yield* lake.restore({ id: writings.id })
      for (const id of [authorship.id, author.id, writings.id]) assert.isFalse((yield* lake.get(id)).trashed)
      assert.deepStrictEqual(names(yield* lake.fieldsOf(books.id)), ["Author"])
      assert.deepStrictEqual(valuesIn(yield* lake.valuesOf(dune.id), author.id), ["Frank Herbert"])

      yield* lake.trash({ id: authorship.id })
      for (const id of [authorship.id, author.id, writings.id]) assert.isTrue((yield* lake.get(id)).trashed)
      yield* lake.restore({ id: authorship.id })
      assert.isFalse((yield* lake.get(writings.id)).trashed)
    })))

  it.live("leaves relations out of lists unless asked for #relation or under it", () =>
    inMemory(Effect.gen(function*() {
      const { author, authorship, dune, herbert, lake, writes } = yield* library
      const relation = yield* writes(herbert, dune)
      const everything = ids(yield* lake.elementsOf(SystemTypeId.object))
      assert.include(everything, dune.id)
      assert.include(everything, author.id)
      assert.include(everything, authorship.id)
      assert.notInclude(everything, relation.id)
      assert.deepStrictEqual(ids(yield* lake.elementsOf(authorship.id)), [relation.id])
      const relations = ids(yield* lake.elementsOf(SystemTypeId.relation))
      assert.include(relations, relation.id)
      assert.include(relations, systemRelations[0]!.id)
      assert.include(ids(yield* lake.elementsOf(SystemTypeId.type)), authorship.id)
      assert.include(ids(yield* lake.elementsOf(SystemTypeId.property)), author.id)
    })))

  it.live("keeps the types of relations, relation classes and properties, and their names where they have none", () =>
    inMemory(Effect.gen(function*() {
      const { author, authorship, books, dune, herbert, lake, writes } = yield* library
      const relation = yield* writes(herbert, dune)
      yield* refusal(lake.replaceType({ id: relation.id, typeId: books.id }))
      yield* refusal(lake.replaceType({ id: author.id, typeId: books.id }))
      yield* refusal(lake.replaceType({ id: authorship.id, typeId: books.id }))
      yield* refusal(lake.moveType({ id: authorship.id, supertypeId: books.id }))
      yield* refusal(lake.createObject({ name: "x", typeId: authorship.id }))
      yield* refusal(lake.createType({ name: "x", supertypeId: authorship.id }))
      yield* refusal(lake.rename({ id: relation.id, name: "x" }))
      assert.strictEqual((yield* refusal(lake.rename({ id: author.id, name: "" }))).message, "Enter a name.")
      assert.strictEqual((yield* lake.rename({ id: author.id, name: " Writer " })).name, "Writer")
      // A relation class is a type, so its name follows the type rules.
      assert.include((yield* refusal(lake.rename({ id: authorship.id, name: "#authorship" }))).message, "leading")
      yield* refusal(lake.rename({ id: authorship.id, name: "x".repeat(101) }))
      yield* refusal(lake.createRelationClass({ name: "#ratings", places: [{ name: "Rating" }, { name: "Rated" }] }))
    })))

  // Events from another device can name objects this device doesn't have yet.
  it.live("applies a relation to an object it doesn't have, and keeps working", () =>
    inMemory(Effect.gen(function*() {
      const { authorship, dune, lake, writes, herbert } = yield* library
      yield* commit(
        events.objectCreated({ id: relationId(authorship.id, "missing", dune.id), typeId: authorship.id, objects: ["missing", dune.id], order: ["a0", "a0"], ...remote(2) }),
        events.objectCreated({ id: relationId("no-class", "x", dune.id), typeId: "no-class", objects: ["x", dune.id], order: ["a0", "a0"], ...remote(3) })
      )
      assert.deepStrictEqual((yield* lake.valuesOf(dune.id)).extra, [])
      yield* writes(herbert, dune)
      assert.lengthOf((yield* lake.valuesOf(dune.id)).extra, 1)
    })))
})

describe("Lake relations on disk", () => {
  it.live("rebuilds the same tables from the history alone", () =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const path = yield* Path.Path
      const dir = yield* fs.makeTempDirectoryScoped({ prefix: "knowledge-os-lake-" })

      const written = yield* onDisk(dir)(Effect.gen(function*() {
        const { author, authorship, books, dune, herbert, lake, person, writes } = yield* library
        yield* lake.link({ relationClassId: fields, objectIds: [author.id, books.id] })
        yield* writes(herbert, dune)
        const b = yield* writes(yield* person("B"), dune)
        yield* lake.moveRelation({ id: b.id, place: 0, after: null })
        const c = yield* writes(yield* person("C"), dune)
        yield* lake.trash({ id: c.id })
        yield* lake.trash({ id: authorship.id })
        yield* lake.restore({ id: author.id })
        yield* lake.number({ value: "412" })
        yield* lake.date({ value: "1965-08-01" })
        return { dune: dune.id, rows: yield* allRows, head: yield* head, values: yield* lake.valuesOf(dune.id) }
      }))
      assert.deepStrictEqual(names(written.values.fields[0]!.values.map((value) => value.object)), ["B", "Frank Herbert"])

      // Reopening commits nothing: the built-in objects aren't created again.
      const reopened = yield* onDisk(dir)(Effect.gen(function*() {
        return { dune: written.dune, rows: yield* allRows, head: yield* head, values: yield* (yield* Lake).valuesOf(written.dune) }
      }))
      assert.deepStrictEqual(reopened, written)

      const store = path.join(dir, (yield* fs.readDirectory(dir))[0]!)
      const files = yield* fs.readDirectory(store)
      for (const file of files.filter((name) => name.startsWith("state"))) yield* fs.remove(path.join(store, file))
      assert.deepStrictEqual(yield* onDisk(dir)(allRows), written.rows)
    }).pipe(Effect.scoped, Effect.provide(Layer.merge(NodeFileSystem.layer, NodePath.layer))))
})
