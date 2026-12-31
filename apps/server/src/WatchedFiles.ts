// What the server remembers of the files in the folders it watches (docs/model.md, "Folder
// watch"): how each file looked when the folder watch last read its bytes (Look.ts), which
// content they were, and which file of the Lake it is. With it a pass knows a file's content
// without reading the file: it still looks exactly as it did then. Backup tools keep the same,
// git as its index and Borg as its files cache.
//
// A file's bytes are taken as known only when four things are the same as when they were read:
// its inode number, its size, its modification time and its change time, in nanoseconds. They
// are compared for being the same, never for being later: a file copied with `cp -p` has an
// old modification time. The change time is the one no program can set: a program that
// rewrites a file and puts its modification time back still moves it.
//
// That leaves a file changed in the moment it was read. A file system that keeps times to the
// second, as HFS+ does, gives a write in the same second the same times, so the file looks as
// it did. So a file isn't taken as known when its change time was less than a second before
// the start of the pass that read it, or ahead of the server's clock then: a later pass reads
// it again, and from then on it is known.
//
// Both rules only ever cost a read. Whatever moves a file's change time brings one: on APFS a
// rename, a move, a tag, a change of permissions or of an extended attribute, and `touch`.
//
// All of this is about one disk: an inode number means nothing on another machine. So it is in
// a file of the server's own, beside its other data (DataDir.ts), and never in the Lake's
// events. It only saves reading, so the file can be deleted at any time: the server then reads
// every file once. The server does that itself when the file can't be opened or read, or was
// written in another shape by another version of Knowledge OS: it deletes it and starts a new
// one. A file that another program has locked for a moment is left alone. A pass never fails
// over it.
//
// While the server runs it goes by what it has in memory: the rows of a folder are read from
// the file once, before the folder's first pass, and every pass after that changes them in
// memory first and in the file second. So a pass doesn't wait for the file to be read, and a
// file that can't be used for now, as one that another program has locked or one on a full
// disk, changes nothing in what a pass reads: what couldn't be written to it is remembered
// until the server stops, and read again after it starts. When the server deletes the file and
// starts a new one, it forgets what it has in memory too: every file is read once, and the new
// file gets every row.
//
// Several folders are watched side by side, each by its own watch (FolderWatches.ts), and two
// passes can come here at the same moment. Each use of the file is one call that runs to its
// end before anything else in the server does, and a write is one transaction, so two writes
// never mix. Each folder has its own rows, in memory as in the file, and one watch.
//
// A row is one file: a folder and a path in it. The folder is named by its object in the Lake,
// as WatchedFolders.ts tells folders apart, and not by where it is on the disk, so a folder
// that was renamed or moved keeps its rows, and two folders each have their own row for
// `notes/a.md`.
//
// The rows follow the Lake and never run ahead of it. A pass writes a file's row once the Lake
// has that file at that path with that content, and removes the row of a path where the Lake
// has no file any more: one that is gone, or that moved. A file the pass couldn't read, or left
// because it isn't settled, keeps the row it had: that row says how the file looked before, so
// it is read when it looks different.
//
// A file that is in no folder, such as an uploaded one (Upload.ts), has no row: nothing looks at
// it again.
//
// The file is a SQLite database: a pass writes only the rows that changed, in one transaction,
// so a server that stops in the middle leaves the rows as they were before the pass. It calls
// Node's SQLite itself. Effect's SQL client keeps one file open for as long as its layer lives,
// and this one is closed, deleted and made anew whenever it can't be used. An inode number and
// the times are kept as text: an inode number can be larger than SQLite's integers.
import type { FileFacts } from "@knowledge-os/lake/queries"
import { Context, Effect, Layer, Path, Predicate, Result, Schema } from "effect"
import { rmSync } from "node:fs"
import { basename } from "node:path"
import { DatabaseSync } from "node:sqlite"
import * as DataDir from "./DataDir.ts"
import * as Look from "./Look.ts"

// What the server remembers of one file.
export const Remembered = Schema.Struct({
  // Where the file is in its folder.
  path: Schema.String,
  // How it looked when the pass that read it listed it.
  look: Look.Look,
  // When it was created, in nanoseconds since 1970; 0 where the file system doesn't say. Nothing
  // reads it yet. With the inode number it says whether a file at another path is this one,
  // moved (MAR-182): an inode number alone can be given to a new file once this one is deleted.
  born: Schema.BigInt,
  // The content its bytes were.
  contentId: Schema.String,
  // The file of the Lake it is.
  fileId: Schema.String,
  // When the pass that read it started, by the server's clock, in milliseconds since 1970.
  readAt: Schema.Int
})
export interface Remembered extends Schema.Schema.Type<typeof Remembered> {}

