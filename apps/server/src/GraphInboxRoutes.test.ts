// The inbox's routes (SPEC-101, GraphInboxRoutes.ts): the door's checks, the answers and their headers, and that the apply goes through
// the checks to `GraphRun`. The service behind is the real `GraphInbox` over a stub of the module's MCP server (fixtures/graph-inbox-stub.mjs).
import { NodeServices } from "@effect/platform-node"
import { ConfigProvider, Effect, Exit, Layer, Scope } from "effect"
import { HttpRouter, HttpServer } from "effect/http"
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { GraphInbox, make, type InboxLaunch } from "./GraphInbox.ts"
import { GraphInboxRoutes } from "./GraphInboxRoutes.ts"

vi.setConfig({ testTimeout: 30_000 })

const stub = new URL("./fixtures/graph-inbox-stub.mjs", import.meta.url).pathname
// @effect-diagnostics-next-line processEnv:off
const hostPath = process.env["PATH"] ?? ""
const digest = "8e4aa3b249b4daa1579baf5c09844bfcc0d55370796979744a3576a8d4240e6b"

let directory: string
let dispose: () => Promise<void>
beforeEach(() => {
  directory = mkdtempSync(join(tmpdir(), "graph-inbox-routes-"))
})
afterEach(async () => {
  await dispose?.()
  rmSync(directory, { recursive: true, force: true })
})

const setup = async (scenario: Record<string, unknown> = {}, over: { running?: boolean } = {}) => {
  const dataDir = join(directory, "data-with-a-private-name")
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
  const scope = await Effect.runPromise(Scope.make())
  const api = await Effect.runPromise(make({
    dataDir, graphDataDir: "", launch, env: { PATH: hostPath },
    status: Effect.succeed(over.running === true ? { available: true, running: { operationId: "run-1" } as any } : { available: true }),
    start: (_id, job) => Effect.sync(() => { started.push(job) })
  }).pipe(Scope.provide(scope)))
  const web = HttpRouter.toWebHandler(
    GraphInboxRoutes.pipe(Layer.provide([
      Layer.succeed(GraphInbox, api), ConfigProvider.layer(ConfigProvider.fromUnknown({})), HttpServer.layerServices, NodeServices.layer
    ])),
    { disableLogger: true }
  )
  dispose = async () => {
    await web.dispose()
    await Effect.runPromise(Scope.close(scope, Exit.void))
  }
  const send = async (method: string, path: string, init: { body?: string; contentType?: string | null } = {}) => {
    const headers: Record<string, string> = { host: "127.0.0.1:8100" }
    if (method === "POST" && init.contentType !== null) headers["content-type"] = init.contentType ?? "application/json"
    const response = await web.handler(new Request(`http://127.0.0.1${path}`, {
      method, headers, ...(method === "POST" ? { body: init.body ?? "{}" } : {})
    }))
    const text = await response.text()
    let json: any
    try { json = JSON.parse(text) } catch { json = undefined }
    return { status: response.status, json, text, headers: response.headers }
  }
  const sent = () => existsSync(dump) ? readFileSync(dump, "utf8").trim().split("\n").map((row) => JSON.parse(row)).filter((row) => row.method === "tools/call").map((row) => row.params) : []
  return { send, started, sent, dataDir }
}

describe("the inbox's reading routes", () => {
  it("answers the view, the count and one entry, with no-store and an operation ID, and no path", async () => {
    const world = await setup({ entries: 3 })
    const answers = [await world.send("GET", "/graph/inbox"), await world.send("GET", "/graph/inbox/summary"), await world.send("GET", "/graph/inbox/entries/P-0001")]
    expect(answers.map((answer) => answer.status)).toEqual([200, 200, 200])
    expect(answers[0]!.json.counts.pending).toBe(3)
    expect(answers[1]!.json).toEqual({ available: true, pending: 3 })
    expect(answers[2]!.json.entry.entry).toBe("P-0001")
    for (const answer of answers) {
      expect(answer.headers.get("cache-control")).toBe("no-store")
      expect(answer.headers.get("x-operation-id")).toMatch(/^[0-9a-f-]{36}$/)
      for (const secret of [world.dataDir, "data-with-a-private-name", directory, "run_id"]) expect(answer.text).not.toContain(secret)
    }
  })

  it("answers 404 for an unknown entry and for a name that is no entry ID, asking the module only for the first", async () => {
    const world = await setup()
    expect((await world.send("GET", "/graph/inbox/entries/P-9999")).status).toBe(404)
    expect((await world.send("GET", "/graph/inbox/entries/..%2Fsecret")).status).toBe(404)
    // Only the first asks the module: one `inbox_show`, which refuses.
    expect(world.sent()).toHaveLength(1)
  })

  it("takes an entry ID as the module does (four digits or more)", async () => {
    const world = await setup()
    expect((await world.send("GET", "/graph/inbox/entries/P-1")).status).toBe(404)
    expect((await world.send("GET", "/graph/inbox/entries/P-1234567")).status).toBe(200)
    expect(world.sent().filter((call: any) => call.name === "inbox_show").map((call: any) => call.arguments.entry)).toEqual(["P-1234567"])
  })

  it("answers the price", async () => {
    const world = await setup()
    const answer = await world.send("GET", "/graph/types/preview")
    expect(answer.status).toBe(200)
    expect(answer.json).toMatchObject({ available: true, digest, route: "direct" })
  })
})

