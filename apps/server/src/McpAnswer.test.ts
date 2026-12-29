// The MCP tool `answer` (McpAnswer.ts) on its own, as SPEC-105 changes it: the input's `graph`, the answer's schemas with every new
// field required and the reserved ones `NullOr`, and the answer function's own paths (`noPassages`) with their empty values. The
// tool and the route over the real router are in SearchRoutes.test.ts; the child's side is in `apps/search`.
import { NodeServices } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { Files, Folders, Objects } from "@knowledge-os/lake/operations"
import { Clock, Effect, Fiber, FileSystem, Layer, Schema, type Scope } from "effect"
import { execFileSync } from "node:child_process"
import { createHash } from "node:crypto"
import { readFileSync, writeFileSync } from "node:fs"
import { join } from "node:path"
import { vi } from "vitest"
import { AnswerAnswer, AnswerBody, AnswerTools, AnswerGraph, AnswerParameters, AnswerPassage, AnswerRequestBody, AnswerStatement, GraphFact, makeAnswer, MeaningCheck, unavailableMessage } from "./McpAnswer.ts"
import { LakeStore } from "@knowledge-os/lake/LakeStore"
import { CurrentWorkspace } from "./Workspace.ts"
import * as processApi from "./PipelineProcess.ts"
import { issueCitation, makeCitation, makeCitationWith } from "./CitationPreview.ts"
import { BlobStore } from "./BlobStore.ts"
import { Unreadable } from "./Unreadable.ts"
import { NoteUnavailable, PipelineView } from "./PipelineView.ts"
import { SearchParameters } from "./McpSearch.ts"
import {
  Engines, type AnswerRequest, type IndexProgress, Search, type SearchApi, SearchQueryFailed, SearchUnavailable
} from "./Search.ts"
import { freshHistory, serverCopy, updater } from "./testing.ts"

const strict = { onExcessProperty: "error" } as const
const idOf = (letter: string) => `sha256:${letter.repeat(64)}`

const object = { objectId: "o-1", name: "Dauren Alzhanov", type: "person" }
const passage = {
  n: 1, cited: true, contentId: idOf("a"), note: { contentId: idOf("b"), epoch: 2 }, unitId: "f1", anchor: "mdfy-v3-0-f1",
  range: { offset: 120, bytes: 480 }, fileIds: ["file-1"], kind: "pdf", topic: "A topic", context: "A topic", text: "the words",
  truncated: false, sentBytes: 9, sentWhole: true, origin: "search", objects: [object], author: null
}
const statement = { id: "s1", text: "A statement.", cites: [1], facts: [1], kinds: ["decision"], marks: ["speaker_not_marked"], overflow: false, check: "supported", links: null }
const fact = {
  n: 1, subject: object, relation: "assigned_to", object: { objectId: "o-2", name: "agree the schedule", type: "task" }, value: null,
  valueKind: "object", validFrom: null, validTo: null, timeKind: "none", current: true, passage: 1, quote: "Dauren takes it.", assertion: "a-1",
  origin: "model", cited: true, author: null
}
const meaningCheck = {
  state: "done", version: "c3", checkable: 1, supported: 1, overstated: 0, contradicted: 0, unsupported: 0, unchecked: 0,
  missingVerdict: null, recited: 0, citesDropped: 0
}
const graph = { state: "used", seeds: { named: 1, owner: false, passages: 2 }, objectsVisited: 3, facts: [fact] }
const body = {
  state: "answered", statements: [statement], missing: null, missingOutcome: "none", missingScope: false, removed: 0, removedMeaning: 0, meaningCheck, graph, passages: [passage],
  passagesWithheld: 0, model: { provider: "p", model: "m", locality: "cloud" }
}
// `any`: the tests compare what is read with the plain literals the wire carries.
const decode = (schema: Schema.Decoder<unknown>, value: unknown): any => Schema.decodeUnknownSync(schema)(value, strict)
const refuses = (schema: Schema.Decoder<unknown>, value: unknown) => assert.throws(() => decode(schema, value))
const without = (value: Record<string, unknown>, key: string) => {
  const { [key]: _gone, ...rest } = value
  return rest
}

describe("the tool's input", () => {
  it("is search's input and one optional boolean, `graph` (SPEC-105 AC-9)", () => {
    assert.deepStrictEqual(Object.keys(AnswerParameters.fields).sort(), [...Object.keys(SearchParameters.fields), "graph"].sort())
    assert.notProperty(SearchParameters.fields, "graph")
    for (const given of [{ query: "x" }, { query: "x", graph: true }, { query: "x", graph: false }]) {
      assert.deepStrictEqual(decode(AnswerParameters, given), given)
    }
    for (const bad of ["yes", "false", null, 0, 1, [], {}]) refuses(AnswerParameters, { query: "x", graph: bad })
    refuses(AnswerParameters, { query: "x", unknown: true })
  })

  it("is the route's body with the search it comes from, and refuses a `graph` that is not a boolean (SPEC-105 AC-9)", () => {
    const id = "11111111-2222-3333-4444-555555555555"
    assert.deepStrictEqual(decode(AnswerRequestBody, { query: "x", graph: false, searchOperationId: id }), { query: "x", graph: false, searchOperationId: id })
    for (const bad of ["yes", null]) refuses(AnswerRequestBody, { query: "x", graph: bad })
    refuses(AnswerRequestBody, { query: "x", searchOperationId: "not an id" })
  })
})

describe("the answer's engines (SPEC-120)", () => {
  const engines = { words: "used", exact: "used", vectors: "used", reranker: "used" }
  const envelope = {
    operationId: "11111111-2222-3333-4444-555555555555", searchOperationId: "11111111-2222-3333-4444-555555555556", searchReused: false,
    search: { state: "ready" }, index: { notes: 1, units: 1, pendingNotes: 0, pendingVectors: 0, complete: true }, answer: body
  }
  it("decode the child's `vectorsUpstream` strictly, in the answer's body too, and an answer without it still decodes", () => {
    for (const vectorsUpstream of ["pinned", "unpinned", "mismatch"]) {
      assert.deepStrictEqual(decode(Engines, { ...engines, vectorsUpstream }), { ...engines, vectorsUpstream })
      assert.deepStrictEqual(decode(AnswerAnswer, { ...envelope, engines: { ...engines, vectorsUpstream } }).engines, { ...engines, vectorsUpstream })
    }
    assert.deepStrictEqual(decode(Engines, engines), engines)
    assert.isUndefined(decode(AnswerAnswer, envelope).engines)
    refuses(Engines, { ...engines, vectorsUpstream: "other" })
    refuses(Engines, { ...engines, upstream: "pinned" })
  })
})

