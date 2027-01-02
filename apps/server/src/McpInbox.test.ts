// The inbox's MCP tools (SPEC-101, McpInbox.ts) spoken to the way a client does: JSON-RPC over HTTP POST with a session. The inbox behind is the
// real `GraphInbox` over a stub of the module's MCP server (fixtures/graph-inbox-stub.mjs), which replays answers the module itself gave
// (fixtures/graph-inbox.jsonl): so the tools' properties are checked against the module's own (C8), and a call's `by` is the server's.
import { NodeServices } from "@effect/platform-node"
import { Effect, Exit, Layer, Scope } from "effect"
import { McpProtocol, McpServer } from "effect/ai"
import { HttpRouter, HttpServer } from "effect/http"
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { CurrentAsker } from "./Access.ts"
import { GraphInbox, make, type InboxLaunch } from "./GraphInbox.ts"
import { GraphRun } from "./GraphRun.ts"
import * as LocalOnly from "./LocalOnly.ts"
import { InboxToolHandlers, InboxTools, questionOf } from "./McpInbox.ts"

vi.setConfig({ testTimeout: 30_000 })

const stub = new URL("./fixtures/graph-inbox-stub.mjs", import.meta.url).pathname
// @effect-diagnostics-next-line processEnv:off
const hostPath = process.env["PATH"] ?? ""
const digest = "8e4aa3b249b4daa1579baf5c09844bfcc0d55370796979744a3576a8d4240e6b"
const recorded = readFileSync(new URL("./fixtures/graph-inbox.jsonl", import.meta.url), "utf8").trim().split("\n").map((row) => JSON.parse(row))
const moduleTools: Array<{ name: string; inputSchema: { properties: Record<string, { type: string }> } }> = recorded[0].answer.tools

let directory: string
let dispose: () => Promise<void>
beforeEach(() => {
  directory = mkdtempSync(join(tmpdir(), "mcp-inbox-"))
})
afterEach(async () => {
  await dispose?.()
  rmSync(directory, { recursive: true, force: true })
})

interface Options {
  /** What the fake client declares in `initialize`. */
  readonly capabilities?: Record<string, unknown>
  /** The route the run status reports; absent when the pipeline is not ready. */
  readonly route?: "direct" | "harness"
  readonly spendCap?: number
  /** The name of the access key the client comes with. */
  readonly keyName?: string
}

