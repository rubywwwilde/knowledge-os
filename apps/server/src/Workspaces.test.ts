// Workspaces on one server (SPEC-102): the registry and its checks, the refusals of a start, the dispatcher by address, the
// creation route, and two whole stacks of the real app kept apart, over HTTP, MCP and the sync WebSocket. The pipeline and
// the search are disabled: no child, no model.
// @effect-diagnostics anyUnknownInErrorContext:off
// @effect-diagnostics unstableApiUsage:off
import { NodeCrypto, NodeHttpServer, NodeServices } from "@effect/platform-node"
import { assert, describe, expect, it, vi } from "@effect/vitest"
import { BlobStore } from "./BlobStore.ts"
import { browserReplica, protectedReplica } from "./BrowserReplica.ts"
import * as LakeStore from "@knowledge-os/lake/LakeStore"
import { Objects } from "@knowledge-os/lake/operations"
import { Reads } from "@knowledge-os/lake/queries"
import { webApp } from "@knowledge-os/lake/testing"
import { makeAdapter } from "@livestore/adapter-node"
import { BackendIdMismatchError, UnknownError } from "@livestore/common"
import { EventSequenceNumber } from "@livestore/common/schema"
import { makeWsSync } from "@livestore/sync-cf/client"
import { ConfigProvider, Context, Effect, Exit, Layer, Option, Path, Schema, Scope, Stream } from "effect"
import { HttpRouter, HttpServer, HttpServerRequest, HttpServerResponse } from "effect/http"
import { RpcTest } from "effect/rpc"
import { createHash } from "node:crypto"
import { subscribe, unsubscribe } from "node:diagnostics_channel"
import { mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, statSync, symlinkSync, writeFileSync } from "node:fs"
import { createServer, request as httpRequest } from "node:http"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { DatabaseSync } from "node:sqlite"
import { afterEach, beforeEach, onTestFinished } from "vitest"
import * as DataDir from "./DataDir.ts"
import { GraphRun } from "./GraphRun.ts"
import { PipelineView } from "./PipelineView.ts"
import { SyncHistory } from "./SyncHistory.ts"
import { SyncHandlers, SyncRpcs } from "./SyncServer.ts"
import { updaterState } from "./testing.ts"
import * as FolderWatch from "./FolderWatch.ts"
import { FolderWatches } from "./FolderWatches.ts"
import { CurrentWorkspace, type Workspace } from "./Workspace.ts"
import * as Workspaces from "./Workspaces.ts"

vi.setConfig({ testTimeout: 60_000 })

// ---- The log --------------------------------------------------------------------------------------------------------------

let records: Array<Record<string, unknown>> = []
let spy: ReturnType<typeof vi.spyOn>
beforeEach(() => {
  records = []
  spy = vi.spyOn(process.stderr, "write").mockImplementation((chunk: string | Uint8Array) => {
    for (const line of String(chunk).split("\n")) {
      if (line.startsWith("{")) records.push(JSON.parse(line) as Record<string, unknown>)
    }
    return true
  })
})
afterEach(() => spy.mockRestore())
const blocks = (block: string) => records.filter((record) => record.block === block)

// ---- Directories ---------------------------------------------------------------------------------------------------------

let roots: Array<string> = []
const freshRoot = () => {
  const root = mkdtempSync(join(tmpdir(), "workspaces-"))
  roots.push(root)
  return root
}
afterEach(() => {
  for (const root of roots.splice(0)) rmSync(root, { recursive: true, force: true })
})

// Every entry under `root` with its size, so a test can say nothing changed.
const listing = (root: string): Array<string> =>
  readdirSync(root, { recursive: true, withFileTypes: true })
    .map((entry) => {
      const path = join(entry.parentPath, entry.name)
      return `${path.slice(root.length)}:${entry.isFile() ? statSync(path).size : "dir"}`
    })
    .sort()

const settings = (root: string, more: Record<string, string> = {}) =>
  ConfigProvider.layer(ConfigProvider.fromUnknown({ DATA_DIR: root, PIPELINE_DISABLED: "true", SEARCH_DISABLED: "true", ...more }))

// ---- A light stack: one route that says whose it is, read at request time -----------------------------------------------

class Broken extends Schema.TaggedError<Broken>()("Broken", { message: Schema.String }) {}

let finalized: Array<string> = []
// The workspaces whose request finalizer has run, in order.
let requestsEnded: Array<string> = []
const lightStack = HttpRouter.use(Effect.fnUntraced(function*(router) {
  const workspace = yield* CurrentWorkspace
  yield* Effect.addFinalizer(() => Effect.sync(() => finalized.push(workspace.id)))
  // A workspace that fails after its directory was made, for the route test of a failed creation; one that dies.
  if (workspace.id === "broken") return yield* new Broken({ message: "this stack does not build" })
  if (workspace.id === "defect") return yield* Effect.die(new Error("this stack dies"))
  yield* router.add("GET", "/who", Effect.gen(function*() {
    const current = yield* CurrentWorkspace
    const dataDir = yield* DataDir.dataDir
    const request = yield* HttpServerRequest.HttpServerRequest
    return HttpServerResponse.jsonUnsafe({ id: current.id, storeId: current.storeId, dataDir, url: request.url })
  }))
  // A route that ties a finalizer to its request, as a WebSocket or an MCP stream does.
  yield* router.add("GET", "/finalize", Effect.gen(function*() {
    const current = yield* CurrentWorkspace
    yield* Effect.addFinalizer(() => Effect.sync(() => requestsEnded.push(current.id)))
    return HttpServerResponse.jsonUnsafe({ id: current.id })
  }))
  // Every other page of the workspace, so that an address the dispatcher should refuse can't pass for a page's 404.
  yield* router.add("GET", "/*", Effect.map(CurrentWorkspace, (current) => HttpServerResponse.jsonUnsafe({ page: current.id })))
}))

// ---- The server on a free port ------------------------------------------------------------------------------------------

const listen = NodeHttpServer.layer(createServer, { host: "127.0.0.1", port: 0 })

const opened: Array<Scope.Closeable> = []
afterEach(async () => {
  for (const scope of opened.splice(0)) await Effect.runPromise(Scope.close(scope, Exit.void))
})

// The server of `stack` (the light one or the real app), on a free port, in `root`.
const serving = { light: Workspaces.serve(lightStack, listen), app: Workspaces.serve(Workspaces.app, listen) }
const serveOn = async (which: keyof typeof serving, root: string, more: Record<string, string> = {}) => {
  const scope = await Effect.runPromise(Scope.make())
  opened.push(scope)
  const layer: Layer.Layer<HttpServer.HttpServer, unknown, NodeServices.NodeServices> = serving[which]
  const context = await Effect.runPromise(Layer.buildWithScope(layer.pipe(Layer.provide(Layer.mergeAll(NodeServices.layer, settings(root, more)))), scope))
  const { address } = Context.get(context, HttpServer.HttpServer)
  const port = Number(new URL(HttpServer.formatAddress(address)).port)
  return { port, close: () => Effect.runPromise(Scope.close(scope, Exit.void)) }
}

// A request as sent, with the headers given and the path not normalized (fetch would resolve `..`).
const send = (port: number, method: string, path: string, options: { headers?: Record<string, string>; body?: string } = {}) =>
  new Promise<{ status: number; json: any; text: string }>((resolve, reject) => {
    const outgoing = httpRequest({ host: "127.0.0.1", port, method, path, headers: options.headers ?? {} }, (response) => {
      let text = ""
      response.setEncoding("utf8")
      response.on("data", (chunk: string) => { text += chunk })
      response.on("end", () => {
        let json: unknown
        try { json = JSON.parse(text) } catch { json = undefined }
        resolve({ status: response.statusCode ?? 0, json, text })
      })
    })
    outgoing.on("error", reject)
    if (options.body !== undefined) outgoing.write(options.body)
    outgoing.end()
  })
const create = (port: number, body: unknown, contentType = "application/json") =>
  send(port, "POST", "/workspaces", { headers: { "content-type": contentType }, body: JSON.stringify(body) })

// ---- The registry ---------------------------------------------------------------------------------------------------------

