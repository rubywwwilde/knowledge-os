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
import { Files, Folders, type Lake, Objects } from "@knowledge-os/lake/operations"
import { MaterializeError, SqliteError, UnknownError } from "@livestore/common"
import { Clock, Context, Effect, FileSystem, Layer, Logger, Path, Predicate, type Scope } from "effect"
import { vi } from "vitest"
import { HttpRouter } from "effect/http"
import { createHash } from "node:crypto"
import { BlobStore } from "./BlobStore.ts"
import { ContentRoutes } from "./Content.ts"
import * as ServerLake from "./ServerLake.ts"
import { eventually, freshHistory, serverCopy } from "./testing.ts"
import { UploadRoutes, Uploads } from "./Upload.ts"
import { SyncHistory } from "./SyncHistory.ts"
import { CurrentWorkspace } from "./Workspace.ts"
import { UploadedAs, UploadHandoff } from "./UploadNames.ts"

// Not text: a NUL and a byte that is no UTF-8, which must be kept as they are.
const bytes = new Uint8Array([0x25, 0x50, 0x44, 0x46, 0x00, 0xff, 0x0a])
const idOf = (content: Uint8Array) => contentId(createHash("sha256").update(content).digest("hex"))

// The name as Finder writes it: decomposed (NFD), which the object's name keeps.
const name = "Ёжик в тумане.pdf".normalize("NFD")

// The server as main.ts runs it, without the folder watch: its copy of the Lake, the blob store,
// and the routes for an upload and for a file's bytes. Among the uploads on their way in is a
// file that a server which stopped midway left.
type Upload = { readonly fileId: string; readonly contentId: string; readonly name: string | undefined }
type Handoff = (upload: Upload) => Effect.Effect<void>

// `handoff` is what the pipeline layer does with a recorded upload; the default does nothing, as without a pipeline.
// `serving` changes the Lake's services the route gets, such as to make them fail; the default serves them as they are.
const serverWith = (
  handoff?: Handoff,
  serving: (context: Context.Context<Lake | LakeStore.LakeStore>) => Context.Context<Lake | LakeStore.LakeStore> = (context) =>
    context,
  setupId?: string,
  delay?: () => boolean,
  // The name each file was first uploaded with, as the pipeline layer keeps it; the default keeps none.
  names?: (id: string) => string | undefined
) => Effect.gen(function*() {
  const fs = yield* FileSystem.FileSystem
  const path = yield* Path.Path
  const original = yield* freshHistory
  const history: SyncHistory["Service"] = {
    ...original,
    appendLocal: (id, batch) => Effect.gen(function*() {
      while (delay?.() && batch.some((event) => event.name === "v1.FileVersionStarted")) yield* Effect.sleep("25 millis")
      return yield* original.appendLocal!(id, batch)
    })
  }
  const workspace = yield* CurrentWorkspace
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
            Layer.succeedContext(serving(copy.context)),
            Layer.succeed(SyncHistory, history),
            ...(setupId ? [Layer.succeed(CurrentWorkspace, {
              ...workspace, checkInput: Object.assign(() => undefined, { setupId })
            })] : []),
            Uploads.layer(arriving).pipe(Layer.provide(NodeServices.layer)),
            BlobStore.layer(blobDir).pipe(Layer.provide(NodeServices.layer)),
            NodeHttpServer.layerHttpServices,
            NodeServices.layer,
            ...(handoff === undefined ? [] : [Layer.succeed(UploadHandoff, handoff)]),
            ...(names === undefined ? [] : [Layer.succeed(UploadedAs, names)])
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
      return { operation: response.headers.get("x-operation-id"), status: response.status, body: new Uint8Array(await response.arrayBuffer()) }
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
  return { run: copy.run, blobDir, arriving, ask, upload, files, events, blobs, onTheirWayIn: fs.readDirectory(arriving) }
})
const server = serverWith()

const live = <A, E>(effect: Effect.Effect<A, E, FileSystem.FileSystem | Path.Path | Scope.Scope>) =>
  effect.pipe(Effect.scoped, Effect.provide(NodeServices.layer))

