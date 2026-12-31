// The folder watch on a real folder: what a pass records, what it does after files move, change
// and go (MAR-153), which folder of the Lake it takes the folder for (MAR-181), what it does
// with a file that is still being written (MAR-175), and which files it reads (MAR-197).
// Reconcile.test.ts covers the cases of the comparison itself, and WatchedFiles.test.ts the
// rule for reading a file.
import { NodeCrypto, NodeServices } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { contentId } from "@knowledge-os/lake/File"
import { LakeStore } from "@knowledge-os/lake/LakeStore"
import { Files } from "@knowledge-os/lake/operations"
import * as Queries from "@knowledge-os/lake/queries"
import { Reads } from "@knowledge-os/lake/queries"
import { SystemTypeId } from "@knowledge-os/lake/SystemObjects"
import { inMemory, type Provided, unchanged } from "@knowledge-os/lake/testing"
import { MaterializeError, SqliteError, UnknownError } from "@livestore/common"
import {
  Clock,
  ConfigProvider,
  Context,
  type Crypto,
  Duration,
  Effect,
  FileSystem,
  Layer,
  Logger,
  Option,
  Path,
  Queue,
  Schedule,
  Stream
} from "effect"
import { createHash } from "node:crypto"
import { vi } from "vitest"
import { existsSync, mkdirSync, mkdtempSync, rmSync, statSync, watch as watchPlainly } from "node:fs"
import plainFs, { lstat } from "node:fs/promises"
import { syncBuiltinESMExports } from "node:module"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { BlobStore, Changed } from "./BlobStore.ts"
import { admitRoot } from "./FolderAdmission.ts"
import * as FolderWatch from "./FolderWatch.ts"
import { FolderAccess } from "./FolderWatchAccess.ts"
import * as Look from "./Look.ts"
import type { Registration } from "./PipelineQueue.ts"
import { eventually, updater } from "./testing.ts"
import { WatchedFiles } from "./WatchedFiles.ts"
import { recognise, type Watched, WatchedFolders } from "./WatchedFolders.ts"

const services = Layer.mergeAll(NodeServices.layer, NodeCrypto.layer)

type Needs = Provided | BlobStore | WatchedFolders | WatchedFiles | Crypto.Crypto | FileSystem.FileSystem | Path.Path

// A test with an empty folder to watch, an empty blob store, an empty Lake, and a server that
// has watched no folder yet. `list` is the file with the server's list of watched folders, and
// `record` the file with what it remembers of their files.
const withFolderOn = (test: ReturnType<typeof it.live.skipIf>) =>
<E>(name: string, body: (root: string, list: string, record: string) => Effect.Effect<void, E, Needs>) =>
  test(name, () =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const root = yield* fs.realPath(yield* fs.makeTempDirectoryScoped())
      const blobs = yield* fs.makeTempDirectoryScoped()
      const list = `${yield* fs.makeTempDirectoryScoped()}/watched-folders.json`
      const record = `${yield* fs.makeTempDirectoryScoped()}/watched-files.sqlite`
      const server = Layer.mergeAll(BlobStore.layer(blobs), WatchedFolders.layer(list), WatchedFiles.layer(record)).pipe(
        Layer.provideMerge(services)
      )
      yield* inMemory(body(root, list, record).pipe(Effect.provide(server)))
    }).pipe(Effect.scoped, Effect.provide(services)), 60_000)

const withFolder = withFolderOn(it.live)
// Where the file system gives a directory no creation time, only its path tells a folder
// (WatchedFolders.ts), so a renamed folder can't be known again: these tests are skipped there.
const withRenamedFolder = withFolderOn(it.live.skipIf(statSync(tmpdir(), { bigint: true }).birthtimeNs === 0n))

// Whether the disk the tests run on takes two spellings of a name for one name. Where it
// doesn't, a folder can't be watched under the other spelling, and the tests of that are skipped.
const sameName = (name: string, other: string) => {
  const directory = mkdtempSync(join(tmpdir(), "spellings-"))
  try {
    mkdirSync(join(directory, name))
    return existsSync(join(directory, other))
  } finally {
    rmSync(directory, { recursive: true })
  }
}
// A name with two Unicode forms: `é` is one character in NFC and two in NFD.
const cafe = "Café"

// The watch on the folder at `directory`, running until the scope closes, as the server starts
// it for a folder that was added (FolderWatches.ts): refused when the server's data is inside
// the folder.
const watching = Effect.fnUntraced(function*(directory: string, options?: FolderWatch.Options) {
  const root = yield* admitRoot(directory)
  yield* Effect.forkScoped(FolderWatch.watch(root, options))
})

// The file system with the reports of changes that the test makes itself, and no others. On a busy
// machine macOS gives a report many seconds late, or never, so a test of what the folder watch does
// with a report, or without one, can't leave the reports to it.
const reportedBy = (reports: Queue.Dequeue<FileSystem.WatchEvent>) =>
  Effect.updateService(FileSystem.FileSystem, (fs) => FileSystem.FileSystem.of({ ...fs, watch: () => Stream.fromQueue(reports) }))
const report = (path: string): FileSystem.WatchEvent => ({ _tag: "Update", path })

// A pass that takes every file as settled, however lately it changed: these tests write a file
// and look at once.
const pass = (root: string) => FolderWatch.pass(root, Duration.zero)
// A pass that takes no file of these tests as settled: each changed less than an hour ago.
const passTooSoon = (root: string) => FolderWatch.pass(root, Duration.hours(1))

// The clock an hour behind: what the server's clock says after it was set back, or beside a disk
// whose files another machine stamps.
const hourBehind = (clock: Clock.Clock): Clock.Clock => ({
  currentTimeMillisUnsafe: () => clock.currentTimeMillisUnsafe() - 3_600_000,
  currentTimeMillis: Effect.map(clock.currentTimeMillis, (now) => now - 3_600_000),
  currentTimeNanosUnsafe: () => clock.currentTimeNanosUnsafe() - 3_600_000_000_000n,
  currentTimeNanos: Effect.map(clock.currentTimeNanos, (now) => now - 3_600_000_000_000n),
  monotonicTimeNanosUnsafe: () => clock.monotonicTimeNanosUnsafe(),
  monotonicTimeNanos: clock.monotonicTimeNanos,
  sleep: (duration) => clock.sleep(duration)
})

// The same pass an hour later, by the server's clock. A pass that comes at once after a file
// changed reads it, and so does the next: the file changed less than a second before the pass
// that read it (WatchedFiles.ts). An hour later no file of these tests is that young, so what
// such a pass reads, it reads for another reason.
const passLater = Effect.fnUntraced(function*(root: string) {
  const clock = yield* Clock.Clock
  const later: Clock.Clock = {
    currentTimeMillisUnsafe: () => clock.currentTimeMillisUnsafe() + 3_600_000,
    currentTimeMillis: Effect.map(clock.currentTimeMillis, (now) => now + 3_600_000),
    currentTimeNanosUnsafe: () => clock.currentTimeNanosUnsafe() + 3_600_000_000_000n,
    currentTimeNanos: Effect.map(clock.currentTimeNanos, (now) => now + 3_600_000_000_000n),
    monotonicTimeNanosUnsafe: () => clock.monotonicTimeNanosUnsafe(),
    monotonicTimeNanos: clock.monotonicTimeNanos,
    sleep: (duration) => clock.sleep(duration)
  }
  return yield* pass(root).pipe(Effect.provideService(Clock.Clock, later))
})

// The files of the folder at `root` whose bytes a pass read into the blob store, by their paths
// in order, beside the pass's result.
const reading = Effect.fnUntraced(function*<A, E, R>(root: string, pass: Effect.Effect<A, E, R>) {
  const blobs = yield* BlobStore
  const read: Array<string> = []
  const counting = BlobStore.of({
    ...blobs,
    put: (source, listed) =>
      Effect.suspend(() => {
        read.push(source.slice(root.length + 1))
        return blobs.put(source, listed)
      })
  })
  const result = yield* pass.pipe(Effect.provideService(BlobStore, counting))
  return { result, read: read.sort() }
})

// How the file looks now, as the folder watch's listing sees it.
const look = (path: string) => Effect.promise(async () => Look.of(await lstat(path, { bigint: true })))

// What a pass wrote to the server's log, beside its result.
const logged = <A, E, R>(effect: Effect.Effect<A, E, R>) => {
  const lines: Array<string> = []
  const collector = Logger.make((options) => lines.push(String(options.message)))
  return Effect.map(Effect.provide(effect, Logger.layer([collector])), (result) => ({ result, lines }))
}

// The server's list of watched folders, as it is in its file.
const listIn = Effect.fnUntraced(function*(list: string) {
  const fs = yield* FileSystem.FileSystem
  const read: { readonly folders: ReadonlyArray<Watched> } = JSON.parse(yield* fs.readFileString(list))
  return read.folders
})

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

