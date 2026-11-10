// The screen commands, run as the command bus runs them (`inScreen`, src/screen/Screen.ts) on an
// in-memory Lake with the web app's schema: each makes at most one Lake commit and at most one
// write to the tab's document, keeps refusals with the editor that asked, and writes nothing when
// it finds nothing to change.
import { assert, describe, it } from "@effect/vitest"
import * as LakeStore from "@knowledge-os/lake/LakeStore"
import { Objects, Properties, Types } from "@knowledge-os/lake/operations"
import * as Queries from "@knowledge-os/lake/queries"
import { SystemTypeId } from "@knowledge-os/lake/SystemObjects"
import { asInBrowser, countingCommits } from "@knowledge-os/lake/testing"
import { Effect } from "effect"
import { schema } from "../lake/schema.ts"
import { keys } from "../screen/keys.ts"
import { expandedQuery, inScreen, tabQuery } from "../screen/Screen.ts"
import { type Command, handle, Library, Properties as PropertyCommands, ScreenCommands, Text, Values } from "./index.ts"

const run = (command: Command) => inScreen(handle(command))

const tab = LakeStore.LakeStore.use((store) => Effect.sync(() => store.read(tabQuery(store.sessionId))))

// Runs `effect` and returns how many times it wrote the tab's document and how many Lake commits
// it made. A live query on the tab's document runs again after each write to it.
const counting = <A, E, R>(effect: Effect.Effect<A, E, R>) =>
  Effect.gen(function*() {
    const store = yield* LakeStore.LakeStore
    let writes = -1
    const stop = store.subscribe(tabQuery(store.sessionId), () => writes++)
    const { commits, result } = yield* countingCommits(effect).pipe(Effect.ensuring(Effect.sync(stop)))
    return { result, commits, writes }
  })

const inBrowser = <A, E, R>(effect: Effect.Effect<A, E, R>) => Effect.provide(effect, asInBrowser(schema))

describe("property:create", () => {
  it.live("makes the property in one commit and one screen write: the row closes, its type picker opens with focus", () =>
    inBrowser(Effect.gen(function*() {
      const books = yield* Types.create({ name: "books" })
      const row = keys.newProperty(books.id)
      yield* run(new ScreenCommands.OpenPicker({ key: row, returnTo: keys.addProperty(books.id) }))
      const { commits, writes } = yield* counting(
        run(new PropertyCommands.Create({ editor: { key: row, text: "Author" }, targetId: books.id, name: "Author", place: "card" }))
      )
      assert.strictEqual(commits, 1)
      assert.strictEqual(writes, 1)
      // The property and its partner "Author of" are made in one commit.
      const made = yield* LakeStore.LakeStore.use((store) => Effect.sync(() => store.run(Queries.properties)))
      const author = made.find((property) => property.name === "Author")
      assert.isDefined(author)
      const picker = keys.typePicker("card", books.id, author!.id)
      const state = yield* tab
      assert.deepStrictEqual(Object.keys(state.pickers), [picker])
      assert.strictEqual(state.pickers[picker]?.returnTo, keys.typeButton("card", books.id, author!.id))
      assert.strictEqual(state.focus, picker)
    })))

  it.live("refused, keeps the row open with the text and the reason, and changes nothing in the Lake", () =>
    inBrowser(Effect.gen(function*() {
      const books = yield* Types.create({ name: "books" })
      const row = keys.newProperty(books.id)
      yield* run(new ScreenCommands.OpenPicker({ key: row, returnTo: null }))
      const tooLong = "x".repeat(101)
      const { commits } = yield* counting(
        run(new PropertyCommands.Create({ editor: { key: row, text: tooLong }, targetId: books.id, name: tooLong, place: "card" }))
      )
      assert.strictEqual(commits, 0)
      const state = yield* tab
      assert.isDefined(state.pickers[row])
      assert.strictEqual(state.refusals[row]?.text, tooLong)
      assert.include(state.refusals[row]?.message, "100")
    })))
})