describe("the registry", () => {
  it("takes the IDs and names the spec allows, and no other", () => {
    for (const id of ["a", "0", "project-2026", "a".repeat(32)]) assert.isTrue(Workspaces.isValidId(id), id)
    for (const id of ["default", "w", "-a", "a-", "A", "a/b", "a".repeat(33), "", "a_b", "%61"]) assert.isFalse(Workspaces.isValidId(id), id)
    assert.strictEqual(Workspaces.validName("  Research  "), "Research")
    assert.strictEqual(Workspaces.validName("Проект"), "Проект")
    for (const name of ["", "   ", "x".repeat(81), "a\u0007b", "line\nbreak"]) assert.isUndefined(Workspaces.validName(name), JSON.stringify(name))
    assert.strictEqual(Workspaces.validName("x".repeat(80)), "x".repeat(80))
  })

  it.effect("names why a registry file can't be used", () =>
    Effect.gen(function*() {
      const root = "/data"
      const entry = (more: object = {}) => ({ id: "a", name: "A", created: "2026-12-14T00:00:00.000Z", ...more })
      const file = (workspaces: Array<object>) => JSON.stringify({ version: 1, workspaces })
      const cases: Array<[string, string]> = [
        ["{", "registry_not_json"],
        [JSON.stringify({ version: 2, workspaces: [] }), "registry_version"],
        [JSON.stringify({ version: 1, workspaces: [{ id: "a" }] }), "registry_shape"],
        [file([entry({ id: "Default" })]), "id_invalid"],
        [file([entry({ id: "default" })]), "id_invalid"],
        [file([entry(), entry({ name: "B" })]), "id_duplicate"],
        [file([entry({ name: " A" })]), "name_invalid"],
        [file([entry({ settings: { MEMORY_OS_GRAPH_INTERVAL_MINUTES: 1 } })]), "registry_shape"],
        [file([entry({ settings: { MEMORY_OS_RESTRICT_MODEL_ACCESS: "1" } })]), "setting_unknown"],
        [file([entry({ settings: { MEMORY_OS_DSH_PROFILE: "owner" } })]), "profile_without_cap"],
        [file([entry({ settings: { MEMORY_OS_MENTION_TYPES_FILE: "/data/types.json" } })]), "types_file_outside"],
        [file([entry({ settings: { MEMORY_OS_MENTION_TYPES_FILE: "types.json" } })]), "types_file_outside"],
        [file(Array.from({ length: 21 }, (_, n) => entry({ id: `w${n}` }))), "workspace_limit"]
      ]
      for (const [text, reason] of cases) {
        const failed = yield* Workspaces.parseRegistry(root, text).pipe(Effect.flip)
        assert.strictEqual(failed.reason, reason, text)
      }
      const graph = "MEMORY_OS_GRAPH_INTERVAL_MINUTES"
      const path = yield* Path.Path
      for (const text of ["1", "malformed", "", "1441"]) {
        const entries = yield* Workspaces.parseRegistry(root, file([entry({ settings: { [graph]: text } }), entry({ id: "b" })]))
        const server = { [graph]: "15" }
        const value = (entry?: typeof entries[number]) => Workspaces.workspaceOf(path, root, entry, server, []).env[graph]
        assert.strictEqual(value(), "15")
        assert.strictEqual(value(entries[0]), text)
        assert.isUndefined(value(entries[1]))
      }
      const good = yield* Workspaces.parseRegistry(root, file([entry({
        settings: {
          MEMORY_OS_DSH_PROFILE: "owner", MEMORY_OS_DSH_PILOT_CAP_USD: "0.5",
          MEMORY_OS_MENTION_TYPES_FILE: "/data/workspaces/a/types.json"
        }
      })]))
      assert.deepStrictEqual(good.map((each) => each.id), ["a"])
    }).pipe(Effect.provide(Path.layer)))
})

// ---- A start that refuses (AC-13) ----------------------------------------------------------------------------------------