// Every file the Lake has, in whichever folder.
const files = Effect.gen(function*() {
  const store = yield* LakeStore
  return (yield* Reads.elementsOf(SystemTypeId.file)).flatMap((object) => store.run(Queries.file, object.id) ?? [])
})
// The file the Lake has in a folder at this path.
const at = (path: string) => Effect.map(files, (all) => all.find((file) => file.path === path && !file.gone))
// The folders the Lake has, in the order they were recorded.
const folders = Reads.elementsOf(SystemTypeId.folder)
// What the server remembers of the files of the first of them, by path.
const remembered = Effect.gen(function*() {
  const watched = yield* WatchedFiles
  const [folder] = yield* folders
  return yield* watched.inFolder(folder?.id ?? "")
})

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

      const result = yield* pass(root)
      assert.deepStrictEqual(result, { inFolder: 3, recorded: 3, moved: 0, newVersions: 0, gone: 0, notRead: [], notSettled: [], left: [] })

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
      // The folder is an object too, named as on the disk, and every file is in it.
      const [folder, ...others] = yield* folders
      assert.strictEqual(folder?.name, (yield* Path.Path).basename(root))
      assert.deepStrictEqual(others, [])
      assert.isTrue((yield* files).every((file) => file.folderId === folder?.id))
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
      const again = yield* unchanged(pass(root))
      assert.deepStrictEqual(again, { ...result, recorded: 0 })
    }))

  withFolder("keeps the same object when a file moves or changes, and keeps it when the file goes", (root) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      yield* write(root, "notes.md", "# Notes")
      yield* write(root, "report.docx", "a report")
      yield* write(root, "film.mp4", "a film")
      yield* write(root, "Дюна.epub", "a book")
      yield* pass(root)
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
      const result = yield* pass(root)
      assert.deepStrictEqual(result, { inFolder: 4, recorded: 1, moved: 2, newVersions: 1, gone: 1, notRead: [], notSettled: [], left: [] })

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
      yield* unchanged(pass(root))
      assert.strictEqual((yield* files).length, 5)

      // The deleted file comes back: the same object again.
      yield* write(root, "films/film.mp4", "a film")
      assert.strictEqual((yield* pass(root)).moved, 1)
      assert.strictEqual((yield* at("films/film.mp4"))?.id, film?.id)
    }))

  withFolder("starts no version when only a file's modification time or its name changes", (root) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      yield* write(root, "notes.txt", "notes")
      yield* fs.utimes(`${root}/notes.txt`, 1_800_000_000, 1_800_000_000)
      yield* pass(root)
      const before = yield* at("notes.txt")
      assert.strictEqual(before?.mediaType, "text/plain")

      // As `touch` does: the same bytes, a later modification time.
      yield* fs.utimes(`${root}/notes.txt`, 1_800_000_600, 1_800_000_600)
      yield* unchanged(pass(root))
      assert.deepStrictEqual(yield* at("notes.txt"), before)

      // Renamed to another extension: the same version at a new path, and the media type the new
      // name gives.
      yield* move(root, "notes.txt", "notes.md")
      const result = yield* pass(root)
      assert.deepStrictEqual(result, { inFolder: 1, recorded: 0, moved: 1, newVersions: 0, gone: 0, notRead: [], notSettled: [], left: [] })
      assert.deepStrictEqual(yield* at("notes.md"), { ...before!, path: "notes.md", mediaType: "text/markdown" })
    }))

  withFolder("lists what it can't read with the reason, and leaves those files as they are", (root) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      yield* write(root, "open.md", "open")
      yield* write(root, "locked.md", "locked")
      yield* write(root, "private/diary.md", "diary")
      yield* pass(root)

      yield* fs.symlink(`${root}/open.md`, `${root}/link.md`)
      yield* write(root, "locked.md", "locked, and changed")
      yield* fs.chmod(`${root}/locked.md`, 0o000)
      yield* fs.chmod(`${root}/private`, 0o000)
      const result = yield* pass(root).pipe(
        Effect.ensuring(Effect.ignore(fs.chmod(`${root}/private`, 0o700)))
      )
      // Whoever runs as root reads everything, so nothing is locked for them.
      const locked = process.getuid?.() === 0 ? [] : [
        { path: "locked.md", kind: "file" as const, reason: "The server isn't allowed to read it." },
        { path: "private", kind: "folder" as const, reason: "The server isn't allowed to read it." }
      ]
      assert.deepStrictEqual(result.notRead, [
        { path: "link.md", kind: "left_out", reason: "The app doesn't follow links." },
        ...locked
      ])
      // Nothing is known about the locked file or the files in the locked folder: none is gone.
      assert.strictEqual(result.gone, 0)
      assert.strictEqual((yield* at("locked.md"))?.version?.contentId, locked.length > 0 ? sha256("locked") : sha256("locked, and changed"))
      assert.isDefined(yield* at("private/diary.md"))
    }))

  withFolder("leaves a file that was written to a moment ago as the Lake has it, and records it once it is settled", (root) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const blobs = yield* BlobStore
      yield* write(root, "notes.md", "# Notes")
      yield* write(root, "film.mp4", "a film")
      yield* write(root, "report.docx", "a report")
      // The film was written long ago.
      yield* fs.utimes(`${root}/film.mp4`, 1_600_000_000, 1_600_000_000)
      yield* pass(root)
      const [notes, film, report] = [yield* at("notes.md"), yield* at("film.mp4"), yield* at("report.docx")]
      const kept = (yield* fs.readDirectory(blobs.directory)).sort()

      // A download that has only begun, an edit that is half-written, and the film renamed: a
      // rename writes nothing to a file, so the film is settled.
      yield* write(root, "download.zip", "half of a")
      yield* write(root, "notes.md", "# Notes, half ed")
      yield* move(root, "film.mp4", "films/film.mp4")
      const early = yield* passTooSoon(root)
      assert.deepStrictEqual(early.notSettled.map((file) => file.path), ["download.zip", "notes.md", "report.docx"])
      assert.deepStrictEqual({ ...early, notSettled: [], left: [] }, { inFolder: 1, recorded: 0, moved: 1, newVersions: 0, gone: 0, notRead: [], notSettled: [], left: [] })
      assert.strictEqual((yield* at("films/film.mp4"))?.id, film?.id)
      // Nothing is new, nothing has a new version, and nothing is gone. No bytes were kept.
      assert.deepStrictEqual([yield* at("notes.md"), yield* at("report.docx")], [notes, report])
      assert.strictEqual((yield* files).length, 3)
      assert.deepStrictEqual((yield* fs.readDirectory(blobs.directory)).sort(), kept)

      // A file that was deleted is gone all the same.
      yield* fs.remove(`${root}/report.docx`)
      assert.strictEqual((yield* passTooSoon(root)).gone, 1)

      // The download and the edit end, and everything is settled.
      yield* write(root, "download.zip", "half of a download")
      yield* write(root, "notes.md", "# Notes, edited")
      const result = yield* pass(root)
      assert.deepStrictEqual(result, { inFolder: 3, recorded: 1, moved: 0, newVersions: 1, gone: 0, notRead: [], notSettled: [], left: [] })
      assert.strictEqual((yield* at("notes.md"))?.version?.contentId, sha256("# Notes, edited"))
      // The half-written bytes never reached the blob store.
      assert.deepStrictEqual(
        (yield* fs.readDirectory(blobs.directory)).sort(),
        [...kept, ...["half of a download", "# Notes, edited"].map((text) => sha256(text).slice("sha256:".length))].sort()
      )
    }))

  withFolder("drops the copy of a file that changes while it is read, and leaves the file for a later pass", (root) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const blobs = yield* BlobStore
      yield* pass(root)
      yield* write(root, "recording.wav", "the first part")
      // A program that writes more of the file after the pass has listed it.
      const written = BlobStore.of({
        ...blobs,
        put: (source, listed) =>
          fs.writeFileString(source, ", and the second", { flag: "a" }).pipe(Effect.orDie, Effect.andThen(blobs.put(source, listed)))
      })
      const result = yield* unchanged(pass(root).pipe(Effect.provideService(BlobStore, written)))
      assert.deepStrictEqual(result.notSettled.map((file) => file.path), ["recording.wav"])
      assert.strictEqual(result.inFolder, 0)
      assert.deepStrictEqual(result.notRead, [])
      assert.deepStrictEqual(yield* fs.readDirectory(blobs.directory), ["incoming"])
      assert.deepStrictEqual(yield* fs.readDirectory(`${blobs.directory}/incoming`), [])

      // A file put in its place by a rename can have times of long ago. It changed during this
      // pass all the same, and is as young as the pass.
      const replaced = BlobStore.of({
        ...blobs,
        put: () => Effect.fail(new Changed({ now: { inode: 1n, size: 14n, modified: 0n, changed: 0n } }))
      })
      const before = yield* Clock.currentTimeMillis
      const again = yield* unchanged(pass(root).pipe(Effect.provideService(BlobStore, replaced)))
      assert.deepStrictEqual(again.notSettled.map((file) => file.path), ["recording.wav"])
      assert.isAtLeast(again.notSettled[0]?.writtenAt ?? 0, before)

      // Nothing writes to it during the next pass.
      assert.strictEqual((yield* pass(root)).recorded, 1)
      assert.strictEqual((yield* at("recording.wav"))?.version?.contentId, sha256("the first part, and the second"))
    }))

  withFolder("notices an edit that keeps a file's size and puts its modification time back", (root) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      yield* write(root, "same.txt", "AAAA\n")
      yield* fs.utimes(`${root}/same.txt`, 1_800_000_000, 1_800_000_000)
      yield* passLater(root)
      const before = yield* at("same.txt")
      const looked = yield* look(`${root}/same.txt`)

      // As a program that rewrites a file where it is and then gives it the time it had.
      yield* write(root, "same.txt", "BBBB\n")
      yield* fs.utimes(`${root}/same.txt`, 1_800_000_000, 1_800_000_000)
      const now = yield* look(`${root}/same.txt`)
      assert.deepStrictEqual([now.inode, now.size, now.modified], [looked.inode, looked.size, looked.modified])

      const result = yield* passLater(root)
      assert.deepStrictEqual(result, { inFolder: 1, recorded: 0, moved: 0, newVersions: 1, gone: 0, notRead: [], notSettled: [], left: [] })
      const after = yield* at("same.txt")
      assert.strictEqual(after?.id, before?.id)
      assert.strictEqual(after?.version?.contentId, sha256("BBBB\n"))
      // The bytes of both versions are in the blob store.
      assert.strictEqual(yield* blob(sha256("AAAA\n")), "AAAA\n")
      assert.strictEqual(yield* blob(sha256("BBBB\n")), "BBBB\n")
    }))

  withFolder("notices a file replaced by another of the same size and modification time", (root) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      yield* write(root, "report.txt", "the old one")
      yield* write(root, "draft.txt", "the new one")
      yield* fs.utimes(`${root}/report.txt`, 1_800_000_000, 1_800_000_000)
      yield* fs.utimes(`${root}/draft.txt`, 1_800_000_000, 1_800_000_000)
      yield* passLater(root)
      const report = yield* at("report.txt")

      // As a program that saves by writing another file and renaming it over this one.
      yield* move(root, "draft.txt", "report.txt")
      const result = yield* passLater(root)
      assert.deepStrictEqual(result, { inFolder: 1, recorded: 0, moved: 0, newVersions: 1, gone: 1, notRead: [], notSettled: [], left: [] })
      const after = yield* at("report.txt")
      assert.strictEqual(after?.id, report?.id)
      assert.strictEqual(after?.version?.contentId, sha256("the new one"))
    }))

  withFolder("notices an edit made right after a pass read the file, in the same second", (root) =>
    Effect.gen(function*() {
      yield* write(root, "notes.md", "first")
      yield* pass(root)
      // At once and with as many bytes: in the same second, on all but a few runs.
      yield* write(root, "notes.md", "other")
      const result = yield* pass(root)
      assert.deepStrictEqual(result, { inFolder: 1, recorded: 0, moved: 0, newVersions: 1, gone: 0, notRead: [], notSettled: [], left: [] })
      assert.strictEqual((yield* at("notes.md"))?.version?.contentId, sha256("other"))
    }))

  withFolder("reads a file again when it changed less than a second before the pass that read it", (root) =>
    Effect.gen(function*() {
      const watched = yield* WatchedFiles
      yield* write(root, "notes.md", "first")
      yield* pass(root)
      const [folder] = yield* folders
      const was = (yield* remembered).get("notes.md")

      // An edit in that second. On a disk that keeps times to the second, as HFS+ does, the file
      // looks after it as it did before. So does what the server remembers here: the look the
      // file has now, with the bytes it had.
      yield* write(root, "notes.md", "other")
      yield* watched.remember(folder?.id ?? "", { write: [{ ...was!, look: yield* look(`${root}/notes.md`) }], forget: [] })
      const { lines, result: edited } = yield* logged(reading(root, pass(root)))
      assert.deepStrictEqual(edited.read, ["notes.md"])
      assert.include(
        lines.join("\n"),
        "read 1 file: 1 whose change time was less than a second before the last read, or later than it."
      )
      assert.strictEqual(edited.result.newVersions, 1)
      assert.strictEqual((yield* at("notes.md"))?.version?.contentId, sha256("other"))

      // A pass that comes later reads it once more, and from then on it is known.
      assert.deepStrictEqual((yield* reading(root, unchanged(passLater(root)))).read, ["notes.md"])
      assert.deepStrictEqual((yield* reading(root, unchanged(pass(root)))).read, [])
    }))

  withFolder("reads no file in a pass over a folder that hasn't changed", (root) =>
    Effect.gen(function*() {
      yield* write(root, "notes.md", "# Notes")
      yield* write(root, `books/${dune}`, "a book")
      yield* write(root, "scans/empty.pdf", "")
      const first = yield* logged(reading(root, passLater(root)))
      assert.deepStrictEqual(first.result.read, [`books/${dune}`, "notes.md", "scans/empty.pdf"])
      // The log says how many files the pass read, and why.
      assert.include(first.lines.join("\n"), "read 3 files: 3 with no record at that path.")
      const rows = yield* remembered

      for (const next of [passLater(root), pass(root)]) {
        const again = yield* logged(reading(root, unchanged(next)))
        assert.deepStrictEqual(again.result.read, [])
        assert.strictEqual(again.result.result.inFolder, 3)
        assert.deepStrictEqual(again.lines, [])
        // And it remembers each file as before, with the time of the pass that read it.
        assert.deepStrictEqual(yield* remembered, rows)
      }
    }))

  withFolder("reads a file once when only its modification time changed, and not at every pass after", (root) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      yield* write(root, "film.mp4", "a film")
      yield* fs.utimes(`${root}/film.mp4`, 1_800_000_000, 1_800_000_000)
      yield* passLater(root)
      const before = yield* at("film.mp4")

      // As `touch` does: the same bytes, a later modification time.
      yield* fs.utimes(`${root}/film.mp4`, 1_800_000_600, 1_800_000_600)
      const touched = yield* logged(reading(root, unchanged(passLater(root))))
      assert.deepStrictEqual(touched.result.read, ["film.mp4"])
      assert.include(touched.lines.join("\n"), "read 1 file: 1 looking different from when last read.")
      // The version keeps the time it was first seen with. The server remembers how the file
      // looks now, so the next pass knows its bytes.
      assert.deepStrictEqual(yield* at("film.mp4"), before)
      assert.deepStrictEqual((yield* reading(root, unchanged(passLater(root)))).read, [])
    }))

  withFolder("offers a file renamed to a known kind while the server was off on the catch-up pass", (root) =>
    Effect.gen(function*() {
      yield* write(root, "bell.bin", "fictional recording bytes")
      yield* pass(root)
      const oldId = (yield* at("bell.bin"))!.id
      yield* move(root, "bell.bin", "bell.wav")
      const offered: Array<Registration> = []
      const result = yield* FolderWatch.passOver(root, { settle: Duration.zero, quiet: Duration.zero, catchUpRenames: true }).pipe(
        Effect.provideService(FolderWatch.PipelineHandoff, (version) => Effect.sync(() => { offered.push(version) }))
      )
      assert.strictEqual(result.moved, 1)
      assert.strictEqual(result.newVersions, 0)
      assert.strictEqual((yield* at("bell.wav"))?.id, oldId)
      assert.deepStrictEqual(offered.map(({ fileId, contentId, mediaCandidate }) => ({ fileId, contentId, mediaCandidate })), [
        { fileId: oldId, contentId: sha256("fictional recording bytes"), mediaCandidate: true }
      ])
    }))

  withFolder("can catch up a renamed file that the first pass left to settle", (root) =>
    Effect.gen(function*() {
      yield* write(root, "bell.bin", "fictional recording bytes")
      yield* pass(root)
      const oldId = (yield* at("bell.bin"))!.id
      yield* move(root, "bell.bin", "bell.wav")
      const offered: Array<Registration> = []
      const sink = (version: Registration) => Effect.sync(() => { offered.push(version) })
      const first = yield* FolderWatch.passOver(root, { settle: Duration.hours(1), quiet: Duration.zero, catchUpRenames: true }).pipe(Effect.provideService(FolderWatch.PipelineHandoff, sink))
      assert.deepStrictEqual(first.notSettled.map(({ path }) => path), ["bell.wav"])
      assert.deepStrictEqual(offered, [])
      const afterSettle = yield* FolderWatch.passOver(root, {
        settle: Duration.zero,
        quiet: Duration.zero,
        catchUpRenames: new Set(first.notSettled.map(({ path }) => path))
      }).pipe(
        Effect.provideService(FolderWatch.PipelineHandoff, sink)
      )
      assert.strictEqual(afterSettle.moved, 1)
      assert.strictEqual(afterSettle.newVersions, 0)
      assert.deepStrictEqual(offered.map(({ fileId, contentId, mediaCandidate }) => ({ fileId, contentId, mediaCandidate })), [
        { fileId: oldId, contentId: sha256("fictional recording bytes"), mediaCandidate: true }
      ])
    }))

  withFolder("reads a file once more after its permissions change or it moves, and remembers it where it is", (root) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      yield* write(root, "report.docx", "a report")
      yield* passLater(root)
      const report = yield* at("report.docx")

      // The file system moves the change time for this too, and the bytes are as they were.
      yield* fs.chmod(`${root}/report.docx`, 0o600)
      assert.deepStrictEqual((yield* reading(root, unchanged(passLater(root)))).read, ["report.docx"])
      assert.deepStrictEqual((yield* reading(root, unchanged(passLater(root)))).read, [])

      yield* move(root, "report.docx", "archive/report.docx")
      const moved = yield* reading(root, passLater(root))
      assert.deepStrictEqual(moved.read, ["archive/report.docx"])
      assert.strictEqual(moved.result.moved, 1)
      assert.deepStrictEqual((yield* reading(root, unchanged(passLater(root)))).read, [])

      // One row, at the path the file has now: how it looks, its content, and the Lake's file.
      const rows = yield* remembered
      assert.deepStrictEqual([...rows.keys()], ["archive/report.docx"])
      const row = rows.get("archive/report.docx")
      assert.deepStrictEqual(row?.look, yield* look(`${root}/archive/report.docx`))
      assert.deepStrictEqual([row?.contentId, row?.fileId], [sha256("a report"), report?.id])
      // And when it was created: with the inode number, what tells a moved file (MAR-182).
      const stats = yield* Effect.promise(() => lstat(`${root}/archive/report.docx`, { bigint: true }))
      assert.strictEqual(row?.born, stats.birthtimeNs)

      // A file that is gone leaves no row.
      yield* fs.remove(`${root}/archive/report.docx`)
      yield* passLater(root)
      assert.deepStrictEqual([...(yield* remembered).keys()], [])
    }))

  withFolder("still knows a file it left for a later pass or couldn't read, when it looks as it did", (root) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      yield* write(root, "notes.md", "# Notes")
      yield* write(root, "private/diary.md", "diary")
      yield* passLater(root)

      // A pass that takes both for written a moment ago, and one that can't open the folder of one.
      assert.strictEqual((yield* unchanged(passTooSoon(root))).notSettled.length, 2)
      yield* fs.chmod(`${root}/private`, 0o000)
      yield* unchanged(passLater(root)).pipe(Effect.ensuring(Effect.ignore(fs.chmod(`${root}/private`, 0o700))))
      assert.deepStrictEqual((yield* reading(root, unchanged(passLater(root)))).read, [])
    }))

  withFolder("reads every file once when what it remembers is lost or can't be used, and changes nothing", (root, _, record) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      yield* write(root, "notes.md", "# Notes")
      yield* write(root, "film.mp4", "a film")
      // One run of the server, which opens the file with what it remembers anew: two passes, and
      // the files each read.
      const run = Effect.gen(function*() {
        const first = yield* reading(root, passLater(root))
        const second = yield* reading(root, unchanged(passLater(root)))
        return [first.read, second.read]
      }).pipe(Effect.provide(WatchedFiles.layer(record)))
      assert.deepStrictEqual(yield* run, [["film.mp4", "notes.md"], []])
      const recorded = yield* files
      assert.deepStrictEqual(yield* run, [[], []])

      yield* fs.remove(record)
      assert.deepStrictEqual(yield* unchanged(run), [["film.mp4", "notes.md"], []])
      yield* fs.writeFileString(record, "not what the server wrote")
      const { lines, result } = yield* logged(unchanged(run))
      assert.deepStrictEqual(result, [["film.mp4", "notes.md"], []])
      assert.include(lines.join("\n"), "watched-files.sqlite, can't be used")
      assert.notInclude(lines.join("\n"), record)
      assert.deepStrictEqual(yield* files, recorded)
    }))

  withFolder("reads a file again when the blob store no longer has its bytes", (root) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const blobs = yield* BlobStore
      yield* write(root, "notes.md", "# Notes")
      yield* passLater(root)
      yield* fs.remove(blobs.pathOf(sha256("# Notes")) ?? "")

      const { lines, result } = yield* logged(reading(root, unchanged(passLater(root))))
      assert.deepStrictEqual(result.read, ["notes.md"])
      assert.include(lines.join("\n"), "read 1 file: 1 whose bytes the blob store lacks.")
      assert.strictEqual(yield* blob(sha256("# Notes")), "# Notes")
    }))

  withFolder("remembers the files of each folder apart, though their paths are the same", (parent) =>
    Effect.gen(function*() {
      const [archive, inbox] = [`${parent}/Archive`, `${parent}/Inbox`]
      yield* write(archive, "notes/a.md", "in the archive")
      yield* write(inbox, "notes/a.md", "in the inbox")
      yield* passLater(archive)
      yield* passLater(inbox)
      assert.deepStrictEqual((yield* reading(archive, unchanged(passLater(archive)))).read, [])
      assert.deepStrictEqual((yield* reading(inbox, unchanged(passLater(inbox)))).read, [])
    }))

  withRenamedFolder("knows the files of a folder that was renamed without reading them", (parent) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      yield* write(`${parent}/Archive`, "notes/a.md", "in the archive")
      yield* passLater(`${parent}/Archive`)
      yield* fs.rename(`${parent}/Archive`, `${parent}/Old archive`)
      assert.deepStrictEqual((yield* reading(`${parent}/Old archive`, unchanged(passLater(`${parent}/Old archive`)))).read, [])
    }))

  withFolder("changes nothing when the folder itself can't be read", (parent) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const root = `${parent}/disk`
      yield* write(root, "notes.md", "# Notes")
      yield* pass(root)
      // As when the disk with the folder isn't plugged in.
      yield* fs.remove(root, { recursive: true })
      const error = yield* unchanged(Effect.flip(pass(root)))
      assert.strictEqual(error.reason, "It isn't there.")
      assert.isDefined(yield* at("notes.md"))
    }))

  withFolder("takes another folder for another object, and leaves the files of the first as they are", (parent, list) =>
    Effect.gen(function*() {
      const [archive, inbox] = [`${parent}/Archive`, `${parent}/Inbox`]
      yield* write(archive, "notes/a.md", "in the archive")
      yield* write(archive, "only-here.md", "only in the archive")
      yield* write(inbox, "notes/a.md", "in the inbox")
      yield* pass(archive)
      const before = yield* files

      // Another folder: the same path there is another file, and nothing
      // of the first folder is gone or gets a version.
      const result = yield* pass(inbox)
      assert.deepStrictEqual(result, { inFolder: 1, recorded: 1, moved: 0, newVersions: 0, gone: 0, notRead: [], notSettled: [], left: [] })
      assert.deepStrictEqual((yield* folders).map((folder) => folder.name), ["Archive", "Inbox"])
      const [first, second] = (yield* folders).map((folder) => folder.id)
      const after = yield* files
      assert.deepStrictEqual(after.filter((file) => file.folderId === first), before)
      assert.deepStrictEqual(
        after.filter((file) => file.folderId === second).map((file) => [file.path, file.version?.contentId]),
        [["notes/a.md", sha256("in the inbox")]]
      )

      // Back at the first folder, and again at the second: each is the folder it was. The list
      // isn't written for it: the passes of two watched folders take turns.
      yield* unchanged(pass(inbox))
      yield* unchanged(pass(archive))
      assert.deepStrictEqual((yield* listIn(list)).map((entry) => entry.folderId), [first, second])
      yield* unchanged(pass(inbox))
      assert.deepStrictEqual((yield* listIn(list)).map((entry) => entry.folderId), [first, second])
    }))

  withRenamedFolder("knows a folder again when it is renamed, even onto the path another folder had", (parent, list) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const [archive, inbox] = [`${parent}/Archive`, `${parent}/Inbox`]
      yield* write(archive, "notes/a.md", "in the archive")
      yield* write(inbox, "notes/a.md", "in the inbox")
      yield* pass(archive)
      yield* pass(inbox)
      const before = yield* files
      const archiveId = (yield* folders).find((folder) => folder.name === "Archive")?.id

      // The same directory at another path: the same folder, with the same files. The object keeps
      // the name it had. A list that can't be written fails this pass too.
      yield* fs.rename(archive, `${parent}/Old archive`)
      yield* fs.makeDirectory(`${list}.new`)
      const error = yield* unchanged(Effect.flip(pass(`${parent}/Old archive`)))
      assert.include(error.reason, "can't be written")
      yield* fs.remove(`${list}.new`, { recursive: true })
      const renamed = yield* unchanged(logged(pass(`${parent}/Old archive`)))
      assert.include(renamed.lines.join("\n"), `folder ${archiveId} moved.`)
      assert.notInclude(renamed.lines.join("\n"), parent)
      // Now at the path the other folder had: still itself, so its files aren't taken for new
      // versions of the other folder's files.
      yield* fs.remove(inbox, { recursive: true })
      yield* fs.rename(`${parent}/Old archive`, inbox)
      yield* unchanged(pass(inbox))
      yield* unchanged(pass(inbox))
      assert.deepStrictEqual((yield* folders).map((folder) => folder.name), ["Archive", "Inbox"])
      assert.deepStrictEqual(yield* files, before)

      // Two folders were at this path, and the renamed one was there last. Another directory
      // there now is taken for that one: its file becomes that folder's file.
      yield* fs.remove(inbox, { recursive: true })
      yield* write(inbox, "notes/a.md", "restored")
      yield* pass(inbox)
      const [first] = yield* folders
      assert.deepStrictEqual(
        (yield* files).filter((file) => file.version?.contentId === sha256("restored")).map((file) => file.folderId),
        [first?.id ?? null]
      )
    }))

  withFolder("takes another directory at a watched path for the same folder, as one restored from a backup", (parent) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const root = `${parent}/Archive`
      yield* write(root, "notes.md", "# Notes")
      yield* write(root, "old.md", "old")
      yield* pass(root)
      const notes = yield* at("notes.md")

      yield* fs.remove(root, { recursive: true })
      yield* write(root, "notes.md", "# Notes")
      yield* write(root, "old.md", "old, edited")
      const { lines, result } = yield* logged(pass(root))
      assert.deepStrictEqual(result, { inFolder: 2, recorded: 0, moved: 0, newVersions: 1, gone: 0, notRead: [], notSettled: [], left: [] })
      // The log says so: it may be another folder put in its place.
      assert.include(lines.join("\n"), `another directory replaced folder ${notes?.folderId}`)
      assert.notInclude(lines.join("\n"), root)
      assert.strictEqual((yield* folders).length, 1)
      assert.strictEqual((yield* at("notes.md"))?.id, notes?.id)
    }))

  withFolder("makes no pass when its list of watched folders can't be read, is lost, or is behind the Lake", (root, list) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      yield* write(root, "notes.md", "# Notes")
      yield* pass(root)
      const [folder] = yield* folders
      const names = `doesn't name ${JSON.stringify(folder?.name)} (${folder?.id}), which the Lake has files in`
      // Without the list the folder would be taken for a new one, and its file recorded again.
      yield* fs.writeFileString(list, "not the list")
      const damaged = yield* unchanged(Effect.flip(pass(root)))
      assert.include(damaged.reason, "can't be read")
      yield* fs.remove(list)
      const lacking = yield* unchanged(Effect.flip(pass(root)))
      assert.include(lacking.reason, names)
      // The log is told the same without the folder's name and without the place of the list.
      assert.strictEqual(lacking.logged?.includes(`watched-folders.json, doesn't name ${folder?.id}, which the Lake`), true)
      assert.notInclude(lacking.logged ?? "", folder?.name ?? "-")
      assert.notInclude(lacking.logged ?? "", list)
      // As after a power cut that lost the list's last writing.
      yield* fs.writeFileString(list, JSON.stringify({ folders: [] }))
      assert.include((yield* unchanged(Effect.flip(pass(root)))).reason, names)
      // Written again by hand, with the ID of something that is no folder: it stays as written,
      // for whoever wrote it to put right.
      const notes = yield* at("notes.md")
      const wrong = JSON.stringify({ folders: [{ folderId: notes?.id, path: root, directory: null }] })
      yield* fs.writeFileString(list, wrong)
      assert.include((yield* unchanged(Effect.flip(pass(root)))).reason, names)
      assert.strictEqual(yield* fs.readFileString(list), wrong)
    }))

  withFolder("takes a list written by hand, however the folder's path is spelled in it", (parent, list) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const root = `${parent}/Archive`
      yield* write(root, "notes.md", "# Notes")
      yield* pass(root)
      const [folder] = yield* folders
      yield* fs.symlink(root, `${parent}/link`)
      // With a slash at its end, and through a link.
      for (const path of [`${root}/`, `${parent}/link`]) {
        yield* fs.writeFileString(list, JSON.stringify({ folders: [{ folderId: folder?.id, path, directory: null }] }))
        yield* unchanged(pass(root))
        assert.strictEqual((yield* folders).length, 1)
      }
      // The folder watched through the link is the same folder too.
      yield* unchanged(pass(`${parent}/link`))
    }))

  withFolder("records no folder when its list of watched folders can't be written", (root, list) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      yield* write(root, "notes.md", "# Notes")
      // Something is in the way of the file the list is written to first.
      yield* fs.makeDirectory(`${list}.new`)
      const error = yield* unchanged(Effect.flip(pass(root)))
      assert.include(error.reason, "can't be written")
      // Once it can be written, the folder is recorded once.
      yield* fs.remove(`${list}.new`, { recursive: true })
      yield* pass(root)
      assert.strictEqual((yield* folders).length, 1)
    }))

  withFolder("forgets a folder the Lake no longer has, as after its history was replaced", (root, list) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      yield* write(root, "notes.md", "# Notes")
      const gone: Watched = { folderId: "0199e3a2-7c4b-7f3e-9a1d-2b5c8e4f6a10", path: root, directory: null }
      yield* fs.writeFileString(list, JSON.stringify({ folders: [gone] }))
      const result = yield* pass(root)
      assert.strictEqual(result.recorded, 1)
      const [folder] = yield* folders
      assert.include(yield* fs.readFileString(list), folder?.id ?? "no folder")
      assert.notInclude(yield* fs.readFileString(list), gone.folderId)
    }))

  withFolder("catches up when it starts, and again after each change in the folder", (root) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      yield* write(root, "notes.md", "# Notes")
      yield* watching(root, { quiet: Duration.millis(50), settle: Duration.millis(100), recheck: Duration.millis(200) })
      yield* eventually(Effect.map(at("notes.md"), (file) => file !== undefined))
      const notes = yield* at("notes.md")

      yield* move(root, "notes.md", "archive/notes.md")
      yield* eventually(Effect.map(at("archive/notes.md"), (file) => file?.id === notes?.id))
      yield* write(root, "archive/notes.md", "# Notes, edited")
      yield* eventually(Effect.map(at("archive/notes.md"), (file) => file?.version?.contentId === sha256("# Notes, edited")))
      yield* fs.remove(`${root}/archive/notes.md`)
      yield* eventually(Effect.map(files, (all) => all.length === 1 && all[0]?.gone === true))
    }).pipe(Effect.scoped))

  withFolder("makes a pass after a report of the file system, without waiting to look again", (root) =>
    Effect.gen(function*() {
      const looks: Array<number> = []
      yield* Effect.forkScoped(FolderWatch.watch(root, {
        quiet: Duration.millis(50),
        settle: Duration.millis(100),
        recheck: Duration.hours(1)
      }, {
        folderId: "-",
        pending: false,
        passed: (_, at) => Effect.sync(() => { looks.push(at) }),
        failed: () => Effect.void
      }))
      yield* eventually(Effect.sync(() => looks.length > 0))

      // A plain watch beside it says when the file system has reported anything at all: a report can be lost, so
      // the test makes another change until one gets through. That wait is the file system's, not the folder watch's.
      let reported = false
      yield* Effect.acquireRelease(
        Effect.sync(() => watchPlainly(root, { recursive: true }, () => { reported = true })),
        (plain) => Effect.sync(() => plain.close())
      )
      yield* Effect.sleep(Duration.millis(200))
      const before = looks.length
      for (let change = 1; change <= 35 && !reported; change++) {
        yield* write(root, "notes.md", `change ${change}`)
        yield* Effect.sleep(Duration.seconds(1))
      }
      assert.isTrue(reported, "the file system reported none of 35 changes in 35 seconds")
      yield* eventually(Effect.sync(() => looks.length > before))
    }).pipe(Effect.scoped))

  withFolder("takes up a change that the file system never reported", (root) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const silence = yield* Queue.unbounded<FileSystem.WatchEvent>()
      yield* watching(root, { quiet: Duration.millis(50), settle: Duration.millis(100), recheck: Duration.millis(200) }).pipe(
        reportedBy(silence)
      )
      yield* eventually(Effect.map(folders, (all) => all.length === 1))

      yield* write(root, "notes.md", "# Notes")
      yield* eventually(Effect.map(at("notes.md"), (file) => file !== undefined))
      yield* write(root, "notes.md", "# Notes, edited")
      yield* eventually(Effect.map(at("notes.md"), (file) => file?.version?.contentId === sha256("# Notes, edited")))
      yield* fs.remove(`${root}/notes.md`)
      yield* eventually(Effect.map(files, (all) => all.length === 1 && all[0]?.gone === true))
    }).pipe(Effect.scoped))

  withFolder("stores nothing while an update is under way, and takes up afterwards what changed meanwhile", (root) =>
    Effect.gen(function*() {
      const update = yield* updater
      const reports = yield* Queue.unbounded<FileSystem.WatchEvent>()
      yield* watching(root, { quiet: Duration.millis(50), settle: Duration.millis(100), recheck: Duration.millis(200) }).pipe(
        reportedBy(reports)
      )
      yield* eventually(Effect.map(folders, (all) => all.length === 1))

      update.pause()
      yield* write(root, "reported.md", "reported")
      yield* Queue.offer(reports, report("reported.md"))
      yield* write(root, "missed.md", "missed")
      yield* unchanged(Effect.sleep(Duration.seconds(1)))
      update.resume()
      yield* eventually(Effect.map(files, (all) => all.length === 2))
    }).pipe(Effect.scoped))

  // macOS asks whether the server may open a folder, and the question can be answered at any time.
  withFolder("stores nothing when the folder opens while an update is under way", (root) =>
    Effect.gen(function*() {
      const update = yield* updater
      let asked = 0
      let isOpen = false
      const ask = (_path: string, depth?: number) =>
        Effect.gen(function*() {
          // The watch has started, and its first pass asks again.
          if (depth !== 1 || ++asked === 1) return
          while (!isOpen) yield* Effect.sleep(Duration.millis(10))
        })
      yield* write(root, "notes.md", "# Notes")
      yield* watching(root, { quiet: Duration.millis(50), settle: Duration.millis(100), recheck: Duration.millis(200) }).pipe(
        Effect.provideService(FolderAccess, { ask, patience: Duration.minutes(1) })
      )
      yield* eventually(Effect.sync(() => asked === 2))
      update.pause()
      isOpen = true
      yield* unchanged(Effect.sleep(Duration.seconds(1)))
      update.resume()
      yield* eventually(Effect.map(files, (all) => all.length === 1))
    }).pipe(Effect.scoped))

  // A program that saves a file by taking the old one away and writing it anew, or by renaming the old one first. The
  // file system reported none of it yet, so the folder looks quiet.
  withFolder("leaves a file that left its place a moment ago, which a program may be about to put back", (root) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const inTheMiddle = FolderWatch.passOver(root, { settle: Duration.zero, quiet: Duration.hours(1) })
      yield* write(root, "text/report.docx", "a report")
      yield* write(root, "text/notes.md", "# Notes")
      yield* write(root, "old/film.mp4", "a film")
      yield* pass(root)
      const before = [yield* at("text/report.docx"), yield* at("text/notes.md"), yield* at("old/film.mp4")]

      yield* fs.remove(`${root}/text/report.docx`)
      yield* move(root, "text/notes.md", "text/notes.md.bak")
      yield* fs.remove(`${root}/old`, { recursive: true })
      const early = yield* unchanged(inTheMiddle)
      assert.deepStrictEqual(
        early.left.map(({ id, path, place, there }) => ({ id, place, path, there })),
        [
          { id: before[2]?.id, place: "old/film.mp4", path: "old/film.mp4", there: false },
          { id: before[1]?.id, place: "text/notes.md", path: "text/notes.md.bak", there: true },
          { id: before[0]?.id, place: "text/report.docx", path: "text/report.docx", there: false }
        ]
      )
      // They are not files that something still writes.
      assert.deepStrictEqual(early.notSettled, [])
      assert.deepStrictEqual([yield* at("text/report.docx"), yield* at("text/notes.md"), yield* at("old/film.mp4")], before)

      // The save ends: the same objects, each with a new version. The film was not put back.
      yield* write(root, "text/report.docx", "a report, saved")
      yield* write(root, "text/notes.md", "# Notes, saved")
      yield* fs.remove(`${root}/text/notes.md.bak`)
      const result = yield* pass(root)
      assert.deepStrictEqual(result, { inFolder: 2, recorded: 0, moved: 0, newVersions: 2, gone: 1, notRead: [], notSettled: [], left: [] })
      assert.strictEqual((yield* at("text/report.docx"))?.id, before[0]?.id)
      assert.strictEqual((yield* at("text/notes.md"))?.id, before[1]?.id)
    }))

  // A disk whose clock is ahead, or that keeps no times for the directory, can't tell when a file left its place, and
  // must not keep the Lake from saying so.
  for (const [disk, times] of [["ahead of the server's clock", 3_600_000], ["unknown", 0]] as const) {
    withFolder(`takes a file for gone at the second pass where the times of its directory are ${disk}`, (root) =>
      Effect.gen(function*() {
        const fs = yield* FileSystem.FileSystem
        yield* write(root, "notes.md", "# Notes")
        yield* pass(root)
        yield* fs.remove(`${root}/notes.md`)
        // As the disk of an exFAT volume gives them for its topmost directory, or one whose clock is an hour ahead.
        const { stat } = plainFs
        const spy = vi.spyOn(plainFs, "stat").mockImplementation((async (path: string, options?: object) => {
          const stats = await stat(path, options)
          if (path !== root || options !== undefined) return stats
          const time = times === 0 ? 0 : Date.now() + times
          return Object.assign(stats, { mtimeMs: time, ctimeMs: time })
        }) as typeof stat)
        syncBuiltinESMExports()
        yield* Effect.addFinalizer(() =>
          Effect.sync(() => {
            spy.mockRestore()
            syncBuiltinESMExports()
          })
        )
        const asked = { settle: Duration.zero, quiet: Duration.millis(200) }
        const first = yield* FolderWatch.passOver(root, asked)
        assert.deepStrictEqual([first.gone, first.left.map(({ path }) => path)], [0, ["notes.md"]])
        yield* Effect.sleep(asked.quiet)
        const second = yield* FolderWatch.passOver(root, { ...asked, left: first.left })
        assert.deepStrictEqual([second.gone, second.left], [1, []])
      }).pipe(Effect.scoped))
  }

  // A pass that takes nothing for old that happened in the last hour, as all of these tests did: only what it is handed
  // of the pass before can tell it that a file has been away for longer.
  const withinTheHour = (root: string, left: ReadonlyArray<FolderWatch.Away> = []) =>
    FolderWatch.passOver(root, { settle: Duration.zero, quiet: Duration.hours(1), left })
  // What the watch hands the next pass of the files a pass left, when that one comes an hour later.
  const anHourLater = (left: ReadonlyArray<FolderWatch.Away>) => left.map((away) => ({ ...away, since: away.since - 3_600_000 }))

  withFolder("waits anew for a renamed file that went on from its new name", (root) =>
    Effect.gen(function*() {
      yield* write(root, "draft.md", "the draft")
      yield* pass(root)
      const draft = yield* at("draft.md")

      yield* move(root, "draft.md", "report.md")
      const first = yield* unchanged(withinTheHour(root))
      assert.deepStrictEqual(first.left.map(({ path }) => path), ["report.md"])
      // It left that name a moment ago, however long it has been away from its place.
      yield* move(root, "report.md", "report of 2026.md")
      const second = yield* unchanged(withinTheHour(root, anHourLater(first.left)))
      assert.deepStrictEqual(second.left.map(({ path, place }) => [place, path]), [["draft.md", "report of 2026.md"]])

      const third = yield* withinTheHour(root, anHourLater(second.left))
      assert.deepStrictEqual([third.moved, third.left], [1, []])
      assert.deepStrictEqual((yield* files).map((file) => [file.id, file.path]), [[draft?.id ?? "", "report of 2026.md"]])
    }))

  withFolder("records at once that a name is only spelled differently", (root) =>
    Effect.gen(function*() {
      yield* write(root, "Report.md", "a report")
      yield* pass(root)
      const report = yield* at("Report.md")
      yield* move(root, "Report.md", "report.md")
      const result = yield* withinTheHour(root)
      assert.deepStrictEqual([result.moved, result.left], [1, []])
      assert.strictEqual((yield* at("report.md"))?.id, report?.id)
    }))

  withFolder("leaves a file that came to its path a moment ago, which a program may keep there for a moment only", (root) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      yield* write(root, "film.mp4", "a film")
      yield* pass(root)
      const film = yield* at("film.mp4")
      yield* fs.remove(`${root}/film.mp4`)
      yield* pass(root)

      // One that is new in the folder, and one that is back in it.
      yield* write(root, "notes.md~", "# Notes")
      yield* write(root, "film.mp4", "a film")
      const result = yield* unchanged(withinTheHour(root))
      assert.deepStrictEqual([result.notSettled.map(({ path }) => path), result.left], [["film.mp4", "notes.md~"], []])

      const later = yield* pass(root)
      assert.deepStrictEqual([later.recorded, later.moved], [1, 1])
      assert.strictEqual((yield* at("film.mp4"))?.id, film?.id)
    }))

  // A pass that made its changes and failed after that leaves the watch with the older list.
  withFolder("takes no file for one that went to the place of another", (root) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      yield* write(root, "draft.md", "the draft")
      yield* write(root, "report.md", "a report")
      yield* pass(root)
      const [draft, report] = [yield* at("draft.md"), yield* at("report.md")]
      yield* fs.remove(`${root}/draft.md`)

      const result = yield* FolderWatch.passOver(root, {
        settle: Duration.zero,
        quiet: Duration.zero,
        left: [{ id: draft?.id ?? "", place: "draft.md", path: "report.md", there: true, since: 0 }]
      })
      assert.deepStrictEqual([result.gone, result.moved, result.notRead], [1, 0, []])
      const gone = new Map((yield* files).map((file) => [file.id, file.gone]))
      assert.deepStrictEqual([gone.get(draft?.id ?? ""), gone.get(report?.id ?? "")], [true, false])
    }))

  withFolder("lists a renamed file whose new name the Lake refuses, and records what else changed", (root) =>
    Effect.gen(function*() {
      const blobs = yield* BlobStore
      const lake = yield* Effect.context<Provided>()
      yield* write(root, "draft.md", "the draft")
      yield* write(root, "notes.md", "# Notes")
      yield* pass(root)
      const [folder] = yield* folders
      const draft = yield* at("draft.md")
      yield* move(root, "draft.md", "report.md")
      const first = yield* unchanged(withinTheHour(root))
      yield* write(root, "report.md", "the draft, edited")
      yield* write(root, "notes.md", "# Notes, edited")

      // While the pass reads the folder, something else records a file at the new name.
      const version = { contentId: sha256("another"), size: 7, modifiedAt: "2026-12-01T08:00:00Z" }
      const meanwhile = Files.record({ placement: { folderId: folder?.id ?? "", path: "report.md" }, version }).pipe(
        Effect.provideContext(lake),
        Effect.orDie
      )
      const taking = BlobStore.of({
        ...blobs,
        put: (source, listed, op) =>
          Effect.andThen(source === `${root}/report.md` ? meanwhile : Effect.void, blobs.put(source, listed, op))
      })
      const result = yield* withinTheHour(root, anHourLater(first.left)).pipe(Effect.provideService(BlobStore, taking))

      assert.deepStrictEqual([result.moved, result.newVersions, result.notRead.map(({ path }) => path)], [0, 1, ["report.md"]])
      assert.strictEqual((yield* at("notes.md"))?.version?.contentId, sha256("# Notes, edited"))
      // The file the Lake couldn't move is as it was: the new bytes aren't at its place.
      assert.deepStrictEqual(yield* at("draft.md"), draft)
    }))

  // The folder watch with the reports the test makes, and what each of its passes found, once the first is over.
  const looking = Effect.fnUntraced(function*(root: string, options: FolderWatch.Options, resumed = false) {
    const reports = yield* Queue.unbounded<FileSystem.WatchEvent>()
    const looks: Array<FolderWatch.PassResult> = []
    const problems: Array<string> = []
    yield* Effect.forkScoped(
      FolderWatch.watch(root, options, {
        folderId: "-",
        pending: false,
        passed: (result) => Effect.sync(() => { looks.push(result) }),
        failed: (reason) => Effect.sync(() => { problems.push(reason) })
      }, resumed).pipe(reportedBy(reports))
    )
    const reported = (...paths: ReadonlyArray<string>) => Queue.offerAll(reports, paths.map(report))
    // Waits for a pass that left the file it saw at this path, because it can't tell yet that the file stays there.
    const held = (path: string) =>
      eventually(Effect.sync(() => looks.some(({ left }) => left.some((away) => away.there && away.path === path))))
    // The Lake has the files before the pass that recorded them is over.
    yield* eventually(Effect.sync(() => looks.length > 0))
    return { looks, problems, reported, held }
  })
  // By its times the directory changes all the time, whatever changes in it: they can't tell when a file left it.
  const alwaysChanging = Effect.fnUntraced(function*(directory: string) {
    const fs = yield* FileSystem.FileSystem
    const inAnHour = (yield* Clock.currentTimeMillis) / 1000 + 3_600
    yield* fs.utimes(directory, inAnHour, inAnHour)
  })
  // A program that writes a hidden file anew all the time, which the folder watch gets no report of: the times of the
  // directory it is in are always of a moment ago.
  const hiddenRewritten = (root: string, directory: string) =>
    Effect.forkScoped(
      write(root, `${directory}/.state.tmp`, "state").pipe(
        Effect.andThen(move(root, `${directory}/.state.tmp`, `${directory}/.state`)),
        Effect.orDie,
        // A write that has begun ends before the test's folder is removed.
        Effect.uninterruptible,
        Effect.repeat(Schedule.spaced(Duration.millis(40)))
      )
    )
  // A file that was written long before the test.
  const writeOld = Effect.fnUntraced(function*(root: string, file: string, text: string) {
    const fs = yield* FileSystem.FileSystem
    yield* write(root, file, text)
    const anHourAgo = (yield* Clock.currentTimeMillis) / 1000 - 3_600
    yield* fs.utimes(`${root}/${file}`, anHourAgo, anHourAgo)
  })

  withFolder("keeps a renamed file the same when it is saved before the rename is recorded", (root) =>
    Effect.gen(function*() {
      yield* writeOld(root, "text/draft.md", "the draft")
      const { held, reported } = yield* looking(root, {
        quiet: Duration.millis(500),
        settle: Duration.millis(500),
        recheck: Duration.hours(1)
      })
      const draft = yield* at("text/draft.md")

      yield* move(root, "text/draft.md", "text/report.md")
      yield* alwaysChanging(`${root}/text`)
      yield* reported("text/draft.md", "text/report.md")
      yield* held("text/report.md")
      yield* write(root, "text/report.md", "the draft, edited")
      yield* reported("text/report.md")

      yield* eventually(Effect.map(at("text/report.md"), (file) => file?.version?.contentId === sha256("the draft, edited")))
      assert.deepStrictEqual((yield* files).map((file) => file.id), [draft?.id])
    }).pipe(Effect.scoped))

  withFolder("knows a renamed file over a pass that fails and over an update, when it is saved meanwhile", (parent) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const update = yield* updater
      const root = `${parent}/folder`
      yield* writeOld(root, "text/draft.md", "the draft")
      const { held, problems, reported } = yield* looking(root, {
        quiet: Duration.millis(500),
        settle: Duration.millis(500),
        retry: Duration.millis(200),
        recheck: Duration.hours(1)
      })
      const draft = yield* at("text/draft.md")

      yield* move(root, "text/draft.md", "text/report.md")
      yield* alwaysChanging(`${root}/text`)
      yield* reported("text/draft.md", "text/report.md")
      yield* held("text/report.md")
      // The folder is away for the next pass, and an update puts off those that follow.
      yield* fs.rename(root, `${parent}/away`)
      yield* reported("text")
      yield* eventually(Effect.sync(() => problems.length > 0))
      update.pause()
      yield* fs.rename(`${parent}/away`, root)
      yield* write(root, "text/report.md", "the draft, edited")
      yield* unchanged(Effect.sleep(Duration.seconds(1)))
      update.resume()

      yield* eventually(Effect.map(at("text/report.md"), (file) => file?.version?.contentId === sha256("the draft, edited")))
      assert.deepStrictEqual((yield* files).map((file) => file.id), [draft?.id])
    }).pipe(Effect.scoped))

  withFolder("offers a file renamed to a known kind while the server was off, when the first pass couldn't tell yet", (root) =>
    Effect.gen(function*() {
      yield* writeOld(root, "text/bell.bin", "fictional recording bytes")
      yield* pass(root)
      const bell = yield* at("text/bell.bin")
      yield* move(root, "text/bell.bin", "text/bell.wav")
      yield* alwaysChanging(`${root}/text`)

      const offered: Array<Registration> = []
      const { looks } = yield* looking(root, { quiet: Duration.millis(200), settle: Duration.millis(200), recheck: Duration.hours(1) }, true).pipe(
        Effect.provideService(FolderWatch.PipelineHandoff, (version) => Effect.sync(() => { offered.push(version) }))
      )
      assert.deepStrictEqual([looks[0]?.moved, looks[0]?.left.map(({ path }) => path)], [0, ["text/bell.wav"]])
      yield* eventually(Effect.sync(() => looks.length > 1))
      assert.strictEqual((yield* at("text/bell.wav"))?.id, bell?.id)
      assert.deepStrictEqual(offered.map(({ fileId, contentId, mediaCandidate }) => ({ fileId, contentId, mediaCandidate })), [
        { fileId: bell?.id ?? "", contentId: sha256("fictional recording bytes"), mediaCandidate: true }
      ])
    }).pipe(Effect.scoped))

  withFolder("records a deletion and a move though a hidden file beside them is written all the time", (root) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      yield* writeOld(root, "text/old.md", "old")
      yield* writeOld(root, "text/moved.md", "moved")
      const { reported } = yield* looking(root, { quiet: Duration.millis(300), settle: Duration.millis(300), recheck: Duration.hours(1) })
      const [old, moved] = [yield* at("text/old.md"), yield* at("text/moved.md")]

      yield* hiddenRewritten(root, "text")
      yield* fs.remove(`${root}/text/old.md`)
      yield* move(root, "text/moved.md", "archive/moved.md")
      yield* reported("text/old.md", "text/moved.md", "archive/moved.md")
      yield* eventually(Effect.map(at("archive/moved.md"), (file) => file?.id === moved?.id))
      yield* eventually(Effect.map(files, (all) => all.find((file) => file.id === old?.id)?.gone === true))
      assert.strictEqual((yield* files).length, 2)
    }).pipe(Effect.scoped))

  withFolder("changes nothing while an empty folder is at the folder's place, as when its disk is taken out", (parent) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const [root, away] = [`${parent}/disk`, `${parent}/taken out`]
      yield* writeOld(root, "notes.md", "# Notes")
      yield* writeOld(root, "old.md", "old")
      const { problems } = yield* looking(root, {
        quiet: Duration.millis(50),
        settle: Duration.millis(100),
        retry: Duration.millis(100),
        recheck: Duration.millis(100)
      })
      const before = yield* files

      yield* fs.rename(root, away)
      yield* fs.makeDirectory(root)
      yield* eventually(Effect.sync(() => problems.length >= 3))
      assert.include(problems, "An empty folder is at its place.")
      assert.deepStrictEqual(yield* files, before)

      // The disk is back, with a file that was edited meanwhile.
      yield* write(away, "notes.md", "# Notes, edited")
      yield* fs.remove(root, { recursive: true })
      yield* fs.rename(away, root)
      yield* eventually(Effect.map(at("notes.md"), (file) => file?.version?.contentId === sha256("# Notes, edited")))
      assert.deepStrictEqual((yield* files).map((file) => [file.id, file.gone]), before.map((file) => [file.id, false]))

      // A person emptied the folder by making it anew: a file in it says that it is the folder.
      yield* fs.remove(root, { recursive: true })
      const count = problems.length
      yield* fs.makeDirectory(root)
      yield* eventually(Effect.sync(() => problems.length > count + 2))
      yield* write(root, "new.md", "new")
      yield* eventually(Effect.map(files, (all) => all.length === 3 && all.filter((file) => file.gone).length === 2))
    }).pipe(Effect.scoped))

  // A file moved from a directory the pass has listed already to one it lists later is found in both.
  withFolder("keeps a file the same that is moved while a pass looks at the folder", (root) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const blobs = yield* BlobStore
      yield* writeOld(root, "from/notes.md", "# Notes")
      yield* passLater(root)
      const notes = yield* at("from/notes.md")

      // Listed in both places, and gone from the first once the pass reads the second.
      yield* writeOld(root, "to/notes.md", "# Notes")
      const moving = BlobStore.of({
        ...blobs,
        put: (source, listed, op) =>
          Effect.andThen(
            source === `${root}/to/notes.md` ? Effect.ignore(fs.remove(`${root}/from/notes.md`)) : Effect.void,
            blobs.put(source, listed, op)
          )
      })
      yield* passLater(root).pipe(Effect.provideService(BlobStore, moving))
      yield* passLater(root)
      assert.deepStrictEqual((yield* files).map((file) => [file.id, file.path, file.gone]), [[notes?.id ?? "", "to/notes.md", false]])
    }))

  withFolder("looks at a folder that is never quiet, and keeps every file the same", (root) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      for (const name of ["edited", "renamed", "deleted", "log"]) yield* writeOld(root, `text/${name}.md`, name)
      const recheck = Duration.millis(1_000)
      const { looks, reported } = yield* looking(root, { quiet: Duration.millis(300), settle: Duration.millis(500), recheck })
      const before = new Map((yield* files).map((file) => [file.path, file.id]))

      // A program replaces a file so often that the folder is never quiet.
      let saves = 0
      yield* Effect.forkScoped(
        Effect.suspend(() => write(root, "text/log.md.new", `log ${++saves}`)).pipe(
          Effect.andThen(move(root, "text/log.md.new", "text/log.md")),
          Effect.andThen(reported("text/log.md.new", "text/log.md")),
          Effect.orDie,
          Effect.repeat(Schedule.spaced(Duration.millis(100)))
        )
      )
      const [started, passes] = [yield* Clock.currentTimeMillis, looks.length]
      yield* write(root, "text/new.md", "new")
      yield* write(root, "text/edited.md", "edited again")
      yield* move(root, "text/renamed.md", "text/new name.md")
      yield* fs.remove(`${root}/text/deleted.md`)
      yield* reported("text/new.md", "text/edited.md", "text/renamed.md", "text/new name.md", "text/deleted.md")

      yield* eventually(Effect.map(files, (all) => {
        const now = new Map(all.map((file) => [file.path, file]))
        return now.get("text/new.md") !== undefined && now.get("text/deleted.md")?.gone === true &&
          now.get("text/edited.md")?.version?.contentId === sha256("edited again") &&
          now.get("text/new name.md")?.gone === false
      }))
      const after = new Map((yield* files).map((file) => [file.path, file.id]))
      assert.strictEqual(after.get("text/edited.md"), before.get("text/edited.md"))
      assert.strictEqual(after.get("text/new name.md"), before.get("text/renamed.md"))
      // The file that is replaced all the time stays the file it was, and what it is written as first is no file.
      assert.strictEqual(after.get("text/log.md"), before.get("text/log.md"))
      assert.strictEqual((yield* files).length, 5)
      // One look for each time the folder watch looks again though nothing was reported, and no more.
      const elapsed = (yield* Clock.currentTimeMillis) - started
      assert.isAtMost(looks.length - passes, Math.ceil(elapsed / Duration.toMillis(recheck)) + 1)
    }).pipe(Effect.scoped))

  withFolder("writes the line of its storage check for a look that a report brought, and not for one nobody asked for", (root) =>
    Effect.gen(function*() {
      const written: Array<string> = []
      const spy = vi.spyOn(process.stderr, "write").mockImplementation((chunk: string | Uint8Array) => {
        written.push(String(chunk))
        return true
      })
      yield* Effect.addFinalizer(() => Effect.sync(() => spy.mockRestore()))
      const checks = () => written.filter((line) => line.includes("WATCH_STORAGE_CHECK") && line.includes("\"scan\"")).length
      const { looks, reported } = yield* looking(root, {
        quiet: Duration.millis(50),
        settle: Duration.millis(50),
        recheck: Duration.millis(50)
      })
      yield* eventually(Effect.sync(() => looks.length >= 5))
      assert.strictEqual(checks(), 1)
      yield* reported("notes.md")
      yield* eventually(Effect.sync(() => checks() === 2))
      const before = looks.length
      yield* eventually(Effect.sync(() => looks.length >= before + 3))
      assert.strictEqual(checks(), 2)
    }).pipe(Effect.scoped))

  withFolder("never takes a file for gone that a program saves all the time by deleting it first", (root) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      yield* writeOld(root, "report.docx", "a report")
      const { looks } = yield* looking(root, {
        quiet: Duration.seconds(1),
        settle: Duration.millis(400),
        recheck: Duration.millis(100)
      })
      const recorded = yield* at("report.docx")

      // At every look the report happens to have been away for less than half a second, though it is there between two.
      for (let save = 1; save <= 4; save++) {
        yield* Effect.sleep(Duration.millis(700))
        yield* fs.remove(`${root}/report.docx`)
        const before = looks.length
        yield* eventually(Effect.sync(() => looks.length > before))
        yield* write(root, "report.docx", `a report, saved ${save} times`)
      }
      assert.isTrue(looks.some((look) => look.left.length > 0), "no look came while the report was away")
      yield* eventually(Effect.map(at("report.docx"), (file) => file?.version?.contentId === sha256("a report, saved 4 times")))
      assert.deepStrictEqual((yield* files).map((file) => file.id), [recorded?.id])
    }).pipe(Effect.scoped))

  withFolder("records a file that is written slowly once, when it is finished", (root) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const blobs = yield* BlobStore
      const lines: Array<string> = []
      const log = Logger.layer([Logger.make((options) => lines.push(String(options.message)))])
      const reports = yield* Queue.unbounded<FileSystem.WatchEvent>()
      yield* watching(root, { quiet: Duration.millis(50), settle: Duration.millis(500) }).pipe(
        reportedBy(reports),
        Effect.provide(log)
      )

      // As a download is written: through one open file, for a second, a part every 80
      // milliseconds. That is longer between two parts than the folder has to be quiet, so a pass
      // comes in the middle, and never so long that the file is settled.
      const parts = Array.from({ length: 12 }, (_, index) => `part ${index + 1} of 12\n`)
      yield* Effect.scoped(Effect.gen(function*() {
        const file = yield* fs.open(`${root}/download.mp4`, { flag: "w" })
        // The one report of it: that the file is there. The file system says nothing of the parts.
        yield* Queue.offer(reports, report("download.mp4"))
        for (const part of parts) {
          yield* file.writeAll(new TextEncoder().encode(part))
          yield* Effect.sleep(Duration.millis(80))
        }
        assert.isUndefined(yield* at("download.mp4"))
      }))

      yield* eventually(Effect.map(at("download.mp4"), (file) => file !== undefined))
      const whole = sha256(parts.join(""))
      assert.strictEqual((yield* at("download.mp4"))?.version?.contentId, whole)
      // One version: the bytes of a version are in the blob store before the Lake records it, and
      // the blob store has the whole file's bytes and no others.
      assert.deepStrictEqual((yield* fs.readDirectory(blobs.directory)).sort(), ["incoming", whole.slice("sha256:".length)].sort())
      // The log told of it once while it was being written, and not as something it couldn't read, and never by its name.
      assert.strictEqual(lines.filter((line) => line.includes("1 file still being written.")).length, 1)
      assert.isFalse(lines.some((line) => / [1-9]\d* not read/.test(line)))
      assert.isFalse(lines.some((line) => line.includes("download.mp4")))
    }).pipe(Effect.scoped))

  withFolder("comes back for a file it left, though nothing more changes in the folder", (root) =>
    Effect.gen(function*() {
      const settle = Duration.millis(400)
      const lines: Array<string> = []
      const log = Logger.layer([Logger.make((options) => lines.push(String(options.message)))])
      const reports = yield* Queue.unbounded<FileSystem.WatchEvent>()
      yield* watching(root, { quiet: Duration.millis(50), settle }).pipe(reportedBy(reports), Effect.provide(log))
      // The pass at start is over: the folder is in the Lake.
      yield* eventually(Effect.map(folders, (all) => all.length === 1))

      yield* write(root, "notes.md", "# Notes")
      yield* Queue.offer(reports, report("notes.md"))
      const written = yield* Clock.currentTimeMillis
      yield* eventually(Effect.map(at("notes.md"), (file) => file !== undefined))
      // The pass the change brought came too soon for the file, and a later one recorded it.
      assert.isAtLeast((yield* Clock.currentTimeMillis) - written, Duration.toMillis(settle))
      // A save of a moment ago is nothing the log has to name.
      assert.isFalse(lines.some((line) => line.includes("still being written")))
    }).pipe(Effect.scoped))

  withFolder("waits for the folder to be quiet before the pass for a file it left, as before any pass", (root) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const reports = yield* Queue.unbounded<FileSystem.WatchEvent>()
      const looks: Array<number> = []
      yield* write(root, "report.docx", "a report")
      yield* Effect.forkScoped(
        FolderWatch.watch(root, { quiet: Duration.millis(1_000), settle: Duration.millis(2_300) }, {
          folderId: "-",
          pending: false,
          passed: (_, at) => Effect.sync(() => { looks.push(at) }),
          failed: () => Effect.void
        }).pipe(reportedBy(reports))
      )
      yield* eventually(Effect.map(at("report.docx"), (file) => file !== undefined))
      const recorded = yield* at("report.docx")

      // A save that the next pass leaves: the file is old enough 2,300 milliseconds after it. The waits are long
      // against the loop's 60 millisecond rounds, so that a stall of the runner of a few hundred milliseconds does
      // not make the folder quiet: the folder watch runs on the real clock, which a test cannot move.
      yield* write(root, "notes.md", "# Notes")
      yield* Queue.offer(reports, report("notes.md"))
      yield* Effect.sleep(Duration.millis(1_500))
      // The pass that left the file has come, and the one it asked for has not.
      const before = looks.length
      // From before that moment until long after it, a program saves the report again and again by
      // deleting it and writing it anew. Most of the time the report isn't in the folder, and the
      // folder is never quiet.
      for (let round = 1; round <= 20; round++) {
        yield* fs.remove(`${root}/report.docx`)
        yield* Queue.offer(reports, report("report.docx"))
        yield* Effect.sleep(Duration.millis(50))
        yield* write(root, "report.docx", `a report, saved ${round} times`)
        yield* Queue.offer(reports, report("report.docx"))
        yield* Effect.sleep(Duration.millis(10))
      }
      assert.strictEqual(looks.length, before, "a pass came while the folder was not quiet")

      yield* eventually(Effect.map(at("report.docx"), (file) => file?.version?.contentId === sha256("a report, saved 20 times")))
      // It is the object it was, and was never gone.
      assert.strictEqual((yield* at("report.docx"))?.id, recorded?.id)
      assert.deepStrictEqual((yield* files).map((file) => [file.path, file.gone]).sort(), [["notes.md", false], ["report.docx", false]])
    }).pipe(Effect.scoped))

  withFolder("warns once of a file written at a time ahead of the server's clock, and leaves it", (root) =>
    Effect.gen(function*() {
      const lines: Array<string> = []
      const log = Logger.layer([Logger.make((options) => lines.push(String(options.message)))])
      // The server's clock is an hour behind the one the file system stamps files with.
      const behind = hourBehind(yield* Clock.Clock)
      const reports = yield* Queue.unbounded<FileSystem.WatchEvent>()
      yield* watching(root, { quiet: Duration.millis(50), settle: Duration.millis(100) }).pipe(
        reportedBy(reports),
        Effect.provideService(Clock.Clock, behind),
        Effect.provide(log)
      )
      const warnings = () => lines.filter((line) => line.includes("Folder watch: 1 file last written at a time that is ahead of the server's clock."))

      yield* write(root, "notes.md", "# Notes")
      yield* Queue.offer(reports, report("notes.md"))
      yield* eventually(Effect.sync(() => warnings().length === 1))
      // Another change brings another pass, which leaves both files and tells only of the new one.
      yield* write(root, "report.docx", "a report")
      yield* Queue.offer(reports, report("report.docx"))
      yield* eventually(Effect.sync(() => warnings().length === 2))
      assert.isFalse(lines.some((line) => line.includes("notes.md") || line.includes("report.docx")))
      assert.deepStrictEqual(yield* files, [])
    }).pipe(Effect.scoped))

  withFolder("refuses to watch a folder that holds the blob store or the server's data", (root) =>
    Effect.gen(function*() {
      const inside = BlobStore.layer(`${root}/blobs`)
      const blobsIn = yield* Effect.flip(watching(root).pipe(Effect.provide(inside)))
      assert.include(String(blobsIn), "overlaps the server's blob store")

      const dataIn = yield* watching(root).pipe(
        Effect.provide(ConfigProvider.layer(ConfigProvider.fromUnknown({ DATA_DIR: `${root}/kept/data` }))),
        Effect.flip
      )
      assert.include(String(dataIn), "holds the server's data directory")
    }).pipe(Effect.scoped))

  // What starting the watch on `watched` says, when that is another spelling of the folder
  // `made`, which holds the blob store.
  const refusal = Effect.fnUntraced(function*(parent: string, made: string, watched: string) {
    const fs = yield* FileSystem.FileSystem
    yield* fs.makeDirectory(`${parent}/${made}`)
    const inside = BlobStore.layer(`${parent}/${made}/blobs`)
    const error = yield* Effect.flip(watching(`${parent}/${watched}`).pipe(Effect.provide(inside)))
    return String(error)
  }, Effect.scoped)

  withFolderOn(it.live.skipIf(!sameName("Library", "library")))(
    "refuses it when the folder's path is written in another case than the disk has it",
    (parent) =>
      Effect.gen(function*() {
        assert.include(yield* refusal(parent, "Library", "library"), "overlaps the server's blob store")
      })
  )

  withFolderOn(it.live.skipIf(!sameName(cafe.normalize("NFC"), cafe.normalize("NFD"))))(
    "refuses it when the folder's path is written in the other Unicode form",
    (parent) =>
      Effect.gen(function*() {
        const made = cafe.normalize("NFC")
        const watched = cafe.normalize("NFD")
        assert.notStrictEqual(made, watched)
        assert.include(yield* refusal(parent, made, watched), "overlaps the server's blob store")
      })
  )

  withFolder("starts when the watched folder isn't there, as on a disk that isn't plugged in", (parent) =>
    // Nobody can say what a folder that isn't there holds, and that must not stop its watch,
    // which tries again every minute.
    Effect.forkScoped(FolderWatch.watch(`${parent}/Unplugged`)).pipe(Effect.asVoid, Effect.scoped))

  withFolder("watches a folder that the blob store is beside, though its path starts with the folder's", (parent) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      yield* fs.makeDirectory(`${parent}/Library`)
      const beside = BlobStore.layer(`${parent}/Library-blobs`)
      yield* watching(`${parent}/Library`).pipe(Effect.provide(beside))
    }).pipe(Effect.scoped))
})

