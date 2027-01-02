// The search console (SPEC-066): its pure parts (arguments, words, rendering, exit codes) without a server, and its
// session handling against an in-process MCP server that is a scripted `fetch`. The real router is spoken to in
// SearchRoutes.test.ts.
import { assert, describe, it } from "@effect/vitest"
import { readFileSync } from "node:fs"
import { vi } from "vitest"
import { Engines, SearchState } from "./Search.ts"
import {
  type Answer, clean, downWords, engineWords, type Io, notReady, type Options, parseArguments, placeOf, render, run, stateLine, stateWords
} from "./SearchCommand.ts"

const doc = readFileSync(new URL("../../../docs/mcp-schema.md", import.meta.url), "utf8")
const example = (name: string): any =>
  JSON.parse(new RegExp(`<!-- ${name} -->\\s*\`\`\`json\\n([\\s\\S]*?)\\n\`\`\`\\s*<!-- /${name} -->`).exec(doc)![1]!)
const answer = (): Answer => example("search-example-answer")

describe("the arguments", () => {
  const ok = (argv: Array<string>, port?: string) => {
    const parsed = parseArguments(argv, port)
    assert.isTrue(parsed.ok, JSON.stringify(parsed))
    return (parsed as { options: Options }).options
  }
  const usageError = (argv: Array<string>) => {
    const parsed = parseArguments(argv, undefined)
    assert.isFalse(parsed.ok)
    assert.include((parsed as { message: string }).message, "Usage:")
  }

  it("builds the request one to one, the query being the other arguments joined by one space", () => {
    const options = ok([
      "--limit", "5", "--units", "2", "--all", "--kind", "pdf", "--kind", "docx", "--doc-type", "contract", "--person", "A",
      "--org", "B", "--place", "C", "--tag", "t", "--file", "f1", "--content", "sha256:x", "when", "must", "the supplier", "deliver"
    ])
    assert.deepStrictEqual(options.request, {
      query: "when must the supplier deliver", limit: 5, unitsPerNote: 2, versions: "all",
      filters: {
        kinds: ["pdf", "docx"], docTypes: ["contract"], people: ["A"], organizations: ["B"], places: ["C"], tags: ["t"],
        fileIds: ["f1"], contentIds: ["sha256:x"]
      }
    })
    assert.deepStrictEqual(ok(["words"]).request, { query: "words" })
    // After `--` everything is the query.
    assert.strictEqual(ok(["--", "--all", "x"]).request.query, "--all x")
  })

  it("takes the address from --url, else from PORT, else 8100", () => {
    assert.strictEqual(ok(["x"]).url, "http://127.0.0.1:8100")
    assert.strictEqual(ok(["x"], "9000").url, "http://127.0.0.1:9000")
    assert.strictEqual(ok(["--url", "http://localhost:1234", "x"], "9000").url, "http://localhost:1234")
  })

  it("checks nothing the tool checks: a value out of range goes on", () => {
    assert.strictEqual(ok(["--limit", "0", "x"]).request.limit, 0)
    assert.strictEqual(ok(["--limit", "-3", "x"]).request.limit, -3)
  })

  it("is a usage error with no query, an unknown option, an option without its value, a limit that is no integer", () => {
    usageError([])
    usageError(["--json"])
    usageError(["   "])
    usageError(["--nope", "x"])
    usageError(["x", "--limit"])
    usageError(["x", "--kind"])
    usageError(["--limit", "x", "q"])
    usageError(["--units", "1.5", "q"])
    // A value that looks like an option is an option without its value.
    usageError(["--url", "--json", "q"])
    usageError(["--kind", "--all", "q"])
    usageError(["q", "--key-file"])
  })
})

