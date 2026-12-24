import { createHash } from "node:crypto"
// `POST /notes/search` against the MCP tool `search` (SPEC-066): both routers are built over one fake search module and
// one copy of the Lake, each case is sent to both, and the answers are compared. Also the route's refusals, the example of
// docs/mcp-schema.md decoded by the tool's own schemas, and the end of an MCP session by `DELETE /mcp`.
import { NodeServices } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { Files, Folders, Objects } from "@knowledge-os/lake/operations"
import { Clock, ConfigProvider, Effect, FileSystem, Layer, Schema, type Scope } from "effect"
import { HttpRouter, HttpServer } from "effect/http"
import { readFileSync } from "node:fs"
import { vi } from "vitest"
import { BlobStore } from "./BlobStore.ts"
import { McpRoutes } from "./Mcp.ts"
import { idleGraph } from "./GraphInboxFake.ts"
import { SearchAnswer, SearchParameters, SearchRefused } from "./McpSearch.ts"
import { parseArguments, run as runConsole, type Options } from "./SearchCommand.ts"
import { PipelineView } from "./PipelineView.ts"
import {
  type AnswerRequest, type ChildAnswer, type IndexProgress, Search, type SearchApi, SearchQueryFailed, type SearchRequest, SearchUnavailable,
  type SearchState
} from "./Search.ts"
import { maxBody, SearchRoutes } from "./SearchRoutes.ts"
import { freshHistory, serverCopy } from "./testing.ts"

const idOf = (letter: string) => `sha256:${letter.repeat(64)}`
const missing = "00000000-0000-0000-0000-000000000000"

type Line = Record<string, any>

interface Fake {
  state: SearchState
  progress: IndexProgress
  query: (operationId: string, request: SearchRequest) => Effect.Effect<ChildAnswer, SearchUnavailable | SearchQueryFailed>
  asked: Array<{ operationId: string; request: SearchRequest }>
  answer: (operationId: string, request: AnswerRequest) => Effect.Effect<any, SearchUnavailable | SearchQueryFailed>
  answerStatus: { state: string }
  answersAsked: Array<{ operationId: string; request: AnswerRequest }>
}

const passage = (over: Record<string, unknown> = {}) => ({
  unitId: "f1", family: "fragment", anchor: "mdfy-v3-0-f1", range: { offset: 120, bytes: 480 }, context: "A topic · A section",
  text: "the words of the passage", truncated: false, rank: 1, score: 1.5, relevance: 0.91, matched: ["words", "vector"], via: ["unit", "fact"], ...over
})
const hit = (over: Record<string, unknown> = {}) => ({
  contentId: idOf("a"), note: { contentId: idOf("b"), epoch: 2, bytes: 900 }, current: true, fileIds: ["file-1"], kind: "pdf",
  docType: null, topic: "A topic", score: 1.5, units: [passage()], ...over
})
// What the child gives of the graph and the meaning check where neither ran (SPEC-105, "Every new field is always there").
const emptyChecks = {
  removedMeaning: 0,
  meaningCheck: {
    state: "not_run", version: "c6", checkable: 0, supported: 0, overstated: 0, contradicted: 0, unsupported: 0, unchecked: 0,
    missingVerdict: null, recited: 0, citesDropped: 0
  },
  missingOutcome: "none", missingScope: false,
  graph: { state: "not_read", seeds: { named: 0, owner: false, passages: 0 }, objectsVisited: 0, facts: [] }
}
const engines = { words: "used", exact: "no_terms", vectors: "used", reranker: "used" } as const

const fake = (): Fake => {
  const self: Fake = {
    state: { state: "ready" },
    progress: { notes: 3, units: 12, pendingVectors: 0, pendingNotes: 1, complete: false },
    asked: [],
    answersAsked: [],
    answerStatus: { state: "configured" },
    answer: (operationId, request) => {
      self.answersAsked.push({ operationId, request })
      return Effect.succeed({
        operationId, searchOperationId: request.searchOperationId ?? operationId, searchReused: request.searchOperationId !== undefined,
        engines,
        index: { notes: 4, units: 20, pendingVectors: 0 },
        answer: {
          state: "answered", missing: null, removed: 0, passagesWithheld: 0, ...emptyChecks,
          statements: [{ id: "s1", text: "A statement.", cites: [1], facts: [], kinds: [], marks: [], overflow: false, check: "not_needed", links: null }],
          model: { provider: "p", model: "m", locality: "cloud" },
          passages: [{
            n: 1, cited: true, contentId: idOf("a"), note: { contentId: idOf("b"), epoch: 2 }, unitId: "f1", anchor: "mdfy-v3-0-f1",
            range: { offset: 120, bytes: 480 }, fileIds: ["file-1"], kind: "pdf", topic: "A topic", context: "A topic",
            text: "the words of the passage", truncated: false, sentBytes: 24, sentWhole: true,
            origin: "search", objects: [], author: null
          }]
        }
      })
    },
    query: (operationId, request) => {
      self.asked.push({ operationId, request })
      return Effect.succeed({ engines, index: { notes: 4, units: 20, pendingVectors: 0 }, notes: [hit()] })
    }
  }
  return self
}

const harness = Effect.fnUntraced(function*(search: Fake, env: Record<string, string> = {},
  note: PipelineView["Service"]["note"] = () => Effect.succeed({ found: false })) {
  const fs = yield* FileSystem.FileSystem
  const history = yield* freshHistory
  const copy = yield* serverCopy(history, yield* fs.makeTempDirectoryScoped(), yield* Effect.scope)
  const view = Layer.mock(PipelineView)({
    availability: Effect.succeed({ state: "ready" }),
    note
  })
  const api: SearchApi = {
    state: Effect.sync(() => search.state),
    progress: Effect.sync(() => search.progress),
    query: (operationId, request) => search.query(operationId, request),
    answer: (operationId, request) => search.answer(operationId, request),
    answerStatus: Effect.sync(() => search.answerStatus as any)
  }
  const directory = yield* fs.makeTempDirectoryScoped()
  const blobs = BlobStore.layer(directory).pipe(Layer.provide(NodeServices.layer))
  const { handler } = yield* Effect.acquireRelease(
    Effect.sync(() =>
      HttpRouter.toWebHandler(
        Layer.mergeAll(McpRoutes, SearchRoutes).pipe(Layer.provide([
          Layer.succeedContext(copy.context), blobs, view, Layer.succeed(Search, api), idleGraph, Layer.succeed(Clock.Clock, Clock.Clock.defaultValue()),
          ConfigProvider.layer(ConfigProvider.fromUnknown(env)), HttpServer.layerServices, NodeServices.layer
        ])),
        { disableLogger: true }
      )
    ),
    (web) => Effect.promise(() => web.dispose())
  )

  // The log of the two functions, in the order written.
  const lines: Array<Line> = []
  yield* Effect.acquireRelease(
    Effect.sync(() =>
      vi.spyOn(process.stderr, "write").mockImplementation((chunk: string | Uint8Array) => {
        for (const text of String(chunk).split("\n")) {
          if (text === "") continue
          try {
            const record = JSON.parse(text)
            if (record.preview_operation_id || record.function === "Citation" || record.function === "McpSearch" || record.function === "SearchRoutes" || record.function === "McpAnswer") lines.push(record)
          } catch {
            // Not one of ours.
          }
        }
        return true
      })
    ),
    (spy) => Effect.sync(() => spy.mockRestore())
  )

  const mcp = (message: object, session?: string, method = "POST", headers: Record<string, string> = {}) =>
    Effect.promise(() =>
      handler(
        new Request("http://127.0.0.1/mcp", {
          method,
          headers: {
            "host": "127.0.0.1:8100",
            "content-type": "application/json",
            "accept": "application/json, text/event-stream",
            "mcp-protocol-version": "2025-06-18",
            ...(session === undefined ? {} : { "mcp-session-id": session }),
            ...headers
          },
          ...(method === "POST" ? { body: JSON.stringify({ jsonrpc: "2.0", ...message }) } : {})
        })
      )
    )
  let nextId = 1
  const open = Effect.gen(function*() {
    const initialized = yield* mcp({
      id: nextId++, method: "initialize",
      params: { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "test-agent", version: "1" } }
    })
    const session = initialized.headers.get("mcp-session-id") ?? undefined
    yield* mcp({ method: "notifications/initialized" }, session)
    return session
  })
  const session = yield* open

  // The tool's answer to a call: the raw JSON-RPC result or error.
  const tool = (args: object) =>
    mcp({ id: nextId++, method: "tools/call", params: { name: "search", arguments: args } }, session).pipe(
      Effect.flatMap((response) => Effect.promise(() => response.json() as Promise<any>))
    )
  const answerTool = (args: object) =>
    mcp({ id: nextId++, method: "tools/call", params: { name: "answer", arguments: args } }, session).pipe(
      Effect.flatMap((response) => Effect.promise(() => response.json() as Promise<any>))
    )
  const route = (init: { path?: string; method?: string; body?: unknown; raw?: string | Uint8Array; headers?: Record<string, string>; contentType?: string | null } = {}) =>
    Effect.promise(async () => {
      const headers: Record<string, string> = { host: "127.0.0.1:8100", ...init.headers }
      if (init.contentType !== null) headers["content-type"] = init.contentType ?? "application/json"
      const response = await handler(
        new Request(`http://127.0.0.1${init.path ?? "/notes/search"}`, {
          method: init.method ?? "POST",
          headers,
          ...((init.method ?? "POST") === "POST" ? { body: init.raw ?? JSON.stringify(init.body) } : {})
        })
      )
      const json: any = await response.json().catch(() => undefined)
      return { status: response.status, json, headers: response.headers }
    })

  const folder = yield* copy.run(Folders.record({ name: "Library" }))
  let made = 0
  const file = (contentId: string) =>
    copy.run(Files.record({
      placement: { folderId: folder.id, path: `file-${++made}.md` },
      version: { contentId, size: 10, modifiedAt: "2026-11-30T09:00:00Z" }
    }))
  return { directory, lines, mcp, open, session, tool, answerTool, route, file, handler, copy }
})