describe("The wait until the folder watch's own reason for a pass, for the files a pass left", () => {
  const times = { quiet: Duration.seconds(2), settle: Duration.seconds(5) }
  const left = (...writtenAt: ReadonlyArray<number>) => writtenAt.map((at, index) => ({ path: `${index}.md`, writtenAt: at }))
  const none = () => false
  const now = 10_000

  it("is none when the pass left no file", () => {
    assert.deepStrictEqual(FolderWatch.untilReason([], none, times, now), Option.none())
  })

  it("ends the quiet time before the file is old enough, so the pass comes when it is", () => {
    // Saved 2 seconds ago: old enough in 3 seconds, so the reason comes in 1.
    assert.deepStrictEqual(FolderWatch.untilReason(left(8_000), none, times, now), Option.some(Duration.millis(1_001)))
    // Saved 4 seconds ago: the reason comes at once, and the pass after the quiet time.
    assert.deepStrictEqual(FolderWatch.untilReason(left(6_000), none, times, now), Option.some(Duration.zero))
  })

  it("is for the file written to first, not for one written to much later", () => {
    assert.deepStrictEqual(FolderWatch.untilReason(left(9_999, 7_500), none, times, now), Option.some(Duration.millis(501)))
  })

  it("is for the files saved together with the first too, those written within the quiet time of it", () => {
    assert.deepStrictEqual(FolderWatch.untilReason(left(7_500, 8_000, 7_700, 9_999), none, times, now), Option.some(Duration.millis(1_001)))
    // Exactly the quiet time later is still together, a millisecond more isn't.
    assert.deepStrictEqual(FolderWatch.untilReason(left(7_500, 9_500, 9_501), none, times, now), Option.some(Duration.millis(2_501)))
  })

  it("isn't for a file the pass before left too, which is being written slowly", () => {
    // A save 2 seconds ago, beside a download that was written to a moment ago.
    const beside = [{ path: "notes.md", writtenAt: 8_000 }, { path: "download.mp4", writtenAt: 9_900 }]
    assert.deepStrictEqual(FolderWatch.untilReason(beside, (path) => path === "download.mp4", times, now), Option.some(Duration.millis(1_001)))
    // The download alone is waited for.
    assert.deepStrictEqual(
      FolderWatch.untilReason(beside.slice(1), (path) => path === "download.mp4", times, now),
      Option.some(Duration.millis(2_901))
    )
  })

  it("is a minute at most, for a file written at a time ahead of the clock", () => {
    assert.deepStrictEqual(FolderWatch.untilReason(left(3_610_000), none, times, now), Option.some(Duration.minutes(1)))
  })
})