describe("the words", () => {
  it("have an entry for every code of the engines and the states", () => {
    const table = engineWords as Record<string, Record<string, string | undefined>>
    for (const key of ["words", "exact", "vectors", "reranker"] as const) {
      const codes = (Engines.fields[key] as any).literals as Array<string>
      assert.isAbove(codes.length, 1)
      for (const code of codes) assert.isTrue(code in table[key]!, `${key} ${code}`)
      assert.deepStrictEqual(Object.keys(table[key]!).sort(), [...codes].sort())
    }
    const states = SearchState.members.map((member) => (member.fields.state as any).literal as string).sort()
    assert.deepStrictEqual(states, ["down", "ready", "starting", "stopping"])
    assert.isString(stateWords.starting)
    assert.isString(stateWords.stopping)
    assert.strictEqual(downWords("disabled"), "Search is turned off on this server.")
    assert.strictEqual(downWords("crashed"), "Search is down (crashed).")
  })

  it("make the state line: words-only, cloud jobs, no terms, pending, incomplete, not ready", () => {
    const base = answer()
    assert.strictEqual(stateLine(base), "Search: words used · meaning used · reranker used · index complete (42 notes, 1,311 passages)")
    const wordsOnly: Answer = { ...base, engines: { words: "used", exact: "used", vectors: "not_configured", reranker: "not_configured" } }
    assert.strictEqual(
      stateLine(wordsOnly),
      "Search: words used · exact terms used · meaning search isn't set up: words only · no reranking: not set up · index complete (42 notes, 1,311 passages)"
    )
    const none: Answer = { ...base, engines: { words: "no_terms", exact: "no_terms", vectors: "used", reranker: "not_needed" } }
    assert.strictEqual(stateLine(none), "Search: the question has no words to match: meaning only · meaning used · index complete (42 notes, 1,311 passages)")
    const alone: Answer = { ...base, engines: { words: "no_terms", exact: "used", vectors: "used", reranker: "used" } }
    assert.include(stateLine(alone), "no words to match · exact terms used")
    const pending: Answer = {
      ...base, index: { notes: 1, units: 5, pendingNotes: 2, pendingVectors: 3, complete: false },
      engines: { words: "used", exact: "no_terms", vectors: "pending", reranker: "not_needed" }
    }
    assert.strictEqual(
      stateLine(pending),
      "Search: words used · meaning used, still indexing (3 passages to go) · Indexing isn't finished (2 notes, 3 passages waiting): results may be incomplete."
    )
    const starting: Answer = { ...base, search: { state: "starting" }, notes: [] }
    assert.strictEqual(stateLine(starting), "Search: Search is starting; try again in a few seconds.")
    assert.strictEqual(notReady({ ...base, search: { state: "down", reason: "disabled" } }), "Search is turned off on this server.")
    assert.isUndefined(notReady(base))
  })

  it("name the place of a passage", () => {
    assert.strictEqual(placeOf({ page: { first: 3, last: 3 } }), "page 3")
    assert.strictEqual(placeOf({ page: { first: 3, last: 4 } }), "pages 3–4")
    assert.strictEqual(placeOf({ time: { startMs: 42_000, endMs: 90_000 } }), "0:42–1:30")
    assert.strictEqual(placeOf({ time: { startMs: 3_599_000, endMs: 3_725_000 } }), "59:59–1:02:05")
    assert.strictEqual(placeOf({ slide: 5 }), "slide 5")
    assert.strictEqual(placeOf({ sheet: { number: 2, name: "Budget" }, rows: { first: 10, last: 40 } }), "sheet 2 \"Budget\", rows 10–40")
    assert.strictEqual(placeOf({ segments: { first: 3, last: 5 } }), "segments 3–5")
    assert.strictEqual(placeOf({ segments: { first: 3, last: 5 }, time: { startMs: 0, endMs: 1000 } }), "0:00–0:01")
    assert.strictEqual(placeOf({}), "")
  })
})

