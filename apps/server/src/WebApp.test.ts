// The built web app served by the server. Most tests answer web requests in memory, with
// the pages built from configuration as main.ts builds them. The last ones run a real Node
// server with the real sync and MCP routes next to the pages.
import { NodeHttpServer, NodeServices } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { ConfigProvider, Context, Effect, FileSystem, Layer, Path, type Scope } from "effect"
import { HttpRouter, HttpServer, HttpServerResponse } from "effect/http"
import { createServer, request as httpRequest } from "node:http"
import { BlobStore } from "./BlobStore.ts"
import { McpRoutes } from "./Mcp.ts"
import { idleGraph } from "./GraphInboxFake.ts"
import { PipelineView } from "./PipelineView.ts"
import { Search } from "./Search.ts"
import { idleSearch } from "./SearchFake.ts"
import { SyncHistory } from "./SyncHistory.ts"
import { SyncRoutes } from "./SyncServer.ts"
import { freshHistory, serverCopy } from "./testing.ts"
import * as WebApp from "./WebApp.ts"

const wasmBytes = new Uint8Array([0, 0x61, 0x73, 0x6d, 1, 0, 0, 0])

// A build of the web app with a page, a script and SQLite's WebAssembly, as Vite writes it,
// in its own directory next to a file that must stay out of reach.
const build = Effect.gen(function*() {
  const fs = yield* FileSystem.FileSystem
  const path = yield* Path.Path
  const parent = yield* fs.makeTempDirectoryScoped()
  yield* fs.writeFileString(path.join(parent, "secret.txt"), "not for the web")
  const dir = path.join(parent, "dist")
  yield* fs.makeDirectory(path.join(dir, "assets"), { recursive: true })
  yield* fs.writeFileString(path.join(dir, "index.html"), "<!doctype html><title>Knowledge OS</title>")
  yield* fs.writeFileString(path.join(dir, "assets", "index-abc123.js"), "console.log(1)")
  yield* fs.writeFile(path.join(dir, "assets", "wa-sqlite-abc123.wasm"), wasmBytes)
  return dir
})

// The configuration the server reads, given explicitly so the shell's own WEB_DIR or
// ALLOWED_HOST can't change a test.
const config = (env: Record<string, string>) => ConfigProvider.layer(ConfigProvider.fromUnknown(env))

const allowedHost = "knowledge.example"

// A route the pages must not take over, as `/sync` and `/mcp` are. The real ones run
// further down, on a real server.
const OtherRoute = HttpRouter.add("GET", "/other", HttpServerResponse.text("other"))

// The pages as main.ts builds them from `env`, next to OtherRoute, answering web requests.
const serve = Effect.fnUntraced(function*(env: Record<string, string>) {
  const { handler } = yield* Effect.acquireRelease(
    Effect.sync(() =>
      HttpRouter.toWebHandler(
        Layer.mergeAll(WebApp.layerConfig, OtherRoute).pipe(
          Layer.provide([NodeHttpServer.layerHttpServices, config(env)])
        ),
        { disableLogger: true }
      )
    ),
    (web) => Effect.promise(() => web.dispose())
  )
  return (path: string, headers: Record<string, string> = {}) =>
    Effect.promise(() =>
      handler(new Request(`http://127.0.0.1${path}`, { headers: { host: "127.0.0.1:8100", ...headers } }))
    )
})

const text = (response: Response) => Effect.promise(() => response.text())
const bytes = (response: Response) => Effect.promise(() => response.arrayBuffer()).pipe(Effect.map((b) => new Uint8Array(b)))

const live = <A, E>(effect: Effect.Effect<A, E, FileSystem.FileSystem | Path.Path | Scope.Scope>) =>
  effect.pipe(Effect.scoped, Effect.provide(NodeServices.layer))

const browserPage = { accept: "text/html,application/xhtml+xml" }