describe("the answer's schemas", () => {
  it("decode a whole answer with every field of the shape, the reserved ones null (SPEC-105 AC-9)", () => {
    const decoded = decode(AnswerBody, body)
    assert.deepStrictEqual(decoded.statements[0], statement)
    assert.isNull(decoded.statements[0]!.links)
    assert.isNull(decoded.passages[0]!.author)
    assert.isNull(decoded.graph.facts[0]!.author)
    assert.strictEqual(decoded.graph.facts[0]!.valueKind, "object")
  })

  it("require every new field: a body, a statement, a passage, a fact, the check and the graph without one is refused", () => {
    for (const key of ["removedMeaning", "meaningCheck", "graph"]) refuses(AnswerBody, without(body, key))
    for (const key of Object.keys(statement)) refuses(AnswerStatement, without(statement, key))
    for (const key of ["origin", "objects", "author"]) refuses(AnswerPassage, without(passage, key))
    for (const key of Object.keys(fact)) refuses(GraphFact, without(fact, key))
    refuses(GraphFact, { ...fact, current: "yes" })
    assert.isFalse(decode(GraphFact, { ...fact, current: false }).current)
    for (const key of Object.keys(meaningCheck)) refuses(MeaningCheck, without(meaningCheck, key))
    for (const key of Object.keys(graph)) refuses(AnswerGraph, without(graph, key))
    refuses(AnswerGraph, { ...graph, seeds: { named: 1, owner: false } })
  })

  it("name the reserved fields as `NullOr` of their reserved shapes, so a later version fills them with no new schema", () => {
    const author = { kind: "agent", objectId: null, name: "an AI chat" }
    assert.deepStrictEqual(decode(AnswerPassage, { ...passage, author }).author, author)
    assert.deepStrictEqual(decode(GraphFact, { ...fact, author: { kind: "owner", objectId: "o-9", name: "Dauren Alzhanov" } }).author?.kind, "owner")
    const links = [{ kind: "grounds", to: "s2" }, { kind: "contradicts", to: "s3" }]
    assert.deepStrictEqual(decode(AnswerStatement, { ...statement, links }).links, links)
    refuses(AnswerStatement, { ...statement, links: [{ kind: "supports", to: "s2" }] })
    refuses(AnswerPassage, { ...passage, author: { kind: "robot", objectId: null, name: null } })
    refuses(AnswerPassage, { ...passage, author: "someone" })
  })

  it("carries the reasons job_held and answer_cut with their states, and names them in the reason's description (Amendment 4)", () => {
    for (const [state, reason] of [["unavailable", "job_held"], ["failed", "job_held"], ["failed", "answer_cut"]]) {
      assert.strictEqual(decode(AnswerBody, { ...body, state, reason }).reason, reason)
    }
    const description = JSON.stringify(Schema.toJsonSchemaDocument(AnswerBody))
    for (const word of ["job_held", "answer_cut", "wrong_language", "no_statements"]) assert.include(description, word)
  })

  it("take the states and kinds of the specification and no others", () => {
    for (const state of ["done", "not_needed", "timed_out", "unavailable", "failed", "bad_answer", "daily_cap_reached", "no_time", "not_run"]) {
      decode(MeaningCheck, { ...meaningCheck, state })
    }
    refuses(MeaningCheck, { ...meaningCheck, state: "skipped" })
    for (const state of [
      "used", "none_found", "off", "not_read", "not_configured", "absent", "unreadable", "schema_mismatch", "empty", "timed_out", "too_large"
    ]) decode(AnswerGraph, { ...graph, state })
    refuses(AnswerGraph, { ...graph, state: "partly" })
    for (const valueKind of ["object", "member", "date", "number", "text"]) decode(GraphFact, { ...fact, valueKind, object: null, value: "x" })
    refuses(GraphFact, { ...fact, valueKind: "boolean" })
    for (const origin of ["search", "graph"]) decode(AnswerPassage, { ...passage, origin })
    refuses(AnswerPassage, { ...passage, origin: "web" })
    refuses(AnswerStatement, { ...statement, check: "unchecked" })
    refuses(AnswerGraph, { ...graph, facts: [{ ...fact, origin: "person" }] })
  })

  it("says in the description of the marks that number_not_in_cited covers a year no cited line puts beside its day (SPEC-330)", () => {
    const description = JSON.stringify(Schema.toJsonSchemaDocument(AnswerBody))
    assert.include(description, "number_not_in_cited (a figure is not in them in this notation, or a year stands beside a day that no cited line puts together)")
    assert.include((AnswerTools.tools.answer as { description?: string }).description ?? "", "or a year that no cited line puts beside its day")
  })

  it("tells an agent, in the tool's description and in `index.complete`, that an incomplete index means the answer may miss something (SPEC-068 Amendment 1)", () => {
    const sentence = "index.complete false means notes or their meaning were still being indexed when the passages were found, " +
      "so the answer may miss what they hold; say so with the answer."
    assert.include((AnswerTools.tools.answer as { description?: string }).description ?? "", sentence)
    assert.include(JSON.stringify(Schema.toJsonSchemaDocument(AnswerAnswer)), "so the answer may miss what they hold")
  })

  it("drop a key the child adds later when decoding with the default options, as it did before", () => {
    const decoded = Schema.decodeUnknownSync(AnswerBody)({ ...body, later: 1, graph: { ...graph, later: 2 } })
    assert.notProperty(decoded, "later")
    assert.notProperty(decoded.graph, "later")
  })
})

// ---- The answer function's own paths ---------------------------------------------------------------------------------

type Line = Record<string, any>

const harness = Effect.fnUntraced(function*(over: Partial<SearchApi> = {}, note: PipelineView["Service"]["note"] = () => Effect.succeed({ found: false })) {
  const fs = yield* FileSystem.FileSystem
  const history = yield* freshHistory
  const copy = yield* serverCopy(history, yield* fs.makeTempDirectoryScoped(), yield* Effect.scope)
  const asked: Array<AnswerRequest> = []
  const progress: IndexProgress = { notes: 3, units: 12, pendingVectors: 0, pendingNotes: 0, complete: true }
  const api: SearchApi = {
    state: Effect.succeed({ state: "ready" }),
    progress: Effect.succeed(progress),
    query: () => Effect.fail(new SearchQueryFailed({ reason: "not_used", errorClass: "None" })),
    answer: (operationId, request) => {
      asked.push(request)
      return Effect.succeed({
        operationId, searchOperationId: operationId, searchReused: false,
        answer: { ...body, state: "answered" }
      })
    },
    answerStatus: Effect.succeed({ state: "configured" }),
    ...over
  }
  const lines: Array<Line> = []
  yield* Effect.acquireRelease(
    Effect.sync(() =>
      vi.spyOn(process.stderr, "write").mockImplementation((chunk: string | Uint8Array) => {
        for (const text of String(chunk).split("\n")) {
          if (text === "") continue
          try {
            const record = JSON.parse(text)
            if (record.preview_operation_id || record.function === "McpAnswer" || record.function === "Citation") lines.push(record)
          } catch {
            // Not one of ours.
          }
        }
        return true
      })
    ),
    (spy) => Effect.sync(() => spy.mockRestore())
  )
  const answerFor = yield* makeAnswer.pipe(Effect.provide(Layer.mergeAll(
    Layer.succeedContext(copy.context), Layer.mock(PipelineView)({ note }), Layer.succeed(Search, api), Layer.succeed(Clock.Clock, Clock.Clock.defaultValue())
  )))
  const folder = yield* copy.run(Folders.record({ name: "Library" }))
  let made = 0
  const file = (contentId: string, size = 12) =>
    copy.run(Files.record({
      placement: { folderId: folder.id, path: `file-${++made}.md` },
      version: { contentId, size, modifiedAt: "2026-11-30T09:00:00Z" }
    }))
  return { answerFor, asked, lines, copy, file, api }
})

const live = <A, E>(effect: Effect.Effect<A, E, FileSystem.FileSystem | Scope.Scope>) =>
  effect.pipe(Effect.scoped, Effect.provide(NodeServices.layer))

const emptyChecks = (state: "off" | "not_read") => ({
  removedMeaning: 0,
  meaningCheck: { state: "not_run" as const, version: "c6", checkable: 0, supported: 0, overstated: 0, contradicted: 0, unsupported: 0, unchecked: 0, missingVerdict: null, recited: 0, citesDropped: 0 },
  missingOutcome: "none", missingScope: false,
  graph: { state, seeds: { named: 0, owner: false, passages: 0 }, objectsVisited: 0, facts: [] }
})
const op = "00000000-0000-4000-8000-000000000001"