describe("the human output", () => {
  it("follows the layout, with the note's file name and read_note's coordinates", () => {
    const value = answer()
    const out = render(value, new Map([[value.notes[0]!.fileIds[0]!, "Supply contract 2026.pdf"]]))
    const lines = out.split("\n")
    assert.strictEqual(lines[0], "Search: words used · meaning used · reranker used · index complete (42 notes, 1,311 passages)")
    assert.strictEqual(lines[1], "1 note, 2 passages · operation 6f1d2c9e-3b7a-4c55-9a21-0e8d4b6f7a13")
    assert.strictEqual(lines[2], "")
    assert.strictEqual(lines[3], "1. Supply contract 2026.pdf — Supply contract for office furniture  [pdf · contract]")
    assert.strictEqual(lines[4], "   #1 · page 3 · score 3.41 · relevance 0.95 · words, meaning · via fact")
    assert.strictEqual(lines[5], "       4.1. The Supplier delivers the Goods within 30 (thirty) calendar days of the advance payment…")
    assert.strictEqual(
      lines[6],
      `       read_note contentId=${value.notes[0]!.contentId} offset=18234 maxBytes=1890`
    )
    assert.strictEqual(lines[7], "   #3 · pages 3–4 · score 1.87 · relevance 0.51 · words")
    assert.include(lines[9], "offset=20124 maxBytes=1102")
  })

  it("collapses whitespace, adds … for a truncated text, takes 1,024 as the least maxBytes and omits a missing relevance", () => {
    const value = answer()
    const unit = value.notes[0]!.units[1]!
    const changed: Answer = {
      ...value,
      notes: [{ ...value.notes[0]!, units: [{ ...unit, text: "a  b\n\n c", truncated: true, range: { offset: 5, bytes: 10 } }] }]
    }
    delete (changed.notes[0]!.units[0] as unknown as Record<string, unknown>).relevance
    const out = render(changed, new Map())
    assert.include(out, "       a b c…\n")
    assert.include(out, "maxBytes=1024")
    assert.notInclude(out, "relevance")
  })

  it("falls back to the topic and a shortened content ID when a name cannot be read, and marks more files and earlier versions", () => {
    const value = answer()
    const note = { ...value.notes[0]!, fileIds: ["f1", "f2", "f3"], current: false, topic: null, docType: null }
    const out = render({ ...value, notes: [note] }, new Map())
    assert.include(out, "1. (no topic) sha256:f245…f5f6  [pdf] (+2 more files) [earlier version]")
  })

  it("says Nothing found when the module is ready and nothing matched", () => {
    const out = render({ ...answer(), notes: [] }, new Map())
    assert.strictEqual(out.split("\n").slice(1, 4).join("|"), "0 notes, 0 passages · operation 6f1d2c9e-3b7a-4c55-9a21-0e8d4b6f7a13||Nothing found.")
  })
})

// ---- Against a scripted MCP server -------------------------------------------------------------------------------------

interface Script {
  search?: (args: any, signal: AbortSignal | undefined) => Promise<any>
  object?: (id: string) => any
  deleteBehavior?: "ok" | "fail" | "throw"
  initialize?: () => Response
  fail?: Error
  /** The raw response to the search call, given the call's signal. */
  searchResponse?: (signal: AbortSignal | undefined) => Response
  /** How long get_object takes, aborted with the call. */
  objectDelayMs?: number
  /** The status and body to answer any call with, instead of the tool's answer. */
  callStatus?: { status: number; body: unknown }
}

