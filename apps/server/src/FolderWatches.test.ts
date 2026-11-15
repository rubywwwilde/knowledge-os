// Which folders the server watches: adding one as the web app does, several side by side,
// stopping one, what a restart keeps, what is refused, and the routes the web app calls.
// FolderWatch.test.ts covers what the watch on one folder records.
import { NodeCrypto, NodeHttpServer, NodeServices } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { contentId } from "@knowledge-os/lake/File"
import { LakeStore } from "@knowledge-os/lake/LakeStore"
import * as Queries from "@knowledge-os/lake/queries"
import { Reads } from "@knowledge-os/lake/queries"
import { SystemTypeId } from "@knowledge-os/lake/SystemObjects"
import { inMemory, type Provided } from "@knowledge-os/lake/testing"
import { Context, type Crypto, Duration, Effect, FileSystem, Layer, Path, type Scope } from "effect"
import { HttpRouter } from "effect/http"
import { createHash } from "node:crypto"
import { BlobStore } from "./BlobStore.ts"
import { FolderRoutes } from "./FolderRoutes.ts"
import { FolderWatches } from "./FolderWatches.ts"
import { eventually } from "./testing.ts"
import { WatchedFiles } from "./WatchedFiles.ts"
import { WatchedFolders } from "./WatchedFolders.ts"

const services = Layer.mergeAll(NodeServices.layer, NodeCrypto.layer)

type Needs =
  | Provided
  | BlobStore
  | WatchedFolders
  | WatchedFiles
  | Crypto.Crypto
  | FileSystem.FileSystem
  | Path.Path
  | Scope.Scope

// A test with an empty directory to make folders in, an empty blob store beside it, an empty
// Lake, and a server that has watched no folder yet.
const withServer = <E>(name: string, body: (parent: string) => Effect.Effect<void, E, Needs>) =>
  it.live(name, () =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const parent = yield* fs.realPath(yield* fs.makeTempDirectoryScoped())
      const blobs = yield* fs.makeTempDirectoryScoped()
      const data = yield* fs.makeTempDirectoryScoped()
      const server = Layer.mergeAll(
        BlobStore.layer(blobs),
        WatchedFolders.layer(`${data}/watched-folders.json`),
        WatchedFiles.layer(`${data}/watched-files.sqlite`)
      ).pipe(Layer.provideMerge(services))
      // The watches a test starts run until the test ends.
      yield* inMemory(Effect.scoped(body(parent)).pipe(Effect.provide(server)))
    }).pipe(Effect.scoped, Effect.provide(services)), 60_000)

// The watches, running until the scope closes, as a server that has just started. Short waits:
// these tests write a file and look at once.
const started = Layer.build(
  FolderWatches.layer({ watch: { quiet: Duration.millis(50), settle: Duration.millis(100) } })
).pipe(Effect.map((context) => Context.get(context, FolderWatches)))

const folder = Effect.fnUntraced(function*(parent: string, name: string, files: Record<string, string> = {}) {
  const fs = yield* FileSystem.FileSystem
  const path = yield* Path.Path
  const root = path.join(parent, name)
  yield* fs.makeDirectory(root, { recursive: true })
  for (const [file, text] of Object.entries(files)) {
    yield* fs.makeDirectory(path.dirname(path.join(root, file)), { recursive: true })
    yield* fs.writeFileString(path.join(root, file), text)
  }
  return root
})

// The paths of the files the Lake has in a folder, in order.
const pathsIn = (folderId: string) =>
  LakeStore.use((store) =>
    Effect.sync(() =>
      store.run(Queries.filesIn, folderId).filter((file) => !file.gone).map((file) => file.path).sort()
    )
  )

const folderNames = Effect.map(Reads.elementsOf(SystemTypeId.folder), (all) => all.map((each) => each.name))

const message = <A, R>(effect: Effect.Effect<A, { readonly message: string } | { readonly reason: string }, R>) =>
  Effect.map(Effect.flip(effect), (error) => "message" in error ? error.message : error.reason)

