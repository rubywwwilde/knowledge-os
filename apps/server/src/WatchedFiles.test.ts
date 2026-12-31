// What the server remembers of the files it has read (MAR-197): when a file's bytes are taken as
// known, which rows a pass writes and removes, and what the server does with a file of rows it
// can't use. FolderWatch.test.ts covers whole passes over a real folder.
import { NodeServices } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { contentId } from "@knowledge-os/lake/File"
import type { FileFacts } from "@knowledge-os/lake/queries"
import { Effect, FileSystem, Logger, Path, type Scope } from "effect"
import { execFile } from "node:child_process"
import { DatabaseSync } from "node:sqlite"
import { type Found, type Remembered, toRemember, WatchedFiles, whyRead } from "./WatchedFiles.ts"

const second = 1_000_000_000n
// When the pass that read the files started: in milliseconds since 1970, as a row keeps it, and
// in nanoseconds, as a file's times are.
const readAt = 1_800_000_000_000
const started = BigInt(readAt) * 1_000_000n

const content = (digit: string) => contentId(digit.repeat(64))

// A file last written an hour before the pass, and last changed a minute before it.
const look = { inode: 12n, size: 7n, modified: started - 3600n * second, changed: started - 60n * second }
// What the server remembers of the file at a path: read by that pass, with the path as the ID of
// the Lake's file.
const remembered = (path: string, more: Partial<Remembered> = {}): Remembered => ({
  path,
  look,
  born: started - 86_400n * second,
  contentId: content("a"),
  fileId: path,
  readAt,
  ...more
})
// The same file as a pass found it.
const found = (path: string, more: Partial<Found> = {}): Found => {
  const { fileId: _, ...file } = remembered(path, more)
  return file
}
// A file the Lake has in the folder, with its path as its ID.
const inLake = (path: string, digit = "a", more: Partial<FileFacts> = {}): FileFacts => ({
  id: path,
  version: { contentId: content(digit), size: 7, modifiedAt: "2027-01-15T07:00:00Z" },
  folderId: "folder",
  path,
  gone: false,
  mediaType: "text/markdown",
  ...more
})
const before = (...rows: ReadonlyArray<Remembered>) => new Map(rows.map((row) => [row.path, row]))

describe("Whether a file's bytes have to be read", () => {
  it("they do when the server remembers nothing of a file at that path", () => {
    assert.strictEqual(whyRead(undefined, look), "NotRemembered")
  })

  it("they don't when the file looks exactly as it did when they were read", () => {
    assert.isUndefined(whyRead(remembered("a.md"), { ...look }))
  })

  it("they do when its inode number, size, modification time or change time is another, later or earlier", () => {
    const row = remembered("a.md")
    // Written anew and renamed over the file, as many editors save.
    assert.strictEqual(whyRead(row, { ...look, inode: 13n }), "LooksDifferent")
    assert.strictEqual(whyRead(row, { ...look, size: 8n }), "LooksDifferent")
    assert.strictEqual(whyRead(row, { ...look, modified: look.modified + 1n }), "LooksDifferent")
    // An earlier modification time, as a file copied over this one with `cp -p` has.
    assert.strictEqual(whyRead(row, { ...look, modified: look.modified - 3600n * second }), "LooksDifferent")
    // Rewritten with the same size, and the modification time put back: only the change time tells.
    assert.strictEqual(whyRead(row, { ...look, changed: look.changed + 1n }), "LooksDifferent")
    assert.strictEqual(whyRead(row, { ...look, changed: look.changed - 1n }), "LooksDifferent")
  })

  it("they do when the file changed less than a second before the pass that read it, or after it began", () => {
    const changedAt = (changed: bigint) => {
      const then = { ...look, changed }
      return whyRead(remembered("a.md", { look: then }), then)
    }
    // A second before is long enough, on a disk that keeps times to the second too: a write
    // after the pass began gets another time.
    assert.isUndefined(changedAt(started - second))
    assert.strictEqual(changedAt(started - second + 1n), "ReadTooSoon")
    assert.strictEqual(changedAt(started), "ReadTooSoon")
    // Renamed while the pass ran, or stamped by a clock that is ahead of the server's.
    assert.strictEqual(changedAt(started + 20_000_000n), "ReadTooSoon")
    assert.strictEqual(changedAt(started + 3600n * second), "ReadTooSoon")
    // The modification time doesn't count: a program can set it to any time.
    const ahead = { ...look, modified: started + 3600n * second }
    assert.isUndefined(whyRead(remembered("a.md", { look: ahead }), ahead))
  })
})