// A file whose content a pass knows, before the Lake says which file it is.
export type Found = Omit<Remembered, "fileId">

// Why a pass reads a file's bytes: the server remembers nothing of a file at this path; the
// file looks different from when it was read; or it was read too soon after it changed.
export type Reason = "NotRemembered" | "LooksDifferent" | "ReadTooSoon"

// How much older than the start of the pass that read it a file's change time has to be: one
// second, the coarsest that APFS, HFS+ and exFAT keep times. A pass follows a change in the
// folder by two seconds (FolderWatch.ts), so a file is seldom read twice for it.
const olderBy = 1_000_000_000n

// Why the bytes of a file that looks as `look` says have to be read; undefined when what the
// server remembers of it says which content they are.
export const whyRead = (remembered: Remembered | undefined, look: Look.Look): Reason | undefined => {
  if (remembered === undefined) return "NotRemembered"
  if (!Look.same(remembered.look, look)) return "LooksDifferent"
  return remembered.look.changed + olderBy > BigInt(remembered.readAt) * 1_000_000n ? "ReadTooSoon" : undefined
}

// What a pass changes in what the server remembers of a folder's files.
export interface Changes {
  readonly write: ReadonlyArray<Remembered>
  // Paths.
  readonly forget: ReadonlyArray<string>
}

const same = (a: Remembered, b: Remembered): boolean =>
  Look.same(a.look, b.look) && a.born === b.born && a.contentId === b.contentId && a.fileId === b.fileId &&
  a.readAt === b.readAt

// What to remember after a pass. `before` is what the server remembered of the folder's files
// when the pass began, `inLake` the files the Lake has in the folder once the pass has made its
// changes, and `found` the files whose content the pass knows, read in this pass or before.
export const toRemember = (
  before: ReadonlyMap<string, Remembered>,
  inLake: ReadonlyArray<FileFacts>,
  found: ReadonlyArray<Found>
): Changes => {
  // The file the Lake has at each path. Of two at one path, which only a merge can leave, the
  // one the pass took for the file there (Reconcile.ts).
  const live = new Map<string, FileFacts>()
  for (const file of inLake) {
    if (file.path === null || file.gone) continue
    const other = live.get(file.path)
    if (other === undefined || file.id < other.id) live.set(file.path, file)
  }
  const write = found.flatMap((file): Array<Remembered> => {
    const has = live.get(file.path)
    // The Lake didn't take what the pass found here, as when an operation refused.
    if (has === undefined || has.version?.contentId !== file.contentId) return []
    const now = { ...file, fileId: has.id }
    const was = before.get(file.path)
    return was !== undefined && same(was, now) ? [] : [now]
  })
  return { write, forget: [...before.keys()].filter((path) => !live.has(path)) }
}

// The shape of the file. Another number here makes every server start a new file, and read
// every file once: change it whenever the table or the meaning of a column changes.
const shape = 1

const table = `
  CREATE TABLE files (
    folder_id TEXT NOT NULL,
    path TEXT NOT NULL,
    inode TEXT NOT NULL,
    size TEXT NOT NULL,
    modified TEXT NOT NULL,
    changed TEXT NOT NULL,
    born TEXT NOT NULL,
    content_id TEXT NOT NULL,
    file_id TEXT NOT NULL,
    read_at INTEGER NOT NULL,
    PRIMARY KEY (folder_id, path)
  ) WITHOUT ROWID
`

const Row = Schema.Struct({
  path: Schema.String,
  inode: Schema.BigIntFromString,
  size: Schema.BigIntFromString,
  modified: Schema.BigIntFromString,
  changed: Schema.BigIntFromString,
  born: Schema.BigIntFromString,
  content_id: Schema.String,
  file_id: Schema.String,
  read_at: Schema.Int
})
const decodeRows = Schema.decodeUnknownEffect(Schema.Array(Row))

const fromRow = (row: typeof Row.Type): Remembered => ({
  path: row.path,
  look: { inode: row.inode, size: row.size, modified: row.modified, changed: row.changed },
  born: row.born,
  contentId: row.content_id,
  fileId: row.file_id,
  readAt: row.read_at
})

// How long a use waits for another program that has the file locked, in milliseconds. Node's
// SQLite waits inside the call, and the server does nothing else meanwhile, so it is short.
const wait = 250

