// The MCP tool `search`, spoken to over the MCP endpoint as Mcp.test.ts does: the server's copy of the Lake holds files
// made by the file operations, the pipeline's view is idle and the search module is a fake (a `SearchApi` whose answers
// a test sets), and the log is captured. What the real module does with a question is in Search.test.ts.
import { NodeServices } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { events } from "@knowledge-os/lake/Schema"
import { commit, remote } from "@knowledge-os/lake/testing"
import { Files, Folders, Objects } from "@knowledge-os/lake/operations"
import { Effect, FileSystem, Layer, type Scope } from "effect"
import { HttpRouter, HttpServer } from "effect/http"
import { readFileSync } from "node:fs"
import { vi } from "vitest"
import { BlobStore } from "./BlobStore.ts"
import { idleGraph } from "./GraphInboxFake.ts"
import { instructions, McpRoutes } from "./Mcp.ts"
import { docTypes, kinds, trimQuery } from "./McpSearch.ts"
import { PipelineView } from "./PipelineView.ts"
import { type ChildAnswer, type IndexProgress, Search, type SearchApi, SearchQueryFailed, type SearchRequest, SearchUnavailable, type SearchState } from "./Search.ts"
import { freshHistory, serverCopy } from "./testing.ts"

const idOf = (letter: string) => `sha256:${letter.repeat(64)}`
const missing = "00000000-0000-0000-0000-000000000000"

type Line = Record<string, any>

// What the fake search module says; a test changes it between calls.
interface Fake {
  state: SearchState
  progress: IndexProgress
  query: (operationId: string, request: SearchRequest) => Effect.Effect<ChildAnswer, SearchUnavailable | SearchQueryFailed>
  asked: Array<{ operationId: string; request: SearchRequest }>
}

const passage = (over: Record<string, unknown> = {}) => ({
  unitId: "f1", family: "fragment", anchor: "mdfy-v3-0-f1", range: { offset: 120, bytes: 480 }, context: "A topic · A section",
  text: "the words of the passage", truncated: false, rank: 1, score: 1.5, relevance: 0.91, matched: ["words", "vector"], via: ["unit", "fact"], ...over
})
const hit = (over: Record<string, unknown> = {}) => ({
  contentId: idOf("a"), note: { contentId: idOf("b"), epoch: 2, bytes: 900 }, current: true, fileIds: ["file-1"], kind: "text",
  docType: null, topic: "A topic", score: 1.5, units: [passage()], ...over
})

const fake = (): Fake => {
  const self: Fake = {
    state: { state: "ready" },
    progress: { notes: 3, units: 12, pendingVectors: 0, pendingNotes: 1, complete: false },
    asked: [],
    query: (operationId, request) => {
      self.asked.push({ operationId, request })
      return Effect.succeed({
        engines: { words: "used", exact: "no_terms", vectors: "pending", reranker: "not_configured" },
        index: { notes: 4, units: 20, pendingVectors: 5 },
        notes: [hit()]
      })
    }
  }
  return self
}