const live = <A, E>(effect: Effect.Effect<A, E, FileSystem.FileSystem | Scope.Scope>) =>
  effect.pipe(Effect.scoped, Effect.provide(NodeServices.layer))

const without = (answer: any) => {
  const { operationId: _operationId, ...rest } = answer
  return rest
}
const withoutOperation = (message: string) => message.replace(/ Operation [0-9a-f-]{36}\.$/, "")

// ---- The example of docs/mcp-schema.md -----------------------------------------------------------------------------

const doc = readFileSync(new URL("../../../docs/mcp-schema.md", import.meta.url), "utf8")
const exampleOf = (name: string): any => {
  const match = new RegExp(`<!-- ${name} -->\\s*\`\`\`json\\n([\\s\\S]*?)\\n\`\`\`\\s*<!-- /${name} -->`).exec(doc)
  assert.isNotNull(match, `${name} is between its markers in docs/mcp-schema.md`)
  return JSON.parse(match![1]!)
}
const strict = { onExcessProperty: "error", errors: "all" } as const

describe("the contract's example", () => {
  it("is decoded by the tool's own input and answer schemas, strictly", () => {
    const request = exampleOf("search-example-request")
    const answer = exampleOf("search-example-answer")
    assert.doesNotThrow(() => Schema.decodeUnknownSync(SearchParameters)(request, strict))
    assert.doesNotThrow(() => Schema.decodeUnknownSync(SearchAnswer)(answer, strict))
  })

  it("fails when a field is added to either block or a required one is removed", () => {
    const request = exampleOf("search-example-request")
    const answer = exampleOf("search-example-answer")
    assert.throws(() => Schema.decodeUnknownSync(SearchParameters)({ ...request, extra: 1 }, strict))
    assert.throws(() => Schema.decodeUnknownSync(SearchParameters)({ ...request, filters: { ...request.filters, extra: [] } }, strict))
    assert.throws(() => Schema.decodeUnknownSync(SearchAnswer)({ ...answer, extra: 1 }, strict))
    const unit = structuredClone(answer)
    unit.notes[0].units[0].extra = true
    assert.throws(() => Schema.decodeUnknownSync(SearchAnswer)(unit, strict))
    const { index: _index, ...lacking } = answer
    assert.throws(() => Schema.decodeUnknownSync(SearchAnswer)(lacking, strict))
    const noRank = structuredClone(answer)
    delete noRank.notes[0].units[0].rank
    assert.throws(() => Schema.decodeUnknownSync(SearchAnswer)(noRank, strict))
  })
})

// ---- The route answers what the tool answers -----------------------------------------------------------------------

