// The blob store keeps the bytes of a file only when nothing changed the file while they were
// copied, which it tells by how the file looks (MAR-175). It takes a file in as a clone where the
// file system can make one, and as a full copy elsewhere (MAR-180). FolderWatch.test.ts covers
// what it keeps of the files of a folder.
import { NodeServices } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { contentId } from "@knowledge-os/lake/File"
import { Effect, Fiber, FileSystem, Layer, Logger, Result, type Scope } from "effect"
import { execFile } from "node:child_process"
import { createHash } from "node:crypto"
import { appendFileSync, lstatSync, mkdtempSync, rmSync, truncateSync, writeFileSync } from "node:fs"
import { chmod, lstat, open as openFile, readFile, rename, utimes, writeFile } from "node:fs/promises"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { promisify } from "node:util"
import { BlobStore, type CloneLibrary } from "./BlobStore.ts"
import { Intake } from "./Intake.ts"
import * as Look from "./Look.ts"

type Needs = BlobStore | FileSystem.FileSystem | Scope.Scope

// A test with an empty blob store and an empty folder for the files it stores. `library` is what
// the store clones with: left out, it is the server's.
const withStoreOn = (test: ReturnType<typeof it.live.skipIf>, library?: () => Promise<CloneLibrary>,
  publish?: (copy: string, blob: string) => Promise<void>, readDigest?: (file: string) => Promise<string>) =>
<E>(name: string, body: (folder: string) => Effect.Effect<void, E, Needs>) =>
  test(name, () =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const folder = yield* fs.makeTempDirectoryScoped()
      const store = yield* fs.makeTempDirectoryScoped()
      yield* body(folder).pipe(Effect.provide(BlobStore.layer(store, library, publish, readDigest)))
    }).pipe(Effect.scoped, Effect.provide(NodeServices.layer)))

const withStore = withStoreOn(it.live)

// Whether a file in the tests' temporary directory can be cloned: on APFS, as a Mac's is, and
// not on ext4, as the CI's Linux has. The library is asked, since it fails where it can't clone.
const clones = await (async () => {
  const directory = mkdtempSync(join(tmpdir(), "clones-"))
  try {
    const { reflinkFile } = await import("@reflink/reflink")
    writeFileSync(join(directory, "file"), "bytes")
    await reflinkFile(join(directory, "file"), join(directory, "clone"))
    return true
  } catch {
    return false
  } finally {
    rmSync(directory, { recursive: true })
  }
})()
// Where the temporary directory can't clone, the test of the clone is skipped: nothing there
// would tell a clone from a full copy.
const withCloningStore = withStoreOn(it.live.skipIf(!clones))

// The library on a file system that refuses to clone, with its message for that: the system's
// words and number, then the two paths.
const refusing = (words: string) => (): Promise<CloneLibrary> =>
  Promise.resolve({
    reflinkFile: (source, copy) => Promise.reject(new Error(`${words}, reflink '${source}' -> '${copy}'`))
  })
const otherVolume = refusing("Cross-device link (os error 18)")
// The library where it has no build for the platform, with what Node says of that.
const notLoaded = (): Promise<CloneLibrary> =>
  Promise.reject(new Error("Cannot find module '@reflink/reflink-linux-arm-gnueabihf'\nRequire stack:\n- index.js"))

// Sets or clears a file's flags, such as `uchg`, which Finder shows as Locked. Only a Mac has
// `chflags`, and Node has no call for it.
const chflags = (...flagsAndPath: ReadonlyArray<string>) =>
  Effect.promise(() => promisify(execFile)("/usr/bin/chflags", [...flagsAndPath]))
const onMac = process.platform === "darwin"
// Unlocks whatever a test left locked in the blob store when the test ends, so that the store's
// directory can be removed. A test that fails can leave a locked copy there.
const unlockedAtEnd = Effect.gen(function*() {
  const blobs = yield* BlobStore
  yield* Effect.addFinalizer(() => chflags("-R", "nouchg,nouappnd", blobs.directory))
})
// Mode 555 keeps everyone but root from writing to a directory.
const asRoot = process.getuid?.() === 0

// What the effect wrote to the server's log, beside its result.
const logged = <A, E, R>(effect: Effect.Effect<A, E, R>) => {
  const lines: Array<string> = []
  const collector = Logger.make((options) => lines.push(String(options.message)))
  return Effect.map(Effect.provide(effect, Logger.layer([collector])), (result) => ({ result, lines }))
}

// How the file looks now, as the folder watch's listing sees it.
const look = (path: string) => Effect.promise(async () => Look.of(await lstat(path, { bigint: true })))

const sha256 = (text: string) => contentId(createHash("sha256").update(text).digest("hex"))

// A promise the test settles by hand.
const deferred = <A = void>() => {
  let resolve!: (value: A) => void
  const promise = new Promise<A>((done) => { resolve = done })
  return { promise, resolve }
}