const reply = (body: unknown, headers: Record<string, string> = {}, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json", ...headers } })

const server = (script: Script = {}) => {
  const seen: Array<{ method: string; rpc?: string; tool?: string; session: string | null }> = []
  const keys: Array<string | null> = []
  const fetchFn = (async (_input: string | URL | Request, init?: RequestInit) => {
    if (script.fail !== undefined) throw script.fail
    const headers = new Headers(init?.headers)
    const method = init?.method ?? "GET"
    keys.push(headers.get("authorization"))
    if (method === "DELETE") {
      seen.push({ method, session: headers.get("mcp-session-id") })
      if (script.deleteBehavior === "throw") throw new TypeError("fetch failed")
      return new Response(null, { status: script.deleteBehavior === "fail" ? 500 : 204 })
    }
    const body = JSON.parse(String(init?.body))
    seen.push({ method, rpc: body.method, tool: body.params?.name, session: headers.get("mcp-session-id") })
    if (body.method === "initialize") {
      return script.initialize?.() ?? reply(
        { jsonrpc: "2.0", id: body.id, result: { protocolVersion: "2025-06-18", serverInfo: { name: "knowledge-os" } } },
        { "mcp-session-id": "session-1" }
      )
    }
    if (body.method === "notifications/initialized") return new Response(null, { status: 202 })
    const signal = init?.signal ?? undefined
    if (script.callStatus !== undefined) return reply(script.callStatus.body, {}, script.callStatus.status)
    if (body.params.name === "search" && script.searchResponse !== undefined) return script.searchResponse(signal)
    if (body.params.name === "search") {
      const result = await (script.search?.(body.params.arguments, signal) ?? Promise.resolve({ structuredContent: answer(), content: [{ type: "text", text: "{}" }], isError: false }))
      return reply("error" in result ? { jsonrpc: "2.0", id: body.id, error: result.error } : { jsonrpc: "2.0", id: body.id, result })
    }
    if (script.objectDelayMs !== undefined) {
      await new Promise<void>((resolve, reject) => {
        const timer = setTimeout(resolve, script.objectDelayMs)
        signal?.addEventListener("abort", () => {
          clearTimeout(timer)
          reject(signal.reason)
        })
      })
    }
    const name = script.object?.(body.params.arguments.id)
    return reply({
      jsonrpc: "2.0", id: body.id,
      result: name === undefined
        ? { isError: true, content: [{ type: "text", text: "No object" }] }
        : { isError: false, structuredContent: { object: { name } }, content: [] }
    })
  }) as typeof fetch
  return { seen, keys, fetch: fetchFn }
}

const hang = (signal: AbortSignal | undefined) =>
  new Promise<never>((_, reject) => {
    signal?.addEventListener("abort", () => reject(signal.reason))
  })

const execute = async (script: Script, argv: Array<string>, extra: Partial<Io> = {}) => {
  const parsed = parseArguments(argv, undefined)
  assert.isTrue(parsed.ok)
  const mcp = server(script)
  let out = ""
  let err = ""
  const exit = await run((parsed as { options: Options }).options, {
    fetch: mcp.fetch, out: (text) => void (out += text), err: (text) => void (err += text), ...extra
  })
  return { exit, out, err, seen: mcp.seen, keys: mcp.keys, deletes: mcp.seen.filter((call) => call.method === "DELETE") }
}

describe("the console against a scripted server", () => {
  it("waits 45 s for each request and for the names unless a test says less (AC-20)", async () => {
    const timeout = vi.spyOn(AbortSignal, "timeout")
    try {
      const done = await execute({ object: () => "Supply contract 2026.pdf" }, ["when", "must"])
      assert.strictEqual(done.exit, 0)
      assert.isAbove(timeout.mock.calls.length, 0)
      // Every request and the names' deadline wait 45 s; only the closing of the session keeps its 5 s.
      const asked = timeout.mock.calls.map((call) => call[0])
      assert.isAtLeast(asked.filter((ms) => ms === 45_000).length, 2)
      assert.deepStrictEqual(asked.filter((ms) => ms !== 45_000), [5_000])
    } finally {
      timeout.mockRestore()
    }
  })

  it("answers, reads one file name per note, and ends its session", async () => {
    const done = await execute({ object: () => "Supply contract 2026.pdf" }, ["when", "must"])
    assert.strictEqual(done.exit, 0)
    assert.include(done.out, "1. Supply contract 2026.pdf — Supply contract for office furniture")
    assert.deepStrictEqual(done.seen.map((call) => call.rpc ?? call.method), ["initialize", "notifications/initialized", "tools/call", "tools/call", "DELETE"])
    assert.deepStrictEqual(done.seen.map((call) => call.tool), [undefined, undefined, "search", "get_object", undefined])
    assert.strictEqual(done.deletes[0]!.session, "session-1")
    assert.strictEqual(done.err, "")
  })

  it("falls back to the topic when a name cannot be read", async () => {
    const done = await execute({}, ["x"])
    assert.strictEqual(done.exit, 0)
    assert.include(done.out, "1. Supply contract for office furniture sha256:f245…f5f6  [pdf · contract]")
  })

  it("with --json prints the answer and nothing else on stdout, with no get_object", async () => {
    const done = await execute({}, ["--json", "x"])
    assert.strictEqual(done.exit, 0)
    assert.deepStrictEqual(JSON.parse(done.out), answer())
    assert.isTrue(done.out.startsWith("{\n  \"operationId\""))
    assert.notInclude(done.seen.map((call) => call.tool), "get_object")
    assert.lengthOf(done.deletes, 1)
  })

  it("exits 1 with the words and the answer when the module is not ready", async () => {
    const starting = { ...answer(), search: { state: "starting" }, notes: [] }
    const run1 = await execute({ search: async () => ({ structuredContent: starting, content: [], isError: false }) }, ["x"])
    assert.strictEqual(run1.exit, 1)
    assert.include(run1.out, "Search: Search is starting; try again in a few seconds.")
    assert.strictEqual(run1.err, "Search is starting; try again in a few seconds.\n")
    const json = await execute({ search: async () => ({ structuredContent: starting, content: [], isError: false }) }, ["--json", "x"])
    assert.strictEqual(json.exit, 1)
    assert.deepStrictEqual(JSON.parse(json.out).search, { state: "starting" })
    const down = { ...answer(), search: { state: "down", reason: "disabled" }, notes: [] }
    const off = await execute({ search: async () => ({ structuredContent: down, content: [], isError: false }) }, ["x"])
    assert.strictEqual(off.exit, 1)
    assert.strictEqual(off.err, "Search is turned off on this server.\n")
    assert.lengthOf(off.deletes, 1)
  })

  it("exits 3 with the tool's message and the operation when the tool refuses, and ends its session", async () => {
    const message = "No object has the ID x. It is filters.fileIds[0]. Nothing was answered. Operation 6f1d2c9e-3b7a-4c55-9a21-0e8d4b6f7a13."
    const done = await execute({ search: async () => ({ isError: true, content: [{ type: "text", text: message }] }) }, ["--file", "x", "q"])
    assert.strictEqual(done.exit, 3)
    assert.include(done.err, "filters.fileIds[0]")
    // The operation is named once, in the tool's own message.
    assert.strictEqual(done.err.split("6f1d2c9e-3b7a-4c55-9a21-0e8d4b6f7a13").length - 1, 1)
    assert.strictEqual(done.out, "")
    assert.lengthOf(done.deletes, 1)
  })

  it("exits 3 when the arguments are refused (-32602)", async () => {
    const done = await execute({ search: async () => ({ error: { code: -32602, message: "limit must be at least 1" } }) }, ["--limit", "0", "q"])
    assert.strictEqual(done.exit, 3)
    assert.include(done.err, "limit must be at least 1")
    assert.lengthOf(done.deletes, 1)
  })

  it("exits 4 and still ends its session when the call times out", async () => {
    const done = await execute({ search: (_, signal) => hang(signal) }, ["q"], { timeoutMs: 60 })
    assert.strictEqual(done.exit, 4)
    assert.include(done.err, "timed out")
    assert.lengthOf(done.deletes, 1)
  })

  it("ends its session when it is interrupted after initialize", async () => {
    const controller = new AbortController()
    const done = await execute({
      search: (_, signal) => {
        setTimeout(() => controller.abort(), 20)
        return hang(signal)
      }
    }, ["q"], { signal: controller.signal })
    assert.strictEqual(done.exit, 130)
    assert.lengthOf(done.deletes, 1)
  })

  it("changes neither output nor exit code when the DELETE is refused or fails", async () => {
    const good = await execute({}, ["x"])
    for (const deleteBehavior of ["fail", "throw"] as const) {
      const done = await execute({ deleteBehavior }, ["x"])
      assert.strictEqual(done.exit, good.exit)
      assert.strictEqual(done.out, good.out)
      assert.strictEqual(done.err, good.err)
      assert.lengthOf(done.deletes, 1)
    }
  })

  it("exits 4 saying what is wrong with the server: not running, refused, not Knowledge OS", async () => {
    const refused = new TypeError("fetch failed", { cause: Object.assign(new Error("connect"), { code: "ECONNREFUSED" }) })
    const notRunning = await execute({ fail: refused }, ["x"])
    assert.strictEqual(notRunning.exit, 4)
    assert.include(notRunning.err, "No Knowledge OS server answered at http://127.0.0.1:8100: it is not running.")
    assert.lengthOf(notRunning.deletes, 0)
    const forbidden = await execute({ initialize: () => new Response("no", { status: 403 }) }, ["x"])
    assert.strictEqual(forbidden.exit, 4)
    assert.include(forbidden.err, "it refused this address")
    assert.lengthOf(forbidden.deletes, 0)
    const stranger = await execute({ initialize: () => reply({ hello: "world" }) }, ["x"])
    assert.strictEqual(stranger.exit, 4)
    assert.include(stranger.err, "it is not Knowledge OS")
  })

  // SPEC-362.
  it("sends the key of --key-file with every request, and says what to do when it is asked for one or has another workspace's", async () => {
    const key = "kos_agent_invented"
    const done = await execute({}, ["x"], { key })
    assert.strictEqual(done.exit, 0)
    assert.deepStrictEqual([...new Set(done.keys)], [`Bearer ${key}`])
    assert.deepStrictEqual([...new Set((await execute({}, ["x"])).keys)], [null])
    const closed = (status: number, reason: string) => ({ initialize: () => reply({ reason, message: "-" }, {}, status) })
    const needed = await execute(closed(401, "key_needed"), ["x"])
    assert.deepStrictEqual([needed.exit, needed.err], [3, "Knowledge OS at http://127.0.0.1:8100 asks for an access key. Give the file that holds yours with --key-file.\n"])
    for (const refused of [await execute(closed(401, "key_unknown"), ["--log", "x"], { key }), await execute(closed(403, "other_key"), ["--log", "x"], { key })]) {
      assert.strictEqual(refused.exit, 3)
      assert.include(refused.err, "--key-file")
      assert.notInclude(refused.err, key)
    }
  })

  it("writes its events with --log, as counts and codes, never the query or the path", async () => {
    const done = await execute({ object: () => "A file name" }, ["--log", "--url", "http://localhost:8100/some/path", "a secret question"])
    const events = done.err.trim().split("\n").map((line) => JSON.parse(line))
    assert.deepStrictEqual(events.map((event) => [event.function, event.block, event.importance]), [
      ["SearchCommand", "COMMAND_STARTED", 5], ["SearchCommand", "SESSION_OPENED", 8], ["SearchCommand", "SEARCH_ANSWERED", 9]
    ])
    assert.deepInclude(events[0], { query_chars: 17, filters: 0, url_host: "localhost:8100" })
    assert.deepInclude(events[2], { operation_id: "6f1d2c9e-3b7a-4c55-9a21-0e8d4b6f7a13", state: "ready", notes: 1, units: 2, exit: 0 })
    for (const word of ["secret", "question", "path", "A file name"]) assert.notInclude(done.err, word)
    assert.strictEqual(done.out.includes("COMMAND_STARTED"), false)
    const failed = await execute({ fail: new TypeError("fetch failed") }, ["--log", "q"])
    const event = JSON.parse(failed.err.trim().split("\n")[1]!)
    assert.deepInclude(event, { block: "SEARCH_FAILED", importance: 10, stage: "connect", exit: 4 })
  })
})

describe("what the console does not take for the tool's answer", () => {
  it("is exit 4 with plain words for a lost session, an HTTP error and a protocol error that is not the tool's refusal", async () => {
    const lost = await execute({ callStatus: { status: 404, body: { jsonrpc: "2.0", error: { code: -32001, message: "Session not found" } } } }, ["q"])
    assert.strictEqual(lost.exit, 4)
    assert.include(lost.err, "it no longer knows this session")
    assert.lengthOf(lost.deletes, 1)
    const broken = await execute({ callStatus: { status: 200, body: { jsonrpc: "2.0", error: { code: -32603, message: "Internal" } } } }, ["q"])
    assert.strictEqual(broken.exit, 4)
    assert.include(broken.err, "protocol error (code -32603)")
    assert.notInclude(broken.err, "Internal")
    const server500 = await execute({ callStatus: { status: 500, body: { oops: true } } }, ["q"])
    assert.strictEqual(server500.exit, 4)
    assert.include(server500.err, "HTTP status 500")
  })

  it("exits 130 and ends its session when Ctrl-C comes while the answer's body is being read", async () => {
    const controller = new AbortController()
    const done = await execute({
      searchResponse: (signal) => {
        setTimeout(() => controller.abort(), 20)
        const body = new ReadableStream({
          start: (stream) => {
            signal?.addEventListener("abort", () => stream.error(signal.reason))
          }
        })
        return new Response(body, { status: 200, headers: { "content-type": "application/json" } })
      }
    }, ["q"], { signal: controller.signal })
    assert.strictEqual(done.exit, 130)
    assert.include(done.err, "Interrupted.")
    assert.lengthOf(done.deletes, 1)
  })

  it("gives the names one deadline for all notes, not one each: the rest fall back to the short content ID", async () => {
    const value = answer()
    const notes = [0, 1, 2, 3].map((n) => ({ ...value.notes[0]!, fileIds: [`file-${n}`], topic: `Topic ${n}` }))
    const done = await execute({
      search: async () => ({ structuredContent: { ...value, notes }, content: [], isError: false }),
      object: (id) => `${id}.pdf`,
      objectDelayMs: 40
    }, ["q"], { timeoutMs: 100 })
    assert.strictEqual(done.exit, 0)
    const asked = done.seen.filter((call) => call.tool === "get_object").length
    assert.isBelow(asked, 4)
    assert.include(done.out, "4. Topic 3 sha256:f245…f5f6")
    assert.include(done.out, "1. file-0.pdf — Topic 0")
  })
})

describe("what reaches a terminal", () => {
  it("has control and escape characters removed, newline and tab kept", () => {
    assert.strictEqual(clean("a\u001b[31mred\u001b[0m b"), "ared b")
    assert.strictEqual(clean("x\u001b]0;title\u0007y"), "xy")
    assert.strictEqual(clean("x\u001b]8;;http://e\u001b\\link"), "xlink")
    assert.strictEqual(clean("a\u0000b\u0007c\u007fd\u0085e\u009bf"), "abcdef")
    assert.strictEqual(clean("line\n\tindented"), "line\n\tindented")
    assert.strictEqual(clean("plain Кириллица 😀"), "plain Кириллица 😀")
  })

  it("is removed from a note's text, name, topic and a failure's message in human mode, and left to JSON in --json", async () => {
    const value = answer()
    const hostile = "\u001b]0;pwned\u0007\u001b[2Jtext"
    const note = { ...value.notes[0]!, topic: hostile, units: [{ ...value.notes[0]!.units[0]!, text: hostile }] }
    const poisoned = { ...value, notes: [note] }
    const script = { search: async () => ({ structuredContent: poisoned, content: [], isError: false }), object: () => hostile }
    const human = await execute(script, ["q"])
    assert.notInclude(human.out, "\u001b")
    assert.notInclude(human.out, "\u0007")
    assert.include(human.out, "1. text — text")
    const failing = await execute({ search: async () => ({ isError: true, content: [{ type: "text", text: `bad ${hostile}` }] }) }, ["q"])
    assert.notInclude(failing.err, "\u001b")
    const json = await execute(script, ["--json", "q"])
    assert.deepStrictEqual(JSON.parse(json.out).notes[0].topic, hostile)
  })
})
