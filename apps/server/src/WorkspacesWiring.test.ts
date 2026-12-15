// The server's start with its real app, with the two places where it reaches outside replaced: the launcher of the pipeline
// and search children (each call recorded, no process started), and the random numbers of a generated workspace ID.
// (SPEC-102: AC-10's environment as the Pipeline and Search layers pass it on; a generated ID that meets a leftover
// directory.) No child, no model.
import { NodeHttpServer, NodeServices } from "@effect/platform-node"
import { ConfigProvider, Context, Effect, Exit, Layer, Scope } from "effect"
import { HttpServer } from "effect/http"
import { existsSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs"
import { createServer } from "node:http"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { stepEnvironment } from "./PipelineEnvironment.ts"
import { searchChild } from "./Search.ts"
import * as Workspaces from "./Workspaces.ts"

// Every start of a child: whose it is, which child, and the environment it was given.
const launched: Array<{ workspace: string | undefined; child: string; env: NodeJS.ProcessEnv | undefined }> = []
vi.mock("./PipelineProcess.ts", async (importOriginal) => {
  const actual = await importOriginal<typeof import("./PipelineProcess.ts")>()
  return {
    ...actual,
    startPipelineProcess: (options: Parameters<typeof actual.startPipelineProcess>[0]) => {
      launched.push({ workspace: options.workspace, child: options.child?.label ?? "pipeline", env: options.env })
      return actual.disabledPipelineProcess(options.workspace)
    }
  }
})

// The next numbers `randomInt` gives, before it gives random ones again.
const scripted: Array<number> = []
vi.mock("node:crypto", async (importOriginal) => {
  const actual = await importOriginal<typeof import("node:crypto")>()
  return { ...actual, randomInt: (...args: Array<number>) => scripted.shift() ?? (actual.randomInt as (...a: Array<number>) => number)(...args) }
})

vi.setConfig({ testTimeout: 60_000 })

let spy: ReturnType<typeof vi.spyOn>
beforeEach(() => {
  launched.length = 0
  spy = vi.spyOn(process.stderr, "write").mockImplementation(() => true)
})
afterEach(() => {
  spy.mockRestore()
  vi.unstubAllEnvs()
})

const roots: Array<string> = []
const opened: Array<Scope.Closeable> = []
afterEach(async () => {
  for (const scope of opened.splice(0)) await Effect.runPromise(Scope.close(scope, Exit.void))
  for (const root of roots.splice(0)) rmSync(root, { recursive: true, force: true })
})

const entry = (id: string, settings?: Record<string, string>) => ({
  id, name: id.toUpperCase(), created: "2026-12-14T00:00:00.000Z", ...(settings === undefined ? {} : { settings })
})

const startIn = async (root: string, children: boolean) => {
  const scope = await Effect.runPromise(Scope.make())
  opened.push(scope)
  const settings = ConfigProvider.layer(ConfigProvider.fromUnknown({
    DATA_DIR: root, PIPELINE_DISABLED: children ? "false" : "true", SEARCH_DISABLED: children ? "false" : "true"
  }))
  const layer = Workspaces.serve(Workspaces.app, NodeHttpServer.layer(createServer, { host: "127.0.0.1", port: 0 })).pipe(
    Layer.provide(Layer.mergeAll(NodeServices.layer, settings))
  )
  const context = await Effect.runPromise(Layer.buildWithScope(layer, scope))
  return Number(new URL(HttpServer.formatAddress(Context.get(context, HttpServer.HttpServer).address)).port)
}

describe("the children of each workspace", () => {
  it("get the server's environment in the default, and only the shared names and their own settings in another", async () => {
    // The server's own Harness profile and cap, its switch that restricts models, a page model, a test fault, a shared path.
    vi.stubEnv("MEMORY_OS_DSH_PROFILE", "server-profile")
    vi.stubEnv("MEMORY_OS_DSH_PILOT_CAP_USD", "3")
    vi.stubEnv("MEMORY_OS_RESTRICT_MODEL_ACCESS", "1")
    vi.stubEnv("MEMORY_OS_PAGE_MODEL", "some/page-model")
    vi.stubEnv("MEMORY_OS_FAULT", "converter_crash")
    vi.stubEnv("MEMORY_OS_DOCLING_PYTHON", "/opt/docling/bin/python")
    // The default's stores kept elsewhere: another workspace's children must not be pointed at them.
    vi.stubEnv("BLOB_DIR", "/srv/default-blobs")
    vi.stubEnv("GRAPH_DATA_DIR", "/srv/default-graph")
    const root = mkdtempSync(join(tmpdir(), "workspaces-wiring-"))
    roots.push(root)
    for (const id of ["b", "c"]) mkdirSync(join(root, "workspaces", id), { recursive: true })
    writeFileSync(join(root, "workspaces.json"), JSON.stringify({
      version: 1,
      workspaces: [entry("b", { MEMORY_OS_DSH_PROFILE: "own-profile", MEMORY_OS_DSH_PILOT_CAP_USD: "0.25" }), entry("c")]
    }))
    await startIn(root, true)

    const of = (workspace: string) => launched.filter((each) => each.workspace === workspace)
    for (const workspace of ["default", "b", "c"]) {
      expect(of(workspace).map((each) => each.child).sort(), workspace).toEqual(["pipeline", "search"])
    }
    // The default's children: the server's environment itself, as before workspaces.
    for (const each of of("default")) expect(each.env).toBe(process.env)
    const withheld = ["MEMORY_OS_RESTRICT_MODEL_ACCESS", "MEMORY_OS_PAGE_MODEL", "MEMORY_OS_FAULT"]
    for (const each of [...of("b"), ...of("c")]) {
      for (const name of withheld) expect(each.env, `${each.workspace} ${each.child} ${name}`).not.toHaveProperty(name)
      expect(each.env?.["MEMORY_OS_DOCLING_PYTHON"]).toBe("/opt/docling/bin/python")
    }
    for (const each of of("b")) {
      expect(each.env?.["MEMORY_OS_DSH_PROFILE"]).toBe("own-profile")
      expect(each.env?.["MEMORY_OS_DSH_PILOT_CAP_USD"]).toBe("0.25")
    }
    for (const each of of("c")) {
      expect(each.env).not.toHaveProperty("MEMORY_OS_DSH_PROFILE")
      expect(each.env).not.toHaveProperty("MEMORY_OS_DSH_PILOT_CAP_USD")
    }
    // Each other workspace's children see its own directories, and its search child reads its own graph store.
    for (const id of ["b", "c"]) {
      const own = join(root, "workspaces", id)
      for (const each of of(id)) {
        expect(each.env?.["DATA_DIR"], `${id} ${each.child}`).toBe(own)
        expect(each.env?.["BLOB_DIR"], `${id} ${each.child}`).toBe(`${own}/blobs`)
        expect(each.env?.["GRAPH_DATA_DIR"], `${id} ${each.child}`).toBe(`${own}/graph`)
      }
      const search = of(id).find((each) => each.child === "search")!.env!
      const serve = searchChild.environment("serve", search, { configPath: join(own, "models.toml") }).env
      expect(serve["KOS_GRAPH_DATA_DIR"], id).toBe(`${own}/graph`)
    }
    // What the pipeline's service step of `c` would be given, by name.
    const serve = stepEnvironment("serve", of("c").find((each) => each.child === "pipeline")!.env!, {}).names
    for (const name of [...withheld, "MEMORY_OS_DSH_PROFILE", "MEMORY_OS_DSH_PILOT_CAP_USD"]) expect(serve).not.toContain(name)
  })
})

describe("a generated workspace ID", () => {
  it("is generated again when it meets a directory left behind, which stays as it was", async () => {
    const root = mkdtempSync(join(tmpdir(), "workspaces-wiring-"))
    roots.push(root)
    const port = await startIn(root, false)
    mkdirSync(join(root, "workspaces", "aaaaaaaaaa"), { recursive: true })
    writeFileSync(join(root, "workspaces", "aaaaaaaaaa", "left.txt"), "left behind")
    // The first ID generated is `aaaaaaaaaa`.
    scripted.push(...Array.from({ length: 10 }, () => 0))
    const answer = await fetch(`http://127.0.0.1:${port}/workspaces`, {
      method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ name: "Generated" })
    })
    expect(answer.status).toBe(201)
    const made = await answer.json() as { id: string }
    expect(made.id).toMatch(/^[a-z0-9]{10}$/)
    expect(made.id).not.toBe("aaaaaaaaaa")
    expect(scripted).toHaveLength(0)
    expect(existsSync(join(root, "workspaces", "aaaaaaaaaa", "left.txt"))).toBe(true)
    expect(existsSync(join(root, "workspaces", made.id))).toBe(true)
  })
})