describe("a decision", () => {
  const decide = (world: Awaited<ReturnType<typeof setup>>, body: unknown) => world.send("POST", "/graph/inbox/decision", { body: JSON.stringify(body) })

  it("is recorded as the page's, with the fixed words, and answers the open release", async () => {
    const world = await setup({ accepted: 2 })
    const answer = await decide(world, { entry: "P-0001", action: "accept" })
    expect(answer).toMatchObject({ status: 200, json: { entry: "P-0001", status: "accepted", openRelease: 2 } })
    expect(world.sent()[0]).toEqual({ name: "inbox_accept", arguments: { entry: "P-0001", by: "owner (Inbox page)", basis: "Accepted on the Inbox page" } })
  })

  it("answers a written decision as done, with the open release marked stale, when the follow-up read fails", async () => {
    const answer = await decide(await setup({ badList: true }), { entry: "P-0001", action: "reject" })
    expect(answer).toMatchObject({ status: 200, json: { entry: "P-0001", status: "rejected", openRelease: null, summaryStale: true } })
  })

  it("answers the module's refusal with 409 and graph_busy while a run is in hand", async () => {
    const refused = await decide(await setup({ refuse: true }), { entry: "P-0001", action: "reject" })
    expect(refused).toMatchObject({ status: 409, json: { reason: "entry_not_open", entry: "P-0001" } })
    const busy = await decide(await setup({}, { running: true }), { entry: "P-0001", action: "reject" })
    expect(busy).toMatchObject({ status: 409, json: { reason: "graph_busy" } })
  })

  it("is 415 without a JSON content type, and 400 naming the field for a body that does not fit", async () => {
    const world = await setup()
    expect((await world.send("POST", "/graph/inbox/decision", { contentType: "text/plain" })).status).toBe(415)
    const cases: Array<[unknown, string]> = [
      [{ entry: "P-0001", action: "accept", by: "someone" }, "by"],
      [{ entry: "P-0001", action: "accept", into: "person" }, "into"],
      [{ entry: "P-0001", action: "merge" }, "into"],
      [{ entry: "1", action: "defer" }, "entry"],
      [{ entry: "P-0001", action: "delete" }, "action"],
      [{ entry: "P-0001", action: "accept", name: "x".repeat(201) }, "name"],
      [{ entry: "P-0001", action: "defer", basis: "x".repeat(201) }, "basis"],
      [[], "body"]
    ]
    for (const [body, field] of cases) {
      const answer = await decide(world, body)
      expect(answer.status, JSON.stringify(body)).toBe(400)
      expect(answer.json.field).toBe(field)
    }
    const big = await world.send("POST", "/graph/inbox/decision", { body: JSON.stringify({ entry: "P-0001", action: "defer", basis: "x".repeat(5000) }) })
    expect(big.status).toBe(400)
    expect(world.sent()).toHaveLength(0)
  })
})

describe("the apply", () => {
  const apply = (world: Awaited<ReturnType<typeof setup>>, body: unknown) => world.send("POST", "/graph/types/apply", { body: JSON.stringify(body) })

  it("starts the run for the digest it was shown, as the page's, and answers 202 with the operation ID", async () => {
    const world = await setup()
    const answer = await apply(world, { preview: digest, way: "no_backfill" })
    expect(answer.status).toBe(202)
    expect(answer.headers.get("x-operation-id")).toBe(answer.json.operationId)
    expect(world.started).toEqual([{ kind: "apply", preview: digest, way: "no_backfill", by: "owner (Inbox page)", basis: "Applied on the Inbox page without re-reading" }])
  })

  it("refuses a stale digest, and an over-limit backfill, with 409, and starts nothing", async () => {
    const world = await setup({ backfillCalls: 5 })
    expect(await apply(world, { preview: "f".repeat(64), way: "no_backfill" })).toMatchObject({ status: 409, json: { reason: "preview_stale" } })
    expect(await apply(world, { preview: digest, way: "backfill", maxCalls: 4 })).toMatchObject({ status: 409, json: { reason: "backfill_over_limit" } })
    expect(world.started).toHaveLength(0)
  })

  it("is 409 already_running with the run's ID, and 400 for a body that does not fit", async () => {
    const running = await setup({}, { running: true })
    const refused = await apply(running, { preview: digest, way: "no_backfill" })
    expect(refused).toMatchObject({ status: 409, json: { reason: "already_running", operationId: "run-1" } })
    // The header is this request's own ID, under which its events are logged; the body names the run in hand.
    expect(refused.headers.get("x-operation-id")).toMatch(/^[0-9a-f-]{36}$/)
    expect(refused.headers.get("x-operation-id")).not.toBe("run-1")
    const world = await setup()
    for (const [body, field] of [
      [{ preview: "abc", way: "no_backfill" }, "preview"],
      [{ preview: digest, way: "all" }, "way"],
      [{ preview: digest, way: "backfill" }, "maxCalls"],
      [{ preview: digest, way: "no_backfill", maxCalls: 3 }, "maxCalls"],
      [{ preview: digest, way: "no_backfill", by: "me" }, "by"]
    ] as Array<[unknown, string]>) {
      const answer = await apply(world, body)
      expect(answer.status, JSON.stringify(body)).toBe(400)
      expect(answer.json.field).toBe(field)
    }
    expect(world.started).toHaveLength(0)
  })

  it("answers 502 when the module cannot answer", async () => {
    const world = await setup({ exitAfter: 1 })
    expect(await world.send("GET", "/graph/inbox")).toMatchObject({ status: 502, json: { reason: "graph_failed" } })
  })
})