describe("a start with a broken registry or a shared store", () => {
  const entry = (id: string, more: object = {}) => ({ id, name: id.toUpperCase(), created: "2026-12-14T00:00:00.000Z", ...more })
  const cases: Array<{ name: string; reason: string; setup: (root: string) => Record<string, string> | void }> = [
    { name: "bad JSON", reason: "registry_not_json", setup: (root) => writeFileSync(join(root, "workspaces.json"), "{ not json") },
    {
      name: "a duplicate ID", reason: "id_duplicate", setup: (root) => {
        mkdirSync(join(root, "workspaces", "a"), { recursive: true })
        writeFileSync(join(root, "workspaces.json"), JSON.stringify({ version: 1, workspaces: [entry("a"), entry("a")] }))
      }
    },
    {
      name: "a settings name outside the list", reason: "setting_unknown", setup: (root) => {
        mkdirSync(join(root, "workspaces", "a"), { recursive: true })
        writeFileSync(join(root, "workspaces.json"), JSON.stringify({ version: 1, workspaces: [entry("a", { settings: { MEMORY_OS_FAULT: "x" } })] }))
      }
    },
    {
      name: "a profile without a cap", reason: "profile_without_cap", setup: (root) => {
        mkdirSync(join(root, "workspaces", "a"), { recursive: true })
        writeFileSync(join(root, "workspaces.json"), JSON.stringify({ version: 1, workspaces: [entry("a", { settings: { MEMORY_OS_DSH_PROFILE: "owner" } })] }))
      }
    },
    {
      name: "a missing workspace directory", reason: "directory_missing", setup: (root) => {
        writeFileSync(join(root, "workspaces.json"), JSON.stringify({ version: 1, workspaces: [entry("a")] }))
      }
    },
    { name: "BLOB_DIR inside <root>/workspaces/", reason: "blob_dir_inside_workspaces", setup: (root) => ({ BLOB_DIR: join(root, "workspaces", "blobs") }) },
    {
      name: "GRAPH_DATA_DIR inside <root>/workspaces/", reason: "graph_data_dir_inside_workspaces",
      setup: (root) => ({ GRAPH_DATA_DIR: join(root, "workspaces", "graph") })
    }
  ]
  for (const each of cases) {
    it(`stops before it listens, on ${each.name}, and changes nothing`, async () => {
      const root = freshRoot()
      const more = each.setup(root) ?? {}
      const before = listing(root)
      let listened = false
      const watchedListen = Layer.unwrap(Effect.sync(() => {
        listened = true
        return listen
      }))
      const exit = await Effect.runPromiseExit(Layer.build(Workspaces.serve(lightStack, watchedListen)).pipe(
        Effect.scoped,
        Effect.provide(Layer.mergeAll(NodeServices.layer, settings(root, more)))
      ))
      assert.isTrue(Exit.isFailure(exit))
      const failure = Exit.isFailure(exit) ? Option.getOrUndefined(Exit.findErrorOption(exit)) : undefined
      assert.instanceOf(failure, Workspaces.WorkspacesInvalid)
      assert.strictEqual((failure as Workspaces.WorkspacesInvalid).reason, each.reason)
      assert.isFalse(listened)
      assert.deepStrictEqual(blocks("WORKSPACES_INVALID").map((record) => record.reason), [each.reason])
      assert.deepStrictEqual(listing(root), before)
    })
  }

  for (const place of ["default", "registered"] as const) {
    for (const marker of [".kwiz-stamp", ".kwiz-setup.json", "blobs/.kwiz-stamp", "graph/.kwiz-stamp"]) {
      it(`refuses ${marker} in a ${place} store before opening even an unmarked sibling`, async () => {
        const root = freshRoot()
        const second = join(root, "workspaces", "second")
        const target = place === "default" ? root : second
        for (const dir of ["uploads", "blobs/incoming", "graph"]) mkdirSync(join(target, dir), { recursive: true })
        for (const id of ["first", "second"]) mkdirSync(join(root, "workspaces", id), { recursive: true })
        const registry = { version: 1, workspaces: [entry("first"), entry("second")] }
        writeFileSync(join(root, "workspaces.json"), JSON.stringify(registry))
        writeFileSync(join(target, marker), "private-state")
        writeFileSync(join(target, "uploads", "sentinel"), "keep upload")
        writeFileSync(join(target, "blobs", "incoming", "sentinel"), "keep blob")
        const before = listing(root)
        let entered = false
        const stack = Layer.unwrap(Effect.sync(() => {
          entered = true
          return lightStack
        }))
        const exit = await Effect.runPromiseExit(Workspaces.start(stack).pipe(
          Effect.scoped,
          Effect.provide(Layer.mergeAll(NodeServices.layer, settings(root)))
        ))
        assert.isTrue(Exit.isFailure(exit))
        assert.isFalse(entered)
        assert.deepStrictEqual(listing(root), before)
        assert.lengthOf(blocks("KWIZ_SETUP"), 1)
        assert.deepInclude(blocks("KWIZ_SETUP")[0], { outcome: "refused", reason: "profile_required" })
        assert.notInclude(JSON.stringify(records), root)
        assert.notInclude(JSON.stringify(records), "private-state")
        assert.deepStrictEqual(blocks("WORKSPACE_STARTED"), [])
      })
    }
  }

  for (const [setting, reason] of [
    ["BLOB_DIR", "blob_dir_inside_workspaces"],
    ["GRAPH_DATA_DIR", "graph_data_dir_inside_workspaces"]
  ] as const) {
    it(`checks the effective ${setting} before opening a workspace when a parent step follows a link`, async () => {
      const root = freshRoot()
      const parent = freshRoot()
      const outside = join(parent, "outside")
      const other = join(parent, "other")
      const foreign = join(root, "workspaces", "w", "blobs")
      const allowed = join(parent, "allowed")
      for (const dir of [outside, join(other, "child"), join(other, "blobs"), join(foreign, "incoming"), allowed]) {
        mkdirSync(dir, { recursive: true })
      }
      // The filesystem follows old before going up to other. BlobStore resolves
      // the parent step first and opens a sibling of old in outside.
      symlinkSync(join(other, "child"), join(outside, "old"), "dir")
      symlinkSync(foreign, join(outside, "blobs"), "dir")
      symlinkSync(allowed, join(outside, "safe"), "dir")
      const marker = join(foreign, "incoming", "control")
      writeFileSync(marker, "untouched")
      let opened = false
      const stack = Layer.unwrap(Effect.sync(() => {
        opened = true
        return BlobStore.layerConfig
      }))
      const start = (name: string) => Effect.runPromiseExit(Workspaces.start(stack).pipe(
        Effect.scoped,
        Effect.provide(Layer.mergeAll(NodeServices.layer, settings(root, { [setting]: outside + "/old/../" + name })))
      ))
      const before = listing(root)
      const refused = await start("blobs")
      assert.isTrue(Exit.isFailure(refused))
      assert.isFalse(opened)
      assert.deepStrictEqual(blocks("WORKSPACES_INVALID").map((record) => record.reason), [reason])
      assert.deepStrictEqual(blocks("WORKSPACE_STARTED"), [])
      assert.deepStrictEqual(listing(root), before)
      assert.isTrue(Exit.isSuccess(await start("safe")))
      assert.isTrue(opened)
      if (setting === "BLOB_DIR") assert.isTrue(statSync(join(allowed, "incoming")).isDirectory())
      assert.strictEqual(readFileSync(marker, "utf8"), "untouched")
    })
  }

  for (const scenario of ["existing", "future suffix", "relative target", "trailing slash", "reserved root", "blob takes precedence"]) {
    it(`checks the original graph directory before building any stack: ${scenario}`, async () => {
      const root = freshRoot()
      const outside = join(root, "outside")
      const reserved = join(root, "workspaces")
      const other = join(reserved, "other")
      const marker = join(other, "incoming", "marker")
      for (const dir of [join(other, "child"), join(other, "graph"), join(other, "incoming"), join(outside, "graph")]) {
        mkdirSync(dir, { recursive: true })
      }
      writeFileSync(marker, "unchanged")
      symlinkSync(join(other, "child"), join(outside, "old"), "dir")
      symlinkSync("../workspaces/other/absent", join(outside, "alias"), "dir")
      const graph = scenario === "relative target" ? outside + "/alias/graph" :
        scenario === "trailing slash" ? outside + "/alias/" :
        scenario === "future suffix" ? outside + "/old/../missing/graph" :
        scenario === "reserved root" ? outside + "/old/../.." : outside + "/old/../graph"
      const blobFirst = scenario === "blob takes precedence"
      const vars = { GRAPH_DATA_DIR: graph, ...(blobFirst ? { BLOB_DIR: other } : {}) }
      const before = listing(root)
      let entered = false
      const stack = Layer.unwrap(Effect.sync(() => {
        entered = true
        return lightStack
      }))
      const exit = await Effect.runPromiseExit(Workspaces.start(stack).pipe(
        Effect.scoped,
        Effect.provide(Layer.mergeAll(NodeServices.layer, settings(root, vars)))
      ))
      assert.isTrue(Exit.isFailure(exit))
      assert.isFalse(entered)
      assert.deepStrictEqual(blocks("WORKSPACE_STARTED"), [])
      const refused = blocks("WORKSPACES_INVALID")
      assert.lengthOf(refused, 1)
      assert.deepInclude(refused[0], {
        reason: blobFirst ? "blob_dir_inside_workspaces" : "graph_data_dir_inside_workspaces", workspace: "default"
      })
      const checks = blocks("GRAPH_DIRECTORY_CHECK")
      assert.lengthOf(checks, blobFirst ? 0 : 1)
      if (!blobFirst) {
        assert.match(String(checks[0]!.operation_id), /^[0-9a-f-]{36}$/)
        assert.deepInclude(checks[0], { operation_id: refused[0]!.operation_id, workspace: "default", outcome: "blocked" })
        assert.isBelow(records.indexOf(checks[0]!), records.indexOf(refused[0]!))
      }
      assert.notInclude(JSON.stringify(records), root)
      assert.deepStrictEqual(listing(root), before)
      assert.strictEqual(readFileSync(marker, "utf8"), "unchanged")
    })
  }

  for (const mode of ["relative link", "linked parent"]) {
    for (const target of ["workspaces", "workspaces/w/graph", "workspaces-peer/w/graph"]) {
      it(`checks the future reserved directory through a ${mode}: ${target}`, async () => {
        const layout = freshRoot()
        const root = join(layout, "data")
        const outside = join(layout, "outside")
        mkdirSync(join(root, "child"), { recursive: true })
        mkdirSync(outside)
        symlinkSync("../data/" + target, join(outside, "alias"), "dir")
        symlinkSync(join(root, "child"), join(outside, "old"), "dir")
        const graph = mode === "relative link" ? outside + "/alias" : outside + "/old/../" + target
        const before = listing(layout)
        let entered = false
        const stack = Layer.unwrap(Effect.sync(() => {
          entered = true
          return lightStack
        }))
        const exit = await Effect.runPromiseExit(Workspaces.start(stack).pipe(
          Effect.scoped,
          Effect.provide(Layer.mergeAll(NodeServices.layer, settings(root, { GRAPH_DATA_DIR: graph })))
        ))
        const allowed = target.startsWith("workspaces-peer/")
        assert.strictEqual(Exit.isSuccess(exit), allowed)
        assert.strictEqual(entered, allowed)
        assert.deepStrictEqual(listing(layout), before)
        const checks = blocks("GRAPH_DIRECTORY_CHECK")
        assert.lengthOf(checks, 1)
        assert.deepInclude(checks[0], { workspace: "default", outcome: allowed ? "clear" : "blocked" })
        const terminal = blocks(allowed ? "WORKSPACE_STARTED" : "WORKSPACES_INVALID")
        assert.lengthOf(terminal, 1)
        assert.strictEqual(terminal[0]!.operation_id, checks[0]!.operation_id)
        if (!allowed) assert.strictEqual(terminal[0]!.reason, "graph_data_dir_inside_workspaces")
      })
    }
  }

  for (const mode of ["direct", "relative link", "linked parent", "normalized only"]) {
    for (const target of ["Workspaces", "wOrKsPaCeS/w/future", "Workspaces-peer/w/future"]) {
      it(`checks the volume's spelling of a future reserved directory via ${mode}: ${target}`, async () => {
        const layout = freshRoot()
        // Numeric names require looking beyond the immediate parent for evidence of case handling.
        const root = join(layout, "771", "005")
        const outside = join(layout, "outside")
        mkdirSync(join(root, "child"), { recursive: true })
        mkdirSync(join(outside, "child"), { recursive: true })
        symlinkSync("../771/005/" + target, join(outside, "alias"), "dir")
        symlinkSync(join(root, "child"), join(outside, "old"), "dir")
        symlinkSync(join(outside, "child"), join(root, "old"), "dir")
        const graph = mode === "direct" ? join(root, target) :
          mode === "relative link" ? outside + "/alias" :
          mode === "linked parent" ? outside + "/old/../" + target : root + "/old/../" + target
        const lower = statSync(outside, { bigint: true })
        const upper = statSync(join(layout, "OUTSIDE"), { bigint: true, throwIfNoEntry: false })
        const same = upper?.dev === lower.dev && upper.ino === lower.ino
        const allowed = !same || target.startsWith("Workspaces-peer/")
        const before = listing(layout)
        let entered = false
        const stack = Layer.unwrap(Effect.sync(() => {
          entered = true
          return lightStack
        }))
        const exit = await Effect.runPromiseExit(Workspaces.start(stack).pipe(
          Effect.scoped,
          Effect.provide(Layer.mergeAll(NodeServices.layer, settings(root, { GRAPH_DATA_DIR: graph })))
        ))
        assert.strictEqual(Exit.isSuccess(exit), allowed)
        assert.strictEqual(entered, allowed)
        assert.deepStrictEqual(listing(layout), before)
        const checks = blocks("GRAPH_DIRECTORY_CHECK")
        assert.lengthOf(checks, 1)
        assert.deepInclude(checks[0], { workspace: "default", outcome: allowed ? "clear" : "blocked" })
        const terminal = blocks(allowed ? "WORKSPACE_STARTED" : "WORKSPACES_INVALID")
        assert.lengthOf(terminal, 1)
        assert.strictEqual(terminal[0]!.operation_id, checks[0]!.operation_id)
        if (!allowed) assert.strictEqual(terminal[0]!.reason, "graph_data_dir_inside_workspaces")
      })
    }
  }

  it("preserves an earlier registry refusal when only the original graph spelling conflicts", async () => {
    const root = freshRoot()
    mkdirSync(join(root, "workspaces", "other", "child"), { recursive: true })
    symlinkSync(join(root, "workspaces", "other", "child"), join(root, "old"), "dir")
    writeFileSync(join(root, "workspaces.json"), "{")
    const exit = await Effect.runPromiseExit(Workspaces.start(lightStack).pipe(
      Effect.scoped,
      Effect.provide(Layer.mergeAll(NodeServices.layer, settings(root, { GRAPH_DATA_DIR: root + "/old/../graph" })))
    ))
    assert.isTrue(Exit.isFailure(exit))
    assert.deepStrictEqual(blocks("WORKSPACES_INVALID").map((row) => row.reason), ["registry_not_json"])
  })

  for (const scenario of ["distinct", "sibling", "parent", "blob", "unset", "empty", "relative"]) {
    it(`allows a disjoint graph directory on a two-workspace start: ${scenario}`, async () => {
      const root = freshRoot()
      const other = join(root, "workspaces", "other")
      const outside = join(root, "outside")
      for (const dir of [join(other, "child"), join(root, "safe", "child"), join(root, "safe", "graph"), join(outside, "graph")]) {
        mkdirSync(dir, { recursive: true })
      }
      writeFileSync(join(root, "workspaces.json"), JSON.stringify({ version: 1, workspaces: [entry("other")] }))
      symlinkSync(join(scenario === "blob" ? other : join(root, "safe"), "child"), join(outside, "old"), "dir")
      const compound = outside + "/old/../graph"
      const vars: Record<string, string> = {}
      if (scenario === "blob") vars.BLOB_DIR = compound
      else if (scenario !== "unset") vars.GRAPH_DATA_DIR = scenario === "distinct" ? compound :
        scenario === "sibling" ? join(root, "workspaces-extra", "graph") :
        scenario === "parent" ? root : scenario === "empty" ? "" : "relative"
      const before = listing(root)
      await Effect.runPromise(Workspaces.start(lightStack).pipe(
        Effect.scoped,
        Effect.provide(Layer.mergeAll(NodeServices.layer, settings(root, vars)))
      ))
      const checks = blocks("GRAPH_DIRECTORY_CHECK")
      const starts = blocks("WORKSPACE_STARTED")
      assert.sameMembers(starts.map((row) => row.workspace), ["default", "other"])
      assert.deepStrictEqual(blocks("WORKSPACES_INVALID"), [])
      if (["distinct", "sibling", "parent"].includes(scenario)) {
        assert.lengthOf(checks, 1)
        assert.deepInclude(checks[0], { workspace: "default", outcome: "clear" })
        assert.match(String(checks[0]!.operation_id), /^[0-9a-f-]{36}$/)
        for (const row of starts) {
          assert.strictEqual(row.operation_id, checks[0]!.operation_id)
          assert.isBelow(records.indexOf(checks[0]!), records.indexOf(row))
        }
      } else assert.lengthOf(checks, 0)
      assert.notInclude(JSON.stringify(records), root)
      assert.deepStrictEqual(listing(root), before)
    })
  }

  it("stops before it listens when a workspace's stack dies as it is built, and says which", async () => {
    const root = freshRoot()
    mkdirSync(join(root, "workspaces", "defect"), { recursive: true })
    writeFileSync(join(root, "workspaces.json"), JSON.stringify({ version: 1, workspaces: [entry("defect")] }))
    let listened = false
    const watchedListen = Layer.unwrap(Effect.sync(() => {
      listened = true
      return listen
    }))
    const exit = await Effect.runPromiseExit(Layer.build(Workspaces.serve(lightStack, watchedListen)).pipe(
      Effect.scoped,
      Effect.provide(Layer.mergeAll(NodeServices.layer, settings(root)))
    ))
    assert.isTrue(Exit.isFailure(exit))
    assert.isFalse(listened)
    assert.deepStrictEqual(blocks("WORKSPACES_INVALID").map((record) => [record.reason, record.workspace]), [["build_failed", "defect"]])
  })

  it("refuses a setting value the pipeline would not take, and a types file that leads outside by a link", async () => {
    const values: Array<Record<string, string>> = [
      { MEMORY_OS_DSH_PROFILE: "owner", MEMORY_OS_DSH_PILOT_CAP_USD: "abc" },
      { MEMORY_OS_DSH_PROFILE: "owner", MEMORY_OS_DSH_PILOT_CAP_USD: "0.00" },
      { MEMORY_OS_DSH_PROFILE: "owner", MEMORY_OS_DSH_PILOT_CAP_USD: "" },
      { MEMORY_OS_DSH_PROFILE: "", MEMORY_OS_DSH_PILOT_CAP_USD: "1" },
      { MEMORY_OS_DSH_OWNER_DIAGNOSTICS_DAYS: "0" },
      { MEMORY_OS_DSH_OWNER_DIAGNOSTICS_DAYS: "8" },
      { MEMORY_OS_HARNESS_NOTE_FORMAT: "3" }
    ]
    for (const settings of values) {
      const failed = await Effect.runPromise(Workspaces.parseRegistry("/data", JSON.stringify({ version: 1, workspaces: [entry("a", { settings })] })).pipe(
        Effect.flip,
        Effect.provide(Path.layer)
      ))
      assert.strictEqual(failed.reason, "setting_invalid", JSON.stringify(settings))
    }
    const taken = await Effect.runPromise(Workspaces.parseRegistry("/data", JSON.stringify({ version: 1, workspaces: [entry("a", {
      settings: { MEMORY_OS_DSH_PROFILE: "owner", MEMORY_OS_DSH_PILOT_CAP_USD: ".5", MEMORY_OS_DSH_OWNER_DIAGNOSTICS_DAYS: "7", MEMORY_OS_HARNESS_NOTE_FORMAT: "2" }
    })] })).pipe(Effect.provide(Path.layer)))
    assert.lengthOf(taken, 1)

    // A link inside the workspace's directory to a file outside it.
    const root = freshRoot()
    const outside = join(freshRoot(), "types.json")
    writeFileSync(outside, "{}")
    mkdirSync(join(root, "workspaces", "a"), { recursive: true })
    symlinkSync(outside, join(root, "workspaces", "a", "types.json"))
    writeFileSync(join(root, "workspaces.json"), JSON.stringify({ version: 1, workspaces: [entry("a", {
      settings: { MEMORY_OS_MENTION_TYPES_FILE: join(root, "workspaces", "a", "types.json") }
    })] }))
    const exit = await Effect.runPromiseExit(Layer.build(Workspaces.serve(lightStack, listen)).pipe(
      Effect.scoped,
      Effect.provide(Layer.mergeAll(NodeServices.layer, settings(root)))
    ))
    assert.isTrue(Exit.isFailure(exit))
    assert.deepStrictEqual(blocks("WORKSPACES_INVALID").map((record) => record.reason), ["types_file_outside"])
  })
})