describe("the Enrich-again route of each workspace (SPEC-114)", () => {
  it("is served by the default and by every other workspace, each over its own Lake: a file unknown to one is refused there", async () => {
    const root = mkdtempSync(join(tmpdir(), "workspaces-wiring-"))
    roots.push(root)
    mkdirSync(join(root, "workspaces", "b"), { recursive: true })
    writeFileSync(join(root, "workspaces.json"), JSON.stringify({ version: 1, workspaces: [entry("b")] }))
    const port = await startIn(root, false)
    const post = async (path: string) => {
      const response = await fetch(`http://127.0.0.1:${port}${path}`, {
        method: "POST", headers: { "content-type": "application/json" },
        body: JSON.stringify({ fileId: "no-such-file", contentId: `sha256:${"a".repeat(64)}` })
      })
      return { status: response.status, json: await response.json() as { reason?: string }, operation: response.headers.get("x-operation-id") }
    }
    for (const path of ["/processing/enrich-again", "/w/default/processing/enrich-again", "/w/b/processing/enrich-again"]) {
      const answer = await post(path)
      expect([answer.status, answer.json.reason], path).toEqual([404, "unknown_file"])
      expect(answer.operation, path).toMatch(/^[0-9a-f-]{36}$/)
    }
    // No workspace has the ledger yet: a web request never opens one.
    expect(existsSync(join(root, "workspaces", "b", "enrich-again-mcp.sqlite3"))).toBe(false)
  })
})