describe("What a pass remembers", () => {
  it("is each file the Lake has at its path with the content found there, under the Lake's ID for it", () => {
    const lake = [inLake("a.md", "a", { id: "file-1" }), inLake("notes/b.md", "b", { id: "file-2" })]
    const files = [found("a.md"), found("notes/b.md", { contentId: content("b") })]
    assert.deepStrictEqual(toRemember(new Map(), lake, files), {
      write: [remembered("a.md", { fileId: "file-1" }), remembered("notes/b.md", { contentId: content("b"), fileId: "file-2" })],
      forget: []
    })
  })

  it("writes nothing for a file it remembers just so", () => {
    assert.deepStrictEqual(toRemember(before(remembered("a.md")), [inLake("a.md")], [found("a.md")]), { write: [], forget: [] })
  })

  it("writes a file again when it was read again, looks different, or is another file of the Lake", () => {
    const was = before(remembered("a.md"))
    // Read again by a later pass, with the bytes it had: from now on that pass's time counts.
    const later = found("a.md", { readAt: readAt + 5_000 })
    assert.deepStrictEqual(toRemember(was, [inLake("a.md")], [later]).write, [{ ...later, fileId: "a.md" }])
    const touched = found("a.md", { look: { ...look, changed: started + second }, readAt: readAt + 5_000 })
    assert.deepStrictEqual(toRemember(was, [inLake("a.md")], [touched]).write, [{ ...touched, fileId: "a.md" }])
    const edited = found("a.md", { contentId: content("b"), readAt: readAt + 5_000 })
    assert.deepStrictEqual(toRemember(was, [inLake("a.md", "b")], [edited]).write, [{ ...edited, fileId: "a.md" }])
    // The file that was there is gone, and the Lake has another file at the path.
    const lake = [inLake("a.md", "a", { gone: true }), inLake("a.md", "a", { id: "another" })]
    assert.deepStrictEqual(toRemember(was, lake, [found("a.md")]), { write: [remembered("a.md", { fileId: "another" })], forget: [] })
  })

  it("never runs ahead of the Lake: a file the Lake didn't take is not remembered", () => {
    // An operation refused: the Lake has no file at the path, or still has the content of before.
    assert.deepStrictEqual(toRemember(new Map(), [], [found("a.md")]), { write: [], forget: [] })
    const edited = found("a.md", { contentId: content("b") })
    assert.deepStrictEqual(toRemember(new Map(), [inLake("a.md", "a")], [edited]), { write: [], forget: [] })
    assert.deepStrictEqual(toRemember(new Map(), [inLake("a.md", "a", { version: null })], [found("a.md")]), { write: [], forget: [] })
    // What it remembered of the file stays as it was: true of how the file looked then.
    assert.deepStrictEqual(toRemember(before(remembered("a.md")), [inLake("a.md", "a")], [edited]), { write: [], forget: [] })
  })

  it("forgets a path where the Lake has no file any more: one that is gone, or that moved", () => {
    const was = before(remembered("a.md"), remembered("b.md"), remembered("c.md"))
    const lake = [inLake("a.md", "a", { gone: true }), inLake("archive/b.md", "a", { id: "b.md" }), inLake("c.md")]
    assert.deepStrictEqual(toRemember(was, lake, [found("archive/b.md"), found("c.md")]), {
      write: [remembered("archive/b.md", { fileId: "b.md" })],
      forget: ["a.md", "b.md"]
    })
  })

  it("keeps what it remembers of a file the pass couldn't read, or left because it isn't settled", () => {
    // The pass knows nothing of `a.md` now, and the Lake keeps it as it was.
    const was = before(remembered("a.md"), remembered("b.md"))
    assert.deepStrictEqual(toRemember(was, [inLake("a.md"), inLake("b.md")], [found("b.md")]), { write: [], forget: [] })
  })

  it("of two files the Lake has at one path, which only a merge can leave, takes the one the pass took", () => {
    const lake = [inLake("a.md", "b", { id: "2" }), inLake("a.md", "a", { id: "1" })]
    assert.deepStrictEqual(toRemember(new Map(), lake, [found("a.md")]).write, [remembered("a.md", { fileId: "1" })])
  })
})

