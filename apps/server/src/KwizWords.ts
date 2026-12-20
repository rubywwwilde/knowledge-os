// A bounded, request-local word index. There is no persistent derivative to
// back up or restore and no model configuration to read.
import { Effect, Schema } from "effect"
import { randomUUID } from "node:crypto"
import { DatabaseSync } from "node:sqlite"
import type { Catalog } from "./KwizHistory.ts"
import { pipelineTrace } from "./PipelineProcess.ts"
import type { PipelineView, ServiceRow } from "./PipelineView.ts"
import type { SearchRequest } from "./Search.ts"
import type { SearchAnswer } from "./McpSearch.ts"

const limits = { events: 50_000, contents: 128, bytes: 8 * 1024 * 1024, noteBytes: 1024 * 1024 }
export const WordDiagnostics = Schema.Struct({
  mode: Schema.Literal("words"), buildId: Schema.String, eligible: Schema.Int, indexed: Schema.Int,
  excluded: Schema.Int, failed: Schema.Int, complete: Schema.Boolean, reason: Schema.String,
  limits: Schema.Struct({ events: Schema.Int, contents: Schema.Int, bytes: Schema.Int, noteBytes: Schema.Int })
})
export const Reference = Schema.Struct({ fileId: Schema.String, version: Schema.Int, current: Schema.Boolean })
type Ref = typeof Reference.Type
type Hit = typeof SearchAnswer.Type["notes"][number]
type Member = { contentId: string; epoch: number; sha256: string; bytes: number; bodyStart: number; refs: Ref[] }
type Entry = Member & { body: string }
type View = PipelineView["Service"]

// The worker's own receipt survives even when the source blob is missing.
export const receipt = Effect.fnUntraced(function*(view: View, contentId: string) {
  const log = yield* view.log(contentId, { limit: 1 }).pipe(Effect.orElseSucceed(() => undefined))
  const row = log?.row
  return row && "contentId" in row && row.contentId === contentId ? row : undefined
})

const converted = (r: ServiceRow) => r.kind === "text" && r.convert.state === "done" &&
  r.describe.state === "skipped" && r.final && r.note !== null

function matches(refs: Ref[], id: string, request: SearchRequest) {
  const f = request.filters
  if (f.contentIds && !f.contentIds.includes(id) || f.kinds && !f.kinds.includes("text") ||
    f.docTypes || f.people || f.organizations || f.places || f.tags) return []
  return refs.filter(r => (request.versions === "all" || r.current) && (!f.fileIds || f.fileIds.includes(r.fileId)))
}

// SQLite marks exact token boundaries. Remove those temporary markers before
// computing byte ranges and never interpret the query as an FTS expression.
export function wordHits(entries: Entry[], request?: SearchRequest) {
  const db = new DatabaseSync(":memory:")
  const hits: Hit[] = []
  try {
    db.exec("PRAGMA temp_store=MEMORY; CREATE VIRTUAL TABLE notes USING fts5(body, tokenize='unicode61')")
    const insert = db.prepare("INSERT INTO notes(rowid,body) VALUES (?,?)")
    for (const [i, entry] of entries.entries()) insert.run(i + 1, entry.body)
    if (!request || request.query.includes("\0")) return hits
    const start = randomUUID(), end = randomUUID()
    const query = '"' + request.query.replaceAll('"', '""') + '"'
    const rows = db.prepare("SELECT rowid, highlight(notes,0,?,?) AS marked FROM notes WHERE notes MATCH ? ORDER BY rank,rowid")
    let rank = 0
    for (const row of rows.iterate(start, end, query)) {
      const entry = entries[Number(row["rowid"]) - 1]!
      const { refs, contentId, body, bodyStart, bytes, sha256, epoch } = entry
      const occurrences = matches(refs, contentId, request)
      if (!occurrences.length) continue
      const fileIds = refs.filter(r => r.current).map(r => r.fileId).sort()
      const marked = String(row["marked"])
      const units: Hit["units"][number][] = []
      let markedAt = 0, from = 0
      while (units.length < request.unitsPerNote) {
        const index = marked.indexOf(start, markedAt)
        if (index < 0) break
        const until = marked.indexOf(end, index + start.length)
        if (until < 0) throw new Error("invalid_range")
        const lo = from + index - markedAt, hi = lo + until - index - start.length
        // Keep nearby context, without splitting a UTF-16 surrogate pair.
        const left = body.slice(Math.max(0, lo - 140), lo).replace(/^[\uDC00-\uDFFF]/u, "")
        const right = body.slice(hi, hi + 240).replace(/[\uD800-\uDBFF]$/u, "")
        const excerpt = left + body.slice(lo, hi) + right
        const offset = bodyStart + Buffer.byteLength(body.slice(0, lo - left.length))
        const text = [...excerpt].slice(0, 800).join("")
        const range = { offset, bytes: Buffer.byteLength(excerpt) }
        units.push({ unitId: sha256 + "/" + lo, family: "section", context: "", anchor: null, range,
          text, truncated: text !== excerpt, rank: ++rank, score: 1, matched: ["words"], via: ["unit"] })
        from = hi
        markedAt = until + end.length
      }
      if (!units.length) throw new Error("missing_range")
      hits.push({ contentId, current: fileIds.length > 0, fileIds, occurrences,
        note: { contentId: "sha256:" + sha256, epoch, bytes }, kind: "text", topic: null, docType: null, score: 1, units })
      if (hits.length >= request.limit) break
    }
    return hits
  } finally {
    db.close()
  }
}