const setup = "338b0a67-3625-42d9-9c4b-4f163fd51261"
const headers = (key: string) => ({ "x-kwiz-setup": setup, "idempotency-key": key })
describe("Upload", () => {
  it.effect("says in the log that its directory can't be used, and not where that lies", () => {
    const said: Array<string> = []
    const log = Logger.layer([Logger.make(({ message }) => { said.push(String(message)) })])
    return live(Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const file = yield* fs.makeTempFileScoped()
      yield* Layer.build(Uploads.layer(`${file}/uploads`)).pipe(Effect.flip, Effect.provide(log))
      assert.deepStrictEqual(said, ["The directory for uploads, in DATA_DIR, can't be used."])
    }))
  })

  it.live("serializes receipts, explicit revisions and copies, including ABA and stale bases", () =>
    live(Effect.gen(function*() {
      const sent: Array<Upload> = []
      const { upload, events, files, blobs } = yield* serverWith(
        (data) => Effect.sync(() => { sent.push(data) }), undefined, setup
      )
      const q = "?name=a.txt&modified=0"
      const first = upload(q, bytes, headers("a"))
      const both = yield* Effect.all([first, first], { concurrency: 2 })
      assert.deepStrictEqual(both.map((r) => r.status), [200, 200])
      assert.deepStrictEqual(both.map((r) => r.json.replayed).sort(), [false, true])
      const a = both[0]!.json
      assert.lengthOf(sent, 1)
      assert.lengthOf(yield* files, 1)
      assert.strictEqual((yield* upload("?name=a.txt", bytes, headers("a"))).json.code, "key_conflict")
      const b = new Uint8Array(bytes).reverse()
      assert.strictEqual((yield* upload(q, b, headers("a"))).json.code, "key_conflict")
      const choice = yield* upload(q, b)
      assert.strictEqual(choice.status, 409)
      assert.strictEqual(choice.json.candidates[0].sameContent, false)
      assert.strictEqual(choice.json.expectedContentId, idOf(b))
      assert.lengthOf(yield* blobs, 1)
      const revise = (base: number, body: Uint8Array, key: string) =>
        upload(q + "&action=version&fileId=" + a.id + "&baseVersion=" + base + "&expectedContentId=" + idOf(body), body, headers(key))
      const second = revise(a.version, b, "b")
      const next = (yield* second).json
      assert.strictEqual(next.id, a.id)
      assert.strictEqual((yield* upload(q, bytes)).json.candidates[0].earlierMatch, true)
      const latest = (yield* revise(next.version, bytes, "again")).json
      assert.isAbove(latest.version, next.version)
      assert.deepStrictEqual((yield* second).json, { ...next, replayed: true })
      assert.strictEqual((yield* revise(a.version, b, "old")).json.code, "stale_base")
      const copy = upload(q + "&action=copy&expectedContentId=" + idOf(bytes), bytes, headers("copy"))
      const extra = (yield* copy).json
      assert.notStrictEqual(extra.id, a.id)
      assert.deepStrictEqual((yield* copy).json, { ...extra, replayed: true })
      const race = yield* Effect.all([revise(latest.version, b, "c"), revise(latest.version, b, "d")], { concurrency: 2 })
      assert.deepStrictEqual(race.map((r) => r.status).sort(), [200, 409])
      assert.lengthOf(sent, 5)
      assert.lengthOf(yield* files, 2)
      assert.lengthOf(yield* events, 7)
      assert.lengthOf(yield* blobs, 2)
    })), 60_000)

  it.live("requires the addressed setup and refuses malformed or unsupported choices before staging", () =>
    live(Effect.gen(function*() {
      const { upload, files, arriving } = yield* serverWith(undefined, undefined, setup)
      const fs = yield* FileSystem.FileSystem
      yield* fs.rename(arriving, arriving + "-away")
      for (const q of ["?action=copy", "?action=unknown", "?fileId=bad", "?modified=3.2", "?name=a&name=b", "?baseContentId=" + idOf(bytes)]) {
        assert.strictEqual((yield* upload(q, bytes, headers("bad"))).status, 400)
      }
      assert.strictEqual((yield* upload("", bytes, { "idempotency-key": "a" })).status, 400)
      assert.strictEqual((yield* upload("", bytes, { "x-kwiz-setup": setup.replace("33", "44") })).json.code, "setup_mismatch")
      assert.lengthOf(yield* files, 0)
      const ordinary = yield* server
      assert.strictEqual((yield* ordinary.upload("", bytes, headers("a"))).status, 400)
    })), 60_000)

  it.live("matches the original trimmed spelling, hides Trash and leaves legacy requests unkeyed", () =>
    live(Effect.gen(function*() {
      const { upload, run, blobs } = yield* serverWith(undefined, undefined, setup)
      const q = "?name=setup.txt"
      const request = upload(q, bytes, headers("first"))
      const { id } = (yield* request).json
      yield* run(Objects.rename({ id, name: "changed" }))
      const match = (yield* upload("?name=+setup.txt+", bytes)).json.candidates[0]
      assert.strictEqual(match.name, "changed")
      assert.strictEqual(match.sameContent, true)
      yield* run(Objects.trash({ id }))
      assert.deepStrictEqual((yield* upload(q, bytes)).json.candidates, [])
      assert.strictEqual((yield* request).json.code, "trashed")
      const alternate = yield* upload(q + "&action=copy&expectedContentId=" + idOf(bytes), bytes, headers("other"))
      assert.notStrictEqual(alternate.json.id, id)
      assert.strictEqual(alternate.status, 200)
      const unnamed = yield* upload("", bytes)
      assert.deepStrictEqual(Object.keys(unnamed.json), ["id"])
      assert.strictEqual((yield* upload("?name=", bytes)).json.candidates[0].id, unnamed.json.id)
      assert.lengthOf(yield* blobs, 1)
    })), 60_000)

  it.live("never admits a second write while a disk commit awaits history confirmation", () =>
    live(Effect.gen(function*() {
      let waiting = true
      const { upload, files, events } = yield* serverWith(undefined, undefined, setup, () => waiting)
      const request = upload("", bytes, headers("delay"))
      assert.strictEqual((yield* request).status, 500)
      assert.strictEqual((yield* request).status, 500)
      assert.lengthOf(yield* files, 1)
      waiting = false
      assert.strictEqual((yield* request).json.replayed, true)
      assert.lengthOf(yield* events, 2)
    })), 60_000)

  it.live("refuses displaced staging before saving and lets the same request retry", () =>
    live(Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const { ask, arriving, blobDir, files, onTheirWayIn } = yield* server
      const post = ask("/files?name=memo.md", { method: "POST", body: bytes })
      // Build the in-memory server before moving its directories.
      const bad = yield* ask("/files?modified=no", { method: "POST", body: bytes })
      assert.strictEqual(bad.status, 400)
      const ids = new Set([bad.operation])
      for (const dir of [arriving, blobDir + "/incoming", blobDir]) {
        const away = dir + "-away"
        yield* fs.rename(dir, away)
        for (const replacement of ["absent", "copy", "link"]) {
          if (replacement === "copy") yield* fs.copy(away, dir)
          if (replacement === "link") yield* fs.symlink(away, dir)
          const response = yield* post
          assert.strictEqual(response.status, 500)
          assert.match(new TextDecoder().decode(response.body), /Restore the original storage/)
          assert.isString(response.operation)
          assert.isFalse(ids.has(response.operation))
          ids.add(response.operation)
          if (replacement !== "absent") yield* fs.remove(dir, { recursive: true })
          assert.deepStrictEqual(yield* files, [])
        }
        yield* fs.rename(away, dir)
        assert.deepStrictEqual(yield* onTheirWayIn, [])
      }
      assert.strictEqual((yield* post).status, 200)
      assert.lengthOf(yield* files, 1)
    })), 60_000)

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

  it.live("makes a new file of an upload that matches nothing, and stores the same bytes once", () =>
    live(Effect.gen(function*() {
      const { blobs, files, upload } = yield* server
      const first = yield* upload("?name=a.txt", bytes)
      const same = yield* upload("?name=a.txt", bytes)
      // The same bytes ask before anything is recorded (below); an upload copied on purpose is a file of its own.
      const copy = yield* upload("?name=a.txt&action=copy&expectedContentId=" + idOf(bytes), bytes)
      // An empty file with no name, and no modification time: it gets the time of the upload. The bytes of an empty
      // file say nothing of another empty file without the name.
      const before = yield* Clock.currentTimeMillis
      const empty = yield* upload("", new Uint8Array())
      const another = yield* upload("", new Uint8Array())
      assert.deepStrictEqual([first.status, same.status, copy.status, empty.status, another.status], [200, 409, 200, 200, 200])
      assert.notStrictEqual(first.json.id, copy.json.id)

      const recorded = yield* files
      assert.deepStrictEqual(recorded.map((file) => [file.id, file.name, file.version?.contentId, file.version?.size]), [
        [first.json.id, "a.txt", idOf(bytes), bytes.length],
        [copy.json.id, "a.txt", idOf(bytes), bytes.length],
        [empty.json.id, "", idOf(new Uint8Array()), 0],
        [another.json.id, "", idOf(new Uint8Array()), 0]
      ])
      const at = Date.parse(recorded[2]?.version?.modifiedAt ?? "")
      // To the second, so it can be up to a second before the upload started.
      assert.isTrue(at > before - 1000 && at <= (yield* Clock.currentTimeMillis), `${at} is the time of the upload`)
      assert.deepStrictEqual(yield* blobs, [contentHash(idOf(bytes)), contentHash(idOf(new Uint8Array()))].sort())
    })), 60_000)

  describe("a repeated upload asks", () => {
    const other = new Uint8Array(bytes).reverse()
    const third = new Uint8Array([1, 2, 3, 4])

    it.live("for the same bytes under any name, in an earlier version, or a name, and records nothing before the choice", () =>
      live(Effect.gen(function*() {
        const sent: Array<Upload> = []
        const kept = new Map<string, string | undefined>()
        const { blobs, events, files, run, upload } = yield* serverWith(
          (data) => Effect.sync(() => { sent.push(data); kept.set(data.fileId, data.name) }), undefined, undefined, undefined,
          (id) => kept.get(id)
        )
        const first = (yield* upload("?name=a.txt", bytes)).json
        const recordedBefore = (yield* events).length
        const quiet = <A>(answer: { status: number; json: A }) => answer
        // The same bytes under the same name, under another name, and the same name with other bytes.
        const sameBoth = quiet(yield* upload("?name=a.txt", bytes))
        assert.strictEqual(sameBoth.status, 409)
        assert.deepInclude(sameBoth.json, { code: "choice_required", expectedContentId: idOf(bytes), more: 0 })
        assert.deepStrictEqual(sameBoth.json.candidates.map((c: any) => [c.id, c.name, c.path, c.gone, c.trashed, c.contentId, c.sameContent, c.earlierMatch]),
          [[first.id, "a.txt", null, false, false, idOf(bytes), true, false]])
        assert.deepStrictEqual(Object.keys(sameBoth.json.candidates[0]).sort(),
          ["contentId", "earlierMatch", "gone", "id", "modifiedAt", "name", "path", "sameContent", "size", "trashed"])
        const elsewhere = yield* upload("?name=renamed-on-the-way.txt", bytes)
        assert.strictEqual(elsewhere.json.candidates[0].id, first.id)
        assert.isTrue(elsewhere.json.candidates[0].sameContent)
        const otherBytes = yield* upload("?name=a.txt", other)
        assert.strictEqual(otherBytes.status, 409)
        assert.deepInclude(otherBytes.json.candidates[0], { id: first.id, sameContent: false, earlierMatch: false })
        // Nothing was recorded, handed over or put in the blob store for the questions.
        assert.lengthOf(yield* files, 1)
        assert.lengthOf(yield* events, recordedBefore)
        assert.lengthOf(sent, 1)
        assert.lengthOf(yield* blobs, 1)
        // Other bytes under another name make a file of their own, as before.
        assert.strictEqual((yield* upload("?name=b.txt", third)).status, 200)

        // A new version, then the first bytes again: they were an earlier version of the file.
        const version = yield* upload(
          `?name=a.txt&action=version&fileId=${first.id}&baseContentId=${idOf(bytes)}&expectedContentId=${idOf(other)}`, other
        )
        assert.strictEqual(version.status, 200)
        const earlier = (yield* upload("?name=again.txt", bytes))
        assert.strictEqual(earlier.status, 409)
        assert.deepInclude(earlier.json.candidates[0], { id: first.id, sameContent: false, earlierMatch: true, contentId: idOf(other) })

        // The file in a watched folder holds bytes that a person uploads: it is named, and gone from its folder is said.
        const folder = yield* run(Folders.record({ name: "Library" }))
        const watched = yield* run(Files.record({
          placement: { folderId: folder.id, path: "notes/watched.md" },
          version: { contentId: idOf(new Uint8Array([9, 9])), size: 2, modifiedAt: "2026-11-30T09:00:00Z" }
        }))
        const hit = yield* upload("?name=whatever.md", new Uint8Array([9, 9]))
        assert.strictEqual(hit.status, 409)
        assert.deepInclude(hit.json.candidates[0], { id: watched.id, path: "notes/watched.md", gone: false, sameContent: true })
        yield* run(Files.markGone({ id: watched.id }))
        assert.isTrue((yield* upload("?name=whatever.md", new Uint8Array([9, 9]))).json.candidates[0].gone)
        // Its name is not compared: other bytes under its name are a file of their own.
        assert.strictEqual((yield* upload("?name=watched.md", new Uint8Array([8]))).status, 200)
      })), 60_000)

    it.live("with the trash named only for the same bytes, and only when nothing outside it matches", () =>
      live(Effect.gen(function*() {
        const { files, run, upload } = yield* server
        const first = (yield* upload("?name=a.txt", bytes)).json
        yield* run(Objects.trash({ id: first.id }))
        // The only holder is in the trash: it is named, as in the trash; the same name with other bytes does not name it.
        const hit = yield* upload("?name=a.txt", bytes)
        assert.strictEqual(hit.status, 409)
        assert.deepInclude(hit.json.candidates[0], { id: first.id, trashed: true, sameContent: true })
        assert.isTrue(Object.hasOwn(hit.json, "more"))
        assert.strictEqual((yield* upload("?name=a.txt", other)).status, 200)
        // A separate copy is always offered; with it, a file outside the trash matches and the trash is not named.
        const copy = (yield* upload("?name=a.txt&action=copy&expectedContentId=" + idOf(bytes), bytes)).json
        const again = yield* upload("?name=c.txt", bytes)
        assert.deepStrictEqual(again.json.candidates.map((c: any) => c.id), [copy.id])
        assert.lengthOf(yield* files, 2)
      })), 60_000)

    it.live("names at most five files and counts the rest", () =>
      live(Effect.gen(function*() {
        const { upload } = yield* server
        for (let n = 0; n < 7; n++) {
          assert.strictEqual((yield* upload(`?name=c${n}.txt&action=copy&expectedContentId=${idOf(bytes)}`, bytes)).status, 200)
        }
        const asked = yield* upload("?name=c.txt", bytes)
        assert.lengthOf(asked.json.candidates, 5)
        assert.strictEqual(asked.json.more, 2)
      })), 60_000)

    it.live("of two uploads of the same bytes at once, one is recorded and the other asked", () =>
      live(Effect.gen(function*() {
        const { files, upload } = yield* server
        const both = yield* Effect.all([upload("?name=a.txt", bytes), upload("?name=a.txt", bytes)], { concurrency: 2 })
        assert.deepStrictEqual(both.map((r) => r.status).sort(), [200, 409])
        assert.lengthOf(yield* files, 1)
      })), 60_000)

    it.live("puts the same bytes in the blob store again, so an original lost from it comes back", () =>
      live(Effect.gen(function*() {
        const { blobDir, blobs, upload } = yield* server
        yield* upload("?name=a.txt", bytes)
        const fs = yield* FileSystem.FileSystem
        yield* fs.remove(`${blobDir}/${contentHash(idOf(bytes))}`)
        assert.deepStrictEqual(yield* blobs, [])
        assert.strictEqual((yield* upload("?name=a.txt", bytes)).status, 409)
        assert.deepStrictEqual(yield* blobs, [contentHash(idOf(bytes))])
      })), 60_000)

    it.live("says in a field of its own that a lost or damaged original is back, and says nothing when nothing was lost", () =>
      live(Effect.gen(function*() {
        const { ask, blobDir, blobs, upload } = yield* server
        const fs = yield* FileSystem.FileSystem
        const first = (yield* upload("?name=a.txt", bytes)).json
        const blob = `${blobDir}/${contentHash(idOf(bytes))}`
        // Nothing lost: the answer is as it was, with no such field.
        const kept = yield* upload("?name=a.txt", bytes)
        assert.strictEqual(kept.status, 409)
        assert.notProperty(kept.json, "originalRestored")
        assert.strictEqual(kept.json.message, "Choose what to do with this upload.")
        // The blob is gone.
        yield* fs.remove(blob)
        const back = yield* upload("?name=a.txt", bytes)
        assert.strictEqual(back.status, 409)
        assert.deepInclude(back.json, { code: "choice_required", originalRestored: true, expectedContentId: idOf(bytes) })
        assert.strictEqual(back.json.candidates[0].id, first.id)
        assert.include(back.json.message, "press Retry now")
        assert.deepStrictEqual((yield* ask(`/content/${idOf(bytes)}`)).body, bytes)
        assert.deepStrictEqual(yield* blobs, [contentHash(idOf(bytes))])
        // The same upload again: it is there now, so nothing is said.
        assert.notProperty((yield* upload("?name=a.txt", bytes)).json, "originalRestored")
        // The blob is there but damaged (the same size, other bytes): the upload mends it, and says so.
        yield* fs.writeFile(blob, new Uint8Array(bytes).reverse())
        const mended = yield* upload("?name=a.txt", bytes)
        assert.strictEqual(mended.json.originalRestored, true)
        assert.deepStrictEqual((yield* ask(`/content/${idOf(bytes)}`)).body, bytes)
        // The same bytes sent to make a version of the file they already are: refused as before, and says the original is back.
        yield* fs.remove(blob)
        const same = yield* upload(
          `?name=a.txt&action=version&fileId=${first.id}&baseContentId=${idOf(bytes)}&expectedContentId=${idOf(bytes)}`, bytes)
        assert.strictEqual(same.status, 409)
        assert.deepInclude(same.json, { code: "unchanged", originalRestored: true })
        assert.deepStrictEqual((yield* ask(`/content/${idOf(bytes)}`)).body, bytes)
        assert.notProperty((yield* upload(
          `?name=a.txt&action=version&fileId=${first.id}&baseContentId=${idOf(bytes)}&expectedContentId=${idOf(bytes)}`, bytes)).json,
          "originalRestored")
      })), 60_000)

    it.live("brings back the original of an earlier version, and of a file in the trash beside an open file of the same name", () =>
      live(Effect.gen(function*() {
        const { ask, blobDir, run, upload } = yield* server
        const fs = yield* FileSystem.FileSystem
        const blobOf = (content: Uint8Array) => `${blobDir}/${contentHash(idOf(content))}`
        // Two versions of a.txt, both originals lost, the first uploaded again: the first comes back, the current one does not.
        const first = (yield* upload("?name=a.txt", bytes)).json
        const version = yield* upload(
          `?name=a.txt&action=version&fileId=${first.id}&baseContentId=${idOf(bytes)}&expectedContentId=${idOf(third)}`, third)
        assert.strictEqual(version.status, 200)
        yield* fs.remove(blobOf(bytes))
        yield* fs.remove(blobOf(third))
        const older = yield* upload("?name=a.txt", bytes)
        assert.deepInclude(older.json, { code: "choice_required", originalRestored: true })
        assert.deepInclude(older.json.candidates[0], { earlierMatch: true, sameContent: false })
        assert.notInclude(older.json.message, "nothing more is needed")
        // The current original is still lost, so a retry would not help.
        assert.notInclude(older.json.message, "press Retry now")
        assert.deepStrictEqual((yield* ask(`/content/${idOf(bytes)}`)).body, bytes)
        assert.notStrictEqual((yield* ask(`/content/${idOf(third)}`)).status, 200)

        // A file with these bytes in the trash and another open file of the same name with other bytes.
        const trashed = (yield* upload("?name=t.txt", other)).json
        yield* run(Objects.trash({ id: trashed.id }))
        yield* upload("?name=t.txt", new Uint8Array([9, 9, 9]), {})
        yield* fs.remove(blobOf(other))
        const back = yield* upload("?name=t.txt", other)
        assert.deepInclude(back.json, { code: "choice_required", originalRestored: true })
        assert.deepInclude(back.json.candidates[0], { sameContent: false, earlierMatch: false, trashed: false })
        assert.notInclude(back.json.message, "press Retry now")
        assert.deepStrictEqual((yield* ask(`/content/${idOf(other)}`)).body, other)
      })), 60_000)

    it.live("of two uploads at once that bring back a lost original, only the first says it did", () =>
      live(Effect.gen(function*() {
        const { blobDir, upload } = yield* server
        const fs = yield* FileSystem.FileSystem
        yield* upload("?name=a.txt", bytes)
        yield* fs.remove(`${blobDir}/${contentHash(idOf(bytes))}`)
        const both = yield* Effect.all([upload("?name=a.txt", bytes), upload("?name=a.txt", bytes)], { concurrency: 2 })
        assert.deepStrictEqual(both.map((r) => r.status), [409, 409])
        assert.deepStrictEqual(both.map((r) => r.json.originalRestored === true).sort(), [false, true])
      })), 60_000)

    it.live("logs the question with the number of matches and hands nothing over", () =>
      live(Effect.gen(function*() {
        const { upload } = yield* server
        yield* upload("?name=a.txt", bytes)
        const { lines } = yield* logged(upload("?name=a.txt", bytes))
        const result = lines.find((line) => line.block === "UPLOAD_RESULT")!
        assert.deepInclude(result, { status: 409, reason: "choice_required", matches: 1, outcome: "refused" })
        assert.isUndefined(lines.find((line) => line.block === "UPLOAD_HANDED_OVER"))
      })), 60_000)
  })

  describe("a repeated upload asks", () => {
    const other = new Uint8Array(bytes).reverse()

    it.live("and leaves nothing subscribed behind, so later changes of the Lake do no work over all files", () =>
      live(Effect.gen(function*() {
        let subscribed = 0
        const counting = (context: Context.Context<Lake | LakeStore.LakeStore>) => {
          const store = Context.get(context, LakeStore.LakeStore)
          return Context.add(context, LakeStore.LakeStore, {
            ...store,
            live: (...args: [any, ...any[]]) => { subscribed++; return (store.live as any)(...args) },
            subscribe: (...args: [any, any]) => { subscribed++; return store.subscribe(...args) }
          } as typeof store)
        }
        const { run, upload } = yield* serverWith(undefined, counting)
        const before = subscribed
        const first = (yield* upload("?name=a.txt", bytes)).json
        assert.strictEqual((yield* upload("?name=a.txt", bytes)).status, 409)
        assert.strictEqual((yield* upload("?name=b.txt", other)).status, 200)
        assert.strictEqual((yield* upload("?name=a.txt", other)).status, 409)
        assert.strictEqual(subscribed, before)
        // Recording a file of a folder afterwards is not met by work of the uploads.
        const folder = yield* run(Folders.record({ name: "Library" }))
        yield* run(Files.record({
          placement: { folderId: folder.id, path: "x.txt" },
          version: { contentId: idOf(new Uint8Array([5])), size: 1, modifiedAt: "2026-11-30T09:00:00Z" }
        }))
        assert.isString(first.id)
      })), 60_000)

    it.live("is refused in words, with nothing recorded, when the history is behind and no current holder is found; with a holder it does not wait", () =>
      live(Effect.gen(function*() {
        let held = true
        const { events, files, upload } = yield* serverWith(undefined, undefined, undefined, () => held)
        assert.strictEqual((yield* upload("?name=a.txt", bytes)).status, 200)
        const count = (yield* files).length
        const { lines, result } = yield* logged(upload("?name=b.txt", other))
        assert.strictEqual(result.status, 503)
        assert.match(result.json.message, /Try again/)
        assert.deepInclude(lines.find((line) => line.block === "UPLOAD_RESULT"), { status: 503, reason: "history_behind", outcome: "refused" })
        assert.lengthOf(yield* files, count)
        // A current holder is a certain answer: no wait.
        const started = yield* Clock.currentTimeMillis
        assert.strictEqual((yield* upload("?name=c.txt", bytes)).status, 409)
        assert.isBelow((yield* Clock.currentTimeMillis) - started, 500)
        held = false
        yield* eventually(Effect.map(events, (made) => made.filter((e) => e.name === "v1.FileVersionStarted").length === 1))
        assert.strictEqual((yield* upload("?name=b.txt", other)).status, 200)
      })), 60_000)
  })

  describe("a choice", () => {
    const other = new Uint8Array(bytes).reverse()
    const choice = (id: string, base: Uint8Array, body: Uint8Array, name = "a.txt") =>
      `?name=${name}&action=version&fileId=${id}&baseContentId=${idOf(base)}&expectedContentId=${idOf(body)}`

    it.live("saves the changed upload as a new version of the file, under the first name even after a rename", () =>
      live(Effect.gen(function*() {
        const sent: Array<Upload & { revision?: boolean }> = []
        const kept = new Map<string, string | undefined>()
        const { events, files, run, upload } = yield* serverWith(
          (data) => Effect.sync(() => { sent.push(data); if (!(data as any).revision) kept.set(data.fileId, data.name) }),
          undefined, undefined, undefined, (id) => kept.get(id)
        )
        const first = (yield* upload("?name=a.txt", bytes)).json
        yield* run(Objects.rename({ id: first.id, name: "Renamed in the app" }))
        // The question still finds the file by the name it was first uploaded with.
        const asked = yield* upload("?name=a.txt", other)
        assert.strictEqual(asked.json.candidates[0].id, first.id)
        const { lines, result } = yield* logged(upload(choice(first.id, bytes, other, "b.pdf"), other))
        assert.deepStrictEqual([result.status, result.json], [200, { id: first.id }])
        const recorded = yield* files
        assert.deepStrictEqual(recorded.map((f) => [f.id, f.name, f.version?.contentId]), [[first.id, "Renamed in the app", idOf(other)]])
        assert.lengthOf((yield* events).filter((e) => e.name === "v1.FileVersionStarted"), 2)
        // The pipeline layer is told of a revision under the first name, not the name of this request.
        assert.deepInclude(sent.at(-1), { fileId: first.id, contentId: idOf(other), name: "a.txt", revision: true })
        assert.deepInclude(lines.find((line) => line.block === "UPLOAD_RESULT"), { status: 200, outcome: "version" })
        assert.isDefined(lines.find((line) => line.block === "UPLOAD_HANDED_OVER"))
      })), 60_000)

    it.live("keeps the name and kind of an old upload that has no kept name, whatever name the new version comes with", () =>
      live(Effect.gen(function*() {
        const sent: Array<Upload & { revision?: boolean }> = []
        const { upload } = yield* serverWith((data) => Effect.sync(() => { sent.push(data) }))
        const first = (yield* upload("?name=a.txt", bytes)).json
        assert.strictEqual((yield* upload(choice(first.id, bytes, other, "scan.pdf"), other)).status, 200)
        assert.deepInclude(sent.at(-1), { fileId: first.id, name: "a.txt", revision: true })
      })), 60_000)

    it.live("makes a file of its own for a separate copy and leaves the first as it was", () =>
      live(Effect.gen(function*() {
        const { files, upload } = yield* server
        const first = (yield* upload("?name=a.txt", bytes)).json
        const { lines, result } = yield* logged(upload(`?name=a.txt&action=copy&expectedContentId=${idOf(other)}`, other))
        assert.strictEqual(result.status, 200)
        assert.notStrictEqual(result.json.id, first.id)
        assert.deepStrictEqual((yield* files).map((f) => [f.id, f.version?.contentId]), [[first.id, idOf(bytes)], [result.json.id, idOf(other)]])
        assert.deepInclude(lines.find((line) => line.block === "UPLOAD_RESULT"), { status: 200, outcome: "copy" })
      })), 60_000)

    it.live("is refused when the bytes or the file changed, or the file cannot take a version, and records nothing", () =>
      live(Effect.gen(function*() {
        const { events, files, run, upload } = yield* server
        const first = (yield* upload("?name=a.txt", bytes)).json
        const count = (yield* events).length
        // The bytes are not those the question was about.
        assert.strictEqual((yield* upload(choice(first.id, bytes, bytes), other)).json.code, "changed_content")
        assert.strictEqual((yield* upload(`?name=a.txt&action=copy&expectedContentId=${idOf(bytes)}`, other)).json.code, "changed_content")
        // The file changed since the person saw it.
        assert.strictEqual((yield* upload(choice(first.id, other, other), other)).json.code, "stale_base")
        // The same bytes are not a new version.
        assert.strictEqual((yield* upload(choice(first.id, bytes, bytes), bytes)).json.code, "unchanged")
        // Not a file that is in the trash, nor one that lies in a watched folder, nor one that is not there.
        const folder = yield* run(Folders.record({ name: "Library" }))
        const watched = yield* run(Files.record({
          placement: { folderId: folder.id, path: "w.txt" },
          version: { contentId: idOf(other), size: 7, modifiedAt: "2026-11-30T09:00:00Z" }
        }))
        const third = new Uint8Array([4, 4])
        assert.strictEqual((yield* upload(choice(watched.id, other, third, "w.txt"), third)).json.code, "invalid_target")
        assert.strictEqual((yield* upload(choice("338b0a67-3625-42d9-9c4b-4f163fd51262", other, third), third)).json.code, "invalid_target")
        yield* run(Objects.trash({ id: first.id }))
        assert.strictEqual((yield* upload(choice(first.id, bytes, third), third)).json.code, "invalid_target")
        // A file's page sends no other field than those of the choice.
        for (const q of [
          "?action=version&expectedContentId=" + idOf(other), "?action=version&fileId=" + first.id + "&expectedContentId=" + idOf(other),
          choice(first.id, bytes, other) + "&baseVersion=3", "?baseContentId=" + idOf(bytes),
          `?action=copy&expectedContentId=${idOf(other)}&fileId=${first.id}`, "?expectedContentId=" + idOf(other)
        ]) assert.strictEqual((yield* upload(q, other)).status, 400, q)
        // The file in the trash is not listed; only the file of the folder is.
        assert.lengthOf(yield* files, 1)
        assert.lengthOf((yield* events).filter((e) => e.name === "v1.FileVersionStarted"), 2)
        assert.isAtLeast((yield* events).length, count)
      })), 60_000)
  })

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

  // The log lines the upload route wrote while `run` ran.
  const logged = <A>(run: Effect.Effect<A>) =>
    Effect.gen(function*() {
      const lines: Array<Record<string, any>> = []
      const spy = vi.spyOn(process.stderr, "write").mockImplementation((chunk: string | Uint8Array) => {
        for (const line of String(chunk).split("\n")) {
          try {
            const record = JSON.parse(line)
            if (record.function === "Upload") lines.push(record)
          } catch {
            // Not one of ours.
          }
        }
        return true
      })
      const result = yield* run.pipe(Effect.ensuring(Effect.sync(() => spy.mockRestore())))
      return { result, lines }
    })

  it.live("tells the pipeline layer of a recorded file once, with the browser's name, after the record and before the answer", () =>
    live(Effect.gen(function*() {
      const offers: Array<Upload> = []
      let recordedThen: Array<string | undefined> = []
      let idsNow: Effect.Effect<Array<string | undefined>> = Effect.succeed([])
      const inner = yield* serverWith((upload) =>
        Effect.gen(function*() {
          offers.push(upload)
          recordedThen = yield* idsNow
        })
      )
      idsNow = Effect.map(inner.files, (all) => all.map((file) => file.id))
      const { lines, result } = yield* logged(inner.upload("?name=memo.TXT", bytes))
      assert.strictEqual(result.status, 200)
      assert.deepStrictEqual(offers, [{ fileId: result.json.id, contentId: idOf(bytes), name: "memo.TXT" }])
      // The file was in the Lake when the pipeline layer was told.
      assert.deepStrictEqual(recordedThen, [result.json.id])
      assert.deepStrictEqual(lines.map((line) => line.block), ["UPLOAD_HANDED_OVER", "UPLOAD_RESULT"])
      assert.strictEqual(lines[0]?.operation_id, lines[1]?.operation_id)
      // This stack is built with no workspace provided, so its line says it belongs to none (Workspace.ts).
      assert.deepInclude(lines[0], {
        file_id: result.json.id, digest: contentHash(idOf(bytes)), named: true, importance: 8, workspace: "-"
      })
      assert.deepStrictEqual(
        Object.keys(lines[0]!).filter((key) => !["timestamp", "importance", "function", "block"].includes(key)).sort(),
        ["digest", "file_id", "named", "operation_id", "workspace"]
      )
      // Neither the name nor anything of the file is in the log.
      assert.notInclude(JSON.stringify(lines), "memo")
    })), 60_000)

  it.live("passes no name when none was sent, once per upload", () =>
    live(Effect.gen(function*() {
      const offers: Array<Upload> = []
      const inner = yield* serverWith((upload) => Effect.sync(() => { offers.push(upload) }))
      const { lines } = yield* logged(Effect.gen(function*() {
        yield* inner.upload("", bytes)
        yield* inner.upload("?name=talk.wav", new Uint8Array([7, 7]))
      }))
      assert.deepStrictEqual(offers.map((offer) => offer.name), [undefined, "talk.wav"])
      assert.deepStrictEqual(lines.filter((line) => line.block === "UPLOAD_HANDED_OVER").map((line) => line.named), [false, true])
    })), 60_000)

  it.live("hands a recorded upload over once even when the request is cut off during the hand-off", () =>
    live(Effect.gen(function*() {
      const offers: Array<Upload> = []
      const finished: Array<string> = []
      const cut = new AbortController()
      const inner = yield* serverWith((upload) =>
        Effect.gen(function*() {
          offers.push(upload)
          // The client goes away while the pipeline layer is being told.
          cut.abort()
          yield* Effect.sleep("100 millis")
          finished.push(upload.fileId)
        })
      )
      yield* inner.ask("/files?name=a.txt", { method: "POST", body: bytes, signal: cut.signal }).pipe(Effect.ignore)
      yield* eventually(Effect.sync(() => finished.length > 0))
      assert.deepStrictEqual(offers.length, 1)
      assert.deepStrictEqual(finished, offers.map((offer) => offer.fileId))
      assert.deepStrictEqual((yield* inner.files).map((file) => file.id), finished)
    })), 60_000)

  it.live("keeps using the hand-off the route was built with", () =>
    live(Effect.gen(function*() {
      const offers: Array<Upload> = []
      const inner = yield* serverWith((upload) => Effect.sync(() => { offers.push(upload) }))
      yield* inner.upload("?name=a.txt", bytes)
      yield* inner.upload("?name=b.txt", new Uint8Array([7, 7]))
      assert.deepStrictEqual(offers.map((offer) => offer.name), ["a.txt", "b.txt"])
    })), 60_000)

  it.live("answers as without a pipeline when the hand-off does nothing", () =>
    live(Effect.gen(function*() {
      const { upload } = yield* server
      const answer = yield* upload("?name=a.txt", bytes)
      assert.strictEqual(answer.status, 200)
      assert.isString(answer.json.id)
    })), 60_000)

  it.live("still answers { id } when the hand-off dies or fails, and logs it once without the name", () =>
    live(Effect.gen(function*() {
      for (const failing of [
        () => Effect.die(new RangeError("secret-name.txt is broken")),
        () => Effect.fail("secret-name.txt is broken") as unknown as Effect.Effect<void>,
        (): Effect.Effect<void> => { throw new TypeError("secret-name.txt is broken") }
      ] as Array<Handoff>) {
        const inner = yield* serverWith(failing)
        const { lines, result } = yield* logged(inner.upload("?name=secret-name.txt", bytes))
        assert.strictEqual(result.status, 200)
        assert.deepStrictEqual(Object.keys(result.json), ["id"])
        assert.deepStrictEqual((yield* inner.files).map((file) => file.id), [result.json.id])
        assert.deepStrictEqual(lines.map((line) => line.block), ["UPLOAD_HANDOFF_FAILED", "UPLOAD_RESULT"])
        assert.strictEqual(lines[0]?.operation_id, lines[1]?.operation_id)
        assert.deepInclude(lines[0], {
          file_id: result.json.id, digest: contentHash(idOf(bytes)), importance: 10
        })
        assert.match(lines[0]?.error_class, /^(RangeError|TypeError|Unknown)$/)
        assert.isString(lines[0]?.operation_id)
        assert.notInclude(JSON.stringify(lines), "secret")
      }
    })), 60_000)

  it.live("tells the pipeline layer of nothing for an upload that is refused, cut off or not recorded", () =>
    live(Effect.gen(function*() {
      const offers: Array<Upload> = []
      const inner = yield* serverWith((upload) => Effect.sync(() => { offers.push(upload) }))
      const { lines } = yield* logged(Effect.gen(function*() {
        yield* inner.upload("?name=a.txt&modified=yesterday", bytes)
        yield* inner.upload("?name=a.txt", bytes, { "content-length": String(bytes.length + 1) })
        // The Lake refuses the time: the file is not recorded.
        const far = yield* inner.upload(`?name=a.txt&modified=${Date.UTC(12026, 0, 1)}`, bytes)
        assert.strictEqual(far.status, 400)
      }))
      assert.deepStrictEqual(offers, [])
      assert.deepStrictEqual(lines.map((line) => [line.block, line.status]), Array(3).fill(["UPLOAD_RESULT", 400]))
    })), 60_000)

  it.live("logs a record whose commit SQLite failed, as the MCP tools do, with nothing of the file", () =>
    live(Effect.gen(function*() {
      // As LiveStore stops a store whose materializer failed: the commit doesn't advance the head,
      // and the store stops with the SQLite error inside, whose own message names a value.
      const secret = "Invented Secret Person"
      const stopped = new UnknownError({
        cause: new MaterializeError({
          cause: new SqliteError({ query: { sql: "INSERT INTO objects", bindValues: {} }, code: 19, cause: new Error(`UNIQUE constraint failed: ${secret}`) })
        })
      })
      // One service replaced, found by its key: the Lake service is internal to its package.
      const replacing = <S>(context: Context.Context<Lake | LakeStore.LakeStore>, key: string, change: (service: S) => S) =>
        Context.makeUnsafe(new Map([...context.mapUnsafe].map(([k, service]) => [k, k === key ? change(service as S) : service]))) as
          Context.Context<Lake | LakeStore.LakeStore>
      const { ask } = yield* serverWith(undefined, (context) =>
        replacing<Lake["Service"]>(
          replacing<LakeStore.LakeStore["Service"]>(context, LakeStore.LakeStore.key, (store) => ({
            ...store,
            stopped: Effect.succeed(stopped as never)
          })),
          "knowledge-os/lake/Lake",
          (lake) => ({ ...lake, commit: () => Effect.die({ _tag: "CommitNotApplied", message: "The commit did not advance the local head." }) })
        )
      )
      const written: Array<string> = []
      const spy = vi.spyOn(process.stderr, "write").mockImplementation((chunk: string | Uint8Array) => {
        written.push(String(chunk))
        return true
      })
      // A defect: the route answers with the server's error status and no body.
      const answer = yield* ask(`/files?name=${encodeURIComponent(secret)}.txt`, { method: "POST", body: bytes }).pipe(
        Effect.ensuring(Effect.sync(() => spy.mockRestore()))
      )
      assert.strictEqual(answer.status, 500)
      const lines = written.join("").split("\n").filter((line) => line.includes("LAKE_STORE_ERROR"))
      assert.lengthOf(lines, 1)
      assert.deepInclude(JSON.parse(lines[0]!), {
        function: "lake",
        block: "LAKE_STORE_ERROR",
        importance: 10,
        via: "route",
        tool: "POST /files",
        operation: "Files.record",
        error_class: "UnknownError",
        sqlite_code: "19",
        sqlite_message: "constraint failed"
      })
      assert.notInclude(lines[0]!, secret)
    })), 60_000)
})