// What the effect wrote to the server's log, beside its result.
const logged = <A, E, R>(effect: Effect.Effect<A, E, R>) => {
  const lines: Array<string> = []
  const collector = Logger.make((options) => lines.push(String(options.message)))
  return Effect.map(Effect.provide(effect, Logger.layer([collector])), (result) => ({ result, lines }))
}

// One run of the server on the rows in `file`: the file is opened at its first use and closed
// at the end.
const run = (file: string) => <A, E>(effect: Effect.Effect<A, E, WatchedFiles>) => Effect.provide(effect, WatchedFiles.layer(file))

const inFolder = (folderId: string) => WatchedFiles.use((files) => files.inFolder(folderId))
const remember = (folderId: string, ...write: ReadonlyArray<Remembered>) =>
  WatchedFiles.use((files) => files.remember(folderId, { write, forget: [] }))

// A test with a directory for the file of rows, which isn't there yet.
const withFile = <E>(
  name: string,
  body: (file: string) => Effect.Effect<void, E, FileSystem.FileSystem | Path.Path | Scope.Scope>
) =>
  it.live(name, () =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      yield* body(`${yield* fs.makeTempDirectoryScoped()}/watched-files.sqlite`)
    }).pipe(Effect.scoped, Effect.provide(NodeServices.layer)), 30_000)

// Changes the file with SQLite, as another program would.
const changed = (file: string, sql: string) =>
  Effect.sync(() => {
    const database = new DatabaseSync(file)
    database.exec(sql)
    database.close()
  })

