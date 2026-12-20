// `GET` and `POST /graph/run` (SPEC-069 amendment 32, AC-24 (i), "The routes"): the door's checks, the answers and their headers, and
// that no answer holds a path of the instance. The service behind is the real `GraphRun` over a stub command (fixtures/graph-stub.mjs).
import { NodeServices } from "@effect/platform-node"
import { ConfigProvider, Effect, Exit, Layer, Scope } from "effect"
import { HttpRouter, HttpServer } from "effect/http"
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { GraphRun, make, type GraphLaunch } from "./GraphRun.ts"
import { GraphRunRoutes, maxBody } from "./GraphRunRoutes.ts"

vi.setConfig({ testTimeout: 30_000 })

const stub = new URL("./fixtures/graph-stub.mjs", import.meta.url).pathname
// The stub is a `node` program: the child needs the PATH the tests run with.
// @effect-diagnostics-next-line processEnv:off
const hostPath = process.env["PATH"] ?? ""

let directory: string
let scope: Scope.Closeable
let dispose: () => Promise<void>
let calls: number
let gate: string

const setup = async (over: { check?: GraphLaunch["mainPath"]; extra?: Record<string, string>; noGraph?: boolean } = {}) => {
  const dataDir = join(directory, "data-with-a-private-name")
  mkdirSync(join(dataDir, "graph"), { recursive: true })
  if (over.noGraph !== true) writeFileSync(join(dataDir, "graph", "graph.sqlite"), "")
  const main = join(directory, "module-with-a-private-name", "__main__.py")
  mkdirSync(join(directory, "module-with-a-private-name"))
  writeFileSync(main, "")
  gate = join(directory, "gate")
  calls = 0
  scope = await Effect.runPromise(Scope.make())
  const api = await Effect.runPromise(make({
    dataDir, graphDataDir: "", port: 8100, pipelineDisabled: false,
    availability: Effect.succeed({ state: "ready" }),
    check: Effect.succeed({ row: { state: "configured", keySource: "file", key: "found", egress: "all" }, models: new Set<string>() }),
    env: { PATH: hostPath },
    launch: {
      cwd: directory, mainPath: main, pythonPath: directory, limitMs: 60_000, graceMs: 200,
      command: () => { calls += 1; return ["node", stub, JSON.stringify({ gate })] }
    }
  }).pipe(Scope.provide(scope)))
  const web = HttpRouter.toWebHandler(
    GraphRunRoutes.pipe(Layer.provide([
      Layer.succeed(GraphRun, api), ConfigProvider.layer(ConfigProvider.fromUnknown(over.extra ?? {})), HttpServer.layerServices, NodeServices.layer
    ])),
    { disableLogger: true }
  )
  dispose = async () => {
    writeFileSync(gate, "")
    await web.dispose()
    await Effect.runPromise(Scope.close(scope, Exit.void))
  }
  const send = async (method: string, init: { body?: string | undefined; contentType?: string | null; headers?: Record<string, string> } = {}) => {
    const headers: Record<string, string> = { host: "127.0.0.1:8100", ...init.headers }
    if (init.contentType !== null && method === "POST") headers["content-type"] = init.contentType ?? "application/json"
    const response = await web.handler(new Request("http://127.0.0.1/graph/run", {
      method, headers, ...(method === "POST" ? { body: init.body ?? "{}" } : {})
    }))
    const text = await response.text()
    let json: any
    try { json = JSON.parse(text) } catch { json = undefined }
    return { status: response.status, json, text, headers: response.headers }
  }
  return { send, dataDir, main }
}

beforeEach(() => {
  directory = mkdtempSync(join(tmpdir(), "graph-routes-"))
})
afterEach(async () => {
  await dispose?.()
  rmSync(directory, { recursive: true, force: true })
})

