import { stat } from "node:fs/promises"
import { DatabaseSync } from "node:sqlite"
import { join } from "node:path"
import type { IndexStage } from "./Search.ts"

// Only full runs say anything about a note; a backfill or a fill does not.
const full = "COALESCE(mode,'single') IN ('single','staged')"
const newest = "ORDER BY started_at DESC, rowid DESC LIMIT 1"
const skips = new Set(["transcripts_not_allowed", "attempts_exhausted", "reader_not_supported", "source_content_mismatch", "not_enriched", "not_watched"])

/**
 * What the graph's store says of one content's note: read only, in one function that keeps no connection and takes no lock.
 * `note` is the receipt's note content ID: `null` when the receipt names none, `undefined` when there is no receipt.
 * The folder is the graph run's (`graphDirOf`).
 */
export const graphState = async (graphDir: string, contentId: string, note: string | null | undefined): Promise<IndexStage & { readonly at?: string }> => {
  const file = join(graphDir, "graph.sqlite")
  if (!(await stat(file).then(entry => entry.isFile(), () => false))) return { state: "off", reason: "graph_not_set_up" }
  if (note === undefined) return { state: "unknown", reason: "receipt_unavailable" }
  if (note === null) return { state: "no_note" }
  let db: DatabaseSync | undefined
  try {
    db = new DatabaseSync(file, { readOnly: true, timeout: 200 })
    const done = db.prepare(`SELECT note_content_id, finished_at FROM run_runs WHERE source_content_id=? AND result='done' AND ${full} ${newest}`)
      .get(contentId) as { note_content_id: string; finished_at: string | null } | undefined
    if (done?.note_content_id === note) return { state: "processed", ...(done.finished_at ? { at: done.finished_at } : {}) }
    // A skip as `not_final` or `version_changed` says nothing of the note; a run in progress has no result yet.
    const last = db.prepare(`SELECT result, reason FROM run_runs WHERE source_content_id=? AND note_content_id=? AND ${full} ` +
      `AND (result IS NOT 'skipped' OR COALESCE(reason,'') NOT IN ('not_final','version_changed')) ${newest}`)
      .get(contentId, note) as { result: string | null; reason: string | null } | undefined
    if (last && last.result === null) return { state: "started" }
    if (last?.result === "not_done") return { state: "failed", ...(last.reason ? { reason: last.reason } : {}) }
    if (last?.result === "skipped" && last.reason && skips.has(last.reason)) return { state: "skipped", reason: last.reason }
    return done ? { state: "waiting", reason: "note_changed" } : { state: "waiting" }
  } catch {
    return { state: "unknown", reason: "store_unreadable" }
  } finally {
    db?.close()
  }
}
