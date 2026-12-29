import { assert, describe, it } from "@effect/vitest"
import { Schema } from "effect"
import { Stage, stageWords } from "./fileHistoryWords.ts"

describe("the words of a file's index and graph rows", () => {
  it("chooses by state and reason together and never shows a bare code", () => {
    assert.strictEqual(stageWords("index", { state: "ready" }), "In the index, for words and for meaning.")
    assert.strictEqual(stageWords("index", { state: "words_only", reason: "vectors_failed" }), "In the index for words. For meaning: its model failed.")
    assert.strictEqual(stageWords("index", { state: "failed", reason: "note_digest_mismatch" }), "The index refused the present note.")
    assert.strictEqual(stageWords("graph", { state: "failed", reason: "no_such_code" }), "Not read into the graph: the graph gave a reason this page has no words for.")
    assert.strictEqual(stageWords("graph", { state: "skipped", reason: "attempts_exhausted" }), "The last run left it out: three attempts had failed.")
    assert.match(stageWords("graph", { state: "processed", at: "2026-12-01T10:00:00Z" })!, /^Read into the graph on .+\.$/)
  })

  it("has words for every pair the two servers send, and keeps the date of a graph run through the page's schema", () => {
    const pairs = [
      ["index", "ready"], ["index", "no_note"], ["index", "waiting"], ["index", "waiting", "retry"], ["index", "waiting", "earlier_note"],
      ["index", "failed", "note_digest_mismatch"], ["index", "unknown", "receipt_unavailable"], ["index", "unknown", "search_unavailable"],
      ...["vectors_pending", "vectors_not_configured", "vectors_unavailable", "vectors_failed"].map(r => ["index", "words_only", r]),
      ["graph", "off", "graph_not_set_up"], ["graph", "unknown", "receipt_unavailable"], ["graph", "unknown", "store_unreadable"],
      ["graph", "no_note"], ["graph", "started"], ["graph", "waiting"], ["graph", "waiting", "note_changed"], ["graph", "processed"],
      ...["transcripts_not_allowed", "attempts_exhausted", "reader_not_supported", "source_content_mismatch", "not_enriched", "not_watched"].map(r => ["graph", "skipped", r]),
      ...["note_too_long", "schema_failed", "stopped", "model_unavailable"].map(r => ["graph", "failed", r])
    ] as const
    for (const [key, state, reason] of pairs) {
      const words = stageWords(key, { state, ...(reason ? { reason } : {}) })
      assert.isString(words, `${key} ${state} ${reason}`)
      assert.notInclude(words!, "no words for", `${key} ${state} ${reason}`)
    }
    const decoded = Schema.decodeUnknownSync(Stage)({ state: "processed", at: "2026-12-01T10:00:00Z" })
    assert.strictEqual(decoded.at, "2026-12-01T10:00:00Z")
  })

  it("leaves a pair without words, such as the protected profile's rows, to be drawn as it is", () => {
    for (const [key, state, reason] of [["index", "off", "words_disabled"], ["index", "indexed", "words"], ["graph", "off", "extraction_disabled"], ["original", "verified", undefined]] as const)
      assert.isUndefined(stageWords(key, { state, ...(reason ? { reason } : {}) }))
  })
})
