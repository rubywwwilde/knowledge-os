// What an old local copy of the Lake still holds that the server never took (the banner in Layout.tsx).
//
// After an installation switch the browser keeps the previous installation's copy in its private file
// system, on purpose: it may hold edits that never reached a server. That a copy exists says nothing about
// whether it does, so this reads the copy's event log, read only, in memory. LiveStore 0.5 keeps it as
// `eventlog.db` inside `livestore-<store>@<format>/`, in a file of the SQLite "access handle pool"
// (@livestore/sqlite-wasm, opfs-sah-pool.ts): each pool file starts with a 4096-byte header that names the
// logical path and carries a digest of it, and the database bytes follow. LiveStore itself finds the events
// still to send on boot the same way (make-leader-thread-layer.ts, `getInitialSyncState`): the rows of
// `eventlog` after `head` of `__livestore_sync_status`, the last global number a pull brought. A rebase
// deletes the rolled back rows (materialize-event.ts, `rollback`), so none stay behind.
//
// That holds once a pull has ended. LiveStore saves the head first, and only then rolls back this browser's
// unsent events and writes the pulled ones, each in a write of its own (LeaderSyncProcessor.ts,
// `onNewPullChunk`; docs/architecture.md, "Starting after a pull stopped halfway"). A browser stopped in between
// leaves a head that passes over unsent edits. The log shows it in two ways, and either makes the answer "unknown":
//
// - The head is past the last event for the server: rows are missing, and unsent ones may be among them.
// - An event at or before the head was never confirmed. An event another device made is written with the server's
//   metadata; one of this browser's own gets it when a pull brings it back (eventlog.ts, `updateSyncMetadataForDb`),
//   except after a rebase: LiveStore looks for the same number and generation, and the server's has generation 0.
//
// So one case stays unseen: edits made on top of this browser's own rebased events, which carry a generation above
// 0 as well, and passed over by a stopped pull. They look like the confirmed ones any two browsers that edit at once
// leave, so the number given is "at least". The other way round, a copy whose edits all arrived can still get a
// notice, which the person can close: when the browser stopped in the moment between the server taking the last edit
// and the pull that brings it back being saved; when a pull was stopped halfway but its rebased events had already gone
// out (LiveStore sends them before it rolls back); or when one page of a pull both confirmed an edit and rebased the next.
//
// Nothing here writes to, locks or deletes a copy, and the SQLite code is loaded only when a copy exists.
// An answer of "none unsent" is given only when every step of the read was plain; a doubt it can see is "unknown".

export type Verdict = number | "unknown"

export interface FileLike {
  readonly size: number
  readonly lastModified: number
  slice(start: number, end?: number): { arrayBuffer(): Promise<ArrayBuffer> }
}

export interface Folder {
  entries(): AsyncIterable<[string, { readonly kind?: string; getFile?: () => Promise<FileLike> }]>
}

export interface Root {
  getDirectoryHandle(name: string): Promise<Folder>
}

/** A read only SQL window on a database held in memory. */
export interface Reader {
  select(sql: string): ReadonlyArray<ReadonlyArray<unknown>>
  close(): void
}

export type OpenDatabase = (bytes: Uint8Array<ArrayBuffer>) => Promise<Reader>

export interface Memory {
  getItem(key: string): string | null
  setItem(key: string, value: string): void
}

export interface Deps {
  readonly open: OpenDatabase
  /**
   * Whether another tab has this store open (a Web Lock held by its shared worker). Rejects when unknown. A browser without
   * shared workers runs LiveStore in its single-tab mode, which takes no such lock: an old tab open there isn't seen, but a
   * write under way leaves a journal ("unknown"), and a later one changes the file's time, so the next page reads it again.
   */
  readonly held: (storeId: string) => Promise<boolean>
  readonly memory: Memory | undefined
}

export interface OldCopy {
  readonly name: string
  readonly storeId: string
}

/** What the banner says: the changes counted, whether some copy may hold others, and what was seen. */
export interface Notice {
  readonly unsent: number
  readonly doubtful: boolean
  /** Whether the browser refused to show its storage, so it isn't known if there is an old copy at all. */
  readonly unchecked: boolean
  /** One entry per copy that is not known to be empty: folder, size and time of its files, verdict. */
  readonly seen: ReadonlyArray<string>
}

/** The notice when the browser's private storage can't be opened or listed. Its entry is no copy's, so closing it hides no copy found later. */
export const storageRefused: Notice = { unsent: 0, doubtful: true, unchecked: true, seen: ["storage|unreadable|unknown"] }

