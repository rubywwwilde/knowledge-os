// The folder watch on a real folder: what a pass records, and what it does after files move,
// change and go (MAR-153). Reconcile.test.ts covers the cases of the comparison itself.
import { NodeCrypto, NodeServices } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { contentId } from "@knowledge-os/lake/File"
import { LakeStore } from "@knowledge-os/lake/LakeStore"
import * as Queries from "@knowledge-os/lake/queries"
import { Reads } from "@knowledge-os/lake/queries"
import { SystemTypeId } from "@knowledge-os/lake/SystemObjects"
import { inMemory, type Provided, unchanged } from "@knowledge-os/lake/testing"
import { type Crypto, Duration, Effect, FileSystem, Layer, Path } from "effect"
import { createHash } from "node:crypto"
import { BlobStore } from "./BlobStore.ts"
import * as FolderWatch from "./FolderWatch.ts"
import { eventually } from "./testing.ts"

const services = Layer.mergeAll(NodeServices.layer, NodeCrypto.layer)

type Needs = Provided | BlobStore | Crypto.Crypto | FileSystem.FileSystem | Path.Path

// A test with an empty folder to watch, an empty blob store and an empty Lake.
const withFolder = <E>(name: string, body: (root: string) => Effect.Effect<void, E, Needs>) =>
  it.live(name, () =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const root = yield* fs.realPath(yield* fs.makeTempDirectoryScoped())
      const blobs = yield* fs.makeTempDirectoryScoped()
      yield* inMemory(body(root).pipe(Effect.provide(BlobStore.layer(blobs).pipe(Layer.provideMerge(services)))))
    }).pipe(Effect.scoped, Effect.provide(services)), 60_000)

const write = Effect.fnUntraced(function*(root: string, file: string, text: string) {
  const fs = yield* FileSystem.FileSystem
  const path = yield* Path.Path
  yield* fs.makeDirectory(path.dirname(path.join(root, file)), { recursive: true })
  yield* fs.writeFileString(path.join(root, file), text)
})

const move = Effect.fnUntraced(function*(root: string, from: string, to: string) {
  const fs = yield* FileSystem.FileSystem
  const path = yield* Path.Path
  yield* fs.makeDirectory(path.dirname(path.join(root, to)), { recursive: true })
  yield* fs.rename(path.join(root, from), path.join(root, to))
})

const sha256 = (text: string) => contentId(createHash("sha256").update(text).digest("hex"))

const files = LakeStore.use((store) => Effect.sync(() => store.run(Queries.files)))
// The file the Lake has in the folder at this path.
const at = (path: string) => Effect.map(files, (all) => all.find((file) => file.path === path && !file.gone))

// The bytes the blob store has for a content, read as any program would read them.
const blob = Effect.fnUntraced(function*(id: string) {
  const fs = yield* FileSystem.FileSystem
  const blobs = yield* BlobStore
  return yield* fs.readFileString(blobs.pathOf(id) ?? "")
})

// The name as Finder writes it: decomposed (NFD).
const dune = "Дюна и ёж.epub".normalize("NFD")