describe("The wait until the folder watch looks again though nothing was reported", () => {
  const minute = Duration.minutes(1)
  const wait = (took?: Duration.Input) =>
    Duration.toSeconds(FolderWatch.untilRecheck(minute, took === undefined ? undefined : Duration.fromInputUnsafe(took)))

  it("is a minute, and longer after a pass that took long, so that looking takes a hundredth of the time", () => {
    assert.strictEqual(wait("30 millis"), 60)
    assert.strictEqual(wait("1200 millis"), 120)
  })
  it("is ten minutes at most, however many files the folder has", () => {
    assert.strictEqual(wait("30 seconds"), 600)
  })
  it("isn't longer for a pass that changed something, which took longer than looking does", () => {
    assert.strictEqual(wait(), 60)
  })
})

describe("The folder the server takes a folder for", () => {
  const archive: Watched = { folderId: "archive", path: "/disk/Archive", directory: "12@1700000000000000000" }
  const inbox: Watched = { folderId: "inbox", path: "/disk/Inbox", directory: "13@1700000000000000001" }
  const known = [archive, inbox]

  it("is the one that is the same directory, at its path or another", () => {
    assert.strictEqual(recognise(known, { path: "/disk/Inbox", directory: inbox.directory }), inbox)
    assert.strictEqual(recognise(known, { path: "/disk/Old archive", directory: archive.directory }), archive)
    // The path as someone typed it in another case of its letters.
    assert.strictEqual(recognise(known, { path: "/disk/archive", directory: archive.directory }), archive)
    // The directory decides before the path does: renamed onto the path another folder had.
    assert.strictEqual(recognise(known, { path: "/disk/Inbox", directory: archive.directory }), archive)
  })

  it("or the one it watched at this path last, when another directory is there now", () => {
    // Restored from a backup, or another folder put in its place: the two look the same.
    const restored = { path: "/disk/Inbox", directory: "99@1800000000000000000" }
    assert.strictEqual(recognise(known, restored), inbox)
    // Of two that were at this path, the one that was there last.
    const moved: Watched = { ...archive, path: "/disk/Inbox" }
    assert.strictEqual(recognise([inbox, moved], restored), moved)
    assert.strictEqual(recognise([moved, inbox], restored), inbox)
  })

  it("and otherwise none: a new folder", () => {
    assert.isUndefined(recognise(known, { path: "/disk/Photos", directory: "14@1700000000000000002" }))
    // The same inode number with another creation time is another directory.
    assert.isUndefined(recognise(known, { path: "/other/Archive", directory: "12@1800000000000000000" }))
    // A file system that gives no creation time tells a folder only by its path.
    const unknown: Watched = { folderId: "usb", path: "/usb/Scans", directory: null }
    assert.isUndefined(recognise([unknown], { path: "/usb/Scans 2", directory: null }))
    assert.strictEqual(recognise([unknown], { path: "/usb/Scans", directory: null }), unknown)
  })
})