describe("The folders the server watches", () => {
  withServer("records a folder at once when it is added, watches it, and says how it is doing", (parent) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const library = yield* folder(parent, "Library", { "books/Dune.md": "# Dune" })
      yield* fs.symlink(`${library}/books/Dune.md`, `${library}/link.md`)
      const watches = yield* started
      assert.deepStrictEqual(yield* watches.list, [])

      const added = yield* watches.add(library)
      // The folder is in the Lake before its first pass.
      assert.deepStrictEqual(yield* folderNames, ["Library"])
      assert.deepStrictEqual(
        { ...added, folderId: "an ID" },
        { folderId: "an ID", path: library, watched: true, lastPass: null, problem: null }
      )

      yield* eventually(Effect.map(pathsIn(added.folderId), (paths) => paths.length === 1))
      yield* eventually(Effect.map(watches.list, (all) => all[0]?.lastPass?.files === 1))
      const [state] = yield* watches.list
      assert.deepStrictEqual(state?.lastPass?.notRead, [
        { path: "link.md", reason: "It is a symbolic link, and the folder watch doesn't follow links." }
      ])
      assert.strictEqual(state?.problem, null)

      // A change in the folder is followed.
      yield* fs.writeFileString(`${library}/new.md`, "new")
      yield* eventually(Effect.map(pathsIn(added.folderId), (paths) => paths.includes("new.md")))

      // Added again, by another spelling of its path: the same watch, and no second folder.
      const again = yield* watches.add(`${library}/books/..`)
      assert.strictEqual(again.folderId, added.folderId)
      assert.strictEqual((yield* watches.list).length, 1)
      assert.deepStrictEqual(yield* folderNames, ["Library"])
    }))

  withServer("watches two folders side by side, and stopping one leaves its files as they are", (parent) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const archive = yield* folder(parent, "Archive", { "a.md": "in the archive" })
      const inbox = yield* folder(parent, "Inbox", { "a.md": "in the inbox" })
      const watches = yield* started
      const first = yield* watches.add(archive)
      const second = yield* watches.add(inbox)
      yield* eventually(Effect.map(pathsIn(first.folderId), (paths) => paths.length === 1))
      yield* eventually(Effect.map(pathsIn(second.folderId), (paths) => paths.length === 1))

      yield* watches.stop(first.folderId)
      assert.deepStrictEqual(
        (yield* watches.list).map((state) => [state.path, state.watched]),
        [[inbox, true], [archive, false]]
      )
      // The folder that is still watched goes on; the stopped one is no longer looked at, so
      // its file isn't gone and its new file isn't recorded.
      yield* fs.remove(`${archive}/a.md`)
      yield* fs.writeFileString(`${archive}/late.md`, "late")
      yield* fs.writeFileString(`${inbox}/b.md`, "more")
      yield* eventually(Effect.map(pathsIn(second.folderId), (paths) => paths.length === 2))
      yield* Effect.sleep(Duration.millis(400))
      assert.deepStrictEqual(yield* pathsIn(first.folderId), ["a.md"])

      // Added again, it is the same folder, and it catches up.
      const back = yield* watches.add(archive)
      assert.strictEqual(back.folderId, first.folderId)
      yield* eventually(Effect.map(pathsIn(first.folderId), (paths) => paths.join() === "late.md"))
      assert.deepStrictEqual(yield* folderNames, ["Archive", "Inbox"])
    }))

  withServer("remembers how the files of two folders looked, each folder's apart, though both are read at once", (parent) =>
    Effect.gen(function*() {
      const store = yield* LakeStore
      const remembered = yield* WatchedFiles
      // The same paths in both folders, and enough files for the two first passes to overlap.
      const names = Array.from({ length: 40 }, (_, index) => `notes/${index}.md`)
      const texts = (where: string) => Object.fromEntries(names.map((name) => [name, `${name} in the ${where}`]))
      const archive = yield* folder(parent, "Archive", texts("archive"))
      const inbox = yield* folder(parent, "Inbox", texts("inbox"))
      const watches = yield* started
      const first = yield* watches.add(archive)
      const second = yield* watches.add(inbox)

      for (const [folderId, where] of [[first.folderId, "archive"], [second.folderId, "inbox"]] as const) {
        yield* eventually(Effect.map(remembered.inFolder(folderId), (rows) => rows.size === names.length))
        const rows = yield* remembered.inFolder(folderId)
        // Each row has the content of the file in its own folder, and the Lake's file there.
        const inLake = new Map(store.run(Queries.filesIn, folderId).map((file) => [file.path, file.id]))
        for (const name of names) {
          const hash = createHash("sha256").update(texts(where)[name] ?? "").digest("hex")
          assert.deepStrictEqual(
            [rows.get(name)?.contentId, rows.get(name)?.fileId],
            [contentId(hash), inLake.get(name)]
          )
        }
      }
    }))

  withServer("watches again after a restart what was added, and not what was stopped", (parent) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const archive = yield* folder(parent, "Archive")
      const inbox = yield* folder(parent, "Inbox")
      const ids = yield* Effect.scoped(Effect.gen(function*() {
        const watches = yield* started
        const first = yield* watches.add(archive)
        const second = yield* watches.add(inbox)
        yield* watches.stop(second.folderId)
        return [first.folderId, second.folderId] as const
      }))

      // While the server is down.
      yield* fs.writeFileString(`${archive}/a.md`, "while it was down")
      yield* fs.writeFileString(`${inbox}/b.md`, "while it was down")
      const watches = yield* started
      assert.deepStrictEqual(
        (yield* watches.list).map((state) => [state.folderId, state.watched]),
        [[ids[0], true], [ids[1], false]]
      )
      yield* eventually(Effect.map(pathsIn(ids[0]), (paths) => paths.length === 1))
      yield* Effect.sleep(Duration.millis(400))
      assert.deepStrictEqual(yield* pathsIn(ids[1]), [])
    }))

  withServer("says why it makes no pass over a folder that is gone, as on a disk that isn't plugged in", (parent) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const library = yield* folder(parent, "Library", { "a.md": "a" })
      const id = yield* Effect.scoped(Effect.gen(function*() {
        const watches = yield* started
        const added = yield* watches.add(library)
        yield* eventually(Effect.map(pathsIn(added.folderId), (paths) => paths.length === 1))
        return added.folderId
      }))

      // Gone while the server was down. It still watches the folder, says why it reads nothing,
      // and marks no file as gone.
      yield* fs.rename(library, `${parent}/Elsewhere`)
      const watches = yield* started
      yield* eventually(Effect.map(watches.list, (all) => all[0]?.problem !== null))
      assert.deepStrictEqual(yield* watches.list, [{
        folderId: id,
        path: library,
        watched: true,
        lastPass: null,
        problem: "It isn't there."
      }])
      assert.deepStrictEqual(yield* pathsIn(id), ["a.md"])
    }))

  withServer("refuses a folder it can't watch, with the reason, and records nothing", (parent) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const blobs = yield* BlobStore
      const library = yield* folder(parent, "Library", { "books/Dune.md": "# Dune" })
      const watches = yield* started

      assert.include(yield* message(watches.add("Library")), "whole path")
      assert.include(yield* message(watches.add(`${parent}/Nowhere`)), "It isn't there.")
      assert.include(yield* message(watches.add(`${library}/books/Dune.md`)), "It isn't a folder.")
      // The folder that holds the blob store: the server would take in its own files.
      const around = (yield* Path.Path).dirname(yield* fs.realPath(blobs.directory))
      assert.include(yield* message(watches.add(around)), "blob store is inside the watched folder")
      assert.include(yield* message(watches.stop("no-such-folder")), "no such folder")
      assert.deepStrictEqual(yield* folderNames, [])
      assert.deepStrictEqual(yield* watches.list, [])

      // A folder inside a watched one, and a folder that holds one.
      yield* watches.add(library)
      assert.include(yield* message(watches.add(`${library}/books`)), `already watches ${library}`)
      assert.include(yield* message(watches.add(parent)), `already watches ${library}`)
      assert.deepStrictEqual(yield* folderNames, ["Library"])
    }))

  withServer("answers the web app: the folders on the disk, and adding one", (parent) =>
    Effect.gen(function*() {
      const library = yield* folder(parent, "Library", { "a.md": "a" })
      yield* folder(parent, "archive 10")
      yield* folder(parent, "Archive 9")
      yield* folder(parent, ".hidden")
      const watches = yield* started
      const { handler } = yield* Effect.acquireRelease(
        Effect.sync(() =>
          HttpRouter.toWebHandler(
            FolderRoutes.pipe(
              Layer.provide([Layer.succeed(FolderWatches, watches), NodeHttpServer.layerHttpServices, NodeServices.layer])
            ),
            { disableLogger: true }
          )
        ),
        (web) => Effect.promise(() => web.dispose())
      )
      const ask = (address: string, body?: unknown, headers: Record<string, string> = {}) =>
        Effect.promise(async () => {
          const response = await handler(
            new Request(`http://127.0.0.1${address}`, {
              method: body === undefined ? "GET" : "POST",
              headers: { host: "127.0.0.1:8100", "content-type": "application/json", ...headers },
              ...(body === undefined ? {} : { body: JSON.stringify(body) })
            })
          )
          // The answers are read as they come: these tests are what checks their shape.
          const json: any = await response.json().catch(() => undefined)
          return { status: response.status, json }
        })

      // The folders in a folder, by name as a person reads them, without hidden ones and files.
      const browsed = yield* ask(`/folders/browse?path=${encodeURIComponent(library + "/..")}`)
      assert.deepStrictEqual(browsed, {
        status: 200,
        json: {
          path: parent,
          parent: (yield* Path.Path).dirname(parent),
          folders: ["Archive 9", "archive 10", "Library"].map((name) => ({ name, path: `${parent}/${name}` }))
        }
      })
      assert.strictEqual((yield* ask("/folders/browse")).status, 200)
      const nowhere = yield* ask(`/folders/browse?path=${encodeURIComponent(`${parent}/Nowhere`)}`)
      assert.deepStrictEqual(nowhere, {
        status: 400,
        json: { message: `The server can't open ${parent}/Nowhere. It isn't there.` }
      })

      const added = yield* ask("/folders", { path: library })
      assert.deepStrictEqual(added, { status: 200, json: { folderId: (yield* watches.list)[0]?.folderId } })
      assert.deepStrictEqual((yield* watches.list).map((each) => each.path), [library])
      const refused = yield* ask("/folders", { path: `${library}/a.md` })
      assert.deepStrictEqual(refused, {
        status: 400,
        json: { message: `The server can't watch ${library}/a.md. It isn't a folder.` }
      })
      assert.strictEqual((yield* ask("/folders", { folder: library })).status, 400)

      // A page of another site, open in a browser on this machine, is refused.
      const other = yield* ask("/folders", { path: library }, { origin: "https://example.com" })
      assert.strictEqual(other.status, 403)
    }))
})