describe("WebApp", () => {
  it.live("serves the app's files with their types, asking the browser to check for changes", () =>
    live(Effect.gen(function*() {
      const get = yield* serve({ WEB_DIR: yield* build })

      const page = yield* get("/", browserPage)
      assert.strictEqual(page.status, 200)
      assert.match(page.headers.get("content-type") ?? "", /^text\/html/)
      assert.strictEqual(page.headers.get("cache-control"), "no-cache")
      assert.include(yield* text(page), "Knowledge OS")

      const script = yield* get("/assets/index-abc123.js")
      assert.strictEqual(script.status, 200)
      assert.match(script.headers.get("content-type") ?? "", /^text\/javascript/)
      assert.strictEqual(script.headers.get("cache-control"), "no-cache")
      assert.strictEqual(yield* text(script), "console.log(1)")

      const wasm = yield* get("/assets/wa-sqlite-abc123.wasm")
      assert.strictEqual(wasm.status, 200)
      assert.strictEqual(wasm.headers.get("content-type"), "application/wasm")
      assert.strictEqual(wasm.headers.get("cache-control"), "no-cache")
      assert.deepStrictEqual(yield* bytes(wasm), wasmBytes)
    })))

  // What lets an update reach a device on its next reload.
  it.live("answers an unchanged file with 304, and a changed one with its new content", () =>
    live(Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const path = yield* Path.Path
      const dir = yield* build
      const get = yield* serve({ WEB_DIR: dir })

      const first = yield* get("/", browserPage)
      yield* text(first)
      const etag = first.headers.get("etag")
      assert.isNotNull(etag)

      const unchanged = yield* get("/", { ...browserPage, "if-none-match": etag ?? "" })
      assert.strictEqual(unchanged.status, 304)
      assert.strictEqual(yield* text(unchanged), "")

      yield* fs.writeFileString(path.join(dir, "index.html"), "<!doctype html><title>Knowledge OS, updated</title>")
      const changed = yield* get("/", { ...browserPage, "if-none-match": etag ?? "" })
      assert.strictEqual(changed.status, 200)
      assert.include(yield* text(changed), "updated")
    })))

  it.live("answers a page of the app with index.html only when the request accepts HTML", () =>
    live(Effect.gen(function*() {
      const get = yield* serve({ WEB_DIR: yield* build })

      const page = yield* get("/types/abc/objects", browserPage)
      assert.strictEqual(page.status, 200)
      assert.include(yield* text(page), "Knowledge OS")

      assert.strictEqual((yield* get("/types/abc/objects")).status, 404)
      assert.strictEqual((yield* get("/types/abc/objects", { accept: "application/json" })).status, 404)
      assert.strictEqual((yield* get("/assets/missing-abc123.js", browserPage)).status, 404)
    })))

  it.live("leaves the server's other routes to them", () =>
    live(Effect.gen(function*() {
      const get = yield* serve({ WEB_DIR: yield* build })
      assert.strictEqual(yield* text(yield* get("/other", browserPage)), "other")
    })))

  // See LocalOnly.ts: a page on another site, and a page whose domain points at 127.0.0.1
  // (DNS rebinding).
  it.live("refuses requests from another site or addressed to another domain", () =>
    live(Effect.gen(function*() {
      const get = yield* serve({ WEB_DIR: yield* build })
      assert.strictEqual((yield* get("/", { ...browserPage, host: "evil.example:8100" })).status, 403)
      assert.strictEqual((yield* get("/", { ...browserPage, origin: "https://evil.example" })).status, 403)
    })))

  it.live("serves the pages under ALLOWED_HOST, and still on this machine", () =>
    live(Effect.gen(function*() {
      const get = yield* serve({ WEB_DIR: yield* build, ALLOWED_HOST: allowedHost })

      const remote = yield* get("/", { ...browserPage, host: allowedHost, origin: `https://${allowedHost}` })
      assert.strictEqual(remote.status, 200)
      assert.include(yield* text(remote), "Knowledge OS")

      assert.strictEqual(
        (yield* get("/", { ...browserPage, host: allowedHost, origin: "https://evil.example" })).status,
        403
      )
      assert.strictEqual((yield* get("/", browserPage)).status, 200)
    })))

  it.live("serves no pages without WEB_DIR", () =>
    live(Effect.gen(function*() {
      const get = yield* serve({})
      assert.strictEqual((yield* get("/", browserPage)).status, 404)
      assert.strictEqual(yield* text(yield* get("/other")), "other")
    })))

  it.live("refuses to start when WEB_DIR holds no index.html file", () =>
    live(Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const path = yield* Path.Path
      const startOn = (dir: string) =>
        Layer.build(WebApp.layerConfig).pipe(
          Effect.provide([HttpRouter.layer, NodeHttpServer.layerHttpServices, config({ WEB_DIR: dir })]),
          Effect.flip
        )

      const empty = yield* fs.makeTempDirectoryScoped()
      assert.strictEqual((yield* startOn(empty))._tag, "WebAppNotBuilt")
      assert.strictEqual((yield* startOn(path.join(empty, "missing")))._tag, "WebAppNotBuilt")

      yield* fs.makeDirectory(path.join(empty, "index.html"))
      assert.strictEqual((yield* startOn(empty))._tag, "WebAppNotBuilt")
    })))
})

