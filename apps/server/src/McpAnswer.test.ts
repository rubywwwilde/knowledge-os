// The MCP tool `answer` (McpAnswer.ts) on its own, as SPEC-105 changes it: the input's `graph`, the answer's schemas with every new
// field required and the reserved ones `NullOr`, and the answer function's own paths (`noPassages`) with their empty values. The
// tool and the route over the real router are in SearchRoutes.test.ts; the child's side is in `apps/search`.
import { NodeServices } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { Files, Folders, Objects } from "@knowledge-os/lake/operations"
import { Clock, Effect, FileSystem, Layer, Schema, type Scope } from "effect"
import { vi } from "vitest"
import { AnswerAnswer, AnswerBody, AnswerTools, AnswerGraph, AnswerParameters, AnswerPassage, AnswerRequestBody, AnswerStatement, GraphFact, makeAnswer, MeaningCheck } from "./McpAnswer.ts"
import { SearchParameters } from "./McpSearch.ts"
import {
  Engines, type AnswerRequest, type IndexProgress, Search, type SearchApi, SearchQueryFailed, SearchUnavailable
} from "./Search.ts"
import { freshHistory, serverCopy } from "./testing.ts"

const strict = { onExcessProperty: "error" } as const
const idOf = (letter: string) => `sha256:${letter.repeat(64)}`

const object = { objectId: "o-1", name: "Dauren Alzhanov", type: "person" }
const passage = {
  n: 1, cited: true, contentId: idOf("a"), note: { contentId: idOf("b"), epoch: 2 }, unitId: "f1", anchor: "mdfy-v3-0-f1",
  range: { offset: 120, bytes: 480 }, fileIds: ["file-1"], kind: "pdf", topic: "A topic", context: "A topic", text: "the words",
  truncated: false, sentBytes: 9, sentWhole: true, origin: "search", objects: [object], author: null
}
const statement = { id: "s1", text: "A statement.", cites: [1], facts: [1], kinds: ["decision"], check: "supported", links: null }
const fact = {
  n: 1, subject: object, relation: "assigned_to", object: { objectId: "o-2", name: "agree the schedule", type: "task" }, value: null,
  valueKind: "object", validFrom: null, validTo: null, timeKind: "none", current: true, passage: 1, quote: "Dauren takes it.", assertion: "a-1",
  origin: "model", cited: true, author: null
}
const meaningCheck = {
  state: "done", version: "c1", checkable: 1, supported: 1, overstated: 0, contradicted: 0, unsupported: 0, unchecked: 0
}
const graph = { state: "used", seeds: { named: 1, owner: false, passages: 2 }, objectsVisited: 3, facts: [fact] }
const body = {
  state: "answered", statements: [statement], missing: null, removed: 0, removedMeaning: 0, meaningCheck, graph, passages: [passage],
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

const harness = Effect.fnUntraced(function*(over: Partial<SearchApi> = {}) {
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
            if (record.function === "McpAnswer") lines.push(record)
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
    Layer.succeedContext(copy.context), Layer.succeed(Search, api), Layer.succeed(Clock.Clock, Clock.Clock.defaultValue())
  )))
  const folder = yield* copy.run(Folders.record({ name: "Library" }))
  let made = 0
  const file = (contentId: string) =>
    copy.run(Files.record({
      placement: { folderId: folder.id, path: `file-${++made}.md` },
      version: { contentId, size: 10, modifiedAt: "2026-11-30T09:00:00Z" }
    }))
  return { answerFor, asked, lines, copy, file, api }
})

const live = <A, E>(effect: Effect.Effect<A, E, FileSystem.FileSystem | Scope.Scope>) =>
  effect.pipe(Effect.scoped, Effect.provide(NodeServices.layer))

const emptyChecks = (state: "off" | "not_read") => ({
  removedMeaning: 0,
  meaningCheck: { state: "not_run" as const, version: "c1", checkable: 0, supported: 0, overstated: 0, contradicted: 0, unsupported: 0, unchecked: 0 },
  graph: { state, seeds: { named: 0, owner: false, passages: 0 }, objectsVisited: 0, facts: [] }
})
const op = "00000000-0000-4000-8000-000000000001"

describe("the answer function", () => {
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