describe("The file with what the server remembers", () => {
  // The name as Finder writes it: decomposed (NFD).
  const dune = "books/Дюна и ёж.epub".normalize("NFD")

  withFile("keeps the rows of each folder apart, and has them at the next start", (file) =>
    Effect.gen(function*() {
      // An inode number larger than SQLite's integers, and a time before 1970.
      const large = remembered(dune, { look: { ...look, inode: 2n ** 64n - 1n, modified: -1n }, born: 0n })
      yield* run(file)(Effect.gen(function*() {
        assert.deepStrictEqual(yield* inFolder("archive"), new Map())
        yield* remember("archive", remembered("notes/a.md"), large)
        yield* remember("inbox", remembered("notes/a.md", { contentId: content("b") }))
      }))
      yield* run(file)(Effect.gen(function*() {
        assert.deepStrictEqual(yield* inFolder("archive"), before(remembered("notes/a.md"), large))
        assert.deepStrictEqual(yield* inFolder("inbox"), before(remembered("notes/a.md", { contentId: content("b") })))
        assert.deepStrictEqual(yield* inFolder("photos"), new Map())
      }))
    }))

  withFile("writes and removes rows in one step, and leaves the others", (file) =>
    run(file)(Effect.gen(function*() {
      const files = yield* WatchedFiles
      yield* remember("archive", remembered("a.md"), remembered("b.md"), remembered("c.md"))
      yield* remember("inbox", remembered("a.md"))
      const edited = remembered("b.md", { contentId: content("b"), readAt: readAt + 5_000 })
      yield* files.remember("archive", { write: [edited, remembered("d.md")], forget: ["a.md", "never-there.md"] })
      assert.deepStrictEqual(yield* inFolder("archive"), before(edited, remembered("c.md"), remembered("d.md")))
      assert.deepStrictEqual(yield* inFolder("inbox"), before(remembered("a.md")))
    })))

  // Each way the file can be of no use at a start, with what the log says of it; nothing for a
  // file that is simply gone.
  type Damage = (fs: FileSystem.FileSystem, file: string) => Effect.Effect<void>
  const damaged: ReadonlyArray<readonly [string, Damage, string | undefined]> = [
    ["lost", (fs, file) => Effect.orDie(fs.remove(file)), undefined],
    ["emptied", (fs, file) => Effect.orDie(fs.truncate(file, 0)), undefined],
    ["cut short", (fs, file) => Effect.orDie(fs.truncate(file, 3_000)), "malformed"],
    [
      "filled with nonsense",
      (fs, file) => Effect.orDie(fs.writeFileString(file, "not what the server wrote\n".repeat(400))),
      "not a database"
    ],
    [
      "written in another shape",
      (_, file) => changed(file, "ALTER TABLE files ADD COLUMN kind TEXT; PRAGMA user_version = 2"),
      "it is in shape 2"
    ],
    [
      "another program's database",
      (_, file) => changed(file, "DROP TABLE files; CREATE TABLE files (path TEXT); PRAGMA user_version = 0"),
      "it is in shape 0"
    ],
    [
      "holding a row that is no row",
      (_, file) => changed(file, "UPDATE files SET inode = 'twelve' WHERE path = 'a.md'"),
      "a row in it isn't what the server writes"
    ]
  ]

  for (const [how, damage, says] of damaged) {
    withFile(`remembers nothing when the file is ${how}, and starts a new one`, (file) =>
      Effect.gen(function*() {
        yield* run(file)(remember("archive", remembered("a.md"), remembered("b.md")))
        yield* damage(yield* FileSystem.FileSystem, file)

        const { lines } = yield* logged(run(file)(Effect.gen(function*() {
          // No pass fails over it: the folder watch reads every file.
          assert.deepStrictEqual(yield* inFolder("archive"), new Map())
          yield* remember("archive", remembered("c.md"))
          assert.deepStrictEqual(yield* inFolder("archive"), before(remembered("c.md")))
        })))
        if (says === undefined) assert.deepStrictEqual(lines, [])
        else {
          assert.strictEqual(lines.length, 1)
          assert.include(lines[0], "watched-files.sqlite, can't be used")
          assert.notInclude(lines[0], file)
          assert.include(lines[0], says)
          assert.include(lines[0], "the next pass over each watched folder reads every file once")
        }
        // The new file is there at the next start.
        assert.deepStrictEqual(yield* run(file)(inFolder("archive")), before(remembered("c.md")))
      }))
  }

  withFile("starts a new file and remembers nothing when the one it has open is spoiled or deleted", (file) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const { lines } = yield* logged(run(file)(Effect.gen(function*() {
        yield* remember("archive", remembered("a.md"))
        yield* remember("inbox", remembered("a.md"))
        // The file stops being one, as when something else writes over it. The server finds out
        // at its next write, and goes by what it has in memory until then.
        yield* fs.writeFileString(file, "not what the server wrote\n".repeat(400))
        assert.deepStrictEqual(yield* inFolder("archive"), before(remembered("a.md")))
        yield* remember("archive", remembered("b.md"))
        // Nothing of any folder is remembered then: the folder watch reads every file, and the
        // new file gets every row.
        assert.deepStrictEqual(yield* inFolder("archive"), new Map())
        assert.deepStrictEqual(yield* inFolder("inbox"), new Map())
        yield* remember("archive", remembered("c.md"))

        // So with a file that a person deletes while the server runs.
        yield* fs.remove(file)
        assert.deepStrictEqual(yield* inFolder("archive"), before(remembered("c.md")))
        yield* remember("archive", remembered("d.md"))
        assert.deepStrictEqual(yield* inFolder("archive"), new Map())
        yield* remember("archive", remembered("e.md"))

        // And with a file that is emptied, so that it has no table.
        yield* fs.truncate(file, 0)
        yield* remember("archive", remembered("f.md"))
        assert.deepStrictEqual(yield* inFolder("archive"), new Map())
        yield* remember("archive", remembered("g.md"))
      })))
      assert.strictEqual(lines.length, 3)
      assert.include(lines[0], "not a database")
      assert.include(lines[2], "no such table")
      assert.deepStrictEqual(yield* run(file)(inFolder("archive")), before(remembered("g.md")))
    }))

  withFile("looks a folder's rows up in the file once, at its first use", (file) =>
    Effect.gen(function*() {
      yield* run(file)(remember("archive", remembered("a.md")))
      yield* run(file)(Effect.gen(function*() {
        assert.deepStrictEqual(yield* inFolder("archive"), before(remembered("a.md")))
        // What another program writes to the file while the server runs, the server doesn't see.
        yield* changed(file, "DELETE FROM files")
        assert.deepStrictEqual(yield* inFolder("archive"), before(remembered("a.md")))
      }))
      assert.deepStrictEqual(yield* run(file)(inFolder("archive")), new Map())
    }))

  withFile("leaves the file as it is while another program has it locked", (file) =>
    Effect.gen(function*() {
      yield* run(file)(remember("archive", remembered("a.md")))
      const other = new DatabaseSync(file)
      yield* Effect.addFinalizer(() => Effect.sync(() => other.close()))

      const { lines } = yield* logged(run(file)(Effect.gen(function*() {
        // Another program is writing to it: nothing can be looked up or written down.
        other.exec("BEGIN EXCLUSIVE")
        assert.deepStrictEqual(yield* inFolder("archive"), new Map())
        yield* remember("archive", remembered("b.md"))
        other.exec("COMMIT")
        // Another program is reading it, as a person looking into it is: nothing can be written.
        other.exec("BEGIN")
        other.prepare("SELECT count(*) FROM files").get()
        yield* remember("archive", remembered("c.md"))
        other.exec("COMMIT")
        yield* remember("archive", remembered("d.md"))
        // Meanwhile the server goes by what it has in memory.
        assert.deepStrictEqual(yield* inFolder("archive"), before(remembered("b.md"), remembered("c.md"), remembered("d.md")))
      })))
      // The log says so once, and not as of a file that is spoiled.
      assert.strictEqual(lines.length, 1)
      assert.include(lines[0], "can't be used for now: another program has it locked")
      // The file is the one it was, with what could be written to it.
      assert.deepStrictEqual(yield* run(file)(inFolder("archive")), before(remembered("a.md"), remembered("d.md")))
    }))

  withFile("leaves a file that can't be written to as it is, and remembers until it stops", (file) =>
    Effect.gen(function*() {
      // Whoever runs as root writes to everything.
      if (process.getuid?.() === 0) return
      const fs = yield* FileSystem.FileSystem
      yield* run(file)(remember("archive", remembered("a.md")))
      yield* fs.chmod(file, 0o444)
      const { lines } = yield* logged(run(file)(Effect.gen(function*() {
        yield* remember("archive", remembered("b.md"))
        assert.deepStrictEqual(yield* inFolder("archive"), before(remembered("a.md"), remembered("b.md")))
      })))
      // Not a file that was deleted while it was open, which fails with nearly the same words.
      assert.strictEqual(lines.length, 1)
      assert.include(lines[0], "can't be used for now: attempt to write a readonly database")
      yield* fs.chmod(file, 0o644)
      assert.deepStrictEqual(yield* run(file)(inFolder("archive")), before(remembered("a.md")))
    }))

  withFile("remembers until it stops when the file can't be opened, and says so once", (file) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      // Something that is no file is in its place. A full disk fails in the same way.
      yield* fs.makeDirectory(`${file}/in-the-way`, { recursive: true })
      const stuck = logged(run(file)(Effect.gen(function*() {
        assert.deepStrictEqual(yield* inFolder("archive"), new Map())
        yield* remember("archive", remembered("a.md"))
        yield* remember("archive", remembered("b.md"))
        assert.deepStrictEqual(yield* inFolder("archive"), before(remembered("a.md"), remembered("b.md")))
      })))
      const { lines } = yield* stuck
      assert.strictEqual(lines.length, 1)
      assert.include(lines[0], "can't be used for now: unable to open database file")
      // It is left as it is, and the next start knows nothing again.
      assert.deepStrictEqual(yield* fs.readDirectory(file), ["in-the-way"])
      yield* stuck
      // Once it is out of the way, the server keeps what it remembers.
      yield* fs.remove(file, { recursive: true })
      yield* run(file)(remember("archive", remembered("a.md")))
      assert.deepStrictEqual(yield* run(file)(inFolder("archive")), before(remembered("a.md")))
    }))

  withFile("remembers until it stops when the file is spoiled and can't be deleted, and says so once", (file) =>
    Effect.gen(function*() {
      // Whoever runs as root deletes everything.
      if (process.getuid?.() === 0) return
      const fs = yield* FileSystem.FileSystem
      const path = yield* Path.Path
      yield* fs.writeFileString(file, "not what the server wrote\n".repeat(400))
      yield* fs.chmod(path.dirname(file), 0o555)
      const { lines } = yield* logged(run(file)(Effect.gen(function*() {
        assert.deepStrictEqual(yield* inFolder("archive"), new Map())
        yield* remember("archive", remembered("a.md"))
        yield* remember("archive", remembered("b.md"))
        assert.deepStrictEqual(yield* inFolder("archive"), before(remembered("a.md"), remembered("b.md")))
      }))).pipe(Effect.ensuring(Effect.ignore(fs.chmod(path.dirname(file), 0o755))))
      assert.strictEqual(lines.length, 1)
      assert.include(lines[0], "not a database")
      assert.include(lines[0], "can't delete it either")
      assert.include(lines[0], "after every start it reads every file once")
    }))

  withFile("has the rows of before when the server is killed in the middle of a write", (file) =>
    Effect.gen(function*() {
      yield* run(file)(remember("archive", remembered("a.md"), remembered("b.md")))

      // Another server process on the same file: it removes a row and writes 20,000 long ones,
      // more than SQLite holds back in memory, and is killed before the last of them.
      const server = `
        import { Effect } from "effect"
        import { WatchedFiles } from ${JSON.stringify(new URL("./WatchedFiles.ts", import.meta.url).href)}
        const row = (index) => ({
          path: String(index) + "/" + "x".repeat(1000),
          look: { inode: 1n, size: 1n, modified: 1n, changed: 1n },
          born: 0n,
          contentId: "sha256:" + "c".repeat(64),
          fileId: "file",
          readAt: 1
        })
        const write = Array.from({ length: 20000 }, (_, index) => row(index))
        write[Symbol.iterator] = function*() {
          for (let index = 0; index < this.length; index++) {
            if (index === 15000) process.kill(process.pid, "SIGKILL")
            yield this[index]
          }
        }
        const program = WatchedFiles.use((files) => files.remember("archive", { write, forget: ["a.md"] }))
        await Effect.runPromise(Effect.provide(program, WatchedFiles.layer(${JSON.stringify(file)})))
      `
      const ended = yield* Effect.promise(() =>
        new Promise<{ readonly signal: NodeJS.Signals | null; readonly said: string }>((resolve) =>
          execFile(
            process.execPath,
            ["--input-type=module", "-e", server],
            (error, _, said) => resolve({ signal: error?.signal ?? null, said })
          )
        )
      )
      assert.strictEqual(ended.signal, "SIGKILL", ended.said)

      const { lines, result } = yield* logged(run(file)(inFolder("archive")))
      assert.deepStrictEqual(result, before(remembered("a.md"), remembered("b.md")))
      assert.deepStrictEqual(lines, [])
    }))
})
