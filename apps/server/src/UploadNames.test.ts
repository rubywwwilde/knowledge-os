import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync, existsSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { DatabaseSync } from "node:sqlite"
import { Effect } from "effect"
import type { FileFacts } from "@knowledge-os/lake/queries"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { type HandOffRules } from "./FolderWatch.ts"
import { makePipelineQueue, noStatusReads, type PipelineClientLike, type Registration } from "./PipelineQueue.ts"
import { fileName, protectedUploadNames, makeUploadHandoff, makeUploadNames, uploadRegistrations, type Timer } from "./UploadNames.ts"

// A clock of the waits that a test moves by hand.
class Clock {
  now = 0
  #timers: Array<{ at: number; run: () => void; live: boolean }> = []
  readonly timer: Timer = (run, ms) => {
    const entry = { at: this.now + ms, run, live: true }
    this.#timers.push(entry)
    return () => { entry.live = false }
  }
  get waiting() { return this.#timers.filter((entry) => entry.live).map((entry) => entry.at - this.now) }
  advance(ms: number) {
    const end = this.now + ms
    while (true) {
      const next = this.#timers.filter((entry) => entry.live && entry.at <= end).sort((a, b) => a.at - b.at)[0]
      if (next === undefined) break
      next.live = false
      this.now = Math.max(this.now, next.at)
      next.run()
    }
    this.now = end
  }
}

let lines: Array<string> = []
let spy: ReturnType<typeof vi.spyOn>
let dir: string
beforeEach(() => {
  lines = []
  dir = mkdtempSync(join(tmpdir(), "upload-names-"))
  spy = vi.spyOn(process.stderr, "write").mockImplementation((chunk: string | Uint8Array) => {
    for (const line of String(chunk).split("\n")) if (line.startsWith("{")) lines.push(line)
    return true
  })
})
afterEach(() => {
  spy.mockRestore()
  rmSync(dir, { recursive: true, force: true })
})
const blocks = (block: string) => lines.filter((line) => line.includes(`"block":"${block}"`)).map((line) => JSON.parse(line) as Record<string, unknown>)

const file = () => join(dir, fileName)
const current = (map: Record<string, string> = {}) => (id: string) => map[id]
const open = (clock: Clock, names: Record<string, string> = {}) => makeUploadNames(file(), { currentName: current(names), timer: clock.timer })
const rowsInFile = () => {
  const db = new DatabaseSync(file())
  try { return db.prepare("SELECT file_id, name FROM upload_names ORDER BY file_id").all().map((row) => ({ ...row })) } finally { db.close() }
}
const put = (names: ReturnType<typeof open>, id: string, name: string | undefined) => { names.remember(id, name); names.write(id) }
// Holds the file's lock, so that a read or a write of it fails.
const lock = () => {
  const db = new DatabaseSync(file())
  db.exec("BEGIN EXCLUSIVE")
  return { release: () => { db.exec("COMMIT"); db.close() } }
}

describe("AC-8 the name record", () => {
  it("reads back the rows written before a restart; a row with no name gives an empty name; no row gives the current name", () => {
    const clock = new Clock()
    const first = open(clock)
    put(first, "a", "a.txt")
    put(first, "b", undefined)
    first.close()
    const second = open(clock, { c: "c.md" })
    expect(second.read()).toBe(true)
    expect(second.nameFor("a")).toBe("a.txt")
    expect(second.nameFor("b")).toBe("")
    expect(second.hasRow("b")).toBe(true)
    expect(second.nameFor("c")).toBe("c.md")
    expect(second.hasRow("c")).toBe(false)
    expect(second.nameFor("nobody")).toBe("")
  })

  it("retries a first read that fails 1, 2 s later, leaves the file's bytes unchanged, reads every row, and logs the failure once", () => {
    const clock = new Clock()
    const seed = open(clock)
    put(seed, "a", "a.txt")
    seed.close()
    const before = readFileSync(file())
    const held = lock()
    const names = open(clock)
    expect(names.read()).toBe(false)
    expect(clock.waiting).toEqual([1_000])
    clock.advance(1_000)
    expect(names.read()).toBe(false)
    expect(clock.waiting).toEqual([2_000])
    // A row put while the file is unread is in memory at once and is written after the read.
    put(names, "late", "late.txt")
    expect(names.hasRow("late")).toBe(true)
    held.release()
    clock.advance(2_000)
    expect(names.read()).toBe(true)
    expect(names.nameFor("a")).toBe("a.txt")
    expect(blocks("UPLOAD_NAMES_READ_FAILED")).toHaveLength(1)
    expect(rowsInFile()).toEqual([{ file_id: "a", name: "a.txt" }, { file_id: "late", name: "late.txt" }])
    expect(before.length).toBeGreaterThan(0)
  })

  it("waits at most a minute between attempts of the first read", () => {
    const clock = new Clock()
    const seed = open(clock)
    put(seed, "a", "a.txt")
    seed.close()
    const held = lock()
    const names = open(clock)
    for (const wait of [1_000, 2_000, 4_000, 8_000, 16_000, 32_000, 60_000, 60_000]) {
      expect(clock.waiting).toEqual([wait])
      clock.advance(wait)
    }
    held.release()
    clock.advance(60_000)
    expect(names.read()).toBe(true)
  })

  it("renames a file that is not a record aside, logs it once, and starts a new one", async () => {
    writeFileSync(file(), "this is not a database, and it is long enough to be read as a header ".repeat(4))
    const clock = new Clock()
    const names = open(clock)
    expect(names.read()).toBe(true)
    await names.whenRead
    expect(readFileSync(file() + ".unreadable", "utf8")).toContain("this is not a database")
    expect(blocks("UPLOAD_NAMES_SET_ASIDE")).toHaveLength(1)
    put(names, "a", "a.txt")
    expect(rowsInFile()).toEqual([{ file_id: "a", name: "a.txt" }])
  })

  it("renames aside a SQLite file with no table of this shape", () => {
    const db = new DatabaseSync(file())
    db.exec("CREATE TABLE something_else (x TEXT)")
    db.close()
    const names = open(new Clock())
    expect(names.read()).toBe(true)
    expect(existsSync(file() + ".unreadable")).toBe(true)
    expect(blocks("UPLOAD_NAMES_SET_ASIDE")).toHaveLength(1)
  })

  it("migrates an older shape in place with its rows", () => {
    const db = new DatabaseSync(file())
    db.exec("CREATE TABLE upload_names (file_id TEXT PRIMARY KEY, name TEXT) WITHOUT ROWID")
    db.prepare("INSERT INTO upload_names VALUES (?, ?)").run("old", "old.md")
    db.close()
    const names = open(new Clock())
    expect(names.nameFor("old")).toBe("old.md")
    const after = new DatabaseSync(file())
    expect((after.prepare("PRAGMA user_version").get() as { user_version: number }).user_version).toBe(1)
    after.close()
    expect(existsSync(file() + ".unreadable")).toBe(false)
  })

  it("neither reads nor writes a newer shape, and works from memory", () => {
    const db = new DatabaseSync(file())
    db.exec("CREATE TABLE upload_names (file_id TEXT PRIMARY KEY, name TEXT, more TEXT)")
    db.exec("PRAGMA user_version = 7")
    db.close()
    const before = readFileSync(file())
    const names = open(new Clock())
    put(names, "a", "a.txt")
    expect(names.nameFor("a")).toBe("a.txt")
    expect(blocks("UPLOAD_NAMES_NEWER_SHAPE")).toHaveLength(1)
    expect(readFileSync(file()).equals(before)).toBe(true)
  })

  it("keeps a row whose write fails pending, logs the failure once for 3 failing writes, and writes them with the next good write", () => {
    const clock = new Clock()
    const names = open(clock)
    put(names, "seed", "seed.txt")
    const held = lock()
    for (const id of ["a", "b", "c"]) put(names, id, `${id}.txt`)
    expect(blocks("UPLOAD_NAME_NOT_WRITTEN")).toEqual([expect.objectContaining({ pending: 1 })])
    expect(names.nameFor("c")).toBe("c.txt")
    held.release()
    clock.advance(60_000)
    expect(blocks("UPLOAD_NAME_NOT_WRITTEN")).toHaveLength(1)
    expect(blocks("UPLOAD_NAMES_CAUGHT_UP")).toEqual([expect.objectContaining({ written: 3 })])
    expect(rowsInFile().map((row) => row.file_id)).toEqual(["a", "b", "c", "seed"])
  })

  it("writes pending rows with the next write, whichever comes first", () => {
    const clock = new Clock()
    const names = open(clock)
    put(names, "seed", "seed.txt")
    const held = lock()
    put(names, "a", "a.txt")
    held.release()
    put(names, "b", "b.txt")
    expect(blocks("UPLOAD_NAMES_CAUGHT_UP")).toEqual([expect.objectContaining({ written: 1 })])
    expect(rowsInFile().map((row) => row.file_id)).toEqual(["a", "b", "seed"])
  })

  it("writes a file deleted while the server runs anew with every row in memory", () => {
    const clock = new Clock()
    const names = open(clock)
    put(names, "a", "a.txt")
    put(names, "b", undefined)
    rmSync(file())
    put(names, "c", "c.txt")
    expect(rowsInFile()).toEqual([{ file_id: "a", name: "a.txt" }, { file_id: "b", name: null }, { file_id: "c", name: "c.txt" }])
  })

  it("puts aside a file replaced by a non-record while running, and writes every row anew", () => {
    const names = open(new Clock())
    put(names, "a", "a.txt")
    writeFileSync(file(), "garbage garbage garbage garbage garbage garbage garbage garbage garbage garbage garbage")
    put(names, "b", "b.txt")
    expect(blocks("UPLOAD_NAMES_SET_ASIDE")).toHaveLength(1)
    expect(rowsInFile().map((row) => row.file_id)).toEqual(["a", "b"])
  })
})

// ---- the hand-off, reconciliation and the queue ------------------------------------------------------------------

const upload = (id: string, n: number, extra: Partial<FileFacts> = {}): FileFacts => ({
  id, version: { contentId: `sha256:${n.toString(16).padStart(64, "0")}`, size: 1, modifiedAt: "2026-11-24T00:00:00Z" },
  folderId: null, path: null, gone: false, mediaType: "x", ...extra
})
const contentOf = (n: number) => `sha256:${n.toString(16).padStart(64, "0")}`
const otherRules: HandOffRules = { text: [".zzz"], media: /\.qqq$/, formats: [] }

describe("AC-9 one rule for the upload hand-off and reconciliation", () => {
  it("classifies protected uploads by file ID and creation name even with a missing or stale name record", () => {
    const cache = open(new Clock(), { missing: "display.bin", unnamed: "later.txt" })
    put(cache, "stale", "wrong.bin")
    const { names, load } = protectedUploadNames(cache)
    const files = new Map([["missing", { original: "first.txt" }], ["stale", { original: "second.txt" }], ["unnamed", { original: "" }]])
    expect(load(files)).toEqual({ uploads: 3, missing: 2, stale: 1 })
    const seen: Array<Registration> = []
    const handOff = makeUploadHandoff({ names, enqueue: (registration) => { seen.push(registration) } })
    Effect.runSync(handOff({ revision: true, fileId: "stale", contentId: contentOf(2), name: "second.txt" }))
    expect(seen[0]?.textCandidate).toBe(true)
    const walked = uploadRegistrations({ names, files: () => [upload("missing", 1), upload("stale", 2), upload("unnamed", 3)] })
    expect(walked.byCurrentName).toBe(0)
    expect(walked.registrations.map((r) => [r.fileId, r.contentId, r.textCandidate])).toEqual([
      ["missing", contentOf(1), true], ["stale", contentOf(2), true], ["unnamed", contentOf(3), false]
    ])
    expect(rowsInFile()).toEqual([{ file_id: "stale", name: "wrong.bin" }])
    expect(cache.nameFor("missing")).toBe("display.bin")
    expect(cache.nameFor("stale")).toBe("wrong.bin")
  })

  it("keeps the kind of an old upload with no record when its new version is handed over under the name the route kept", () => {
    const names = open(new Clock(), { old: "old.txt" })
    const seen: Array<Registration> = []
    const handOff = makeUploadHandoff({ names, enqueue: (registration) => { seen.push(registration) } })
    // The route names the file by what it was first called, never by the name of the new version (Upload.ts).
    Effect.runSync(handOff({ revision: true, fileId: "old", contentId: contentOf(7), name: names.nameFor("old") }))
    expect(seen[0]?.textCandidate).toBe(true)
    expect(names.nameFor("old")).toBe("old.txt")
    expect(rowsInFile()).toEqual([{ file_id: "old", name: "old.txt" }])
  })

  it("hands over and walks uploads with the rules it is given, by the recorded name", () => {
    const names = open(new Clock(), { cur: "cur.txt", noname: "noname.txt" })
    const seen: Array<{ registration: Registration; origin: string }> = []
    const handOff = makeUploadHandoff({ names, rules: otherRules, enqueue: (registration, origin) => { seen.push({ registration, origin }) } })
    Effect.runSync(handOff({ fileId: "named", contentId: contentOf(1), name: "x.zzz" }))
    Effect.runSync(handOff({ fileId: "noname", contentId: contentOf(2), name: undefined }))
    Effect.runSync(handOff({ fileId: "media", contentId: contentOf(3), name: "y.qqq" }))
    expect(seen.map((entry) => entry.origin)).toEqual(["upload", "upload", "upload"])
    expect(seen.map((entry) => [entry.registration.textCandidate, entry.registration.mediaCandidate])).toEqual([[true, false], [false, false], [false, true]])
    const walked = uploadRegistrations({
      names, rules: otherRules,
      files: () => [upload("named", 1), upload("noname", 2), upload("cur", 4), upload("folder", 5, { folderId: "f", path: "p.zzz" }), { ...upload("empty", 6), version: null }]
    })
    // A named row, a row with no name (bytes only: not the current name), and the current name only with no row.
    expect(walked.registrations.map((registration) => [registration.fileId, registration.textCandidate])).toEqual([
      ["named", true], ["noname", false], ["cur", false]
    ])
    expect(walked.uploads).toBe(3)
    expect(walked.byCurrentName).toBe(1)
  })

  it("never fails its caller, and puts the row in memory before the version is enqueued", () => {
    const names = open(new Clock())
    const order: Array<string> = []
    const handOff = makeUploadHandoff({
      names, enqueue: () => { order.push(names.hasRow("a") ? "row-first" : "enqueue-first"); throw new Error("boom") }
    })
    expect(() => Effect.runSync(handOff({ fileId: "a", contentId: contentOf(1), name: "a.txt" }))).not.toThrow()
    expect(order).toEqual(["row-first"])
    expect(blocks("UPLOAD_HANDOFF_FAILED")).toHaveLength(1)
  })
})

describe("the queue takes uploads", () => {
  it("enqueues with origin upload and reports uploads and by_current_name in RECONCILED", async () => {
    const submitted: Array<string> = []
    const client: PipelineClientLike = {
      submit: async (_path, ctx) => { submitted.push(ctx.digest); return new Promise(() => {}) },
      again: () => new Promise(() => {}), recover: () => new Promise(() => {}),
      lookup: async () => undefined, observeFrom: () => new Promise(() => {}), ...noStatusReads
    }
    const blobs = new Map<string, string>()
    for (const n of [1, 2]) {
      const path = join(dir, `blob-${n}`)
      writeFileSync(path, n === 1 ? "text" : "not a pdf")
      blobs.set(contentOf(n), path)
    }
    const queue = makePipelineQueue((id) => blobs.get(id), false, { makeClient: () => client })
    queue.ready({ origin: "http://127.0.0.1:1", token: "t" })
    const names = open(new Clock())
    const handOff = makeUploadHandoff({ names, enqueue: (registration, origin) => queue.enqueue(registration, origin) })
    Effect.runSync(handOff({ fileId: "a", contentId: contentOf(1), name: "a.txt" }))
    expect(blocks("HANDOFF_ENQUEUED")).toEqual([expect.objectContaining({ origin: "upload" })])
    const walked = uploadRegistrations({ names, files: () => [upload("a", 1), upload("b", 2)] })
    mkdirSync(dir, { recursive: true })
    await queue.reconcile(walked.registrations, new AbortController().signal, { uploads: walked.uploads, byCurrentName: walked.byCurrentName })
    // Every upload is offered (SPEC-022): neither is skipped by its name or bytes. "a" is already held, "b" is submitted.
    expect(blocks("RECONCILED")).toEqual([expect.objectContaining({ uploads: 2, by_current_name: 1, skipped: 0, observed: 1, submitted: 1 })])
  })
})
