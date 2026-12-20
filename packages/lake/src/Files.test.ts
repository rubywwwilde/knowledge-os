// Files: documents whose bytes are kept outside the Lake, each with its current version and its
// current placement in a watched folder, and the folders themselves (MAR-152, MAR-153, MAR-181).
import { assert, describe, it } from "@effect/vitest"
import { Effect } from "effect"
import { contentId } from "./File.ts"
import { events } from "./Schema.ts"
import { SystemTypeId } from "./SystemObjects.ts"
import { Files, Folders, Objects, Texts, Types } from "./operations/index.ts"
import * as Queries from "./queries/index.ts"
import { Reads } from "./queries/index.ts"
import { LakeStore } from "./LakeStore.ts"
import { allRows, commit, ids, inMemory, refusal, remote, unchanged } from "./testing.ts"

// A version whose content is named by one hex digit repeated, so tests can tell contents apart.
const version = (digit: string, more: Partial<Files.VersionInput> = {}): Files.VersionInput => ({
  contentId: contentId(digit.repeat(64)),
  size: 12,
  modifiedAt: "2026-11-08T14:03:12Z",
  ...more
})

const fileOf = (id: string) => LakeStore.use((store) => Effect.sync(() => store.run(Queries.file, id)))
const filesIn = (folderId: string) => LakeStore.use((store) => Effect.sync(() => store.run(Queries.filesIn, folderId)))

// The name as Finder writes it: decomposed (NFD). The й and the ё are two code points each there,
// so the name differs from the same name typed (NFC).
const dune = "Дюна и ёжик, край.epub".normalize("NFD")

// A folder the server watches, and a placement in it at a path.
const watched = (name = "Archive") =>
  Effect.map(Folders.record({ name }), (folder) => ({
    id: folder.id,
    at: (path: string): Files.PlacementInput => ({ folderId: folder.id, path })
  }))

// What the Lake has about a file with this placement, in its folder, with this version.
const facts = (
  id: string,
  placement: Files.PlacementInput,
  held: Files.VersionInput,
  more: { gone?: boolean; mediaType?: string } = {}
) => ({
  id,
  version: held,
  ...placement,
  gone: false,
  mediaType: "text/markdown",
  ...more
})