// A publication the test holds in its hand: it says when it began, and renames when the test lets it. What it
// published is recorded with the blob's identity, so the test can tell one publication from two.
const heldPublication = () => {
  const entered = deferred()
  const gate = deferred()
  const published: Array<{ readonly ino: bigint; readonly mtimeNs: bigint }> = []
  const publish = async (copy: string, blob: string) => {
    entered.resolve()
    await gate.promise
    await rename(copy, blob)
    const stored = await lstat(blob, { bigint: true })
    published.push({ ino: stored.ino, mtimeNs: stored.mtimeNs })
  }
  return { publish, entered: entered.promise, open: gate.resolve, published }
}

// What the store holds: its blobs, and the copies on their way in.
const held = Effect.gen(function*() {
  const fs = yield* FileSystem.FileSystem
  const blobs = yield* BlobStore
  return {
    blobs: (yield* fs.readDirectory(blobs.directory)).filter((name) => name !== "incoming"),
    incoming: yield* fs.readDirectory(`${blobs.directory}/incoming`)
  }
})

describe("The blob store", () => {
  withStore("keeps the bytes of a file that looks as it did when it was listed", (folder) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const blobs = yield* BlobStore
      yield* fs.writeFileString(`${folder}/notes.md`, "# Notes")
      const stored = yield* blobs.put(`${folder}/notes.md`, yield* look(`${folder}/notes.md`))
      assert.deepStrictEqual(stored, { contentId: sha256("# Notes"), size: 7 })
      assert.strictEqual(yield* fs.readFileString(blobs.pathOf(stored.contentId) ?? ""), "# Notes")
      assert.deepStrictEqual((yield* held).incoming, [])
    }))

  withStore("keeps nothing of a file that was written to after it was listed", (folder) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const blobs = yield* BlobStore
      yield* fs.writeFileString(`${folder}/download.zip`, "half of a")
      const listed = yield* look(`${folder}/download.zip`)
      yield* fs.writeFileString(`${folder}/download.zip`, " download", { flag: "a" })
      const error = yield* Effect.flip(blobs.put(`${folder}/download.zip`, listed))
      assert.strictEqual(error._tag, "Changed")
      // It says how the file looks now.
      assert.deepStrictEqual(error._tag === "Changed" && error.now, yield* look(`${folder}/download.zip`))
      assert.deepStrictEqual(yield* held, { blobs: [], incoming: [] })
    }))

  withStore("keeps nothing of a file that was written to, though its size and modification time are as they were", (folder) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const blobs = yield* BlobStore
      yield* fs.writeFileString(`${folder}/table.xls`, "a table")
      yield* fs.utimes(`${folder}/table.xls`, 1_800_000_000, 1_800_000_000)
      const listed = yield* look(`${folder}/table.xls`)
      // A program that writes other bytes of the same length and puts the modification time back.
      // Only the change time tells: no program can set that one.
      yield* fs.writeFileString(`${folder}/table.xls`, "b table")
      yield* fs.utimes(`${folder}/table.xls`, 1_800_000_000, 1_800_000_000)
      const now = yield* look(`${folder}/table.xls`)
      assert.deepStrictEqual({ ...now, changed: listed.changed }, listed)
      const error = yield* Effect.flip(blobs.put(`${folder}/table.xls`, listed))
      assert.strictEqual(error._tag, "Changed")
      assert.deepStrictEqual(yield* held, { blobs: [], incoming: [] })
    }))

  withStore("keeps nothing of a file that another was put in the place of, even one of the same size", (folder) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const blobs = yield* BlobStore
      yield* fs.writeFileString(`${folder}/report.docx`, "a report")
      const listed = yield* look(`${folder}/report.docx`)
      // As a program saves: it writes another file and renames it over this one.
      yield* fs.writeFileString(`${folder}/report.docx.new`, "b report")
      yield* fs.rename(`${folder}/report.docx.new`, `${folder}/report.docx`)
      const error = yield* Effect.flip(blobs.put(`${folder}/report.docx`, listed))
      assert.strictEqual(error._tag, "Changed")
      assert.deepStrictEqual(yield* held, { blobs: [], incoming: [] })
    }))
})