// The server as main.ts runs it: MCP on the server's copy of the Lake, sync on its history,
// and the pages, on a free port of this machine. Returns the port.
const realServer = Effect.fnUntraced(function*(webDir: string) {
  const fs = yield* FileSystem.FileSystem
  const history = yield* freshHistory
  const copy = yield* serverCopy(history, yield* fs.makeTempDirectoryScoped(), yield* Effect.scope)
  const context = yield* Layer.build(
    HttpRouter.serve(Layer.mergeAll(McpRoutes, SyncRoutes, WebApp.layerConfig), { disableLogger: true }).pipe(
      Layer.provide([
        Layer.succeedContext(copy.context),
        Layer.succeed(SyncHistory, history),
        BlobStore.layer(yield* fs.makeTempDirectoryScoped()),
        // The MCP tools that read the pipeline need its view to be built; these tests never call them.
        Layer.mock(PipelineView)({}),
        // ... and so does the tool that searches them.
        Layer.succeed(Search, idleSearch),
        idleGraph,
        config({ WEB_DIR: webDir })
      ]),
      Layer.provideMerge(NodeHttpServer.layer(createServer, { host: "127.0.0.1", port: 0 }))
    )
  )
  const { address } = Context.get(context, HttpServer.HttpServer)
  return Number(new URL(HttpServer.formatAddress(address)).port)
})

// A request to the real server on `port`, with its path sent exactly as written: `fetch`
// would resolve `/../` before sending it.
const rawRequest = (port: number, path: string, options: {
  readonly method?: string
  readonly headers?: Record<string, string>
  readonly body?: string
} = {}) =>
  Effect.callback<{ status: number; body: string }>((resume) => {
    const req = httpRequest(
      { host: "127.0.0.1", port, path, method: options.method ?? "GET", headers: options.headers ?? browserPage },
      (response) => {
        let body = ""
        response.setEncoding("utf8").on("data", (chunk: string) => (body += chunk)).on("end", () =>
          resume(Effect.succeed({ status: response.statusCode ?? 0, body })))
      }
    )
    req.on("error", (error) => resume(Effect.die(error)))
    req.end(options.body)
  })

describe("WebApp on the real server", () => {
  it.live("leaves /sync and /mcp working next to the pages", () =>
    live(Effect.gen(function*() {
      const port = yield* realServer(yield* build)

      const page = yield* rawRequest(port, "/types/x")
      assert.strictEqual(page.status, 200)
      assert.include(page.body, "Knowledge OS")

      const socket = yield* Effect.acquireRelease(
        Effect.sync(() => new WebSocket(`ws://127.0.0.1:${port}/sync`)),
        (socket) => Effect.sync(() => socket.close())
      )
      const opened = yield* Effect.callback<boolean>((resume) => {
        socket.addEventListener("open", () => resume(Effect.succeed(true)))
        socket.addEventListener("error", () => resume(Effect.succeed(false)))
      })
      assert.isTrue(opened, "the sync WebSocket opens")

      const mcp = yield* rawRequest(port, "/mcp", {
        method: "POST",
        headers: { "content-type": "application/json", accept: "application/json, text/event-stream" },
        body: JSON.stringify({
          jsonrpc: "2.0",
          id: 1,
          method: "initialize",
          params: { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "test", version: "1" } }
        })
      })
      assert.strictEqual(mcp.status, 200)
      assert.include(mcp.body, "knowledge-os")
    })), 60_000)

  it.live("keeps files outside the build out of reach", () =>
    live(Effect.gen(function*() {
      const port = yield* realServer(yield* build)
      for (const path of ["/../secret.txt", "/%2e%2e%2fsecret.txt", "/assets/..%2f..%2fsecret.txt"]) {
        const response = yield* rawRequest(port, path)
        assert.strictEqual(response.status, 404, path)
        assert.notInclude(response.body, "not for the web", path)
      }
    })), 60_000)
})