describe("The folder watch on a failing store", () => {
  // As LiveStore stops a store whose materializer failed: a commit doesn't advance the head, and
  // the store stops with the SQLite error inside, whose own message names a value.
  const secret = "Invented Secret Person"
  const failingCommits = <A, E, R>(effect: Effect.Effect<A, E, R>) => Effect.updateContext(effect, (context: Context.Context<R>) => {
    const stopped = new UnknownError({
      cause: new MaterializeError({
        cause: new SqliteError({ query: { sql: "INSERT INTO objects", bindValues: {} }, code: 19, cause: new Error(`UNIQUE constraint failed: ${secret}`) })
      })
    })
    // The Lake service is internal to its package: it is found by its key.
    return Context.makeUnsafe(new Map([...context.mapUnsafe].map(([key, service]) => [
      key,
      key === LakeStore.key
        ? { ...(service as LakeStore["Service"]), stopped: Effect.succeed(stopped as never) }
        : key === "knowledge-os/lake/Lake"
        ? { ...(service as object), commit: () => Effect.die({ _tag: "CommitNotApplied", message: "The commit did not advance the local head." }) }
        : service
    ]))) as Context.Context<R>
  })

  // The LAKE_STORE_ERROR lines `effect` writes to stderr, read as JSON.
  const storeErrorLines = <A, E, R>(effect: Effect.Effect<A, E, R>) =>
    Effect.gen(function*() {
      const written: Array<string> = []
      const spy = vi.spyOn(process.stderr, "write").mockImplementation((chunk: string | Uint8Array) => {
        written.push(String(chunk))
        return true
      })
      yield* Effect.exit(effect).pipe(Effect.ensuring(Effect.sync(() => spy.mockRestore())))
      return written.join("").split("\n").filter((line) => line.includes("LAKE_STORE_ERROR"))
    })

  withFolder("logs the folder's record and a file's record whose commits SQLite failed", (root) =>
    Effect.gen(function*() {
      // The first pass records the folder.
      const first = yield* storeErrorLines(pass(root).pipe(failingCommits))
      assert.lengthOf(first, 1)
      assert.deepInclude(JSON.parse(first[0]!), {
        block: "LAKE_STORE_ERROR",
        via: "watch",
        tool: "folder_watch",
        operation: "Folders.record",
        sqlite_code: "19",
        sqlite_message: "constraint failed"
      })
      // With the folder in the Lake, a pass records a new file.
      yield* pass(root)
      yield* write(root, `${secret}.md`, "# Notes")
      const second = yield* storeErrorLines(pass(root).pipe(failingCommits))
      assert.lengthOf(second, 1)
      assert.deepInclude(JSON.parse(second[0]!), { via: "watch", tool: "folder_watch", operation: "Files.recordWithOutcome" })
      for (const line of [...first, ...second]) assert.notInclude(line, secret)
    }))
})