// ---- The dispatcher and the creation route, on a light stack (AC-4) ----------------------------------------------------

describe("addresses and the creation route", () => {
  it("serves the default unprefixed and at /w/default/, another workspace under /w/<id>/ with its own context", async () => {
    const root = freshRoot()
    const { port } = await serveOn("light", root)
    // Nothing of the registry exists until a workspace is created.
    assert.deepStrictEqual(listing(root), [])
    assert.deepInclude((await send(port, "GET", "/who")).json, { id: "default", dataDir: root, url: "/who", storeId: LakeStore.firstSpaceId })
    assert.deepInclude((await send(port, "GET", "/w/default/who?x=1")).json, { id: "default", url: "/who?x=1" })

    const made = await create(port, { name: "  Research ", id: "a" })
    assert.strictEqual(made.status, 201)
    assert.deepStrictEqual(made.json, { id: "a", name: "Research", address: "/w/a/", mcp: "/w/a/mcp" })
    assert.strictEqual(statSync(join(root, "workspaces", "a")).mode & 0o777, 0o700)
    // The handler runs in the workspace's context: its own ID and store, its data directory read through Config.
    assert.deepStrictEqual((await send(port, "GET", "/w/a/who?q=2")).json, {
      id: "a", storeId: "workspace-a", dataDir: join(root, "workspaces", "a"), url: "/who?q=2"
    })
    const generated = await create(port, { name: "Second" })
    assert.strictEqual(generated.status, 201)
    assert.match(generated.json.id, /^[a-z0-9]{10}$/)

    const listed = await send(port, "GET", "/workspaces")
    assert.deepStrictEqual(listed.json, {
      workspaces: [
        { id: "default", name: "Knowledge OS", default: true, address: "/", fileVersions: true, mcp: "/mcp" },
        { id: "a", name: "Research", default: false, address: "/w/a/", fileVersions: true, mcp: "/w/a/mcp" },
        { id: generated.json.id, name: "Second", default: false, address: `/w/${generated.json.id}/`, fileVersions: true, mcp: `/w/${generated.json.id}/mcp` }
      ]
    })
    const registry = JSON.parse(readFileSync(join(root, "workspaces.json"), "utf8"))
    assert.strictEqual(registry.version, 1)
    assert.deepStrictEqual(registry.workspaces.map((each: { id: string }) => each.id), ["a", generated.json.id])
    assert.deepStrictEqual(blocks("WORKSPACE_CREATED").map((record) => record.workspace), ["a", generated.json.id])
    assert.deepStrictEqual(blocks("WORKSPACE_STARTED").map((record) => [record.workspace, record.default]), [
      ["default", true], ["a", false], [generated.json.id, false]
    ])
    // No line holds a workspace's name.
    assert.notInclude(JSON.stringify(records), "Research")
  })

  it("ends each request's scope with its response, for the default and for another workspace", async () => {
    const root = freshRoot()
    const { port } = await serveOn("light", root)
    assert.strictEqual((await create(port, { name: "A", id: "a" })).status, 201)
    requestsEnded = []
    for (const [path, id] of [["/finalize", "default"], ["/w/a/finalize", "a"], ["/w/default/finalize", "default"]] as const) {
      const before = requestsEnded.length
      assert.strictEqual((await send(port, "GET", path)).json.id, id)
      // The server stays up: only the request's own scope can have run the finalizer.
      await until(async () => requestsEnded.length === before + 1, `the finalizer of ${path}`, 2_000)
      assert.strictEqual(requestsEnded.at(-1), id)
    }
  })

  it("answers 404 at /w and under /workspaces/, never a page of the default", async () => {
    const root = freshRoot()
    const { port } = await serveOn("light", root)
    assert.deepStrictEqual((await send(port, "GET", "/anything")).json, { page: "default" })
    for (const path of ["/w", "/w?x=1", "/workspaces/", "/workspaces/a", "/workspaces/a?x=1"]) {
      const answer = await send(port, "GET", path)
      assert.strictEqual(answer.status, 404, path)
      assert.notProperty(answer.json ?? {}, "page", path)
    }
  })

  it("gives a browser the web app's page with 404 for a workspace that is not there, and other callers JSON", async () => {
    const root = freshRoot()
    const web = freshRoot()
    writeFileSync(join(web, "index.html"), "<!doctype html><title>the app</title>")
    const html = { accept: "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8" }
    const { port } = await serveOn("light", root, { WEB_DIR: web })
    for (const path of ["/w/nope/", "/w/nope/library", "/w"]) {
      const page = await send(port, "GET", path, { headers: html })
      assert.strictEqual(page.status, 404, path)
      assert.strictEqual(page.text, "<!doctype html><title>the app</title>", path)
    }
    const api = await send(port, "GET", "/w/nope/", { headers: { accept: "application/json" } })
    assert.strictEqual(api.status, 404)
    assert.isString(api.json.message)
    assert.isString((await send(port, "POST", "/w/nope/files", { headers: html })).json.message)
    // A server without the web app answers JSON to a browser too.
    const bare = await serveOn("light", freshRoot())
    assert.isString((await send(bare.port, "GET", "/w/nope/", { headers: html })).json.message)
  })

  it("answers 404 to an address that is not a registered ID, and 403 to a foreign caller before the lookup", async () => {
    const root = freshRoot()
    const { port } = await serveOn("light", root)
    assert.strictEqual((await create(port, { name: "A", id: "a" })).status, 201)
    for (const path of ["/w/nope/who", "/w/%61/who", "/w/../who", "/w/Default/", "/w/a%2Fb/", "/w//who"]) {
      const answer = await send(port, "GET", path)
      assert.strictEqual(answer.status, 404, path)
      assert.isString(answer.json.message, path)
    }
    assert.isTrue(blocks("WORKSPACE_NOT_FOUND").every((record) => record.importance === 6 && typeof record.segment_length === "number"))
    for (const path of ["/w/a/who", "/w/nope/who"]) {
      assert.strictEqual((await send(port, "GET", path, { headers: { origin: "http://elsewhere.example" } })).status, 403, path)
      assert.strictEqual((await send(port, "GET", path, { headers: { host: "elsewhere.example" } })).status, 403, path)
    }
    assert.strictEqual((await send(port, "GET", "/workspaces", { headers: { origin: "http://elsewhere.example" } })).status, 403)
  })

  it("refuses a bad body, name or ID, a taken ID and the 21st workspace, and writes nothing for any of them", async () => {
    const root = freshRoot()
    const { port } = await serveOn("light", root)
    assert.strictEqual((await create(port, { name: "A", id: "a" })).status, 201)
    // A creation that is taken writes no refusal.
    assert.deepStrictEqual(blocks("WORKSPACE_REFUSED"), [])
    const before = listing(root)
    const registry = readFileSync(join(root, "workspaces.json"))
    // Each refusal writes exactly one line, with its own reason.
    const refusedNow = async (body: unknown, reason: string, status = 400, contentType?: string) => {
      const seen = blocks("WORKSPACE_REFUSED").length
      assert.strictEqual((await create(port, body, contentType)).status, status, JSON.stringify(body))
      assert.deepStrictEqual(blocks("WORKSPACE_REFUSED").slice(seen).map((record) => record.reason), [reason], JSON.stringify(body))
    }
    await refusedNow({ name: "" }, "name_invalid")
    await refusedNow({ name: "N", id: "A" }, "id_invalid")
    await refusedNow({ id: "b" }, "body_invalid")
    await refusedNow({ name: "N" }, "body_invalid", 400, "text/plain")
    await refusedNow({ name: "Again", id: "a" }, "id_taken", 409)
    for (const name of ["", "x".repeat(81), "a\u0001b"]) assert.strictEqual((await create(port, { name })).status, 400, name)
    for (const id of ["default", "w", "-a", "A", "a/b", "a".repeat(33)]) assert.strictEqual((await create(port, { name: "N", id })).status, 400, id)
    assert.strictEqual((await create(port, { id: "b" })).status, 400)
    assert.strictEqual((await create(port, { name: "N" }, "text/plain")).status, 400)
    const taken = await create(port, { name: "Again", id: "a" })
    assert.strictEqual(taken.status, 409)
    assert.strictEqual(taken.json.reason, "id_taken")
    assert.deepStrictEqual(listing(root), before)
    assert.deepStrictEqual(readFileSync(join(root, "workspaces.json")), registry)
    // 5 above, then 3 names, 6 IDs, 2 bodies and 1 taken ID.
    assert.strictEqual(blocks("WORKSPACE_REFUSED").length, 17)

    for (let n = 2; n <= Workspaces.workspaceLimit; n++) assert.strictEqual((await create(port, { name: `N${n}`, id: `n${n}` })).status, 201)
    assert.strictEqual(blocks("WORKSPACE_REFUSED").length, 17)
    const full = listing(root)
    const fullRegistry = readFileSync(join(root, "workspaces.json"))
    const over = await create(port, { name: "One too many", id: "over" })
    assert.strictEqual(over.status, 409)
    assert.strictEqual(over.json.reason, "workspace_limit")
    assert.deepStrictEqual(listing(root), full)
    assert.deepStrictEqual(readFileSync(join(root, "workspaces.json")), fullRegistry)
  })

  it("does not adopt a pre-existing stamped directory via POST /workspaces", async () => {
    const root = freshRoot()
    const data = join(root, "workspaces", "held")
    mkdirSync(join(data, "uploads"), { recursive: true })
    writeFileSync(join(data, ".kwiz-stamp"), "claimed")
    writeFileSync(join(data, "uploads", "sentinel"), "keep upload")
    const { port } = await serveOn("light", root)
    const before = listing(root)
    const reply = await create(port, { id: "held", name: "Held" })
    assert.strictEqual(reply.status, 409)
    assert.strictEqual(reply.json.reason, "id_taken")
    assert.deepStrictEqual(listing(root), before)
    assert.deepStrictEqual(blocks("WORKSPACE_STARTED").map((row) => row.workspace), ["default"])
  })

  it("leaves no directory, no running stack and the registry as it was when a creation fails after its directory was made", async () => {
    const root = freshRoot()
    const { port } = await serveOn("light", root)
    finalized = []
    const first = await create(port, { name: "Broken", id: "broken" })
    assert.strictEqual(first.status, 500)
    // The first creation made the folder of workspaces, and its failure takes it away again.
    assert.deepStrictEqual(listing(root), [])
    assert.deepStrictEqual(finalized, ["broken"])

    assert.strictEqual((await create(port, { name: "A", id: "a" })).status, 201)
    const before = listing(root)
    assert.strictEqual((await create(port, { name: "Broken", id: "broken" })).status, 500)
    assert.deepStrictEqual(listing(root), before)
    assert.deepStrictEqual(finalized, ["broken", "broken"])
    assert.strictEqual((await send(port, "GET", "/w/broken/who")).status, 404)

    // A stack that dies as it is built leaves nothing either, and its ID can be asked for again.
    for (const _ of [1, 2]) {
      assert.strictEqual((await create(port, { name: "Defect", id: "defect" })).status, 500)
      assert.deepStrictEqual(listing(root), before)
    }
    assert.deepStrictEqual(finalized.filter((id) => id === "defect"), ["defect", "defect"])
    assert.deepStrictEqual(blocks("WORKSPACE_CREATE_FAILED").map((record) => record.reason), ["build_failed", "build_failed", "build_failed", "build_failed"])
  })

  it("starts every registered workspace again after a restart", async () => {
    const root = freshRoot()
    const first = await serveOn("light", root)
    assert.strictEqual((await create(first.port, { name: "A", id: "a" })).status, 201)
    await first.close()
    const second = await serveOn("light", root)
    assert.deepStrictEqual((await send(second.port, "GET", "/workspaces")).json.workspaces.map((each: { id: string }) => each.id), ["default", "a"])
    assert.strictEqual((await send(second.port, "GET", "/w/a/who")).json.id, "a")
  })
})

