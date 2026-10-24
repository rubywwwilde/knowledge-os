import { assert, describe, it, layer } from "@effect/vitest"
import { Api } from "@knowledge-os/domain/Api"
import { Effect, Layer } from "effect"
import { HttpRouter, HttpServer } from "effect/http"
import { HttpApiTest } from "effect/http-api"
import { ApiRoutes, SystemHandlers } from "./Http.ts"
import { isAllowedRequest } from "./LocalOnly.ts"
import { lakeAt } from "./testing.ts"

layer(Layer.mergeAll(SystemHandlers, HttpServer.layerServices))("system API", (it) => {
  it.effect("health answers with no content", () =>
    Effect.gen(function*() {
      const client = yield* HttpApiTest.groups(Api, ["system"])
      const result = yield* client.health()
      assert.isUndefined(result)
    }))
})

// The HTTP routes as the server runs them, on a fresh database, sent real requests.
const serveApi = Effect.acquireRelease(
  Effect.sync(() =>
    HttpRouter.toWebHandler(
      ApiRoutes.pipe(Layer.provide([lakeAt(":memory:"), HttpServer.layerServices])),
      { disableLogger: true }
    )
  ),
  (web) => Effect.promise(() => web.dispose())
).pipe(
  Effect.map(({ handler }) => (path: string, headers: Record<string, string>, body?: object) =>
    Effect.promise(() =>
      handler(
        new Request(`http://127.0.0.1:8100${path}`, {
          method: body === undefined ? "GET" : "POST",
          headers: { "content-type": "application/json", ...headers },
          ...(body === undefined ? {} : { body: JSON.stringify(body) })
        })
      )
    )
  )
)

describe("the HTTP API answers only this machine", () => {
  it.effect("serves the web app through Vite and programs on this machine", () =>
    Effect.gen(function*() {
      const send = yield* serveApi
      const fromWebApp = { host: "localhost:5173", origin: "http://localhost:5173" }
      const created = yield* send("/api/create_type", fromWebApp, { name: "books" })
      assert.strictEqual(created.status, 200)
      const read = yield* send("/api/get_schema", { host: "127.0.0.1:8100" })
      assert.strictEqual(read.status, 200)
    }).pipe(Effect.scoped))

  it.effect("refuses a page on another site and a rebound domain, and writes nothing", () =>
    Effect.gen(function*() {
      const send = yield* serveApi
      const crossSite = yield* send(
        "/api/create_type",
        { host: "127.0.0.1:8100", origin: "https://evil.example" },
        { name: "books" }
      )
      assert.strictEqual(crossSite.status, 403)
      const rebound = yield* send("/api/create_type", { host: "evil.example:8100" }, { name: "books" })
      assert.strictEqual(rebound.status, 403)
      const leak = yield* send("/api/get_schema", { host: "evil.example:8100" })
      assert.strictEqual(leak.status, 403)

      const read = yield* send("/api/get_schema", { host: "127.0.0.1:8100" })
      assert.deepStrictEqual(yield* Effect.promise(() => read.json()), {
        types: [], properties: [], options: [], attachments: [], effectiveProperties: [], warnings: []
      })
    }).pipe(Effect.scoped))

  it("takes only loopback names, wherever they sit in the header", () => {
    const local = (host: string | undefined, origin?: string) => isAllowedRequest({ host, origin })
    assert.isTrue(local("127.0.0.1:8100"))
    assert.isTrue(local("localhost"))
    assert.isTrue(local("[::1]:8100", "http://[::1]:5173"))
    assert.isFalse(local(undefined))
    assert.isFalse(local("localhost.evil.example"))
    assert.isFalse(local("127.0.0.1:8100@evil.example"))
    assert.isFalse(local("127.0.0.1:8100", "null"))
    assert.isFalse(local("127.0.0.1:8100", "http://localhost.evil.example"))
  })

  it("also takes the one host name ALLOWED_HOST names, and nothing beside it", () => {
    const viaTailscale = (host: string, origin?: string) =>
      isAllowedRequest({ host, origin }, "mac.example.ts.net")
    assert.isTrue(viaTailscale("mac.example.ts.net", "https://mac.example.ts.net"))
    assert.isTrue(viaTailscale("MAC.example.ts.net"))
    assert.isTrue(viaTailscale("localhost:5173", "http://localhost:5173"))
    assert.isFalse(viaTailscale("other.example.ts.net"))
    assert.isFalse(viaTailscale("mac.example.ts.net", "https://evil.example"))
    assert.isFalse(viaTailscale("mac.example.ts.net.evil.example"))
  })
})