describe("The hint of a file's name", () => {
  it("sends invitations, JSON and XML to the text route, like TXT and Markdown", () => {
    for (const name of ["chat.txt", "memo.md", "result.json", "CATALOG.XML", "invitation.IcS"]) {
      assert.strictEqual(FolderWatch.hintOfName(name), "text")
    }
    assert.strictEqual(FolderWatch.hintOfName("data.bin"), undefined)
  })
})

withFolder("a displaced store after copying prevents even the first gone event", (root) =>
  Effect.gen(function*() {
    const fs = yield* FileSystem.FileSystem
    const blobs = yield* BlobStore
    yield* write(root, "vanish.md", "old")
    yield* write(root, "edit.md", "one")
    yield* pass(root)
    yield* fs.remove(root + "/vanish.md")
    yield* write(root, "edit.md", "two")
    yield* write(root, "new.md", "three")
    const old = blobs.directory + "/incoming"
    const away = old + "-away"
    let copied = 0
    const switched = BlobStore.of({
      ...blobs,
      put: (...args) => blobs.put(...args).pipe(Effect.tap(() =>
        ++copied === 2 ? fs.rename(old, away).pipe(Effect.orDie) : Effect.void))
    })
    const error = yield* unchanged(Effect.flip(pass(root).pipe(Effect.provideService(BlobStore, switched))))
    assert.strictEqual(error.code, "ENOENT")
    assert.strictEqual((yield* at("edit.md"))?.version?.contentId, sha256("one"))
    yield* fs.rename(away, old)
    assert.deepInclude(yield* pass(root), { gone: 1, newVersions: 1, recorded: 1 })
  }))
