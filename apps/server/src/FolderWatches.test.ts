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
import { MaterializeError, SqliteError, UnknownError } from "@livestore/common"
import { ConfigProvider, Context, type Crypto, Duration, Effect, FileSystem, Fiber, Layer, Logger, Path, type Scope, Stream } from "effect"
import { HttpRouter } from "effect/http"
import { createHash } from "node:crypto"
import { statSync } from "node:fs"
import { vi } from "vitest"
import { BlobStore } from "./BlobStore.ts"
import * as FolderWatch from "./FolderWatch.ts"
import * as FolderListing from "./FolderListing.ts"
import { overlaps } from "./Inside.ts"
import { FolderRoutes } from "./FolderRoutes.ts"
import { PipelineHandoff, PipelineReoffer } from "./FolderWatch.ts"
import { FolderAccess, notOpened, stopped } from "./FolderWatchAccess.ts"
import { checkStorage } from "./FolderWatchStorage.ts"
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
// these tests write a file and look at once. The wait for a change that was never reported is short
// too: on a busy machine macOS gives a report many seconds late, or never.
const started = Layer.build(
  FolderWatches.layer({ watch: { quiet: Duration.millis(50), settle: Duration.millis(100), recheck: Duration.millis(200) } })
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
        yield* eventually(Effect.map(watches.list, (all) => all[0]?.lastPass?.files === 1))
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
      assert.include(yield* message(watches.add(around)), "overlaps the server's blob store")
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
      const operations: Array<string> = []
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
          const operation = response.headers.get("x-operation-id")
          if (operation) operations.push(operation)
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
      assert.lengthOf(operations, 2)
      assert.strictEqual(new Set(operations).size, 2)
    }))
})