describe("Files", () => {
  it.live("records a file with its path, exactly as given, and its first version", () =>
    inMemory(Effect.gen(function*() {
      assert.notStrictEqual(dune, dune.normalize("NFC"))
      const folder = yield* watched()
      const placement = folder.at(`books/${dune}`)
      const file = yield* Files.record({ placement, version: version("a") })
      assert.deepStrictEqual(file.typeIds, [SystemTypeId.file])
      // The name is the last name in the path, and the path keeps its Unicode form.
      assert.strictEqual(file.name, dune)
      assert.deepStrictEqual(
        yield* fileOf(file.id),
        facts(file.id, placement, version("a"), { mediaType: "application/epub+zip" })
      )
      // A file is a document, so it is listed under #document and #thing.
      assert.include(ids(yield* Reads.elementsOf(SystemTypeId.document)), file.id)
      assert.include(ids(yield* Reads.elementsOf(SystemTypeId.thing)), file.id)
      // The same path and content again is the same file, and commits nothing.
      const again = yield* unchanged(
        Files.record({ placement, version: version("a", { modifiedAt: "2026-11-09T00:00:00Z" }) })
      )
      assert.strictEqual(again.id, file.id)
      // Other content at the same path is that file's new version, not another file.
      const refused = yield* refusal(Files.record({ placement, version: version("b") }))
      assert.include(refused.message, "Give it a new version instead")
    })))

  it.live("an uploaded file is in no folder, and two uploads of the same bytes are two files", () =>
    inMemory(Effect.gen(function*() {
      const a = yield* Files.record({ name: " scan.pdf ", version: version("a") })
      const b = yield* Files.record({ name: "scan.pdf", version: version("a") })
      assert.notStrictEqual(a.id, b.id)
      assert.strictEqual(a.name, "scan.pdf")
      assert.include(yield* fileOf(a.id), { folderId: null, path: null })
      // It was never in a folder, so it can't be gone from one.
      assert.include((yield* refusal(Files.markGone({ id: a.id }))).message, "never in a folder")
    })))

  it.live("other bytes start a version on the same object, and nothing else does", () =>
    inMemory(Effect.gen(function*() {
      const folder = yield* watched()
      const file = yield* Files.record({ placement: folder.at("notes.md"), version: version("a") })
      const edited = version("b", { size: 40, modifiedAt: "2026-11-09T10:00:00Z" })
      const same = yield* Files.newVersion({ id: file.id, version: edited })
      assert.strictEqual(same.id, file.id)
      assert.deepStrictEqual((yield* fileOf(file.id))?.version, edited)
      yield* unchanged(Files.newVersion({ id: file.id, version: edited }))
      // The same bytes with another modification time are the same version, which keeps the time
      // it started.
      yield* unchanged(Files.newVersion({ id: file.id, version: { ...edited, modifiedAt: "2026-11-10T10:00:00Z" } }))
      assert.deepStrictEqual((yield* fileOf(file.id))?.version, edited)
      assert.strictEqual((yield* fileOf(file.id))?.path, "notes.md")
    })))

  it.live("distinguishes a return to the same bytes from unchanged bytes on each holder", () =>
    inMemory(Effect.gen(function*() {
      const file = yield* Files.record({ name: "a.txt", version: version("a") })
      const copy = yield* Files.record({ name: "b.txt", version: version("a") })
      const store = yield* LakeStore
      const stamp = (id: string) => store.run(Queries.fileVersionAt, id, version("a").contentId)
      const initial = stamp(file.id)
      const other = stamp(copy.id)
      assert.isDefined(initial)
      assert.isDefined(other)
      yield* unchanged(Files.newVersion({ id: file.id, version: version("a") }))
      assert.strictEqual(stamp(file.id), initial)
      yield* Files.newVersion({ id: file.id, version: version("b") })
      assert.isUndefined(stamp(file.id))
      yield* Files.newVersion({ id: file.id, version: version("a") })
      assert.isDefined(stamp(file.id))
      assert.notStrictEqual(stamp(file.id), initial)
      assert.strictEqual(stamp(copy.id), other)
    })))

  it.live("a file's media type follows its name, and no version starts when the name changes", () =>
    inMemory(Effect.gen(function*() {
      const folder = yield* watched()
      const file = yield* Files.record({ placement: folder.at("notes/a.txt"), version: version("a") })
      assert.strictEqual((yield* fileOf(file.id))?.mediaType, "text/plain")
      const before = (yield* allRows).files[0]
      yield* Files.newPlacement({ id: file.id, placement: folder.at("notes/a.MD") })
      assert.deepStrictEqual(yield* fileOf(file.id), facts(file.id, folder.at("notes/a.MD"), version("a")))
      // No event about its version came with the new placement: the version's stamp is the same.
      const after = (yield* allRows).files[0]
      assert.strictEqual(after?.versionAt, before?.versionAt)
      assert.notStrictEqual(after?.placementAt, before?.placementAt)
      // A name without an extension, or with one nobody knows, says nothing of the bytes.
      yield* Files.newPlacement({ id: file.id, placement: folder.at("notes/.a") })
      assert.strictEqual((yield* fileOf(file.id))?.mediaType, "application/octet-stream")
      yield* Files.newPlacement({ id: file.id, placement: folder.at("notes/a.unknown") })
      assert.strictEqual((yield* fileOf(file.id))?.mediaType, "application/octet-stream")
      // Nor does the name of a file that was never in a folder.
      const upload = yield* Files.record({ name: "scan.pdf", version: version("b") })
      assert.strictEqual((yield* fileOf(upload.id))?.mediaType, "application/octet-stream")
    })))

  it.live("a move keeps the same object, and its name follows the path unless a person renamed it", () =>
    inMemory(Effect.gen(function*() {
      const folder = yield* watched()
      const file = yield* Files.record({ placement: folder.at("notes.md"), version: version("a") })
      const moved = yield* Files.newPlacement({ id: file.id, placement: folder.at("archive/notes.md") })
      assert.strictEqual(moved.id, file.id)
      assert.strictEqual(moved.name, "notes.md")
      assert.strictEqual((yield* fileOf(file.id))?.path, "archive/notes.md")
      // The same path again commits nothing.
      yield* unchanged(Files.newPlacement({ id: file.id, placement: folder.at("archive/notes.md") }))
      // Renamed in the folder: the object's name follows.
      const renamed = yield* Files.newPlacement({ id: file.id, placement: folder.at("archive/ideas.md") })
      assert.strictEqual(renamed.name, "ideas.md")
      // Renamed in the app: the next move leaves that name.
      yield* Objects.rename({ id: file.id, name: "My ideas" })
      assert.strictEqual((yield* Files.newPlacement({ id: file.id, placement: folder.at("ideas.md") })).name, "My ideas")
      // Two files are never at one path in one folder.
      const other = yield* Files.record({ placement: folder.at("other.md"), version: version("b") })
      const taken = yield* refusal(Files.newPlacement({ id: other.id, placement: folder.at("ideas.md") }))
      assert.include(taken.message, "already has another file")
    })))

  it.live("a file gone from the folder keeps its object, its last path and its version, and can come back", () =>
    inMemory(Effect.gen(function*() {
      const folder = yield* watched()
      const file = yield* Files.record({ placement: folder.at("notes.md"), version: version("a") })
      yield* Files.markGone({ id: file.id })
      assert.deepStrictEqual(yield* fileOf(file.id), facts(file.id, folder.at("notes.md"), version("a"), { gone: true }))
      assert.strictEqual((yield* Reads.get(file.id)).trashed, false)
      yield* unchanged(Files.markGone({ id: file.id }))
      // Nothing is there to change.
      assert.include((yield* refusal(Files.newVersion({ id: file.id, version: version("b") }))).message, "gone")
      // Its path is free for another file.
      const next = yield* Files.record({ placement: folder.at("notes.md"), version: version("c") })
      assert.notStrictEqual(next.id, file.id)
      // It comes back at another path.
      yield* Files.newPlacement({ id: file.id, placement: folder.at("old/notes.md") })
      assert.deepStrictEqual(yield* fileOf(file.id), facts(file.id, folder.at("old/notes.md"), version("a")))
      // And to the path it has, after it went from it once more.
      yield* Files.markGone({ id: file.id })
      yield* Files.newPlacement({ id: file.id, placement: folder.at("old/notes.md") })
      assert.deepStrictEqual(yield* fileOf(file.id), facts(file.id, folder.at("old/notes.md"), version("a")))
    })))

  it.live("a file in the trash is still followed", () =>
    inMemory(Effect.gen(function*() {
      const folder = yield* watched()
      const file = yield* Files.record({ placement: folder.at("notes.md"), version: version("a") })
      yield* Objects.trash({ id: file.id })
      yield* Files.newVersion({ id: file.id, version: version("b") })
      yield* Files.newPlacement({ id: file.id, placement: folder.at("archive/notes.md") })
      // Recording its path and content again finds it rather than making a second file.
      const again = yield* unchanged(Files.record({ placement: folder.at("archive/notes.md"), version: version("b") }))
      assert.strictEqual(again.id, file.id)
      assert.deepStrictEqual(ids(yield* filesIn(folder.id)), [file.id])
    })))

  it.live("refuses a path or a version that isn't well formed", () =>
    inMemory(Effect.gen(function*() {
      const folder = yield* watched()
      for (const path of ["", "/books/a.pdf", "books//a.pdf", "books/../a.pdf", "./a.pdf", "a\u0000.pdf"]) {
        yield* refusal(Files.record({ placement: folder.at(path), version: version("a") }))
      }
      // A backslash is an ordinary character in a name.
      yield* Files.record({ placement: folder.at("a\\b.pdf"), version: version("a") })
      const bad: ReadonlyArray<Partial<Files.VersionInput>> = [
        { contentId: "sha256:abc" },
        { contentId: contentId("A".repeat(64)) },
        { size: -1 },
        { size: 1.5 },
        { modifiedAt: "2026-11-08 14:03:12" },
        { modifiedAt: "2026-11-08T14:03:12.123Z" },
        { modifiedAt: "2026-02-30T14:03:12Z" }
      ]
      for (const more of bad) {
        yield* refusal(Files.record({ placement: folder.at("b.pdf"), version: version("a", more) }))
      }
    })))

  it.live("only the file operations make a file, and a file isn't a text", () =>
    inMemory(Effect.gen(function*() {
      assert.include((yield* refusal(Objects.create({ name: "a.pdf", typeId: SystemTypeId.file }))).message, "#file")
      assert.include((yield* refusal(Types.create({ name: "scans", supertypeId: SystemTypeId.file }))).message, "#file")
      const book = yield* Objects.create({ name: "Dune" })
      yield* refusal(Objects.addType({ id: book.id, typeId: SystemTypeId.file }))
      yield* refusal(Files.newVersion({ id: book.id, version: version("a") }))
      const file = yield* Files.record({ name: "a.pdf", version: version("a") })
      yield* refusal(Texts.set({ id: file.id, text: "words" }))
    })))

  it.live("a file takes people's types beside #file, which it keeps", () =>
    inMemory(Effect.gen(function*() {
      const invoices = yield* Types.create({ name: "invoices" })
      const file = yield* Files.record({ name: "a.pdf", version: version("a") })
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

  it.live("a path names a file within its folder, so two folders can each have a file at one path", () =>
    inMemory(Effect.gen(function*() {
      const [archive, inbox] = [yield* watched("Archive"), yield* watched("Inbox")]
      const a = yield* Files.record({ placement: archive.at("notes/a.md"), version: version("a") })
      const b = yield* Files.record({ placement: inbox.at("notes/a.md"), version: version("b") })
      assert.notStrictEqual(a.id, b.id)
      const upload = yield* Files.record({ name: "scan.pdf", version: version("c") })
      // Each folder has its own files, those that are gone from it included; an upload is in none.
      yield* Files.markGone({ id: a.id })
      assert.deepStrictEqual(yield* filesIn(archive.id), [
        facts(a.id, archive.at("notes/a.md"), version("a"), { gone: true })
      ])
      assert.deepStrictEqual(ids(yield* filesIn(inbox.id)), [b.id])
      assert.deepStrictEqual(yield* filesIn(upload.id), [])
      // A file placed in another folder is the same object, moved there. Its path there has to
      // be free.
      assert.include(
        (yield* refusal(Files.newPlacement({ id: a.id, placement: inbox.at("notes/a.md") }))).message,
        "already has another file"
      )
      const moved = yield* Files.newPlacement({ id: a.id, placement: inbox.at("old/a.md") })
      assert.strictEqual(moved.id, a.id)
      assert.deepStrictEqual(yield* fileOf(a.id), facts(a.id, inbox.at("old/a.md"), version("a")))
      assert.deepStrictEqual(yield* filesIn(archive.id), [])
    })))

  it.live("a file is placed only in a folder the Lake has", () =>
    inMemory(Effect.gen(function*() {
      const book = yield* Objects.create({ name: "Dune" })
      const notFolder = yield* refusal(
        Files.record({ placement: { folderId: book.id, path: "a.md" }, version: version("a") })
      )
      assert.include(notFolder.message, "isn't a folder")
      const missing = { folderId: "0199e3a2-7c4b-7f3e-9a1d-2b5c8e4f6a13", path: "a.md" }
      assert.strictEqual((yield* refusal(Files.record({ placement: missing, version: version("a") })))._tag, "ObjectNotFound")
      const upload = yield* Files.record({ name: "a.md", version: version("a") })
      yield* refusal(Files.newPlacement({ id: upload.id, placement: { folderId: book.id, path: "a.md" } }))
      // A folder in the trash still takes files: the server goes on watching it.
      const folder = yield* watched()
      yield* Objects.trash({ id: folder.id })
      yield* Files.newPlacement({ id: upload.id, placement: folder.at("a.md") })
      assert.deepStrictEqual(ids(yield* filesIn(folder.id)), [upload.id])
    })))

  it.live("only Folders.record makes a folder, and each call makes another", () =>
    inMemory(Effect.gen(function*() {
      const folder = yield* Folders.record({ name: " Archive " })
      assert.strictEqual(folder.name, "Archive")
      assert.deepStrictEqual(folder.typeIds, [SystemTypeId.folder])
      // A folder is an individual object, and not a document.
      assert.include(ids(yield* Reads.elementsOf(SystemTypeId.thing)), folder.id)
      assert.notInclude(ids(yield* Reads.elementsOf(SystemTypeId.document)), folder.id)
      // The Lake doesn't know where a folder is on the disk, so the same name is another folder.
      assert.notStrictEqual((yield* Folders.record({ name: "Archive" })).id, folder.id)
      assert.include((yield* refusal(Objects.create({ name: "Archive", typeId: SystemTypeId.folder }))).message, "#folder")
      assert.include((yield* refusal(Types.create({ name: "disks", supertypeId: SystemTypeId.folder }))).message, "#folder")
      const book = yield* Objects.create({ name: "Dune" })
      yield* refusal(Objects.addType({ id: book.id, typeId: SystemTypeId.folder }))
      // It is renamed in the app as any object is.
      assert.strictEqual((yield* Objects.rename({ id: folder.id, name: "Old archive" })).name, "Old archive")
    })))

  it.live("a folder takes people's types beside #folder, which it keeps", () =>
    inMemory(Effect.gen(function*() {
      const projects = yield* Types.create({ name: "projects" })
      const folder = yield* Folders.record({ name: "Archive" })
      assert.deepStrictEqual((yield* Objects.addType({ id: folder.id, typeId: projects.id })).typeIds, [
        SystemTypeId.folder,
        projects.id
      ])
      assert.include(
        (yield* refusal(Objects.removeType({ id: folder.id, typeId: SystemTypeId.folder }))).message,
        "keeps #folder"
      )
      // #thing means no type of its own, and so does #folder, for a folder.
      assert.deepStrictEqual((yield* Objects.setType({ id: folder.id, typeId: SystemTypeId.thing })).typeIds, [
        SystemTypeId.folder
      ])
      yield* Objects.setType({ id: folder.id, typeId: projects.id })
      assert.deepStrictEqual((yield* Objects.setType({ id: folder.id, typeId: SystemTypeId.folder })).typeIds, [
        SystemTypeId.folder
      ])
    })))

  it.live("the later version and the later placement win, whatever order the events arrive in", () =>
    Effect.gen(function*() {
      const id = "0199e3a2-7c4b-7f3e-9a1d-2b5c8e4f6a10"
      // The materializers don't look the folders up, so the events can name any.
      const [first, second] = ["0199e3a2-7c4b-7f3e-9a1d-2b5c8e4f6a11", "0199e3a2-7c4b-7f3e-9a1d-2b5c8e4f6a12"]
      const created = events.objectCreated({ id, typeId: SystemTypeId.file, name: "a.md", ...remote(1) })
      const changes = [
        events.fileVersionStarted({ id, ...version("a"), ...remote(2) }),
        events.filePlacementStarted({ id, folderId: first, path: "a.md", ...remote(3) }),
        events.fileVersionStarted({ id, ...version("b"), ...remote(4) }),
        events.fileGone({ id, ...remote(5) }),
        events.filePlacementStarted({ id, folderId: first, path: "b.md", ...remote(6) }),
        events.fileGone({ id, ...remote(7) }),
        events.filePlacementStarted({ id, folderId: second, path: "c.md", ...remote(8) })
      ]
      const rows = (order: ReadonlyArray<number>) =>
        inMemory(Effect.gen(function*() {
          yield* commit(created)
          for (const index of order) yield* commit(changes[index]!)
          return (yield* allRows).files
        }))
      // The latest event about where the file is says it went: it is gone, from its latest path.
      const wentLast = yield* rows([0, 1, 2, 3, 4, 5])
      assert.strictEqual(wentLast.length, 1)
      assert.include(wentLast[0], { contentId: version("b").contentId, folderId: first, path: "b.md", gone: true })
      assert.deepStrictEqual(yield* rows([5, 4, 3, 2, 1, 0]), wentLast)
      assert.deepStrictEqual(yield* rows([3, 0, 5, 2, 4, 1]), wentLast)
      // The latest one starts a placement, in another folder: the file is there, though it went
      // twice before.
      const inFolderLast = yield* rows([0, 1, 2, 3, 4, 5, 6])
      assert.include(inFolderLast[0], {
        contentId: version("b").contentId,
        folderId: second,
        path: "c.md",
        gone: false
      })
      assert.deepStrictEqual(yield* rows([6, 5, 4, 3, 2, 1, 0]), inFolderLast)
      assert.deepStrictEqual(yield* rows([5, 6, 0, 3, 2, 4, 1]), inFolderLast)
    }))
})