// The header of a pool file (the same constants as opfs-sah-pool.ts).
const HEADER_MAX_PATH_SIZE = 512
const HEADER_CORPUS_SIZE = HEADER_MAX_PATH_SIZE + 4
const HEADER_OFFSET_DIGEST = HEADER_CORPUS_SIZE
const HEADER_DIGEST_SIZE = 8
const HEADER_OFFSET_DATA = 4096

const digestOf = (corpus: Uint8Array): Uint32Array => {
  if (corpus[0] === 0) return new Uint32Array([0xfe_cc_5f_80, 0xac_ce_c0_37])
  let h1 = 0xde_ad_be_ef
  let h2 = 0x41_c6_ce_57
  for (const value of corpus) {
    h1 = Math.imul(h1 ^ value, 2_654_435_761)
    h2 = Math.imul(h2 ^ value, 1_597_334_677)
  }
  h1 = Math.imul(h1 ^ (h1 >>> 16), 2_246_822_507) ^ Math.imul(h2 ^ (h2 >>> 13), 3_266_489_909)
  h2 = Math.imul(h2 ^ (h2 >>> 16), 2_246_822_507) ^ Math.imul(h1 ^ (h1 >>> 13), 3_266_489_909)
  return new Uint32Array([h1 >>> 0, h2 >>> 0])
}

/** The logical path a pool file holds, or "" when the file is unassociated or its header is damaged. */
const pathOf = async (file: FileLike): Promise<string> => {
  if (file.size < HEADER_OFFSET_DATA) return ""
  const corpus = new Uint8Array(await file.slice(0, HEADER_CORPUS_SIZE).arrayBuffer())
  const stored = new Uint32Array(await file.slice(HEADER_OFFSET_DIGEST, HEADER_OFFSET_DIGEST + HEADER_DIGEST_SIZE).arrayBuffer())
  const computed = digestOf(corpus)
  if (!stored.every((value, i) => value === computed[i])) return ""
  const end = corpus.indexOf(0)
  return end <= 0 ? "" : new TextDecoder().decode(corpus.subarray(0, end))
}

const MAIN = "/eventlog.db"

interface Files {
  /** Size and time of every pool file that holds the event log or something beside it (journal, WAL). */
  readonly fingerprint: string
  readonly main: FileLike | undefined
  /** Whether a file beside the main one holds bytes: a journal or WAL that may hold changes the main file lacks. */
  readonly leftover: boolean
}

const filesOf = async (folder: Folder): Promise<Files> => {
  const found: Array<[string, FileLike]> = []
  for await (const [, entry] of folder.entries()) {
    if (entry.kind !== "file" || entry.getFile === undefined) continue
    const file = await entry.getFile()
    const path = await pathOf(file)
    if (path.startsWith(MAIN)) found.push([path, file])
  }
  found.sort(([a], [b]) => a < b ? -1 : a > b ? 1 : 0)
  return {
    fingerprint: found.map(([path, file]) => `${path}:${file.size}:${file.lastModified}`).join(","),
    main: found.find(([path]) => path === MAIN)?.[1],
    leftover: found.some(([path, file]) => path !== MAIN && file.size > HEADER_OFFSET_DATA)
  }
}

const SQLITE_MAGIC = "SQLite format 3\0"
const WAL_FILE_FORMAT = 2

const count = (reader: Reader, sql: string): number | undefined => {
  const value = reader.select(sql)[0]?.[0]
  return typeof value === "number" && Number.isInteger(value) ? value : undefined
}