describe("value:add", () => {
  it.live("a refused number keeps the picker open with what was typed", () =>
    inBrowser(Effect.gen(function*() {
      const books = yield* Types.create({ name: "books" })
      const made = yield* Properties.create({ id: books.id, name: "Pages", expectedTypeIds: [SystemTypeId.number] })
      const picker = keys.values("cell", books.id, made.property.id)
      yield* run(new ScreenCommands.OpenPicker({ key: picker, returnTo: keys.addValue("cell", books.id, made.property.id) }))
      const { commits } = yield* counting(run(
        new Values.Add({
          editor: { key: picker, text: "many " },
          place: "cell",
          objectId: books.id,
          propertyId: made.property.id,
          value: { number: "many" }
        })
      ))
      assert.strictEqual(commits, 0)
      const state = yield* tab
      assert.isDefined(state.pickers[picker])
      assert.strictEqual(state.refusals[picker]?.text, "many ")
      assert.include(state.refusals[picker]?.message, "isn't a number")
    })))

  it.live("a value taken opens the next picker under it, with focus, in one commit and one screen write", () =>
    inBrowser(Effect.gen(function*() {
      const books = yield* Types.create({ name: "books" })
      const made = yield* Properties.create({ id: books.id, name: "Pages", expectedTypeIds: [SystemTypeId.number] })
      const picker = keys.values("cell", books.id, made.property.id)
      yield* run(new ScreenCommands.OpenPicker({ key: picker, returnTo: keys.addValue("cell", books.id, made.property.id) }))
      const { commits, result, writes } = yield* counting(Effect.andThen(
        run(new Values.Add({
          editor: { key: picker, text: "412" },
          place: "cell",
          objectId: books.id,
          propertyId: made.property.id,
          value: { number: "412" }
        })),
        LakeStore.LakeStore.use((store) => Effect.sync(() => store.run(Queries.valuesOf, books.id)))
      ))
      assert.strictEqual(commits, 1)
      assert.strictEqual(writes, 1)
      const relationId = result?.extra[0]?.values[0]?.relationId ?? ""
      const next = keys.values("cell", books.id, made.property.id, { after: relationId })
      const state = yield* tab
      assert.isUndefined(state.pickers[picker])
      assert.deepStrictEqual(state.pickers[next], { returnTo: keys.addValue("cell", books.id, made.property.id, relationId) })
      assert.strictEqual(state.focus, next)
    })))

  it.live("a text typed in becomes a text value, and editing it in place changes the same text", () =>
    inBrowser(Effect.gen(function*() {
      const dune = yield* Objects.create({ name: "Dune" })
      const made = yield* Properties.create({ id: dune.id, name: "Description", expectedTypeIds: [SystemTypeId.text] })
      const picker = keys.values("sheet", dune.id, made.property.id)
      yield* run(new ScreenCommands.OpenPicker({ key: picker, returnTo: null }))
      yield* run(new Values.Add({
        editor: { key: picker, text: "A novel" },
        place: "sheet",
        objectId: dune.id,
        propertyId: made.property.id,
        value: { text: "A novel", formatId: SystemTypeId.plaintext }
      }))
      const valuesOf = LakeStore.LakeStore.use((store) => Effect.sync(() => store.run(Queries.valuesOf, dune.id)))
      const added = (yield* valuesOf)?.extra[0]?.values[0]
      assert.deepStrictEqual(added?.object.typeIds, [SystemTypeId.text, SystemTypeId.plaintext])
      const key = keys.valueName("sheet", dune.id, added!.relationId)
      const { commits } = yield* counting(run(new Text.Save({
        key,
        target: { setText: added!.object.id },
        text: " A novel about the desert ",
        saved: "A novel",
        keep: true
      })))
      assert.strictEqual(commits, 1)
      const edited = (yield* valuesOf)?.extra[0]?.values[0]
      assert.strictEqual(edited?.relationId, added!.relationId)
      // Kept exactly as typed, spaces included.
      assert.strictEqual(edited?.object.text, " A novel about the desert ")
    })))
})

