import { NodeCrypto, NodeFileSystem, NodePath } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { Effect, FileSystem, Layer, Path, Schema } from "effect"
import type { Caller } from "./Caller.ts"
import { contentId } from "./File.ts"
import { Lake } from "./Lake.ts"
import { events } from "./Schema.ts"
import { Store, StoreStopped } from "./Store.ts"
import { systemObjectIds, systemTypes, SystemTypeId } from "./SystemObjects.ts"
import { key, zero } from "./Hlc.ts"
import { allRows, commit, head, inMemory, madeAt, names, onDisk, refusal, remote } from "./testing.ts"
import { Files, Folders, Objects, Properties, Types } from "./operations/index.ts"
import { Reads } from "./queries/index.ts"

// Every block commits and waits for the leader to write to disk, which runs on
// the real clock.
describe("Lake", () => {
  it.live("creates the system types on boot", () =>
    inMemory(Effect.gen(function*() {
      const rows = yield* allRows
      assert.deepStrictEqual(rows.objects.map((row) => row.id).sort(), [...systemObjectIds].sort())
      for (const type of systemTypes) {
        const row = yield* Reads.get(type.id)
        assert.deepStrictEqual(row.typeIds, [SystemTypeId.type])
        assert.strictEqual(row.supertypeId, type.supertypeId)
      }
      assert.isNull((yield* Reads.get(SystemTypeId.object)).supertypeId)
      assert.strictEqual((yield* Reads.get(SystemTypeId.thing)).supertypeId, SystemTypeId.object)
    })))

  it.live("creates an unnamed object of #thing, and top-level types under #thing", () =>
    inMemory(Effect.gen(function*() {
      const dune = yield* Objects.create({})
      assert.strictEqual(dune.name, "")
      assert.deepStrictEqual(dune.typeIds, [SystemTypeId.thing])
      const books = yield* Types.create({ name: "  books " })
      assert.strictEqual(books.name, "books")
      assert.strictEqual(books.supertypeId, SystemTypeId.thing)
      // #thing holds individual objects only. Types are elements of #type,
      // and everything is an element of #object.
      const ids = (rows: ReadonlyArray<{ readonly id: string }>) => rows.map((row) => row.id)
      assert.include(ids(yield* Reads.elementsOf(SystemTypeId.thing)), dune.id)
      assert.notInclude(ids(yield* Reads.elementsOf(SystemTypeId.thing)), books.id)
      assert.include(ids(yield* Reads.elementsOf(SystemTypeId.type)), books.id)
      const everything = ids(yield* Reads.elementsOf(SystemTypeId.object))
      assert.include(everything, dune.id)
      assert.include(everything, books.id)
      assert.include(everything, SystemTypeId.number)
    })))

  it.live("lists the elements of a type and of its subtypes, in creation order", () =>
    inMemory(Effect.gen(function*() {
      const resources = yield* Types.create({ name: "resources" })
      const books = yield* Types.create({ name: "books", supertypeId: resources.id })
      yield* Objects.create({ name: "Handbook", typeId: resources.id })
      yield* Objects.create({ name: "Dune", typeId: books.id })
      yield* Objects.create({ name: "Loose note" })
      assert.deepStrictEqual(names(yield* Reads.elementsOf(resources.id)), ["Handbook", "Dune"])
      assert.deepStrictEqual(names(yield* Reads.elementsOf(books.id)), ["Dune"])
    })))

  it.live("refuses bad type names, with the reason", () =>
    inMemory(Effect.gen(function*() {
      assert.strictEqual((yield* refusal(Types.create({ name: "#books" }))).message,
        "Leave out the leading \"#\": the name of #books is \"books\".")
      assert.strictEqual((yield* refusal(Types.create({ name: "   " }))).message, "Enter a name.")
      assert.strictEqual((yield* refusal(Types.create({ name: "x".repeat(101) }))).message,
        "A type name has at most 100 characters.")
      // Characters, not UTF-16 units: each emoji here is two units but one character.
      assert.strictEqual((yield* refusal(Types.create({ name: "📚".repeat(101) }))).message,
        "A type name has at most 100 characters.")
      const emoji = yield* Types.create({ name: "📚".repeat(100) })
      assert.strictEqual(Array.from(emoji.name).length, 100)
      const books = yield* Types.create({ name: "books" })
      assert.strictEqual((yield* refusal(Objects.rename({ id: books.id, name: "" }))).message, "Enter a name.")
    })))

  it.live("renames, trims, and commits nothing for the same name", () =>
    inMemory(Effect.gen(function*() {
      const dune = yield* Objects.create({})
      assert.strictEqual((yield* Objects.rename({ id: dune.id, name: " Dune " })).name, "Dune")
      const before = yield* head
      yield* Objects.rename({ id: dune.id, name: "Dune" })
      assert.strictEqual(yield* head, before)
      // An ordinary object's name can be empty again.
      assert.strictEqual((yield* Objects.rename({ id: dune.id, name: "" })).name, "")
    })))

  it.live("refuses to rename an object, a type or a property in the trash until it is restored", () =>
    inMemory(Effect.gen(function*() {
      const dune = yield* Objects.create({ name: "Dune" })
      const books = yield* Types.create({ name: "books" })
      const { property } = yield* Properties.create({ id: books.id, name: "Author" })
      for (const id of [dune.id, books.id, property.id]) yield* Objects.trash({ id })
      assert.strictEqual(
        (yield* refusal(Objects.rename({ id: dune.id, name: "Dune Messiah" }))).message,
        `"Dune" (${dune.id}) is in the trash, so it can't be renamed. Restore it first.`
      )
      assert.include((yield* refusal(Objects.rename({ id: books.id, name: "novels" }))).message, "#books")
      assert.include((yield* refusal(Objects.rename({ id: property.id, name: "Writer" }))).message, "in the trash")
      yield* Objects.restore({ id: dune.id })
      assert.strictEqual((yield* Objects.rename({ id: dune.id, name: "Dune Messiah" })).name, "Dune Messiah")
    })))

  it.live("refuses to rename, move or trash a system type", () =>
    inMemory(Effect.gen(function*() {
      const books = yield* Types.create({ name: "books" })
      yield* refusal(Objects.rename({ id: SystemTypeId.object, name: "everything" }))
      yield* refusal(Objects.rename({ id: SystemTypeId.thing, name: "stuff" }))
      yield* refusal(Types.move({ id: SystemTypeId.number, supertypeId: books.id }))
      yield* refusal(Types.move({ id: SystemTypeId.thing, supertypeId: books.id }))
      yield* refusal(Objects.trash({ id: SystemTypeId.type }))
      yield* refusal(Objects.trash({ id: SystemTypeId.object }))
    })))

  it.live("changes an individual object's type in any direction under #thing", () =>
    inMemory(Effect.gen(function*() {
      const resources = yield* Types.create({ name: "resources" })
      const books = yield* Types.create({ name: "books", supertypeId: resources.id })
      const people = yield* Types.create({ name: "people" })
      const dune = yield* Objects.create({ name: "Dune" })
      // Down, up, sideways and back to #thing.
      for (const typeId of [books.id, resources.id, people.id, SystemTypeId.thing, books.id]) {
        assert.deepStrictEqual((yield* Objects.setType({ id: dune.id, typeId })).typeIds, [typeId])
      }
      // The object still has one type: the change replaced it.
      // The replaced types keep their rows, marked removed.
      const rows = (yield* allRows).objectTypes.filter((row) => row.objectId === dune.id)
      assert.deepStrictEqual(rows.filter((row) => !row.removed).map((row) => row.typeId), [books.id])
      assert.sameMembers(rows.filter((row) => row.removed).map((row) => row.typeId), [resources.id, people.id, SystemTypeId.thing])
      // The same type commits nothing.
      const before = yield* head
      yield* Objects.setType({ id: dune.id, typeId: books.id })
      assert.strictEqual(yield* head, before)

      // The target must be #thing or a type under it.
      yield* refusal(Objects.setType({ id: dune.id, typeId: dune.id }))
      yield* refusal(Objects.setType({ id: dune.id, typeId: "missing" }))
      yield* refusal(Objects.setType({ id: dune.id, typeId: SystemTypeId.object }))
      yield* refusal(Objects.setType({ id: dune.id, typeId: SystemTypeId.number }))
      yield* refusal(Objects.setType({ id: dune.id, typeId: SystemTypeId.type }))
      yield* Objects.trash({ id: people.id })
      yield* refusal(Objects.setType({ id: dune.id, typeId: people.id }))
      // Only elements of #thing change type: not types, system types included.
      yield* refusal(Objects.setType({ id: resources.id, typeId: books.id }))
      yield* refusal(Objects.setType({ id: SystemTypeId.thing, typeId: books.id }))
    })))

  it.live("moves a type with its subtypes and refuses a loop", () =>
    inMemory(Effect.gen(function*() {
      const resources = yield* Types.create({ name: "resources" })
      const media = yield* Types.create({ name: "media" })
      const books = yield* Types.create({ name: "books", supertypeId: resources.id })
      const novels = yield* Types.create({ name: "novels", supertypeId: books.id })
      const dune = yield* Objects.create({ name: "Dune", typeId: novels.id })

      assert.strictEqual((yield* Types.move({ id: books.id, supertypeId: media.id })).supertypeId, media.id)
      assert.deepStrictEqual(names(yield* Reads.elementsOf(media.id)), [dune.name])
      assert.deepStrictEqual(names(yield* Reads.elementsOf(resources.id)), [])
      assert.strictEqual((yield* Types.move({ id: books.id, supertypeId: SystemTypeId.thing })).supertypeId, SystemTypeId.thing)

      assert.include((yield* refusal(Types.move({ id: books.id, supertypeId: books.id }))).message, "itself")
      assert.include((yield* refusal(Types.move({ id: books.id, supertypeId: novels.id }))).message, "#novels")
      yield* refusal(Types.move({ id: books.id, supertypeId: SystemTypeId.property }))
      yield* refusal(Types.move({ id: books.id, supertypeId: SystemTypeId.object }))
      yield* refusal(Types.move({ id: dune.id, supertypeId: media.id }))
    })))

  it.live("trashes and restores, once each, and leaves trashed objects out of lists", () =>
    inMemory(Effect.gen(function*() {
      const books = yield* Types.create({ name: "books" })
      const dune = yield* Objects.create({ name: "Dune", typeId: books.id })
      assert.isTrue((yield* Objects.trash({ id: dune.id })).trashed)
      const before = yield* head
      yield* Objects.trash({ id: dune.id })
      assert.strictEqual(yield* head, before)
      assert.deepStrictEqual(yield* Reads.elementsOf(books.id), [])
      assert.isFalse((yield* Objects.restore({ id: dune.id })).trashed)
      assert.deepStrictEqual(names(yield* Reads.elementsOf(books.id)), ["Dune"])

      // A type in the trash takes no new objects or subtypes.
      yield* Objects.trash({ id: books.id })
      yield* refusal(Objects.create({ typeId: books.id }))
      yield* refusal(Types.create({ name: "novels", supertypeId: books.id }))
    })))

  // Two devices that create the same object, such as a system type, commit
  // two ObjectCreated events with one ID. The second is a change like any
  // other: it applies where it is later, so the result doesn't depend on which
  // creation arrived first.
  it.live("treats a second creation of an object like any change, by its timestamp", () =>
    inMemory(Effect.gen(function*() {
      const books = yield* Types.create({ name: "books" })
      const dune = yield* Objects.create({ name: "Dune", typeId: books.id })
      const before = yield* allRows
      // Another device's built-in objects are the same events, so nothing changes.
      yield* commit(
        events.objectCreated({ id: SystemTypeId.thing, typeId: SystemTypeId.type, name: "thing", supertypeId: SystemTypeId.object, ...madeAt(zero) })
      )
      assert.deepStrictEqual(yield* allRows, before)
      // A later one sets the name; the object keeps its types and creation time.
      yield* commit(events.objectCreated({ id: dune.id, typeId: books.id, name: "Later", ...remote(1) }))
      const later = yield* Reads.get(dune.id)
      assert.strictEqual(later.name, "Later")
      assert.deepStrictEqual(later.typeIds, [books.id])
      assert.strictEqual(later.createdAt, dune.createdAt)
      // An earlier one keeps the name and gives the earlier creation time, so
      // the object stands where it would have, had this one arrived first.
      const older = { time: 1, counter: 0, device: "other" }
      yield* commit(events.objectCreated({ id: dune.id, typeId: books.id, name: "Older", ...madeAt(older) }))
      const earlier = yield* Reads.get(dune.id)
      assert.strictEqual(earlier.name, "Later")
      assert.strictEqual(earlier.createdAt, key(older))
    })))

  // Payloads don't carry the naming rules, so an event from a device with
  // other rules still applies instead of shutting the store down.
  it.live("applies an event whose name the operations here would refuse", () =>
    inMemory(Effect.gen(function*() {
      const long = "x".repeat(150)
      yield* commit(
        events.objectCreated({ id: "from-another-device", typeId: SystemTypeId.type, name: long, supertypeId: SystemTypeId.thing, ...remote(3) })
      )
      assert.strictEqual((yield* Reads.get("from-another-device")).name, long)
      // The store is still running.
      assert.strictEqual((yield* Objects.create({ name: "Dune" })).name, "Dune")
    })))

  // Two offline moves, each valid on its own device, can put two types under
  // each other once both are in one history.
  it.live("keeps working on a loop left by two merged moves, and lets it be repaired", () =>
    inMemory(Effect.gen(function*() {
      const a = yield* Types.create({ name: "a" })
      const b = yield* Types.create({ name: "b" })
      const note = yield* Objects.create({ name: "Note", typeId: b.id })
      yield* commit(
        events.typeSupertypeChanged({ id: a.id, supertypeId: b.id, ...remote(4) }),
        events.typeSupertypeChanged({ id: b.id, supertypeId: a.id, ...remote(5) })
      )
      assert.deepStrictEqual(names(yield* Reads.elementsOf(a.id)), [note.name])
      assert.strictEqual((yield* Types.move({ id: a.id, supertypeId: SystemTypeId.thing })).supertypeId, SystemTypeId.thing)
      assert.include(names(yield* Reads.elementsOf(SystemTypeId.thing)), "Note")
    })))
})

