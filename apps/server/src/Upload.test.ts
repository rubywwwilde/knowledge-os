// A file uploaded in the web app: the route answers web requests in memory, on the server's copy
// of the Lake on a fresh history and a real blob store, both in temporary directories.
import { NodeHttpServer, NodeServices } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { owner } from "@knowledge-os/lake/Caller"
import { contentHash, contentId } from "@knowledge-os/lake/File"
import * as LakeStore from "@knowledge-os/lake/LakeStore"
import * as MediaType from "@knowledge-os/lake/MediaType"
import * as Queries from "@knowledge-os/lake/queries"
import { SystemTypeId } from "@knowledge-os/lake/SystemObjects"
import { Clock, Effect, FileSystem, Layer, Path, Predicate, type Scope } from "effect"
import { HttpRouter } from "effect/http"
import { createHash } from "node:crypto"
import { BlobStore } from "./BlobStore.ts"
import { ContentRoutes } from "./Content.ts"
import * as ServerLake from "./ServerLake.ts"
import { freshHistory, serverCopy } from "./testing.ts"
import { UploadRoutes, Uploads } from "./Upload.ts"

// Not text: a NUL and a byte that is no UTF-8, which must be kept as they are.
const bytes = new Uint8Array([0x25, 0x50, 0x44, 0x46, 0x00, 0xff, 0x0a])
const idOf = (content: Uint8Array) => contentId(createHash("sha256").update(content).digest("hex"))

// The name as Finder writes it: decomposed (NFD), which the object's name keeps.
const name = "Ёжик в тумане.pdf".normalize("NFD")

// The server as main.ts runs it, without the folder watch: its copy of the Lake, the blob store,
// and the routes for an upload and for a file's bytes. Among the uploads on their way in is a
// file that a server which stopped midway left.
const server = Effect.gen(function*() {
  const fs = yield* FileSystem.FileSystem
  const path = yield* Path.Path
  const history = yield* freshHistory
  const copy = yield* serverCopy(history, yield* fs.makeTempDirectoryScoped(), yield* Effect.scope)
  const blobDir = yield* fs.makeTempDirectoryScoped()
  const arriving = path.join(yield* fs.makeTempDirectoryScoped(), "uploads")
  yield* fs.makeDirectory(arriving)
  yield* fs.writeFileString(path.join(arriving, "left"), "half a file")
  const { handler } = yield* Effect.acquireRelease(
    Effect.sync(() =>
      HttpRouter.toWebHandler(
        Layer.mergeAll(UploadRoutes, ContentRoutes).pipe(
          Layer.provide([
            Layer.succeedContext(copy.context),
            Uploads.layer(arriving).pipe(Layer.provide(NodeServices.layer)),
            BlobStore.layer(blobDir).pipe(Layer.provide(NodeServices.layer)),
            NodeHttpServer.layerHttpServices,
            NodeServices.layer
          ])
        ),
        { disableLogger: true }
      )
    ),
    (web) => Effect.promise(() => web.dispose())
  )
  const ask = (address: string, init: RequestInit = {}) =>
    Effect.promise(async () => {
      const response = await handler(
        new Request(`http://127.0.0.1${address}`, { ...init, headers: { host: "127.0.0.1:8100", ...init.headers } })
      )
      return { status: response.status, body: new Uint8Array(await response.arrayBuffer()) }
    })
  // The answer to an upload, read as it comes: these tests are what checks its shape.
  const upload = (query: string, content: Uint8Array, headers: Record<string, string> = {}) =>
    ask(`/files${query}`, { method: "POST", body: content, headers }).pipe(
      Effect.map(({ body, status }): { status: number; json: any } => ({ status, json: JSON.parse(new TextDecoder().decode(body)) }))
    )
  // The files the Lake has, each with its object's name.
  const files = copy.run(LakeStore.LakeStore.use((store) =>
    Effect.sync(() =>
      store.run(Queries.elementsOf, SystemTypeId.file).map((object) => ({ name: object.name, ...store.run(Queries.file, object.id) }))
    )
  ))
  // The events the server's copy has pushed, leaving out the built-in objects it created when it
  // booted.
  const events = history.read(LakeStore.firstSpaceId, 0, 100_000).pipe(
    Effect.map(({ events }) =>
      events.map(({ event }) => event).filter((event) =>
        event.clientId === ServerLake.clientId &&
        !(Predicate.hasProperty(event.args, "channel") && event.args.channel === "system")
      )
    )
  )
  const blobs = Effect.map(fs.readDirectory(blobDir), (names) => names.filter((each) => each !== "incoming").sort())
  return { ask, upload, files, events, blobs, onTheirWayIn: fs.readDirectory(arriving) }
})

const live = <A, E>(effect: Effect.Effect<A, E, FileSystem.FileSystem | Path.Path | Scope.Scope>) =>
  effect.pipe(Effect.scoped, Effect.provide(NodeServices.layer))

