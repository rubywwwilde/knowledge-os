// The bytes of a content, to download and to show in a page: the route answers web requests in
// memory, on a real blob store in a temporary directory.
import { NodeHttpServer, NodeServices } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { contentId } from "@knowledge-os/lake/File"
import { Effect, FileSystem, Layer, Path, type Scope } from "effect"
import { HttpRouter } from "effect/http"
import { createHash } from "node:crypto"
import { lstat } from "node:fs/promises"
import { BlobStore } from "./BlobStore.ts"
import { ContentRoutes, partOf } from "./Content.ts"
import * as Look from "./Look.ts"

// Bytes that aren't text, and would run as a script if a browser took them for a page.
const page = new TextEncoder().encode("<script>alert(1)</script>\u0000\u00ff")

// A blob store holding `page`, taken in from a file with these permission bits, and the route on
// it. Returns the content's ID and a way to ask the route.
const servedFrom = Effect.fnUntraced(function*(mode: number) {
  const fs = yield* FileSystem.FileSystem
  const path = yield* Path.Path
  const directory = yield* fs.makeTempDirectoryScoped()
  const source = path.join(yield* fs.makeTempDirectoryScoped(), "page.html")
  yield* fs.writeFile(source, page)
  yield* fs.chmod(source, mode)
  const blobs = BlobStore.layer(path.join(directory, "blobs")).pipe(Layer.provide(NodeServices.layer))
  // The route's own store is built with the handler. This one only puts the bytes where that
  // one reads them: both are the same directory of plain files.
  // The store keeps a file only if it still looks as it did when it was listed (Look.ts).
  const listed = Look.of(yield* Effect.promise(() => lstat(source, { bigint: true })))
  const stored = yield* BlobStore.use((store) => store.put(source, listed)).pipe(Effect.provide(blobs))
  const { handler } = yield* Effect.acquireRelease(
    Effect.sync(() =>
      HttpRouter.toWebHandler(
        ContentRoutes.pipe(Layer.provide([blobs, NodeHttpServer.layerHttpServices])),
        { disableLogger: true }
      )
    ),
    (web) => Effect.promise(() => web.dispose())
  )
  const get = (address: string, headers: Record<string, string> = {}) =>
    Effect.promise(() =>
      handler(new Request(`http://127.0.0.1${address}`, { headers: { host: "127.0.0.1:8100", ...headers } }))
    )
  return { id: stored.contentId, get, root: path.join(directory, "blobs") }
})
const served = servedFrom(0o644)

const live = <A, E>(effect: Effect.Effect<A, E, FileSystem.FileSystem | Path.Path | Scope.Scope>) =>
  effect.pipe(Effect.scoped, Effect.provide(NodeServices.layer))

const bytes = (response: Response) => Effect.promise(() => response.arrayBuffer()).pipe(Effect.map((b) => new Uint8Array(b)))