describe("the route and the tool", () => {
  it.live("answer the same for an answer with filters and two notes, relevance absent on some passages", () =>
    live(Effect.gen(function*() {
      const search = fake()
      const unscored = passage({ unitId: "f2", rank: 3 })
      delete (unscored as Record<string, unknown>).relevance
      search.query = (operationId, request) => {
        search.asked.push({ operationId, request })
        return Effect.succeed({
          engines, index: { notes: 4, units: 20, pendingVectors: 0 },
          notes: [hit({ units: [passage(), unscored] }), hit({ contentId: idOf("c"), fileIds: [], current: false, units: [passage({ rank: 2 })] })]
        })
      }
      const h = yield* harness(search)
      const request = { query: "  delivery  ", filters: { kinds: ["pdf", "docx"], tags: ["a"] }, versions: "all", limit: 2 }
      const viaTool = (yield* h.tool(request)).result
      const viaRoute = yield* h.route({ body: request })
      assert.isFalse(viaTool.isError)
      assert.strictEqual(viaRoute.status, 200)
      assert.deepStrictEqual(without(viaRoute.json), without(viaTool.structuredContent))
      assert.strictEqual(viaRoute.headers.get("x-operation-id"), viaRoute.json.operationId)
      assert.strictEqual(viaRoute.headers.get("cache-control"), "no-store")
      assert.lengthOf(search.asked, 2)
      assert.deepStrictEqual(search.asked[1]!.request, search.asked[0]!.request)
      // Defaults included.
      assert.deepStrictEqual(search.asked[0]!.request, {
        query: "delivery", limit: 2, unitsPerNote: 3, versions: "all", filters: { kinds: ["pdf", "docx"], tags: ["a"] }
      })
      assert.deepStrictEqual(h.lines.map((line) => [line.function, line.block, line.channel]), [
        ["McpSearch", "MCP_SEARCH_READ", "mcp"], ["McpSearch", "MCP_SEARCH_READ", "http"]
      ])
      assert.strictEqual(h.lines[1]!.operation_id, viaRoute.json.operationId)
    })), 60_000)

  it.live("answer the same, with defaults, for a plain query", () =>
    live(Effect.gen(function*() {
      const search = fake()
      const h = yield* harness(search)
      const viaTool = (yield* h.tool({ query: "x" })).result
      const viaRoute = yield* h.route({ body: { query: "x" } })
      assert.deepStrictEqual(without(viaRoute.json), without(viaTool.structuredContent))
      assert.deepStrictEqual(search.asked[0]!.request, search.asked[1]!.request)
      assert.deepStrictEqual(search.asked[0]!.request, { query: "x", limit: 8, unitsPerNote: 3, versions: "current", filters: {} })
    })), 60_000)

  it.live("answer the same when the module is starting, stopping or down", () =>
    live(Effect.gen(function*() {
      const search = fake()
      const h = yield* harness(search)
      for (const state of [{ state: "starting" }, { state: "down", reason: "disabled" }, { state: "stopping" }] as const) {
        search.query = () => Effect.fail(new SearchUnavailable({ state }))
        const viaTool = (yield* h.tool({ query: "x" })).result
        const viaRoute = yield* h.route({ body: { query: "x" } })
        assert.strictEqual(viaRoute.status, 200)
        assert.deepStrictEqual(without(viaRoute.json), without(viaTool.structuredContent))
        assert.deepStrictEqual(viaRoute.json.search, state)
        assert.deepStrictEqual(viaRoute.json.notes, [])
      }
      assert.deepStrictEqual([...new Set(h.lines.map((line) => line.block))], ["MCP_SEARCH_UNAVAILABLE"])
      assert.deepStrictEqual(h.lines.map((line) => line.channel), ["mcp", "http", "mcp", "http", "mcp", "http"])
    })), 60_000)

  it.live("refuse an unknown file ID with the same message and a 400", () =>
    live(Effect.gen(function*() {
      const search = fake()
      const h = yield* harness(search)
      const request = { query: "x", filters: { fileIds: [missing] } }
      const viaTool = (yield* h.tool(request)).result
      const viaRoute = yield* h.route({ body: request })
      assert.isTrue(viaTool.isError)
      assert.strictEqual(viaRoute.status, 400)
      assert.strictEqual(withoutOperation(viaRoute.json.message), withoutOperation(viaTool.content[0].text))
      assert.include(viaRoute.json.message, "filters.fileIds[0]")
      assert.strictEqual(viaRoute.headers.get("x-operation-id"), viaRoute.json.operationId)
      assert.include(viaRoute.json.message, viaRoute.json.operationId)
      assert.lengthOf(search.asked, 0)
      assert.deepStrictEqual(h.lines.map((line) => [line.block, line.channel]), [["MCP_SEARCH_REFUSED", "mcp"], ["MCP_SEARCH_REFUSED", "http"]])
    })), 60_000)

  it.live("fail the same when the module fails or throws, the route with a 502", () =>
    live(Effect.gen(function*() {
      const search = fake()
      const h = yield* harness(search)
      search.query = () => Effect.fail(new SearchQueryFailed({ reason: "child_status_500", errorClass: "ChildStatus" }))
      const viaTool = (yield* h.tool({ query: "x" })).result
      const viaRoute = yield* h.route({ body: { query: "x" } })
      assert.isTrue(viaTool.isError)
      assert.strictEqual(viaRoute.status, 502)
      assert.strictEqual(withoutOperation(viaRoute.json.message), withoutOperation(viaTool.content[0].text))
      assert.strictEqual(viaRoute.headers.get("x-operation-id"), viaRoute.json.operationId)
      search.query = () => {
        throw new RangeError("secret path")
      }
      const thrownTool = (yield* h.tool({ query: "x" })).result
      const thrownRoute = yield* h.route({ body: { query: "x" } })
      assert.strictEqual(thrownRoute.status, 502)
      assert.strictEqual(withoutOperation(thrownRoute.json.message), withoutOperation(thrownTool.content[0].text))
      assert.notInclude(JSON.stringify(thrownRoute.json), "secret")
      assert.deepStrictEqual(h.lines.map((line) => [line.block, line.channel]), [
        ["MCP_SEARCH_FAILED", "mcp"], ["MCP_SEARCH_FAILED", "http"], ["MCP_SEARCH_FAILED", "mcp"], ["MCP_SEARCH_FAILED", "http"]
      ])
    })), 60_000)

  it.live("refuse a body the input schema refuses: the tool with -32602, the route with a 400, neither asking the module", () =>
    live(Effect.gen(function*() {
      const search = fake()
      const h = yield* harness(search)
      const cases: Array<[object, string | undefined]> = [
        [{ query: "x", limit: 51 }, "limit"],
        [{ query: "x", unexpected: true }, "unknown"],
        [{ query: "x", filters: { unknownFilter: ["a"] } }, "unknown"],
        [{ query: "x", filters: { kinds: [] } }, "filters.kinds"],
        [{ query: "   " }, "query"],
        [{}, "query"]
      ]
      for (const [body, field] of cases) {
        const viaTool = yield* h.tool(body)
        assert.strictEqual(viaTool.error.code, -32602)
        const viaRoute = yield* h.route({ body })
        assert.strictEqual(viaRoute.status, 400, JSON.stringify(body))
        assert.strictEqual(viaRoute.headers.get("x-operation-id"), viaRoute.json.operationId)
        assert.strictEqual(viaRoute.headers.get("cache-control"), "no-store")
        assert.include(viaRoute.json.message, field === "unknown" ? "is not a field" : field!)
      }
      assert.lengthOf(search.asked, 0)
      assert.deepStrictEqual([...new Set(h.lines.map((line) => line.block))], ["SEARCH_REQUEST_REFUSED"])
      assert.lengthOf(h.lines, cases.length)
      assert.isTrue(h.lines.every((line) => line.function === "SearchRoutes" && line.reason === "invalid_request" && line.importance === 9))
      assert.deepStrictEqual(h.lines.map((line) => line.field), cases.map(([, field]) => field))
      // A key the caller made up never reaches the log, nor a known field's text with it.
      yield* h.route({ body: { query: "x", "words of a private question": 1 } })
      yield* h.route({ body: { query: "x", filters: { "more private words": [] } } })
      assert.notInclude(JSON.stringify(h.lines), "private")
    })), 60_000)
})

// ---- What the route refuses and nothing more -------------------------------------------------------------------------

describe("the route's refusals", () => {
  it.live("answers 415 to a body that is not declared JSON, without asking the module", () =>
    live(Effect.gen(function*() {
      const search = fake()
      const h = yield* harness(search)
      for (const contentType of ["text/plain", "text/plain;charset=UTF-8", "application/x-www-form-urlencoded", "application/jsonx", null]) {
        const answer = yield* h.route({ body: { query: "x" }, contentType })
        assert.strictEqual(answer.status, 415, String(contentType))
        assert.strictEqual(answer.headers.get("cache-control"), "no-store")
        assert.strictEqual(answer.headers.get("x-operation-id"), answer.json.operationId)
        assert.isString(answer.json.message)
      }
      assert.lengthOf(search.asked, 0)
      assert.isTrue(h.lines.every((line) => line.block === "SEARCH_REQUEST_REFUSED" && line.reason === "wrong_content_type"))
      assert.lengthOf(h.lines, 5)
      // Parameters are fine.
      assert.strictEqual((yield* h.route({ body: { query: "x" }, contentType: "Application/JSON; charset=utf-8" })).status, 200)
    })), 60_000)

  it.live("answers 400 to a body that is not JSON or is over 1 MiB, naming no field and never the query", () =>
    live(Effect.gen(function*() {
      const search = fake()
      const h = yield* harness(search)
      const notJson = yield* h.route({ raw: "{ \"query\": \"a secret phrase" })
      assert.strictEqual(notJson.status, 400)
      assert.notInclude(JSON.stringify(notJson.json), "secret")
      const empty = yield* h.route({ raw: "" })
      assert.strictEqual(empty.status, 400)
      const big = yield* h.route({ raw: JSON.stringify({ query: "x", filters: { tags: ["y".repeat(maxBody)] } }) })
      assert.strictEqual(big.status, 400)
      assert.strictEqual(big.headers.get("x-operation-id"), big.json.operationId)
      const longQuery = yield* h.route({ body: { query: "private words ".repeat(100) } })
      assert.strictEqual(longQuery.status, 400)
      assert.notInclude(JSON.stringify(longQuery.json), "private")
      assert.lengthOf(search.asked, 0)
      assert.deepStrictEqual(h.lines.map((line) => line.reason), ["malformed_json", "malformed_json", "body_too_large", "invalid_request"])
      assert.isAbove(h.lines[2]!.bytes, maxBody)
      assert.notInclude(JSON.stringify(h.lines), "private")
    })), 60_000)

  it.live("keeps out a foreign Host and a foreign Origin, lets the web app's own origin and ALLOWED_HOST in; /mcp still refuses any Origin", () =>
    live(Effect.gen(function*() {
      const search = fake()
      const h = yield* harness(search, { ALLOWED_HOST: "knowledge.example.com" })
      const body = { query: "x" }
      assert.strictEqual((yield* h.route({ body, headers: { host: "evil.example.org" } })).status, 403)
      assert.strictEqual((yield* h.route({ body, headers: { origin: "http://evil.example.org" } })).status, 403)
      assert.strictEqual((yield* h.route({ body, headers: { host: "localhost:5173", origin: "http://localhost:5173" } })).status, 200)
      assert.strictEqual((yield* h.route({ body, headers: { host: "knowledge.example.com", origin: "https://knowledge.example.com" } })).status, 200)
      assert.lengthOf(search.asked, 2)
      const refused = yield* h.mcp({ id: 99, method: "tools/list", params: {} }, h.session, "POST", { origin: "http://localhost:5173" })
      assert.isAtLeast(refused.status, 400)
    })), 60_000)
})