describe("browser installation identity", () => {
  const install = "a".repeat(32)
  const mark = (root: string, token: string) => {
    writeFileSync(join(root, "knowledge-os-store.json"), JSON.stringify({ format: 1, role: "data", install: token }))
  }

  it("refuses a managed installation with an invalid or mismatched record", async () => {
    const root = freshRoot()
    mark(root, "bad")
    await expect(serveOn("light", root)).rejects.toThrow()
    mark(root, install)
    const state = freshRoot()
    writeFileSync(join(state, "setup.json"), JSON.stringify({ format: 1, install: "b".repeat(32) }))
    await expect(serveOn("light", root, { KWIZ_UPDATER_STATE: state })).rejects.toThrow()
    assert.lengthOf(blocks("WORKSPACES_INVALID").filter(row => row.reason === "installation_invalid"), 2)
  })

  it("keeps development and standalone starts distinct from a missing managed identity", async () => {
    const root = freshRoot()
    const state = freshRoot()
    assert.isUndefined(await browserReplica(root, ""))
    await expect(serveOn("light", root, { KWIZ_UPDATER_STATE: state })).rejects.toThrow()
    assert.lengthOf(blocks("WORKSPACES_INVALID").filter(row => row.reason === "installation_invalid"), 1)
    writeFileSync(join(state, "launcher-config.json"), JSON.stringify({ clone: "/app", plist: null }))
    const launcher = await browserReplica(root, state)
    assert.match(launcher!, /^[0-9a-f]{64}$/)
    assert.strictEqual(await browserReplica(root, state), launcher)
    // Kept over a restart of the Mac, which can give the same folder another device number.
    const folder = statSync(state, { bigint: true })
    assert.strictEqual(launcher, createHash("sha256").update(`browser:launcher:${folder.ino}:${folder.birthtimeNs}`).digest("hex"))
    writeFileSync(join(state, "generation.json"), JSON.stringify({ kind: "ordinary", install }))
    await expect(browserReplica(root, state)).rejects.toThrow()
    writeFileSync(join(state, "setup.json"), JSON.stringify({ format: 1, install }))
    await expect(browserReplica(root, state)).rejects.toThrow()
    mark(root, install)
    assert.notStrictEqual(await browserReplica(root, state), launcher)
    assert.strictEqual(await browserReplica(root, state), await browserReplica(root, ""))
  })

  it("binds protected copies to the verified setup, which survives a restore", () => {
    const profile = "00000000-0000-4000-8000-000000000001"
    const other = "00000000-0000-4000-8000-000000000002"
    assert.match(protectedReplica(profile), /^[0-9a-f]{64}$/)
    assert.notStrictEqual(protectedReplica(profile), protectedReplica(other))
    assert.throws(() => protectedReplica(undefined))
    assert.throws(() => protectedReplica("broken"))
  })

  it("allows native MCP and refuses browser and stale clients at both addresses", async () => {
    const root = freshRoot()
    mark(root, install)
    const { port } = await serveOn("app", root)
    const origin = `http://127.0.0.1:${port}`
    const header = "x-kwiz-replica"
    const token = (await fetch(origin + "/workspaces")).headers.get(header)!
    for (const path of ["/mcp", "/w/default/mcp"]) {
      const client = await mcpAt(port, path)
      assert.isAbove((await client.tools()).length, 0)
      for (const browser of [{ origin }, { "sec-fetch-site": "same-origin" }, { "sec-fetch-dest": "empty" }]) {
        assert.strictEqual((await send(port, "POST", path, { headers: { [header]: token, ...browser } })).status, 403)
      }
      assert.strictEqual((await send(port, "POST", path, { headers: { [header]: "b".repeat(64) } })).status, 409)
    }
  })

  it("pins browser writes to the installation while serving native tools", async () => {
    const root = freshRoot()
    mark(root, install)
    const { port } = await serveOn("light", root)
    const origin = `http://127.0.0.1:${port}`
    const header = "x-kwiz-replica"
    const registry = await fetch(origin + "/workspaces")
    const pinned = registry.headers.get(header)!
    assert.match(pinned, /^[a-f0-9]{64}$/)
    assert.strictEqual(registry.headers.get("cache-control"), "no-store")
    const createWith = (token?: string) => send(port, "POST", "/workspaces", {
      body: JSON.stringify({ id: "team", name: "Team" }),
      headers: { origin, "content-type": "application/json", ...(token ? { [header]: token } : {}) }
    })
    assert.strictEqual((await createWith()).status, 409)
    assert.strictEqual((await createWith("b".repeat(64))).status, 409)
    assert.strictEqual((await createWith(pinned)).status, 201)
    assert.strictEqual((await create(port, { id: "tools", name: "Tools" })).status, 201)
    assert.lengthOf(blocks("BROWSER_WRITE_REFUSED"), 2)
  })

  it.effect("refuses a legacy or divergent sync session even with the same backend and cursor", () =>
    Effect.gen(function*() {
      const history = yield* SyncHistory
      const client = yield* RpcTest.makeClient(SyncRpcs)
      const storeId = "workspace-b"
      const live = false
      const backendId = yield* history.backendId(storeId)
      const request = { storeId, live, cursor: Option.some({ backendId, eventSequenceNumber: EventSequenceNumber.Global.make(0) }) }
      for (const payload of [{}, { replica: "b".repeat(64) }]) {
        const pulled = yield* client["SyncWsRpc.Pull"]({ ...request, payload }).pipe(Stream.runCollect, Effect.flip)
        assert.instanceOf(pulled, BackendIdMismatchError)
        const pushed = yield* client["SyncWsRpc.Push"]({ storeId, batch: [], backendId: Option.some(backendId), payload }).pipe(Effect.flip)
        assert.instanceOf(pushed, BackendIdMismatchError)
      }
      yield* client["SyncWsRpc.Pull"]({ ...request, payload: { replica: install } }).pipe(Stream.runCollect)
      assert.strictEqual(yield* history.head(storeId), 0)
      assert.lengthOf(blocks("SYNC_REFUSED").filter(row => row.reason === "installation_changed"), 4)
    }).pipe(
      Effect.provide(SyncHandlers.pipe(Layer.provideMerge(SyncHistory.layer(":memory:")), Layer.provide(NodeCrypto.layer))),
      Effect.provideService(CurrentWorkspace, { ...workspaceNamed("b", "/data/workspaces/b"), replica: install })
    ))
})