describe("Upload", () => {
  it.live("records an uploaded file with no folder and no path, as the web app, and keeps its bytes", () =>
    live(Effect.gen(function*() {
      const { ask, blobs, events, files, onTheirWayIn, upload } = yield* server
      // 14 November 2026, 10:10:32 and a half in UTC.
      const modified = Date.UTC(2026, 10, 14, 10, 10, 32, 500)
      const answer = yield* upload(`?name=${encodeURIComponent(name)}&modified=${modified}`, bytes)
      assert.strictEqual(answer.status, 200)

      assert.deepStrictEqual(yield* files, [{
        id: answer.json.id,
        name,
        version: { contentId: idOf(bytes), size: bytes.length, modifiedAt: "2026-11-14T10:10:32Z" },
        folderId: null,
        path: null,
        gone: false,
        mediaType: MediaType.unknown
      }])
      // The bytes are in the blob store under their hash, and come down as they went up.
      assert.deepStrictEqual(yield* blobs, [contentHash(idOf(bytes))])
      assert.deepStrictEqual((yield* ask(`/content/${idOf(bytes)}`)).body, bytes)
      // Nothing is left of the file on its way in, nor of what a stopped server left.
      assert.deepStrictEqual(yield* onTheirWayIn, [])

      const made = yield* events
      assert.deepStrictEqual(made.map((event) => event.name), ["v1.ObjectCreated", "v1.FileVersionStarted"])
      for (const event of made) {
        assert.deepInclude(event.args as object, { channel: "ui", client: null, person: owner })
      }
    })), 60_000)

  it.live("makes a new file of every upload, and stores the same bytes once", () =>
    live(Effect.gen(function*() {
      const { blobs, files, upload } = yield* server
      const first = yield* upload("?name=a.txt", bytes)
      const second = yield* upload("?name=a.txt", bytes)
      // An empty file with no name, and no modification time: it gets the time of the upload.
      const before = yield* Clock.currentTimeMillis
      const empty = yield* upload("", new Uint8Array())
      assert.deepStrictEqual([first.status, second.status, empty.status], [200, 200, 200])
      assert.notStrictEqual(first.json.id, second.json.id)

      const recorded = yield* files
      assert.deepStrictEqual(recorded.map((file) => [file.id, file.name, file.version?.contentId, file.version?.size]), [
        [first.json.id, "a.txt", idOf(bytes), bytes.length],
        [second.json.id, "a.txt", idOf(bytes), bytes.length],
        [empty.json.id, "", idOf(new Uint8Array()), 0]
      ])
      const at = Date.parse(recorded[2]?.version?.modifiedAt ?? "")
      // To the second, so it can be up to a second before the upload started.
      assert.isTrue(at > before - 1000 && at <= (yield* Clock.currentTimeMillis), `${at} is the time of the upload`)
      assert.deepStrictEqual(yield* blobs, [contentHash(idOf(bytes)), contentHash(idOf(new Uint8Array()))].sort())
    })), 60_000)

  it.live("refuses a request it can't take, in words, and records nothing", () =>
    live(Effect.gen(function*() {
      const { ask, blobs, files, onTheirWayIn, upload } = yield* server
      const malformed = { status: 400, json: { message: "The request isn't what the server takes here." } }
      // A time that isn't a number, a name given twice, and a time no calendar has.
      assert.deepStrictEqual(yield* upload("?name=a.txt&modified=yesterday", bytes), malformed)
      assert.deepStrictEqual(yield* upload("?name=a.txt&name=b.txt", bytes), malformed)
      assert.deepStrictEqual(yield* upload("?name=a.txt&modified=1e20", bytes), malformed)
      // A time the Lake doesn't take: the operation's own words.
      const far = yield* upload(`?name=a.txt&modified=${Date.UTC(12026, 0, 1)}`, bytes)
      assert.strictEqual(far.status, 400)
      assert.match(far.json.message, /A modification time is written in UTC to the second/)

      // Fewer bytes than the request said: the connection broke on the way.
      assert.deepStrictEqual(yield* upload("?name=a.txt", bytes, { "content-length": String(bytes.length + 1) }), {
        status: 400,
        json: { message: "The upload stopped before the whole file arrived. Upload it again." }
      })

      // Only the owner's devices.
      for (const headers of [{ host: "evil.example" }, { origin: "https://evil.example" }]) {
        assert.strictEqual((yield* ask("/files?name=a.txt", { method: "POST", body: bytes, headers })).status, 403)
      }

      assert.deepStrictEqual(yield* files, [])
      assert.deepStrictEqual(yield* onTheirWayIn, [])
      // The file that only the Lake refused is in the blob store: nothing is deleted from it.
      assert.deepStrictEqual(yield* blobs, [contentHash(idOf(bytes))])
    })), 60_000)
})