describe("The blob store, taking a file in", () => {
  withCloningStore("makes a clone of the file where the file system can clone", (folder) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const blobs = yield* BlobStore
      yield* fs.writeFileString(`${folder}/film.mov`, "a film")
      yield* fs.utimes(`${folder}/film.mov`, 1_600_000_000, 1_600_000_000)
      const { lines, result: stored } = yield* logged(blobs.put(`${folder}/film.mov`, yield* look(`${folder}/film.mov`)))
      const blob = blobs.pathOf(stored.contentId) ?? ""
      assert.strictEqual(yield* fs.readFileString(blob), "a film")
      // The library made the clone: the log has no line of a full copy.
      assert.deepStrictEqual(lines, [])
      const file = yield* Effect.promise(() => lstat(`${folder}/film.mov`, { bigint: true }))
      const copy = yield* Effect.promise(() => lstat(blob, { bigint: true }))
      // Another file, not another name for the same one.
      assert.notStrictEqual(copy.ino, file.ino)
      // A clone and a full copy hold the same bytes. On a Mac the modification time tells them
      // apart without the store's word for it: a clone has the file's, and a full copy the moment
      // it was made. On Linux a clone has the moment it was made too. The room each takes would
      // tell everywhere, but other programs fill and free the disk meanwhile.
      if (onMac) assert.strictEqual(copy.mtimeNs, file.mtimeNs)
    }))

  withStore("keeps a blob's bytes when the file is written to afterwards, and when it is deleted", (folder) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const blobs = yield* BlobStore
      yield* fs.writeFileString(`${folder}/draft.md`, "first words")
      const before = yield* Effect.promise(() => lstat(`${folder}/draft.md`, { bigint: true }))
      const stored = yield* blobs.put(`${folder}/draft.md`, Look.of(before))
      // Written into the same file, not saved as another one in its place: a clone shares its
      // blocks with the file until now.
      yield* fs.writeFileString(`${folder}/draft.md`, "OTHER", { flag: "r+" })
      const after = yield* Effect.promise(() => lstat(`${folder}/draft.md`, { bigint: true }))
      assert.strictEqual(after.ino, before.ino)
      assert.strictEqual(yield* fs.readFileString(`${folder}/draft.md`), "OTHER words")
      assert.strictEqual(yield* fs.readFileString(blobs.pathOf(stored.contentId) ?? ""), "first words")
      yield* fs.remove(`${folder}/draft.md`)
      assert.strictEqual(yield* fs.readFileString(blobs.pathOf(stored.contentId) ?? ""), "first words")
    }))

  withStore("keeps the blob that is already there when the same bytes arrive again", (folder) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const blobs = yield* BlobStore
      yield* fs.writeFileString(`${folder}/watched.docx`, "same bytes")
      const first = yield* blobs.put(`${folder}/watched.docx`, yield* look(`${folder}/watched.docx`))
      const blob = blobs.pathOf(first.contentId) ?? ""
      const before = yield* Effect.promise(() => lstat(blob, { bigint: true }))
      // The same bytes under another name while a reader may have the file open: an upload of a
      // watched file's bytes, as the pipeline reads them. The blob the reader opened stays.
      yield* fs.writeFileString(`${folder}/uploaded.docx`, "same bytes")
      const second = yield* blobs.put(`${folder}/uploaded.docx`, yield* look(`${folder}/uploaded.docx`))
      const after = yield* Effect.promise(() => lstat(blob, { bigint: true }))
      assert.strictEqual(second.contentId, first.contentId)
      assert.strictEqual(after.ino, before.ino)
      assert.strictEqual(after.mtimeNs, before.mtimeNs)
      assert.strictEqual(yield* fs.readFileString(blob), "same bytes")
      assert.deepStrictEqual((yield* held).incoming, [])
    }))

  withStore("reports a directory in the place of a blob as unreadable", (folder) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const blobs = yield* BlobStore
      const file = `${folder}/watched.docx`
      const destination = blobs.pathOf(sha256("same bytes")) ?? ""
      yield* fs.writeFileString(file, "same bytes")
      yield* fs.makeDirectory(destination)
      const error = yield* Effect.flip(blobs.put(file, yield* look(file)))
      assert.strictEqual(error._tag, "Unreadable")
      assert.strictEqual(error._tag === "Unreadable" && error.code, "EISDIR")
      assert.isTrue((yield* Effect.promise(() => lstat(destination))).isDirectory())
      assert.deepStrictEqual((yield* held).incoming, [])
    }))

  withStore("replaces a file the name holds when it is not these bytes", (folder) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const blobs = yield* BlobStore
      const source = join(folder, "note.md")
      yield* fs.writeFileString(source, "the same bytes")
      const blob = blobs.pathOf(sha256("the same bytes")) ?? ""
      // A half-restored store, or a file put there by hand: the name promises the bytes, so it is replaced.
      yield* fs.writeFileString(blob, "other bytes!!!")
      assert.deepStrictEqual(yield* blobs.put(source, yield* look(source)),
        { contentId: sha256("the same bytes"), size: 14 })
      assert.strictEqual(yield* fs.readFileString(blob), "the same bytes")
      // One of another size goes the same way.
      yield* fs.writeFileString(blob, "short")
      yield* blobs.put(source, yield* look(source))
      assert.strictEqual(yield* fs.readFileString(blob), "the same bytes")
      assert.deepStrictEqual((yield* held).incoming, [])
    }))

  const repair = heldPublication()
  const bothSawDamage = deferred()
  const checkingRepaired = deferred()
  const allowCheck = deferred()
  const repaired = sha256("the same bytes")
  let damagedPath: string | undefined
  let damagedReads = 0
  const readDigest = async (file: string) => {
    const digest = createHash("sha256").update(await readFile(file)).digest("hex")
    if (file === damagedPath) {
      if (contentId(digest) === repaired) {
        checkingRepaired.resolve()
        await allowCheck.promise
      } else if (++damagedReads === 2) {
        bothSawDamage.resolve()
      }
    }
    return digest
  }
  const publishRepair = (copy: string, target: string) =>
    target === damagedPath ? repair.publish(copy, target) : rename(copy, target)
  withStoreOn(it.live, undefined, publishRepair, readDigest)(
    "repairs a file of other bytes once, though two copies of its bytes arrive together",
    (folder) =>
      Effect.gen(function*() {
        const fs = yield* FileSystem.FileSystem
        const blobs = yield* BlobStore
        const one = join(folder, "one.md")
        const two = join(folder, "two.md")
        const unrelated = join(folder, "unrelated.md")
        yield* fs.writeFileString(one, "the same bytes")
        yield* fs.writeFileString(two, "the same bytes")
        yield* fs.writeFileString(unrelated, "different bytes")
        const blob = blobs.pathOf(repaired) ?? ""
        damagedPath = blob
        // A damaged store: the name holds other bytes of the same length.
        yield* fs.writeFileString(blob, "other bytes!!!")
        const both = Effect.all([blobs.put(one, yield* look(one)), blobs.put(two, yield* look(two))],
          { concurrency: 2 })
        const running = yield* Effect.forkScoped(both)
        yield* Effect.promise(() => repair.entered)
        // Both copies have seen the damaged file; the first repairs it while the second waits here.
        yield* Effect.promise(() => bothSawDamage.promise)
        repair.open()
        yield* Effect.promise(() => checkingRepaired.promise)
        // While the second copy hashes the repaired file, a different digest can still be published.
        const other = yield* blobs.put(unrelated, yield* look(unrelated)).pipe(
          Effect.timeout("2 seconds"),
          Effect.ensuring(Effect.sync(allowCheck.resolve))
        )
        assert.strictEqual(other.contentId, sha256("different bytes"))
        const [first, second] = yield* Fiber.join(running)
        assert.deepStrictEqual(first, second)
        // One repair: the second copy finds the repaired file and leaves it alone, inode and all.
        assert.strictEqual(repair.published.length, 1)
        assert.strictEqual(yield* fs.readFileString(blob), "the same bytes")
        const stored = yield* Effect.promise(() => lstat(blob, { bigint: true }))
        assert.strictEqual(stored.ino, repair.published[0]!.ino)
        assert.deepStrictEqual((yield* held).incoming, [])
      }))

  const publication = heldPublication()
  withStoreOn(it.live, undefined, publication.publish)(
    "publishes once when two copies of one new digest arrive together",
    (folder) =>
      Effect.gen(function*() {
        const fs = yield* FileSystem.FileSystem
        const blobs = yield* BlobStore
        yield* fs.writeFileString(`${folder}/one.txt`, "the same bytes")
        yield* fs.writeFileString(`${folder}/two.txt`, "the same bytes")
        const both = Effect.all([
          blobs.put(`${folder}/one.txt`, yield* look(`${folder}/one.txt`)),
          blobs.put(`${folder}/two.txt`, yield* look(`${folder}/two.txt`))
        ], { concurrency: 2 })
        const running = yield* Effect.forkScoped(both)
        yield* Effect.promise(() => publication.entered)
        // The first copy is held before its rename, so the second reaches its own check while the blob is
        // still absent: one publication at a time, and one rename.
        yield* Effect.sleep("150 millis")
        publication.open()
        const [first, second] = yield* Fiber.join(running)
        assert.deepStrictEqual(first, second)
        assert.strictEqual(publication.published.length, 1)
        const blob = blobs.pathOf(first.contentId) ?? ""
        const stored = yield* Effect.promise(() => lstat(blob, { bigint: true }))
        // The one publication is the file that stays: a second would have given it another inode.
        assert.strictEqual(stored.ino, publication.published[0]!.ino)
        assert.strictEqual(stored.mtimeNs, publication.published[0]!.mtimeNs)
        assert.deepStrictEqual((yield* held).incoming, [])
      }))

  withStoreOn(it.live, otherVolume)(
    "makes a full copy where the file can't be cloned, and says so once",
    (folder) =>
      Effect.gen(function*() {
        const fs = yield* FileSystem.FileSystem
        const blobs = yield* BlobStore
        yield* fs.writeFileString(`${folder}/one.txt`, "one")
        yield* fs.writeFileString(`${folder}/two.txt`, "two")
        const { lines, result: stored } = yield* logged(Effect.gen(function*() {
          return [
            yield* blobs.put(`${folder}/one.txt`, yield* look(`${folder}/one.txt`)),
            yield* blobs.put(`${folder}/two.txt`, yield* look(`${folder}/two.txt`))
          ]
        }))
        assert.deepStrictEqual(stored, [{ contentId: sha256("one"), size: 3 }, { contentId: sha256("two"), size: 3 }])
        assert.strictEqual(yield* fs.readFileString(blobs.pathOf(sha256("two")) ?? ""), "two")
        assert.deepStrictEqual((yield* held).incoming, [])
        // The first file, the reason, and what a full copy costs. Nothing for the second file.
        assert.strictEqual(lines.length, 1)
        assert.match(lines[0] ?? "", /^Blob store: a file was copied in full, not cloned: the file is on another volume than the blob store\. A full/)
        assert.match(lines[0] ?? "", /takes the file's size in room/)
      })
  )

  withStoreOn(it.live, refusing("Operation not supported (os error 45)"))(
    "says in the system's words why the file system made no clone, without the file's path",
    (folder) =>
      Effect.gen(function*() {
        const fs = yield* FileSystem.FileSystem
        const blobs = yield* BlobStore
        // Paths that hold words like the system's.
        yield* fs.makeDirectory(`${folder}/scans (os error 1)`)
        yield* fs.writeFileString(`${folder}/scans (os error 1)/one.txt`, "one")
        yield* fs.writeFileString(`${folder}/two (os error 18).txt`, "two")
        const { lines } = yield* logged(Effect.gen(function*() {
          yield* blobs.put(`${folder}/scans (os error 1)/one.txt`, yield* look(`${folder}/scans (os error 1)/one.txt`))
          yield* blobs.put(`${folder}/two (os error 18).txt`, yield* look(`${folder}/two (os error 18).txt`))
        }))
        // The reason is the same for both files, so it is said once.
        assert.strictEqual(lines.length, 1)
        assert.match(
          lines[0] ?? "",
          /copied in full, not cloned: the file system didn't clone it: Operation not supported \(os error 45\)\. A full/
        )
      })
  )

  withStoreOn(it.live, () => Promise.resolve({ reflinkFile: () => Promise.reject(new Error("No clone today.")) }))(
    "makes a full copy whatever the clone failed with",
    (folder) =>
      Effect.gen(function*() {
        const fs = yield* FileSystem.FileSystem
        const blobs = yield* BlobStore
        yield* fs.writeFileString(`${folder}/one.txt`, "one")
        const { lines, result: stored } = yield* logged(blobs.put(`${folder}/one.txt`, yield* look(`${folder}/one.txt`)))
        assert.deepStrictEqual(stored, { contentId: sha256("one"), size: 3 })
        assert.strictEqual(lines.length, 1)
        assert.match(lines[0] ?? "", /copied in full, not cloned: the file system didn't clone it\. A full/)
      })
  )

  withStoreOn(it.live, notLoaded)("makes full copies where the library can't be loaded, and says why", (folder) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const blobs = yield* BlobStore
      yield* fs.writeFileString(`${folder}/one.txt`, "one")
      const { lines, result: stored } = yield* logged(blobs.put(`${folder}/one.txt`, yield* look(`${folder}/one.txt`)))
      assert.deepStrictEqual(stored, { contentId: sha256("one"), size: 3 })
      assert.strictEqual(yield* fs.readFileString(blobs.pathOf(stored.contentId) ?? ""), "one")
      assert.strictEqual(lines.length, 1)
      assert.match(
        lines[0] ?? "",
        /not cloned: the library that clones files couldn't be loaded \(Cannot find module '@reflink\/reflink-linux-arm-gnueabihf'\)\. A full/
      )
    }))

  withStoreOn(it.live, otherVolume)(
    "says nothing of a full copy that failed, and gives the copy's reason",
    (folder) =>
      Effect.gen(function*() {
        const blobs = yield* BlobStore
        // The file was deleted after it was listed.
        const listed: Look.Look = { inode: 1n, size: 1n, modified: 1n, changed: 1n }
        const { lines, result: error } = yield* logged(Effect.flip(blobs.put(`${folder}/gone.txt`, listed)))
        assert.deepStrictEqual(error._tag === "Unreadable" && error.code, "ENOENT")
        assert.deepStrictEqual(lines, [])
        assert.deepStrictEqual(yield* held, { blobs: [], incoming: [] })
      })
  )

  withStore("takes in a file that can only be read, and its blob can be read", (folder) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const blobs = yield* BlobStore
      yield* fs.writeFileString(`${folder}/scan.pdf`, "a scan")
      yield* fs.chmod(`${folder}/scan.pdf`, 0o444)
      const { lines, result: stored } = yield* logged(blobs.put(`${folder}/scan.pdf`, yield* look(`${folder}/scan.pdf`)))
      assert.deepStrictEqual(stored, { contentId: sha256("a scan"), size: 6 })
      assert.strictEqual(yield* fs.readFileString(blobs.pathOf(stored.contentId) ?? ""), "a scan")
      assert.deepStrictEqual((yield* held).incoming, [])
      // It isn't taken for a locked file: where the store clones, it is cloned.
      if (clones) assert.deepStrictEqual(lines, [])
    }))

  // An access list can let the server read a file whose permission bits forbid it. The copy has the bits and not the list.
  for (const [how, store] of [["cloned", withCloningStore], ["copied in full", withStoreOn(it.live.skipIf(!onMac || asRoot), refusing("no clones"))]] as const) {
    store(`takes in a file that only an access list lets it read: ${how}`, (folder) =>
      Effect.gen(function*() {
        if (!onMac || asRoot) return
        const fs = yield* FileSystem.FileSystem
        const blobs = yield* BlobStore
        const file = `${folder}/shared.txt`
        yield* fs.writeFileString(file, "shared by a list")
        yield* fs.chmod(file, 0o000)
        yield* Effect.promise(() => promisify(execFile)("/bin/chmod", ["+a", "everyone allow read", file]))
        const stored = yield* blobs.put(file, yield* look(file))
        assert.deepStrictEqual(stored, { contentId: sha256("shared by a list"), size: 16 })
        const blob = blobs.pathOf(stored.contentId) ?? ""
        assert.strictEqual(yield* fs.readFileString(blob), "shared by a list")
        assert.strictEqual((yield* fs.stat(blob)).mode & 0o777, 0o600)
        assert.deepStrictEqual((yield* held).incoming, [])
      }))
  }

  withStore("keeps nothing of a file that a folder was put in the place of", (folder) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const blobs = yield* BlobStore
      yield* fs.writeFileString(`${folder}/album`, "a file")
      const listed = yield* look(`${folder}/album`)
      yield* fs.remove(`${folder}/album`)
      yield* fs.makeDirectory(`${folder}/album/2026`, { recursive: true })
      yield* fs.writeFileString(`${folder}/album/2026/photo.jpg`, "a photo")
      // A Mac clones a folder as readily as a file, and then the look tells. A full copy fails.
      const error = yield* Effect.flip(blobs.put(`${folder}/album`, listed))
      assert.include(["Changed", "Unreadable"], error._tag)
      assert.deepStrictEqual(yield* held, { blobs: [], incoming: [] })
    }))

  // A locked file's clone is locked too, and a locked copy can be neither renamed nor removed.
  // The test needs a store that clones: where the library can't be loaded, that is the reason
  // the log gives for every full copy.
  withStoreOn(it.live.skipIf(!onMac || !clones))("makes a full copy of a locked file, which isn't locked itself", (folder) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const blobs = yield* BlobStore
      yield* unlockedAtEnd
      yield* fs.writeFileString(`${folder}/will.pdf`, "a will")
      // Unlocked again when the test ends, so its folder can be removed.
      yield* Effect.acquireRelease(chflags("uchg", `${folder}/will.pdf`), () => chflags("nouchg", `${folder}/will.pdf`))
      // Finder's Locked is the flag `uchg`. `uappnd`, which lets a file only grow, does the same.
      yield* fs.writeFileString(`${folder}/journal.log`, "a journal")
      yield* Effect.acquireRelease(chflags("uappnd", `${folder}/journal.log`), () => chflags("nouappnd", `${folder}/journal.log`))
      const { lines, result: [journal, stored] } = yield* logged(Effect.gen(function*() {
        return [
          yield* blobs.put(`${folder}/journal.log`, yield* look(`${folder}/journal.log`)),
          yield* blobs.put(`${folder}/will.pdf`, yield* look(`${folder}/will.pdf`))
        ] as const
      }))
      assert.deepStrictEqual(stored, { contentId: sha256("a will"), size: 6 })
      assert.deepStrictEqual((yield* held).incoming, [])
      // Said for the journal, and not again for the will.
      assert.strictEqual(lines.length, 1)
      assert.match(lines[0] ?? "", /^Blob store: a file was copied in full, not cloned: the file is locked, and its clone would be locked too\. A full/)
      yield* fs.remove(blobs.pathOf(journal.contentId) ?? "")
      // A locked blob couldn't be removed.
      yield* fs.remove(blobs.pathOf(stored.contentId) ?? "")
      assert.deepStrictEqual((yield* held).blobs, [])
    }))

  // As before there were clones: only a leftover that can't be removed is passed over at the
  // start. A copy is made in `incoming` and renamed into the store's directory, so the store
  // isn't opened when either can't be written to.
  for (const [what, closed] of [["copies on their way in", "/incoming"], ["own directory", ""]] as const) {
    it.live.skipIf(asRoot)(`doesn't open a store whose ${what} it can't write`, () =>
      Effect.gen(function*() {
        const fs = yield* FileSystem.FileSystem
        const store = yield* fs.makeTempDirectoryScoped()
        yield* fs.makeDirectory(`${store}/incoming`)
        yield* fs.writeFileString(`${store}/incoming/left`, "left by a server that stopped")
        yield* fs.chmod(`${store}${closed}`, 0o555)
        yield* Effect.addFinalizer(() => Effect.ignore(fs.chmod(`${store}${closed}`, 0o755)))
        const { lines, result: opened } = yield* logged(Effect.result(Layer.build(BlobStore.layer(store))))
        assert.isTrue(Result.isFailure(opened), "The store was opened.")
        assert.strictEqual(Result.isFailure(opened) && opened.failure.code, "EACCES")
        assert.deepStrictEqual(lines, ["The blob store (BLOB_DIR) can't be opened."])
      }).pipe(Effect.scoped, Effect.provide(NodeServices.layer)))
  }

  // A file that is locked between the look at its flags and the clone: the clone is locked. The
  // store can't rename it or remove it, and must neither stop nor refuse to start for it.
  it.live.skipIf(!onMac || !clones)("goes on, and starts again, with a copy it can't remove", () =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const folder = yield* fs.makeTempDirectoryScoped()
      const store = yield* fs.makeTempDirectoryScoped()
      const { reflinkFile } = yield* Effect.promise(() => import("@reflink/reflink"))
      const locking = (): Promise<CloneLibrary> =>
        Promise.resolve({
          reflinkFile: async (source, copy) => {
            await reflinkFile(source, copy)
            await promisify(execFile)("/usr/bin/chflags", ["uchg", copy])
          }
        })
      yield* fs.writeFileString(`${folder}/will.pdf`, "a will")
      const stuck = Effect.gen(function*() {
        const blobs = yield* BlobStore
        const error = yield* Effect.flip(blobs.put(`${folder}/will.pdf`, yield* look(`${folder}/will.pdf`)))
        assert.strictEqual(error._tag, "Unreadable")
        return yield* held
      })
      // Unlocked when the test ends, so the store's directory can be removed.
      yield* Effect.addFinalizer(() => chflags("-R", "nouchg", store))
      const first = yield* logged(stuck.pipe(Effect.provide(BlobStore.layer(store, locking))))
      assert.deepStrictEqual(first.result.blobs, [])
      assert.strictEqual(first.result.incoming.length, 1)
      assert.strictEqual(first.lines.length, 1)
      assert.match(first.lines[0] ?? "", /a copy that wasn't kept, can't be removed \(EPERM\)/)

      // The server starts on that store, and takes the file in.
      const again = Effect.gen(function*() {
        const blobs = yield* BlobStore
        return yield* blobs.put(`${folder}/will.pdf`, yield* look(`${folder}/will.pdf`))
      })
      const second = yield* logged(again.pipe(Effect.provide(BlobStore.layer(store))))
      assert.deepStrictEqual(second.result, { contentId: sha256("a will"), size: 6 })
      assert.strictEqual(second.lines.length, 1)
      assert.match(second.lines[0] ?? "", /the copies left in .* can't be removed \(EPERM\)/)
    }).pipe(Effect.scoped, Effect.provide(NodeServices.layer)))
})

