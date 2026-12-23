// What the pipeline needs to know about an uploaded file (SPEC-032, DEC-032): the name it was
// uploaded with. A file uploaded in the app (Upload.ts) is in no folder and has no path, so the
// hand-off rule, which decides a version's kind from a name, is given the name the file came
// with, kept here per file ID, and never the object's current name: a rename in the app changes
// nothing. In ordinary workspaces, where no row exists (an upload from before this record, or a row lost with a file
// set aside) the object's current name is used.
//
// The record is `upload-names.sqlite` in the server's data directory, one row per uploaded file
// `(file_id, name | null)`, a row with no name meaning "bytes only". Unlike `watched-files.sqlite`
// it is authoritative for ordinary workspaces. Protected workspaces instead
// derive names from the creation event, even when a row exists. The row can
// be missing after a failed offer, or stale after an interrupted write.
//
// - The server goes by memory: a row is put in memory first and in the file second. A row whose
//   write failed stays pending and is written with the next write, or within a minute. A file
//   found gone or unusable while the server runs is written anew with every row in memory.
// - The file is read once, when the pipeline is built. A read that fails (the file locked, an I/O
//   error) is tried again after 1, 2, 4 … seconds, up to a minute, and the file is neither
//   deleted nor rewritten meanwhile. A file that is not a record at all is renamed aside to
//   `upload-names.sqlite.unreadable` and a new one is started. An older shape is migrated in
//   place; a newer shape is neither read nor written, and the record works from memory.
// - This file calls Node's SQLite itself and opens it for each use, as WatchedFiles.ts does, so a
//   file that was deleted or replaced is noticed at the next use.
import { Context, Effect } from "effect"
import { randomUUID } from "node:crypto"
import { existsSync, renameSync } from "node:fs"
import { DatabaseSync } from "node:sqlite"
import type { FileFacts } from "@knowledge-os/lake/queries"
import { handOffRules, registrationFor, type HandOffRules } from "./FolderWatch.ts"
import { pipelineTrace, traceFor } from "./PipelineProcess.ts"
import type { Registration } from "./PipelineQueue.ts"

/** One upload as the route hands it over, once the Lake has recorded the file. */
export interface UploadToHand {
  readonly revision?: boolean
  readonly operationId?: string
  readonly fileId: string
  readonly contentId: string
  /** The name the request carried; undefined when it had none. */
  readonly name: string | undefined
}

// The route reads this once when it is built. The default does nothing, so the route and its tests run
// with no pipeline, as `PipelineHandoff` lets a watch; `Pipeline.layer` provides the real one. It never
// fails its caller.
export const UploadHandoff = Context.Reference<(upload: UploadToHand) => Effect.Effect<void | false>>(
  "knowledge-os/server/UploadHandoff",
  { defaultValue: () => () => Effect.void }
)

// The name a file was first uploaded with, for a repeated upload to compare (Upload.ts): the kept name, or the object's
// current name where none is kept. The default knows none, so the route and its tests run with no pipeline.
export const UploadedAs = Context.Reference<(fileId: string) => string | undefined>(
  "knowledge-os/server/UploadedAs",
  { defaultValue: () => () => undefined }
)

export const fileName = "upload-names.sqlite"
const asideSuffix = ".unreadable"
const shape = 1
const firstWaitMs = 1_000
const longestWaitMs = 60_000
const writeAgainMs = 60_000

export type Timer = (run: () => void, ms: number) => () => void
const realTimer: Timer = (run, ms) => {
  const handle = setTimeout(run, ms)
  handle.unref()
  return () => clearTimeout(handle)
}

export interface UploadNamesOptions {
  /** The object's current name: used only where there is no row. */
  readonly currentName: (fileId: string) => string | undefined
  /** For tests: the clock of the waits. */
  readonly timer?: Timer
  /** The workspace whose uploads these are: its lines, written from the file's callbacks, name it (SPEC-102). */
  readonly workspace?: string
}

