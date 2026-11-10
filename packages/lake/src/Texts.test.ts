// Texts: documents whose text the Lake keeps, made as values of properties (MAR-152).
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

  it.live("refuses an empty text, a text of 4097 characters, NUL and a lone surrogate, never repeating the text", () =>
    inMemory(Effect.gen(function*() {
      const { description, dune } = yield* book
      const add = (text: string) => refusal(Values.add({ id: dune.id, propertyId: description.id, value: plain(text) }))
      assert.include((yield* add("")).message, "can't be empty")
      const long = yield* add("я".repeat(4097))
      assert.include(long.message, "too long for a text: 4097 of 4096 characters")
      assert.notInclude(long.message, "яяя")
      assert.include((yield* add("a\u0000b")).message, "NUL")
      assert.include((yield* add("a\uD800b")).message, "lone surrogate")
      // Changing a text follows the same rules.
      const text = (yield* Values.add({ id: dune.id, propertyId: description.id, value: plain("a") })).value
      assert.include((yield* refusal(Texts.set({ id: text.id, text: "" }))).message, "can't be empty")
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
      const markdown = yield* Texts.setFormat({ id: replaced.value.id, formatId: SystemTypeId.markdown })
      assert.deepStrictEqual(markdown.typeIds, [SystemTypeId.text, SystemTypeId.markdown])
      assert.strictEqual(markdown.text, "New")
      yield* unchanged(Texts.setFormat({ id: replaced.value.id, formatId: SystemTypeId.markdown }))
      const notFormat = yield* refusal(Texts.setFormat({ id: replaced.value.id, formatId: SystemTypeId.thing }))
      assert.include(notFormat.message, "isn't a format")
      const notText = yield* refusal(Texts.setFormat({ id: dune.id, formatId: SystemTypeId.markdown }))
      assert.include(notText.message, "isn't a text")
    })))

  it.live("a text has no name, and its types change only through its format", () =>
    inMemory(Effect.gen(function*() {
      const { description, dune } = yield* book
      const text = (yield* Values.add({ id: dune.id, propertyId: description.id, value: plain("a") })).value
      assert.include((yield* refusal(Objects.rename({ id: text.id, name: "b" }))).message, "no name")
      const books = yield* Types.create({ name: "books" })
      for (const change of [Objects.addType, Objects.setType, Objects.removeType]) {
        assert.include((yield* refusal(change({ id: text.id, typeId: books.id }))).message, "is a text")
      }
      // Nobody makes a text as an ordinary object, or gives #text or a format to one.
      yield* refusal(Objects.create({ name: "x", typeId: SystemTypeId.text }))
      yield* refusal(Objects.addType({ id: dune.id, typeId: SystemTypeId.text }))
      yield* refusal(Objects.addType({ id: dune.id, typeId: SystemTypeId.markdown }))
      // A type people make can't go under #document or a type under it, for now.
      yield* refusal(Types.create({ name: "notes", supertypeId: SystemTypeId.document }))
      yield* refusal(Types.move({ id: books.id, supertypeId: SystemTypeId.text }))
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
      yield* refusal(Texts.setFormat({ id: text.id, formatId: SystemTypeId.markdown }))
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