describe("How a file looks", () => {
  const seen: Look.Look = { inode: 12n, size: 7n, modified: 1_800_000_000_000_000_000n, changed: 1_800_000_000_000_002_000n }

  it("is the same only when the inode, the size and both times are", () => {
    assert.isTrue(Look.same(seen, { ...seen }))
    // Another file renamed over it, more bytes, a write, and a write with the modification time
    // put back, two microseconds after the look before.
    assert.isFalse(Look.same(seen, { ...seen, inode: 13n }))
    assert.isFalse(Look.same(seen, { ...seen, size: 8n }))
    assert.isFalse(Look.same(seen, { ...seen, modified: seen.modified + 1n }))
    assert.isFalse(Look.same(seen, { ...seen, changed: seen.changed + 2_000n }))
  })

  it("says the bytes were written at the earlier of the two times", () => {
    // Written, and renamed or tagged later: the change time moved alone.
    assert.strictEqual(Look.writtenAt(seen), 1_800_000_000_000)
    // Written just now by a program that then set the modification time to a later one.
    assert.strictEqual(Look.writtenAt({ ...seen, modified: seen.changed + 5_000_000_000n }), 1_800_000_000_000)
    // Written long ago by the modification time a program gave it: taken as written then.
    assert.strictEqual(Look.writtenAt({ ...seen, modified: 1_600_000_000_000_000_000n }), 1_600_000_000_000)
  })
})

