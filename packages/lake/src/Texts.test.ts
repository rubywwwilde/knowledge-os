// Texts: documents whose words the Lake keeps, made as values of properties or as objects with
// `#text` or a type under it (MAR-152, MAR-171).
import { NodeFileSystem } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { Effect, FileSystem } from "effect"
import { zero } from "./Hlc.ts"
import { events } from "./Schema.ts"
import { SystemTypeId } from "./SystemObjects.ts"
import { Objects, Properties, Texts, Types, Values } from "./operations/index.ts"
import { Reads } from "./queries/index.ts"
import { commit, head, ids, inMemory, names, onDisk, refusal, unchanged } from "./testing.ts"

const systemMeta = { at: zero, channel: "system", client: null, person: null }

// A book with a property *Description*, which expects texts.
const book = Effect.gen(function*() {
  const dune = yield* Objects.create({ name: "Dune" })
  const { property } = yield* Properties.create({ id: dune.id, name: "Description", expectedTypeIds: [SystemTypeId.text] })
  return { dune, description: property }
})

const plain = (text: string) => ({ text, formatId: SystemTypeId.plaintext })

describe("Texts", () => {
  it.live("makes a text as a value, with its format, and keeps the text exactly as given", () =>
    inMemory(Effect.gen(function*() {
      const { description, dune } = yield* book
      // Spaces around it, a line break, a tab, and a letter in the form Finder writes (NFD).
      const given = "  Роман\n\tй ".normalize("NFD")
      const added = yield* Values.add({ id: dune.id, propertyId: description.id, value: plain(given) })
      assert.deepStrictEqual(added.value.typeIds, [SystemTypeId.text, SystemTypeId.plaintext])
      assert.strictEqual(added.value.name, "")
      assert.strictEqual(added.value.text, given)
      const shown = (yield* Reads.valuesOf(dune.id)).extra[0]?.values[0]?.object
      assert.strictEqual(shown?.text, given)
      // A text is a document, so it is listed under #document and #thing.
      assert.include(ids(yield* Reads.elementsOf(SystemTypeId.document)), added.value.id)
      // 4096 characters are allowed, counted as code points: an emoji is one.
      yield* Values.add({ id: dune.id, propertyId: description.id, value: plain("😀".repeat(4096)) })
    })))

  it.live("two texts with the same text are two objects, and changing one leaves the other", () =>
    inMemory(Effect.gen(function*() {
      const { description, dune } = yield* book
      const solaris = yield* Objects.create({ name: "Solaris" })
      const a = yield* Values.add({ id: dune.id, propertyId: description.id, value: plain("Роман") })
      const b = yield* Values.add({ id: solaris.id, propertyId: description.id, value: plain("Роман") })
      assert.notStrictEqual(a.value.id, b.value.id)
      const changed = yield* Texts.set({ id: a.value.id, text: "Роман о пустыне" })
      assert.strictEqual(changed.text, "Роман о пустыне")
      assert.strictEqual((yield* Reads.get(b.value.id)).text, "Роман")
      // The same text again changes nothing; the same text in another Unicode form is a change.
      yield* unchanged(Texts.set({ id: a.value.id, text: "Роман о пустыне" }))
      yield* Texts.set({ id: b.value.id, text: "й" })
      yield* Texts.set({ id: b.value.id, text: "й".normalize("NFD") })
      assert.strictEqual((yield* Reads.get(b.value.id)).text, "й".normalize("NFD"))
    })))

  it.live("a new text needs a format, and only a format will do", () =>
    inMemory(Effect.gen(function*() {
      const { description, dune } = yield* book
      for (const formatId of [SystemTypeId.text, SystemTypeId.document, SystemTypeId.thing, dune.id]) {
        const refused = yield* refusal(Values.add({ id: dune.id, propertyId: description.id, value: { text: "a", formatId } }))
        assert.include(refused.message, "isn't a format")
      }
      const missing = yield* refusal(Values.add({ id: dune.id, propertyId: description.id, value: { text: "a", formatId: "x" } }))
      assert.strictEqual(missing._tag, "ObjectNotFound")
      for (const formatId of [SystemTypeId.markdown, SystemTypeId.commonmark]) {
        const added = yield* Values.add({ id: dune.id, propertyId: description.id, value: { text: "*a*", formatId } })
        assert.deepStrictEqual(added.value.typeIds, [SystemTypeId.text, formatId])
      }
    })))

  it.live("takes an empty text, and refuses 4097 characters, NUL and a lone surrogate, never repeating the text", () =>
    inMemory(Effect.gen(function*() {
      const { description, dune } = yield* book
      const add = (text: string) => refusal(Values.add({ id: dune.id, propertyId: description.id, value: plain(text) }))
      const empty = yield* Values.add({ id: dune.id, propertyId: description.id, value: plain("") })
      assert.strictEqual(empty.value.text, "")
      const long = yield* add("я".repeat(4097))
      assert.include(long.message, "too long for a text: 4097 of 4096 characters")
      assert.notInclude(long.message, "яяя")
      assert.include((yield* add("a\u0000b")).message, "NUL")
      assert.include((yield* add("a\uD800b")).message, "lone surrogate")
      // Changing a text follows the same rules.
      const text = (yield* Values.add({ id: dune.id, propertyId: description.id, value: plain("a") })).value
      assert.include((yield* refusal(Texts.set({ id: text.id, text: "a\u0000" }))).message, "NUL")
      assert.strictEqual((yield* Texts.set({ id: text.id, text: "" })).text, "")
    })))

  it.live("replaces a value with a new text, and changes a text's format", () =>
    inMemory(Effect.gen(function*() {
      const { description, dune } = yield* book
      const old = yield* Values.add({ id: dune.id, propertyId: description.id, value: plain("Old") })
      const replaced = yield* Values.replace({ id: dune.id, relationId: old.relation.id, value: plain("New") })
      assert.notStrictEqual(replaced.value.id, old.value.id)
      assert.deepStrictEqual(
        (yield* Reads.valuesOf(dune.id)).extra[0]?.values.map((value) => value.object.text),
        ["New"]
      )
      // A text's format is a type of it, and changes as a type does.
      const notes = yield* Types.create({ name: "notes" })
      yield* Objects.addType({ id: replaced.value.id, typeId: notes.id })
      const markdown = yield* Objects.setType({ id: replaced.value.id, typeId: SystemTypeId.markdown })
      assert.deepStrictEqual(markdown.typeIds, [SystemTypeId.text, notes.id, SystemTypeId.markdown])
      assert.strictEqual(markdown.text, "New")
      yield* unchanged(Objects.setType({ id: replaced.value.id, typeId: SystemTypeId.markdown }))
      const notText = yield* refusal(Objects.setType({ id: dune.id, typeId: SystemTypeId.markdown }))
      assert.include(notText.message, "isn't a text")
      yield* refusal(Objects.setType({ id: replaced.value.id, typeId: SystemTypeId.document }))
    })))

  it.live("a text can be named, takes types people made, and stays a text in its format", () =>
    inMemory(Effect.gen(function*() {
      const { description, dune } = yield* book
      const text = (yield* Values.add({ id: dune.id, propertyId: description.id, value: plain("a") })).value
      assert.strictEqual(text.name, "")
      const named = yield* Objects.rename({ id: text.id, name: " Summary " })
      assert.strictEqual(named.name, "Summary")
      assert.strictEqual(named.text, "a")
      const notes = yield* Types.create({ name: "notes" })
      const drafts = yield* Types.create({ name: "drafts" })
      const typesOf = () => Reads.get(text.id).pipe(Effect.map((object) => object.typeIds))
      yield* Objects.addType({ id: text.id, typeId: notes.id })
      assert.deepStrictEqual(yield* typesOf(), [SystemTypeId.text, SystemTypeId.plaintext, notes.id])
      // #thing is no type of its own for a text, which is under it already.
      yield* unchanged(Objects.addType({ id: text.id, typeId: SystemTypeId.thing }))
      // Setting a type replaces its own types and keeps #text and its format.
      yield* Objects.setType({ id: text.id, typeId: drafts.id })
      assert.deepStrictEqual(yield* typesOf(), [SystemTypeId.text, SystemTypeId.plaintext, drafts.id])
      yield* Objects.removeType({ id: text.id, typeId: drafts.id })
      assert.deepStrictEqual(yield* typesOf(), [SystemTypeId.text, SystemTypeId.plaintext])
      yield* Objects.setType({ id: text.id, typeId: notes.id })
      yield* Objects.setType({ id: text.id, typeId: SystemTypeId.thing })
      assert.deepStrictEqual(yield* typesOf(), [SystemTypeId.text, SystemTypeId.plaintext])
      // A text stays a text, in a format.
      for (const typeId of [SystemTypeId.text, SystemTypeId.plaintext]) {
        assert.include((yield* refusal(Objects.removeType({ id: text.id, typeId }))).message, "stays a text")
      }
      yield* refusal(Objects.addType({ id: text.id, typeId: SystemTypeId.markdown }))
      // #text adds nothing to a text either, and set as its type leaves it with none of its own.
      yield* unchanged(Objects.addType({ id: text.id, typeId: SystemTypeId.text }))
      yield* Objects.setType({ id: text.id, typeId: notes.id })
      yield* Objects.setType({ id: text.id, typeId: SystemTypeId.text })
      assert.deepStrictEqual(yield* typesOf(), [SystemTypeId.text, SystemTypeId.plaintext])
      // An object is a text only from its creation: no other object gets #text or a format.
      assert.include((yield* refusal(Objects.addType({ id: dune.id, typeId: SystemTypeId.text }))).message, "only for texts")
      assert.include((yield* refusal(Objects.setType({ id: dune.id, typeId: SystemTypeId.text }))).message, "only for texts")
      yield* refusal(Objects.addType({ id: dune.id, typeId: SystemTypeId.markdown }))
      // A type people make can't go under #document itself or under a format, for now.
      yield* refusal(Types.create({ name: "papers", supertypeId: SystemTypeId.document }))
      yield* refusal(Types.create({ name: "gfm", supertypeId: SystemTypeId.markdown }))
      yield* refusal(Types.move({ id: notes.id, supertypeId: SystemTypeId.document }))
    })))

  it.live("makes a text as an object, with #text or a type under it, a format and empty words", () =>
    inMemory(Effect.gen(function*() {
      const notes = yield* Types.create({ name: "notes", supertypeId: SystemTypeId.text })
      const diary = yield* Types.create({ name: "diary", supertypeId: notes.id })
      const note = yield* Objects.create({ name: " Thoughts on Dune ", typeId: diary.id, formatId: SystemTypeId.markdown })
      assert.deepStrictEqual(note.typeIds, [SystemTypeId.text, SystemTypeId.markdown, diary.id])
      assert.strictEqual(note.name, "Thoughts on Dune")
      assert.strictEqual(note.text, "")
      for (const typeId of [diary.id, notes.id, SystemTypeId.text, SystemTypeId.document]) {
        assert.include(ids(yield* Reads.elementsOf(typeId)), note.id)
      }
      assert.strictEqual((yield* Texts.set({ id: note.id, text: "# The desert" })).text, "# The desert")
      const bare = yield* Objects.create({ typeId: SystemTypeId.text, formatId: SystemTypeId.plaintext })
      assert.deepStrictEqual(bare.typeIds, [SystemTypeId.text, SystemTypeId.plaintext])
      assert.strictEqual(bare.name, "")
      // A text has no default format, only a format will do, and no other object takes one.
      assert.include((yield* refusal(Objects.create({ typeId: notes.id }))).message, "needs a format")
      assert.include(
        (yield* refusal(Objects.create({ typeId: notes.id, formatId: SystemTypeId.thing }))).message,
        "isn't a format"
      )
      assert.include(
        (yield* refusal(Objects.create({ name: "Dune", formatId: SystemTypeId.plaintext }))).message,
        "Only a text has a format"
      )
      yield* refusal(Objects.create({ typeId: SystemTypeId.document, formatId: SystemTypeId.plaintext }))
    })))

  it.live("a new object made as a value of a property that expects a type under #text is a text", () =>
    inMemory(Effect.gen(function*() {
      const dune = yield* Objects.create({ name: "Dune" })
      const notes = yield* Types.create({ name: "notes", supertypeId: SystemTypeId.text })
      const { property } = yield* Properties.create({ id: dune.id, name: "Notes", expectedTypeIds: [notes.id] })
      // As Objects.create: the note needs a format, and gets its name, #notes and empty words.
      const refused = yield* refusal(Values.add({ id: dune.id, propertyId: property.id, value: { newObject: "Thoughts" } }))
      assert.include(refused.message, "needs a format")
      const { value: note } = yield* Values.add({
        id: dune.id,
        propertyId: property.id,
        value: { newObject: " Thoughts ", formatId: SystemTypeId.plaintext }
      })
      assert.deepStrictEqual(note.typeIds, [SystemTypeId.text, SystemTypeId.plaintext, notes.id])
      assert.strictEqual(note.name, "Thoughts")
      assert.strictEqual(note.text, "")
      // A property that expects any other type takes the format in case and makes no text.
      const { property: author } = yield* Properties.create({ id: dune.id, name: "Author" })
      const { value: frank } = yield* Values.add({
        id: dune.id,
        propertyId: author.id,
        value: { newObject: "Frank Herbert", formatId: SystemTypeId.plaintext }
      })
      assert.deepStrictEqual(frank.typeIds, [SystemTypeId.thing])
    })))

  it.live("a type under #text is only for texts", () =>
    inMemory(Effect.gen(function*() {
      const dune = yield* Objects.create({ name: "Dune" })
      const notes = yield* Types.create({ name: "notes", supertypeId: SystemTypeId.text })
      for (const change of [Objects.addType, Objects.setType]) {
        const refused = yield* refusal(change({ id: dune.id, typeId: notes.id }))
        assert.include(refused.message, "only for texts")
        assert.include(refused.message, "Dune")
      }
      // A type with an object that isn't a text can't go under #text, even with it in the trash.
      const books = yield* Types.create({ name: "books" })
      const novels = yield* Types.create({ name: "novels", supertypeId: books.id })
      const solaris = yield* Objects.create({ name: "Solaris", typeId: novels.id })
      yield* Objects.trash({ id: solaris.id })
      for (const supertypeId of [SystemTypeId.text, notes.id]) {
        const refused = yield* refusal(Types.move({ id: books.id, supertypeId }))
        assert.include(refused.message, "Solaris")
      }
      // Without it, the type moves, and from then on is only for texts.
      yield* Objects.restore({ id: solaris.id })
      yield* Objects.setType({ id: solaris.id, typeId: SystemTypeId.thing })
      const note = yield* Objects.create({ typeId: SystemTypeId.text, formatId: SystemTypeId.plaintext })
      yield* Objects.addType({ id: note.id, typeId: novels.id })
      yield* Types.move({ id: books.id, supertypeId: notes.id })
      yield* refusal(Objects.addType({ id: solaris.id, typeId: novels.id }))
      assert.strictEqual((yield* Reads.get(books.id)).supertypeId, notes.id)
      // A type under #text moves back out, and its texts keep it.
      yield* Types.move({ id: books.id, supertypeId: SystemTypeId.thing })
      yield* Objects.addType({ id: solaris.id, typeId: novels.id })
      assert.include((yield* Reads.get(note.id)).typeIds, novels.id)
    })))

  it.live("a text has properties as any individual object does", () =>
    inMemory(Effect.gen(function*() {
      const { description, dune } = yield* book
      const text = (yield* Values.add({ id: dune.id, propertyId: description.id, value: plain("a") })).value
      const { property: source } = yield* Properties.create({ id: text.id, name: "Source" })
      const extra = () => Reads.valuesOf(text.id).pipe(Effect.map((values) => values.extra.map((entry) => entry.property)))
      // The record places Source while it is empty, before the extra property without a record;
      // it isn't a value of the text's Fields.
      assert.deepStrictEqual(names(yield* extra()), ["Source", "Description of"])
      const wikipedia = yield* Values.add({ id: text.id, propertyId: source.id, value: { newObject: "Wikipedia" } })
      // Removing the last value keeps the property, empty, as on any individual object.
      yield* Values.remove({ id: text.id, relationId: wikipedia.relation.id })
      assert.deepStrictEqual(names(yield* extra()), ["Source", "Description of"])
      const partner = (yield* extra())[1]!
      yield* Properties.moveExtra({ id: text.id, propertyId: source.id, after: partner.id })
      assert.deepStrictEqual(names(yield* extra()), ["Description of", "Source"])
    })))

  it.live("a text in the trash keeps its text until it is restored", () =>
    inMemory(Effect.gen(function*() {
      const { description, dune } = yield* book
      const text = (yield* Values.add({ id: dune.id, propertyId: description.id, value: plain("a") })).value
      yield* Objects.trash({ id: text.id })
      assert.include((yield* refusal(Texts.set({ id: text.id, text: "b" }))).message, "in the trash")
      yield* refusal(Objects.setType({ id: text.id, typeId: SystemTypeId.markdown }))
      yield* Objects.restore({ id: text.id })
      yield* Texts.set({ id: text.id, text: "b" })
    })))
})

