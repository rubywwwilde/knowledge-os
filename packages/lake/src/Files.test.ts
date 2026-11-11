// Files: documents whose bytes are kept outside the Lake, each with its current version and
// where it is in the watched folder (MAR-152, MAR-153).
import { assert, describe, it } from "@effect/vitest"
import { Effect } from "effect"
import { contentId } from "./File.ts"
import { events } from "./Schema.ts"
import { SystemTypeId } from "./SystemObjects.ts"
import { Files, Objects, Texts, Types } from "./operations/index.ts"
import * as Queries from "./queries/index.ts"
import { Reads } from "./queries/index.ts"
import { LakeStore } from "./LakeStore.ts"
import { allRows, commit, ids, inMemory, refusal, remote, unchanged } from "./testing.ts"

// A version whose content is named by one hex digit repeated, so tests can tell contents apart.
const version = (digit: string, more: Partial<Files.VersionInput> = {}): Files.VersionInput => ({
  contentId: contentId(digit.repeat(64)),
  size: 12,
  mediaType: "application/epub+zip",
  modifiedAt: "2026-11-08T14:03:12Z",
  ...more
})

const fileOf = (id: string) => LakeStore.use((store) => Effect.sync(() => store.run(Queries.file, id)))

// The name as Finder writes it: decomposed (NFD).
const dune = "Дюна.epub".normalize("NFD")