describe("Intake verification", () => {
  for (const mode of ["short", "tail", "final", "ENOSPC", "EACCES"]) {
    const faulty = async () => ({
      reflinkFile: async (from: string, to: string) => {
        const bytes = await readFile(from)
        if (mode === "tail") bytes[bytes.length - 1] = 98
        writeFileSync(to, mode === "short" ? bytes.subarray(0, -1) : bytes)
      }
    })
    const publish = async (from: string, to: string) => {
      if (mode.startsWith("E")) throw Object.assign(new Error(), { code: mode })
      await rename(from, to)
      if (mode === "final") writeFileSync(to, "a".repeat(70000) + "b")
    }
    withStoreOn(it.live, faulty, publish)("refuses " + mode + " during publication", (root) =>
      Effect.gen(function*() {
        const blobs = yield* BlobStore
        const source = join(root, "note.md")
        writeFileSync(source, "a".repeat(70001))
        const error = yield* Effect.flip(blobs.put(source, yield* look(source)))
        assert.strictEqual(error._tag === "Unreadable" && error.code,
          mode.startsWith("E") ? mode : mode === "final" ? "FINAL_MISMATCH" : "COPY_MISMATCH")
        assert.deepStrictEqual((yield* held).incoming, [])
      }))
  }

  // SPEC-328, B1: a preview hashes the original once and, after rendering, asks the reader whether the entry still looks as it did before the hash.
  const logged = () => {
    const lines: Array<string> = []
    const op: any = { id: "x", fields: {}, state: {}, observe: () => Effect.void, step: () => undefined,
      log: (block: string) => { lines.push(block) }, failure: (code: string, _c: string, block = "ORIGINAL_FAILED") => { lines.push(block + ":" + code) } }
    return { lines, op }
  }

  withStore("hashes once for a preview and sees after the rendering that nothing wrote to the file", (folder) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const blobs = yield* BlobStore
      yield* fs.writeFileString(`${folder}/a.md`, "# Notes")
      const stored = yield* blobs.put(`${folder}/a.md`, yield* look(`${folder}/a.md`))
      const { lines, op } = logged()
      yield* Effect.scoped(Effect.gen(function*() {
        const opened = yield* blobs.open(stored.contentId, op, undefined)
        assert.isUndefined(opened.bytes)
        yield* opened.unchanged
      }))
      assert.deepStrictEqual(lines, ["BLOB_OPENED", "BLOB_VERIFIED", "BLOB_UNCHANGED", "BLOB_CLOSED"])
    }))

  const afterOpen = (change: (path: string, before: Awaited<ReturnType<typeof lstat>>) => Promise<void>) => (folder: string) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const blobs = yield* BlobStore
      yield* fs.writeFileString(`${folder}/a.md`, "# Notes")
      const stored = yield* blobs.put(`${folder}/a.md`, yield* look(`${folder}/a.md`))
      const path = blobs.pathOf(stored.contentId)!
      const { lines, op } = logged()
      const before = yield* Effect.promise(() => lstat(path))
      const failure = yield* Effect.scoped(Effect.gen(function*() {
        const opened = yield* blobs.open(stored.contentId, op, undefined)
        yield* Effect.promise(() => change(path, before))
        return yield* Effect.flip(opened.unchanged)
      }))
      assert.strictEqual(failure.code, "BLOB_CHANGED")
      assert.include(lines, "BLOB_REFUSED")
      assert.notInclude(lines, "BLOB_UNCHANGED")
    })

  withStore("refuses after the rendering a write in place, also with the modification time put back",
    afterOpen(async (path, before) => {
      await chmod(path, 0o600)
      const handle = await openFile(path, "r+")
      await handle.write("X", 0)
      await handle.close()
      await utimes(path, before.atime, before.mtime)          // the modification time can be put back; the change time cannot
    }))

  withStore("refuses after the rendering an entry replaced by a file with the same bytes",
    afterOpen(async (path) => {
      await writeFile(path + ".new", "# Notes")
      await rename(path + ".new", path)
    }))
})