// ---- The sync route refuses another workspace's store (AC-5) ------------------------------------------------------------

describe("a workspace's sync endpoint", () => {
  it.effect("refuses a pull or push naming another store before asking the history for it", () =>
    Effect.gen(function*() {
      const history = yield* SyncHistory
      const client = yield* RpcTest.makeClient(SyncRpcs)
      const pulled = yield* client["SyncWsRpc.Pull"]({ storeId: "workspace-a", live: false, cursor: Option.none() }).pipe(Stream.runCollect, Effect.flip)
      assert.instanceOf(pulled, UnknownError)
      const pushed = yield* client["SyncWsRpc.Push"]({ storeId: "workspace-a", batch: [], backendId: Option.none() }).pipe(Effect.flip)
      assert.instanceOf(pushed, UnknownError)
      // Its own store is served.
      yield* client["SyncWsRpc.Pull"]({ storeId: "workspace-b", live: false, cursor: Option.none() }).pipe(Stream.runCollect)
      const known = yield* history.read("workspace-a", 0, 10)
      assert.deepStrictEqual(known.events, [])
    }).pipe(
      Effect.provide(SyncHandlers.pipe(Layer.provideMerge(SyncHistory.layer(":memory:")), Layer.provide(NodeCrypto.layer))),
      Effect.provideService(CurrentWorkspace, workspaceNamed("b", "/data/workspaces/b"))
    ))
})

const workspaceNamed = (id: string, dataDir: string): Workspace => ({
  id, name: id, storeId: LakeStore.workspaceStoreId(id), dataDir, base: `/w/${id}`, env: {}, apart: []
})

// ---- Two stacks of the real app (AC-11) ---------------------------------------------------------------------------------

const storesIn = (syncFile: string) => {
  const database = new DatabaseSync(syncFile, { readOnly: true })
  try {
    return (database.prepare("SELECT store_id FROM stores").all() as Array<{ store_id: string }>).map((row) => row.store_id).sort()
  } finally {
    database.close()
  }
}

describe("two workspaces' stacks", () => {
  it("are separate even when the first was built in the memo map the second is built under", async () => {
    const [rootA, rootB] = [freshRoot(), freshRoot()]
    const a = workspaceNamed("a", join(rootA, "workspaces", "a"))
    const b = workspaceNamed("b", join(rootB, "workspaces", "b"))
    mkdirSync(a.dataDir, { recursive: true })
    mkdirSync(b.dataDir, { recursive: true })
    const early: Array<{ workspace: string }> = []
    const onEarly = (message: unknown) => early.push(message as { workspace: string })
    subscribe("knowledge-os.pipeline.driver.early", onEarly)
    const scope = await Effect.runPromise(Scope.make())
    opened.push(scope)
    try {
      const { first, second } = await Effect.runPromise(Effect.gen(function*() {
        const outer = Layer.makeMemoMapUnsafe()
        // The trap: `a` built in the outer memo map, as a forked map would see it.
        const first = yield* Layer.buildWithMemoMap(
          // @effect-diagnostics-next-line unsafeEffectTypeAssertion:off
          Workspaces.app.pipe(Layer.provideMerge(HttpRouter.layer), Layer.provideMerge(Workspaces.workspaceLayer(a))) as Layer.Layer<HttpRouter.HttpRouter>,
          outer,
          scope
        )
        // `b` built the way the server builds every workspace, from a fiber whose current memo map is that outer one.
        const second = yield* Workspaces.buildWorkspace(Workspaces.app, b, scope).pipe(Effect.provideService(Layer.CurrentMemoMap, outer))
        return { first: first as Context.Context<never>, second: second.context }
      }).pipe(Effect.provide(settings(rootA))))
      const distinct = <I, S>(key: Context.Key<I, S>) =>
        assert.notStrictEqual(Context.getUnsafe(first, key), Context.getUnsafe(second, key), key.key)
      distinct(LakeStore.LakeStore)
      distinct(BlobStore)
      distinct(PipelineView)
      // The list of watched folders sits under the watches, each workspace's own.
      distinct(FolderWatches)
      distinct(GraphRun)
      assert.strictEqual(Context.getUnsafe(first, BlobStore).directory, join(a.dataDir, "blobs"))
      assert.strictEqual(Context.getUnsafe(second, BlobStore).directory, join(b.dataDir, "blobs"))
      assert.strictEqual(Context.getUnsafe(second, CurrentWorkspace).id, "b")
      assert.deepStrictEqual(storesIn(join(a.dataDir, "sync.sqlite")), ["workspace-a"])
      assert.deepStrictEqual(storesIn(join(b.dataDir, "sync.sqlite")), ["workspace-b"])
      // Nothing of either was written to the root data directory the server was given.
      assert.deepStrictEqual(readdirSync(rootA), ["workspaces"])
      // Every line of their blocks names its workspace; the channel's message too.
      // Every line written while the two were built, not only those of the children's blocks: none says `-` or `default`.
      assert.isAbove(records.length, 0)
      assert.deepStrictEqual(records.filter((record) => record.workspace !== "a" && record.workspace !== "b"), [])
      assert.deepStrictEqual(blocks("PIPELINE_DISABLED").map((record) => record.workspace).sort(), ["a", "b"])
      assert.deepStrictEqual(early.map((message) => message.workspace).sort(), ["a", "b"])
    } finally {
      unsubscribe("knowledge-os.pipeline.driver.early", onEarly)
    }
  })
})

// ---- One server, the default and two workspaces of the real app (AC-5, AC-6, the sync WebSocket) ----------------------

const ObjectView = Schema.Struct({ id: Schema.String, name: Schema.String })
const Listed = Schema.Struct({ objects: Schema.Array(ObjectView) })
const decodeListed = Schema.decodeUnknownSync(Listed)
const decodeObject = Schema.decodeUnknownSync(ObjectView)

// An MCP client of the workspace at `path` (`/mcp`, `/w/<id>/mcp`), as an agent speaks to it.
const mcpAt = async (port: number, path: string) => {
  let session: string | undefined
  let next = 1
  const post = (message: object) => fetch(`http://127.0.0.1:${port}${path}`, {
    method: "POST",
    headers: {
      "content-type": "application/json", "accept": "application/json, text/event-stream", "mcp-protocol-version": "2025-06-18",
      ...(session === undefined ? {} : { "mcp-session-id": session })
    },
    body: JSON.stringify({ jsonrpc: "2.0", ...message })
  })
  const initialized = await post({
    id: next++, method: "initialize", params: { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "test-agent", version: "1" } }
  })
  session = initialized.headers.get("mcp-session-id") ?? undefined
  await initialized.json()
  await (await post({ method: "notifications/initialized" })).text()
  const call = async (name: string, args: object): Promise<unknown> => {
    const answer = await (await post({ id: next++, method: "tools/call", params: { name, arguments: args } })).json() as {
      result: { isError: boolean; structuredContent?: unknown; content: Array<{ text?: string }> }
    }
    assert.isFalse(answer.result.isError, `${name}: ${answer.result.content[0]?.text}`)
    return answer.result.structuredContent
  }
  const names = async () => decodeListed(await call("list_objects", {})).objects.map((object) => object.name)
  // A call as it came, for the tools whose answer is not structured, and for a refusal.
  const raw = async (name: string, args: object) =>
    ((await (await post({ id: next++, method: "tools/call", params: { name, arguments: args } })).json()) as {
      result?: { isError: boolean; structuredContent?: any; content: Array<{ text?: string }> }; error?: { message: string }
    })
  const tools = async () =>
    ((await (await post({ id: next++, method: "tools/list", params: {} })).json()) as { result: { tools: Array<{ name: string; inputSchema: any }> } }).result.tools
  return { call, names, raw, tools }
}