describe("the answer function", () => {
  it.live("flags a reused changed passage without graph links and keeps a valid neighbour", () =>
    live(Effect.gen(function*() {
      const items = ["Due on 4 May.", "Prepare the receipt."].map((text, i) => ({
        text, n: i + 1, contentId: idOf(i ? "b" : "a"), fileId: "",
        sha256: createHash("sha256").update(text).digest("hex")
      }))
      const searchId = "01000000-0000-4000-8000-000000000123"
      let mode = "fresh"
      let writes = 0
      const h = yield* harness({
        answer: (operationId, request) => {
          writes++
          assert.strictEqual(request.searchOperationId, searchId)
          return Effect.succeed({
            operationId, searchOperationId: searchId, searchReused: true,
            answer: { ...body,
              graph: { ...graph, state: request.graph ? "none_found" : "off", facts: [] },
              passages: items.map(({ text, n, contentId, fileId, sha256 }) => ({
                ...passage, n, kind: n === 2 ? "pdf" : "text", text, contentId, fileIds: [fileId],
                note: { contentId: "sha256:" + sha256, epoch: 2 }, range: { offset: 0, bytes: text.length }
              })),
              statements: items.map(({ n, text }) => ({ ...statement, id: "s" + n, cites: [n], facts: [], text }))
            }
          })
        }
      }, (contentId) => {
        const item = items.find(p => p.contentId === contentId)!
        if (mode === "offline" && item.n === 1) return Effect.succeed({ found: false })
        const changed = item.n === 1 && (mode === "epoch" || mode === "replacement")
        const markdown = item.n === 1 && mode === "replacement" ? "Due on 6 May." : item.text
        return Effect.succeed({ found: true, epoch: changed ? 3 : 2, final: true, markdown,
          sha256: createHash("sha256").update(markdown).digest("hex"), describe: { state: "done" } })
      })
      for (const item of items) item.fileId = (yield* h.file(item.contentId)).id
      for (const channel of ["http", "mcp"] as const) {
        for (const graph of [false, true]) {
          for (mode of ["fresh", "replacement", "epoch", "offline"]) {
            const result = yield* h.answerFor(op, { query: "Which date?", graph }, channel, searchId)
            assert.isTrue(result.searchReused)
            const [first, second] = result.answer.statements
            assert.strictEqual(second?.check, "supported")
            assert.deepInclude(second?.destinations?.[0], { kind: "passage", reason: "no_location" })
            assert.strictEqual(first?.text, "Due on 4 May.")
            if (mode === "epoch" || mode === "replacement") {
              assert.deepInclude(first?.destinations?.[0], { kind: "unavailable", reason: "changed" })
              assert.deepInclude(first, { check: "unavailable", evidenceStatus: "changed" })
              assert.isFalse(result.index.complete)
            } else {
              assert.strictEqual(first?.check, "supported")
              assert.isTrue(result.index.complete)
              if (mode === "offline") assert.deepInclude(first?.destinations?.[0], { kind: "unavailable", reason: "unreadable" })
            }
          }
        }
      }
      assert.strictEqual(writes, 16)
    })), 60_000)

  it.live("rechecks the selected proof during publication lag for both clients and uncited records", () =>
    live(Effect.gen(function*() {
      const items = ["Alpha.", "Bravo.", "Charlie."].map((text, i) => {
        const sha256 = createHash("sha256").update(text).digest("hex")
        const contentId = idOf(["a", "b", "c"][i]!)
        return { text, n: i + 1, sha256, contentId, fileId: "", epoch: 2 }
      })
      let writes = 0
      let reads = 0
      let unavailable = false
      let slow = false
      const h = yield* harness({
        answer: (operationId) => {
          writes++
          const facts = items.map(({ text, n, fileId, contentId, sha256 }) => ({
            ...fact, n, passage: n, verified: true, cited: n < 3, quote: text,
            evidence: { contentId, noteContentId: "sha256:" + sha256, epoch: 2, fileId, unit: "fragment:1",
              location: { anchor: "a", start: 0, end: text.length }, byteSpace: "body",
              start: 0, end: text.length, quote: text, wording: text }
          }))
          return Effect.succeed({
            operationId, searchOperationId: operationId, searchReused: false,
            answer: { ...body,
              graph: { ...graph, facts, review: [{ reason: "identity_uncertain", alternatives: [],
                passage: 3, evidence: facts[2]!.evidence }] },
              passages: items.map(({ text, n, contentId, fileId, sha256 }) => ({
                ...passage, n, kind: "text", text, contentId, fileIds: [fileId], cited: n < 3,
                note: { contentId: "sha256:" + sha256, epoch: 2 }, range: { offset: 0, bytes: text.length }
              })),
              statements: items.slice(0, 2).map(({ n, text }) => ({ ...statement, id: "s" + n, cites: [n], facts: [n], text }))
            }
          })
        }
      }, (contentId) => {
        reads++
        const item = items.find(p => p.contentId === contentId)!
        if (slow && item.n === 3) return Effect.never
        if (unavailable && item.n === 3) return Effect.succeed({ found: false })
        if (unavailable && item.n === 1) return Effect.fail(new NoteUnavailable({ reason: "pipeline_unavailable", retryable: true }))
        return Effect.succeed({ found: true, epoch: item.epoch, final: true, sha256: item.sha256,
          markdown: item.text, describe: { state: "done" } })
      })
      for (const item of items) item.fileId = (yield* h.file(item.contentId)).id
      for (const channel of ["http", "mcp"] as const) {
        for (const state of ["fresh", "changed", "unavailable", "fresh"] as const) {
          unavailable = state === "unavailable"
          for (const item of items) item.epoch = state === "changed" && item.n !== 2 ? 3 : 2
          const result = yield* h.answerFor(op, { query: "Which?", graph: true }, channel)
          const { statements, graph: shown } = result.answer
          assert.strictEqual(statements[0]?.text, "Alpha.")
          assert.strictEqual(statements[1]?.check, "supported")
          assert.strictEqual(shown.facts[1]?.current, true)
          assert.strictEqual(shown.facts[1]?.verified, true)
          if (state === "fresh") {
            assert.strictEqual(statements[0]?.check, "supported")
            assert.strictEqual(shown.facts[0]?.verified, true)
            assert.strictEqual(shown.facts[2]?.verified, true)
          } else {
            assert.strictEqual(statements[0]?.destinations?.[0]?.kind, "unavailable")
            assert.strictEqual(shown.facts[0]?.verified, false)
            assert.strictEqual(shown.facts[0]?.current, false)
            assert.strictEqual(shown.facts[2]?.verified, false)
            assert.strictEqual(shown.facts[2]?.current, false)
            assert.deepInclude(shown.review?.[0], { evidenceStatus: state })
            assert.deepInclude(statements[0], { evidenceStatus: state, check: "unavailable" })
            if (state === "changed") assert.isFalse(result.index.complete)
          }
        }
      }
      assert.deepStrictEqual([writes, reads], [8, 24])
      slow = true
      const late = yield* h.answerFor(op, { query: "Which?", graph: true }, "http")
      assert.strictEqual(late.answer.statements[0]?.check, "supported")
      assert.strictEqual(late.answer.statements[1]?.check, "supported")
      assert.deepInclude(late.answer.graph.facts[2], { evidenceStatus: "unavailable", current: false, verified: false })
      assert.deepInclude(late.answer.graph.review?.[0], { evidenceStatus: "unavailable" })
      assert.deepStrictEqual([writes, reads], [9, 27])
      assert.isTrue(h.lines.some(line => line.block === "CLAIM_PROOF_UNAVAILABLE" && line.reason === "changed"))
      assert.notInclude(JSON.stringify(h.lines), "Charlie.")
    })), 60_000)

  it.live("restricts each passage to the requested current file and reads shared content once", () =>
    live(Effect.gen(function*() {
      const markdown = "Привет, Луна!"
      const sha256 = createHash("sha256").update(markdown).digest("hex")
      const fileIds: Array<string> = []
      const range = { offset: 0, bytes: Buffer.byteLength(markdown) }
      let reads = 0
      let writes = 0
      const h = yield* harness({
        answer: (operationId) => {
          writes++
          return Effect.succeed({
            operationId, searchOperationId: operationId, searchReused: false,
            answer: {
              ...body, passages: [{ ...passage, fileIds, note: { contentId: `sha256:${sha256}`, epoch: 2 }, range, kind: "text" }],
              statements: [statement, { ...statement, id: "s2" }]
            }
          })
        }
      }, () => {
        reads++
        return Effect.succeed({ found: true, epoch: 2, final: true, sha256, markdown, describe: { state: "done" } })
      })
      const other = yield* h.file(passage.contentId)
      const selected = yield* h.file(passage.contentId)
      const different = yield* h.file(idOf("c"))
      fileIds.push(other.id, different.id, selected.id)
      const input = { query: "Which?", filters: { fileIds: [selected.id, different.id] } }
      const opened = yield* h.answerFor(op, input, "http")
      assert.deepStrictEqual(opened.answer.passages[0]?.fileIds, [selected.id])
      for (const claim of opened.answer.statements) {
        const reference = claim.destinations?.[0]?.reference
        assert.match(reference ?? "", /^[a-f0-9]{64}$/)
        assert.notInclude(JSON.stringify(h.lines), reference!)
        assert.deepStrictEqual(claim.destinations, [{ passage: 1, kind: "text", noteRange: range, reference: reference!, fileId: selected.id, contentId: passage.contentId, noteContentId: "sha256:" + sha256, epoch: 2 }])
      }
      assert.deepStrictEqual([reads, writes], [1, 1])
      yield* h.copy.run(Files.markGone({ id: selected.id }))
      const retained = yield* h.answerFor(op, input, "mcp")
      const withoutReferences = (value: unknown) => JSON.stringify(value, (key, entry) => key === "reference" ? undefined : entry)
      assert.strictEqual(withoutReferences(retained.answer), withoutReferences(opened.answer))
      const references = [opened.answer, retained.answer].flatMap((answer) =>
        answer.statements.map((claim) => claim.destinations?.[0]?.reference))
      assert.strictEqual(new Set(references).size, 4)
      yield* h.copy.run(Objects.trash({ id: selected.id }))
      const unavailable = yield* h.answerFor(op, input, "mcp")
      assert.deepStrictEqual(unavailable.answer.passages[0]?.fileIds, [])
      assert.deepStrictEqual(unavailable.answer.statements[0]?.destinations,
        [{ passage: 1, kind: "unavailable", reason: "no_current_file" }])
      assert.deepStrictEqual([reads, writes], [2, 3])
      assert.lengthOf(h.lines.filter((line) => line.block === "CITATION_RESOLVED"), 6)
      assert.notInclude(JSON.stringify(h.lines), markdown)
    })), 60_000)

  it.live("links the offered choice, exact clip, derived context, and interrupted render independently", () =>
    live(Effect.gen(function*() {
      const original = "A statement."
      const markdown = "---\naudio_stream: 0\n---\n\nHidden transcript"
      const hash = (data: string) => createHash("sha256").update(data).digest("hex")
      const contentId = "sha256:" + hash(original)
      const note = () => Effect.succeed({ found: true, epoch: 2, final: true, sha256: hash(markdown), markdown,
        describe: { state: "done" } } as const)
      const h = yield* harness({}, note)
      const file = yield* h.file(contentId)
      const fs = yield* FileSystem.FileSystem
      const blobs = BlobStore.layer((yield* fs.makeTempDirectoryScoped()) + "/blobs").pipe(Layer.provide(NodeServices.layer))
      const { reference, read, foreign } = yield* Effect.gen(function*() {
        const store = yield* BlobStore
        const workspace = yield* CurrentWorkspace
        yield* fs.writeFileString(store.pathOf(contentId)!, original)
        const range = { offset: 0, bytes: Buffer.byteLength(markdown) }
        const p = decode(AnswerPassage, { ...passage, contentId, fileIds: [file.id], kind: "media", range,
          note: { contentId: "sha256:" + hash(markdown), epoch: 2 } })
        const choices = [2000, 4000].map((startMs, i) =>
          ({ segment: i + 1, startMs, endMs: startMs + 500, noteRange: range }))
        const destination = issueCitation(yield* LakeStore, yield* Clock.Clock, "mcp", op, decode(AnswerStatement, statement),
          p, { kind: "passage", passage: 1, reason: "ambiguous", choices }, workspace.id, file.id)
        const foreign = yield* makeCitation.pipe(Effect.provideService(CurrentWorkspace, { ...workspace, id: "other" }))
        return { reference: destination.reference!, read: yield* makeCitation, foreign }
      }).pipe(Effect.provide(Layer.mergeAll(blobs, Layer.succeedContext(h.copy.context),
        Layer.mock(PipelineView)({ note }), Layer.succeed(Clock.Clock, Clock.Clock.defaultValue()))))
      const render = yield* Effect.acquireRelease(Effect.sync(() => vi.spyOn(processApi, "runCitationPreview")),
        spy => Effect.sync(() => spy.mockRestore()))
      const clip = (context: boolean) => JSON.stringify({
        kind: "time", segment: 2, startMs: context ? 3000 : 4000, endMs: context ? 5500 : 4500,
        transcriptStartMs: 4000, transcriptEndMs: 4500, sampleCount: context ? 40000 : 8000, audioStream: 0,
        mode: context ? "context" : "exact", data: Buffer.from(context ? "surrounding" : "clip").toString("base64")
      })
      render.mockResolvedValueOnce(clip(false)).mockResolvedValueOnce(clip(true))
      const line = (id: string, block = "CITATION_RETURNED") => h.lines.find(l => l.operation_id === id && l.block === block)!
      yield* foreign("foreign", { reference }, "mcp")
      assert.notProperty(line("foreign", "CITATION_REJECTED"), "citation_id")
      yield* read("choose", { reference }, "mcp")
      assert.deepInclude(line("choose"), { kind: "passage", reason: "ambiguous", fallback: true, choices: 2 })
      assert.notProperty(line("choose"), "fragment_sha256")
      const issued = line(op, "CITATION_ISSUED")
      for (const id of [op, "choose"]) {
        const choices = h.lines.filter(l => l.operation_id === id && l.block === "CITATION_CHOICE")
        assert.deepStrictEqual(choices.map(item => [item.citation_id, item.choice_index, item.segment, item.start_ms]),
          [[issued.citation_id, 1, 1, 2000], [issued.citation_id, 2, 2, 4000]])
      }
      const result = yield* read("clip", { reference, choice: 2 }, "mcp")
      if (!("preview" in result && result.preview.kind === "time")) throw new Error("missing clip")
      const context = result.preview.contextReference!
      assert.deepInclude(line("clip"), { purpose: "citation", statement: "s1", citation_id: issued.citation_id,
        offered_by: "choose", choice: 2, segment: 2, mode: "exact", start_ms: 4000, fragment_sha256: hash("clip") })
      yield* read("context", { reference: context }, "mcp")
      const derived = line("clip", "CITATION_CONTEXT_ISSUED")
      assert.notEqual(derived.context_id, issued.citation_id)
      assert.deepInclude(line("context"), { citation_id: derived.context_id, mode: "context", start_ms: 3000,
        requested_start_ms: 4000, fragment_sha256: hash("surrounding") })
      const entered = Promise.withResolvers<void>()
      render.mockImplementationOnce((_req, _bytes, _path, signal) => new Promise(resolve => {
        signal.addEventListener("abort", () => resolve(undefined))
        entered.resolve()
      }))
      const fiber = yield* Effect.forkChild(read("interrupt", { reference, choice: 2 }, "mcp"))
      yield* Effect.promise(() => entered.promise)
      yield* Fiber.interrupt(fiber)
      assert.deepInclude(line("interrupt", "CITATION_CANCELLED"), {
        citation_id: issued.citation_id, choice: 2, answer_operation_id: op, offered_by: "choose" })
      assert.isUndefined(line("interrupt"))
      assert.deepInclude(h.lines.find(l => l.preview_operation_id === "interrupt" && l.block === "ORIGINAL_FINISHED"),
        { outcome: "cancelled", citation_id: issued.citation_id })
      for (const value of [reference, context, "Hidden transcript", original, Buffer.from("clip").toString("base64")]) {
        assert.notInclude(JSON.stringify(h.lines), value)
      }
    })), 60_000)

  it.live("keeps unrecognized child codes and identities out of the diagnostic stream", () =>
    live(Effect.gen(function*() {
      const marker = "private_marker"
      const h = yield* harness({
        answer: operationId => Effect.succeed({
          operationId, searchOperationId: marker, searchReused: false,
          answer: { ...body, state: "refused", statements: [], passages: [], reason: marker }
        })
      })
      const result = yield* h.answerFor(op, { query: marker }, "http")
      assert.equal(result.answer.reason, marker)
      const summary = h.lines.find(line => line.block === "MCP_ANSWER_READ")!
      assert.equal(summary.reason, "unknown")
      assert.notProperty(summary, "search_operation_id")
      assert.notInclude(JSON.stringify(h.lines), marker)
    })), 60_000)

  it.live("reads the bound original only on its channel and rejects changed, malformed and stale requests before delivery", () =>
    live(Effect.gen(function*() {
      const markdown = "A statement."
      const sha256 = createHash("sha256").update(markdown).digest("hex")
      const contentId = "sha256:" + sha256
      const fileIds: Array<string> = []
      let epoch = 2
      let reads = 0
      const note: PipelineView["Service"]["note"] = () => {
        reads++
        return Effect.succeed({ found: true, epoch, final: true, sha256, markdown, describe: { state: "done" } })
      }
      const h = yield* harness({
        answer: (operationId) => Effect.succeed({
          operationId, searchOperationId: operationId, searchReused: false,
          answer: { ...body, passages: [{ ...passage, contentId, fileIds, note: { contentId, epoch: 2 },
            range: { offset: 0, bytes: Buffer.byteLength(markdown) }, kind: "text", text: markdown,
            sentBytes: Buffer.byteLength(markdown) }], statements: [statement] }
        })
      }, note)
      const selected = yield* h.file(contentId)
      fileIds.push(selected.id)
      const issued = yield* h.answerFor(op, { query: "Which?" }, "http")
      const reference = issued.answer.statements[0]!.destinations![0]!.reference!
      const fs = yield* FileSystem.FileSystem
      const directory = yield* fs.makeTempDirectoryScoped()
      const blobs = BlobStore.layer(directory + "/blobs").pipe(Layer.provide(NodeServices.layer))
      const read = yield* Effect.gen(function*() {
        const store = yield* BlobStore
        yield* fs.writeFileString(store.pathOf(contentId)!, markdown)
        return yield* makeCitation
      }).pipe(Effect.provide(Layer.mergeAll(blobs, Layer.succeedContext(h.copy.context),
        Layer.mock(PipelineView)({ note }), Layer.succeed(Clock.Clock, Clock.Clock.defaultValue()))))
      const count = reads
      assert.deepInclude(yield* read("bad", { reference: "0".repeat(64) }, "mcp"),
        { reason: "reference_unavailable", message: "This link no longer works. Ask the question again." })
      assert.deepInclude(yield* read("choice", { reference, choice: 1 }, "http"), { reason: "invalid_choice" })
      assert.deepInclude(yield* read("wrong", { reference }, "mcp"), { reason: "reference_unavailable" })
      assert.strictEqual(reads, count)
      assert.deepInclude(yield* read("open", { reference }, "http"),
        { preview: { kind: "text", text: markdown }, fileId: selected.id, answerOperationId: op, epoch: 2 })
      epoch++
      assert.deepInclude(yield* read("stale", { reference }, "http"),
        { reason: "changed", message: "The file or its note has changed since the answer. Ask the question again." })
      yield* h.copy.run(Objects.trash({ id: selected.id }))
      const before = reads
      assert.deepInclude(yield* read("trash", { reference }, "http"),
        { reason: "in_trash", message: "The file is in the trash or was removed, so its place cannot be opened." })
      assert.strictEqual(reads, before)
      assert.notInclude(JSON.stringify(h.lines), reference)
      assert.notInclude(JSON.stringify(h.lines), markdown)
    })), 60_000)

  it.live("says what happened when a place cannot be opened, and waits for a slow reader within one clock (SPEC-328, B4 and B5)", () =>
    live(Effect.gen(function*() {
      const markdown = "A statement."
      const sha256 = createHash("sha256").update(markdown).digest("hex")
      const contentId = "sha256:" + sha256
      const fileIds: Array<string> = []
      let mode: "ok" | "away" | "none" = "ok"
      let delay = 0
      let broken = false
      let sentExtra = 0
      const note: PipelineView["Service"]["note"] = () => mode === "away" ? Effect.fail(new NoteUnavailable({ reason: "unavailable", retryable: true })) :
        Effect.succeed(mode === "none" ? { found: false } as any :
          { found: true, epoch: 2, final: true, sha256, markdown, describe: { state: "done" } })
      const h = yield* harness({
        answer: (operationId) => Effect.succeed({
          operationId, searchOperationId: operationId, searchReused: false,
          answer: { ...body, passages: [{ ...passage, contentId, fileIds, note: { contentId, epoch: 2 },
            range: { offset: 0, bytes: Buffer.byteLength(markdown) }, kind: "text", text: markdown,
            sentBytes: Buffer.byteLength(markdown) + sentExtra }], statements: [statement] }
        })
      }, note)
      const selected = yield* h.file(contentId)
      fileIds.push(selected.id)
      const reference = (yield* h.answerFor(op, { query: "Which?" }, "http")).answer.statements[0]!.destinations![0]!.reference!
      // The same passage with a size that does not match its text: the worker is not asked, and the preview is a passage.
      sentExtra = 1
      const passageReference = (yield* h.answerFor(op, { query: "Which?" }, "http")).answer.statements[0]!.destinations![0]!.reference!
      sentExtra = 0
      const fs = yield* FileSystem.FileSystem
      const directory = yield* fs.makeTempDirectoryScoped()
      const real = BlobStore.layer(directory + "/blobs").pipe(Layer.provide(NodeServices.layer))
      // A reader that delivers slowly: its open waits `delay` before it hashes.
      const slow = Layer.effect(BlobStore)(Effect.gen(function*() {
        const store = yield* BlobStore
        return BlobStore.of({ ...store, open: ((id: string, o: any, max: any) =>
          Effect.sleep(delay).pipe(Effect.flatMap(() => store.open(id, o, max)),
            Effect.map((opened) => broken ? { ...opened, unchanged: Effect.fail(new Unreadable({ code: "BLOB_CHANGED", reason: "x" })) } : opened))) as typeof store.open })
      })).pipe(Layer.provideMerge(real))
      let stored = false
      const read = yield* Effect.gen(function*() {
        const store = yield* BlobStore
        yield* fs.writeFileString(store.pathOf(contentId)!, markdown)
        stored = true
        return yield* makeCitationWith(900)
      }).pipe(Effect.provide(Layer.mergeAll(slow, Layer.succeedContext(h.copy.context),
        Layer.mock(PipelineView)({ note }), Layer.succeed(Clock.Clock, Clock.Clock.defaultValue()))))
      assert.isTrue(stored)
      const sentence = (reason: string) => (reasons as any)[reason]
      const reasons = {
        note_unavailable: "The note could not be read just now. Try again in a minute.",
        changed: "The file or its note has changed since the answer. Ask the question again.",
        original_timeout: "The place could not be opened in time. Try again."
      }
      mode = "away"
      assert.deepInclude(yield* read("away", { reference }, "http"), { reason: "note_unavailable", message: sentence("note_unavailable") })
      mode = "none"
      assert.deepInclude(yield* read("none", { reference }, "http"), { reason: "changed", message: sentence("changed") })
      mode = "ok"
      // Past the clock: refused as a time-out, in about the clock and no later, and the place is free for the next preview.
      delay = 5_000
      const began = yield* Clock.currentTimeMillis
      assert.deepInclude(yield* read("late", { reference }, "http"), { reason: "original_timeout", message: sentence("original_timeout") })
      assert.isBelow((yield* Clock.currentTimeMillis) - began, 2_500)
      delay = 0
      assert.deepInclude(yield* read("free", { reference }, "http"), { preview: { kind: "text", text: markdown } })
      // Two slow readers that take a third of the clock each, and a third that waits for them: all three open.
      delay = 400
      const three = yield* Effect.all([read("a", { reference }, "http"), read("b", { reference }, "http"), read("c", { reference }, "http")],
        { concurrency: 3 })
      for (const each of three) assert.deepInclude(each, { preview: { kind: "text", text: markdown } })
      // Written to while it rendered (`unchanged` fails): nothing is sent, and the same for a passage the renderer made nothing of.
      broken = true
      const sentence2 = "The original could not be read just now. Try again."
      assert.deepInclude(yield* read("written", { reference }, "http"), { reason: "original_unreadable", message: sentence2 })
      assert.deepInclude(yield* read("written2", { reference: passageReference }, "http"), { reason: "original_unreadable", message: sentence2 })
      broken = false
      assert.deepInclude(yield* read("passage", { reference: passageReference }, "http"), { preview: { kind: "passage", reason: "invalid_location" } })
      // The stored original removed: missing, not a passing fault.
      yield* fs.remove(directory + "/blobs/" + sha256)
      delay = 0
      assert.deepInclude(yield* read("gone", { reference }, "http"), { reason: "missing_original" })
      const rejected = h.lines.filter(line => line.block === "CITATION_REJECTED").map(line => line.reason)
      assert.deepStrictEqual(rejected, ["note_unavailable", "changed", "original_timeout", "original_unreadable", "original_unreadable", "missing_original"])
    })), 60_000)

  it.live("opens a place near the end of a recording over 10 MB for the page and for an agent, and reads its bytes once (SPEC-328, test 1)", () =>
    live(Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const directory = yield* fs.makeTempDirectoryScoped()
      // A tone that changes every second, 16 kHz mono: 11 MB, over the 10,000,000 bytes that stopped a citation before.
      const wav = join(directory, "tone.wav")
      execFileSync("ffmpeg", ["-v", "error", "-y", "-f", "lavfi", "-i", "aevalsrc=0.5*sin(2*PI*(300+40*floor(t))*t):s=16000:d=345",
        "-c:a", "pcm_s16le", wav])
      const original = readFileSync(wav)
      assert.isAbove(original.length, 10_000_000)
      const hash = (data: string | Buffer) => createHash("sha256").update(data).digest("hex")
      const contentId = "sha256:" + hash(original)
      const markdown = "---\naudio_stream: 0\n---\n\n[330.0] The tone of the 330th second."
      const note = () => Effect.succeed({ found: true, epoch: 2, final: true, sha256: hash(markdown), markdown,
        describe: { state: "done" } } as const)
      const h = yield* harness({}, note)
      const file = yield* h.file(contentId, original.length)
      const blobs = BlobStore.layer(directory + "/blobs").pipe(Layer.provide(NodeServices.layer))
      const range = { offset: 0, bytes: Buffer.byteLength(markdown) }
      const { issue, read } = yield* Effect.gen(function*() {
        const store = yield* BlobStore
        const workspace = yield* CurrentWorkspace
        writeFileSync(store.pathOf(contentId)!, original)
        const p = decode(AnswerPassage, { ...passage, contentId, fileIds: [file.id], kind: "media", range,
          note: { contentId: "sha256:" + hash(markdown), epoch: 2 } })
        const lake = yield* LakeStore
        const clock = yield* Clock.Clock
        const issue = (channel: "http" | "mcp") => issueCitation(lake, clock, channel, op, decode(AnswerStatement, statement), p,
          { kind: "time", passage: 1, segment: 1, startMs: 330_000, endMs: 331_000, noteRange: range }, workspace.id, file.id).reference!
        return { issue, read: yield* makeCitation }
      }).pipe(Effect.provide(Layer.mergeAll(blobs, Layer.succeedContext(h.copy.context),
        Layer.mock(PipelineView)({ note }), Layer.succeed(Clock.Clock, Clock.Clock.defaultValue()))))
      const truth = execFileSync("ffmpeg", ["-v", "error", "-i", wav, "-ss", "330", "-t", "1", "-ac", "1", "-ar", "16000", "-f", "s16le", "pipe:1"],
        { maxBuffer: 10_000_000 })
      for (const channel of ["http", "mcp"] as const) {
        const result = yield* read("big-" + channel, { reference: issue(channel) }, channel)
        if (!("preview" in result && result.preview.kind === "time")) throw new Error("no clip over " + channel)
        assert.deepInclude(result.preview, { startMs: 330_000, endMs: 331_000, transcriptStartMs: 330_000, sampleCount: 16_000 })
        assert.isTrue(Buffer.from(result.preview.data, "base64").subarray(44).equals(truth))
        assert.notProperty(result.preview, "clipMethod")
        const returned = h.lines.find(line => line.operation_id === "big-" + channel && line.block === "CITATION_RETURNED")!
        assert.strictEqual(returned.clip_method, "seek")
        for (const block of ["BLOB_OPENED", "BLOB_VERIFIED", "BLOB_UNCHANGED", "BLOB_CLOSED"]) {
          assert.lengthOf(h.lines.filter(line => line.preview_operation_id === "big-" + channel && line.block === block), 1, block)
        }
      }
    })), 120_000)

  it.live("puts the recording's own lines in place of a sentence that names a person, in a removed one too, and withholds a `missing` that names one", () =>
    live(Effect.gen(function*() {
      const hash = (data: string) => createHash("sha256").update(data).digest("hex")
      const words = ["Это Вера.", "Иван отвечает за доставку палатки.", "Кто заберёт палатку со склада?", "Я заберу палатку в субботу."]
      const literals = words.map((word) => word.replace(/[.,?]/g, (char) => `&#${char.charCodeAt(0)};`))
      const before = "## Time Contents\n\n- [0:00:00.000](#speech-s1)\n\n## Transcript\n\n"
      const rows = literals.map((literal, i) => `- <a id="speech-s${i + 1}"></a>[0:00:0${i}.000](#speech-s${i + 1}) ${literal}\n`)
      const offsets = words.map((_, i) => Buffer.byteLength(words.slice(0, i).join("\n")) + (i ? 1 : 0))
      const records = words.map((word, i) => `s${i + 1} ${i * 1000} ${i * 1000 + 900} ${offsets[i]} ${offsets[i]! + Buffer.byteLength(word)}\n`).join("")
      const payload = before + rows.join("") + `\n<!-- mdfy-speech-timeline-v1\n${records}-->\n`
      const original = "original bytes"
      const wrap = (n: number, part: string) => `<!--mdfy-v3-0-open-f${n}--><a id="mdfy-v3-0-f${n}"></a>\n^mdfy-v3-0-f${n}\n\n${part}<!--mdfy-v3-0-close-f${n}-->\n`
      const markdown = `---\nkind: media\nsha256: ${hash(original)}\nduration_ms: 4000\naudio_stream: 0\nenrich_format_version: 2\n` +
        `source_sha256: sha256:${hash(payload)}\nsource_bytes: ${Buffer.byteLength(payload)}\nmentions:\n- id: "m1"\n  name: "Иван"\n- id: "m2"\n  name: "Вера"\n---\n\n` +
        wrap(1, before) + wrap(2, payload.slice(before.length, payload.indexOf("s2 1000")) ) + wrap(3, payload.slice(payload.indexOf("s2 1000")))
      const noteBytes = Buffer.from(markdown)
      const offset = noteBytes.indexOf(literals[0]!)
      const range = { offset, bytes: noteBytes.indexOf(literals[3]!) + Buffer.byteLength(literals[3]!) - offset }
      const contentId = "sha256:" + hash(original)
      const ids = { file: "" }
      const sentences = { first: "Доставка палатки поручена Ивану.", second: "Палатку заберут в субботу.", removed: "Вера заберёт палатку со склада в субботу.",
        missing: "В заметках нет сведений о том, что Иван оплатит.", unrelated: "Это о другом." }
      let readable = true
      const h = yield* harness({
        answer: (operationId) => Effect.succeed({
          operationId, searchOperationId: operationId, searchReused: false,
          answer: { ...body, graph: { ...graph, facts: [] }, missing: sentences.missing,
            passages: [{ ...passage, kind: "media", contentId, fileIds: [ids.file], range, text: words.join(" "), sentBytes: Buffer.byteLength(words.join(" ")), sentWhole: true, note: { contentId: "sha256:" + hash(markdown), epoch: 2 } }],
            statements: [sentences.first, sentences.second].map((text, i) => ({ ...statement, id: "s" + (i + 1), facts: [], kinds: [], marks: [], check: "supported", text })),
            doubted: [{ text: sentences.removed, cites: [1] }, { text: sentences.unrelated, cites: [1] }] }
        })
      }, () => Effect.succeed(readable ? { found: true, epoch: 2, final: true, sha256: hash(markdown), markdown, describe: { state: "done" } } as const : { found: false }))
      ids.file = (yield* h.file(contentId)).id
      for (const channel of ["http", "mcp"] as const) {
        const result = yield* h.answerFor(op, { query: "Who delivers the tent?" }, channel)
        const [one, two] = result.answer.statements
        // The first sentence and the removed one share lines 2 and 3: one block; the sentence that names nobody stays as it was.
        assert.deepStrictEqual(result.answer.statements.map(({ id }) => id), ["s1", "s2"])
        assert.deepStrictEqual(one!.lines!.map(({ segment }) => segment), [1, 2, 3, 4])
        assert.strictEqual(one!.text, words.map((word, i) => `[0:00:0${i}.000] ${word}`).join("\n"))
        assert.deepInclude(one, { facts: [], kinds: [], marks: ["speaker_not_marked"], check: "not_needed" })
        assert.deepInclude(one!.destinations![0], { kind: "passage", reason: "ambiguous" })
        assert.deepInclude(two, { text: sentences.second, check: "supported" })
        assert.notProperty(two, "lines")
        assert.deepInclude(result.answer, { missing: null, missingOutcome: "not_shown" })
        assert.notProperty(result.answer, "doubted")
        const wire = JSON.stringify(result)
        for (const text of [sentences.first, sentences.removed, sentences.unrelated, sentences.missing]) assert.notInclude(wire, text)
      }
      const logged = h.lines.filter((line) => line.block === "RECORDING_LINES")
      assert.deepStrictEqual(logged.filter((line) => line.channel === "mcp").map(({ statement, reason, lines, first, last }) => [statement, reason, lines, first, last]),
        [["s1", "names_person", 3, 1, 3], ["s3", "removed", 3, 2, 4], ["s4", "removed", 0, undefined, undefined]])
      assert.notInclude(JSON.stringify(h.lines), "палатк")
      // A note that cannot be read: the place only, and the sentence is still not shown.
      readable = false
      const unread = (yield* h.answerFor(op, { query: "Who delivers the tent?" }, "mcp")).answer.statements[0]!
      assert.deepInclude(unread, { text: "…", lines: [] })
      assert.notInclude(JSON.stringify(unread), sentences.first)
    })), 60_000)

  it.live("keeps every link of a block that joins statements citing different passages, shows lines when only a removed sentence gave way, and keeps a `missing` that names nobody heard", () =>
    live(Effect.gen(function*() {
      const hash = (data: string) => createHash("sha256").update(data).digest("hex")
      const make = (original: string, words: string[]) => {
        const literals = words.map((word) => word.replace(/[.,?]/g, (char) => `&#${char.charCodeAt(0)};`))
        const before = "## Time Contents\n\n- [0:00:00.000](#speech-s1)\n\n## Transcript\n\n"
        const rows = literals.map((literal, i) => `- <a id="speech-s${i + 1}"></a>[0:00:0${i}.000](#speech-s${i + 1}) ${literal}\n`)
        const offsets = words.map((_, i) => Buffer.byteLength(words.slice(0, i).join("\n")) + (i ? 1 : 0))
        const records = words.map((word, i) => `s${i + 1} ${i * 1000} ${i * 1000 + 900} ${offsets[i]} ${offsets[i]! + Buffer.byteLength(word)}\n`).join("")
        const payload = before + rows.join("") + `\n<!-- mdfy-speech-timeline-v1\n${records}-->\n`
        const wrap = (n: number, part: string) => `<!--mdfy-v3-0-open-f${n}--><a id="mdfy-v3-0-f${n}"></a>\n^mdfy-v3-0-f${n}\n\n${part}<!--mdfy-v3-0-close-f${n}-->\n`
        const cut = payload.indexOf("s2 1000")
        const markdown = `---\nkind: media\nsha256: ${hash(original)}\nduration_ms: 4000\naudio_stream: 0\nenrich_format_version: 2\n` +
          `source_sha256: sha256:${hash(payload)}\nsource_bytes: ${Buffer.byteLength(payload)}\nmentions:\n- id: "m1"\n  name: "Иван"\n- id: "m2"\n  name: "Вера"\n---\n\n` +
          wrap(1, before) + wrap(2, payload.slice(before.length, cut)) + wrap(3, payload.slice(cut))
        const noteBytes = Buffer.from(markdown)
        const offset = noteBytes.indexOf(literals[0]!)
        const range = { offset, bytes: noteBytes.indexOf(literals[words.length - 1]!) + Buffer.byteLength(literals[words.length - 1]!) - offset }
        const contentId = "sha256:" + hash(original)
        return { contentId, markdown, passage: { ...passage, kind: "media", contentId, range, text: words.join(" "), sentBytes: Buffer.byteLength(words.join(" ")), sentWhole: true,
          note: { contentId: "sha256:" + hash(markdown), epoch: 2 } } }
      }
      const A = make("bytes a", ["Это Вера.", "Иван отвечает за доставку палатки.", "Кто заберёт палатку со склада?", "Я заберу палатку в субботу."])
      const B = make("bytes b", ["Добрый день.", "Это Иван.", "Погода хорошая сегодня.", "До встречи завтра."])
      const ids = { a: "", b: "" }
      let texts: Array<[string, number[]]> = []
      let missing = ""
      let kept: Array<[string, number[]]> = []
      let cut = false
      const h = yield* harness({
        answer: (operationId) => Effect.succeed({
          operationId, searchOperationId: operationId, searchReused: false,
          answer: { ...body, state: kept.length ? "answered" : "rejected", graph: { ...graph, facts: [] }, missing,
            passages: [{ ...A.passage, n: 1, fileIds: [ids.a], truncated: cut }, { ...B.passage, n: 2, fileIds: [ids.b], truncated: cut }],
            statements: kept.map(([text, cites], i) => ({ ...statement, id: "s" + (i + 1), facts: [], kinds: [], marks: [], check: "supported", text, cites })), doubted: texts.map(([text, cites]) => ({ text, cites })) }
        })
      }, ((contentId: string) => { const x = contentId === B.contentId ? B : A
        return Effect.succeed({ found: true, epoch: 2, final: true, sha256: hash(x.markdown), markdown: x.markdown, describe: { state: "done" } } as const) }) as any)
      ids.a = (yield* h.file(A.contentId)).id
      ids.b = (yield* h.file(B.contentId)).id
      // Two sentences give way and the second alone cites passage 2: the block keeps a link to it, with lines and with the place only.
      for (const [name, t, place] of [
        ["lines", [["Иван отвечает за доставку палатки.", [1]], ["Ивану поручена доставка палатки.", [1, 2]]], false],
        ["placeOnly", [["The invoice is paid by Ivan.", [1]], ["The contract is signed by Vera.", [1, 2]]], true]
      ] as const) {
        // With lines, both sentences are removed ones; for the place only they are kept ones whose lines are not found, in a long recording.
        texts = place ? [] : t as any
        kept = place ? t as any : []
        cut = place
        missing = "Нет сведений о том, что Иван оплатит."
        const result = yield* h.answerFor(op, { query: "Who?" }, "http")
        const block = result.answer.statements[0]!
        assert.deepStrictEqual([result.answer.statements.length, block.cites, block.destinations!.map((d) => d.passage), block.lines!.length > 0], [1, [1, 2], [1, 2], !place], name)
        assert.notInclude(block.destinations!.map((d: any) => d.reason), "no_current_file", name)
        // Only removed sentences gave way: the answer is no longer empty, and `missing` names a heard person: it is not shown.
        assert.strictEqual(result.answer.state, "answered", name)
        assert.deepInclude(result.answer, { missing: null, missingOutcome: "not_shown" })
      }
      kept = []; cut = false; texts = [["Иван отвечает за доставку палатки.", [1]]]
      missing = "Нет сведений об оплате Альфой."
      const stays = yield* h.answerFor(op, { query: "Who?" }, "http")
      assert.strictEqual(stays.answer.missing, missing)
      // The published schema of the tool does not hold the private field.
      assert.notProperty(AnswerBody.fields, "doubted")
      refuses(AnswerBody, { ...body, doubted: [] })
    })), 120_000)

  it.live("copies the input's `graph` into the child's request only when it is given (SPEC-105 AC-9)", () =>
    live(Effect.gen(function*() {
      const h = yield* harness()
      yield* h.answerFor(op, { query: "who?" }, "mcp")
      yield* h.answerFor(op, { query: "who?", graph: false }, "http")
      yield* h.answerFor(op, { query: "who?", graph: true }, "mcp")
      assert.deepStrictEqual(h.asked.map((request) => Object.hasOwn(request, "graph") ? request.graph : "absent"), ["absent", false, true])
      assert.deepStrictEqual(h.asked.map((request) => request.query), ["who?", "who?", "who?"])
    })), 60_000)

  it.live("gives the child's whole answer, and counts the graph's state, facts and removals in its log line, never a text (SPEC-105 AC-9, AC-10)", () =>
    live(Effect.gen(function*() {
      const h = yield* harness()
      const answered = yield* h.answerFor(op, { query: "who?" }, "mcp")
      assert.deepStrictEqual(answered.answer.graph.facts.map((each) => each.n), [1])
      assert.deepStrictEqual(answered.answer.statements.map((each) => each.id), ["s1"])
      const read = h.lines.filter((line) => line.block === "MCP_ANSWER_READ")
      assert.lengthOf(read, 1)
      assert.deepInclude(read[0]!, { graph: "used", facts: 1, removed_meaning: 0, state: "answered", kept: 1, passages: 1 })
      const text = JSON.stringify(h.lines)
      for (const word of ["Dauren", "schedule", "A statement", "who?", "Dauren takes it"]) assert.notInclude(text, word)
    })), 60_000)

  it.live("fails as a module fault, and says nothing of the body, when the child's answer lacks a new field (SPEC-105: every field required)", () =>
    live(Effect.gen(function*() {
      const h = yield* harness({
        answer: (operationId) => Effect.succeed({
          operationId, searchOperationId: operationId, searchReused: false, answer: without(body, "graph")
        })
      })
      const failed = yield* h.answerFor(op, { query: "who?" }, "mcp").pipe(Effect.result)
      assert.strictEqual(failed._tag, "Failure")
      assert.deepInclude((failed as any).failure, { _tag: "AnswerFailed", kind: "module" })
      assert.notInclude((failed as any).failure.message, "graph")
      assert.deepStrictEqual(h.lines.map((line) => [line.block, line.reason]), [["MCP_ANSWER_FAILED", "unexpected"]])
    })), 60_000)

  it.live("carries every new field with its empty value on the answers it builds itself, `graph.state` `off` unless the input is true (SPEC-106 AC-7)", () =>
    live(Effect.gen(function*() {
      const gone = yield* harness()
      const trashed = yield* gone.file(idOf("c"))
      yield* gone.copy.run(Objects.trash({ id: trashed.id }))
      const everyIdInTheTrash = { query: "x", filters: { fileIds: [trashed.id] } }
      for (const [input, state] of [
        [everyIdInTheTrash, "off"], [{ ...everyIdInTheTrash, graph: true }, "not_read"], [{ ...everyIdInTheTrash, graph: false }, "off"]
      ] as const) {
        const out = yield* gone.answerFor(op, input, "mcp")
        assert.deepInclude(out.answer, { state: "no_passages", ...emptyChecks(state), statements: [], passages: [], model: null })
        assert.strictEqual(out.searchReused, false)
      }
      assert.lengthOf(gone.asked, 0)
      assert.deepStrictEqual(gone.lines.map((line) => [line.state, line.graph, line.facts, line.removed_meaning]), [
        ["no_passages", "off", 0, 0], ["no_passages", "not_read", 0, 0], ["no_passages", "off", 0, 0]
      ])
    })), 60_000)

  it.live("does the same for an instance that cannot answer, and keeps its reason (SPEC-105 AC-9)", () =>
    live(Effect.gen(function*() {
      const cases = [
        [{ state: "not_configured" }, "answer_not_configured"], [{ state: "refused", reason: "daily_cap_reached" }, "daily_cap_reached"]
      ] as const
      for (const [status, reason] of cases) {
        const h = yield* harness({ answerStatus: Effect.succeed(status as any) })
        const trashed = yield* h.file(idOf("d"))
        yield* h.copy.run(Objects.trash({ id: trashed.id }))
        for (const [graphInput, state] of [[undefined, "off"], [true, "not_read"], [false, "off"]] as const) {
          const out = yield* h.answerFor(op, {
            query: "x", filters: { fileIds: [trashed.id] }, ...(graphInput === undefined ? {} : { graph: graphInput })
          }, "http")
          assert.deepInclude(out.answer, { state: status.state, reason, ...emptyChecks(state), statements: [], passages: [] })
        }
        assert.lengthOf(h.asked, 0)
      }
    })), 60_000)

  // SPEC-348, AC-1: the search child writes the day's spend into the store whose copy an update may still return.
  it.live("asks the search module for nothing while an update can still be undone, on both channels, and answers afterwards", () =>
    live(Effect.gen(function*() {
      const update = yield* updater
      const h = yield* harness()
      yield* Effect.sync(update.pause)
      for (const channel of ["http", "mcp"] as const) {
        const out = yield* h.answerFor(op, { query: "x", graph: true }, channel)
        assert.deepInclude(out.answer, { state: "refused", reason: "update_in_progress", ...emptyChecks("not_read"), statements: [], passages: [] })
        assert.strictEqual(unavailableMessage(out.answer, op),
          `update_in_progress. The app is being updated. Try again in a few minutes. Use search for the passages. Operation ${op}.`)
      }
      assert.lengthOf(h.asked, 0)
      assert.deepStrictEqual(h.lines.map(({ block, channel, reason }) => ({ block, channel, reason })),
        ["http", "mcp"].map((channel) => ({ block: "MCP_ANSWER_REFUSED", channel, reason: "update_in_progress" })))
      yield* Effect.sync(update.resume)
      assert.strictEqual((yield* h.answerFor(op, { query: "x" }, "mcp")).answer.state, "answered")
      assert.lengthOf(h.asked, 1)
    })), 60_000)

  it.live("does the same when the search module is not ready or provides no answer at all (SPEC-105 AC-9)", () =>
    live(Effect.gen(function*() {
      const down = yield* harness({
        answer: () => Effect.fail(new SearchUnavailable({ state: { state: "starting" } }))
      })
      for (const [graphInput, state] of [[undefined, "off"], [true, "not_read"], [false, "off"]] as const) {
        const out = yield* down.answerFor(op, { query: "x", ...(graphInput === undefined ? {} : { graph: graphInput }) }, "mcp")
        assert.deepInclude(out.answer, { state: "search_not_ready", ...emptyChecks(state), statements: [], passages: [] })
        assert.deepStrictEqual(out.search, { state: "starting" })
      }
      const none = yield* harness({ answer: undefined as any })
      const out = yield* none.answerFor(op, { query: "x", graph: false }, "mcp")
      assert.deepInclude(out.answer, { state: "search_not_ready", ...emptyChecks("off") })
    })), 60_000)

  it.live("writes `complete` on every MCP_ANSWER_READ: the index's own, or the server's progress on a path with no child answer (SPEC-068 Amendment 1, AC-19)", () =>
    live(Effect.gen(function*() {
      const waiting: IndexProgress = { notes: 3, units: 12, pendingVectors: 4, pendingNotes: 2, complete: false }
      const done: IndexProgress = { notes: 3, units: 12, pendingVectors: 0, pendingNotes: 0, complete: true }
      const completeOf = (h: { lines: Array<Line> }) => h.lines.filter((line) => line.block === "MCP_ANSWER_READ").map((line) => line.complete)
      // Written: the server's progress, and the child's own pending passages, decide.
      const written = yield* harness({ progress: Effect.succeed(waiting) })
      const out = yield* written.answerFor(op, { query: "x" }, "mcp")
      assert.deepInclude(out.index, { pendingNotes: 2, complete: false })
      assert.deepStrictEqual(completeOf(written), [false])
      const finished = yield* harness({ progress: Effect.succeed(done) })
      assert.strictEqual((yield* finished.answerFor(op, { query: "x" }, "mcp")).index.complete, true)
      assert.deepStrictEqual(completeOf(finished), [true])
      const meaningWaits = yield* harness({
        progress: Effect.succeed(done),
        answer: (operationId) => Effect.succeed({
          operationId, searchOperationId: operationId, searchReused: true, index: { notes: 3, units: 12, pendingVectors: 5 },
          answer: { ...body, state: "answered" }
        } as any)
      })
      assert.strictEqual((yield* meaningWaits.answerFor(op, { query: "x" }, "mcp")).index.complete, false)
      assert.deepStrictEqual(completeOf(meaningWaits), [false])
      // A refusal the child returns still carries an `index`: `complete` says what that index says, pending passages included.
      const refused = yield* harness({
        progress: Effect.succeed(done),
        answer: (operationId) => Effect.succeed({
          operationId, searchOperationId: operationId, searchReused: false, index: { notes: 3, units: 12, pendingVectors: 5 },
          answer: { ...body, state: "refused", reason: "daily_cap_reached" }
        } as any)
      })
      const refusedOut = yield* refused.answerFor(op, { query: "x" }, "mcp")
      assert.deepInclude(refusedOut.index, { pendingVectors: 5, complete: false })
      assert.deepStrictEqual(completeOf(refused), [false])
      // Every file given is in the trash: no child call; a refused job or no model: the progress at that moment.
      for (const [status, progress] of [
        [{ state: "configured" }, waiting], [{ state: "configured" }, done],
        [{ state: "not_configured" }, waiting], [{ state: "refused", reason: "daily_cap_reached" }, done]
      ] as const) {
        const h = yield* harness({ progress: Effect.succeed(progress), answerStatus: Effect.succeed(status as any) })
        const trashed = yield* h.file(idOf("e"))
        yield* h.copy.run(Objects.trash({ id: trashed.id }))
        const out = yield* h.answerFor(op, { query: "x", filters: { fileIds: [trashed.id] } }, "http")
        assert.strictEqual(out.index.complete, progress.complete)
        assert.deepStrictEqual(completeOf(h), [progress.complete])
      }
      // The search module is not ready: the index says incomplete, and so does the line.
      const down = yield* harness({ progress: Effect.succeed(done), answer: () => Effect.fail(new SearchUnavailable({ state: { state: "starting" } })) })
      assert.strictEqual((yield* down.answerFor(op, { query: "x" }, "mcp")).index.complete, false)
      assert.deepStrictEqual(completeOf(down), [false])
    })), 60_000)
})