describe("A large file that is read part by part", () => {
  const large = 130 * 1024 * 1024
  withStore("isn't stored when a program wrote to it between two parts", (folder) =>
    Effect.gen(function*() {
      const store = yield* BlobStore
      const file = `${folder}/film.mov`
      writeFileSync(file, "film")
      truncateSync(file, large)
      const op = new Intake()
      let rests = 0
      op.between = async () => {
        rests += 1
        if (rests === 1) appendFileSync(file, "more")
      }
      const listed = Look.of(lstatSync(file, { bigint: true }))
      const refused = yield* Effect.flip(store.put(file, listed, op))
      assert.strictEqual(refused._tag, "Changed")
      assert.isAtLeast(rests, 1)
      // Read whole once nobody writes to it: the source, the copy and the blob, with two rests in each.
      rests = 1
      yield* store.put(file, Look.of(lstatSync(file, { bigint: true })), op)
      assert.strictEqual(rests, 7)
    }))

  withStore("counts as changed too when it was emptied or cut short between two parts", (folder) =>
    Effect.gen(function*() {
      const store = yield* BlobStore
      const file = `${folder}/film.mov`
      for (const left of [0, 1024]) {
        writeFileSync(file, "film")
        truncateSync(file, large)
        const op = new Intake()
        op.between = async () => truncateSync(file, left)
        const refused = yield* Effect.flip(store.put(file, Look.of(lstatSync(file, { bigint: true })), op))
        assert.strictEqual(refused._tag, "Changed")
      }
    }))
})