const harness = Effect.fnUntraced(function*(search: Fake) {
  const fs = yield* FileSystem.FileSystem
  const history = yield* freshHistory
  const copy = yield* serverCopy(history, yield* fs.makeTempDirectoryScoped(), yield* Effect.scope)
  const view = Layer.mock(PipelineView)({
    availability: Effect.succeed({ state: "ready" }),
    note: () => Effect.succeed({ found: false })
  })
  const api: SearchApi = {
    state: Effect.sync(() => search.state),
    progress: Effect.sync(() => search.progress),
    query: (operationId, request) => search.query(operationId, request)
  }
  const blobs = BlobStore.layer(yield* fs.makeTempDirectoryScoped()).pipe(Layer.provide(NodeServices.layer))
  const { handler } = yield* Effect.acquireRelease(
    Effect.sync(() =>
      HttpRouter.toWebHandler(
        McpRoutes.pipe(Layer.provide([
          Layer.succeedContext(copy.context), blobs, view, Layer.succeed(Search, api), idleGraph, HttpServer.layerServices, NodeServices.layer
        ])),
        { disableLogger: true }
      )
    ),
    (web) => Effect.promise(() => web.dispose())
  )

  // The log, whatever the function: only McpSearch's lines are kept.
  const lines: Array<Line> = []
  yield* Effect.acquireRelease(
    Effect.sync(() =>
      vi.spyOn(process.stderr, "write").mockImplementation((chunk: string | Uint8Array) => {
        for (const text of String(chunk).split("\n")) {
          if (text === "") continue
          try {
            const record = JSON.parse(text)
            if (record.function === "McpSearch") lines.push(record)
          } catch {
            // Not one of ours.
          }
        }
        return true
      })
    ),
    (spy) => Effect.sync(() => spy.mockRestore())
  )

  let nextId = 1
  const post = (message: object, session?: string) =>
    Effect.promise(() =>
      handler(
        new Request("http://127.0.0.1/mcp", {
          method: "POST",
          headers: {
            "host": "127.0.0.1:8100",
            "content-type": "application/json",
            "accept": "application/json, text/event-stream",
            "mcp-protocol-version": "2025-06-18",
            ...(session === undefined ? {} : { "mcp-session-id": session })
          },
          body: JSON.stringify({ jsonrpc: "2.0", ...message })
        })
      )
    )
  const initialized = yield* post({
    id: nextId++,
    method: "initialize",
    params: { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "test-agent", version: "1" } }
  })
  const session = initialized.headers.get("mcp-session-id") ?? undefined
  yield* post({ method: "notifications/initialized" }, session)

  const rpc = (name: string, args: object) =>
    post({ id: nextId++, method: "tools/call", params: { name, arguments: args } }, session).pipe(
      Effect.flatMap((response) => Effect.promise(() => response.json() as Promise<any>))
    )
  const call = Effect.fnUntraced(function*(args: object) {
    const answer = yield* rpc("search", args)
    assert.isUndefined(answer.error, JSON.stringify(answer.error))
    return answer.result as { isError?: boolean; structuredContent?: any; content: Array<{ type: string; text: string }> }
  })
  // A call that must answer.
  const answer = Effect.fnUntraced(function*(args: object) {
    const result = yield* call(args)
    assert.isFalse(result.isError, result.content[0]?.text)
    return result.structuredContent as any
  })
  // A call that must be refused: its message.
  const refused = Effect.fnUntraced(function*(args: object) {
    const result = yield* call(args)
    assert.isTrue(result.isError)
    assert.isUndefined(result.structuredContent)
    assert.lengthOf(result.content, 1)
    return result.content[0]!.text
  })
  // A call whose arguments the schema rejects: nothing reaches the tool and nothing is logged.
  const invalid = Effect.fnUntraced(function*(args: object) {
    const before = lines.length
    const asked = search.asked.length
    const result = yield* rpc("search", args)
    assert.isUndefined(result.result, JSON.stringify(args).slice(0, 200))
    assert.strictEqual(result.error.code, -32602)
    assert.strictEqual(lines.length, before)
    assert.strictEqual(search.asked.length, asked)
  })
  const tools = post({ id: nextId++, method: "tools/list", params: {} }, session).pipe(
    Effect.flatMap((response) => Effect.promise(() => response.json() as Promise<any>)),
    Effect.map((value) => value.result.tools as Array<any>)
  )
  const initializeInstructions = yield* Effect.promise(() => initialized.json() as Promise<any>).pipe(
    Effect.map((value) => value.result.instructions as string)
  )

  const folder = yield* copy.run(Folders.record({ name: "Library" }))
  let made = 0
  const file = (contentId: string) =>
    copy.run(Files.record({
      placement: { folderId: folder.id, path: `file-${++made}.md` },
      version: { contentId, size: 10, modifiedAt: "2026-11-30T09:00:00Z" }
    }))
  return { copy, lines, tools, call, answer, refused, invalid, file, rpc, initializeInstructions }
})

const live = <A, E>(effect: Effect.Effect<A, E, FileSystem.FileSystem | Scope.Scope>) =>
  effect.pipe(Effect.scoped, Effect.provide(NodeServices.layer))

