// What the request log says, and that nothing a person typed gets into it (RequestLog.ts).
import { NodeHttpServer } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { Effect, Layer, Logger, References } from "effect"
import { HttpClient, HttpServer, HttpServerRequest, HttpServerResponse } from "effect/http"
import { readdirSync, readFileSync } from "node:fs"
import { kindOf, requestLog } from "./RequestLog.ts"

const planted = "Marker-Yurt-Кобыз"

describe("the address in the request log", () => {
  it("keeps the words of the app's routes, and nothing else", () => {
    assert.strictEqual(kindOf("/"), "/")
    assert.strictEqual(kindOf("/files?name=" + planted), "/files")
    assert.strictEqual(kindOf(`/content/sha256:${"a".repeat(64)}`), "/content/*")
    assert.strictEqual(kindOf(`/w/${planted}/notes/search`), "/w/*/notes/search")
    assert.strictEqual(kindOf(`/${planted}`), "/*")
    assert.strictEqual(kindOf(`/${encodeURIComponent(planted)}/files#${planted}`), "/*/files")
    assert.strictEqual(kindOf(`http://${planted}/files`), "*//*/files")
    assert.strictEqual(kindOf(`${"/files".repeat(8)}/${planted}/${planted}`), `${"/files".repeat(8)}/*`)
  })

  it("knows every route of the server", () => {
    const here = new URL(".", import.meta.url)
    const routes = readdirSync(here).filter((name) => name.endsWith(".ts") && !name.endsWith(".test.ts")).flatMap((name) =>
      [...readFileSync(new URL(name, here), "utf8").matchAll(/(?:router\.add\(\s*"[A-Z]+",\s*|\bpath: )"(\/[^"]+)"/g)]
        .flatMap(([, route]) => route === undefined ? [] : [route]))
    assert.isAtLeast(routes.length, 20)
    // The dispatcher's own, which no router has (Workspaces.ts, Access.ts).
    routes.push("/workspaces", ...[...readFileSync(new URL("./Access.ts", here), "utf8").matchAll(/case "(\/[^"]+)"/g)].map(([, route]) => route!))
    assert.include(routes, "/access/keys/remove")
    for (const route of routes) assert.strictEqual(kindOf(route), route.replaceAll(/:\w+/g, "*"), route)
  })
})

describe("the request log", () => {
  // The answer to a request, and the lines the server's log got meanwhile.
  const asked = <E>(app: Effect.Effect<HttpServerResponse.HttpServerResponse, E, HttpServerRequest.HttpServerRequest>, path: string) =>
    Effect.gen(function*() {
      const lines: Array<{ message: string; url: unknown; status: unknown }> = []
      const log = Logger.layer([Logger.make(({ fiber, message }) => {
        const told = fiber.getRef(References.CurrentLogAnnotations)
        if ("http.url" in told) lines.push({ message: String(message), url: told["http.url"], status: told["http.status"] })
      })])
      const status = yield* Effect.gen(function*() {
        return (yield* HttpClient.get(path)).status
      }).pipe(Effect.provide(HttpServer.serve(app, requestLog).pipe(Layer.provideMerge(NodeHttpServer.layerTest), Layer.provideMerge(log))))
      return { status, lines }
    })

  it.live("has one line for an answered request", () =>
    Effect.gen(function*() {
      const { lines, status } = yield* asked(Effect.succeed(HttpServerResponse.text(planted)), `/notes/${planted}?q=${planted}`)
      assert.strictEqual(status, 200)
      assert.deepStrictEqual(lines, [{ message: "Sent HTTP response", url: "/notes/*", status: 200 }])
    }))

  it.live("names the class and the place of an error, and not its message", () =>
    Effect.gen(function*() {
      const { lines, status } = yield* asked(Effect.sync(() => { throw new TypeError(`no such text: ${planted}\nand ${planted}`) }), "/files")
      assert.strictEqual(status, 500)
      assert.lengthOf(lines, 1)
      assert.match(lines[0]?.message ?? "", /^HTTP request failed: TypeError at RequestLog\.test\.ts:\d+$/)
      assert.strictEqual(lines[0]?.status, 500)
      // A message that looks like a place in the code, and a very long one, which must not hold up the server either.
      const posed = yield* asked(Effect.sync(() => { throw new TypeError(`x\n    at ${planted}.js:12`) }), "/files")
      assert.match(posed.lines[0]?.message ?? "", /^HTTP request failed: TypeError at RequestLog\.test\.ts:\d+$/)
      const began = performance.now()
      const long = yield* asked(Effect.sync(() => { throw new TypeError(`\n    at ${"a".repeat(300_000)}`) }), "/files")
      assert.match(long.lines[0]?.message ?? "", /^HTTP request failed: TypeError at RequestLog\.test\.ts:\d+$/)
      assert.isBelow(performance.now() - began, 5_000)
      const refused = yield* asked(Effect.fail({ _tag: "Refused", message: planted }), "/files")
      assert.deepStrictEqual(refused.lines.map(({ message }) => message), ["HTTP request failed: Refused"])
    }))
})