const until = async (condition: () => Promise<boolean>, what: string, ms = 20_000) => {
  const started = Date.now()
  while (!(await condition())) {
    if (Date.now() - started > ms) throw new Error(`timed out waiting for ${what}`)
    await new Promise((resolve) => setTimeout(resolve, 50))
  }
}

describe("one server with the default and two workspaces", () => {
  it("keeps HTTP and MCP health reads on the selected stack and writes no data", async () => {
    const root = freshRoot()
    const graph = freshRoot()
    const { port } = await serveOn("app", root, { GRAPH_DATA_DIR: graph })
    assert.equal((await create(port, { name: "Synthetic Name", id: "separate" })).status, 201)
    const before = listing(root)
    for (const [prefix, id] of [["", "default"], ["/w/separate", "separate"]] as const) {
      const url = `http://127.0.0.1:${port}${prefix}/configuration/models`
      const http = await fetch(url)
      const { health } = await http.json() as any
      assert.equal(http.headers.get("cache-control"), "no-store")
      assert.equal(health.operationId, http.headers.get("x-operation-id"))
      assert.equal(health.workspace, id)
      assert.equal(health.services.pipeline.state, "disabled")
      assert.equal(health.services.search.state, "disabled")
      assert.equal(health.queues[0].count, 0)
      assert.equal(health.queues[1].count, null)
      assert.equal(health.storage[2].reason, prefix ? "storage_unavailable" : null)
      const agent = await mcpAt(port, prefix + "/mcp")
      const read = await agent.call("workspace_health", {}) as any
      assert.notEqual(read.operationId, health.operationId)
      assert.equal(read.workspace, id)
      assert.deepEqual(read.services, health.services)
      assert.deepEqual(read.queues, health.queues)
      assert.equal(read.storage[2].reason, health.storage[2].reason)
      assert.notInclude(JSON.stringify(read), "Synthetic Name")
      assert.notInclude(JSON.stringify(read), root)
      assert.equal((await fetch(url, { headers: { origin: "https://foreign.invalid" } })).status, 403)
      assert.deepEqual(blocks("WORKSPACE_HEALTH_READ").filter(r => r.workspace === id).map(r => r.operation_id),
        [health.operationId, read.operationId])
    }
    assert.deepEqual(listing(root), before)
  })
  // SPEC-348, AC-1: every route that answers for something stored, while the copy made before an update can still be returned.
  it("stores nothing over HTTP while an update can still be undone, and still answers the update's own check", async () => {
    const [root, library] = [freshRoot(), freshRoot()]
    const update = updaterState()
    try {
      const { port } = await serveOn("app", root, { GRAPH_DATA_DIR: join(root, "graph") })
      assert.strictEqual((await create(port, { id: "team", name: "Team" })).status, 201)
      const json = { "content-type": "application/json" }
      const contentId = `sha256:${"a".repeat(64)}`
      const message = "The app is being updated. Try again in a few minutes."
      // What each route answers now, and what the same request answers once the update is over.
      const table: ReadonlyArray<readonly [path: string, headers: Record<string, string>, body: string, status: number, answer: object, after: number]> = [
        ["/files?name=note.txt", {}, "note", 503, { message }, 200],
        ["/folders", json, JSON.stringify({ path: library }), 503, { message }, 200],
        ["/processing/enrich-again", json, JSON.stringify({ fileId: "none", contentId }), 503, { reason: "update_in_progress", message }, 404],
        ["/graph/inbox/decision", json, JSON.stringify({ entry: "P-0001", action: "accept" }), 409, { reason: "update_in_progress" }, 409]
      ]
      const before = listing(root)
      update.pause()
      const created = await create(port, { id: "late", name: "Late" })
      assert.deepStrictEqual([created.status, created.json], [503, { message }])
      for (const base of ["", "/w/team"]) {
        for (const [path, headers, body, status, answer] of table) {
          const given = await send(port, "POST", base + path, { headers, body })
          assert.deepStrictEqual([base + path, given.status, given.json], [base + path, status, answer])
        }
        assert.strictEqual((await send(port, "GET", `${base}/operations/status`)).status, 200)
      }
      assert.deepStrictEqual(listing(root), before)

      update.resume()
      assert.strictEqual((await create(port, { id: "late", name: "Late" })).status, 201)
      for (const [path, headers, body, , answer, after] of table) {
        const given = await send(port, "POST", path, { headers, body })
        assert.strictEqual(given.status, after, path)
        assert.notDeepEqual(given.json, answer, path)
      }
    } finally {
      update.remove()
    }
  })
  it("keeps each workspace's Lake, files, folders and sync apart", async () => {
    const root = freshRoot()
    // The default's graph store outside the root: no other workspace may watch it or a folder that holds it.
    const graphHome = freshRoot()
    const graphStore = join(graphHome, "graph")
    mkdirSync(graphStore)
    const { port } = await serveOn("app", root, { GRAPH_DATA_DIR: graphStore })
    assert.strictEqual((await create(port, { name: "A", id: "a" })).status, 201)
    assert.strictEqual((await create(port, { name: "B", id: "b" })).status, 201)
    for (const id of ["a", "b"]) {
      for (const part of ["sync.sqlite", "lake", "blobs"]) assert.isTrue(readdirSync(join(root, "workspaces", id)).includes(part), `${id}/${part}`)
    }

    // AC-5: an object made over each workspace's MCP is seen there alone.
    const agents = { default: await mcpAt(port, "/mcp"), a: await mcpAt(port, "/w/a/mcp"), b: await mcpAt(port, "/w/b/mcp") }
    const createdIn: Record<string, string> = {}
    for (const [id, agent] of Object.entries(agents)) {
      createdIn[id] = decodeObject(await agent.call("create_object", { name: `only-in-${id}` })).id
    }
    for (const [id, agent] of Object.entries(agents)) {
      const names = (await agent.names()).filter((name) => name.startsWith("only-in-"))
      assert.deepStrictEqual(names, [`only-in-${id}`], id)
    }

    // The sync WebSocket at /w/a/sync, through the dispatcher: a device of `a` sees `a`'s object and its own reaches `a` alone.
    const device = await Effect.runPromise(Layer.build(
      LakeStore.layer(makeAdapter({
        storage: { type: "in-memory" }, clientId: "browser-a",
        sync: { backend: makeWsSync({ url: `ws://127.0.0.1:${port}/w/a/sync` }), onBackendIdMismatch: "shutdown" }
      }), { durability: "disk", storeId: LakeStore.workspaceStoreId("a"), builtIns: "receive" }).pipe(
        Layer.provide(NodeCrypto.layer), Layer.merge(webApp)
      )
    ).pipe(Scope.provide(opened[0]!)))
    type DeviceServices = typeof device extends Context.Context<infer S> ? S : never
    const inDevice = <A, E>(effect: Effect.Effect<A, E, DeviceServices>) =>
      Effect.runPromise(effect.pipe(Effect.provideContext(device)))
    // `a`'s object reaches the device, and nothing of `b` or the default.
    await until(() => inDevice(Reads.get(createdIn["a"]!).pipe(Effect.as(true), Effect.orElseSucceed(() => false))), "a's object in its browser")
    assert.isFalse(await inDevice(Reads.get(createdIn["b"]!).pipe(Effect.as(true), Effect.orElseSucceed(() => false))))
    const made = await inDevice(Objects.create({ name: "made-in-browser-a" }))
    await until(async () => (await agents.a.names()).includes("made-in-browser-a"), "the browser's object in a")
    assert.notInclude(await agents.b.names(), "made-in-browser-a")
    assert.notInclude(await agents.default.names(), "made-in-browser-a")
    assert.isString(made.id)

    // A device of `a` pointed at `b`'s endpoint is refused, and `b`'s history gains no store.
    await Effect.runPromise(Layer.build(
      LakeStore.layer(makeAdapter({
        storage: { type: "in-memory" }, clientId: "lost-a",
        sync: { backend: makeWsSync({ url: `ws://127.0.0.1:${port}/w/b/sync` }) }
      }), { durability: "local", storeId: LakeStore.workspaceStoreId("a"), builtIns: "receive" }).pipe(
        Layer.provide(NodeCrypto.layer), Layer.merge(webApp)
      )
    ).pipe(Effect.andThen(Effect.sleep("1500 millis")), Effect.timeout("5 seconds"), Effect.scoped, Effect.ignore))
    assert.deepStrictEqual(storesIn(join(root, "workspaces", "b", "sync.sqlite")), ["workspace-b"])

    // AC-6: a file uploaded in `a` is not reachable from `b` or the default.
    const uploaded = await send(port, "POST", "/w/a/files?name=zebra-note.txt", {
      headers: { "content-type": "application/octet-stream" }, body: "a word only a has: quillwort"
    })
    assert.strictEqual(uploaded.status, 200, uploaded.text)
    const details = await agents.a.call("get_object", { id: uploaded.json.id }) as { object: { file: { version: { contentId: string } } } }
    const contentId = details.object.file.version.contentId
    assert.strictEqual((await send(port, "GET", `/w/a/content/${encodeURIComponent(contentId)}`)).status, 200)
    assert.strictEqual((await send(port, "GET", `/w/b/content/${encodeURIComponent(contentId)}`)).status, 404)
    assert.strictEqual((await send(port, "GET", `/content/${encodeURIComponent(contentId)}`)).status, 404)
    // Where the pipeline stands with it and its note are each workspace's pipeline's to answer; with the pipeline disabled
    // here nothing could be ready anywhere, so that part of AC-6 is the live check's.
    assert.notInclude(await agents.b.names(), "zebra-note.txt")
    assert.notInclude(await agents.default.names(), "zebra-note.txt")
    decodeObject((await agents.a.call("get_object", { id: uploaded.json.id }) as { object: unknown }).object)

    // The folders a workspace may watch.
    const folder = (...parts: Array<string>) => {
      const path = join(root, ...parts)
      mkdirSync(path, { recursive: true })
      return path
    }
    const add = (prefix: string, path: string) =>
      send(port, "POST", `${prefix}/folders`, { headers: { "content-type": "application/json" }, body: JSON.stringify({ path }) })
    assert.strictEqual((await add("/w/b", folder("in-root"))).status, 400)
    assert.strictEqual((await add("/w/b", root)).status, 400)
    assert.strictEqual((await add("", folder("workspaces", "outside-any"))).status, 400)
    assert.strictEqual((await add("", folder("workspaces", "a", "blobs", "inner"))).status, 400)
    assert.strictEqual((await add("", join(root, "workspaces"))).status, 400)
    assert.strictEqual((await add("", folder("watched-by-default"))).status, 200)
    assert.strictEqual((await add("/w/b", graphStore)).status, 400)
    assert.strictEqual((await add("/w/b", graphHome)).status, 400)
    const outside = mkdtempSync(join(tmpdir(), "workspace-b-folder-"))
    roots.push(outside)
    assert.strictEqual((await add("/w/b", outside)).status, 200)
  })
})