describe("System types", () => {
  it.live("puts #text and the formats under #document, under #thing", () =>
    inMemory(Effect.gen(function*() {
      assert.strictEqual((yield* Reads.get(SystemTypeId.document)).supertypeId, SystemTypeId.thing)
      for (const id of [SystemTypeId.text, SystemTypeId.plaintext, SystemTypeId.markdown]) {
        assert.strictEqual((yield* Reads.get(id)).supertypeId, SystemTypeId.document)
      }
      assert.strictEqual((yield* Reads.get(SystemTypeId.commonmark)).supertypeId, SystemTypeId.markdown)
    })))

  it.live("keeps #text under #document when an old creation under #object arrives later", () =>
    inMemory(Effect.gen(function*() {
      yield* commit(events.objectCreated({
        id: SystemTypeId.text,
        typeId: SystemTypeId.type,
        name: "text",
        supertypeId: SystemTypeId.object,
        ...systemMeta
      }))
      assert.strictEqual((yield* Reads.get(SystemTypeId.text)).supertypeId, SystemTypeId.document)
    })))

  it.live("commits the move of #text only once", () =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const dir = yield* fs.makeTempDirectoryScoped({ prefix: "knowledge-os-lake-" })
      const before = yield* onDisk(dir)(head)
      assert.strictEqual(yield* onDisk(dir)(head), before)
    }).pipe(Effect.scoped, Effect.provide(NodeFileSystem.layer)))
})