// A watch outlives a failed pass and says so (SPEC-100, amendment of 2026-12-15; T-150). The Lake and the file system are
// given faults by flags a test flips, and the watches wait 200 milliseconds, not a minute, before they try again.
describe("A folder watch that fails", () => {
  const fault: { commits: boolean; stopped: boolean; handoff: boolean; reofferNever: boolean; watch: false | "throw" | "delayed" | "interrupt" | "free text" | "quiet" } = {
    commits: false,
    stopped: false,
    handoff: false,
    reofferNever: false,
    watch: false
  }
  const stoppedStore = new UnknownError({
    cause: new MaterializeError({
      cause: new SqliteError({ query: { sql: "INSERT INTO objects", bindValues: {} }, code: 19, cause: new Error("UNIQUE constraint failed") })
    })
  })

  // What the pipeline is offered: each hand-off that was made, and each offer of a folder again.
  const handedOff: Array<string> = []
  const reoffered: Array<string> = []
  const passRuns: Array<string> = []
  let offersInterrupted = 0
  let nativeStarts = 0

  const faulty = <A, E, R>(effect: Effect.Effect<A, E, R>) =>
    Effect.updateContext(effect, (context: Context.Context<R>) =>
      Context.makeUnsafe(new Map([[PipelineHandoff.key, (registration: { readonly fileId: string; readonly run: string }) =>
        fault.handoff
          ? Effect.die(new Error("invented hand-off failure"))
          : Effect.sync(() => { handedOff.push(registration.fileId); passRuns.push(registration.run) })],
      [PipelineReoffer.key, (folderId: string) =>
        Effect.sync(() => { reoffered.push(folderId) }).pipe(Effect.andThen(fault.reofferNever
          ? Effect.never.pipe(Effect.onInterrupt(() => Effect.sync(() => { offersInterrupted += 1 })))
          : Effect.void))],
      ...[...context.mapUnsafe].map(([key, service]) => [
        key,
        key === LakeStore.key
          ? {
            ...(service as LakeStore["Service"]),
            stopped: Effect.succeed(stoppedStore as never),
            isStopped: () => fault.stopped
          }
          : key === "knowledge-os/lake/Lake"
          ? {
            ...(service as object),
            commit: (...args: ReadonlyArray<unknown>) =>
              fault.commits
                ? Effect.die({ _tag: "CommitNotApplied", message: "The commit did not advance the local head." })
                : (service as { commit: (...a: ReadonlyArray<unknown>) => unknown }).commit(...args)
          }
          : key === FileSystem.FileSystem.key
          ? {
            ...(service as FileSystem.FileSystem),
            watch: (...args: Parameters<FileSystem.FileSystem["watch"]>) => {
              nativeStarts += 1
              if (fault.watch === "throw") throw new Error("invented watch failure with a secret message")
              if (fault.watch === "delayed") {
                return Stream.fromEffect(Effect.sleep(Duration.millis(10)).pipe(
                  Effect.andThen(Effect.die(new Error("invented delayed failure")))
                ))
              }
              // A defect whose name is free text, as a library may throw.
              if (fault.watch === "free text") throw { name: "Failed to open /private/invented/path: secret message" }
              // An inner cause that is interruption only (a child that was interrupted and joined), the watch's own fiber not interrupted.
              const real = (service as FileSystem.FileSystem).watch(...args)
              if (fault.watch === "quiet") return real.pipe(Stream.filter(() => false))
              if (fault.watch === "interrupt") {
                const interrupted = Stream.fromEffect(Effect.gen(function*() {
                  const child = yield* Effect.forkChild(Effect.never)
                  yield* Fiber.interrupt(child)
                  return yield* Fiber.join(child)
                }))
                return Stream.suspend(() => fault.watch === "interrupt" ? interrupted : real) as never
              }
              return real
            }
          }
          : service
      ])] as Array<[string, unknown]>)) as Context.Context<R>
    )

  const startedLooking = (recheck: Duration.Duration) => Layer.build(
    FolderWatches.layer({ watch: { quiet: Duration.millis(50), settle: Duration.millis(100), retry: Duration.millis(200), recheck } })
  ).pipe(Effect.map((context) => Context.get(context, FolderWatches)), faulty)
  const startedFaulty = startedLooking(Duration.millis(200))

  // The lines the test's work writes to stderr, whole lines, kept out of the test's output.
  const written: Array<string> = []
  // What the watches log through Effect's logger, which does not go to stderr.
  const logged: Array<string> = []
  const everything = () => written.join("") + logged.join("\n")
  const lines = (block: string) =>
    written.join("").split("\n").filter((line) => line.includes(`"${block}"`)).map((line) => JSON.parse(line) as Record<string, unknown>)
  const faultyServer = <E>(name: string, body: (parent: string) => Effect.Effect<void, E, Needs>) =>
    withServer(name, (parent) =>
      Effect.acquireUseRelease(
        Effect.sync(() => {
          fault.commits = false
          fault.stopped = false
          fault.watch = false
          fault.handoff = false
          fault.reofferNever = false
          handedOff.length = 0
          passRuns.length = 0
          reoffered.length = 0
          offersInterrupted = 0
          nativeStarts = 0
          written.length = 0
          logged.length = 0
          return vi.spyOn(process.stderr, "write").mockImplementation((chunk: string | Uint8Array) => {
            written.push(String(chunk))
            return true
          })
        }),
        () => body(parent).pipe(Effect.provide(Logger.layer([Logger.make((options) => { logged.push(String(options.message)) })]))),
        (spy) => Effect.sync(() => spy.mockRestore())
      ))

  const checks = (id: string) => lines("WATCH_STORAGE_CHECK").filter((line) => line.folder_id === id)
  const configured = (data: string, graph = "", updaterState = "", server = startedFaulty) => server.pipe(
    Effect.provide(ConfigProvider.layer(ConfigProvider.fromUnknown({ DATA_DIR: data, GRAPH_DATA_DIR: graph, KWIZ_UPDATER_STATE: updaterState })))
  )

  faultyServer("refuses storage before registration, native watch setup, listing or copying", (parent) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const folders = yield* WatchedFolders
      const blobs = yield* BlobStore
      const graph = yield* folder(parent, "graph", { "probe.md": "graph probe" })
      const child = yield* folder(blobs.directory, "nested", { "probe.md": "blob probe" })
      const alias = parent + "/private-alias"
      yield* fs.symlink(graph, alias)
      const watches = yield* configured(parent)
      const spies = [
        vi.spyOn(folders, "folderAt"), vi.spyOn(folders, "setAsked"),
        vi.spyOn(FolderListing, "list"), vi.spyOn(blobs, "put")
      ]
      try {
        for (const root of [graph, alias, child, blobs.directory, parent]) {
          const refusal = yield* message(watches.add(root))
          assert.include(refusal, "Choose a separate folder")
          assert.notInclude(refusal, root)
        }
        yield* Effect.flip(watches.add(parent + "/missing"))
        yield* Effect.flip(watches.add("not-absolute"))
        for (const spy of spies) assert.isEmpty(spy.mock.calls)
        assert.strictEqual(nativeStarts, 0)
        assert.deepStrictEqual(yield* watches.list, [])
        assert.deepStrictEqual(yield* folderNames, [])
        assert.deepStrictEqual(handedOff, [])
        assert.isEmpty(lines("WATCH_STORAGE_CHECK"))
        const events = lines("FOLDER_ADMISSION")
        assert.deepStrictEqual(events.map((event) => event.reason), [
          "graph_overlap", "graph_overlap", "blob_overlap", "blob_overlap", "data_overlap", "missing_root", "relative_path"
        ])
        assert.isTrue(events.every((event) => event.outcome === "refused" && !event.folder_id))
        assert.deepInclude(events[5], { step: "resolve", error_class: "ENOENT" })
        assert.notInclude(everything(), parent)
        assert.notInclude(everything(), blobs.directory)
      } finally {
        for (const spy of spies) spy.mockRestore()
      }
    }))

  faultyServer("refuses the folder of the copies, the updater's state and a store kept apart (SPEC-329)", (parent) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const copies = yield* folder(parent, "copies", { "probe.md": "copy probe" })
      const state = yield* folder(parent, "state", { "probe.md": "state probe" })
      const apart = yield* folder(parent, "kept-apart", { "probe.md": "former store probe" })
      const older = yield* folder(parent, "kept-longer", { "probe.md": "a store from two restores ago" })
      yield* fs.writeFileString(state + "/setup.json", JSON.stringify({ backups: copies }))
      yield* fs.writeFileString(state + "/generation.json", JSON.stringify({ roots: { data: parent }, previous: { roots: { data: apart } } }))
      yield* fs.writeFileString(state + "/stores.json", JSON.stringify({ format: 1, stores: [{ generation: 1, roots: { data: older } }, { generation: 3, roots: { data: parent } }] }))
      const watches = yield* configured(parent, "", state)
      for (const root of [copies, state, apart, older]) {
        assert.include(yield* message(watches.add(root)), "Choose a separate folder")
      }
      assert.deepStrictEqual(lines("FOLDER_ADMISSION").map((event) => event.reason), ["backup_overlap", "backup_overlap", "backup_overlap", "backup_overlap"])
      assert.deepStrictEqual(yield* watches.list, [])
    }))

  faultyServer("rechecks roots redirected into graph or blobs after admission but before the first watch", (parent) =>
    Effect.gen(function*() {
      const blobs = yield* BlobStore
      const graph = yield* folder(parent, "graph", { "probe.md": "graph probe" })
      const child = yield* folder(blobs.directory, "nested", { "probe.md": "blob probe" })
      const fs = yield* FileSystem.FileSystem
      const firstRoot = yield* folder(parent, "first")
      const secondRoot = yield* folder(parent, "second")
      const sibling = yield* folder(parent, "graph-files", { "normal.md": "allowed" })
      const folders = yield* WatchedFolders
      const save = folders.setAsked
      const redirect = vi.spyOn(folders, "setAsked")
      for (const [root, target] of [[firstRoot, graph], [secondRoot, child]] as const) {
        redirect.mockImplementationOnce((id, asked) => save(id, asked).pipe(
          Effect.andThen(fs.rename(root, root + "-saved")), Effect.andThen(fs.symlink(target, root)), Effect.orDie
        ))
      }
      const watches = yield* configured(parent, "", "", startedLooking(Duration.hours(1)))
      const list = vi.spyOn(FolderListing, "list")
      const put = vi.spyOn(blobs, "put")
      try {
        const first = yield* watches.add(firstRoot)
        const second = yield* watches.add(secondRoot)
        yield* eventually(Effect.map(watches.list, (all) => all.every((row) => row.problem !== null)))
        assert.deepInclude(checks(first.folderId)[0], { phase: "pass", reason: "graph_overlap", state: "pending" })
        assert.deepInclude(checks(second.folderId)[0], { phase: "pass", reason: "blob_overlap", state: "pending" })
        assert.strictEqual(nativeStarts, 0)
        assert.strictEqual(list.mock.calls.length, 0)
        assert.strictEqual(put.mock.calls.length, 0)
        assert.deepStrictEqual(handedOff, [])
        // Exercise just the initial scan. A native event, or a later look, can legitimately trigger
        // a second read of this freshly written file under WatchedFiles.whyRead.
        fault.watch = "quiet"
        const allowed = yield* watches.add(sibling)
        yield* eventually(Effect.map(watches.list, (all) => all.find((row) => row.folderId === allowed.folderId)?.lastPass?.files === 1))
        assert.isNotEmpty(list.mock.calls)
        assert.isTrue(list.mock.calls.every(([root]) => root === sibling))
        assert.strictEqual(nativeStarts, 1)
        assert.strictEqual(put.mock.calls.length, 1)
        assert.lengthOf(passRuns, 1)
        assert.strictEqual(put.mock.calls[0]?.[0], sibling + "/normal.md")
        assert.strictEqual(put.mock.calls[0]?.[2]?.folder, allowed.folderId)
        assert.strictEqual(put.mock.calls[0]?.[2]?.run, passRuns[0])
        assert.deepStrictEqual(yield* pathsIn(allowed.folderId), ["normal.md"])
        assert.isTrue(checks(allowed.folderId).some((line) => line.step === "scan" && line.operation_id === passRuns[0]))
        assert.deepStrictEqual(yield* pathsIn(first.folderId), [])
        assert.deepStrictEqual(yield* pathsIn(second.folderId), [])
      } finally {
        redirect.mockRestore()
        list.mockRestore()
        put.mockRestore()
      }
    }))

  faultyServer("checks both spellings of an external graph and a future target behind a trailing slash", (parent) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const root = yield* folder(parent, "input")
      const other = yield* folder(parent, "other")
      yield* folder(root, "child")
      yield* folder(other, "child")
      yield* fs.symlink(root + "/child", other + "/alias")
      yield* fs.symlink(other + "/child", root + "/alias")
      yield* fs.symlink("input/future", parent + "/link")
      for (const graph of [other + "/alias/../graph", root + "/alias/../graph", parent + "/link/"]) {
        const watches = yield* configured(parent, graph)
        assert.include(yield* message(watches.add(root)), "graph store")
        assert.deepStrictEqual(yield* watches.list, [])
        const check = yield* checkStorage(root, "retained", "watch").pipe(
          Effect.provide(ConfigProvider.layer(ConfigProvider.fromUnknown({ DATA_DIR: parent, GRAPH_DATA_DIR: graph })))
        )
        assert.strictEqual(check.state, "pending")
        assert.strictEqual(checks("retained").at(-1)?.reason, "graph_overlap")
        assert.isFalse(yield* fs.exists(graph))
      }
      assert.isTrue(yield* overlaps(root, parent + "/link/"))
      assert.strictEqual(nativeStarts, 0)
    }))

  faultyServer("refuses an indeterminate storage lookup, then admits the disjoint sibling", (parent) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const root = yield* folder(parent, "graph-files")
      const graph = parent + "/graph"
      yield* fs.symlink("graph", graph)
      const watches = yield* configured(parent, graph)
      assert.include(yield* message(watches.add(root)), "Restore access and try again")
      assert.deepInclude(lines("FOLDER_ADMISSION")[0], {
        outcome: "refused", reason: "check_failed", step: "storage", error_class: "ELOOP"
      })
      assert.deepStrictEqual(yield* watches.list, [])
      assert.strictEqual(nativeStarts, 0)
      yield* fs.remove(graph)
      const added = yield* watches.add(root)
      assert.deepInclude(lines("FOLDER_ADMISSION")[1], { outcome: "accepted", reason: "new", folder_id: added.folderId })
      assert.isFalse(yield* fs.exists(graph))
    }))

  faultyServer("checks before restarting an ended watch, then recognizes a repeat, move and replacement", (parent) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const root = yield* folder(parent, "first-location")
      const graph = parent + "/graph"
      const watches = yield* configured(parent)
      const watch = vi.spyOn(FolderWatch, "watch").mockReturnValueOnce(Effect.void)
      try {
        const first = yield* watches.add(root)
        yield* eventually(Effect.map(watches.list, (all) => all[0]?.problem?.includes("stopped") === true))
        yield* fs.symlink(root, graph)
        assert.include(yield* message(watches.add(root)), "graph store")
        assert.lengthOf(watch.mock.calls, 1)
        yield* fs.remove(graph)
        assert.strictEqual((yield* watches.add(root)).folderId, first.folderId)
        yield* fs.symlink(root, parent + "/alias")
        assert.strictEqual((yield* watches.add(parent + "/alias")).folderId, first.folderId)
        assert.lengthOf(watch.mock.calls, 2)
        yield* watches.stop(first.folderId)
        // A rename is identifiable only on a filesystem that provides birth times.
        if (statSync(root, { bigint: true }).birthtimeNs === 0n) return
        const moved = parent + "/second-location"
        yield* fs.rename(root, moved)
        assert.strictEqual((yield* watches.add(moved)).folderId, first.folderId)
        yield* watches.stop(first.folderId)
        yield* fs.rename(moved, moved + "-saved")
        yield* fs.makeDirectory(moved)
        assert.strictEqual((yield* watches.add(moved)).folderId, first.folderId)
        assert.include(everything(), `folder ${first.folderId} moved`)
        assert.include(everything(), `another directory replaced folder ${first.folderId}`)
        assert.notInclude(everything(), parent)
        const events = lines("FOLDER_ADMISSION")
        assert.deepStrictEqual(events.map((line) => line.reason), [
          "new", "graph_overlap", "restarted", "already_running", "restarted", "restarted"
        ])
        assert.strictEqual(new Set(events.map((line) => line.operation_id)).size, events.length)
      } finally {
        watch.mockRestore()
      }
    }))

  faultyServer("skips a saved alias at startup but retries a missing root through an unsafe return", (parent) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const root = yield* folder(parent, "Inbox", { "one.md": "original" })
      const graph = yield* folder(parent, "graph", { "probe.md": "must stay out" })
      const id = yield* Effect.scoped(Effect.gen(function*() {
        const watches = yield* configured(parent)
        const added = yield* watches.add(root)
        yield* eventually(Effect.map(watches.list, (all) => all[0]?.lastPass?.files === 1))
        return added.folderId
      }))
      yield* fs.rename(root, root + "-away")
      yield* fs.symlink(graph, root)
      yield* Effect.scoped(Effect.gen(function*() {
        const watches = yield* configured(parent)
        assert.isFalse((yield* watches.list)[0]?.watched)
        assert.deepInclude(checks(id).at(-1), { phase: "resume", state: "skipped", reason: "graph_overlap" })
      }))
      yield* fs.remove(root)
      const pending = yield* configured(parent)
      assert.deepInclude(checks(id).at(-1), { phase: "resume", state: "pending", reason: "missing_root" })
      yield* fs.symlink(graph, root)
      yield* eventually(Effect.sync(() => checks(id).at(-1)?.reason === "graph_overlap"))
      assert.deepInclude(checks(id).at(-1), { phase: "pass", state: "pending" })
      assert.deepStrictEqual(yield* pathsIn(id), ["one.md"])
      yield* fs.remove(root)
      yield* fs.rename(root + "-away", root)
      yield* fs.writeFileString(root + "/two.md", "recovered")
      yield* eventually(Effect.map(pending.list, (all) => all[0]?.lastPass?.files === 2))
      assert.deepStrictEqual(yield* pathsIn(id), ["one.md", "two.md"])
      assert.lengthOf(handedOff, 2)
      assert.strictEqual(new Set(checks(id).map((line) => line.operation_id)).size, checks(id).length)
      assert.notInclude(JSON.stringify(checks(id)), parent)
    }))

  faultyServer("rechecks a future external graph between passes and keeps prior placements until recovery", (parent) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const root = yield* folder(parent, "Library", { "one.md": "original" })
      const graph = parent + "/external"
      const watches = yield* configured(parent, graph + "/future")
      const added = yield* watches.add(root)
      yield* eventually(Effect.map(watches.list, (all) => all[0]?.lastPass?.files === 1))
      assert.isFalse(yield* fs.exists(graph))
      yield* fs.symlink(root + "/also-future", graph)
      yield* fs.writeFileString(root + "/probe.md", "blocked")
      yield* eventually(Effect.sync(() => checks(added.folderId).some((line) =>
        line.step === "scan" && line.reason === "graph_overlap")))
      assert.deepStrictEqual(yield* pathsIn(added.folderId), ["one.md"])
      assert.lengthOf(handedOff, 1)
      assert.include(yield* message(watches.add(root)), "graph store")
      assert.deepInclude(lines("FOLDER_ADMISSION").at(-1), { outcome: "refused", reason: "graph_overlap" })
      yield* fs.remove(root + "/probe.md")
      yield* fs.remove(graph)
      yield* fs.writeFileString(root + "/two.md", "accepted")
      yield* eventually(Effect.map(watches.list, (all) => all[0]?.lastPass?.files === 2))
      assert.deepStrictEqual(yield* pathsIn(added.folderId), ["one.md", "two.md"])
      assert.lengthOf(handedOff, 2)
    }))

  withServer("resolves parent steps after links and relative aliases to future stores", (parent) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const root = yield* folder(parent, "input")
      const sibling = yield* folder(parent, "input-next")
      yield* folder(root, "child")
      yield* folder(root, "graph")
      yield* fs.symlink(root + "/child", parent + "/alias")
      yield* fs.symlink("alias/../future", parent + "/future-link")
      for (const store of ["/alias/../graph", "/alias/../new", "/future-link", "/future-link/graph"]) {
        assert.isTrue(yield* overlaps(root, parent + store))
        assert.isFalse(yield* overlaps(sibling, parent + store))
      }
    }))

  faultyServer("leaves a relative graph setting invalid without reserving the default store", (parent) =>
    Effect.gen(function*() {
      const root = yield* folder(parent, "graph", { "allowed.md": "no graph configured" })
      const watches = yield* configured(parent, "relative")
      const added = yield* watches.add(root)
      yield* eventually(Effect.map(watches.list, (all) => all[0]?.lastPass?.files === 1))
      assert.deepStrictEqual(yield* pathsIn(added.folderId), ["allowed.md"])
    }))

  faultyServer("goes on after a pass dies of a store error, names the reason, and records what it missed", (parent) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const library = yield* folder(parent, "Library", { "a.md": "first" })
      const watches = yield* startedFaulty
      const added = yield* watches.add(library)
      yield* eventually(Effect.map(watches.list, (all) => all[0]?.lastPass?.files === 1))

      fault.commits = true
      yield* fs.writeFileString(`${library}/b.md`, "second")
      const problem = Effect.map(watches.list, (all) => all[0]?.problem)
      yield* eventually(Effect.map(problem, (text) => text === "An error inside the server stopped the pass (CommitNotApplied)."))
      assert.deepStrictEqual(yield* pathsIn(added.folderId), ["a.md"])
      assert.deepStrictEqual(lines("FOLDER_WATCH_ENDED"), [])

      // With the store's `isStopped` true the reason is the stopped store's.
      fault.stopped = true
      yield* eventually(Effect.map(problem, (text) =>
        text === "The Lake store of this workspace has stopped; the server must be restarted."))
      assert.notInclude(everything(), "UNIQUE constraint failed: ")
      assert.include(logged.join("\n"), "made no pass over the watched folder")

      // The fault ends: the next pass sees the file added meanwhile, and the problem is gone.
      fault.commits = false
      fault.stopped = false
      yield* eventually(Effect.map(pathsIn(added.folderId), (paths) => paths.includes("b.md")))
      yield* eventually(Effect.map(watches.list, (all) => all[0]?.problem === null && all[0]?.lastPass?.files === 2))
      assert.deepStrictEqual(lines("FOLDER_WATCH_ENDED"), [])
    }))

  // As a disk does that is taken out and put back: the watch on it hears nothing of either.
  faultyServer("sees that a folder went and came back, though the file system reported nothing", (parent) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const library = yield* folder(parent, "Library", { "a.md": "first" })
      const watches = yield* startedFaulty
      fault.watch = "quiet"
      const added = yield* watches.add(library)
      yield* eventually(Effect.map(watches.list, (all) => all[0]?.lastPass?.files === 1))

      yield* fs.rename(library, `${parent}/Elsewhere`)
      yield* eventually(Effect.map(watches.list, (all) => all[0]?.problem === "It isn't there."))
      // Nobody can say what a folder that isn't there holds: nothing in it is gone.
      assert.deepStrictEqual(yield* pathsIn(added.folderId), ["a.md"])

      yield* fs.writeFileString(`${parent}/Elsewhere/b.md`, "second")
      yield* fs.rename(`${parent}/Elsewhere`, library)
      yield* eventually(Effect.map(watches.list, (all) => all[0]?.problem === null && all[0]?.lastPass?.files === 2))
      assert.deepStrictEqual(yield* pathsIn(added.folderId), ["a.md", "b.md"])
    }))

  faultyServer("retries a native watch failure without another registration or a pass over the folder", (parent) =>
    Effect.gen(function*() {
      const library = yield* folder(parent, "Library", { "a.md": "first" })
      const watches = yield* startedFaulty
      fault.watch = "throw"
      const added = yield* watches.add(library)
      yield* eventually(Effect.map(watches.list, (all) => all[0]?.problem === "The server can't watch this folder (Error)."))
      fault.watch = false
      const [line, ...more] = lines("WATCH_NATIVE_FAILED")
      assert.lengthOf(more, 0)
      assert.deepInclude(line, { folder_id: added.folderId, state: "pending", step: "watch", error_class: "Error" })
      assert.strictEqual(line?.operation_id, lines("WATCH_STORAGE_CHECK")[0]?.operation_id)
      assert.notInclude(everything(), "secret message")
      assert.notInclude(JSON.stringify(line), library)
      assert.deepStrictEqual(yield* pathsIn(added.folderId), [])
      yield* eventually(Effect.map(watches.list, (all) => all[0]?.lastPass?.files === 1 && all[0]?.problem === null))
      assert.deepStrictEqual(yield* pathsIn(added.folderId), ["a.md"])
      assert.deepStrictEqual(lines("FOLDER_WATCH_ENDED"), [])
    }))

  faultyServer("drops the first queued scan when the native watch fails asynchronously before listing", (parent) =>
    Effect.gen(function*() {
      const library = yield* folder(parent, "Library", { "a.md": "first" })
      const watches = yield* startedFaulty
      const list = vi.spyOn(FolderListing, "list")
      try {
        fault.watch = "delayed"
        const added = yield* watches.add(library)
        yield* eventually(Effect.map(watches.list, (all) => all[0]?.problem !== null))
        assert.isNull((yield* watches.list)[0]?.lastPass)
        assert.strictEqual(list.mock.calls.length, 0)
        assert.lengthOf(lines("WATCH_NATIVE_FAILED"), 1)
        assert.notInclude(everything(), "invented delayed failure")
        fault.watch = false
        yield* eventually(Effect.map(watches.list, (all) => all[0]?.lastPass?.files === 1))
        assert.deepStrictEqual(yield* pathsIn(added.folderId), ["a.md"])
      } finally {
        list.mockRestore()
      }
    }))

  faultyServer("takes a pending watch off the list when it is stopped", (parent) =>
    Effect.gen(function*() {
      const library = yield* folder(parent, "Library", { "a.md": "first" })
      const watches = yield* startedFaulty
      fault.watch = "throw"
      const added = yield* watches.add(library)
      yield* eventually(Effect.map(watches.list, (all) => all[0]?.problem !== null))
      fault.watch = false
      yield* watches.stop(added.folderId)
      assert.deepStrictEqual(
        (yield* watches.list).map((state) => [state.path, state.watched, state.problem]),
        [[library, false, null]]
      )
    }))

  faultyServer("offers its folder to the pipeline once, after the first pass that succeeds after a pass that died", (parent) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const library = yield* folder(parent, "Library", { "a.md": "first" })
      const watches = yield* startedFaulty
      const added = yield* watches.add(library)
      yield* eventually(Effect.map(watches.list, (all) => all[0]?.lastPass?.files === 1))
      // A pass that met no failure asks for no offer.
      assert.deepStrictEqual(reoffered, [])
      const offered = handedOff.length

      // The commit of the new file lands, and the pass dies before the hand-off.
      fault.handoff = true
      yield* fs.writeFileString(`${library}/b.md`, "second")
      yield* eventually(Effect.map(watches.list, (all) =>
        all[0]?.problem === "An error inside the server stopped the pass (Error)."))
      assert.include(yield* pathsIn(added.folderId), "b.md")
      assert.lengthOf(handedOff, offered)
      assert.deepStrictEqual(reoffered, [])

      // The next pass succeeds: the pipeline is offered the folder's versions again, once.
      fault.handoff = false
      yield* eventually(Effect.map(watches.list, (all) => all[0]?.problem === null))
      yield* eventually(Effect.sync(() => reoffered.length > 0))
      assert.deepStrictEqual(reoffered, [added.folderId])
      yield* fs.writeFileString(`${library}/c.md`, "third")
      yield* eventually(Effect.map(pathsIn(added.folderId), (paths) => paths.includes("c.md")))
      yield* Effect.sleep(Duration.millis(500))
      assert.deepStrictEqual(reoffered, [added.folderId])
    }))

  faultyServer("takes the stop of a live watch for no failure", (parent) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const library = yield* folder(parent, "Library", { "a.md": "first" })
      const watches = yield* startedFaulty
      const added = yield* watches.add(library)
      yield* eventually(Effect.map(watches.list, (all) => all[0]?.lastPass?.files === 1))
      const before = logged.length
      yield* watches.stop(added.folderId)
      yield* fs.writeFileString(`${library}/after-stop.md`, "written after the stop")
      // Longer than the retry the watch would take after a failure, and than a pass after a change.
      yield* Effect.sleep(Duration.millis(800))
      assert.deepStrictEqual(lines("FOLDER_WATCH_ENDED"), [])
      assert.notInclude(logged.slice(before).join("\n"), "made no pass")
      // No pass ran: the file written after the stop is not in the Lake.
      assert.deepStrictEqual(yield* pathsIn(added.folderId), ["a.md"])
      assert.deepStrictEqual((yield* watches.list).map((state) => [state.watched, state.problem]), [[false, null]])
    }))

  faultyServer("takes an inner interruption for a failed pass: the watch stays alive and records a file written later", (parent) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const library = yield* folder(parent, "Library", { "a.md": "first" })
      const watches = yield* startedFaulty
      fault.watch = "interrupt"
      const added = yield* watches.add(library)
      yield* eventually(Effect.map(watches.list, (all) =>
        all[0]?.problem === "The server can't watch this folder (interrupted)."))
      assert.strictEqual(lines("WATCH_NATIVE_FAILED")[0]?.error_class, "interrupted")
      assert.deepStrictEqual(lines("FOLDER_WATCH_ENDED"), [])
      fault.watch = false
      yield* fs.writeFileString(`${library}/later.md`, "written after the fault")
      yield* eventually(Effect.map(pathsIn(added.folderId), (paths) => paths.includes("later.md")))
      yield* eventually(Effect.map(watches.list, (all) => all[0]?.problem === null))
    }))

  faultyServer("does not wait for the offer: one that never ends delays no pass, and a stop interrupts it", (parent) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const library = yield* folder(parent, "Library", { "a.md": "first" })
      const watches = yield* startedFaulty
      const added = yield* watches.add(library)
      yield* eventually(Effect.map(watches.list, (all) => all[0]?.lastPass?.files === 1))
      fault.reofferNever = true
      fault.handoff = true
      yield* fs.writeFileString(`${library}/b.md`, "second")
      yield* eventually(Effect.map(watches.list, (all) => all[0]?.problem !== null))
      fault.handoff = false
      yield* eventually(Effect.map(watches.list, (all) => all[0]?.problem === null))
      yield* eventually(Effect.sync(() => reoffered.length === 1))
      // The offer is still out; the folder's next file is recorded all the same.
      yield* fs.writeFileString(`${library}/c.md`, "third")
      yield* eventually(Effect.map(pathsIn(added.folderId), (paths) => paths.includes("c.md")))
      assert.strictEqual(offersInterrupted, 0)
      yield* watches.stop(added.folderId)
      assert.strictEqual(offersInterrupted, 1)
    }))

  faultyServer("asks for no offer after a typed failure", (parent) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const library = yield* folder(parent, "Library", { "a.md": "first" })
      const watches = yield* startedFaulty
      yield* watches.add(library)
      yield* eventually(Effect.map(watches.list, (all) => all[0]?.lastPass?.files === 1))
      // The folder goes: the pass fails with a typed failure (it can't list the folder).
      yield* fs.remove(library, { recursive: true })
      yield* eventually(Effect.map(watches.list, (all) => all[0]?.problem !== null))
      assert.notInclude(String((yield* watches.list)[0]?.problem), "An error inside the server")
      assert.deepStrictEqual(lines("FOLDER_WATCH_ENDED"), [])
      yield* fs.makeDirectory(library)
      yield* fs.writeFileString(`${library}/back.md`, "back")
      yield* eventually(Effect.map(watches.list, (all) => all[0]?.problem === null))
      yield* Effect.sleep(Duration.millis(400))
      assert.deepStrictEqual(reoffered, [])
    }))

  faultyServer("names a defect's class only when it is a plain name", (parent) =>
    Effect.gen(function*() {
      const library = yield* folder(parent, "Library", { "a.md": "first" })
      const watches = yield* startedFaulty
      fault.watch = "free text"
      yield* watches.add(library)
      yield* eventually(Effect.map(watches.list, (all) => all[0]?.problem === "The server can't watch this folder (unknown)."))
      assert.deepStrictEqual(lines("WATCH_NATIVE_FAILED").map((line) => line.error_class), ["unknown"])
      assert.notInclude(everything(), "secret message")
      assert.notInclude(everything(), "/private/invented")
    }))
})

