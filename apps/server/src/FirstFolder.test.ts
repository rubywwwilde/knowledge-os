// The setup of the owner and the graph that a new, empty library asks for before its first folder (FirstFolder.ts), on the
// app as the server builds it (Workspaces.ts), so that it fails too when the check isn't wired in. The pipeline is on, and
// its `uv` is a program of the test that ends at once: nothing is installed, and no model is asked.
// @effect-diagnostics anyUnknownInErrorContext:off
import { NodeHttpServer, NodeServices } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { ConfigProvider, Context, Effect, Exit, Layer, Scope } from "effect"
import { HttpServer } from "effect/http"
import { chmodSync, existsSync, mkdirSync, mkdtempSync, readdirSync, readFileSync, realpathSync, rmSync, writeFileSync } from "node:fs"
import { createServer } from "node:http"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { DatabaseSync } from "node:sqlite"
import { afterEach, beforeEach, vi } from "vitest"
import * as Workspaces from "./Workspaces.ts"

vi.setConfig({ testTimeout: 60_000 })

const serving: Layer.Layer<HttpServer.HttpServer, unknown, NodeServices.NodeServices> = Workspaces.serve(
  Workspaces.app, NodeHttpServer.layer(createServer, { host: "127.0.0.1", port: 0 })
)

let root: string
let logged: string
let close: (() => Promise<void>) | undefined
beforeEach(() => {
  root = realpathSync(mkdtempSync(join(tmpdir(), "first-folder-")))
  mkdirSync(join(root, "bin"))
  writeFileSync(join(root, "bin", "uv"), "#!/bin/sh\nexit 1\n")
  chmodSync(join(root, "bin", "uv"), 0o755)
  vi.stubEnv("PATH", `${join(root, "bin")}:/usr/bin:/bin`)
  logged = ""
  for (const stream of [process.stderr, process.stdout]) {
    vi.spyOn(stream, "write").mockImplementation((chunk: string | Uint8Array) => { logged += String(chunk); return true })
  }
  vi.spyOn(console, "log").mockImplementation((...parts) => { logged += parts.join(" ") })
})
afterEach(async () => {
  await close?.()
  close = undefined
  vi.restoreAllMocks()
  vi.unstubAllEnvs()
  rmSync(root, { recursive: true, force: true })
})

// The server on the data directory `data`, with what a test asks of it.
const started = async (more: Record<string, string> = {}) => {
  const scope = await Effect.runPromise(Scope.make())
  close = () => Effect.runPromise(Scope.close(scope, Exit.void))
  const config = ConfigProvider.layer(ConfigProvider.fromUnknown({ DATA_DIR: join(root, "data"), SEARCH_DISABLED: "true", PORT: "8456", ...more }))
  const context = await Effect.runPromise(
    Layer.buildWithScope(serving.pipe(Layer.provide(Layer.mergeAll(NodeServices.layer, config))), scope)
  )
  const { address } = Context.get(context, HttpServer.HttpServer)
  const origin = `http://127.0.0.1:${new URL(HttpServer.formatAddress(address)).port}`
  const post = async (path: string, body: unknown, session?: string) => {
    const response = await fetch(origin + path, {
      method: "POST",
      headers: {
        "content-type": "application/json", accept: "application/json, text/event-stream", "mcp-protocol-version": "2025-06-18",
        ...(session === undefined ? {} : { "mcp-session-id": session })
      },
      body: JSON.stringify(body)
    })
    const text = await response.text()
    return { status: response.status, json: text === "" ? undefined : JSON.parse(text), session: response.headers.get("mcp-session-id") ?? undefined }
  }
  // A tool of the library at `base`, as the graph's setup and an agent call it.
  const tool = async (name: string, args: Record<string, unknown>, base = "") => {
    const { session } = await post(`${base}/mcp`, {
      jsonrpc: "2.0", id: 1, method: "initialize", params: { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "test", version: "1" } }
    })
    await post(`${base}/mcp`, { jsonrpc: "2.0", method: "notifications/initialized" }, session)
    const { json } = await post(`${base}/mcp`, { jsonrpc: "2.0", id: 2, method: "tools/call", params: { name, arguments: args } }, session)
    assert.notStrictEqual(json.result.isError, true, JSON.stringify(json.result))
    return json.result.structuredContent
  }
  return { post, tool, add: (path: string, base = "") => post(`${base}/folders`, { path }) }
}

const folder = (name: string, count = 25) => {
  mkdirSync(join(root, name), { recursive: true })
  for (let i = 0; i < count; i++) writeFileSync(join(root, name, `${i}.md`), `${name} ${i}`)
  return join(root, name)
}

// The graph's store as `prepare`, `owner` and `lake mark-test` leave it, open in the graph's own program meanwhile.
const store = (graph: string, has: { readonly owner?: boolean; readonly mark?: string }) => {
  mkdirSync(graph, { recursive: true })
  const db = new DatabaseSync(join(graph, "graph.sqlite"))
  db.exec("PRAGMA journal_mode=WAL; CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL); " +
    "CREATE TABLE IF NOT EXISTS idx_objects (object_id TEXT PRIMARY KEY, name TEXT, owner INTEGER NOT NULL DEFAULT 0)")
  if (has.owner) db.exec("INSERT INTO idx_objects VALUES ('1', 'Dauren Alzhanov', 1)")
  if (has.mark !== undefined) db.prepare("INSERT OR REPLACE INTO meta VALUES ('test_lake_marker', ?)").run(has.mark)
  db.exec("BEGIN IMMEDIATE; INSERT OR REPLACE INTO meta VALUES ('at_work', '1')")
  return db
}