export interface UploadNames {
  /** The name the rule is asked about: the recorded one, `""` for a row with no name, else the current name, else `""`. */
  readonly nameFor: (fileId: string) => string
  readonly hasRow: (fileId: string) => boolean
  /** Whether the first read of the file has ended: it was read, set aside, or is of a newer shape. */
  readonly read: () => boolean
  readonly whenRead: Promise<void>
  /** The row in memory only: one synchronous step with the enqueue. */
  readonly remember: (fileId: string, name: string | undefined) => void
  /** Writes the row (and any pending ones) to the file; never throws. */
  readonly write: (fileId: string) => void
  readonly close: () => void
}

type Inspected = "empty" | "current" | "older" | "newer" | "bad"

// SQLite's primary result codes for "not a database" and "malformed": the file is not a record.
const notARecord = (error: unknown) => {
  const code = Number((error as { errcode?: unknown } | null)?.errcode)
  return (code & 0xff) === 26 || (code & 0xff) === 11
}

const errorClass = (error: unknown) => {
  const code = (error as { errcode?: unknown } | null)?.errcode
  if (typeof code === "number") return `sqlite_${code}`
  const named = (error as { code?: unknown } | null)?.code
  return typeof named === "string" ? named : error instanceof Error ? error.name : "unknown"
}

const inspect = (db: DatabaseSync): Inspected => {
  const version = Number((db.prepare("PRAGMA user_version").get() as { user_version: number }).user_version)
  const tables = db.prepare("SELECT name FROM sqlite_master WHERE type = 'table'").all() as Array<{ name: string }>
  if (version > shape) return "newer"
  if (tables.length === 0 && version === 0) return "empty"
  if (!tables.some((table) => table.name === "upload_names")) return "bad"
  const columns = (db.prepare("PRAGMA table_info(upload_names)").all() as Array<{ name: string }>).map((column) => column.name)
  if (columns.length !== 2 || columns[0] !== "file_id" || columns[1] !== "name") return "bad"
  return version === shape ? "current" : "older"
}

// One step per shape: `migrations[n]` turns shape n into shape n + 1, inside the one transaction. Shape 0 is the
// same table before the file said its shape.
const migrations: ReadonlyArray<(db: DatabaseSync) => void> = [() => {}]
const migrate = (db: DatabaseSync) => {
  db.exec("BEGIN IMMEDIATE")
  try {
    const from = Number((db.prepare("PRAGMA user_version").get() as { user_version: number }).user_version)
    for (let version = from; version < shape; version++) migrations[version]!(db)
    db.exec(`PRAGMA user_version = ${shape}`)
    db.exec("COMMIT")
  } catch (error) {
    try { db.exec("ROLLBACK") } catch { /* the original failure is the one to report */ }
    throw error
  }
}

const create = (db: DatabaseSync) => {
  db.exec("BEGIN IMMEDIATE")
  try {
    db.exec("CREATE TABLE upload_names (file_id TEXT PRIMARY KEY, name TEXT) WITHOUT ROWID")
    db.exec(`PRAGMA user_version = ${shape}`)
    db.exec("COMMIT")
  } catch (error) {
    try { db.exec("ROLLBACK") } catch { /* the original failure is the one to report */ }
    throw error
  }
}