// SQLite's code for a failure, as Node gives it; undefined for a failure that isn't SQLite's.
// The low byte says what kind it is, and SQLite adds detail above it.
const codeOf = (cause: unknown): number | undefined =>
  Predicate.hasProperty(cause, "errcode") && Predicate.isNumber(cause.errcode) ? cause.errcode : undefined

// Whether a failure says that the file isn't the record any more, so that a new one has to be
// started: it is gone or was put elsewhere while it was open (SQLITE_READONLY_DBMOVED, 1032), it
// isn't a SQLite file (SQLITE_NOTADB, 26) or is a damaged one (SQLITE_CORRUPT, 11), it lacks the
// table (SQLITE_ERROR, 1), or it is in another shape, which SQLite has no code for.
//
// Every other failure says nothing about the rows: another program has the file locked
// (SQLITE_BUSY, 5), the disk is full, the file can't be opened or can't be written to. The file
// may be good again a moment later.
const spoiled = (cause: unknown): boolean => {
  const code = codeOf(cause)
  return code === undefined || code === 1032 || [1, 11, 26].includes(code & 0xff)
}

// The file couldn't be used as the record. `spoiled` when it isn't the record any more.
class Unusable extends Schema.TaggedError<Unusable>()("Unusable", {
  reason: Schema.String,
  spoiled: Schema.Boolean
}) {}

const nothing: ReadonlyMap<string, Remembered> = new Map()

