import { assert, describe, it } from "@effect/vitest"
import { mkdtempSync, readdirSync, readFileSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { DatabaseSync } from "node:sqlite"
import { graphState } from "./GraphNotes.ts"

const content = "sha256:" + "c".repeat(64), one = "sha256:" + "1".repeat(64), two = "sha256:" + "2".repeat(64)

// A store with the columns the module writes; each run is `[note, result, reason, mode]` in the order they began.
const store = (runs: ReadonlyArray<readonly [string, string | null, string | null, string?]>, modeColumn = true) => {
  const dir = mkdtempSync(join(tmpdir(), "graph-notes-"))
  const db = new DatabaseSync(join(dir, "graph.sqlite"))
  db.exec(`CREATE TABLE run_runs (run TEXT PRIMARY KEY, source_content_id TEXT, note_content_id TEXT, started_at TEXT, finished_at TEXT, result TEXT, reason TEXT${modeColumn ? ", mode TEXT" : ""})`)
  runs.forEach(([note, result, reason, mode], i) => {
    const marks = modeColumn ? "?,?,?,?,?,?,?,?" : "?,?,?,?,?,?,?"
    db.prepare(`INSERT INTO run_runs VALUES (${marks})`).run(`r${i}`, content, note, "2026-12-01T00:00:0" + i, result === null ? null : "2026-12-01T00:01:0" + i,
      result, reason, ...(modeColumn ? [mode ?? "single"] : []))
  })
  db.close()
  return dir
}
const stateOf = (runs: Parameters<typeof store>[0], note: string | null | undefined = one) => graphState(store(runs), content, note)

describe("the graph state of a note", () => {
  it("says off, no receipt, no note and an unreadable store, in this order", async () => {
    assert.deepStrictEqual(await graphState(mkdtempSync(join(tmpdir(), "graph-none-")), content, undefined), { state: "off", reason: "graph_not_set_up" })
    assert.deepStrictEqual(await graphState(store([]), content, undefined), { state: "unknown", reason: "receipt_unavailable" })
    assert.deepStrictEqual(await stateOf([], null), { state: "no_note" })
    assert.deepStrictEqual(await stateOf([]), { state: "waiting" })
    assert.deepStrictEqual(await graphState(store([], false), content, one), { state: "unknown", reason: "store_unreadable" })
    const damaged = mkdtempSync(join(tmpdir(), "graph-bad-"))
    writeFileSync(join(damaged, "graph.sqlite"), "this is not a database, only text")
    assert.deepStrictEqual(await graphState(damaged, content, one), { state: "unknown", reason: "store_unreadable" })
  })

  it("reads the latest finished run and the last run of this note, full runs only", async () => {
    assert.deepStrictEqual(await stateOf([[one, "done", null]]), { state: "processed", at: "2026-12-01T00:01:00" })
    assert.strictEqual((await stateOf([[one, "done", null], [one, "not_done", "model_refused"]])).state, "processed")
    assert.deepStrictEqual(await stateOf([[one, "done", null], [two, "not_done", "model_refused"]], two), { state: "failed", reason: "model_refused" })
    assert.deepStrictEqual(await stateOf([[one, "done", null], [two, "done", null]]), { state: "waiting", reason: "note_changed" })
    // A skip as not_final or version_changed says nothing of the note; a run in progress has no result.
    assert.deepStrictEqual(await stateOf([[one, "not_done", "stopped"], [one, "skipped", "version_changed"]]), { state: "failed", reason: "stopped" })
    assert.deepStrictEqual(await stateOf([[one, "not_done", "stopped"], [one, null, null]]), { state: "started" })
    assert.deepStrictEqual(await stateOf([[one, "skipped", "not_enriched"]]), { state: "skipped", reason: "not_enriched" })
    // A file that left its folder keeps what the graph read of it; a note never read is said to have been left out.
    assert.strictEqual((await stateOf([[one, "done", null], [one, "skipped", "not_watched"]])).state, "processed")
    assert.deepStrictEqual(await stateOf([[one, "skipped", "not_watched"]]), { state: "skipped", reason: "not_watched" })
    // A backfill or a fill is never a full run, whole, failed or unfinished.
    assert.deepStrictEqual(await stateOf([[one, "done", null, "backfill"], [one, "not_done", "x", "fill"], [one, null, null, "backfill"]]), { state: "waiting" })
  })

  it("is read only and does not wait for a lock: a store held by a writer is told unreadable at once, and nothing in the folder changes", async () => {
    const dir = store([[one, "done", null]])
    const list = () => readdirSync(dir).sort()
    const bytes = readFileSync(join(dir, "graph.sqlite"))
    const before = list()
    assert.strictEqual((await graphState(dir, content, one)).state, "processed")
    assert.deepStrictEqual(list(), before)
    assert.isTrue(readFileSync(join(dir, "graph.sqlite")).equals(bytes))
    const writer = new DatabaseSync(join(dir, "graph.sqlite"))
    writer.exec("BEGIN EXCLUSIVE")
    try {
      const started = performance.now()
      assert.deepStrictEqual(await graphState(dir, content, one), { state: "unknown", reason: "store_unreadable" })
      assert.isBelow(performance.now() - started, 500)
    } finally {
      writer.exec("ROLLBACK")
      writer.close()
    }
    assert.deepStrictEqual(list(), before)
  })
})