// The time of a change must not grow with the Lake (MAR-177). The clock read the latest of every
// timestamp column before each commit, and every operation read every object to find the types,
// so each change took longer with every file recorded.
describe("What an operation reads", () => {
  const Plan = Schema.Array(Schema.Struct({ detail: Schema.String }))

  // Runs operations on a Lake of their own over this device's store, and returns each statement
  // they read the tables with, the clock's before a commit included, with SQLite's plan for it.
  const readsOf = Effect.fnUntraced(function*<A, E>(operations: Effect.Effect<A, E, Lake | Caller>) {
    const store = yield* Store
    const asked: Array<{ readonly query: string; readonly bindValues: unknown }> = []
    const noting = new Proxy(store, {
      get: (target, property) => {
        if (property === "query") {
          return (query: object, ...rest: ReadonlyArray<unknown>) => {
            asked.push("asSql" in query && typeof query.asSql === "function" ? query.asSql() : query)
            return Reflect.apply(target.query, target, [query, ...rest])
          }
        }
        const value: unknown = Reflect.get(target, property, target)
        return typeof value === "function" ? value.bind(target) : value
      }
    })
    yield* operations.pipe(
      Effect.provide(Lake.layer("disk").pipe(Layer.provide([Layer.succeed(Store, noting), Layer.succeed(StoreStopped, { isStopped: () => false }), NodeCrypto.layer])))
    )
    return asked.map(({ bindValues, query }) => ({
      query,
      plan: store.query({ query: `EXPLAIN QUERY PLAN ${query}`, bindValues: bindValues as never, schema: Plan })
        .map((step) => step.detail)
    }))
  })

  // SQLite's plan says "SCAN <table>" for a table it reads from end to end, and "SEARCH" where it
  // goes to the rows through an index. The plan is the same whatever the tables hold, so a nearly
  // empty Lake shows what a full one would do, without recording thousands of files. A read of the
  // rows in a list (Read.ts, `listShapes`) scans `json_each`, which is the list itself.
  const scansATable = (step: string) => step.startsWith("SCAN") && !step.startsWith("SCAN json_each")
  it.live("reads no table from end to end to rename an object, or to record, change, move or lose a file", () =>
    inMemory(Effect.gen(function*() {
      const version = (digit: string) => ({ contentId: contentId(digit.repeat(64)), size: 12, modifiedAt: "2026-11-08T14:03:12Z" })
      const reads = yield* readsOf(Effect.gen(function*() {
        const dune = yield* Objects.create({ name: "Dune" })
        yield* Objects.rename({ id: dune.id, name: "Dune Messiah" })
        const folder = yield* Folders.record({ name: "Books" })
        const file = yield* Files.record({ placement: { folderId: folder.id, path: "dune.epub" }, version: version("a") })
        yield* Files.newVersion({ id: file.id, version: version("b") })
        yield* Files.newPlacement({ id: file.id, placement: { folderId: folder.id, path: "herbert/dune.epub" } })
        yield* Files.markGone({ id: file.id })
      }))
      assert.isTrue(reads.some((read) => read.query.includes("'clock'")), "the clock's read is among them")
      assert.deepStrictEqual(reads.filter((read) => read.plan.some(scansATable)), [])
    })))
})