export function makeUploadNames(file: string, options: UploadNamesOptions): UploadNames {
  const timer = options.timer ?? realTimer
  const log = traceFor(options.workspace)
  const rows = new Map<string, string | null>()
  const pending = new Set<string>()
  let ended = false
  let memoryOnly = false
  let failing = false
  let readFailureLogged = false
  let closed = false
  let cancelWrite: (() => void) | undefined
  let cancelRead: (() => void) | undefined
  let resolveRead!: () => void
  const whenRead = new Promise<void>((resolve) => { resolveRead = resolve })

  const setAside = () => {
    renameSync(file, file + asideSuffix)
    log("UploadNames", "UPLOAD_NAMES_SET_ASIDE", { reason: "not_a_record" }, 10)
  }

  const newerShape = () => {
    if (memoryOnly) return
    memoryOnly = true
    pending.clear()
    log("UploadNames", "UPLOAD_NAMES_NEWER_SHAPE", { shape }, 10)
  }

  /** Reads the file's rows: throws for a failure to try again, returns undefined where there is nothing to read. */
  const readFile = (): Map<string, string | null> | undefined => {
    if (!existsSync(file)) return undefined
    const db = new DatabaseSync(file)
    try {
      let state: Inspected
      try {
        state = inspect(db)
      } catch (error) {
        if (!notARecord(error)) throw error
        state = "bad"
      }
      if (state === "empty") return undefined
      if (state === "newer") return void newerShape()
      if (state === "bad") {
        db.close()
        setAside()
        return undefined
      }
      if (state === "older") migrate(db)
      const found = new Map<string, string | null>()
      for (const row of db.prepare("SELECT file_id, name FROM upload_names").all() as Array<{ file_id: string; name: string | null }>) {
        found.set(row.file_id, row.name)
      }
      return found
    } finally {
      try { db.close() } catch { /* already closed */ }
    }
  }

  /** Writes the pending rows; every row in memory when the file is new. Throws for a failure to try again. */
  const writeFile = (ids: ReadonlyArray<string>) => {
    for (let round = 0; ; round++) {
      let fresh = !existsSync(file)
      const db = new DatabaseSync(file)
      try {
        let state: Inspected
        try {
          state = inspect(db)
        } catch (error) {
          if (!notARecord(error)) throw error
          state = "bad"
        }
        if (state === "newer") return void newerShape()
        if (state === "bad") {
          // Something else is in the place of the record: put it aside and write a record of our own.
          if (round > 0) throw new Error("upload_names_unusable")
          db.close()
          setAside()
          continue
        }
        if (state === "empty") {
          create(db)
          fresh = true
        } else if (state === "older") migrate(db)
        db.exec("BEGIN IMMEDIATE")
        try {
          const insert = db.prepare("INSERT OR REPLACE INTO upload_names (file_id, name) VALUES (?, ?)")
          for (const id of fresh ? rows.keys() : ids) insert.run(id, rows.get(id) ?? null)
          db.exec("COMMIT")
        } catch (error) {
          try { db.exec("ROLLBACK") } catch { /* the original failure is the one to report */ }
          throw error
        }
        return
      } finally {
        try { db.close() } catch { /* already closed */ }
      }
    }
  }

  const flush = (owed = pending.size) => {
    if (!ended || memoryOnly || closed) return
    if (pending.size === 0) return
    cancelWrite?.()
    cancelWrite = undefined
    try {
      writeFile([...pending])
      pending.clear()
      if (failing) {
        failing = false
        log("UploadNames", "UPLOAD_NAMES_CAUGHT_UP", { written: owed })
      }
    } catch (error) {
      if (memoryOnly) return
      if (!failing) {
        failing = true
        log("UploadNames", "UPLOAD_NAME_NOT_WRITTEN", { error_class: errorClass(error), pending: pending.size }, 10)
      }
      cancelWrite = timer(() => { cancelWrite = undefined; flush() }, writeAgainMs)
    }
  }

  const firstRead = (wait: number) => {
    cancelRead = undefined
    if (closed) return
    try {
      const found = readFile()
      // The file's rows join those already in memory; file IDs never overlap.
      for (const [id, name] of found ?? []) if (!rows.has(id)) rows.set(id, name)
      ended = true
      resolveRead()
      flush()
    } catch (error) {
      if (!readFailureLogged) {
        readFailureLogged = true
        log("UploadNames", "UPLOAD_NAMES_READ_FAILED", { error_class: errorClass(error) }, 10)
      }
      cancelRead = timer(() => firstRead(Math.min(wait * 2, longestWaitMs)), wait)
    }
  }
  firstRead(firstWaitMs)

  return {
    nameFor: (fileId) => {
      const row = rows.get(fileId)
      return row === undefined ? options.currentName(fileId) ?? "" : row ?? ""
    },
    hasRow: (fileId) => rows.has(fileId),
    read: () => ended,
    whenRead,
    remember: (fileId, name) => {
      rows.set(fileId, name ?? null)
      if (!memoryOnly) pending.add(fileId)
    },
    write: (fileId) => {
      const owed = pending.size - (pending.has(fileId) ? 1 : 0)
      flush(owed)
    },
    close: () => {
      closed = true
      cancelRead?.()
      cancelWrite?.()
    }
  }
}