const setup = async (scenario: Record<string, unknown> = {}, running = false, options: Options = {}) => {
  const dataDir = join(directory, "data")
  mkdirSync(join(dataDir, "graph"), { recursive: true })
  writeFileSync(join(dataDir, "graph", "graph.sqlite"), "")
  const main = join(directory, "__main__.py")
  writeFileSync(main, "")
  const dump = join(directory, "dump.jsonl")
  const launch: InboxLaunch = {
    cwd: directory, mainPath: main, pythonPath: directory, limitMs: 20_000, graceMs: 200,
    command: ({ operationId }) => ["node", stub, JSON.stringify({ dump, operationId, ...scenario })]
  }
  const started: Array<unknown> = []
  const status = Effect.succeed({
    available: true, ...(options.route === undefined ? {} : { route: options.route }), ...(options.spendCap === undefined ? {} : { spendCap: options.spendCap }),
    ...(running ? { running: { operationId: "run-1" } as any } : {})
  } as any)
  const scope = await Effect.runPromise(Scope.make())
  const api = await Effect.runPromise(make({
    dataDir, graphDataDir: "", launch, env: { PATH: hostPath }, status,
    start: (_id, job) => Effect.sync(() => { started.push(job) })
  }).pipe(Scope.provide(scope)))
  const web = HttpRouter.toWebHandler(
    Layer.mergeAll(
      McpServer.toolkit(InboxTools),
      McpServer.layerHttp({
        name: "test", version: "0", path: "/mcp", protocols: [McpProtocol.v2025_06_18], allowedOrigins: [], allowSessionTermination: true
      }),
      options.keyName === undefined ? Layer.empty : HttpRouter.middleware(
        Effect.provideService(CurrentAsker, { who: "agent", workspace: "default", name: options.keyName }), { global: true }
      )
    ).pipe(Layer.provide([
      InboxToolHandlers.pipe(Layer.provide([Layer.succeed(GraphInbox, api), Layer.mock(GraphRun)({ status, readStatus: () => status })])),
      LocalOnly.layer, HttpServer.layerServices, NodeServices.layer
    ])),
    { disableLogger: true }
  )
  dispose = async () => {
    await web.dispose()
    await Effect.runPromise(Scope.close(scope, Exit.void))
  }
  let next = 1
  const post = (message: object, session?: string) => web.handler(new Request("http://127.0.0.1/mcp", {
    method: "POST",
    headers: {
      "host": "127.0.0.1:8100", "content-type": "application/json", "accept": "application/json, text/event-stream",
      "mcp-protocol-version": "2025-06-18", ...(session === undefined ? {} : { "mcp-session-id": session })
    },
    body: JSON.stringify({ jsonrpc: "2.0", ...message })
  }))
  const initialized = await post({ id: next++, method: "initialize", params: { protocolVersion: "2025-06-18", capabilities: options.capabilities ?? {}, clientInfo: { name: "test-agent", version: "1" } } })
  const session = initialized.headers.get("mcp-session-id") ?? undefined
  await post({ method: "notifications/initialized" }, session)
  const rpc = async (method: string, params: object) => (await post({ id: next++, method, params }, session)).json() as Promise<any>
  const call = (name: string, args: object) => rpc("tools/call", { name, arguments: args })
  // A call the way a client that can be asked makes it: the answer is a stream, the server's question comes on it, and the client's reply is
  // a POST of its own. `reply` is the person's answer to the question, or undefined for a client that does not answer (the call is then read to its end).
  const asking = async (name: string, args: object, reply: (question: any) => object | undefined) => {
    const id = next++
    const response = await post({ id, method: "tools/call", params: { name, arguments: args } }, session)
    const questions: Array<any> = []
    const text = await (async () => {
      if (!(response.headers.get("content-type") ?? "").includes("text/event-stream")) return response.text()
      const reader = response.body!.getReader()
      const decoder = new TextDecoder()
      let buffered = ""
      let final = ""
      for (;;) {
        const { done, value } = await reader.read()
        if (done) break
        buffered += decoder.decode(value, { stream: true })
        const events = buffered.split("\n\n")
        buffered = events.pop() ?? ""
        for (const event of events) {
          const data = event.split("\n").filter((line) => line.startsWith("data:")).map((line) => line.slice(5).trim()).join("")
          if (data === "") continue
          const message = JSON.parse(data)
          if (message.method === "elicitation/create") {
            questions.push(message.params)
            const answer = reply(message.params)
            if (answer !== undefined) await post({ id: message.id, result: answer } as any, session)
          } else if (message.id === id) final = data
        }
      }
      return final
    })()
    return { reply: JSON.parse(text) as any, questions }
  }
  const sent = () => existsSync(dump) ? readFileSync(dump, "utf8").trim().split("\n").map((row) => JSON.parse(row)).filter((row) => row.method === "tools/call").map((row) => row.params) : []
  return { rpc, call, asking, sent, started }
}