describe("the history of a file in an ordinary workspace", () => {
  it("lists the versions over HTTP and MCP and opens an earlier original, in every workspace", async () => {
    // The files change on the disk, and this test is about their history, not about the file system's reports, which
    // macOS gives many seconds late, or never, on a busy machine: the watch looks again soon without one.
    const { watch } = FolderWatch
    const looking = vi.spyOn(FolderWatch, "watch").mockImplementation((folder, options, ...rest) =>
      watch(folder, { ...options, recheck: "1 second" }, ...rest))
    onTestFinished(() => looking.mockRestore())
    const root = freshRoot()
    const graph = freshRoot()
    const { port } = await serveOn("app", root, { GRAPH_DATA_DIR: graph })
    assert.strictEqual((await create(port, { name: "A", id: "a" })).status, 201)
    assert.strictEqual((await create(port, { name: "B", id: "b" })).status, 201)
    const listed = (await send(port, "GET", "/workspaces")).json.workspaces as Array<{ fileVersions?: boolean }>
    assert.deepStrictEqual(listed.map((w) => w.fileVersions), [true, true, true])

    const folder = mkdtempSync(join(tmpdir(), "history-folder-"))
    roots.push(folder)
    const added = await send(port, "POST", "/w/a/folders", {
      headers: { "content-type": "application/json" }, body: JSON.stringify({ path: folder })
    })
    assert.strictEqual(added.status, 200, added.text)
    const agent = await mcpAt(port, "/w/a/mcp")
    const other = await mcpAt(port, "/w/b/mcp")
    const tools = await agent.tools()
    assert.include(tools.map((tool) => tool.name), "file_versions")
    assert.lengthOf(tools, 43)
    // The ordinary install offers the field; the schema of file_versions is the ordinary one.
    assert.property(tools.find((tool) => tool.name === "read_file")!.inputSchema.properties, "version")
    const shape = tools.find((tool) => tool.name === "file_versions")!
    assert.include(JSON.stringify(shape), '"index"')
    assert.include(JSON.stringify(shape), '"graph"')

    writeFileSync(join(folder, "notes.txt"), "the first text")
    await until(async () => (await agent.names()).includes("notes.txt"), "the file in the folder")
    const id = decodeListed(await agent.call("list_objects", {})).objects.find((object) => object.name === "notes.txt")!.id
    const contentOf = async () =>
      ((await agent.call("get_object", { id })) as { object: { file: { version: { contentId: string } } } }).object.file.version.contentId
    const first = await contentOf()
    writeFileSync(join(folder, "notes.txt"), "the second, longer text")
    await until(async () => (await contentOf()) !== first, "the changed bytes")

    const http = await send(port, "POST", "/w/a/files/versions", {
      headers: { "content-type": "application/json" }, body: JSON.stringify({ fileId: id })
    })
    assert.strictEqual(http.status, 200, http.text)
    assert.deepStrictEqual(http.json.history.map((v: { contentId: string }) => v.contentId), [first, await contentOf()])
    assert.strictEqual(http.json.current.version, http.json.history[1].version)
    assert.hasAllKeys({ index: http.json.selected.index, graph: http.json.selected.graph }, ["index", "graph"])
    // No receipt in this install: the index is not known, and the graph is off until its store exists, then not known too.
    assert.deepStrictEqual(http.json.selected.index, { state: "unknown", reason: "receipt_unavailable" })
    assert.deepStrictEqual(http.json.selected.graph, { state: "off", reason: "graph_not_set_up" })
    mkdirSync(join(root, "workspaces", "a", "graph"), { recursive: true })
    writeFileSync(join(root, "workspaces", "a", "graph", "graph.sqlite"), "")
    const planted = await send(port, "POST", "/w/a/files/versions", {
      headers: { "content-type": "application/json" }, body: JSON.stringify({ fileId: id })
    })
    assert.deepStrictEqual(planted.json.selected.graph, { state: "unknown", reason: "receipt_unavailable" })
    assert.deepInclude(blocks("KWIZ_FILE_VERSIONS").at(-1), { index: "unknown", graph: "unknown" })
    const viaMcp = (await agent.call("file_versions", { fileId: id })) as typeof http.json
    assert.deepStrictEqual(viaMcp.history, http.json.history)
    assert.deepStrictEqual(viaMcp.current, http.json.current)

    // The earlier original, by number: by the tool and by the page's address, with the digest of the first file.
    const number = http.json.history[0].version as number
    const earlier = await agent.raw("read_file", { id, version: number })
    assert.notOk(earlier.result!.isError, earlier.result!.content[0]?.text)
    assert.strictEqual(earlier.result!.content[1]!.text, "the first text")
    assert.strictEqual(JSON.parse(earlier.result!.content[0]!.text!).version.contentId, first)
    const current = await agent.raw("read_file", { id })
    assert.strictEqual(current.result!.content[1]!.text, "the second, longer text")
    assert.strictEqual((await send(port, "GET", `/w/a/content/${encodeURIComponent(first)}`)).text, "the first text")
    const unknown = await agent.raw("read_file", { id, version: number + 1000 })
    assert.isTrue(unknown.result!.isError)
    assert.include(unknown.result!.content[0]!.text, `has no version ${number + 1000}`)
    // The other workspace has no such file, and says the same of its history.
    const foreign = await send(port, "POST", "/w/b/files/versions", {
      headers: { "content-type": "application/json" }, body: JSON.stringify({ fileId: id })
    })
    assert.strictEqual(foreign.status, 404)
    assert.isTrue((await other.raw("read_file", { id, version: number })).result!.isError)

    // New files keep arriving: asking about a file at rest is never refused for it.
    let arriving = true
    const arrivals = (async () => {
      for (let n = 0; n < 60 && arriving; n += 6) {
        await Promise.all(Array.from({ length: 6 }, (_, k) => send(port, "POST", `/w/a/files?name=arrival-${n + k}.txt`, { body: `arrival ${n + k}` })))
      }
    })()
    let asked = 0
    while (asked < 20) {
      const answer = await send(port, "POST", "/w/a/files/versions", {
        headers: { "content-type": "application/json" }, body: JSON.stringify({ fileId: id })
      })
      assert.strictEqual(answer.status, 200, answer.text)
      assert.deepStrictEqual(answer.json.history, http.json.history)
      asked++
      await new Promise((resolve) => setTimeout(resolve, 20))
    }
    arriving = false
    await arrivals

    // A file gone from its folder keeps its list; one in the trash has none until it is restored.
    rmSync(join(folder, "notes.txt"))
    await until(async () => ((await agent.call("get_object", { id })) as { object: { file: { gone: boolean } } }).object.file.gone, "the file gone")
    const gone = await send(port, "POST", "/w/a/files/versions", {
      headers: { "content-type": "application/json" }, body: JSON.stringify({ fileId: id })
    })
    assert.strictEqual(gone.status, 200, gone.text)
    assert.lengthOf(gone.json.history, 2)
    await agent.call("trash", { id })
    const trashed = await send(port, "POST", "/w/a/files/versions", {
      headers: { "content-type": "application/json" }, body: JSON.stringify({ fileId: id })
    })
    assert.strictEqual(trashed.status, 404)
    await agent.call("restore", { id })
    assert.strictEqual((await send(port, "POST", "/w/a/files/versions", {
      headers: { "content-type": "application/json" }, body: JSON.stringify({ fileId: id })
    })).status, 200)

    // An earlier original that the server no longer has is said to be that version's, not the current one's.
    const lost = readdirSync(join(root, "workspaces", "a", "blobs"), { recursive: true }).find((entry) => String(entry).endsWith(first.slice(7)))
    assert.isDefined(lost)
    rmSync(join(root, "workspaces", "a", "blobs", String(lost)))
    const missing = await agent.raw("read_file", { id, version: number })
    assert.isTrue(missing.result!.isError)
    assert.include(missing.result!.content[0]!.text, "this version of notes.txt")
    assert.notInclude(missing.result!.content[0]!.text, "current version")
  })
})