describe("Files", () => {
  it.live("records a file with its path, exactly as given, and its first version", () =>
    inMemory(Effect.gen(function*() {
      const path = `books/${dune}`
      const file = yield* Files.record({ path, version: version("a") })
      assert.deepStrictEqual(file.typeIds, [SystemTypeId.file])
      // The name is the last name in the path, and the path keeps its Unicode form.
      assert.strictEqual(file.name, dune)
      assert.deepStrictEqual(yield* fileOf(file.id), { id: file.id, version: version("a"), path, gone: false })
      // A file is a document, so it is listed under #document and #thing.
      assert.include(ids(yield* Reads.elementsOf(SystemTypeId.document)), file.id)
      assert.include(ids(yield* Reads.elementsOf(SystemTypeId.thing)), file.id)
      // The same path and content again is the same file, and commits nothing.
      const again = yield* unchanged(Files.record({ path, version: version("a", { modifiedAt: "2026-11-09T00:00:00Z" }) }))
      assert.strictEqual(again.id, file.id)
      // Other content at the same path is that file's new version, not another file.
      const refused = yield* refusal(Files.record({ path, version: version("b") }))
      assert.include(refused.message, "Give it a new version instead")
    })))

  it.live("an uploaded file has no path, and two uploads of the same bytes are two files", () =>
    inMemory(Effect.gen(function*() {
      const a = yield* Files.record({ name: " scan.pdf ", version: version("a") })
      const b = yield* Files.record({ name: "scan.pdf", version: version("a") })
      assert.notStrictEqual(a.id, b.id)
      assert.strictEqual(a.name, "scan.pdf")
      assert.strictEqual((yield* fileOf(a.id))?.path, null)
      // It was never in the folder, so it can't be gone from it.
      assert.include((yield* refusal(Files.markGone({ id: a.id }))).message, "never in the folder")
    })))

  it.live("a new version keeps the same object, and the version it has commits nothing", () =>
    inMemory(Effect.gen(function*() {
      const file = yield* Files.record({ path: "notes.md", version: version("a") })
      const edited = version("b", { size: 40, modifiedAt: "2026-11-09T10:00:00Z" })
      const same = yield* Files.newVersion({ id: file.id, version: edited })
      assert.strictEqual(same.id, file.id)
      assert.deepStrictEqual((yield* fileOf(file.id))?.version, edited)
      yield* unchanged(Files.newVersion({ id: file.id, version: edited }))
      // The same bytes with another modification time: the Lake shows what the folder shows.
      const touched = { ...edited, modifiedAt: "2026-11-10T10:00:00Z" }
      yield* Files.newVersion({ id: file.id, version: touched })
      assert.deepStrictEqual((yield* fileOf(file.id))?.version, touched)
      assert.strictEqual((yield* fileOf(file.id))?.path, "notes.md")
    })))

  it.live("a move keeps the same object, and its name follows the path unless a person renamed it", () =>
    inMemory(Effect.gen(function*() {
      const file = yield* Files.record({ path: "notes.md", version: version("a") })
      const moved = yield* Files.place({ id: file.id, path: "archive/notes.md" })
      assert.strictEqual(moved.id, file.id)
      assert.strictEqual(moved.name, "notes.md")
      assert.strictEqual((yield* fileOf(file.id))?.path, "archive/notes.md")
      // The same path again commits nothing.
      yield* unchanged(Files.place({ id: file.id, path: "archive/notes.md" }))
      // Renamed in the folder: the object's name follows.
      assert.strictEqual((yield* Files.place({ id: file.id, path: "archive/ideas.md" })).name, "ideas.md")
      // Renamed in the app: the next move leaves that name.
      yield* Objects.rename({ id: file.id, name: "My ideas" })
      assert.strictEqual((yield* Files.place({ id: file.id, path: "ideas.md" })).name, "My ideas")
      // Two files are never at one path.
      const other = yield* Files.record({ path: "other.md", version: version("b") })
      assert.include((yield* refusal(Files.place({ id: other.id, path: "ideas.md" }))).message, "already has another file")
    })))

  it.live("a file gone from the folder keeps its object, its last path and its version, and can come back", () =>
    inMemory(Effect.gen(function*() {
      const file = yield* Files.record({ path: "notes.md", version: version("a") })
      yield* Files.markGone({ id: file.id })
      assert.deepStrictEqual(yield* fileOf(file.id), { id: file.id, version: version("a"), path: "notes.md", gone: true })
      assert.strictEqual((yield* Reads.get(file.id)).trashed, false)
      yield* unchanged(Files.markGone({ id: file.id }))
      // Nothing is there to change.
      assert.include((yield* refusal(Files.newVersion({ id: file.id, version: version("b") }))).message, "gone")
      // Its path is free for another file.
      const next = yield* Files.record({ path: "notes.md", version: version("c") })
      assert.notStrictEqual(next.id, file.id)
      // It comes back at another path.
      yield* Files.place({ id: file.id, path: "old/notes.md" })
      assert.deepStrictEqual(yield* fileOf(file.id), {
        id: file.id,
        version: version("a"),
        path: "old/notes.md",
        gone: false
      })
    })))

  it.live("a file in the trash is still followed", () =>
    inMemory(Effect.gen(function*() {
      const file = yield* Files.record({ path: "notes.md", version: version("a") })
      yield* Objects.trash({ id: file.id })
      yield* Files.newVersion({ id: file.id, version: version("b") })
      yield* Files.place({ id: file.id, path: "archive/notes.md" })
      // Recording its path and content again finds it rather than making a second file.
      const again = yield* unchanged(Files.record({ path: "archive/notes.md", version: version("b") }))
      assert.strictEqual(again.id, file.id)
      const all = yield* LakeStore.use((store) => Effect.sync(() => store.run(Queries.files)))
      assert.deepStrictEqual(all.map((state) => state.id), [file.id])
    })))

  it.live("refuses a path or a version that isn't well formed", () =>
    inMemory(Effect.gen(function*() {
      for (const path of ["", "/books/a.pdf", "books//a.pdf", "books/../a.pdf", "./a.pdf", "a\u0000.pdf"]) {
        yield* refusal(Files.record({ path, version: version("a") }))
      }
      // A backslash is an ordinary character in a name.
      yield* Files.record({ path: "a\\b.pdf", version: version("a") })
      const bad: ReadonlyArray<Partial<Files.VersionInput>> = [
        { contentId: "sha256:abc" },
        { contentId: contentId("A".repeat(64)) },
        { size: -1 },
        { size: 1.5 },
        { mediaType: "PDF" },
        { modifiedAt: "2026-11-08 14:03:12" },
        { modifiedAt: "2026-11-08T14:03:12.123Z" },
        { modifiedAt: "2026-02-30T14:03:12Z" }
      ]
      for (const more of bad) yield* refusal(Files.record({ path: "b.pdf", version: version("a", more) }))
    })))

  it.live("only the file operations make a file, and a file isn't a text", () =>
    inMemory(Effect.gen(function*() {
      assert.include((yield* refusal(Objects.create({ name: "a.pdf", typeId: SystemTypeId.file }))).message, "#file")
      assert.include((yield* refusal(Types.create({ name: "scans", supertypeId: SystemTypeId.file }))).message, "#file")
      const book = yield* Objects.create({ name: "Dune" })
      yield* refusal(Objects.addType({ id: book.id, typeId: SystemTypeId.file }))
      yield* refusal(Files.newVersion({ id: book.id, version: version("a") }))
      const file = yield* Files.record({ path: "a.pdf", version: version("a") })
      yield* refusal(Texts.set({ id: file.id, text: "words" }))
    })))

  it.live("a file takes people's types beside #file, which it keeps", () =>
    inMemory(Effect.gen(function*() {
      const invoices = yield* Types.create({ name: "invoices" })
      const file = yield* Files.record({ path: "a.pdf", version: version("a") })
      assert.deepStrictEqual((yield* Objects.addType({ id: file.id, typeId: invoices.id })).typeIds, [
        SystemTypeId.file,
        invoices.id
      ])
      assert.include((yield* refusal(Objects.removeType({ id: file.id, typeId: SystemTypeId.file }))).message, "keeps #file")
      // #thing means no type of its own.
      assert.deepStrictEqual((yield* Objects.setType({ id: file.id, typeId: SystemTypeId.thing })).typeIds, [
        SystemTypeId.file
      ])
      yield* unchanged(Objects.addType({ id: file.id, typeId: SystemTypeId.thing }))
      // So does #file, for a file.
      yield* Objects.setType({ id: file.id, typeId: invoices.id })
      assert.deepStrictEqual((yield* Objects.setType({ id: file.id, typeId: SystemTypeId.file })).typeIds, [
        SystemTypeId.file
      ])
      const book = yield* Objects.create({ name: "Dune" })
      assert.include((yield* refusal(Objects.setType({ id: book.id, typeId: SystemTypeId.file }))).message, "#file")
    })))

  it.live("the later version and the later place win, whatever order the events arrive in", () =>
    Effect.gen(function*() {
      const id = "0199e3a2-7c4b-7f3e-9a1d-2b5c8e4f6a10"
      const created = events.objectCreated({ id, typeId: SystemTypeId.file, name: "a.md", ...remote(1) })
      const changes = [
        events.fileVersionStarted({ id, ...version("a"), ...remote(2) }),
        events.filePlaced({ id, path: "a.md", ...remote(3) }),
        events.fileVersionStarted({ id, ...version("b"), ...remote(4) }),
        events.fileGone({ id, ...remote(5) }),
        events.filePlaced({ id, path: "b.md", ...remote(6) }),
        events.fileGone({ id, ...remote(7) })
      ]
      const rows = (order: ReadonlyArray<number>) =>
        inMemory(Effect.gen(function*() {
          yield* commit(created)
          for (const index of order) yield* commit(changes[index]!)
          return (yield* allRows).files
        }))
      const inOrder = yield* rows([0, 1, 2, 3, 4, 5])
      assert.strictEqual(inOrder.length, 1)
      assert.include(inOrder[0], { contentId: version("b").contentId, path: "b.md", gone: true })
      assert.deepStrictEqual(yield* rows([5, 4, 3, 2, 1, 0]), inOrder)
      assert.deepStrictEqual(yield* rows([3, 0, 5, 2, 4, 1]), inOrder)
    }))
})