describe("text:save", () => {
  it.live("a new type's row: blank goes away; named, creates the type and hands focus back to its line", () =>
    inBrowser(Effect.gen(function*() {
      yield* run(new Library.NewType({ parentId: null }))
      const [blank] = (yield* tab).newTypes
      assert.strictEqual((yield* tab).focus, keys.newType(blank!.id))
      const target = (rowId: string) => ({ newType: { rowId, parentId: null } })
      yield* run(new Text.Save({ key: keys.newType(blank!.id), target: target(blank!.id), text: null, saved: "", keep: false }))
      assert.deepStrictEqual((yield* tab).newTypes, [])
      assert.isNull((yield* tab).focus)

      yield* run(new Library.NewType({ parentId: null }))
      const [row] = (yield* tab).newTypes
      const { commits } = yield* counting(
        run(new Text.Save({ key: keys.newType(row!.id), target: target(row!.id), text: "books", saved: "", keep: true }))
      )
      assert.strictEqual(commits, 1)
      const state = yield* tab
      assert.deepStrictEqual(state.newTypes, [])
      assert.strictEqual(state.focus, keys.newTypeLine(null))
      const types = yield* LakeStore.LakeStore.use((store) => Effect.sync(() => store.run(Queries.thingTypes)))
      assert.deepStrictEqual(types.map((type) => type.name), ["books"])
    })))

  it.live("a refused rename is kept, saved again when the field is left untouched, and dropped by Escape", () =>
    inBrowser(Effect.gen(function*() {
      const books = yield* Types.create({ name: "books" })
      const key = keys.name("library", books.id)
      const target = { rename: books.id }
      const tooLong = "x".repeat(101)
      yield* run(new Text.Save({ key, target, text: tooLong, saved: "books", keep: true }))
      assert.strictEqual((yield* tab).refusals[key]?.text, tooLong)
      // Leaving with nothing new typed tries the refused text again: still refused, nothing written.
      const again = yield* counting(run(new Text.Save({ key, target, text: null, saved: "books", keep: false })))
      assert.strictEqual(again.commits, 0)
      assert.strictEqual(again.writes, 0)
      assert.strictEqual((yield* tab).refusals[key]?.text, tooLong)
      yield* run(new Text.Cancel({ key, target }))
      assert.isUndefined((yield* tab).refusals[key])
    })))
})

describe("commands with nothing to change", () => {
  it.live("write nothing", () =>
    inBrowser(Effect.gen(function*() {
      const books = yield* Types.create({ name: "books" })
      const { commits, writes } = yield* counting(Effect.all([
        run(new ScreenCommands.ClosePicker({ key: keys.newProperty(books.id), refocus: true })),
        run(new ScreenCommands.ReleaseFocus({ key: keys.addProperty(books.id) })),
        run(new ScreenCommands.Unmounted({ key: keys.name("library", books.id) })),
        run(new Text.Save({ key: keys.name("library", books.id), target: { rename: books.id }, text: null, saved: "books", keep: false })),
        run(new Text.Save({ key: keys.name("library", books.id), target: { rename: books.id }, text: "books", saved: "books", keep: true }))
      ]))
      assert.strictEqual(commits, 0)
      assert.strictEqual(writes, 0)
    })))
})

describe("screen:unmounted", () => {
  it.live("ends what the tab held under the key: the picker, its refusal and focus", () =>
    inBrowser(Effect.gen(function*() {
      const books = yield* Types.create({ name: "books" })
      const row = keys.newProperty(books.id)
      yield* run(new ScreenCommands.OpenPicker({ key: row, returnTo: null }))
      yield* run(new PropertyCommands.Create({ editor: { key: row, text: "" }, targetId: books.id, name: "", place: "card" }))
      assert.isDefined((yield* tab).refusals[row])
      yield* run(new ScreenCommands.Unmounted({ key: row }))
      const state = yield* tab
      assert.deepStrictEqual(state.pickers, {})
      assert.deepStrictEqual(state.refusals, {})
      assert.isNull(state.focus)
    })))
})

describe("library:toggle", () => {
  it.live("keeps each type's choice apart, for the whole browser", () =>
    inBrowser(Effect.gen(function*() {
      yield* run(new Library.Toggle({ typeId: "a", expanded: true }))
      yield* run(new Library.Toggle({ typeId: "b", expanded: false }))
      yield* run(new Library.Toggle({ typeId: "a", expanded: false }))
      const rows = yield* LakeStore.LakeStore.use((store) => Effect.sync(() => store.read(expandedQuery)))
      assert.deepStrictEqual(
        Object.fromEntries(rows.map((row) => [row.id, row.value.expanded])),
        { a: false, b: false }
      )
    })))
})