/**
 * The real `UploadHandoff`: one synchronous step. The row goes into memory, the version into the same intake as a
 * watched one (origin `upload`), then the row into the file. Every upload is enqueued; the dispatcher reads the PDF
 * prefix of one that is neither text nor media and ends it without a submission. It never fails its caller.
 */
export const makeUploadHandoff = (deps: {
  readonly names: UploadNames
  readonly enqueue: (registration: Registration, origin: "upload") => void
  readonly rules?: HandOffRules
}) =>
(upload: UploadToHand): Effect.Effect<void | false> =>
  Effect.sync(() => {
    try {
      // A revision must not replace the original spelling or change its extension.
      const keep = upload.revision && deps.names.hasRow(upload.fileId)
      const name = keep ? deps.names.nameFor(upload.fileId) : upload.name
      if (!keep) deps.names.remember(upload.fileId, name)
      deps.enqueue(registrationFor(upload.fileId, randomUUID(), upload.contentId, name ?? "", deps.rules ?? handOffRules), "upload")
      if (!keep) deps.names.write(upload.fileId)
    } catch (error) {
      pipelineTrace("UploadNames", "UPLOAD_HANDOFF_FAILED", {
        operation_id: upload.operationId, file_id: upload.fileId,
        digest: upload.contentId.slice("sha256:".length), error_class: errorClass(error)
      }, 10)
      return false as const
    }
  })

// A protected workspace has a verified history at startup and at every
// worker reconciliation. Its name map is local to that workspace. A new
// confirmed upload extends it synchronously before the queue sees the ID.
// Keep the ordinary name record for compatibility, without using a late or
// stale row to classify content. Recovery and replay never rewrite the file.
export function protectedUploadNames(cache: UploadNames) {
  const originals = new Map<string, string>()
  const names: UploadNames = {
    ...cache,
    nameFor: (id) => originals.get(id) ?? "",
    hasRow: (id) => originals.has(id),
    read: () => true,
    whenRead: Promise.resolve(),
    remember: (id, name) => {
      originals.set(id, name ?? "")
      cache.remember(id, name)
    }
  }
  const load = (files: ReadonlyMap<string, { readonly original: string }>) => {
    let missing = 0
    let stale = 0
    for (const [id, file] of files) {
      originals.set(id, file.original)
      if (!cache.hasRow(id)) missing++
      else if (cache.nameFor(id) !== file.original) stale++
    }
    return { uploads: files.size, missing, stale }
  }
  return { names, load }
}

/** Every upload's current version, registered by `nameFor`: what reconciliation walks besides the watched folders. */
export const uploadRegistrations = (deps: {
  readonly names: UploadNames
  readonly files: () => ReadonlyArray<FileFacts>
  readonly rules?: HandOffRules
}) => {
  const run = randomUUID()
  const registrations: Array<Registration> = []
  let byCurrentName = 0
  for (const file of deps.files()) {
    if (file.folderId !== null || file.version === null) continue
    if (!deps.names.hasRow(file.id)) byCurrentName += 1
    registrations.push(registrationFor(file.id, run, file.version.contentId, deps.names.nameFor(file.id), deps.rules ?? handOffRules))
  }
  return { registrations, uploads: registrations.length, byCurrentName }
}