const countUnsent = async (main: FileLike, open: OpenDatabase): Promise<Verdict> => {
  const bytes = new Uint8Array(await main.slice(HEADER_OFFSET_DATA).arrayBuffer())
  if (bytes.length < 100 || new TextDecoder().decode(bytes.subarray(0, 16)) !== SQLITE_MAGIC) return "unknown"
  // Bytes 18 and 19 are the write and read versions of the file format; 2 means a write-ahead log, whose changes sit outside this file.
  if (bytes[18] === WAL_FILE_FORMAT || bytes[19] === WAL_FILE_FORMAT) return "unknown"
  const reader = await open(bytes)
  try {
    const tables = reader.select("select name from sqlite_master where type = 'table' and name in ('eventlog', '__livestore_sync_status')")
    if (tables.length !== 2) return "unknown"
    const total = count(reader, "select count(*) from eventlog")
    if (total === undefined) return "unknown"
    const heads = reader.select("select head from __livestore_sync_status")
    if (heads.length === 0) return total === 0 ? 0 : "unknown"
    const head = heads[0]?.[0]
    if (heads.length !== 1 || typeof head !== "number" || !Number.isInteger(head)) return "unknown"
    // Client number 0 marks an event for the server. A client-only event (the screen's own state: open tabs, expanded types)
    // keeps the global number of the event before it and counts up the client number (EventSequenceNumber, `nextPair`);
    // LiveStore never sends it, so it is not an edit the server lacks.
    const forServer = "from eventlog where seqNumClient = 0"
    // The two marks of a stopped pull (at the top). The root of an empty log is number 0.
    const last = count(reader, `select ifnull(max(seqNumGlobal), 0) ${forServer}`)
    const unconfirmed = count(
      reader,
      `select count(*) ${forServer} and seqNumGlobal <= ${head} and seqNumRebaseGeneration = 0 and json_extract(syncMetadataJson, '$._tag') is not 'Some'`
    )
    if (last === undefined || head > last || unconfirmed !== 0) return "unknown"
    return count(reader, `select count(*) ${forServer} and seqNumGlobal > ${head}`) ?? "unknown"
  } finally {
    reader.close()
  }
}

// The verdicts are kept per folder, for the same size and time of its files, so a large log is not read on every page. This
// storage is shared by every workspace of the site, and a page looks only at its own workspace's copies, so what is written
// here replaces the entries of those folders and keeps the others. With one entry per folder, and folders that only clearing
// the site's data removes (this storage with them), neither list outgrows the copies the browser keeps.
const VERDICTS_KEY = "knowledge-os-old-copy-verdicts"
const CLOSED_KEY = "knowledge-os-old-copy-closed"

type Remembered = Record<string, { readonly fingerprint: string; readonly verdict: Verdict }>

const recall = (memory: Memory | undefined, key: string): unknown => {
  try {
    const text = memory?.getItem(key)
    return text === null || text === undefined ? undefined : JSON.parse(text)
  } catch {
    return undefined
  }
}

const remember = (memory: Memory | undefined, key: string, value: unknown) => {
  try {
    memory?.setItem(key, JSON.stringify(value))
  } catch {
    // The storage is full or refused: the next page reads again, or shows the banner again.
  }
}

const validVerdict = (value: unknown): value is Verdict =>
  value === "unknown" || (typeof value === "number" && Number.isInteger(value) && value >= 0)

const rememberedVerdicts = (memory: Memory | undefined): Remembered => {
  const stored = recall(memory, VERDICTS_KEY)
  if (typeof stored !== "object" || stored === null) return {}
  const kept: Remembered = {}
  for (const [name, entry] of Object.entries(stored)) {
    if (typeof entry === "object" && entry !== null && "fingerprint" in entry && typeof entry.fingerprint === "string" && "verdict" in entry && validVerdict(entry.verdict)) {
      kept[name] = { fingerprint: entry.fingerprint, verdict: entry.verdict }
    }
  }
  return kept
}

const verdictOf = async (root: Root, copy: OldCopy, deps: Deps, remembered: Remembered, fresh: Remembered): Promise<{ fingerprint: string; verdict: Verdict }> => {
  let fingerprint = "unreadable"
  try {
    const files = await filesOf(await root.getDirectoryHandle(copy.name))
    fingerprint = files.fingerprint
    // An old tab still open can be writing right now: what is read then may be torn, and is never cached.
    if (await deps.held(copy.storeId)) return { fingerprint, verdict: "unknown" }
    const known = remembered[copy.name]
    if (known?.fingerprint === fingerprint) {
      fresh[copy.name] = known
      return known
    }
    const verdict = files.main === undefined || files.leftover ? "unknown" : await countUnsent(files.main, deps.open)
    // A read that failed may succeed later, so only an answer the bytes gave is kept.
    fresh[copy.name] = { fingerprint, verdict }
    return { fingerprint, verdict }
  } catch {
    return { fingerprint, verdict: "unknown" }
  }
}

