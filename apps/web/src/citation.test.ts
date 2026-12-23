import { assert, describe, it } from "@effect/vitest"
import { vi } from "vitest"
import { activate, generalSentence, report, located, original, sentenceOf, missingObjectWords, verify, selectedCitation, type Citation } from "./citation.ts"
import type { Answer, WrittenPassageType } from "./search.ts"

const contentId = `sha256:${"a".repeat(64)}`
const note = { contentId: `sha256:${"b".repeat(64)}`, epoch: 4, bytes: 1200 }
const page = { first: 3, last: 3 }
const range = { offset: 200, bytes: 300 }
const passage: WrittenPassageType = {
  n: 2, cited: true, note, contentId, fileIds: ["chosen"], unitId: "f2", origin: "search",
  objects: [], author: null, page, range
}
const bbox = { origin: "top_left", unit: "pt", left: 20, right: 60, top: 10, bottom: 90, pageWidth: 200, pageHeight: 300 } as const
const sourceRange = { offset: 30, bytes: 300 }
const where = { kind: "page", number: 3, sourceRange, bbox } as const
const target = { kind: "page", number: 3, passage: passage.n } as const
const citation: Citation = { fileId: "chosen", operationId: "answer", statement: "s1", passage, target }
const result: Answer = {
  operationId: "search", search: { state: "ready" },
  index: { notes: 1, units: 1, pendingNotes: 0, pendingVectors: 0, complete: true },
  notes: [{
    contentId, note, current: true, fileIds: ["chosen"], kind: "pdf", docType: null, topic: null, score: 1,
    units: [{
      unitId: "f2", family: "fragment", anchor: null, range, sourceRange, locations: [where], page,
      context: "", text: "Text", truncated: false, rank: 1, score: 1, matched: [], via: []
    }]
  }]
}