export class WatchedFiles extends Context.Service<WatchedFiles, {
  // What the server remembers of the files of this folder, by path. Nothing when it has looked
  // up nothing of the folder yet and the file can't be used: the pass then reads every file.
  readonly inFolder: (folderId: string) => Effect.Effect<ReadonlyMap<string, Remembered>>
  // Remembers these rows of the folder and forgets the rows at these paths. In the file it is
  // all of it or none. None when the file can't be used: the rows are then remembered for as
  // long as the server runs.
  readonly remember: (folderId: string, changes: Changes) => Effect.Effect<void>
}>()("knowledge-os/server/WatchedFiles") {
  // The rows are kept in `file`.
  static readonly layer = (file: string) =>
    Layer.effect(
      WatchedFiles,
      Effect.gen(function*() {
        // The rows of each folder the server has looked up since it started, by the folder's ID
        // and then by path. A map here is never changed: a pass has it while it runs.
        const looked = new Map<string, ReadonlyMap<string, Remembered>>()
        // What the log calls the file: no path of this computer.
        const name = basename(file)
        // The file while it is open: from its first use until a use fails.
        let open: DatabaseSync | undefined
        // Closing the file undoes a write that was under way.
        const close = () => {
          if (open?.isOpen === true) open.close()
          open = undefined
        }
        yield* Effect.addFinalizer(() => Effect.sync(close))

        // Opens the file, and makes the table in a new or empty one. Throws when it isn't a
        // SQLite file, or holds something else than the table in this shape.
        const opened = (): DatabaseSync => {
          if (open !== undefined) return open
          const database = new DatabaseSync(file, { timeout: wait })
          try {
            const written = database.prepare("PRAGMA user_version").get()?.["user_version"]
            const tables = database.prepare("SELECT count(*) AS tables FROM sqlite_schema").get()?.["tables"]
            if (written === 0 && tables === 0) {
              database.exec(`BEGIN; ${table}; PRAGMA user_version = ${shape}; COMMIT`)
            } else if (written !== shape) {
              throw new Error(`it is in shape ${String(written)}, and this version of Knowledge OS reads shape ${shape}`)
            }
          } catch (cause) {
            database.close()
            throw cause
          }
          open = database
          return database
        }

        // One use of the file. A use that fails closes the file in the same step, so no other
        // pass meets a write left half done.
        const use = <A>(run: (database: DatabaseSync) => A): Effect.Effect<A, Unusable> =>
          Effect.try({
            try: () => run(opened()),
            catch: (cause) => {
              close()
              return new Unusable({
                reason: ((codeOf(cause) ?? 0) & 0xff) === 5
                  ? "another program has it locked"
                  : Predicate.hasProperty(cause, "message") && Predicate.isString(cause.message)
                  ? cause.message
                  : String(cause),
                spoiled: spoiled(cause)
              })
            }
          })

        // Deletes the file, and forgets what the server has in memory, so that every file is
        // read once and the new file gets every row. It is one step: no other pass can write to
        // the file between its closing and its deletion. Says why when the file can't be
        // deleted; the server then goes on with what it has in memory.
        const discard = Effect.try({
          try: () => {
            close()
            for (const left of [file, `${file}-journal`]) rmSync(left, { force: true })
            looked.clear()
          },
          catch: (cause) => Predicate.hasProperty(cause, "code") && Predicate.isString(cause.code) ? cause.code : "no code"
        })

        // What the log has said of a file that can't be used for now, or that can be neither
        // used nor deleted. Every use fails in the same way then, and the log says so once.
        const said = new Set<string>()
        // The file can't be used. `lost` is the answer meanwhile.
        //
        // A file that isn't the record any more is deleted, so the next use starts a new one,
        // and the server forgets what it has in memory.
        //
        // Any other file is left as it is, and so is what the server has in memory: a file
        // that another program has locked, as a person looking into it with `sqlite3` has, one
        // on a full disk, one that can't be opened. Forgetting would have every file read again
        // at every pass for as long as the trouble lasts.
        const without = <A>(lost: A) => (error: Unusable | Schema.SchemaError) =>
          Effect.gen(function*() {
            if (error._tag === "Unusable" && !error.spoiled) {
              const forNow = `What the server remembers of the files it has read, ${name}, can't be used for now: ${error.reason}.`
              if (!said.has(forNow)) {
                said.add(forNow)
                yield* Effect.logWarning(
                  `${forNow} The server leaves it as it is. What it can't look up there it reads, and what it can't ` +
                    "write down there it remembers until it stops, and reads again after it starts. The log says this once."
                )
              }
              return lost
            }
            const deleted = yield* Effect.result(discard)
            const reason = error._tag === "Unusable" ? error.reason : "a row in it isn't what the server writes"
            const unusable = `What the server remembers of the files it has read, ${name}, can't be used: ${reason}.`
            if (Result.isSuccess(deleted)) {
              yield* Effect.logWarning(
                `${unusable} The server deleted it and starts a new one: the next pass over each watched folder reads every file once.`
              )
            } else if (!said.has(unusable)) {
              said.add(unusable)
              yield* Effect.logWarning(
                `${unusable} The server can't delete it either (${deleted.failure}), so it remembers the files only ` +
                  "until it stops: after every start it reads every file once, until the file is deleted."
              )
            }
            return lost
          })

        // The folder's rows as the file has them; nothing when the file can't be used.
        const inFile = Effect.fnUntraced(function*(folderId: string) {
          const rows = yield* use((database) =>
            database.prepare(
              "SELECT path, inode, size, modified, changed, born, content_id, file_id, read_at FROM files WHERE folder_id = ?"
            ).all(folderId)
          )
          const byPath: ReadonlyMap<string, Remembered> = new Map(
            (yield* decodeRows(rows)).map((row) => [row.path, fromRow(row)])
          )
          return byPath
        }, Effect.catch(without(nothing)))

        const inFolder = Effect.fn("WatchedFiles.inFolder")(function*(folderId: string) {
          const known = looked.get(folderId)
          if (known !== undefined) return known
          const rows = yield* inFile(folderId)
          looked.set(folderId, rows)
          return rows
        })

        const remember = Effect.fn("WatchedFiles.remember")(function*(folderId: string, changes: Changes) {
          if (changes.write.length === 0 && changes.forget.length === 0) return
          const rows = new Map(yield* inFolder(folderId))
          for (const path of changes.forget) rows.delete(path)
          for (const row of changes.write) rows.set(row.path, row)
          looked.set(folderId, rows)
          yield* use((database) => {
            const forget = database.prepare("DELETE FROM files WHERE folder_id = ? AND path = ?")
            const write = database.prepare(
              "INSERT OR REPLACE INTO files (folder_id, path, inode, size, modified, changed, born, content_id, file_id, read_at) " +
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
            )
            database.exec("BEGIN IMMEDIATE")
            for (const path of changes.forget) forget.run(folderId, path)
            for (const { born, contentId, fileId, look, path, readAt } of changes.write) {
              write.run(
                folderId,
                path,
                String(look.inode),
                String(look.size),
                String(look.modified),
                String(look.changed),
                String(born),
                contentId,
                fileId,
                readAt
              )
            }
            database.exec("COMMIT")
          }).pipe(Effect.catch(without(undefined)))
        })

        return WatchedFiles.of({ inFolder, remember })
      })
    )

  // The file in the data directory.
  static readonly layerConfig = Layer.unwrap(Effect.gen(function*() {
    const path = yield* Path.Path
    return WatchedFiles.layer(path.join(yield* DataDir.ensured, "watched-files.sqlite"))
  }))
}
