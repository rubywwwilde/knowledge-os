// The built web app served by the server, next to a route that stands for sync and MCP.
import { NodeHttpServer, NodeServices } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { Effect, FileSystem, Layer, Path, type Scope } from "effect"
import { HttpRouter, HttpServerResponse } from "effect/http"
import * as WebApp from "./WebApp.ts"

// A build of the web app with a page, a script and SQLite's WebAssembly, as Vite writes it.
const build = Effect.gen(function*() {
  const fs = yield* FileSystem.FileSystem
  const path = yield* Path.Path
  const dir = yield* fs.makeTempDirectoryScoped()
  yield* fs.makeDirectory(path.join(dir, "assets"))
  yield* fs.writeFileString(path.join(dir, "index.html"), "<!doctype html><title>Knowledge OS</title>")
  yield* fs.writeFileString(path.join(dir, "assets", "index-abc123.js"), "console.log(1)")
  yield* fs.writeFileString(path.join(dir, "assets", "wa-sqlite-abc123.wasm"), "\0asm")
  return dir
})

// A route the pages must not take over, as `/sync` and `/mcp` are.
const OtherRoute = HttpRouter.add("GET", "/sync", HttpServerResponse.text("sync"))

// The pages from `dir` and the other route, answering web requests.
const serve = Effect.fnUntraced(function*(dir: string) {
  const { handler } = yield* Effect.acquireRelease(
    Effect.sync(() =>
      HttpRouter.toWebHandler(
        Layer.mergeAll(WebApp.layer(dir), OtherRoute).pipe(Layer.provide(NodeHttpServer.layerHttpServices)),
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

const live = <A, E>(effect: Effect.Effect<A, E, FileSystem.FileSystem | Path.Path | Scope.Scope>) =>
  effect.pipe(Effect.scoped, Effect.provide(NodeServices.layer))

const browserPage = { accept: "text/html,application/xhtml+xml" }

describe("WebApp", () => {
  it.live("serves the app's files with their types, asking the browser to check for changes", () =>
    live(Effect.gen(function*() {
      const get = yield* serve(yield* build)

      const page = yield* get("/", browserPage)
      assert.strictEqual(page.status, 200)
      assert.match(page.headers.get("content-type") ?? "", /^text\/html/)
      assert.strictEqual(page.headers.get("cache-control"), "no-cache")
      assert.include(yield* text(page), "Knowledge OS")

      const script = yield* get("/assets/index-abc123.js")
      assert.match(script.headers.get("content-type") ?? "", /^text\/javascript/)
      assert.strictEqual(yield* text(script), "console.log(1)")

      const wasm = yield* get("/assets/wa-sqlite-abc123.wasm")
      assert.strictEqual(wasm.headers.get("content-type"), "application/wasm")
    })))

  it.live("answers a page of the app with index.html, and a missing file with 404", () =>
    live(Effect.gen(function*() {
      const get = yield* serve(yield* build)

      const page = yield* get("/types/abc/objects", browserPage)
      assert.strictEqual(page.status, 200)
      assert.include(yield* text(page), "Knowledge OS")

      assert.strictEqual((yield* get("/assets/missing-abc123.js")).status, 404)
    })))

  it.live("leaves the server's other routes to them", () =>
    live(Effect.gen(function*() {
      const get = yield* serve(yield* build)
      assert.strictEqual(yield* text(yield* get("/sync", browserPage)), "sync")
    })))

  // A page whose domain points at 127.0.0.1 (DNS rebinding); see LocalOnly.ts.
  it.live("refuses requests addressed to another domain", () =>
    live(Effect.gen(function*() {
      const get = yield* serve(yield* build)
      assert.strictEqual((yield* get("/", { ...browserPage, host: "evil.example:8100" })).status, 403)
    })))

  it.live("refuses to start without a build", () =>
    live(Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const empty = yield* fs.makeTempDirectoryScoped()
      const error = yield* Layer.build(WebApp.layer(empty)).pipe(
        Effect.provide([HttpRouter.layer, NodeHttpServer.layerHttpServices]),
        Effect.flip
      )
      assert.strictEqual(error._tag, "WebAppNotBuilt")
    })))
})