describe("citation navigation", () => {
  it("binds each activation to one terminal and suppresses late results after departure", () => {
    const info = vi.spyOn(console, "info").mockImplementation(() => {})
    try {
      const first = activate(citation)
      const { path, key } = original(first)
      report(first, "REQUESTED", "requested")
      report(first, "FALLBACK", "interrupted")
      report(first, "OPENED", "text_marked")
      assert.isUndefined(selectedCitation("chosen", path, key))
      const next = activate(citation)
      assert.notEqual(first.attemptId, next.attemptId)
      report(next, "FALLBACK", "storage_unavailable")
      assert.deepEqual(info.mock.calls.map(([event]) => event), [
        "CITATION_INTENT", "CITATION_REQUESTED", "CITATION_FALLBACK", "CITATION_INTENT", "CITATION_FALLBACK"
      ])
    } finally {
      info.mockRestore()
    }
  })

  it("keeps free text, credentials and oversized statement IDs out of browser events", () => {
    const info = vi.spyOn(console, "info").mockImplementation(() => {})
    try {
      const reference = "d".repeat(64)
      const attempt = activate({ ...citation, statement: "s" + "1".repeat(1000), target: { ...target, reference } })
      report(attempt, "FALLBACK", "private-marker", reference)
      const record = info.mock.calls[1]![1]
      assert.deepInclude(record, { channel: "http", read_kind: "preview", reason: "unknown", attempt_id: attempt.attemptId })
      for (const text of [reference, attempt.statement!, "private-marker"]) assert.notInclude(JSON.stringify(info.mock.calls), text)
    } finally {
      info.mockRestore()
    }
  })

  it("requires the tab selection and the exact workspace, holder and passage address", () => {
    const { path, key } = original(citation)
    assert.strictEqual(selectedCitation("chosen", path, key), citation)
    assert.isUndefined(selectedCitation("chosen", path, undefined))
    assert.isUndefined(selectedCitation("chosen", `/w/other${path}`, key))
    assert.isUndefined(selectedCitation("chosen", `${path}&at=9`, key))
    assert.isUndefined(selectedCitation("other", path, key))
    original({ ...citation, statement: "s2" })
    assert.isUndefined(selectedCitation("chosen", path, key))
  })

  it("takes one covering region from the matching unit only", () => {
    assert.deepStrictEqual(located(target, passage, result), { ...target, bbox })
    for (const other of [
      { note: { ...note, epoch: 5 } }, { contentId: "other" }, { note: { ...note, contentId: "other" } },
      { unitId: "other" }, { range: { ...range, offset: 202 } }
    ]) assert.deepStrictEqual(located(target, { ...passage, ...other }, result), target)
    const hit = result.notes[0]!
    for (const locations of [
      [where, where], [{ ...where, bbox: { ...bbox, bottom: 500 } }],
      [{ ...where, sourceRange: { ...sourceRange, bytes: 299 } }], [{ ...where, number: 4 }]
    ]) {
      const check = { ...result, notes: [{ ...hit, units: [{ ...hit.units[0]!, locations }] }] }
      assert.deepStrictEqual(located(target, passage, check), target)
    }
  })

  it("cancels a pending fragment without fetching a stale note", async () => {
    const controller = new AbortController()
    const fetch = vi.spyOn(globalThis, "fetch").mockImplementation((_url, options) =>
      new Promise((_resolve, reject) => options?.signal?.addEventListener("abort", () => reject(new Error()))))
    try {
      const attempt = activate({ ...citation, target: { ...target, reference: "a".repeat(64) } })
      const pending = verify(attempt, controller.signal)
      controller.abort()
      const outcome = await pending
      assert.isTrue("reason" in outcome)
      assert.lengthOf(fetch.mock.calls, 1)
      assert.equal(new Headers(fetch.mock.calls[0]![1]?.headers).get("x-citation-attempt"), attempt.attemptId)
      assert.notInclude(String(fetch.mock.calls[0]![0]), "a".repeat(64))
    } finally {
      fetch.mockRestore()
    }
  })

  // SPEC-328, B5: a refusal keeps the server's reason and the page says the sentence of it; nothing is advised that would fail the same way.
  it("keeps the reason of a refusal, and says the general sentence for an unknown reason or no answer", async () => {
    const refusal = (body: unknown) => vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response(JSON.stringify(body), { status: 400 }))
    for (const reason of ["in_trash", "missing_original", "original_timeout", "note_unavailable", "changed"]) {
      const fetch = refusal({ operationId: "x", reason, message: "ignored" })
      try {
        const outcome = await verify(activate({ ...citation, target: { ...target, reference: "a".repeat(64) } }), new AbortController().signal)
        assert.deepInclude(outcome, { reason })
        assert.notInclude(sentenceOf(reason), "fresh answer")
      } finally {
        fetch.mockRestore()
      }
    }
    for (const body of [{ reason: "something_else" }, {}, "text"]) {
      const fetch = refusal(body)
      try {
        const outcome = await verify(activate({ ...citation, target: { ...target, reference: "a".repeat(64) } }), new AbortController().signal)
        assert.strictEqual(sentenceOf((outcome as { reason: string }).reason), generalSentence)
      } finally {
        fetch.mockRestore()
      }
    }
    assert.strictEqual(sentenceOf(undefined), "This place could not be opened. Try again.")
  })

  it("ends its own wait with original_timeout after 100 seconds and says nothing of a fresh answer", async () => {
    vi.useFakeTimers()
    const fetch = vi.spyOn(globalThis, "fetch").mockImplementation((_url, options) =>
      new Promise((_resolve, reject) => options?.signal?.addEventListener("abort", () => reject(new Error()))))
    try {
      const pending = verify(activate({ ...citation, target: { ...target, reference: "a".repeat(64) } }), new AbortController().signal)
      await vi.advanceTimersByTimeAsync(100_001)
      assert.deepInclude(await pending, { reason: "original_timeout" })
    } finally {
      fetch.mockRestore()
      vi.useRealTimers()
    }
  })
})

describe("what the object page says when there is nothing to show (SPEC-328 AC-4)", () => {
  it("says the table's sentence for a trashed file while a citation was being opened", () => {
    assert.strictEqual(missingObjectWords({ trashed: true, citing: true }), sentenceOf("in_trash"))
  })
  it("says plainly that a trashed object is in the trash, and 'no such object' only for an ID the store does not know", () => {
    assert.strictEqual(missingObjectWords({ trashed: true, citing: false }), "This object is in the trash or was removed.")
    assert.strictEqual(missingObjectWords({ trashed: false, citing: true }), "There is no such object.")
    assert.strictEqual(missingObjectWords({ trashed: false, citing: false }), "There is no such object.")
  })
})