describe("search is listed", () => {
  it.live("as a strict read-only tool with an input and an output schema, its kinds and document types the header's", () =>
    live(Effect.gen(function*() {
      const h = yield* harness(fake())
      const tool = (yield* h.tools).find((candidate) => candidate.name === "search")!
      assert.strictEqual(tool.inputSchema.type, "object")
      assert.isFalse(tool.inputSchema.additionalProperties)
      assert.deepStrictEqual(tool.annotations, { readOnlyHint: true, destructiveHint: false, idempotentHint: true, openWorldHint: false })
      assert.isDefined(tool.outputSchema)
      // SPEC-068 Amendment 4: what the reranker scored, as an agent reads it
      assert.include(JSON.stringify(tool.outputSchema), "the reranker scored: up to 30 passages of the whole ranking, chosen before each note is cut to unitsPerNote")
      assert.include(JSON.stringify(tool.outputSchema), "the first 20 passages by score, whatever their place in their note, and the best passage of each other note among the first 20 passages once each note is cut to unitsPerNote, at most 10 more")
      // SPEC-120: what `vectorsUpstream` says, as an agent reads it
      assert.include(JSON.stringify(tool.outputSchema), "vectorsUpstream")
      for (const word of ["pinned", "unpinned", "mismatch"]) assert.include(JSON.stringify(tool.outputSchema), `\"${word}\"`)
      assert.include(JSON.stringify(tool.outputSchema), "whether meaning search uses one fixed upstream (pinned), lets the provider choose one per call so the same query can rank differently (unpinned), or uses another upstream than the one that built the index (mismatch), which the operator fixes by reindexing; the results answer either way")
      assert.deepStrictEqual(tool.inputSchema.required, ["query"])
      const properties = tool.inputSchema.properties
      assert.deepStrictEqual(Object.keys(properties).sort(), ["filters", "limit", "query", "unitsPerNote", "versions"])
      // A client sees the query's bounds before it calls.
      assert.include(JSON.stringify(properties.query), "\"minLength\":1")
      assert.include(JSON.stringify(properties.query), "\"maxLength\":1000")
      const filters = properties.filters.properties
      assert.deepStrictEqual(Object.keys(filters).sort(), [
        "contentIds", "docTypes", "fileIds", "kinds", "organizations", "people", "places", "tags"
      ])
      assert.deepStrictEqual(filters.kinds.items.enum, [...kinds])
      assert.deepStrictEqual(filters.docTypes.items.enum, [...docTypes])
      assert.strictEqual(filters.contentIds.items.pattern, "^sha256:[0-9a-f]{64}$")
    })), 60_000)

  it("copies the pipeline's document types: the header's list and this one are equal", () => {
    const source = readFileSync(new URL("../../mdfy-pipeline/src/memory_os/description.py", import.meta.url), "utf8")
    const list = /^DOC_TYPES = \[([^\]]*)\]/m.exec(source)
    assert.isNotNull(list)
    const read = [...list![1]!.matchAll(/"([a-z_]+)"/g)].map((match) => match[1])
    assert.isAbove(read.length, 5)
    assert.deepStrictEqual([...docTypes], read)
  })

  it.live("in the instructions an agent gets, without a reason code", () =>
    live(Effect.gen(function*() {
      const h = yield* harness(fake())
      assert.strictEqual(h.initializeInstructions, instructions)
      assert.include(instructions, "search finds notes by words and by meaning")
      assert.include(instructions, "range.offset")
      assert.include(instructions, "index.complete")
      for (const code of ["unknown_file", "not_a_file", "no_terms", "not_configured", "unexpected"]) {
        assert.notInclude(instructions, code)
      }
    })), 60_000)
})