/** Reads every old copy and says what the banner should say, or nothing when each is certainly without unsent changes. */
export const assess = async (root: Root, copies: ReadonlyArray<OldCopy>, deps: Deps): Promise<Notice | undefined> => {
  if (copies.length === 0) return undefined
  const remembered = rememberedVerdicts(deps.memory)
  const fresh: Remembered = {}
  let unsent = 0
  let doubtful = false
  const seen: Array<string> = []
  for (const copy of copies) {
    const { fingerprint, verdict } = await verdictOf(root, copy, deps, remembered, fresh)
    if (verdict === "unknown") doubtful = true
    else unsent += verdict
    if (verdict !== 0) seen.push(`${copy.name}|${fingerprint}|${verdict}`)
  }
  // Recalled again: another workspace's page may have written its own while this one read.
  const others = Object.entries(rememberedVerdicts(deps.memory)).filter(([name]) => !copies.some((copy) => copy.name === name))
  remember(deps.memory, VERDICTS_KEY, { ...Object.fromEntries(others), ...fresh })
  return seen.length === 0 ? undefined : { unsent, doubtful, unchecked: false, seen: seen.toSorted() }
}

const closings = (memory: Memory | undefined): ReadonlyArray<string> => {
  const stored = recall(memory, CLOSED_KEY)
  return Array.isArray(stored) ? stored.filter((entry): entry is string => typeof entry === "string") : []
}

// An entry starts with the folder's name, which has no "|" in it.
const folderOf = (entry: string) => entry.slice(0, entry.indexOf("|"))

/** Whether the person has closed the banner for exactly what it shows now: the same copies, as they were. */
export const isClosed = (notice: Notice, memory: Memory | undefined): boolean => {
  const closed = new Set(closings(memory))
  return notice.seen.every((entry) => closed.has(entry))
}

/** Remembers the closing, in this browser, for these copies as they are now. Nothing of the copies is touched. */
export const close = (notice: Notice, memory: Memory | undefined) => {
  const folders = new Set(notice.seen.map(folderOf))
  remember(memory, CLOSED_KEY, [...closings(memory).filter((entry) => !folders.has(folderOf(entry))), ...notice.seen])
}

/** The words of the banner. The number is a lower bound, for the reason given at the top. */
export const wording = (notice: Pick<Notice, "unsent" | "doubtful" | "unchecked">): string => {
  const counted = `This browser holds at least ${notice.unsent === 1 ? "1 change" : `${notice.unsent} changes`} from a previous installation that the server had not confirmed`
  const known = notice.unchecked
    ? "The app could not check whether this browser holds edits from a previous installation. If it does, they were not imported."
    : notice.unsent === 0
      ? "This browser may still hold edits from a previous installation that the server never received. They were not imported."
      : notice.doubtful
        ? `${counted}, and another old copy may hold more. None of this was imported.`
        : `${counted}. ${notice.unsent === 1 ? "It was" : "They were"} not imported.`
  return `${known} Keep this site's data in the browser: clearing it deletes the old copy. If an old tab of the app is still open, copy the edits from it. Otherwise ask whoever installed the app. Do not start the old version yourself.`
}

let sqlite: Promise<(bytes: Uint8Array<ArrayBuffer>) => Reader> | undefined

// LiveStore's own WebAssembly build of SQLite, which the Lake already loads. Imported only when a copy exists.
const load = async () => {
  const [{ Factory }, { default: factory }, constants] = await Promise.all([
    import("@livestore/wa-sqlite"),
    import("@livestore/wa-sqlite/dist/wa-sqlite.mjs"),
    import("@livestore/wa-sqlite/src/sqlite-constants.js")
  ])
  return makeOpen(Factory(await factory()), constants.SQLITE_ROW)
}

export const makeOpen = (sqlite3: ReturnType<typeof import("@livestore/wa-sqlite").Factory>, row: number) =>
(bytes: Uint8Array<ArrayBuffer>): Reader => {
  const FREE_ON_CLOSE = 1
  const READONLY = 4
  const db = sqlite3.open_v2Sync(":memory:")
  const closeIt = () => void sqlite3.close(db)
  // The bytes are copied into the module's memory; the old copy's files are never opened for writing.
  if (sqlite3.deserialize(db, "main", bytes, bytes.length, bytes.length, FREE_ON_CLOSE | READONLY) !== 0) {
    closeIt()
    throw new Error("The old copy is not a readable database")
  }
  return {
    select: (sql) => {
      const rows: Array<Array<unknown>> = []
      for (const statement of sqlite3.statements(db, sql, { unscoped: true })) {
        while (sqlite3.step(statement) === row) rows.push(sqlite3.row(statement))
        sqlite3.finalize(statement)
      }
      return rows
    },
    close: closeIt
  }
}

export const openWithWaSqlite: OpenDatabase = async (bytes) => {
  sqlite ??= load()
  return (await sqlite)(bytes)
}