describe("Content", () => {
  it.live("gives the bytes of a content exactly, as a download a browser won't run", () =>
    live(Effect.gen(function*() {
      const { get, id } = yield* served
      assert.strictEqual(id, contentId(createHash("sha256").update(page).digest("hex")))

      const response = yield* get(`/content/${id}`)
      assert.strictEqual(response.status, 200)
      assert.deepStrictEqual(yield* bytes(response), page)
      assert.strictEqual(response.headers.get("content-type"), "application/octet-stream")
      assert.strictEqual(response.headers.get("content-disposition"), "attachment")
      assert.strictEqual(response.headers.get("x-content-type-options"), "nosniff")
      assert.strictEqual(response.headers.get("content-length"), String(page.length))

      // A browser may write the colon as %3A.
      const encoded = yield* get(`/content/${encodeURIComponent(id)}`)
      assert.strictEqual(encoded.status, 200)
      assert.deepStrictEqual(yield* bytes(encoded), page)
    })))

  it.live("answers 404 for a content the store doesn't have, and for what isn't a content ID", () =>
    live(Effect.gen(function*() {
      const { get } = yield* served
      const unknown = yield* get(`/content/${contentId("0".repeat(64))}`)
      assert.strictEqual(unknown.status, 404)
      assert.strictEqual(yield* Effect.promise(() => unknown.text()), "The server has no bytes for this content.")
      // Nothing but a content ID names a file in the store: not a path out of it, nor the
      // directory of copies on their way in.
      for (const address of ["/content/incoming", "/content/..%2Fsecret", "/content/sha256:ABC", "/content/"]) {
        assert.strictEqual((yield* get(address)).status, 404, address)
      }
    })))

  it.live("gives the bytes under their own type only for what a browser shows without running it", () =>
    live(Effect.gen(function*() {
      const { get, id } = yield* served
      for (const type of ["image/png", "application/pdf", "audio/mpeg", "video/mp4"]) {
        const response = yield* get(`/content/${id}?type=${encodeURIComponent(type)}`)
        assert.strictEqual(response.status, 200, type)
        assert.strictEqual(response.headers.get("content-type"), type)
        assert.strictEqual(response.headers.get("content-disposition"), "inline")
        assert.strictEqual(response.headers.get("x-content-type-options"), "nosniff")
        assert.deepStrictEqual(yield* bytes(response), page)
      }
      // A page, a picture that can carry scripts, text, and anything unknown: never in place.
      for (const type of ["text/html", "image/svg+xml", "text/plain", "application/zip", "", "x", "constructor"]) {
        const response = yield* get(`/content/${id}?type=${encodeURIComponent(type)}`)
        assert.strictEqual(response.status, 400, type)
        // The answer is the refusal in words, not the file's bytes.
        assert.match(yield* Effect.promise(() => response.text()), /^Knowledge OS gives bytes under their own type only/)
      }
      assert.strictEqual((yield* get(`/content/${id}?type=image/png&type=text/html`)).status, 400)
    })))

  it.live("gives a part of the bytes when asked for a range", () =>
    live(Effect.gen(function*() {
      const { get, id } = yield* served
      const size = page.length
      const whole = yield* get(`/content/${id}`)
      assert.strictEqual(whole.headers.get("accept-ranges"), "bytes")

      assert.deepStrictEqual(yield* bytes(whole), page)
      const start = yield* get(`/content/${id}`, { range: "bytes=0-7" })
      assert.strictEqual(start.status, 206)
      assert.strictEqual(start.headers.get("content-range"), `bytes 0-7/${size}`)
      assert.strictEqual(start.headers.get("content-length"), "8")
      assert.deepStrictEqual(yield* bytes(start), page.slice(0, 8))

      const rest = yield* get(`/content/${id}?type=video/mp4`, { range: "bytes=8-" })
      assert.strictEqual(rest.status, 206)
      assert.strictEqual(rest.headers.get("content-type"), "video/mp4")
      assert.strictEqual(rest.headers.get("content-range"), `bytes 8-${size - 1}/${size}`)
      assert.deepStrictEqual(yield* bytes(rest), page.slice(8))

      const outside = yield* get(`/content/${id}`, { range: `bytes=${size}-` })
      assert.strictEqual(outside.status, 416)
      assert.strictEqual(outside.headers.get("content-range"), `bytes */${size}`)
    })))

  // The blob of such a file can only be read too: a clone and a full copy both keep the file's
  // permission bits.
  it.live("gives the bytes of a file that can only be read, whole and in part", () =>
    live(Effect.gen(function*() {
      const { get, id } = yield* servedFrom(0o444)
      const whole = yield* get(`/content/${id}`)
      assert.strictEqual(whole.status, 200)
      assert.deepStrictEqual(yield* bytes(whole), page)
      const part = yield* get(`/content/${id}`, { range: "bytes=8-15" })
      assert.strictEqual(part.status, 206)
      assert.deepStrictEqual(yield* bytes(part), page.slice(8, 16))
    })))

  it("reads a Range header as a first byte and a length", () => {
    assert.strictEqual(partOf(undefined, 10), "whole")
    assert.deepStrictEqual(partOf("bytes=0-3", 10), { start: 0, length: 4 })
    assert.deepStrictEqual(partOf("bytes=4-", 10), { start: 4, length: 6 })
    // The last three bytes, and more than there are.
    assert.deepStrictEqual(partOf("bytes=-3", 10), { start: 7, length: 3 })
    assert.deepStrictEqual(partOf("bytes=-30", 10), { start: 0, length: 10 })
    // An end past the last byte stops at it.
    assert.deepStrictEqual(partOf("bytes=8-99", 10), { start: 8, length: 2 })
    assert.strictEqual(partOf("bytes=10-", 10), "none")
    assert.strictEqual(partOf("bytes=5-2", 10), "none")
    assert.strictEqual(partOf("bytes=-0", 10), "none")
    assert.strictEqual(partOf("bytes=0-", 0), "none")
    // What this server doesn't follow gets the whole: several ranges, other units, nonsense.
    assert.strictEqual(partOf("bytes=0-1,4-5", 10), "whole")
    assert.strictEqual(partOf("lines=0-1", 10), "whole")
    assert.strictEqual(partOf("bytes=-", 10), "whole")
    assert.strictEqual(partOf("bytes=a-b", 10), "whole")
  })

  it.live("checks the whole file before a range and keeps the verified descriptor through delivery", () =>
    live(Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const { get, id, root } = yield* served
      const file = `${root}/${id.slice(7)}`
      const request = get(`/content/${id}`, { range: "bytes=0-3" })
      const verified = yield* request
      yield* fs.rename(file, `${file}.original`)
      const wrong = page.slice()
      wrong[0] = 0xff
      yield* fs.writeFile(file, wrong)
      assert.deepStrictEqual(yield* bytes(verified), page.slice(0, 4))
      assert.equal((yield* request).status, 404)
      yield* fs.remove(file)
      const tail = page.slice()
      tail[tail.length - 1] = 0xff
      yield* fs.writeFile(file, tail)
      assert.equal((yield* request).status, 404)
      yield* fs.remove(file)
      yield* fs.symlink(`${file}.original`, file)
      assert.equal((yield* request).status, 404)
      yield* fs.remove(file)
      assert.equal((yield* request).status, 404)
      yield* fs.rename(`${file}.original`, file)
      yield* fs.rename(root, `${root}.detached`)
      yield* fs.makeDirectory(`${root}/incoming`, { recursive: true })
      yield* fs.writeFile(file, page)
      assert.equal((yield* request).status, 404)
      yield* fs.rename(root, `${root}.other`)
      yield* fs.rename(`${root}.detached`, root)
      assert.deepStrictEqual(yield* bytes(yield* request), page.slice(0, 4))
    })))

  it.live("returns a unique operation for every handled response", () =>
    live(Effect.gen(function*() {
      const { get, id } = yield* served
      const seen = new Set<string>()
      for (const response of [
        yield* get(`/content/${id}`),
        yield* get(`/content/${id}`, { range: "bytes=0-7" }),
        yield* get(`/content/${id}`, { range: "bytes=9999-" }),
        yield* get(`/content/${id}?type=text/html`),
        yield* get("/content/invalid")
      ]) {
        const operation = response.headers.get("X-Operation-Id") ?? ""
        assert.match(operation, /^[0-9a-f-]{36}$/)
        assert.isFalse(seen.has(operation))
        seen.add(operation)
        yield* bytes(response)
      }
    })))

  it.live("answers only the owner's devices", () =>
    live(Effect.gen(function*() {
      const { get, id } = yield* served
      assert.strictEqual((yield* get(`/content/${id}`, { host: "evil.example" })).status, 403)
      assert.strictEqual((yield* get(`/content/${id}`, { origin: "https://evil.example" })).status, 403)
    })))
})