const mark = "01a2bdcd-6ac4-79e0-b64e-7f8550e5468d"
const refusal = (missing: ReadonlyArray<string>, base = "", graph = join(root, "data", "graph")) => ({
  status: 409,
  code: "setup_first",
  message: "Set up the owner and the graph first. This library is new and empty. Set these up before the first folder, so that every file " +
    "is read with them from the start. It takes the four commands of the install guide, \"First start\", step 2. They ask no model and " +
    `cost nothing. Still missing: ${missing.map((each) => `the ${each}`).join(", ")}. Nothing was added.`,
  missing,
  graphFolder: graph,
  mcp: `http://127.0.0.1:8456${base}/mcp`
})
const asRefusal = ({ json, status }: { readonly status: number; readonly json: any }) => ({ status, ...json })
const foldersOf = async (tool: (name: string, args: Record<string, unknown>, base?: string) => Promise<any>, base = "") =>
  (await tool("list_objects", { typeId: "system:folder" }, base)).objects
const filesCome = (tool: (name: string, args: Record<string, unknown>, base?: string) => Promise<any>, count: number, base = "") =>
  vi.waitFor(async () => assert.lengthOf((await tool("list_objects", { typeId: "system:file" }, base)).objects, count), { timeout: 30_000, interval: 200 })

describe("A new, empty library", () => {
  it("takes its first folder once its owner and graph are set up, and records nothing before", async () => {
    const notes = folder("Notes")
    const data = join(root, "data")
    const { add, tool } = await started()
    assert.deepStrictEqual(asRefusal(await add(notes)), refusal(["owner", "graph"]))
    // `prepare` and `owner` only.
    let db = store(join(data, "graph"), { owner: true })
    assert.deepStrictEqual(asRefusal(await add(notes)), refusal(["graph"]))
    // A marking cut off behind its type.
    const { id: typeId } = await tool("create_type", { name: "kos-graph test lake" })
    db.close()
    db = store(join(data, "graph"), { mark })
    assert.deepStrictEqual(asRefusal(await add(notes)), refusal(["graph"]))
    // Nothing is recorded: no object, no entry in the list of folders, no original.
    assert.lengthOf(await foldersOf(tool), 0)
    assert.isFalse(existsSync(join(data, "watched-folders.json")) && readFileSync(join(data, "watched-folders.json"), "utf8").includes(notes))
    assert.lengthOf(readdirSync(join(data, "blobs"), { recursive: true, withFileTypes: true }).filter((each) => each.isFile() && each.name.length === 64), 0)

    await tool("create_object", { name: `test-lake:${mark}`, typeId })
    assert.strictEqual((await add(notes)).status, 200)
    await filesCome(tool, 25)
    db.close()
  })

  it("is asked for its own setup beside a full one, and for a new one when the graph's folder is an earlier library's", async () => {
    const graph = join(root, "earlier-graph")
    const db = store(graph, { owner: true, mark })
    const { add, post, tool } = await started({ GRAPH_DATA_DIR: graph })
    assert.deepStrictEqual(asRefusal(await add(folder("Notes"))), refusal(["graph"], "", graph))
    await tool("create_object", { name: "An invented book" })
    assert.strictEqual((await add(folder("Notes"))).status, 200)
    await filesCome(tool, 25)
    assert.strictEqual((await post("/workspaces", { id: "second", name: "Second" })).status, 201)
    assert.deepStrictEqual(
      asRefusal(await add(folder("Letters"), "/w/second")),
      refusal(["owner", "graph"], "/w/second", join(root, "data", "workspaces", "second", "graph"))
    )
    assert.lengthOf(await foldersOf(tool, "/w/second"), 0)
    db.close()
  })
})

describe("A library that isn't new and empty, or whose graph can't run here", () => {
  it("takes its folders without a setup: with an object in the trash alone, and with a folder in the list", async () => {
    const { add, post, tool } = await started()
    const { id } = await tool("create_object", { name: "An invented book" })
    await tool("trash", { id })
    const added = await add(folder("Notes", 2))
    assert.strictEqual(added.status, 200)
    assert.strictEqual((await add(folder("Letters", 2))).status, 200)
    assert.strictEqual((await post("/folders", { path: join(root, "Notes") })).json.folderId, added.json.folderId)
  })

  it("takes them when the pipeline is off", async () => {
    const { add } = await started({ PIPELINE_DISABLED: "true" })
    assert.strictEqual((await add(folder("Notes", 2))).status, 200)
  })

  it("takes them when the graph's store can't be read, and the log says so", async () => {
    mkdirSync(join(root, "data", "graph"), { recursive: true })
    writeFileSync(join(root, "data", "graph", "graph.sqlite"), "This is no database. ".repeat(400))
    const { add } = await started()
    assert.strictEqual((await add(folder("Notes", 2))).status, 200)
    assert.include(logged, "it isn't known whether the owner and the graph are set up")
    assert.include(logged, "FIRST_FOLDER_SETUP_UNKNOWN")
  })
})