// ---- The end of a session --------------------------------------------------------------------------------------------

describe("DELETE /mcp", () => {
  it.live("ends a session with 204, and a later call with its ID is 404", () =>
    live(Effect.gen(function*() {
      const h = yield* harness(fake())
      const session = yield* h.open
      assert.isString(session)
      const ended = yield* h.mcp({}, session, "DELETE")
      assert.strictEqual(ended.status, 204)
      const later = yield* h.mcp({ id: 50, method: "tools/call", params: { name: "search", arguments: { query: "x" } } }, session)
      assert.strictEqual(later.status, 404)
      // The other session is untouched.
      assert.isUndefined((yield* h.tool({ query: "x" })).error)
    })), 60_000)
})

// ---- The console speaks to the real MCP router ---------------------------------------------------------------------------

describe("the console on the real router", () => {
  it.live("opens a session, asks, reads the file's name, ends the session, and the session is gone", () =>
    live(Effect.gen(function*() {
      const search = fake()
      const h = yield* harness(search)
      const file = yield* h.file(idOf("a"))
      search.query = (operationId, request) => {
        search.asked.push({ operationId, request })
        return Effect.succeed({ engines, index: { notes: 4, units: 20, pendingVectors: 0 }, notes: [hit({ fileIds: [file.id] })] })
      }
      const requests: Array<string> = []
      let ended: string | null = null
      const fetchFn = ((input: string | URL | Request, init?: RequestInit) => {
        const headers = new Headers(init?.headers)
        headers.set("host", "127.0.0.1:8100")
        const method = init?.method ?? "GET"
        if (method === "DELETE") ended = headers.get("mcp-session-id")
        requests.push(method === "DELETE" ? "DELETE" : `POST ${JSON.parse(String(init?.body)).method}`)
        return h.handler(new Request(String(input), { ...init, headers }))
      }) as typeof fetch
      const parsed = parseArguments(["--kind", "pdf", "delivery"], undefined)
      assert.isTrue(parsed.ok)
      let out = ""
      let err = ""
      const exit = yield* Effect.promise(() => runConsole((parsed as { options: Options }).options, {
        fetch: fetchFn, out: (text) => void (out += text), err: (text) => void (err += text)
      }))
      assert.strictEqual(exit, 0, err)
      assert.include(out, "1. file-1.md — A topic  [pdf]")
      assert.include(out, "read_note contentId=sha256:" + "a".repeat(64) + " offset=120 maxBytes=1024")
      assert.deepStrictEqual(requests, [
        "POST initialize", "POST notifications/initialized", "POST tools/call", "POST tools/call", "DELETE"
      ])
      assert.deepStrictEqual(search.asked[0]!.request.filters, { kinds: ["pdf"] })
      // The session it opened is ended: a call that reuses its ID is 404.
      const later = yield* h.mcp({ id: 77, method: "tools/call", params: { name: "search", arguments: { query: "x" } } }, ended ?? undefined)
      assert.strictEqual(later.status, 404)
      assert.isTrue(h.lines.some((line) => line.block === "MCP_SEARCH_READ" && line.channel === "mcp"))
    })), 60_000)
})

describe("the tool's contract does not move", () => {
  it("the tool's failure schema has the fields it had at the base commit: a tag and a message", () => {
    assert.deepStrictEqual(Object.keys(SearchRefused.fields), ["_tag", "message"])
    assert.deepStrictEqual(Schema.encodeSync(SearchRefused)(new SearchRefused({ message: "m" })), { _tag: "SearchRefused", message: "m" })
  })

  it.live("a refusal's text is the message alone, with no other field", () =>
    live(Effect.gen(function*() {
      const h = yield* harness(fake())
      const result = (yield* h.tool({ query: "x", filters: { fileIds: [missing] } })).result
      assert.isTrue(result.isError)
      assert.isUndefined(result.structuredContent)
      assert.lengthOf(result.content, 1)
      assert.match(
        result.content[0].text,
        /^No object has the ID 00000000-0000-0000-0000-000000000000\. It is filters\.fileIds\[0\]\. Nothing was answered\. Operation [0-9a-f-]{36}\.$/
      )
    })), 60_000)
})

// ---- The answer (SPEC-091) ---------------------------------------------------------------------------------------------