// macOS holds back the call that opens a folder until its question is answered, and a network disk may never answer. The
// stand-in: a child that asks for a folder under a path in `silent` doesn't end, and the server's own calls that open such
// a folder are written down in `held`. The one that starts a native watch holds up the whole server meanwhile, as it does there.
describe("A watched folder that doesn't open", () => {
  const silent = new Set<string>()
  const held: Array<string> = []
  const isSilent = (path: string) => [...silent].some((each) => path === each || path.startsWith(`${each}/`))
  const logged: Array<string> = []

  const ask = Effect.fnUntraced(function*(path: string) {
    while (isSilent(path)) yield* Effect.sleep(Duration.millis(10))
  })
  const standIn = <A, E, R>(effect: Effect.Effect<A, E, R>) =>
    effect.pipe(
      Effect.updateContext((context: Context.Context<R>) => {
        const real = Context.getUnsafe(context as Context.Context<FileSystem.FileSystem>, FileSystem.FileSystem)
        return Context.add(context, FileSystem.FileSystem, FileSystem.FileSystem.of({
          ...real,
          watch: (path, options) => {
            if (isSilent(path)) {
              held.push(`watch ${path}`)
              Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 2000)
            }
            return real.watch(path, options)
          }
        })) as Context.Context<R>
      }),
      Effect.provideService(FolderAccess, { ask, patience: Duration.millis(300) })
    )
  const watching = standIn(Layer.build(FolderWatches.layer({
    watch: { quiet: Duration.millis(50), settle: Duration.millis(100), retry: Duration.millis(200), recheck: Duration.millis(200) }
  })).pipe(Effect.map((context) => Context.get(context, FolderWatches))))

  const silentServer = <E>(name: string, body: (parent: string) => Effect.Effect<void, E, Needs>) =>
    withServer(name, (parent) =>
      Effect.suspend(() => {
        silent.clear()
        held.length = 0
        logged.length = 0
        return body(parent).pipe(Effect.provide(Logger.layer([Logger.make((options) => { logged.push(String(options.message)) })])))
      }))

  // The routes of the web app on these watches.
  const web = Effect.fnUntraced(function*(watches: FolderWatches["Service"]) {
    const { handler } = yield* Effect.acquireRelease(
      Effect.sync(() =>
        HttpRouter.toWebHandler(
          FolderRoutes.pipe(Layer.provide([
            Layer.succeed(FolderWatches, watches),
            Layer.succeed(FolderAccess, { ask, patience: Duration.millis(300) }),
            NodeHttpServer.layerHttpServices,
            NodeServices.layer
          ])),
          { disableLogger: true }
        )
      ),
      (web) => Effect.promise(() => web.dispose())
    )
    return (address: string, body?: unknown) =>
      Effect.promise(async () => {
        const response = await handler(new Request(`http://127.0.0.1${address}`, {
          method: body === undefined ? "GET" : "POST",
          headers: { host: "127.0.0.1:8100", "content-type": "application/json" },
          ...(body === undefined ? {} : { body: JSON.stringify(body) })
        }))
        const json: any = await response.json()
        return { status: response.status, json }
      })
  })
  const byPath = (watches: FolderWatches["Service"], path: string) =>
    Effect.map(watches.list, (all) => all.find((each) => each.path === path))

  silentServer("holds up nothing else, is shown with what to do, and is watched once it opens", (parent) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const library = yield* folder(parent, "Library", { "a.md": "a", "stays.md": "stays" })
      const inbox = yield* folder(parent, "Inbox")
      const [id, other] = yield* Effect.scoped(Effect.gen(function*() {
        const watches = yield* watching
        const added = yield* watches.add(library)
        const second = yield* watches.add(inbox)
        yield* eventually(Effect.map(byPath(watches, library), (state) => state?.lastPass?.files === 2))
        return [added.folderId, second.folderId] as const
      }))

      // The server starts again, and macOS asks.
      silent.add(library)
      const watches = yield* watching
      yield* fs.remove(`${library}/a.md`)
      yield* fs.writeFileString(`${library}/b.md`, "written meanwhile")
      yield* fs.writeFileString(`${inbox}/c.md`, "in the folder beside it")
      // A request is answered, and the other folder is watched.
      const answer = yield* (yield* web(watches))(`/folders/browse?path=${encodeURIComponent(parent)}`)
      assert.deepStrictEqual(answer.json.folders.map((each: any) => each.name), ["Inbox", "Library"])
      yield* eventually(Effect.map(pathsIn(other), (paths) => paths.join() === "c.md"))
      assert.deepStrictEqual(held, [])
      yield* eventually(Effect.map(byPath(watches, library), (state) => state?.problem !== null))
      const state = yield* byPath(watches, library)
      assert.deepStrictEqual([state?.watched, state?.lastPass, state?.problem], [true, null, notOpened])
      // It waits on: it opens nothing itself, takes no file for gone, and has said so once.
      yield* Effect.sleep(Duration.millis(600))
      assert.deepStrictEqual(held, [])
      assert.deepStrictEqual(yield* pathsIn(id), ["a.md", "stays.md"])
      assert.lengthOf(logged.filter((line) => line.includes(notOpened)), 1)

      // Somebody answers the question.
      silent.clear()
      yield* eventually(Effect.map(pathsIn(id), (paths) => paths.join() === "b.md,stays.md"))
      yield* eventually(Effect.map(byPath(watches, library), (state) => state?.problem === null))
      // It is watched as any folder is.
      yield* fs.writeFileString(`${library}/later.md`, "later")
      yield* eventually(Effect.map(pathsIn(id), (paths) => paths.includes("later.md")))
    }))

  silentServer("is refused with what to do when it is added or looked into, and can be added once it opens", (parent) =>
    Effect.gen(function*() {
      const library = yield* folder(parent, "Library", { "a.md": "a" })
      const inbox = yield* folder(parent, "Inbox")
      const watches = yield* watching
      const request = yield* web(watches)
      silent.add(library)
      const refused = yield* request("/folders", { path: library })
      assert.deepStrictEqual(refused, {
        status: 400,
        json: { message: `The server can't watch ${library} yet. ${notOpened} Then add the folder again.` }
      })
      const shut = yield* request(`/folders/browse?path=${encodeURIComponent(library)}`)
      assert.deepStrictEqual(shut, { status: 400, json: { message: `The server can't open ${library} yet. ${notOpened}` } })
      assert.deepStrictEqual(yield* folderNames, [])

      // One that waits holds up no other.
      const [, added] = yield* Effect.all([
        request("/folders", { path: library }),
        request("/folders", { path: inbox }).pipe(Effect.tap(() => Effect.sync(() => assert.isTrue(isSilent(library)))))
      ], { concurrency: "unbounded" })
      assert.strictEqual(added.status, 200)

      silent.clear()
      yield* eventually(Effect.map(request("/folders", { path: library }), (added) => added.status === 200))
      yield* eventually(Effect.map(byPath(watches, library), (state) => state?.lastPass?.files === 1))
    }))

  silentServer("holds up neither the start of the server nor the other folders when its disk says nothing at all", (parent) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const library = yield* folder(parent, "Library", { "a.md": "a" })
      const inbox = yield* folder(parent, "Inbox")
      yield* Effect.scoped(Effect.gen(function*() {
        const watches = yield* watching
        yield* watches.add(library)
        yield* watches.add(inbox)
        yield* eventually(Effect.map(byPath(watches, library), (state) => state?.lastPass?.files === 1))
      }))
      silent.add(library)
      const watches = yield* watching
      assert.deepStrictEqual(
        (yield* watches.list).map((state) => [state.path, state.watched, state.problem]),
        [[library, true, notOpened], [inbox, true, null]]
      )
      yield* fs.writeFileString(`${library}/b.md`, "written meanwhile")
      silent.clear()
      yield* eventually(Effect.map(byPath(watches, library), (state) => state?.lastPass?.files === 2))
    }))

  silentServer("is shown as refused when the server may not read it, and is watched once it may", (parent) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const library = yield* folder(parent, "Library", { "a.md": "a" })
      const id = yield* Effect.scoped(Effect.gen(function*() {
        const watches = yield* watching
        const added = yield* watches.add(library)
        yield* eventually(Effect.map(byPath(watches, library), (state) => state?.lastPass?.files === 1))
        return added.folderId
      }))
      // The question was answered with no.
      yield* fs.chmod(library, 0)
      const watches = yield* watching
      yield* Effect.gen(function*() {
        const refusal = "The server isn't allowed to read it."
        yield* eventually(Effect.map(byPath(watches, library), (state) => state?.problem === refusal))
        // It tries on, and has said so once.
        yield* Effect.sleep(Duration.millis(700))
        assert.lengthOf(logged.filter((line) => line.includes(refusal)), 1)
        assert.deepStrictEqual(yield* pathsIn(id), ["a.md"])
      }).pipe(Effect.ensuring(Effect.ignore(fs.chmod(library, 0o700))))
      yield* fs.writeFileString(`${library}/b.md`, "b")
      yield* eventually(Effect.map(pathsIn(id), (paths) => paths.join() === "a.md,b.md"))
      yield* eventually(Effect.map(byPath(watches, library), (state) => state?.problem === null))
    }))

  silentServer("is shown with what to do when its disk stops answering in the middle of a pass", (parent) =>
    Effect.gen(function*() {
      const library = yield* folder(parent, "Library", { "a.md": "a" })
      const watches = yield* watching
      const real = FolderListing.list
      const list = vi.spyOn(FolderListing, "list").mockImplementation((root) => {
        silent.add(library)
        return Effect.andThen(ask(library), real(root))
      })
      try {
        const { folderId } = yield* watches.add(library)
        yield* eventually(Effect.map(byPath(watches, library), (state) => state?.problem === stopped))
        list.mockRestore()
        silent.clear()
        yield* eventually(Effect.map(byPath(watches, library), (state) => state?.problem === null))
        yield* eventually(Effect.map(pathsIn(folderId), (paths) => paths.join() === "a.md"))
      } finally {
        list.mockRestore()
      }
    }))
})