describe("a malformed call", () => {
  it.live("is a parameter error before the tool and the log", () =>
    live(Effect.gen(function*() {
      const search = fake()
      const h = yield* harness(search)
      const ok = idOf("a")
      for (const args of [
        {}, { query: "" }, { query: "   " }, { query: "x".repeat(1001) }, { query: 5 }, { query: "x", unexpected: true },
        { query: "x", limit: 0 }, { query: "x", limit: 51 }, { query: "x", limit: 1.5 }, { query: "x", limit: "8" },
        { query: "x", unitsPerNote: 0 }, { query: "x", unitsPerNote: 11 }, { query: "x", versions: "newest" },
        { query: "x", filters: { unknownFilter: ["a"] } }, { query: "x", filters: "pdf" },
        { query: "x", filters: { kinds: [] } }, { query: "x", filters: { kinds: ["spreadsheet"] } },
        { query: "x", filters: { docTypes: ["memo"] } }, { query: "x", filters: { docTypes: [] } },
        { query: "x", filters: { people: [] } }, { query: "x", filters: { people: [""] } },
        { query: "x", filters: { people: ["a".repeat(201)] } }, { query: "x", filters: { tags: Array.from({ length: 21 }, (_, i) => `t${i}`) } },
        { query: "x", filters: { fileIds: [] } }, { query: "x", filters: { fileIds: Array.from({ length: 201 }, () => "f") } },
        { query: "x", filters: { fileIds: [""] } },
        { query: "x", filters: { contentIds: ["abc"] } }, { query: "x", filters: { contentIds: [`sha256:${"A".repeat(64)}`] } },
        { query: "x", filters: { contentIds: [] } }, { query: "x", filters: { contentIds: [ok, 5] } }
      ]) yield* h.invalid(args)
      // The edges are fine.
      yield* h.answer({ query: "x".repeat(1000), limit: 50, unitsPerNote: 10, versions: "all" })
      yield* h.answer({ query: "  x  ", limit: 1, unitsPerNote: 1, filters: {} })
      yield* h.answer({
        query: "x",
        filters: {
          kinds: [...kinds], docTypes: [...docTypes], people: Array.from({ length: 20 }, (_, i) => `p${i}`),
          organizations: ["o".repeat(200)], places: ["p"], tags: ["t"], contentIds: [ok]
        }
      })
    })), 60_000)
})

