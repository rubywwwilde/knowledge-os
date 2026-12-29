// The queries the web app subscribes to: what they show and leave out, and that they agree with
// the general reads they stand in for.
import { assert, describe, it } from "@effect/vitest"
import { Effect } from "effect"
import { LakeStore } from "./LakeStore.ts"
import { Files, Folders, Objects, Properties, Types, Values } from "./operations/index.ts"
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

  // A table sorting by a property reads its values on all its rows with this one query, so it must
  // give each object what `valuesOf` gives it in that field.
  it.live("valuesOfPropertyOnAll gives each object's values of a property, in order, as valuesOf does", () =>
    inMemory(Effect.gen(function*() {
      const books = yield* Types.create({ name: "books" })
      const people = yield* Types.create({ name: "people" })
      const dune = yield* Objects.create({ name: "Dune", typeId: books.id })
      const emma = yield* Objects.create({ name: "Emma", typeId: books.id })
      const frank = yield* Objects.create({ name: "Frank Herbert", typeId: people.id })
      const brian = yield* Objects.create({ name: "Brian Herbert", typeId: people.id })
      const { property: author } = yield* Properties.create({ id: books.id, name: "Author", expectedTypeIds: [people.id] })
      yield* Values.add({ id: dune.id, propertyId: author.id, value: { objectId: brian.id } })
      yield* Values.add({ id: dune.id, propertyId: author.id, value: { objectId: frank.id }, after: null })
      yield* Values.add({ id: emma.id, propertyId: author.id, value: { objectId: frank.id } })
      const partner = (yield* run(Queries.properties)).find((property) => property.name === "Author of")
      assert.isDefined(partner)
      // What valuesOf shows in the field, for every object that has values in it.
      const shown = (propertyId: string) =>
        Effect.gen(function*() {
          const all = new Map<string, ReadonlyArray<string>>()
          for (const object of [dune, emma, frank, brian]) {
            const values = yield* run(Queries.valuesOf, object.id)
            const field = [...(values?.fields ?? []), ...(values?.extra ?? [])].find((each) => each.property.id === propertyId)
            if (field !== undefined && field.values.length > 0) all.set(object.id, field.values.map((value) => value.object.id))
          }
          return all
        })
      const listed = (propertyId: string) =>
        Effect.map(
          run(Queries.valuesOfPropertyOnAll, propertyId),
          (entries) => new Map(entries.map((entry) => [entry.id, entry.values.map((value) => value.object.id)]))
        )
      assert.deepStrictEqual(yield* listed(author.id), new Map([[dune.id, [frank.id, brian.id]], [emma.id, [frank.id]]]))
      assert.deepStrictEqual(yield* listed(author.id), yield* shown(author.id))
      // From the other end, the partner lists the books.
      assert.deepStrictEqual(yield* listed(partner.id), yield* shown(partner.id))
      assert.deepStrictEqual((yield* listed(partner.id)).get(frank.id)?.length, 2)
      // A value removed is gone from both.
      const relationId = (yield* run(Queries.valuesOf, emma.id))?.fields
        .find((each) => each.property.id === author.id)?.values[0]?.relationId
      assert.isDefined(relationId)
      yield* Values.remove({ id: emma.id, relationId })
      assert.deepStrictEqual(yield* listed(author.id), yield* shown(author.id))
      assert.isFalse((yield* listed(author.id)).has(emma.id))
      // A value in the trash stays a value, marked so, in both.
      yield* Objects.trash({ id: brian.id })
      assert.deepStrictEqual(yield* listed(author.id), yield* shown(author.id))
      assert.deepStrictEqual((yield* listed(author.id)).get(dune.id), [frank.id, brian.id])
      assert.isTrue(
        (yield* run(Queries.valuesOfPropertyOnAll, author.id)).find((entry) => entry.id === dune.id)?.values[1]?.object.trashed
      )
      // With the relation class in the trash, no value of it shows, in either.
      const relationId0 = (yield* run(Queries.valuesOf, dune.id))?.fields
        .find((each) => each.property.id === author.id)?.values[0]?.relationId
      assert.isDefined(relationId0)
      const relationClassId = (yield* run(Queries.object, relationId0))?.typeIds[0]
      assert.isDefined(relationClassId)
      yield* Objects.trash({ id: relationClassId })
      assert.deepStrictEqual(yield* listed(author.id), new Map())
      assert.deepStrictEqual(yield* listed(author.id), yield* shown(author.id))
      assert.deepStrictEqual(yield* run(Queries.valuesOfPropertyOnAll, "nothing"), [])
    })))

  it.live("allFiles gives every file's facts, as file gives each", () =>
    inMemory(Effect.gen(function*() {
      const folder = yield* Folders.record({ name: "Archive" })
      const version = { contentId: `sha256:${"a".repeat(64)}`, size: 12, modifiedAt: "2026-11-08T14:03:12Z" }
      const placed = yield* Files.record({ placement: { folderId: folder.id, path: "notes/a.md" }, version })
      const uploaded = yield* Files.record({ name: "scan.pdf", version })
      const all = yield* run(Queries.allFiles)
      const each = [yield* run(Queries.file, placed.id), yield* run(Queries.file, uploaded.id)]
      const byId = (a: { readonly id: string }, b: { readonly id: string }) => a.id < b.id ? -1 : 1
      const found = each.filter((facts) => facts !== undefined)
      assert.strictEqual(found.length, 2)
      assert.deepStrictEqual([...all].sort(byId), found.sort(byId))
    })))

  // Files with one content stay files of their own, and each can name the others (docs/model.md, "File").
  const content = (digit: string) => `sha256:${digit.repeat(64)}`
  const version = (digit: string, size = 12): Files.VersionInput => ({ contentId: content(digit), size, modifiedAt: "2026-11-08T14:03:12Z" })

  it.live("the files with one content are found across an upload and two folders, and follow a change, a return, a move and the trash", () =>
    inMemory(Effect.gen(function*() {
      const archive = yield* Folders.record({ name: "Archive" })
      const notes = yield* Folders.record({ name: "Notes" })
      const uploaded = yield* Files.record({ name: "contract.pdf", version: version("a") })
      const archived = yield* Files.record({ placement: { folderId: archive.id, path: "copy.pdf" }, version: version("a") })
      const noted = yield* Files.record({ placement: { folderId: notes.id, path: "copy.pdf" }, version: version("a") })
      yield* Files.record({ placement: { folderId: notes.id, path: "alone.md" }, version: version("c") })
      const inOrder = (...states: ReadonlyArray<readonly [string, Queries.ContentHolder["state"]]>) => states.map(([id, state]) => ({ id, state }))
      const here = [uploaded.id, archived.id, noted.id].sort()
      assert.deepStrictEqual(yield* run(Queries.filesWithContent, content("a")), inOrder(...here.map((id) => [id, "here"] as const)))
      assert.deepStrictEqual(yield* run(Queries.repeatedContents), { [content("a")]: { here: 3, gone: 0, inTrash: 0 } })
      // A content one file has, and one no file has.
      assert.deepStrictEqual(yield* run(Queries.filesWithContent, content("c")), inOrder([(yield* run(Queries.filesIn, notes.id))
        .find((file) => file.path === "alone.md")!.id, "here"]))
      assert.deepStrictEqual(yield* run(Queries.filesWithContent, content("d")), [])

      // Changed: the mark goes from both sides. Changed back: it comes back.
      yield* Objects.trash({ id: noted.id })
      yield* Files.newVersion({ id: archived.id, version: version("b") })
      assert.deepStrictEqual(yield* run(Queries.filesWithContent, content("a")), inOrder([uploaded.id, "here"], [noted.id, "inTrash"]))
      yield* Objects.trash({ id: uploaded.id })
      assert.deepStrictEqual(yield* run(Queries.repeatedContents), { [content("a")]: { here: 0, gone: 0, inTrash: 2 } })
      yield* Objects.restore({ id: uploaded.id })
      yield* Objects.restore({ id: noted.id })
      yield* Files.newVersion({ id: archived.id, version: version("a") })
      assert.deepStrictEqual(yield* run(Queries.repeatedContents), { [content("a")]: { here: 3, gone: 0, inTrash: 0 } })

      // Here first, then gone, then in the trash, whatever the IDs are: a file made first has the smallest.
      yield* Files.markGone({ id: archived.id })
      yield* Objects.trash({ id: uploaded.id })
      assert.deepStrictEqual(yield* run(Queries.filesWithContent, content("a")), inOrder([noted.id, "here"], [archived.id, "gone"], [uploaded.id, "inTrash"]))
      assert.deepStrictEqual(yield* run(Queries.repeatedContents), { [content("a")]: { here: 1, gone: 1, inTrash: 1 } })
      // Gone and in the trash is in the trash.
      yield* Objects.trash({ id: archived.id })
      assert.deepStrictEqual(yield* run(Queries.repeatedContents), { [content("a")]: { here: 1, gone: 0, inTrash: 2 } })
    })))

  it.live("empty files are no copies of each other, and 300 copies are one content", () =>
    inMemory(Effect.gen(function*() {
      const folder = yield* Folders.record({ name: "Archive" })
      yield* Files.record({ placement: { folderId: folder.id, path: "a.md" }, version: version("e", 0) })
      yield* Files.record({ placement: { folderId: folder.id, path: "b.md" }, version: version("e", 0) })
      assert.deepStrictEqual(yield* run(Queries.filesWithContent, content("e")), [])
      assert.deepStrictEqual(yield* run(Queries.repeatedContents), {})
      for (let i = 0; i < 300; i++) {
        yield* Files.record({ placement: { folderId: folder.id, path: `copies/${i}.md` }, version: version("a") })
      }
      assert.deepStrictEqual(yield* run(Queries.repeatedContents), { [content("a")]: { here: 300, gone: 0, inTrash: 0 } })
      const holders = yield* run(Queries.filesWithContent, content("a"))
      assert.strictEqual(holders.length, 300)
      assert.deepStrictEqual(holders.map((holder) => holder.id), holders.map((holder) => holder.id).sort())
    })))

  it.live("firstOwnObjects gives nothing in a new Lake, and at most three objects, the trash included", () =>
    inMemory(Effect.gen(function*() {
      // Everything a device creates by itself, the built-in links included, isn't the person's.
      assert.deepStrictEqual(yield* run(Queries.firstOwnObjects), [])
      const type = yield* Types.create({ name: "a type" })
      const first = yield* Objects.create({ name: "first", typeId: type.id })
      yield* Objects.trash({ id: first.id })
      const found = yield* run(Queries.firstOwnObjects)
      assert.deepStrictEqual(found.map((object) => [object.id, object.name, object.trashed]), [[type.id, "a type", false], [first.id, "first", true]])
      assert.deepStrictEqual(found[1]?.typeIds, [type.id])
      yield* Folders.record({ name: "Archive" })
      yield* Objects.create({ name: "fourth" })
      assert.deepStrictEqual((yield* run(Queries.firstOwnObjects)).map((object) => object.name), ["a type", "first", "Archive"])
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