describe("Lake on disk", () => {
  it.live("rebuilds the same tables from the history alone", () =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const path = yield* Path.Path
      const dir = yield* fs.makeTempDirectoryScoped({ prefix: "knowledge-os-lake-" })

      const written = yield* onDisk(dir)(Effect.gen(function*() {
        const resources = yield* Types.create({ name: "resources" })
        const books = yield* Types.create({ name: "books" })
        yield* Types.move({ id: books.id, supertypeId: resources.id })
        const dune = yield* Objects.create({})
        yield* Objects.rename({ id: dune.id, name: "Dune" })
        yield* Objects.setType({ id: dune.id, typeId: books.id })
        const draft = yield* Objects.create({ name: "Draft" })
        yield* Objects.trash({ id: draft.id })
        return { rows: yield* allRows, head: yield* head }
      }))

      // Reopening on the same files keeps everything, and booting again
      // commits nothing, so the system types aren't created twice.
      assert.deepStrictEqual(yield* onDisk(dir)(Effect.all({ rows: allRows, head })), written)

      // Delete the tables and keep only the history: the store replays it.
      const store = path.join(dir, (yield* fs.readDirectory(dir))[0]!)
      const files = yield* fs.readDirectory(store)
      const state = files.filter((file) => file.startsWith("state"))
      assert.isNotEmpty(state)
      assert.isTrue(files.some((file) => file.startsWith("eventlog")))
      for (const file of state) yield* fs.remove(path.join(store, file))
      assert.deepStrictEqual(yield* onDisk(dir)(allRows), written.rows)
    }).pipe(Effect.scoped, Effect.provide(Layer.merge(NodeFileSystem.layer, NodePath.layer))))
})