describe("the inbox's MCP tools", () => {
  it("are eleven, strict, with the hints that tell a client which one can spend", async () => {
    const world = await setup()
    const { result } = await world.rpc("tools/list", {})
    const tools = result.tools as Array<any>
    expect(tools.map((tool) => tool.name).sort()).toEqual([
      "graph_run_status", "inbox_accept", "inbox_defer", "inbox_list", "inbox_merge", "inbox_reject", "inbox_reopen", "inbox_show",
      "registry_show", "types_apply", "types_preview"
    ])
    for (const tool of tools) expect(tool.inputSchema.additionalProperties, tool.name).toBe(false)
    const hints = (name: string) => tools.find((tool) => tool.name === name).annotations
    expect(hints("types_apply")).toMatchObject({ readOnlyHint: false, destructiveHint: true, openWorldHint: true })
    expect(hints("inbox_list")).toMatchObject({ readOnlyHint: true, destructiveHint: false })
    expect(tools.find((tool) => tool.name === "types_apply").description).toContain("asks the PERSON")
  })

  it("take the module's own property names and JSON types, minus the ones the server fills", async () => {
    const world = await setup()
    const tools = (await world.rpc("tools/list", {})).result.tools as Array<any>
    const hidden = new Set(["by", "price_in", "price_out", "route"])
    for (const mine of tools) {
      const theirs = moduleTools.find((tool) => tool.name === mine.name)
      if (theirs === undefined) continue
      const typeOf = (schema: any) => schema.type ?? (schema.anyOf ?? schema.oneOf)?.map((each: any) => each.type).sort().join("|")
      const wanted = Object.entries(theirs.inputSchema.properties ?? {}).filter(([key]) => !hidden.has(key))
      for (const [key, property] of wanted) {
        expect(mine.inputSchema.properties?.[key], `${mine.name}.${key}`).toBeDefined()
        expect(typeOf(mine.inputSchema.properties[key]), `${mine.name}.${key}`).toBe(typeOf(property))
      }
      for (const key of Object.keys(mine.inputSchema.properties ?? {})) expect(hidden.has(key) && key !== "route", `${mine.name}.${key}`).toBe(false)
    }
  })

  it("returns a distinct read ID with each status, keeping the active run and never starting a job", async () => {
    const world = await setup({}, true)
    const reads = await Promise.all([world.call("graph_run_status", {}), world.call("graph_run_status", {})])
    const ids = reads.map(({ result }) => {
      expect(result.structuredContent.running.operationId).toBe("run-1")
      expect(result.structuredContent.requestId).toMatch(/^[0-9a-f-]{36}$/)
      return result.structuredContent.requestId
    })
    expect(new Set(ids).size).toBe(2)
    expect(world.started).toEqual([])
  })

  it("read the inbox through the module, with its run_id in the answer", async () => {
    const world = await setup({ entries: 2 })
    const { result } = await world.call("inbox_list", {})
    expect(result.isError).toBeFalsy()
    // Pending and accepted, the default.
    expect(result.structuredContent.entries).toHaveLength(4)
    expect(result.structuredContent.run_id).toEqual(expect.any(String))
  })

  it("relay the earlier readings' counts, the built-in name and the earlier mark as the module gave them", async () => {
    const world = await setup({ entries: 2, shapes: { "P-0002": { notes: 0, instances: 0, notes_ever: 1, instances_ever: 1, builtin: "file" } } })
    const listed = await world.call("inbox_list", {})
    const entry = listed.result.structuredContent.entries.find((each: any) => each.entry === "P-0002")
    expect(entry).toMatchObject({ notes: 0, instances: 0, notes_ever: 1, instances_ever: 1, builtin: "file" })
    const shown = await world.call("inbox_show", { entry: "P-0002" })
    expect(shown.result.structuredContent.examples.every((each: any) => each.earlier === true)).toBe(true)
    const tools = (await world.rpc("tools/list", {})).result.tools as Array<{ name: string; description: string }>
    expect(tools.find((tool) => tool.name === "inbox_list")!.description).toMatch(/notes_ever.*builtin/s)
    expect(tools.find((tool) => tool.name === "inbox_show")!.description).toContain("earlier: true")
  })

  it("record a decision as the agent's, with the client's name and its basis, never a `by` of its own", async () => {
    const world = await setup()
    const done = await world.call("inbox_reject", { entry: "P-0001", basis: "Not a type of ours" })
    expect(done.result.isError).toBeFalsy()
    expect(world.sent()[0]).toEqual({ name: "inbox_reject", arguments: { entry: "P-0001", basis: "Not a type of ours", by: "owner's agent (MCP: test-agent)" } })
    const withBy = await world.call("inbox_reject", { entry: "P-0001", basis: "x", by: "owner (Inbox page)" })
    expect(withBy.error.code).toBe(-32602)
    const noBasis = await world.call("inbox_reject", { entry: "P-0001" })
    expect(noBasis.error.code).toBe(-32602)
    expect(world.sent()).toHaveLength(1)
  })

  it("record a decision under the name of the agent's access key, when it came with one (SPEC-362)", async () => {
    const world = await setup({}, false, { keyName: "Claude Code" })
    await world.call("inbox_reject", { entry: "P-0001", basis: "Not a type of ours" })
    expect(world.sent()[0].arguments.by).toBe("owner's agent (MCP: Claude Code)")
  })

  it("fail with the module's reason, and with graph_busy while a run is in hand", async () => {
    const refused = await (await setup({ refuse: true })).call("inbox_accept", { entry: "P-0001", basis: "x" })
    expect(refused.result.isError).toBe(true)
    expect(JSON.stringify(refused.result)).toContain("entry_not_open")
    const busy = await (await setup({}, true)).call("inbox_accept", { entry: "P-0001", basis: "x" })
    expect(busy.result.isError).toBe(true)
    expect(JSON.stringify(busy.result)).toContain("graph_busy")
  })

  it("ask the module for the route `auto`, not `direct`, when the run status judges none, and for the status's route when it does", async () => {
    const none = await setup()
    await none.call("types_preview", {})
    expect(none.sent()[0]).toEqual({ name: "types_preview", arguments: { route: "auto" } })
    const judged = await setup({}, false, { route: "harness" })
    await judged.call("types_preview", {})
    expect(judged.sent()[0]).toEqual({ name: "types_preview", arguments: { route: "harness" } })
  })

  it("log no free text of the agent: an entry that is no entry ID is `-`, and its decision is logged as the page's is", async () => {
    const lines: Array<string> = []
    const spy = vi.spyOn(process.stderr, "write").mockImplementation((chunk: string | Uint8Array) => { lines.push(...String(chunk).split("\n").filter((line) => line.startsWith("{"))); return true })
    try {
      const world = await setup()
      await world.call("inbox_show", { entry: "Ирина Веснина MARKER-QUOTE" })
      await world.call("inbox_defer", { entry: "P-0001", basis: "MARKER-BASIS" })
    } finally {
      spy.mockRestore()
    }
    const log = lines.join("\n")
    expect(log).not.toContain("Ирина")
    expect(log).not.toContain("MARKER")
    const blocks = lines.map((line) => JSON.parse(line)).filter((record) => String(record.block).startsWith("GRAPH_INBOX_"))
    expect(blocks.filter((record) => record.block === "GRAPH_INBOX_CALLED").map((record) => record.entry)).toEqual(["-", "P-0001"])
    expect(blocks.filter((record) => record.block === "GRAPH_INBOX_DECIDED")).toMatchObject([{ channel: "mcp", entry: "P-0001", action: "defer" }])
  })

  it("refuse a stale digest before anything is asked", async () => {
    const world = await setup({}, false, { capabilities: { elicitation: {} } })
    const asked = await world.asking("types_apply", { preview: "a".repeat(64), way: "no_backfill", basis: "x" }, () => ({ action: "accept", content: { confirm: true } }))
    expect(asked.reply.result.isError).toBe(true)
    expect(JSON.stringify(asked.reply.result)).toContain("preview_stale")
    expect(asked.questions).toHaveLength(0)
    expect(world.started).toEqual([])
  })
})

