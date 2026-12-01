// `POST /notes/search` against the MCP tool `search` (SPEC-066): both routers are built over one fake search module and
// one copy of the Lake, each case is sent to both, and the answers are compared. Also the route's refusals, the example of
// docs/mcp-schema.md decoded by the tool's own schemas, and the end of an MCP session by `DELETE /mcp`.
import { NodeServices } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { Files, Folders } from "@knowledge-os/lake/operations"
import { Clock, ConfigProvider, Effect, FileSystem, Layer, Schema, type Scope } from "effect"
import { HttpRouter, HttpServer } from "effect/http"
import { readFileSync } from "node:fs"
import { vi } from "vitest"
import { BlobStore } from "./BlobStore.ts"
import { McpRoutes } from "./Mcp.ts"
import { SearchAnswer, SearchParameters, SearchRefused } from "./McpSearch.ts"
import { parseArguments, run as runConsole, type Options } from "./SearchCommand.ts"
import { PipelineView } from "./PipelineView.ts"
import {
  type ChildAnswer, type IndexProgress, Search, type SearchApi, SearchQueryFailed, type SearchRequest, SearchUnavailable,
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
}

const passage = (over: Record<string, unknown> = {}) => ({
  unitId: "f1", family: "fragment", anchor: "mdfy-v3-0-f1", range: { offset: 120, bytes: 480 }, context: "A topic · A section",
  text: "the words of the passage", truncated: false, rank: 1, score: 1.5, relevance: 0.91, matched: ["words", "vector"], via: ["unit", "fact"], ...over
})
const hit = (over: Record<string, unknown> = {}) => ({
  contentId: idOf("a"), note: { contentId: idOf("b"), epoch: 2, bytes: 900 }, current: true, fileIds: ["file-1"], kind: "pdf",
  docType: null, topic: "A topic", score: 1.5, units: [passage()], ...over
})
const engines = { words: "used", exact: "no_terms", vectors: "used", reranker: "used" } as const

const fake = (): Fake => {
  const self: Fake = {
    state: { state: "ready" },
    progress: { notes: 3, units: 12, pendingVectors: 0, pendingNotes: 1, complete: false },
    asked: [],
    query: (operationId, request) => {
      self.asked.push({ operationId, request })
      return Effect.succeed({ engines, index: { notes: 4, units: 20, pendingVectors: 0 }, notes: [hit()] })
    }
  }
  return self
}

const harness = Effect.fnUntraced(function*(search: Fake, env: Record<string, string> = {}) {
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
        Layer.mergeAll(McpRoutes, SearchRoutes).pipe(Layer.provide([
          Layer.succeedContext(copy.context), blobs, view, Layer.succeed(Search, api), Layer.succeed(Clock.Clock, Clock.Clock.defaultValue()),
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
            if (record.function === "McpSearch" || record.function === "SearchRoutes") lines.push(record)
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
  const route = (init: { body?: unknown; raw?: string | Uint8Array; headers?: Record<string, string>; contentType?: string | null } = {}) =>
    Effect.promise(async () => {
      const headers: Record<string, string> = { host: "127.0.0.1:8100", ...init.headers }
      if (init.contentType !== null) headers["content-type"] = init.contentType ?? "application/json"
      const response = await handler(
        new Request("http://127.0.0.1/notes/search", {
          method: "POST",
          headers,
          body: init.raw ?? JSON.stringify(init.body)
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
  return { lines, mcp, open, session, tool, route, file, handler }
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