describe("The folder watch", () => {
  withFolder("records every file with its path, size, modification time and content, and shows its media type", (root) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      yield* write(root, "notes.md", "# Notes")
      yield* write(root, `books/sci-fi/${dune}`, "a book")
      yield* write(root, "scans/empty.pdf", "")
      // What programs keep for themselves is left out.
      yield* write(root, ".DS_Store", "finder")
      yield* write(root, ".git/config", "git")
      yield* fs.utimes(`${root}/notes.md`, 1_800_000_000, 1_800_000_000)

      const result = yield* FolderWatch.pass(root)
      assert.deepStrictEqual(result, { inFolder: 3, recorded: 3, moved: 0, newVersions: 0, gone: 0, notRead: [] })

      const notes = yield* at("notes.md")
      assert.deepStrictEqual(notes?.version, {
        contentId: sha256("# Notes"),
        size: 7,
        modifiedAt: "2027-01-15T08:00:00Z"
      })
      assert.strictEqual(notes?.mediaType, "text/markdown")
      const object = yield* Reads.get(notes?.id ?? "")
      assert.strictEqual(object.name, "notes.md")
      assert.deepStrictEqual(object.typeIds, [SystemTypeId.file])
      // The path is relative to the folder, with the name exactly as the file system has it.
      const book = yield* at(`books/sci-fi/${dune}`)
      assert.strictEqual(book?.mediaType, "application/epub+zip")
      assert.strictEqual((yield* at("scans/empty.pdf"))?.version?.size, 0)
      assert.strictEqual((yield* files).length, 3)

      // The bytes are in the blob store, in a plain file named by their hash.
      assert.strictEqual(yield* blob(sha256("a book")), "a book")
      const blobs = yield* BlobStore
      assert.deepStrictEqual(
        (yield* fs.readDirectory(blobs.directory)).sort(),
        ["incoming", ...["# Notes", "a book", ""].map((text) => sha256(text).slice("sha256:".length))].sort()
      )

      // The next pass finds everything as it left it, and changes nothing.
      const again = yield* unchanged(FolderWatch.pass(root))
      assert.deepStrictEqual(again, { ...result, recorded: 0 })
    }))

  withFolder("keeps the same object when a file moves or changes, and keeps it when the file goes", (root) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      yield* write(root, "notes.md", "# Notes")
      yield* write(root, "report.docx", "a report")
      yield* write(root, "film.mp4", "a film")
      yield* write(root, "Дюна.epub", "a book")
      yield* FolderWatch.pass(root)
      const [notes, report, film, book] = [
        yield* at("notes.md"),
        yield* at("report.docx"),
        yield* at("film.mp4"),
        yield* at("Дюна.epub")
      ]

      // Moved to another subfolder; edited; deleted; renamed in the case of one letter; added.
      yield* move(root, "notes.md", "archive/2026/notes.md")
      yield* write(root, "report.docx", "a longer report")
      yield* fs.remove(`${root}/film.mp4`)
      yield* move(root, "Дюна.epub", "дюна.epub")
      yield* write(root, "new.txt", "new")
      const result = yield* FolderWatch.pass(root)
      assert.deepStrictEqual(result, { inFolder: 4, recorded: 1, moved: 2, newVersions: 1, gone: 1, notRead: [] })

      assert.strictEqual((yield* at("archive/2026/notes.md"))?.id, notes?.id)
      assert.strictEqual((yield* at("дюна.epub"))?.id, book?.id)
      assert.strictEqual((yield* Reads.get(book?.id ?? "")).name, "дюна.epub")
      const edited = yield* at("report.docx")
      assert.strictEqual(edited?.id, report?.id)
      assert.strictEqual(edited?.version?.contentId, sha256("a longer report"))
      // The earlier version's bytes are still in the blob store.
      assert.strictEqual(yield* blob(sha256("a report")), "a report")
      // The deleted file's object stays, marked as gone, with its last path, and its bytes stay.
      const gone = (yield* files).find((file) => file.id === film?.id)
      assert.deepStrictEqual(gone, { ...film!, gone: true })
      assert.strictEqual((yield* Reads.get(film?.id ?? "")).trashed, false)
      assert.strictEqual(yield* blob(sha256("a film")), "a film")

      // Once more: nothing is duplicated.
      yield* unchanged(FolderWatch.pass(root))
      assert.strictEqual((yield* files).length, 5)

      // The deleted file comes back: the same object again.
      yield* write(root, "films/film.mp4", "a film")
      assert.strictEqual((yield* FolderWatch.pass(root)).moved, 1)
      assert.strictEqual((yield* at("films/film.mp4"))?.id, film?.id)
    }))

  withFolder("starts no version when only a file's modification time or its name changes", (root) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      yield* write(root, "notes.txt", "notes")
      yield* fs.utimes(`${root}/notes.txt`, 1_800_000_000, 1_800_000_000)
      yield* FolderWatch.pass(root)
      const before = yield* at("notes.txt")
      assert.strictEqual(before?.mediaType, "text/plain")

      // As `touch` does: the same bytes, a later modification time.
      yield* fs.utimes(`${root}/notes.txt`, 1_800_000_600, 1_800_000_600)
      yield* unchanged(FolderWatch.pass(root))
      assert.deepStrictEqual(yield* at("notes.txt"), before)

      // Renamed to another extension: the same version at a new path, and the media type the new
      // name gives.
      yield* move(root, "notes.txt", "notes.md")
      const result = yield* FolderWatch.pass(root)
      assert.deepStrictEqual(result, { inFolder: 1, recorded: 0, moved: 1, newVersions: 0, gone: 0, notRead: [] })
      assert.deepStrictEqual(yield* at("notes.md"), { ...before!, path: "notes.md", mediaType: "text/markdown" })
    }))

  withFolder("lists what it can't read with the reason, and leaves those files as they are", (root) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      yield* write(root, "open.md", "open")
      yield* write(root, "locked.md", "locked")
      yield* write(root, "private/diary.md", "diary")
      yield* FolderWatch.pass(root)

      yield* fs.symlink(`${root}/open.md`, `${root}/link.md`)
      yield* write(root, "locked.md", "locked, and changed")
      yield* fs.chmod(`${root}/locked.md`, 0o000)
      yield* fs.chmod(`${root}/private`, 0o000)
      const result = yield* FolderWatch.pass(root).pipe(
        Effect.ensuring(Effect.ignore(fs.chmod(`${root}/private`, 0o700)))
      )
      // Whoever runs as root reads everything, so nothing is locked for them.
      const locked = process.getuid?.() === 0 ? [] : [
        { path: "locked.md", reason: "The server isn't allowed to read it." },
        { path: "private", reason: "The server isn't allowed to read it." }
      ]
      assert.deepStrictEqual(result.notRead, [
        { path: "link.md", reason: "It is a symbolic link, and the folder watch doesn't follow links." },
        ...locked
      ])
      // Nothing is known about the locked file or the files in the locked folder: none is gone.
      assert.strictEqual(result.gone, 0)
      assert.strictEqual((yield* at("locked.md"))?.version?.contentId, locked.length > 0 ? sha256("locked") : sha256("locked, and changed"))
      assert.isDefined(yield* at("private/diary.md"))
    }))

  withFolder("changes nothing when the folder itself can't be read", (parent) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const root = `${parent}/disk`
      yield* write(root, "notes.md", "# Notes")
      yield* FolderWatch.pass(root)
      // As when the disk with the folder isn't plugged in.
      yield* fs.remove(root, { recursive: true })
      const error = yield* unchanged(Effect.flip(FolderWatch.pass(root)))
      assert.strictEqual(error.reason, "It isn't there.")
      assert.isDefined(yield* at("notes.md"))
    }))

  withFolder("catches up when it starts, and again after each change in the folder", (root) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      yield* write(root, "notes.md", "# Notes")
      yield* Layer.build(FolderWatch.layer(root, { quiet: Duration.millis(50) }))
      yield* eventually(Effect.map(at("notes.md"), (file) => file !== undefined))
      const notes = yield* at("notes.md")

      yield* move(root, "notes.md", "archive/notes.md")
      yield* eventually(Effect.map(at("archive/notes.md"), (file) => file?.id === notes?.id))
      yield* write(root, "archive/notes.md", "# Notes, edited")
      yield* eventually(Effect.map(at("archive/notes.md"), (file) => file?.version?.contentId === sha256("# Notes, edited")))
      yield* fs.remove(`${root}/archive/notes.md`)
      yield* eventually(Effect.map(files, (all) => all.length === 1 && all[0]?.gone === true))
    }).pipe(Effect.scoped))

  withFolder("refuses to watch a folder that holds the blob store", (root) =>
    Effect.gen(function*() {
      const inside = BlobStore.layer(`${root}/blobs`)
      const error = yield* Effect.flip(Layer.build(FolderWatch.layer(root).pipe(Layer.provide(inside))))
      assert.include(String(error), "blob store is inside the watched folder")
    }).pipe(Effect.scoped))
})