describe("the graph run routes", () => {
  it("answers GET with the status, and POST with 202 and the operation ID, then 409 for the second press, one spawn", async () => {
    const world = await setup()
    const answers = []
    const idle = await world.send("GET")
    answers.push(idle)
    expect(idle.status).toBe(200)
    expect(idle.json).toEqual({ available: true, route: "direct" })
    const first = await world.send("POST")
    answers.push(first)
    expect(first.status).toBe(202)
    expect(first.json.operationId).toMatch(/^[0-9a-f-]{36}$/)
    expect(first.headers.get("x-operation-id")).toBe(first.json.operationId)
    const second = await world.send("POST")
    answers.push(second)
    expect(second.status).toBe(409)
    expect(second.json).toEqual({ reason: "already_running", operationId: first.json.operationId })
    expect(second.headers.get("x-operation-id")).toBe(first.json.operationId)
    expect(first.headers.get("x-request-id")).toBe(first.json.operationId)
    expect(second.headers.get("x-request-id")).not.toBe(first.json.operationId)
    expect(calls).toBe(1)
    const running = await world.send("GET")
    answers.push(running)
    expect(running.json.running.operationId).toBe(first.json.operationId)
    expect(running.json.running.phase).toBe("starting")
    for (const answer of answers) expect(answer.headers.get("cache-control"), answer.text).toBe("no-store")
    for (const answer of answers) expect(answer.headers.get("x-operation-id"), answer.text).toMatch(/^[0-9a-f-]{36}$/)
    for (const answer of answers) expect(answer.headers.get("x-request-id")).toMatch(/^[0-9a-f-]{36}$/)
    expect(new Set(answers.map((answer) => answer.headers.get("x-request-id"))).size).toBe(answers.length)
    // No answer holds the data directory, the models file's path or the module's path.
    for (const answer of answers) {
      for (const secret of [world.dataDir, world.main, "data-with-a-private-name", "module-with-a-private-name", "models.toml", directory]) {
        expect(answer.text).not.toContain(secret)
      }
    }
    writeFileSync(gate, "")
  })

  it("identifies simultaneous starts even when every busy reply names the same holder", async () => {
    const world = await setup()
    const replies = await Promise.all(Array.from({ length: 6 }, () => world.send("POST")))
    expect(calls).toBe(1)
    expect(replies.filter(reply => reply.status === 202)).toHaveLength(1)
    const holder = replies.find(reply => reply.status === 202)!.json.operationId
    const requests = replies.map(reply => reply.headers.get("x-request-id"))
    expect(new Set(requests).size).toBe(replies.length)
    for (const reply of replies) {
      expect(reply.headers.get("x-operation-id")).toBe(holder)
      expect(reply.headers.get("x-request-id")).toMatch(/^[0-9a-f-]{36}$/)
      if (reply.status === 202) expect(reply.headers.get("x-request-id")).toBe(holder)
      else {
        expect(reply.status).toBe(409)
        expect(reply.json).toEqual({ reason: "already_running", operationId: holder })
      }
    }
  })

  it("answers 409 with the availability's reason, and starts nothing", async () => {
    const world = await setup({ noGraph: true })
    const status = await world.send("GET")
    expect(status.json).toEqual({ available: false, reason: "graph_not_set_up", route: "direct" })
    const pressed = await world.send("POST")
    expect(pressed.status).toBe(409)
    expect(pressed.json).toEqual({ reason: "graph_not_set_up" })
    expect(pressed.headers.get("cache-control")).toBe("no-store")
    expect(pressed.headers.get("x-operation-id")).toMatch(/^[0-9a-f-]{36}$/)
    expect(calls).toBe(0)
  })

  it("refuses a Host that is not allowed with 403, for GET and POST, and starts nothing", async () => {
    const world = await setup()
    for (const method of ["GET", "POST"]) {
      const refused = await world.send(method, { headers: { host: "evil.example.com" } })
      expect(refused.status, method).toBe(403)
    }
    const origin = await world.send("POST", { headers: { origin: "http://evil.example.com" } })
    expect(origin.status).toBe(403)
    expect(calls).toBe(0)
  })

  it("allows the one more host name ALLOWED_HOST gives, as every route does", async () => {
    const world = await setup({ extra: { ALLOWED_HOST: "knowledge.example.com" } })
    expect((await world.send("GET", { headers: { host: "knowledge.example.com" } })).status).toBe(200)
    expect((await world.send("GET", { headers: { host: "other.example.com" } })).status).toBe(403)
  })

  it("refuses a body that is not JSON content (415), has a field (400), is not {} (400) or is over 1 KiB (400), and starts nothing", async () => {
    const world = await setup()
    const wrongType = await world.send("POST", { contentType: "text/plain" })
    expect(wrongType.status).toBe(415)
    expect(wrongType.headers.get("x-request-id")).toBe(wrongType.json.operationId)
    expect(wrongType.headers.get("cache-control")).toBe("no-store")
    expect((await world.send("POST", { contentType: null })).status).toBe(415)
    for (const body of ['{"all":true}', '{"operationId":"x"}', "[]", "null", "", "{", "12", '"text"']) {
      const refused = await world.send("POST", { body })
      expect(refused.status, body).toBe(400)
      expect(refused.headers.get("x-request-id")).toBe(refused.json.operationId)
      expect(refused.headers.get("cache-control"), body).toBe("no-store")
      expect(refused.headers.get("x-operation-id"), body).toMatch(/^[0-9a-f-]{36}$/)
    }
    const large = await world.send("POST", { body: JSON.stringify({ pad: "x".repeat(maxBody) }) })
    expect(large.status).toBe(400)
    expect(calls).toBe(0)
    // A JSON content type with a parameter is fine.
    const charset = await world.send("POST", { contentType: "application/json; charset=utf-8" })
    expect(charset.status).toBe(202)
    writeFileSync(gate, "")
  })
})