describe("the apply asks the person first", () => {
  const free = { preview: digest, way: "no_backfill", basis: "Free part only" }
  const costly = { preview: digest, way: "backfill", maxCalls: 5, basis: "Re-read them" }
  const yes = () => ({ action: "accept", content: { confirm: true } })

  it("starts the free way only after the person accepts, with the price and what happens in the question", async () => {
    const world = await setup({}, false, { capabilities: { elicitation: {} } })
    const asked = await world.asking("types_apply", free, yes)
    expect(asked.reply.result.structuredContent.operationId).toMatch(/^[0-9a-f-]{36}$/)
    expect(asked.questions).toHaveLength(1)
    expect(asked.questions[0].message).toContain("costs nothing")
    expect(asked.questions[0].message).toContain("Version 1")
    expect(world.started).toEqual([{ kind: "apply", preview: digest, way: "no_backfill", by: "owner's agent (MCP: test-agent)", basis: "Free part only" }])
  })

  it("says in the question what the cap means: too small for any note, may stop early, or nothing; one note, one minute and one type in the singular", () => {
    const fresh = (costUsd: number | null, spendCap: number, minLeftUsd?: number, notes = 1) => ({
      release: { number: 2, objectTypes: 1, linkClasses: 1 }, fill: { objectsNew: 0, objectsUnsure: 0, objectsMatched: 0, links: 0 },
      backfill: { notes, calls: notes, minutes: 1, costUsd }, spendCap, ...(minLeftUsd === undefined ? {} : { minLeftUsd })
    }) as unknown as Parameters<typeof questionOf>[0]
    // A cap below what one pass needs: no note is read again, whatever the estimate.
    const none = questionOf(fresh(0.05, 0.08, 0.1), "backfill", 1)
    expect(none).toContain("at most $0.08 for this apply")
    expect(none).toContain("The limit ($0.08) is too small to read any note again.")
    expect(none).not.toContain("may stop")
    expect(questionOf(fresh(0.39, 0.08, 0.1, 5), "backfill", 1)).toContain("is too small to read any note again.")
    // A cap above that but below the estimate (or the estimate less one pass): the apply may stop early.
    expect(questionOf(fresh(0.39, 0.2, 0.1, 5), "backfill", 1)).toContain("The limit ($0.20) may stop the apply before all 5 notes are read again.")
    const near = questionOf(fresh(0.45, 0.5, 0.1, 5), "backfill", 1)
    expect(near).toContain("The limit ($0.50) may stop the apply before all 5 notes are read again.")
    expect(questionOf(fresh(0.45, 0.5, 0.1, 1), "backfill", 1)).toContain("may stop the apply before the note is read again.")
    expect(questionOf(fresh(0.2, 0.5, 0.1), "backfill", 1)).not.toContain("The limit")
    expect(questionOf(fresh(null, 0.5, 0.1), "backfill", 1)).not.toContain("The limit")
    // Singular and plural.
    expect(none).toContain("1 new type and 1 link type are added")
    expect(none).toContain("read 1 note again")
    expect(none).toContain("about 1 minute;")
    expect(none).toContain("at most 1 note.")
    // A cap under one cent reads plainly.
    const cent = questionOf(fresh(0.05, 0.005, 0.1), "backfill", 1)
    expect(cent).toContain("less than $0.01 for this apply")
    expect(cent).not.toContain("at most less")
    expect(cent).toContain("The limit (less than $0.01) is too small")
  })

  it("puts the way, the notes, the estimated dollars and the cap of the whole apply into the question for the way that spends", async () => {
    const world = await setup({ backfillCalls: 5 }, false, { capabilities: { elicitation: { form: {} } }, route: "harness", spendCap: 0.5 })
    const asked = await world.asking("types_apply", costly, yes)
    expect(asked.reply.result.structuredContent.operationId).toBeDefined()
    const message = asked.questions[0].message as string
    expect(message).toContain("read 5 notes again")
    expect(message).toMatch(/about \$\d|price is unknown/)
    expect(message).toContain("at most $0.50 for this apply")
    expect(message).not.toContain("too small")      // the module's least left of the cap is 0.10
    expect(message).not.toContain("a note.")
    expect(message).toContain("spends money")
    expect(asked.questions[0].requestedSchema.properties.confirm.type).toBe("boolean")
    expect(world.started).toHaveLength(1)
  })

  it("refuses a re-read as cap_too_small before the person is asked, when the cap is below the least one pass needs", async () => {
    const world = await setup({ backfillCalls: 5 }, false, { capabilities: { elicitation: { form: {} } }, route: "harness", spendCap: 0.08 })
    const asked = await world.asking("types_apply", costly, yes)
    expect(asked.reply.result.isError).toBe(true)
    expect(JSON.stringify(asked.reply.result)).toContain("cap_too_small")
    expect(asked.questions).toHaveLength(0)
    expect(world.started).toHaveLength(0)
    // Without re-reading the cap does not matter.
    const free2 = await setup({ backfillCalls: 5 }, false, { capabilities: { elicitation: { form: {} } }, route: "harness", spendCap: 0.08 })
    const ok = await free2.asking("types_apply", free, yes)
    expect(ok.questions).toHaveLength(1)
    expect(free2.started).toHaveLength(1)
  })

  it.each([
    ["declines", () => ({ action: "decline" }), "person_declined"],
    ["cancels", () => ({ action: "cancel" }), "person_declined"],
    ["accepts with the box unticked", () => ({ action: "accept", content: { confirm: false } }), "person_declined"]
  ])("refuses %s as %s and starts nothing", async (_name, reply, reason) => {
    const world = await setup({}, false, { capabilities: { elicitation: {} } })
    const asked = await world.asking("types_apply", free, reply)
    expect(asked.reply.result.isError).toBe(true)
    expect(JSON.stringify(asked.reply.result)).toContain(reason)
    expect(asked.questions).toHaveLength(1)
    expect(world.started).toEqual([])
  })

  it("refuses person_not_asked, for both ways, when the client did not declare elicitation, and starts nothing", async () => {
    const world = await setup({ backfillCalls: 5 })
    for (const input of [free, costly]) {
      const answered = await world.call("types_apply", input)
      expect(answered.result.isError).toBe(true)
      expect(JSON.stringify(answered.result)).toContain("person_not_asked")
    }
    const urlOnly = await setup({}, false, { capabilities: { elicitation: { url: {} } } })
    expect(JSON.stringify((await urlOnly.call("types_apply", free)).result)).toContain("person_not_asked")
    expect(world.started).toEqual([])
    expect(urlOnly.started).toEqual([])
  })

  it("refuses person_not_asked when the client declared elicitation but its answer is not one", async () => {
    const world = await setup({}, false, { capabilities: { elicitation: {} } })
    const asked = await world.asking("types_apply", free, () => ({ action: "accept", content: { confirm: "yes please" } }))
    expect(asked.reply.result.isError).toBe(true)
    expect(JSON.stringify(asked.reply.result)).toContain("person_not_asked")
    expect(world.started).toEqual([])
  })

  it("refuses an over-limit backfill before it asks, and a run in hand", async () => {
    const world = await setup({ backfillCalls: 5 }, false, { capabilities: { elicitation: {} } })
    const asked = await world.asking("types_apply", { ...costly, maxCalls: 4 }, yes)
    expect(JSON.stringify(asked.reply.result)).toContain("backfill_over_limit")
    expect(asked.questions).toHaveLength(0)
    const busy = await setup({}, true, { capabilities: { elicitation: {} } })
    const refused = await busy.asking("types_apply", free, yes)
    expect(JSON.stringify(refused.reply.result)).toContain("already_running")
    expect(refused.questions).toHaveLength(0)
  })
})