describe("the answer: the tool and POST /notes/answer", () => {
  it.live("ties a cancelled upload to a tab attempt before any body or reference can be read", () =>
    live(Effect.gen(function*() {
      const h = yield* harness(fake())
      const controller = new AbortController()
      const attempt = "abcdef01-2222-4333-8444-555555555555"
      const body = new ReadableStream<Uint8Array>({
        pull() { controller.abort() }
      }, { highWaterMark: 0 })
      const options = {
        method: "POST", signal: controller.signal, duplex: "half" as const, body,
        headers: { host: "127.0.0.1:8100", "content-type": "application/json", "x-citation-attempt": attempt }
      }
      yield* Effect.promise(() => h.handler(new Request("http://127.0.0.1/notes/citation", options)))
      assert.deepStrictEqual(h.lines.map(line => line.block), ["CITATION_REQUESTED", "CITATION_CANCELLED"])
      assert.deepInclude(h.lines[1], { client_attempt_id: attempt, operation_id: h.lines[0]!.operation_id,
        reason: "cancelled", channel: "http" })
      assert.notProperty(h.lines[1], "answer_operation_id")
    })), 10_000)

  it.live("traces pre-decode refusals without disclosing the request or consulting its reference", () =>
    live(Effect.gen(function*() {
      const h = yield* harness(fake())
      const path = "/notes/citation"
      const input = "private-marker"
      for (const [request, reason] of [
        [{ path, raw: input, contentType: "text/plain" }, "wrong_content_type"],
        [{ path, raw: input }, "malformed_json"],
        [{ path, body: { reference: input } }, "invalid_request"]
      ] as const) {
        const result = yield* h.route(request)
        const id = result.headers.get("x-operation-id")
        assert.equal(result.json.operationId, id)
        const events = h.lines.filter(row => row.operation_id === id)
        assert.deepEqual(events.map(row => row.block), ["CITATION_REQUESTED", "CITATION_REJECTED"])
        assert.deepInclude(events[1], { channel: "http", reason })
      }
      assert.notInclude(JSON.stringify(h.lines), input)
    })), 60_000)

  it.live("offers uncited inspection on both surfaces only for a current in-scope passage after rejection", () =>
    live(Effect.gen(function*() {
      const search = fake()
      const markdown = "Смена"
      const bytes = Buffer.byteLength(markdown)
      const sha256 = createHash("sha256").update(markdown).digest("hex")
      const contentId = "sha256:" + sha256
      let epoch = 1
      const h = yield* harness(search, {}, () =>
        Effect.succeed({ found: true, epoch, final: true, markdown, sha256, describe: { state: "done" } }))
      const fs = yield* FileSystem.FileSystem
      const path = h.directory + "/" + sha256
      yield* fs.writeFileString(path, markdown)
      const file = yield* h.file(contentId)
      const duplicate = yield* h.file(contentId)
      const original = search.answer
      search.answer = (id, query) => original(id, query).pipe(Effect.map((out: any) => ({
        ...out, answer: {
          ...out.answer, state: "rejected", reason: "all_statements_removed", statements: [], removed: 1,
          passages: [{ ...out.answer.passages[0], kind: "text", contentId, cited: false, sentText: markdown, fileIds: [duplicate.id, file.id],
            note: { contentId, epoch }, text: markdown, sentBytes: bytes, range: { offset: 0, bytes } }]
        }
      })))
      const question = { query: "Что?", filters: { fileIds: [file.id] } }
      const http = (yield* h.route({ path: "/notes/answer", body: question })).json
      const rpc = (yield* h.answerTool(question)).result.structuredContent
      for (const reply of [http, rpc]) {
        assert.equal(reply.answer.state, "rejected")
        assert.equal(reply.answer.statements.length, 0)
        const passage = reply.answer.passages[0]
        assert.equal(passage.cited, false)
        assert.deepStrictEqual(passage.fileIds, [file.id])
        assert.notProperty(passage, "sentText")
        assert.match(passage.sourceReference, /^[a-f0-9]{64}$/)
      }
      const web = http.answer.passages[0].sourceReference
      const agent = rpc.answer.passages[0].sourceReference
      assert.notEqual(web, agent)
      const inspect = (body: object) => h.route({ path: "/notes/citation", body })
      const call = (args: object) => h.mcp({ id: 132, method: "tools/call",
        params: { name: "read_citation", arguments: args } }, h.session)
        .pipe(Effect.flatMap(r => Effect.promise(() => r.json() as Promise<any>)))
      const opened = yield* inspect({ reference: web })
      assert.strictEqual(opened.status, 200)
      assert.strictEqual(opened.headers.get("x-operation-id"), opened.json.operationId)
      assert.deepInclude(opened.json, { fileId: file.id, answerOperationId: http.operationId,
        preview: { kind: "text", text: markdown } })
      assert.equal(opened.json.purpose, "passage")
      assert.notProperty(opened.json, "statement")
      const result = (yield* call({ reference: agent })).result
      assert.deepInclude(JSON.parse(result.content[0].text), { fileId: file.id, answerOperationId: rpc.operationId,
        preview: { kind: "text", text: markdown } })
      for (const [channel, answerId, readId] of [["http", http.operationId, opened.json.operationId],
        ["mcp", rpc.operationId, JSON.parse(result.content[0].text).operationId]]) {
        const issued = h.lines.find(line => line.block === "CITATION_ISSUED" && line.operation_id === answerId)!
        assert.match(issued.citation_id, /^[a-f0-9-]{36}$/)
        assert.match(issued.version_sha256, /^[a-f0-9]{64}$/)
        const read = h.lines.filter(line => line.operation_id === readId)
        assert.deepStrictEqual(read.map(line => line.block),
          ["CITATION_REQUESTED", "CITATION_DECODED", "CITATION_VALIDATED", "CITATION_RETURNED"])
        assert.notProperty(read[0], "client_attempt_id")
        for (const line of read.slice(1)) {
          assert.deepInclude(line, { channel, citation_id: issued.citation_id, answer_operation_id: answerId,
            file_sha256: createHash("sha256").update(file.id).digest("hex"), version_sha256: issued.version_sha256,
            purpose: "passage", passage: 1, digest: sha256, note_sha256: sha256, epoch, mode: "exact" })
          assert.notProperty(line, "statement")
        }
        assert.deepInclude(read[3], { fallback: false, fragment_sha256: sha256, fragment_bytes: bytes, original_offset: 0 })
        const original = h.lines.filter(line => line.preview_operation_id === readId && line.block.startsWith("ORIGINAL_"))
        assert.deepStrictEqual(original.map(line => line.block), ["ORIGINAL_STARTED", "ORIGINAL_FINISHED"])
        // A preview opens the original once, hashes it once and asks `unchanged` once after rendering (SPEC-328, B1).
        for (const block of ["BLOB_OPENED", "BLOB_VERIFIED", "BLOB_CLOSED", "BLOB_UNCHANGED"]) {
          const opens = h.lines.filter(line => line.preview_operation_id === readId && line.block === block)
          assert.lengthOf(opens, 1, block)
          assert.notProperty(opens[0], "open_ordinal")
        }
        assert.strictEqual(original[0]!.operation_id, original[1]!.operation_id)
        for (const line of original) assert.deepInclude(line, { channel, citation_id: issued.citation_id, answer_operation_id: answerId })
      }
      const attempt = "11111111-2222-4333-8444-555555555555"
      for (const value of [attempt, "private-header", web, attempt + ", " + attempt]) {
        const res = yield* h.route({ path: "/notes/citation", body: { reference: web }, headers: { "x-citation-attempt": value } })
        assert.equal(res.status, 200)
        assert.notEqual(res.json.operationId, value)
        const requested = h.lines.find(line => line.operation_id === res.json.operationId && line.block === "CITATION_REQUESTED")!
        assert.strictEqual(requested.client_attempt_id, value === attempt ? value : undefined)
      }
      assert.notInclude(JSON.stringify(h.lines), "private-header")
      for (const body of [{ reference: agent }, { reference: web, choice: 1 }, { reference: web, extra: true }]) {
        const denied = yield* inspect(body)
        assert.strictEqual(denied.status, 400)
        assert.match(denied.json.operationId, /^[0-9a-f-]{36}$/)
        assert.notInclude(JSON.stringify(denied.json), markdown)
      }
      assert.isTrue((yield* call({ reference: web })).result.isError)
      assert.include((yield* call({ reference: agent, extra: true })).error.message, "Operation")
      const refusals = h.lines.filter(line => line.block === "CITATION_REJECTED")
      assert.lengthOf(refusals, 5)
      for (const line of refusals) {
        if (line.reason === "invalid_choice") assert.strictEqual(line.answer_operation_id, http.operationId)
        else for (const key of ["answer_operation_id", "citation_id", "file_id", "file_sha256", "version_sha256", "purpose", "passage"]) {
          assert.notProperty(line, key)
        }
      }
      epoch++
      assert.strictEqual((yield* inspect({ reference: web })).status, 400)
      epoch--
      yield* fs.writeFileString(path, "Схема")
      assert.isTrue((yield* call({ reference: agent })).result.isError)
      yield* fs.writeFileString(path, markdown)
      yield* h.copy.run(Objects.trash({ id: file.id }))
      assert.strictEqual((yield* inspect({ reference: web })).status, 400)
      assert.isTrue((yield* call({ reference: agent })).result.isError)
      yield* h.copy.run(Objects.restore({ id: file.id }))
      const replace = (id: string, cid: string) => h.copy.run(Files.newVersion({
        id, version: { contentId: cid, size: bytes, modifiedAt: "2026-11-30T09:00:00Z" }
      }))
      yield* replace(duplicate.id, idOf("f"))
      yield* replace(file.id, contentId)
      assert.strictEqual((yield* inspect({ reference: web })).status, 200)
      assert.notOk((yield* call({ reference: agent })).result.isError)
      for (const cid of [idOf("b"), contentId]) {
        yield* replace(file.id, cid)
        assert.strictEqual((yield* inspect({ reference: web })).status, 400)
        assert.isTrue((yield* call({ reference: agent })).result.isError)
      }
      for (const part of [web, agent, markdown]) assert.notInclude(JSON.stringify(h.lines), part)
      assert.strictEqual(search.answersAsked.length, 2)
    })), 60_000)

  it.live("keeps separate HTTP and MCP references for the selected copy and refuses stale or corrupt originals", () =>
    live(Effect.gen(function*() {
      const search = fake()
      const markdown = "Смена"
      const bytes = Buffer.byteLength(markdown)
      const sha256 = createHash("sha256").update(markdown).digest("hex")
      const contentId = "sha256:" + sha256
      let epoch = 1
      const h = yield* harness(search, {}, () =>
        Effect.succeed({ found: true, epoch, final: true, markdown, sha256, describe: { state: "done" } }))
      const fs = yield* FileSystem.FileSystem
      const path = h.directory + "/" + sha256
      yield* fs.writeFileString(path, markdown)
      const file = yield* h.file(contentId)
      const duplicate = yield* h.file(contentId)
      const original = search.answer
      search.answer = (id, query) => original(id, query).pipe(Effect.map((out: any) => ({
        ...out, answer: {
          ...out.answer, statements: [{ ...out.answer.statements[0], text: markdown }],
          passages: [{ ...out.answer.passages[0], kind: "text", contentId, fileIds: [file.id, duplicate.id],
            note: { contentId, epoch }, text: markdown, sentBytes: bytes, range: { offset: 0, bytes } }]
        }
      })))
      const question = { query: "Что?" }
      const http = (yield* h.route({ path: "/notes/answer", body: question })).json
      const rpc = (yield* h.answerTool(question)).result.structuredContent
      const web = http.answer.statements[0].destinations[0].reference
      const agent = rpc.answer.statements[0].destinations[0].reference
      assert.notEqual(web, agent)
      const inspect = (body: object) => h.route({ path: "/notes/citation", body })
      const call = (args: object) => h.mcp({ id: 132, method: "tools/call",
        params: { name: "read_citation", arguments: args } }, h.session)
        .pipe(Effect.flatMap(r => Effect.promise(() => r.json() as Promise<any>)))
      const opened = yield* inspect({ reference: web })
      assert.strictEqual(opened.status, 200)
      assert.strictEqual(opened.headers.get("x-operation-id"), opened.json.operationId)
      assert.deepInclude(opened.json, { fileId: file.id, answerOperationId: http.operationId,
        preview: { kind: "text", text: markdown } })
      const result = (yield* call({ reference: agent })).result
      assert.deepInclude(JSON.parse(result.content[0].text), { fileId: file.id, answerOperationId: rpc.operationId,
        preview: { kind: "text", text: markdown } })
      for (const body of [{ reference: agent }, { reference: web, choice: 1 }, { reference: web, extra: true }]) {
        const denied = yield* inspect(body)
        assert.strictEqual(denied.status, 400)
        assert.match(denied.json.operationId, /^[0-9a-f-]{36}$/)
        assert.notInclude(JSON.stringify(denied.json), markdown)
      }
      assert.isTrue((yield* call({ reference: web })).result.isError)
      assert.include((yield* call({ reference: agent, extra: true })).error.message, "Operation")
      epoch++
      assert.strictEqual((yield* inspect({ reference: web })).status, 400)
      epoch--
      yield* fs.writeFileString(path, "Схема")
      assert.isTrue((yield* call({ reference: agent })).result.isError)
      yield* fs.writeFileString(path, markdown)
      yield* h.copy.run(Objects.trash({ id: file.id }))
      assert.strictEqual((yield* inspect({ reference: web })).status, 400)
      assert.isTrue((yield* call({ reference: agent })).result.isError)
      yield* h.copy.run(Objects.restore({ id: file.id }))
      const replace = (id: string, cid: string) => h.copy.run(Files.newVersion({
        id, version: { contentId: cid, size: bytes, modifiedAt: "2026-11-30T09:00:00Z" }
      }))
      yield* replace(duplicate.id, idOf("f"))
      yield* replace(file.id, contentId)
      assert.strictEqual((yield* inspect({ reference: web })).status, 200)
      assert.notOk((yield* call({ reference: agent })).result.isError)
      for (const cid of [idOf("b"), contentId]) {
        yield* replace(file.id, cid)
        assert.strictEqual((yield* inspect({ reference: web })).status, 400)
        assert.isTrue((yield* call({ reference: agent })).result.isError)
      }
      for (const part of [web, agent, markdown]) assert.notInclude(JSON.stringify(h.lines), part)
      assert.strictEqual(search.answersAsked.length, 2)
    })), 60_000)

  it.live("give the same answer by both doors, one log event each, and leave search untouched", () =>
    live(Effect.gen(function*() {
      const search = fake()
      const h = yield* harness(search)
      const viaTool = (yield* h.answerTool({ query: "what is it?" })).result
      const viaRoute = yield* h.route({ path: "/notes/answer", body: { query: "what is it?" } })
      assert.notOk(viaTool.isError)
      assert.strictEqual(viaRoute.status, 200)
      assert.strictEqual(viaRoute.headers.get("cache-control"), "no-store")
      assert.strictEqual(viaRoute.headers.get("x-operation-id"), viaRoute.json.operationId)
      const bare = (a: any) => { const { searchOperationId: _s, ...r } = without(a); return r }
      assert.deepStrictEqual(bare(viaRoute.json), bare(viaTool.structuredContent))
      assert.strictEqual(viaRoute.json.answer.state, "answered")
      // The model's share of each passage, and the sentence of what is missing, reach both doors as the module gave them.
      for (const body of [viaRoute.json.answer, viaTool.structuredContent.answer]) {
        assert.deepInclude(body.passages[0], { sentBytes: 24, sentWhole: true })
        assert.isNull(body.missing)
      }
      assert.lengthOf(search.asked, 0)
      assert.lengthOf(search.answersAsked, 2)
      const read = h.lines.filter((line) => line.function === "McpAnswer" && line.block === "MCP_ANSWER_READ")
      assert.deepStrictEqual(read.map((line) => line.channel), ["mcp", "http"])
      assert.notInclude(JSON.stringify(h.lines), "what is it")
      assert.notInclude(JSON.stringify(h.lines), "A statement")
    })), 60_000)

  it.live("carry a cut passage's size and the module's missing sentence through both doors unchanged", () =>
    live(Effect.gen(function*() {
      const search = fake()
      const h = yield* harness(search)
      const original = search.answer
      search.answer = (operationId, request) => original(operationId, request).pipe(Effect.map((out: any) => ({
        ...out,
        answer: {
          ...out.answer, missing: "The passages do not name the contractor.",
          passages: [{ ...out.answer.passages[0], truncated: true, sentBytes: 1289, sentWhole: false }]
        }
      })))
      const viaTool = (yield* h.answerTool({ query: "what is it?" })).result
      const viaRoute = yield* h.route({ path: "/notes/answer", body: { query: "what is it?" } })
      for (const body of [viaRoute.json.answer, viaTool.structuredContent.answer]) {
        assert.strictEqual(body.missing, "The passages do not name the contractor.")
        assert.deepInclude(body.passages[0], { truncated: true, sentBytes: 1289, sentWhole: false })
      }
    })), 60_000)

  it.live("pass the search operation of the page to the module", () =>
    live(Effect.gen(function*() {
      const search = fake()
      const h = yield* harness(search)
      const id = "11111111-2222-3333-4444-555555555555"
      const answer = yield* h.route({ path: "/notes/answer", body: { query: "x?", searchOperationId: id } })
      assert.strictEqual(answer.status, 200)
      assert.strictEqual(search.answersAsked[0]!.request.searchOperationId, id)
      assert.isTrue(answer.json.searchReused)
      const bad = yield* h.route({ path: "/notes/answer", body: { query: "x?", searchOperationId: "not an id" } })
      assert.strictEqual(bad.status, 400)
    })), 60_000)

  it.live("make an answer this instance cannot give a tool error that starts with its code, and a 200 state on the route", () =>
    live(Effect.gen(function*() {
      const search = fake()
      const h = yield* harness(search)
      search.answer = (operationId) => Effect.succeed({
        operationId, searchOperationId: operationId, searchReused: false,
        answer: { state: "not_configured", reason: "answer_not_configured", statements: [], missing: null, removed: 0, ...emptyChecks, passages: [], passagesWithheld: 0, model: null }
      })
      const viaTool = (yield* h.answerTool({ query: "x?" })).result
      assert.isTrue(viaTool.isError)
      assert.match(viaTool.content[0].text, /^answer_not_configured\./)
      const viaRoute = yield* h.route({ path: "/notes/answer", body: { query: "x?" } })
      assert.strictEqual(viaRoute.status, 200)
      assert.strictEqual(viaRoute.json.answer.state, "not_configured")
    })), 60_000)

  it.live("refuse a bad body with -32602 and a 400, an unknown file as a tool error and a 400, a failing module as a 502", () =>
    live(Effect.gen(function*() {
      const search = fake()
      const h = yield* harness(search)
      const invalid = yield* h.answerTool({ query: "x", limit: 51 })
      assert.strictEqual(invalid.error.code, -32602)
      assert.strictEqual((yield* h.route({ path: "/notes/answer", body: { query: "x", limit: 51 } })).status, 400)
      const unknown = { query: "x", filters: { fileIds: [missing] } }
      assert.isTrue((yield* h.answerTool(unknown)).result.isError)
      assert.strictEqual((yield* h.route({ path: "/notes/answer", body: unknown })).status, 400)
      assert.lengthOf(search.answersAsked, 0)
      search.answer = () => Effect.fail(new SearchQueryFailed({ reason: "child_status_500", errorClass: "ChildStatus" }))
      assert.isTrue((yield* h.answerTool({ query: "x" })).result.isError)
      assert.strictEqual((yield* h.route({ path: "/notes/answer", body: { query: "x" } })).status, 502)
    })), 60_000)

  it.live("pass the graph switch to the module as it is given, and refuse a switch that is not a boolean at both doors (SPEC-105 AC-9)", () =>
    live(Effect.gen(function*() {
      const search = fake()
      const h = yield* harness(search)
      for (const [given, expected] of [[undefined, undefined], [false, false], [true, true]] as const) {
        const body = given === undefined ? { query: "x?" } : { query: "x?", graph: given }
        yield* h.answerTool(body)
        yield* h.route({ path: "/notes/answer", body })
        const [viaTool, viaRoute] = search.answersAsked.slice(-2)
        assert.strictEqual(viaTool!.request.graph, expected)
        assert.strictEqual(viaRoute!.request.graph, expected)
        assert.strictEqual(Object.hasOwn(viaTool!.request, "graph"), expected !== undefined)
      }
      const asked = search.answersAsked.length
      for (const bad of ["yes", null, 1, "false"]) {
        const body = { query: "x?", graph: bad }
        assert.strictEqual((yield* h.answerTool(body)).error.code, -32602, String(bad))
        const viaRoute = yield* h.route({ path: "/notes/answer", body })
        assert.strictEqual(viaRoute.status, 400, String(bad))
        assert.strictEqual(viaRoute.headers.get("x-operation-id"), viaRoute.json.operationId)
      }
      assert.strictEqual((yield* h.route({ path: "/notes/answer", body: { query: "x?", unknownKey: true } })).status, 400)
      assert.lengthOf(search.answersAsked, asked)
      // `search` takes no `graph`: its input is unchanged.
      assert.strictEqual((yield* h.tool({ query: "x", graph: false })).error.code, -32602)
      assert.strictEqual((yield* h.route({ body: { query: "x", graph: false } })).status, 400)
    })), 60_000)

  it.live("carry every field of the answer's shape through both doors, the reserved ones null (SPEC-105 AC-9)", () =>
    live(Effect.gen(function*() {
      const search = fake()
      const h = yield* harness(search)
      const fact = {
        n: 1, subject: { objectId: "o-1", name: "Dauren Alzhanov", type: "person" }, relation: "assigned_to",
        object: { objectId: "o-2", name: "agree the schedule", type: "task" }, value: null, valueKind: "object",
        validFrom: null, validTo: null, timeKind: "none", current: true, passage: 2, quote: "Dauren takes the schedule.", assertion: "a-1",
        origin: "model", cited: true, author: null
      }
      const original = search.answer
      search.answer = (operationId, request) => original(operationId, request).pipe(Effect.map((out: any) => ({
        ...out,
        answer: {
          ...out.answer, removed: 3, removedMeaning: 2,
          meaningCheck: { state: "done", version: "c3", checkable: 3, supported: 1, overstated: 1, contradicted: 1, unsupported: 0, unchecked: 0,
            missingVerdict: null, recited: 0, citesDropped: 0 },
          graph: { state: "used", seeds: { named: 1, owner: true, passages: 4 }, objectsVisited: 5, facts: [fact] },
          statements: [{ id: "s1", text: "Dauren takes it.", cites: [1, 2], facts: [1], kinds: ["assignee"], marks: [], overflow: false, check: "supported", links: null }],
          passages: [
            ...out.answer.passages,
            { ...out.answer.passages[0], n: 2, origin: "graph", objects: [{ objectId: "o-1", name: "Dauren Alzhanov", type: "person" }] }
          ]
        }
      })))
      const viaTool = (yield* h.answerTool({ query: "who?" })).result
      const viaRoute = yield* h.route({ path: "/notes/answer", body: { query: "who?" } })
      assert.notOk(viaTool.isError)
      for (const body of [viaRoute.json.answer, viaTool.structuredContent.answer]) {
        assert.deepStrictEqual(body.statements, [
          { id: "s1", text: "Dauren takes it.", cites: [1, 2], facts: [1], kinds: ["assignee"], marks: [], overflow: false,
            check: "supported", links: null,
            destinations: [1, 2].map((passage) => ({ passage, kind: "unavailable", reason: "no_current_file" })) }
        ])
        assert.deepInclude(body, { removed: 3, removedMeaning: 2 })
        assert.deepStrictEqual(body.meaningCheck, {
          state: "done", version: "c3", checkable: 3, supported: 1, overstated: 1, contradicted: 1, unsupported: 0, unchecked: 0,
          missingVerdict: null, recited: 0, citesDropped: 0
        })
        assert.deepStrictEqual(body.graph, { state: "used", seeds: { named: 1, owner: true, passages: 4 }, objectsVisited: 5, facts: [fact] })
        assert.deepStrictEqual(body.passages.map((each: any) => [each.n, each.origin, each.author, each.objects.length]), [
          [1, "search", null, 0], [2, "graph", null, 1]
        ])
        assert.isNull(body.graph.facts[0].author)
      }
      assert.deepStrictEqual(without(viaRoute.json.answer), without(viaTool.structuredContent.answer))
      // The log line of each call counts the graph's state, its facts and the statements the meaning check removed; no text.
      const read = h.lines.filter((line) => line.function === "McpAnswer" && line.block === "MCP_ANSWER_READ")
      assert.isTrue(read.every((line) => line.graph === "used" && line.facts === 1 && line.removed_meaning === 2))
      assert.notInclude(JSON.stringify(h.lines), "Dauren")
      assert.notInclude(JSON.stringify(h.lines), "schedule")
    })), 60_000)

  it.live("list `answer` with search's input and one optional boolean `graph`, and `search` without it (SPEC-105 AC-9)", () =>
    live(Effect.gen(function*() {
      const h = yield* harness(fake())
      const listed = yield* h.mcp({ id: 77, method: "tools/list", params: {} }, h.session).pipe(
        Effect.flatMap((response) => Effect.promise(() => response.json() as Promise<any>))
      )
      const byName = new Map<string, any>(listed.result.tools.map((tool: any) => [tool.name, tool]))
      const search = byName.get("search").inputSchema
      const answer = byName.get("answer").inputSchema
      assert.notProperty(search.properties, "graph")
      assert.deepStrictEqual(Object.keys(answer.properties).sort(), [...Object.keys(search.properties), "graph"].sort())
      assert.strictEqual(answer.properties.graph.type, "boolean")
      assert.deepStrictEqual(answer.required, search.required)
      assert.isFalse(answer.additionalProperties)
      // SPEC-326 Amendment 2: the graph is read only for `true`; `false` and an absent field read the passages alone, and no router decides.
      assert.include(answer.properties.graph.description, "true: also use")
      assert.include(answer.properties.graph.description, "false or absent: the passages alone")
      assert.notInclude(answer.properties.graph.description, "true or absent")
      assert.notInclude(answer.properties.graph.description, "router")
      assert.notInclude(byName.get("answer").description, "router")
      assert.include(byName.get("answer").description, "The graph is read only with graph: true")
      assert.notInclude(byName.get("answer").description, "graph: false turns that off")
      assert.include(byName.get("answer").description, "With graph: true, a year inferred for a graph fact")
      assert.include(byName.get("answer").description, "number_not_in_cited")
      assert.notInclude(byName.get("answer").description, "A year no cited line writes is shown with yearQualifier")
      const stateText = JSON.stringify(byName.get("answer").outputSchema)
      assert.include(stateText, "the request did not ask for the graph")
      assert.notInclude(stateText, "the request said graph false")
      // SPEC-325 B1: a removal is "not confirmed", never a disagreement of the sources.
      assert.include(stateText, "not validly cited or holding markup, or not confirmed by the meaning check")
      assert.include(stateText, "did not confirm in the passages. It can also drop a true statement")
      assert.notInclude(stateText, "say otherwise or less")
      assert.notInclude(stateText, "because the passages did not support them")
      assert.include(byName.get("answer").description, "second model call")
      // The output schema declares every new field and the reserved ones as nullable.
      const out = JSON.stringify(byName.get("answer").outputSchema)
      for (const field of ["removedMeaning", "meaningCheck", "graph", "origin", "objects", "author", "facts", "kinds", "links", "valueKind", "current"]) {
        assert.include(out, `"${field}"`, field)
      }
    })), 60_000)

  it.live("drop the files in the trash from filters.fileIds as search does, and answer no_passages without the module when every ID is in the trash (SPEC-094 AC-6)", () =>
    live(Effect.gen(function*() {
      const search = fake()
      const h = yield* harness(search)
      const b1 = yield* h.file(idOf("b"))
      const b2 = yield* h.file(idOf("b"))
      yield* h.copy.run(Objects.trash({ id: b1.id }))
      // Some IDs in the trash: the module gets the others, the same list `search` sends, so a cached search stays equal.
      yield* h.tool({ query: "x", versions: "all", filters: { fileIds: [b1.id, b2.id] } })
      const viaTool = yield* h.answerTool({ query: "x", versions: "all", filters: { fileIds: [b1.id, b2.id] } })
      assert.notOk(viaTool.result.isError)
      assert.deepStrictEqual(search.answersAsked[0]!.request.filters, search.asked[0]!.request.filters)
      assert.deepStrictEqual(search.answersAsked[0]!.request.filters.fileIds, [b2.id])
      // Every ID in the trash, both doors: no passage, no module call, and a log line that counts it.
      for (const door of ["tool", "route"] as const) {
        const body = { query: "x", versions: "all", filters: { fileIds: [b1.id] } }
        const out = door === "tool" ? (yield* h.answerTool(body)).result.structuredContent : (yield* h.route({ path: "/notes/answer", body })).json
        assert.strictEqual(out.answer.state, "no_passages")
        assert.deepStrictEqual([out.answer.passages, out.searchReused, out.searchOperationId === out.operationId], [[], false, true])
      }
      assert.lengthOf(search.answersAsked, 1)
      const read = h.lines.filter((line) => line.function === "McpAnswer" && line.block === "MCP_ANSWER_READ")
      assert.deepStrictEqual(read.map((line) => [line.in_trash, line.state]), [[1, "answered"], [1, "no_passages"], [1, "no_passages"]])
      // SPEC-105: the answer built here carries every new field with its empty value, and `graph.state` follows the request.
      for (const [graph, state] of [[undefined, "off"], [true, "not_read"], [false, "off"]] as const) {
        const body = { query: "x", versions: "all", filters: { fileIds: [b1.id] }, ...(graph === undefined ? {} : { graph }) }
        for (const out of [(yield* h.answerTool(body)).result.structuredContent, (yield* h.route({ path: "/notes/answer", body })).json]) {
          assert.deepStrictEqual(
            [out.answer.statements, out.answer.removedMeaning, out.answer.meaningCheck, out.answer.graph],
            [[], 0, emptyChecks.meaningCheck, { ...emptyChecks.graph, state }]
          )
        }
      }
      // An instance that cannot answer keeps its refusal, and an unconfigured one is not turned into an empty answer.
      search.answerStatus = { state: "not_configured" }
      const refused = (yield* h.answerTool({ query: "x", filters: { fileIds: [b1.id] } })).result
      assert.isTrue(refused.isError)
      assert.include(refused.content[0].text, "answer_not_configured")
      const viaRoute = yield* h.route({ path: "/notes/answer", body: { query: "x", filters: { fileIds: [b1.id] } } })
      assert.strictEqual(viaRoute.json.answer.state, "not_configured")
      search.answerStatus = { state: "refused", reason: "daily_cap_reached" } as any
      const capped = (yield* h.answerTool({ query: "x", filters: { fileIds: [b1.id] } })).result
      assert.isTrue(capped.isError)
      assert.include(capped.content[0].text, "daily_cap_reached")
      assert.lengthOf(search.answersAsked, 1)
    })), 60_000)

  it.live("say on GET whether an answer can be asked", () =>
    live(Effect.gen(function*() {
      const search = fake()
      const h = yield* harness(search)
      const configured = yield* h.route({ path: "/notes/answer", method: "GET" })
      assert.strictEqual(configured.status, 200)
      assert.strictEqual(configured.json.state, "configured")
      search.answerStatus = { state: "not_configured" }
      assert.strictEqual((yield* h.route({ path: "/notes/answer", method: "GET" })).json.state, "not_configured")
    })), 60_000)
})