describe("a search", () => {
  it.live("asks the module with the defaults and a trimmed query, and answers with its notes and what only the server knows", () =>
    live(Effect.gen(function*() {
      const search = fake()
      const h = yield* harness(search)
      const answer = yield* h.answer({ query: "  what about the words?  " })
      assert.match(answer.operationId, /^[0-9a-f-]{36}$/)
      assert.deepStrictEqual(search.asked[0]!.request, {
        query: "what about the words?", limit: 8, unitsPerNote: 3, versions: "current", filters: {}
      })
      assert.strictEqual(search.asked[0]!.operationId, answer.operationId)
      assert.deepStrictEqual(answer.search, { state: "ready" })
      // The counts of the answer, and the server's own: what is pending, and whether the first reconciliation is done.
      assert.deepStrictEqual(answer.index, { notes: 4, units: 20, pendingNotes: 1, pendingVectors: 5, complete: false })
      assert.deepStrictEqual(answer.engines, { words: "used", exact: "no_terms", vectors: "pending", reranker: "not_configured" })
      assert.deepStrictEqual(answer.notes, [hit()])

      const given = yield* h.answer({
        query: "x", limit: 2, unitsPerNote: 1, versions: "all", filters: { kinds: ["pdf"], tags: ["a"], contentIds: [idOf("c")] }
      })
      assert.deepStrictEqual(search.asked[1]!.request, {
        query: "x", limit: 2, unitsPerNote: 1, versions: "all", filters: { kinds: ["pdf"], tags: ["a"], contentIds: [idOf("c")] }
      })
      assert.isDefined(given)
    })), 60_000)

  it.live("is complete only when no note waits and no passage waits for its meaning", () =>
    live(Effect.gen(function*() {
      const search = fake()
      search.progress = { notes: 3, units: 12, pendingVectors: 0, pendingNotes: 0, complete: true }
      const h = yield* harness(search)
      assert.isFalse((yield* h.answer({ query: "x" })).index.complete)
      search.query = () => Effect.succeed({
        engines: { words: "used", exact: "used", vectors: "used", reranker: "used" }, index: { notes: 3, units: 12, pendingVectors: 0 }, notes: []
      })
      assert.isTrue((yield* h.answer({ query: "x" })).index.complete)
      // The query is counted in characters, not UTF-16 units: 600 of them are 1,200 units.
      yield* h.answer({ query: "😀".repeat(600) })
    })), 60_000)

  it.live("keeps the optional places of a passage and the whole answer to what a note's passages can hold", () =>
    live(Effect.gen(function*() {
      const search = fake()
      const rich = hit({
        kind: "xlsx", docType: "table", current: false, fileIds: [],
        units: [passage({
          page: { first: 3, last: 4 }, time: { startMs: 1000, endMs: 61000 }, segments: { first: 2, last: 9 }, slide: 4,
          sheet: { number: 2, name: "Plan" }, columns: "A-F", rows: { first: 2, last: 58 }, anchor: null
        })]
      })
      search.query = () => Effect.succeed({
        engines: { words: "used", exact: "used", vectors: "used", reranker: "used" }, index: { notes: 1, units: 1, pendingVectors: 0 }, notes: [rich]
      })
      const h = yield* harness(search)
      assert.deepStrictEqual((yield* h.answer({ query: "plan" })).notes, [rich])
    })), 60_000)

  it.live("states the reranker and the meaning engine in every state, and a passage the reranker did not score has no relevance", () =>
    live(Effect.gen(function*() {
      const search = fake()
      const unscored = hit({ units: [passage({ rank: 2, relevance: undefined }), passage({ unitId: "f2", rank: 1 })] })
      delete (unscored.units[0] as Record<string, unknown>).relevance
      const states = [
        ["used", "used"], ["timed_out", "timed_out"], ["unavailable", "unavailable"], ["failed", "failed"],
        ["loading", "not_needed"], ["pending", "not_configured"]
      ] as const
      const h = yield* harness(search)
      for (const [vectors, reranker] of states) {
        search.query = () => Effect.succeed({
          engines: { words: "used", exact: "used", vectors, reranker }, index: { notes: 1, units: 2, pendingVectors: 0 }, notes: [unscored]
        })
        const answer = yield* h.answer({ query: "x" })
        assert.deepStrictEqual(answer.engines, { words: "used", exact: "used", vectors, reranker })
        assert.isUndefined((answer.notes[0] as any).units[0].relevance)
        assert.strictEqual((answer.notes[0] as any).units[1].relevance, 0.91)
        assert.deepStrictEqual((answer.notes[0] as any).units.map((unit: any) => unit.rank), [2, 1])
      }
      const lines = h.lines.filter((line) => line.block === "MCP_SEARCH_READ").map((line) => line.reranker)
      assert.deepStrictEqual(lines, states.map(([, reranker]) => reranker))
      // SPEC-120: the child's `vectorsUpstream` reaches the agent in `engines`, whatever its value
      for (const vectorsUpstream of ["pinned", "unpinned", "mismatch"] as const) {
        search.query = () => Effect.succeed({
          engines: { words: "used", exact: "used", vectors: "used", reranker: "used", vectorsUpstream },
          index: { notes: 1, units: 1, pendingVectors: 0 }, notes: [unscored]
        })
        assert.deepStrictEqual((yield* h.answer({ query: "x" })).engines,
          { words: "used", exact: "used", vectors: "used", reranker: "used", vectorsUpstream })
      }
    })), 60_000)

  it.live("logs one line that counts the call and holds no text", () =>
    live(Effect.gen(function*() {
      const search = fake()
      search.progress = { ...search.progress, complete: true, pendingNotes: 0 }
      const h = yield* harness(search)
      yield* h.answer({ query: "a secret phrase about Zorvalt", filters: { kinds: ["pdf"], tags: ["t"] }, versions: "all" })
      assert.lengthOf(h.lines, 1)
      const line = h.lines[0]!
      assert.deepInclude(line, {
        block: "MCP_SEARCH_READ", importance: 9, query_chars: 29, filters: 2, versions: "all", notes: 1, units: 1,
        vectors: "pending", reranker: "not_configured", complete: false
      })
      assert.isNumber(line.elapsed_ms)
      assert.match(line.operation_id, /^[0-9a-f-]{36}$/)
      const text = JSON.stringify(h.lines)
      for (const word of ["secret", "Zorvalt", "passage", "topic", "words"]) assert.notInclude(text, word)
    })), 60_000)

  it.live("refuses a file ID that names no file or is not a file, naming its place, and takes a file with no version", () =>
    live(Effect.gen(function*() {
      const search = fake()
      const h = yield* harness(search)
      const one = yield* h.file(idOf("a"))
      const bare = "bare-file"
      yield* h.copy.run(commit(
        events.objectCreated({ id: bare, typeId: "system:file", name: "", ...remote(1) }),
        events.filePlacementStarted({ id: bare, folderId: "any-folder", path: "bare.md", ...remote(2) })
      ))
      const unknown = yield* h.refused({ query: "x", filters: { fileIds: [one.id, missing] } })
      assert.include(unknown, missing)
      assert.include(unknown, "No object has the ID")
      assert.include(unknown, "filters.fileIds[1]")
      const notFile = yield* h.refused({ query: "x", filters: { fileIds: ["system:thing"] } })
      assert.include(notFile, "not a file")
      assert.strictEqual(search.asked.length, 0)
      const refusals = h.lines
      assert.deepStrictEqual(refusals.map((line) => [line.block, line.reason, line.index, line.importance]), [
        ["MCP_SEARCH_REFUSED", "unknown_file", 1, 9],
        ["MCP_SEARCH_REFUSED", "not_a_file", 0, 9]
      ])
      for (const [index, message] of [unknown, notFile].entries()) assert.include(message, refusals[index]!.operation_id)
      assert.notInclude(JSON.stringify(refusals), missing)
      // A file with no version is a file: it matches nothing, and the module is asked.
      yield* h.answer({ query: "x", filters: { fileIds: [bare, one.id] } })
      assert.deepStrictEqual(search.asked[0]!.request.filters.fileIds, [bare, one.id])
    })), 60_000)

  it.live("drops the files in the trash from filters.fileIds before the module sees them, and does not ask it when every ID is in the trash (SPEC-094 AC-6)", () =>
    live(Effect.gen(function*() {
      const search = fake()
      const h = yield* harness(search)
      const a = yield* h.file(idOf("a"))
      const b1 = yield* h.file(idOf("b"))
      const b2 = yield* h.file(idOf("b"))
      yield* h.copy.run(Objects.trash({ id: a.id }))
      yield* h.copy.run(Objects.trash({ id: b1.id }))
      for (const versions of ["all", "current"] as const) {
        const some = yield* h.answer({ query: "x", versions, filters: { fileIds: [b1.id, b2.id] } })
        assert.deepStrictEqual(search.asked.at(-1)!.request.filters.fileIds, [b2.id])
        assert.lengthOf(some.notes, 1)
      }
      assert.strictEqual(search.asked.length, 2)
      // Every ID is in the trash: the module is not asked, and the answer is empty, not refused.
      for (const fileIds of [[b1.id], [a.id], [a.id, b1.id]]) {
        for (const versions of ["all", "current"] as const) {
          const none = yield* h.answer({ query: "x", versions, filters: { fileIds } })
          assert.deepStrictEqual(none.notes, [])
          assert.isUndefined(none.engines)
          assert.deepStrictEqual(none.search, { state: "ready" })
          assert.deepStrictEqual(none.index, { notes: 3, units: 12, pendingNotes: 1, pendingVectors: 0, complete: false })
        }
      }
      assert.strictEqual(search.asked.length, 2)
      const reads = h.lines.filter((line) => line.block === "MCP_SEARCH_READ")
      assert.deepStrictEqual(reads.slice(0, 2).map((line) => line.in_trash), [1, 1])
      const empty = reads.slice(2)
      assert.lengthOf(empty, 6)
      assert.isTrue(empty.every((line) => line.notes === 0 && line.vectors === "-" && line.reranker === "-" && line.in_trash >= 1))
      // A call with no ID in the trash says 0, and the module gets the filter as given.
      yield* h.answer({ query: "x", filters: { fileIds: [b2.id] } })
      assert.strictEqual(h.lines.filter((line) => line.block === "MCP_SEARCH_READ").at(-1)!.in_trash, 0)
      assert.deepStrictEqual(search.asked.at(-1)!.request.filters.fileIds, [b2.id])
      // Restored, the file matches again.
      yield* h.copy.run(Objects.restore({ id: a.id }))
      yield* h.answer({ query: "x", filters: { fileIds: [a.id] } })
      assert.deepStrictEqual(search.asked.at(-1)!.request.filters.fileIds, [a.id])
    })), 60_000)

  it.live("says a module that is not ready as an answer: its state, no notes, no error", () =>
    live(Effect.gen(function*() {
      const search = fake()
      const h = yield* harness(search)
      for (const state of [{ state: "starting" }, { state: "down", reason: "disabled" }, { state: "stopping" }] as const) {
        search.query = () => Effect.fail(new SearchUnavailable({ state }))
        const answer = yield* h.answer({ query: "x" })
        assert.deepStrictEqual(answer.search, state)
        assert.deepStrictEqual(answer.notes, [])
        assert.isUndefined(answer.engines)
        // What the server last knew of the index, and that it is not complete.
        assert.deepStrictEqual(answer.index, { notes: 3, units: 12, pendingNotes: 1, pendingVectors: 0, complete: false })
      }
      assert.deepStrictEqual(
        h.lines.map((line) => [line.block, line.state, line.reason, line.importance]),
        [
          ["MCP_SEARCH_UNAVAILABLE", "starting", undefined, 9],
          ["MCP_SEARCH_UNAVAILABLE", "down", "disabled", 9],
          ["MCP_SEARCH_UNAVAILABLE", "stopping", undefined, 9]
        ]
      )
    })), 60_000)

  it.live("refuses, naming the operation and never the error's text, when the module throws, fails or answers badly, and logs it once", () =>
    live(Effect.gen(function*() {
      const search = fake()
      const h = yield* harness(search)
      // A client that throws.
      search.query = () => {
        throw new RangeError("secret path /home/someone/index.sqlite3")
      }
      const thrown = yield* h.refused({ query: "x" })
      assert.include(thrown, "An error inside the server stopped the call. Operation ")
      assert.notInclude(thrown, "secret")
      assert.notInclude(thrown, "/home")
      assert.deepStrictEqual(h.lines.map((line) => [line.block, line.reason, line.error_class, line.importance]), [
        ["MCP_SEARCH_FAILED", "unexpected", "RangeError", 10]
      ])
      assert.include(thrown, h.lines[0]!.operation_id)
      assert.notInclude(JSON.stringify(h.lines), "secret")

      // A module that answers an error.
      search.query = () => Effect.fail(new SearchQueryFailed({ reason: "child_status_500", errorClass: "ChildStatus" }))
      const failed = yield* h.refused({ query: "x" })
      assert.include(failed, "The search module couldn't answer. Operation ")
      assert.deepInclude(h.lines[1]!, { block: "MCP_SEARCH_FAILED", reason: "child_status_500", error_class: "ChildStatus", importance: 10 })

      // A note that is not the shape of the contract is a defect, and told as one.
      search.query = () => Effect.succeed({
        engines: { words: "used", exact: "used", vectors: "used", reranker: "used" }, index: { notes: 1, units: 1, pendingVectors: 0 },
        notes: [{ contentId: idOf("a") }]
      })
      const shape = yield* h.refused({ query: "x" })
      assert.include(shape, "An error inside the server stopped the call. Operation ")
      assert.deepInclude(h.lines[2]!, { block: "MCP_SEARCH_FAILED", reason: "unexpected" })
      assert.lengthOf(h.lines, 3)
    })), 60_000)
})

describe("the query's trimming", () => {
  it("strips what the module's Python strip does, not what JavaScript's trim does", () => {
    assert.strictEqual(trimQuery("\u0085 \x1c words \u3000"), "words")
    assert.strictEqual(trimQuery("\ufeffwords"), "\ufeffwords")
    assert.strictEqual(trimQuery("\x1d\u0085"), "")
    const long = `a${" \t".repeat(500_000)}b${" ".repeat(500_000)}`
    const started = performance.now()
    assert.strictEqual(trimQuery(long), `a${" \t".repeat(500_000)}b`)
    assert.ok(performance.now() - started < 500, "a whitespace-heavy query is trimmed in linear time")
  })
})