export const buildWords = Effect.fnUntraced(function*(
  catalog: Catalog, view: View, operationId: string, channel: string, request?: SearchRequest
) {
  const buildId = randomUUID()
  const trace = { operation_id: operationId, channel, mode: "words", build_id: buildId }
  const entries: Entry[] = []
  const excluded = new Set<string>()
  const refs = new Map<string, Ref[]>()
  const run = Effect.gen(function*() {
    const snapshot = yield* catalog(undefined, limits.events)
    for (const f of snapshot.files.values()) {
      for (const v of f.history) {
        const list = refs.get(v.contentId) ?? []
        list.push({ fileId: f.fileId, version: v.version, current: v.version === f.current.version })
        refs.set(v.contentId, list)
      }
    }
    if (refs.size > limits.contents) return yield* Effect.fail("content_limit")
    if ((yield* view.availability).state !== "ready") return yield* Effect.fail("worker_unavailable")
    const rows = new Map<string, ServiceRow>()
    for (const contentId of refs.keys()) {
      const row = yield* receipt(view, contentId)
      if (row?.kind && row.kind !== "text") excluded.add(contentId)
      else if (row?.kind === "text") rows.set(contentId, row)
    }
    if (rows.size + excluded.size !== refs.size) return yield* Effect.fail("missing_receipt")
    let bytes = 0
    for (const [contentId, row] of rows) {
      const references = refs.get(contentId)!
      if (!converted(row) || !row.note) return yield* Effect.fail("conversion_pending")
      bytes += row.note.bytes
      if (row.note.bytes > limits.noteBytes || bytes > limits.bytes) return yield* Effect.fail("byte_limit")
      const note = yield* view.note(contentId).pipe(Effect.mapError(() => "note_unavailable"))
      if (!note.found || !note.final || note.sha256 !== row.note.sha256 || note.epoch !== row.epoch ||
        Buffer.byteLength(note.markdown) !== row.note.bytes || note.markdown.includes("\0")) return yield* Effect.fail("note_changed")
      const header = /^---\n[\s\S]*?\n---\n\n/.exec(note.markdown)?.[0]
      if (!header) return yield* Effect.fail("invalid_note")
      entries.push({ contentId, refs: references, sha256: note.sha256, epoch: note.epoch,
        bytes: row.note.bytes, bodyStart: Buffer.byteLength(header), body: note.markdown.slice(header.length) })
    }
    if (!entries.length) return yield* Effect.fail("empty")
    const hits = yield* Effect.try({ try: () => wordHits(entries, request), catch: () => "index_failed" })
    for (const entry of entries) {
      const row = yield* receipt(view, entry.contentId)
      if (!row || !converted(row) || entry.epoch !== row.epoch || entry.sha256 !== row.note?.sha256) {
        return yield* Effect.fail("receipt_changed")
      }
    }
    yield* snapshot.check
    return hits
  })
  const result = yield* run.pipe(Effect.result)
  const complete = result._tag === "Success"
  const reason = complete ? "verified" : typeof result.failure === "string" ? result.failure : "history_changed"
  const eligible = refs.size - excluded.size
  const indexed = complete ? entries.length : 0
  const failed = eligible - indexed
  const diagnostics: typeof WordDiagnostics.Type = {
    mode: "words", buildId, eligible, indexed, failed, excluded: excluded.size, reason, limits, complete
  }
  pipelineTrace("Kwiz", "KWIZ_WORD_INDEX", { ...trace, eligible, indexed, failed, excluded: excluded.size, complete, reason })
  if (complete) for (const entry of entries) {
    pipelineTrace("Kwiz", "KWIZ_WORD_MEMBER", { ...trace, digest: entry.contentId.slice(7), note_digest: entry.sha256, epoch: entry.epoch })
  }
  const answer: typeof SearchAnswer.Type = {
    operationId, words: diagnostics,
    search: complete ? { state: "ready" } : { state: "down", reason },
    index: { notes: indexed, units: indexed, pendingNotes: failed, pendingVectors: 0, complete },
    ...(complete ? { engines: { words: "used", exact: "no_terms", vectors: "not_configured", reranker: "not_configured" } as const } : {}),
    notes: complete ? result.success : []
  }
  return { answer, diagnostics, excluded, entries: complete ? entries : [] }
})
