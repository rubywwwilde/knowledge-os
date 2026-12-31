// What the web app and MCP say of a watched folder that isn't read, or not in full: its state and the true reason, and the look
// that a person can ask for once it is put right (FolderWatches.ts, FolderFaults.ts, FolderRoutes.ts, McpFolders.ts).
import { NodeCrypto, NodeHttpServer, NodeServices } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { LakeStore } from "@knowledge-os/lake/LakeStore"
import * as Queries from "@knowledge-os/lake/queries"
import { inMemory } from "@knowledge-os/lake/testing"
import { Clock, ConfigProvider, Context, Duration, Effect, Fiber, FileSystem, Layer, Stream } from "effect"
import { McpProtocol, McpServer } from "effect/ai"
import { HttpRouter } from "effect/http"
import {
  appendFileSync, chmodSync, existsSync, mkdirSync, mkdtempSync, readFileSync, realpathSync, renameSync, rmSync, symlinkSync, utimesSync, writeFileSync
} from "node:fs"
import * as fsPromises from "node:fs/promises"
import { tmpdir } from "node:os"
import { vi } from "vitest"
import { BlobStore } from "./BlobStore.ts"
import { FolderRoutes } from "./FolderRoutes.ts"
import { FolderAccess, notOpened, slowRead, stopped } from "./FolderWatchAccess.ts"
import * as FolderWatch from "./FolderWatch.ts"
import { FolderWatches } from "./FolderWatches.ts"
import * as LocalOnly from "./LocalOnly.ts"
import { FolderToolHandlers, FolderTools } from "./McpFolders.ts"
import { eventually } from "./testing.ts"
import { Unreadable } from "./Unreadable.ts"
import { WatchedFiles } from "./WatchedFiles.ts"
import { WatchedFolders } from "./WatchedFolders.ts"

const services = Layer.mergeAll(NodeServices.layer, NodeCrypto.layer)

// A folder in `silent` is on a disk that doesn't answer. `asked` counts the programs that would have been started to find out.
const silent = new Set<string>()
let asked = 0
const ask = Effect.fnUntraced(function*(path: string) {
  asked += 1
  while (silent.has(path)) yield* Effect.sleep(Duration.millis(10))
})
const access = { ask, patience: Duration.millis(300) }

// The clock an hour behind.
const hourBehind = (clock: Clock.Clock): Clock.Clock => ({
  currentTimeMillisUnsafe: () => clock.currentTimeMillisUnsafe() - 3_600_000,
  currentTimeMillis: Effect.map(clock.currentTimeMillis, (now) => now - 3_600_000),
  currentTimeNanosUnsafe: () => clock.currentTimeNanosUnsafe() - 3_600_000_000_000n,
  currentTimeNanos: Effect.map(clock.currentTimeNanos, (now) => now - 3_600_000_000_000n),
  monotonicTimeNanosUnsafe: () => clock.monotonicTimeNanosUnsafe(),
  monotonicTimeNanos: clock.monotonicTimeNanos,
  sleep: (duration) => clock.sleep(duration)
})

// What the test does in the middle of the copying of a file, which is never cloned here.
let onCopy: (source: string, copy: string) => void = () => undefined
let publishes: () => void | Promise<void> = () => undefined
const blobStore = (directory: string) =>
  BlobStore.layer(
    directory,
    async () => ({ reflinkFile: async (source: string, copy: string) => { onCopy(source, copy); throw new Error("no clones here") } }) as never,
    async (copy, blob) => { await publishes(); await fsPromises.rename(copy, blob) }
  )

interface Waits { readonly retry?: Duration.Duration; readonly recheck?: Duration.Duration; readonly clock?: Clock.Clock }
const short = { retry: Duration.millis(200), recheck: Duration.millis(200) }

// The server's watches as they are after a start, and what the web app and an agent get from them. The file system reports
// nothing, and with no waits given no pass comes by itself after the first.
const started = Effect.fnUntraced(function*({ clock, recheck = Duration.hours(1), retry = Duration.hours(1) }: Waits = {}) {
  const real = yield* FileSystem.FileSystem
  const now = yield* Clock.Clock
  const store = yield* LakeStore
  const watches = Context.get(
    yield* Layer.build(FolderWatches.layer({ watch: { quiet: Duration.millis(50), settle: Duration.millis(100), retry, recheck } })).pipe(
      Effect.provideService(FileSystem.FileSystem, FileSystem.FileSystem.of({ ...real, watch: () => Stream.never })),
      Effect.provideService(Clock.Clock, clock ?? now)
    ),
    FolderWatches
  )
  const { handler } = yield* Effect.acquireRelease(
    Effect.sync(() =>
      HttpRouter.toWebHandler(
        Layer.mergeAll(
          FolderRoutes,
          McpServer.toolkit(FolderTools),
          McpServer.layerHttp({
            name: "test", version: "0", path: "/mcp", protocols: [McpProtocol.v2025_06_18], allowedOrigins: [], allowSessionTermination: true
          })
        ).pipe(Layer.provide([
          FolderToolHandlers.pipe(Layer.provide([Layer.succeed(FolderWatches, watches), Layer.succeed(LakeStore, store)])),
          Layer.succeed(FolderWatches, watches), Layer.succeed(FolderAccess, access), LocalOnly.layer,
          NodeHttpServer.layerHttpServices, NodeServices.layer
        ])),
        { disableLogger: true }
      )
    ),
    (web) => Effect.promise(() => web.dispose())
  )
  const send = async (address: string, body?: unknown, session?: string) => {
    const response = await handler(new Request(`http://127.0.0.1${address}`, {
      method: body === undefined ? "GET" : "POST",
      headers: {
        host: "127.0.0.1:8100", "content-type": "application/json", accept: "application/json, text/event-stream",
        "mcp-protocol-version": "2025-06-18", ...(session === undefined ? {} : { "mcp-session-id": session })
      },
      ...(body === undefined ? {} : { body: JSON.stringify(body) })
    }))
    const text = await response.text()
    return { status: response.status, json: text === "" ? undefined : JSON.parse(text) as any, session: response.headers.get("mcp-session-id") }
  }
  const hello = { protocolVersion: "2025-06-18", capabilities: {}, clientInfo: { name: "test-agent", version: "1" } }
  const { session } = yield* Effect.promise(() => send("/mcp", { jsonrpc: "2.0", id: 1, method: "initialize", params: hello }))
  yield* Effect.promise(() => send("/mcp", { jsonrpc: "2.0", method: "notifications/initialized" }, session ?? undefined))
  const tool = (name: string, args: object = {}) =>
    Effect.promise(async () => (await send("/mcp", { jsonrpc: "2.0", id: 2, method: "tools/call", params: { name, arguments: args } }, session ?? undefined)).json)
  const page = Effect.promise(async () => (await send("/folders")).json.folders as Array<any>)
  // One folder as the web app shows it. An agent is told the same, with the folder's name and without its path.
  const folder = (folderId: string) => Effect.gen(function*() {
    const one = (yield* page).find((each) => each.folderId === folderId)
    return one as any
  })
  const agentSees = (folderId: string) => Effect.map(tool("watched_folders"), (answer) =>
    answer.result.structuredContent.folders.find((each: any) => each.folderId === folderId))
  const is = (folderId: string, state: string) => eventually(Effect.map(folder(folderId), (one) => one?.state === state))
  const press = (path: string) => Effect.promise(() => send("/folders", { path }))
  return { watches, page, folder, agentSees, is, press, tool }
})

type Needs = Effect.Services<ReturnType<typeof started>> | BlobStore | WatchedFolders | WatchedFiles | FileSystem.FileSystem | LakeStore

// A test with a directory to make folders in, a blob store in `blobs` and a server whose list of folders is the file `list`.
interface Places { readonly parent: string; readonly blobs: string; readonly list: string }
const withServer = <E>(name: string, body: (places: Places) => Effect.Effect<void, E, Needs>) =>
  it.live(name, () =>
    Effect.gen(function*() {
      const root = realpathSync(mkdtempSync(`${tmpdir()}/kos-trouble-`))
      for (const each of ["files", "data", "store"]) mkdirSync(`${root}/${each}`)
      const places = { parent: `${root}/files`, blobs: `${root}/store/blobs`, list: `${root}/data/watched-folders.json` }
      const server = Layer.mergeAll(
        blobStore(places.blobs), WatchedFolders.layer(places.list), WatchedFiles.layer(`${root}/data/watched-files.sqlite`)
      ).pipe(Layer.provideMerge(services))
      silent.clear()
      onCopy = () => undefined
      publishes = () => undefined
      const log = vi.spyOn(process.stderr, "write").mockImplementation(() => true)
      yield* inMemory(Effect.scoped(body(places)).pipe(
        Effect.provideService(FolderAccess, access),
        Effect.provide(Layer.merge(server, ConfigProvider.layer(ConfigProvider.fromUnknown({ DATA_DIR: `${root}/data` }))))
      )).pipe(Effect.ensuring(Effect.sync(() => {
        silent.clear()
        log.mockRestore()
        if (existsSync(places.blobs)) chmodSync(places.blobs, 0o700)
        rmSync(root, { recursive: true, force: true })
      })))
    }).pipe(Effect.scoped, Effect.provide(services)), 60_000)

// Until every file written before is old enough for a pass to read it.
const settled = Effect.sleep(Duration.millis(200))
const make = Effect.fnUntraced(function*(root: string, count: number) {
  mkdirSync(root, { recursive: true })
  for (let file = 0; file < count; file++) writeFileSync(`${root}/${file}.md`, `${root.split("/").at(-1)} ${file}`)
  yield* settled
  return root
})
// The paths of the files the Lake has in a folder, each as often as it is there.
const pathsIn = (folderId: string) =>
  LakeStore.use((store) => Effect.sync(() =>
    store.run(Queries.filesIn, folderId).map((file) => `${file.path}${file.gone ? " gone" : ""}`).sort()))
// The one place where a test sets the process's own environment (Intake.ts, `reserveBytes`).
const environment = process.env
const reserve = "KWIZ_STORE_RESERVE_BYTES"
const has = (folderId: string, count: number) => eventually(Effect.map(pathsIn(folderId), (paths) => paths.length === count))

// Holds the copying of the files that `isHeld` names, by the last part of their path.
const holdPuts = Effect.fnUntraced(function*(isHeld: (name: string) => boolean) {
  const blobs = yield* BlobStore
  const { put } = blobs
  vi.spyOn(blobs, "put").mockImplementation((source, look, op) => Effect.gen(function*() {
    while (isHeld(source.slice(source.lastIndexOf("/") + 1))) yield* Effect.sleep(Duration.millis(10))
    return yield* put(source, look, op)
  }))
})

// Nothing is closed to root.
const isRoot = process.getuid?.() === 0
const link = { kind: "left_out", reason: "The app doesn't follow links." }
const denied = "The server isn't allowed to read it."

describe("A folder that is read only in part", () => {
  const locked = Effect.fnUntraced(function*(parent: string) {
    const notes = yield* make(`${parent}/Notes`, 23)
    mkdirSync(`${notes}/private`)
    writeFileSync(`${notes}/private/diary.md`, "a diary")
    writeFileSync(`${notes}/locked.md`, "a locked file")
    symlinkSync(`${notes}/0.md`, `${notes}/link.md`)
    chmodSync(`${notes}/locked.md`, 0o000)
    chmodSync(`${notes}/private`, 0o000)
    const unlock = () => {
      chmodSync(`${notes}/private`, 0o700)
      chmodSync(`${notes}/locked.md`, 0o600)
    }
    yield* settled
    return { notes, unlock }
  })

  withServer("names what it may not read with the reason, and has it within seconds once a person asks", ({ parent }) =>
    Effect.gen(function*() {
      if (isRoot) return
      const { notes, unlock } = yield* locked(parent)
      const { agentSees, folder, is, press, watches } = yield* started()
      const { folderId } = yield* watches.add(notes)
      yield* is(folderId, "partly")
      assert.lengthOf(yield* pathsIn(folderId), 23)
      const { triedAt, ...state } = yield* folder(folderId)
      assert.deepStrictEqual(state, {
        folderId, path: notes, state: "partly", code: null, reason: null, slow: null, file: null, looking: false,
        lastPass: { at: triedAt, files: 23 }, waitingCount: 0,
        notRead: [
          { path: "locked.md", kind: "file", reason: denied }, { path: "private", kind: "folder", reason: denied }, { path: "link.md", ...link }
        ],
        notReadCount: 2, leftOutCount: 1
      })
      const { path: _, ...seen } = { ...state, triedAt, name: "Notes" }
      assert.deepStrictEqual(yield* agentSees(folderId), seen)

      unlock()
      yield* Effect.sleep(Duration.millis(400))
      assert.lengthOf(yield* pathsIn(folderId), 23)
      assert.strictEqual((yield* press(notes)).status, 200)
      yield* is(folderId, "watching")
      const paths = yield* pathsIn(folderId)
      assert.deepStrictEqual([paths.length, new Set(paths).size], [25, 25])
      // The link stands as left out, and is no trouble.
      const now = yield* folder(folderId)
      assert.deepStrictEqual([now.notRead, now.notReadCount, now.leftOutCount], [[{ path: "link.md", ...link }], 0, 1])
    }))

  withServer("has the rest without anybody asking", ({ parent }) =>
    Effect.gen(function*() {
      if (isRoot) return
      const { notes, unlock } = yield* locked(parent)
      const { is, watches } = yield* started(short)
      const { folderId } = yield* watches.add(notes)
      yield* is(folderId, "partly")
      unlock()
      yield* is(folderId, "watching")
      assert.lengthOf(yield* pathsIn(folderId), 25)
    }))

  withServer("counts what the library has, and apart from it the files that are still being written", ({ parent }) =>
    Effect.gen(function*() {
      const notes = yield* make(`${parent}/Notes`, 3)
      writeFileSync(`${notes}/log.txt`, "a line\n")
      const writing = yield* Effect.forkScoped(Effect.forever(Effect.andThen(
        Effect.sync(() => appendFileSync(`${notes}/log.txt`, "a line\n")), Effect.sleep(Duration.millis(20))
      )))
      const { agentSees, folder, watches } = yield* started()
      const { folderId } = yield* watches.add(notes)
      yield* eventually(Effect.map(folder(folderId), ({ lastPass }) => lastPass !== null))
      const state = yield* folder(folderId)
      assert.deepStrictEqual([state.state, state.lastPass.files, state.waitingCount, state.notReadCount], ["watching", 3, 1, 0])
      const seen = yield* agentSees(folderId)
      assert.deepStrictEqual([seen.lastPass.files, seen.waitingCount], [3, 1])
      assert.deepStrictEqual(yield* pathsIn(folderId), ["0.md", "1.md", "2.md"])
      yield* Fiber.interrupt(writing)
      yield* eventually(Effect.map(folder(folderId), ({ lastPass, waitingCount }) => lastPass.files === 4 && waitingCount === 0))
      assert.lengthOf(yield* pathsIn(folderId), 4)
    }))

  // On a disk that keeps no time of its own for a change, such as a USB stick, a file has the date that the camera or the other
  // computer gave it. Here the server's clock is behind instead.
  withServer("names a file that is dated ahead of the clock, which the library doesn't have", ({ parent }) =>
    Effect.gen(function*() {
      const notes = yield* make(`${parent}/Notes`, 3)
      for (const name of ["0.md", "1.md"]) utimesSync(`${notes}/${name}`, 1_600_000_000, 1_600_000_000)
      const { agentSees, folder, is, watches } = yield* started({ clock: hourBehind(yield* Clock.Clock) })
      const { folderId } = yield* watches.add(notes)
      yield* is(folderId, "partly")
      const ahead = {
        path: "2.md", kind: "file",
        reason: "Its date is ahead of this Mac's clock. It comes in once that time has passed, or correct the date."
      }
      for (const state of [yield* folder(folderId), yield* agentSees(folderId)]) {
        assert.deepStrictEqual([state.lastPass.files, state.waitingCount, state.notReadCount, state.notRead], [2, 0, 1, [ahead]])
      }
      assert.deepStrictEqual(yield* pathsIn(folderId), ["0.md", "1.md"])
    }))

  withServer("goes on when a file is deleted, or closed, in the middle of its copying", ({ parent }) =>
    Effect.gen(function*() {
      if (isRoot) return
      const notes = yield* make(`${parent}/Notes`, 3)
      onCopy = (source) => {
        if (source.endsWith("/0.md")) rmSync(source)
        if (source.endsWith("/1.md")) chmodSync(source, 0o000)
      }
      const { folder, is, watches } = yield* started()
      const failed: Array<string> = []
      const { folderId } = yield* watches.add(notes)
      yield* eventually(Effect.map(folder(folderId), (one) => {
        if (one.code !== null) failed.push(one.code)
        return one.lastPass !== null
      }))
      yield* is(folderId, "partly")
      const { notRead } = yield* folder(folderId)
      assert.deepStrictEqual([failed, notRead], [[], [{ path: "1.md", kind: "file", reason: denied }]])
      assert.deepStrictEqual(yield* pathsIn(folderId), ["2.md"])
    }))
})

describe("A fault of the app's own storage", () => {
  const words = {
    no_room: "There is no room left on the disk of the app's own storage. Free some room there.",
    storage_denied: "The app isn't allowed to write to its own storage. Give it back the permission.",
    storage_readonly: "The disk of the app's own storage can only be read.",
    storage_missing: "The app's own storage isn't there. Connect its disk or put the folder back.",
    storage_changed: "The app's own storage isn't the disk or folder it started with. If the right disk is connected, restart the app; " +
      "restarting the Mac does it too."
  }
  // How each is made and put right again.
  const faults: ReadonlyArray<readonly [keyof typeof words, boolean, (blobs: string) => void, (blobs: string) => void]> = [
    ["storage_denied", false, (blobs) => chmodSync(blobs, 0o500), (blobs) => chmodSync(blobs, 0o700)],
    ["storage_missing", false, (blobs) => renameSync(blobs, `${blobs}-away`), (blobs) => renameSync(`${blobs}-away`, blobs)],
    ["storage_changed", false, (blobs) => { renameSync(blobs, `${blobs}-away`); mkdirSync(`${blobs}/incoming`, { recursive: true }) },
      (blobs) => { rmSync(blobs, { recursive: true }); renameSync(`${blobs}-away`, blobs) }],
    ["storage_readonly", true, () => { publishes = () => { throw Object.assign(new Error("read only"), { code: "EROFS" }) } },
      () => { publishes = () => undefined }],
    ["no_room", true, () => { environment[reserve] = String(Number.MAX_SAFE_INTEGER) }, () => { delete environment[reserve] }]
  ]
  for (const [code, isCopying, broken, cured] of faults) {
    withServer(`is told as one and not as the file's: ${code}`, ({ blobs, parent }) =>
      Effect.gen(function*() {
        if (isRoot && code === "storage_denied") return
        const notes = yield* make(`${parent}/Notes`, 5)
        const { agentSees, folder, is, watches } = yield* started(short)
        broken(blobs)
        yield* Effect.gen(function*() {
          const { folderId } = yield* watches.add(notes)
          yield* is(folderId, "failing")
          const state = yield* folder(folderId)
          assert.deepStrictEqual([state.code, state.reason, state.lastPass, state.notRead], [code, words[code], null, []])
          if (isCopying) assert.match(state.file.path, /^[0-4]\.md$/)
          else assert.isNull(state.file)
          if (isCopying) assert.strictEqual(state.file.size, "Notes 0".length)
          const seen = yield* agentSees(folderId)
          assert.deepStrictEqual([seen.code, seen.reason], [code, words[code]])
          assert.notInclude(JSON.stringify(seen), parent)
          assert.deepStrictEqual(yield* pathsIn(folderId), [])

          cured(blobs)
          yield* is(folderId, "watching")
          assert.deepStrictEqual(yield* pathsIn(folderId), ["0.md", "1.md", "2.md", "3.md", "4.md"])
        }).pipe(Effect.ensuring(Effect.sync(() => { if (existsSync(`${blobs}-away`)) cured(blobs); delete environment[reserve] })))
      }))
  }
})

describe("A fault that is put right", () => {
  const spent = (folder: any) => [folder.state, folder.code, folder.reason, folder.looking]
  const beingRead = ["reading", null, null, true]

  withServer("of a folder that was away, or of the whole storage, isn't told any more while the files are being copied", ({ blobs, parent }) =>
    Effect.gen(function*() {
      if (isRoot) return
      const notes = `${parent}/Notes`
      const faults: ReadonlyArray<readonly [string, () => void, () => void]> = [
        ["not_there", () => renameSync(notes, `${notes}-away`), () => renameSync(`${notes}-away`, notes)],
        ["storage_denied", () => chmodSync(blobs, 0o500), () => chmodSync(blobs, 0o700)]
      ]
      yield* make(notes, 3)
      const { agentSees, folder, is, press, watches } = yield* started({ recheck: Duration.millis(200) })
      const { folderId } = yield* watches.add(notes)
      yield* is(folderId, "watching")
      let isHeld = false
      yield* holdPuts(() => isHeld)
      for (const [at, [code, broken, cured]] of faults.entries()) {
        broken()
        yield* eventually(Effect.map(folder(folderId), (one) => one.code === code && !one.looking))
        isHeld = true
        cured()
        writeFileSync(`${notes}/new ${at}.md`, "a new file")
        yield* settled
        assert.strictEqual((yield* press(notes)).status, 200)
        yield* eventually(Effect.map(folder(folderId), (one) => one.state === "reading"))
        assert.deepStrictEqual([spent(yield* folder(folderId)), spent(yield* agentSees(folderId))], [beingRead, beingRead])
        // What takes long is said as in any other reading.
        yield* eventually(Effect.map(folder(folderId), (one) => one.slow === slowRead))
        assert.deepStrictEqual(spent(yield* folder(folderId)), beingRead)
        isHeld = false
        yield* is(folderId, "watching")
        yield* has(folderId, 4 + at)
      }
    }))

  withServer("of one file is told until that file is copied, with word that a reading is under way", ({ parent }) =>
    Effect.gen(function*() {
      const notes = yield* make(`${parent}/Notes`, 3)
      const held = new Set<string>()
      yield* holdPuts((name) => held.has(name))
      const { agentSees, folder, is, press, watches } = yield* started()
      environment[reserve] = String(Number.MAX_SAFE_INTEGER)
      yield* Effect.gen(function*() {
        const { folderId } = yield* watches.add(notes)
        yield* is(folderId, "failing")
        const { file, looking } = yield* folder(folderId)
        assert.isFalse(looking)
        for (const name of ["0.md", "1.md", "2.md"]) held.add(name)
        delete environment[reserve]
        yield* press(notes)
        yield* eventually(Effect.map(folder(folderId), (one) => one.slow !== null))
        const during = yield* folder(folderId)
        assert.deepStrictEqual([during.state, during.code, during.file, during.looking], ["failing", "no_room", file, true])
        assert.isTrue((yield* agentSees(folderId)).looking)
        held.delete(file.path)
        yield* eventually(Effect.map(folder(folderId), (one) => one.state === "reading"))
        assert.deepStrictEqual(spent(yield* folder(folderId)), beingRead)
        held.clear()
        yield* is(folderId, "watching")
        assert.isFalse((yield* folder(folderId)).looking)
      }).pipe(Effect.ensuring(Effect.sync(() => { delete environment[reserve] })))
    }))

  withServer("doesn't come and go while it lasts, though the app tries again and again", ({ blobs, parent }) =>
    Effect.gen(function*() {
      if (isRoot) return
      const notes = yield* make(`${parent}/Notes`, 5)
      const { folder, watches } = yield* started({ retry: Duration.millis(100), recheck: Duration.millis(100) })
      const { folderId } = yield* watches.add(notes)
      yield* has(folderId, 5)
      const faults: ReadonlyArray<readonly [string, () => void, () => void]> = [
        ["not_there", () => renameSync(notes, `${notes}-away`), () => renameSync(`${notes}-away`, notes)],
        ["storage_denied", () => chmodSync(blobs, 0o500), () => chmodSync(blobs, 0o700)],
        ["no_room", () => { environment[reserve] = String(Number.MAX_SAFE_INTEGER); writeFileSync(`${notes}/6.md`, "new") },
          () => { delete environment[reserve] }]
      ]
      yield* Effect.forEach(faults, ([code, broken, cured]) => Effect.gen(function*() {
        broken()
        yield* eventually(Effect.map(folder(folderId), (one) => one.code === code))
        const said = new Set<string>()
        const tries = new Set<string>()
        for (let times = 0; times < 150; times++) {
          const one = yield* folder(folderId)
          said.add(one.code)
          tries.add(one.triedAt)
          yield* Effect.sleep(Duration.millis(10))
        }
        assert.deepStrictEqual([...said], [code])
        assert.isAbove(tries.size, 2)
        cured()
        yield* eventually(Effect.map(folder(folderId), (one) => one.state === "watching"))
      })).pipe(Effect.ensuring(Effect.sync(() => { delete environment[reserve] })))
    }))
})

describe("A folder that isn't read", () => {
  // A folder that a server took in before, and that has `count` files.
  const takenIn = (root: string, count: number) =>
    Effect.scoped(Effect.gen(function*() {
      yield* make(root, count)
      const { is, watches } = yield* started()
      const { folderId } = yield* watches.add(root)
      yield* is(folderId, "watching")
      yield* has(folderId, count)
      return folderId
    }))

  withServer("is away when it was moved, when an empty folder is at its place, and after a restart, and comes back by a press", ({ parent }) =>
    Effect.gen(function*() {
      const notes = `${parent}/Notes`
      const folderId = yield* takenIn(notes, 3)
      const moved = `${parent}/elsewhere`
      renameSync(notes, moved)
      const away = { state: "away", code: "not_there", reason: "It isn't at its place." }
      for (const isEmpty of [false, true]) {
        if (isEmpty) mkdirSync(notes)
        yield* Effect.scoped(Effect.gen(function*() {
          const { agentSees, folder, is, tool } = yield* started()
          yield* is(folderId, "away")
          assert.deepInclude(yield* folder(folderId), { ...away, lastPass: null })
          assert.deepInclude(yield* agentSees(folderId), away)
          assert.lengthOf((yield* pathsIn(folderId)).filter((path) => path.endsWith(" gone")), 0)
          if (isEmpty) return
          // What an agent is told has no path either.
          const answer = yield* tool("look_in_folder", { folderId })
          assert.isTrue(answer.result.isError)
          assert.include(JSON.stringify(answer), "It isn't at its place. The person can connect its disk")
          assert.notInclude(JSON.stringify(answer), parent)
        }))
      }
      const { folder, is, press } = yield* started()
      yield* is(folderId, "away")
      rmSync(notes, { recursive: true })
      renameSync(moved, notes)
      yield* press(notes)
      yield* is(folderId, "watching")
      assert.deepStrictEqual([(yield* folder(folderId)).lastPass.files, yield* pathsIn(folderId)], [3, ["0.md", "1.md", "2.md"]])
    }))

  withServer("waits while its disk doesn't answer, and the answer comes at once and starts no program", ({ parent }) =>
    Effect.gen(function*() {
      const notes = `${parent}/Notes`
      const folderId = yield* takenIn(notes, 3)
      const other = yield* make(`${parent}/Archive`, 1)
      silent.add(notes)
      const { agentSees, folder, is, page, watches } = yield* started(short)
      const second = yield* watches.add(other)
      yield* is(second.folderId, "watching")
      yield* is(folderId, "waiting")
      const before = asked
      const at = yield* Clock.currentTimeMillis
      const state = yield* folder(folderId)
      yield* page
      const seen = yield* agentSees(folderId)
      assert.isBelow((yield* Clock.currentTimeMillis) - at, 250)
      assert.isAtMost(asked - before, 4)
      assert.deepStrictEqual([state.code, state.reason, state.slow, state.lastPass], ["not_opened", notOpened, null, null])
      assert.deepStrictEqual([seen.state, seen.reason], ["waiting", notOpened])
      silent.clear()
      yield* is(folderId, "watching")
      silent.add(notes)
      yield* is(folderId, "waiting")
      const again = yield* folder(folderId)
      assert.deepStrictEqual([again.code, again.reason, again.lastPass.files], ["no_answer", stopped, 3])
      silent.clear()
      yield* is(folderId, "watching")
    }))

  withServer("is being read while one file takes long, and ten presses then bring one more reading and cut none", ({ parent }) =>
    Effect.gen(function*() {
      const notes = yield* make(`${parent}/Notes`, 1)
      const blobs = yield* BlobStore
      const { put } = blobs
      let isHeld = true
      const reads: Array<string> = []
      vi.spyOn(blobs, "put").mockImplementation((source, look, op) => Effect.gen(function*() {
        reads.push("begins")
        while (isHeld) yield* Effect.sleep(Duration.millis(10))
        const done = yield* put(source, look, op)
        reads.push("ends")
        return done
      }))
      const { folder, is, press, watches } = yield* started()
      const { folderId } = yield* watches.add(notes)
      yield* eventually(Effect.map(folder(folderId), (one) => one.slow !== null))
      const state = yield* folder(folderId)
      assert.deepStrictEqual([state.state, state.code, state.slow, state.looking], ["reading", null, slowRead, true])
      // Every pass asks once which folder it is over.
      const later = vi.spyOn(yield* WatchedFolders, "folderAt")
      for (let times = 0; times < 10; times++) assert.strictEqual((yield* press(notes)).status, 200)
      isHeld = false
      // Until the reading that the presses asked for is over, one is under way or owed.
      yield* eventually(Effect.map(folder(folderId), (one) => {
        if (!one.looking) assert.strictEqual(later.mock.calls.length, 1)
        return !one.looking
      }))
      yield* is(folderId, "watching")
      yield* Effect.sleep(Duration.millis(500))
      assert.strictEqual(later.mock.calls.length, 1)
      assert.deepStrictEqual(reads.slice(0, 2), ["begins", "ends"])
      assert.deepStrictEqual(yield* pathsIn(folderId), ["0.md"])
    }))

  withServer("is told as slow by the app's own storage when that is what doesn't answer", ({ parent }) =>
    Effect.gen(function*() {
      const notes = yield* make(`${parent}/Notes`, 1)
      let isHeld = true
      publishes = async () => { while (isHeld) await new Promise((resolve) => setTimeout(resolve, 10)) }
      const { agentSees, folder, is, watches } = yield* started()
      const { folderId } = yield* watches.add(notes)
      yield* eventually(Effect.map(folder(folderId), (one) => one.slow !== null))
      const slow = "Saving to the app's own storage takes long. Check that its disk answers."
      assert.deepStrictEqual([(yield* folder(folderId)).slow, (yield* agentSees(folderId)).slow], [slow, slow])
      isHeld = false
      yield* is(folderId, "watching")
    }))

  // The real path of the folder is another one then than when its watch began.
  for (const how of ["is renamed by upper and lower case only", "is moved, with a link left at its place"]) {
    withServer(`is looked at again by a press, and by an agent, when it ${how}`, ({ parent }) =>
      Effect.gen(function*() {
        const notes = yield* make(`${parent}/Notes`, 2)
        const { folder, is, press, tool, watches } = yield* started()
        const { folderId } = yield* watches.add(notes)
        yield* is(folderId, "watching")
        if (how.includes("link")) {
          renameSync(notes, `${parent}/elsewhere`)
          symlinkSync(`${parent}/elsewhere`, notes)
        } else {
          // Another name where the disk tells the cases apart.
          if (!existsSync(notes.toUpperCase())) return
          renameSync(notes, `${parent}/notes`)
        }
        for (const [at, ask] of [press(notes), tool("look_in_folder", { folderId })].entries()) {
          writeFileSync(`${notes}/new ${at}.md`, "a new file")
          yield* settled
          const answer: any = yield* ask
          if (at === 0) assert.strictEqual(answer.status, 200, JSON.stringify(answer.json))
          else assert.isFalse(answer.result.isError, JSON.stringify(answer))
          yield* eventually(Effect.map(folder(folderId), (one) => one.lastPass.files === 3 + at))
          yield* has(folderId, 3 + at)
        }
        assert.lengthOf(yield* LakeStore.use((store) => Effect.sync(() => store.run(Queries.folders))), 1)
      }))
  }

  withServer("is stopped when it overlaps the app's storage at the start, when nobody asked for it, and when the list is damaged", ({ blobs, list, parent }) =>
    Effect.gen(function*() {
      const notes = `${parent}/Notes`
      const folderId = yield* takenIn(notes, 2)
      const kept = readFileSync(list, "utf8")
      const state = (expected: object) => Effect.scoped(Effect.gen(function*() {
        const { agentSees, folder, tool } = yield* started()
        assert.deepInclude(yield* folder(folderId), { state: "stopped", lastPass: null, ...expected })
        const { path: _, ...told } = expected as { path?: unknown }
        assert.deepInclude(yield* agentSees(folderId), { state: "stopped", ...told })
        return yield* tool("look_in_folder", { folderId })
      }))

      renameSync(notes, `${notes}-kept`)
      symlinkSync(blobs, notes)
      const overlaps = "It overlaps the app's own storage, its copies or another library. Choose a separate folder."
      const refused = yield* state({ code: "overlaps", reason: overlaps })
      assert.include(JSON.stringify(refused), overlaps)
      rmSync(notes)
      renameSync(`${notes}-kept`, notes)

      writeFileSync(list, JSON.stringify({ folders: JSON.parse(kept).folders.map(({ asked: _, ...entry }: any) => entry) }))
      const nobody = yield* state({ path: notes, code: "not_asked", reason: "It is in the list, but nobody asked the app to read it." })
      assert.isTrue(nobody.result.isError)
      assert.include(JSON.stringify(nobody), "Only the person connects a folder")

      const listed = { path: null, code: "list_unusable", reason: "The list of folders can't be used. The server's log has the reason." }
      writeFileSync(list, "{ damaged")
      const unusable = yield* state(listed)
      assert.notInclude(JSON.stringify(unusable), parent)
      rmSync(list)
      yield* state(listed)

      // The list is repaired while the server runs: it still reads nothing, and a press starts it.
      writeFileSync(list, "{ damaged")
      const { folder, is, press } = yield* started()
      writeFileSync(list, kept)
      assert.deepInclude(yield* folder(folderId), { state: "stopped", path: notes, code: "not_started" })
      yield* press(notes)
      yield* is(folderId, "watching")
      assert.deepStrictEqual(yield* pathsIn(folderId), ["0.md", "1.md"])
    }))

  withServer("is stopped once its watch ended, and is read again by a press", ({ parent }) =>
    Effect.gen(function*() {
      const notes = yield* make(`${parent}/Notes`, 2)
      const { folder, is, press, watches } = yield* started()
      const watch = vi.spyOn(FolderWatch, "watch").mockReturnValueOnce(Effect.die(new Error(`a defect with ${parent} in it`)))
      const { folderId } = yield* watches.add(notes)
      yield* is(folderId, "stopped")
      watch.mockRestore()
      assert.deepInclude(yield* folder(folderId), { code: "ended", reason: "The watch of this folder ended. The server's log has the reason." })
      yield* press(notes)
      yield* is(folderId, "watching")
      assert.deepStrictEqual(yield* pathsIn(folderId), ["0.md", "1.md"])
    }))

  withServer("is told to nobody with a path of this computer, whatever the error says", ({ parent }) =>
    Effect.gen(function*() {
      const notes = yield* make(`${parent}/Notes`, 1)
      const planted = "/Users/person/secret"
      const folders = yield* WatchedFolders
      const blobs = yield* BlobStore
      const { agentSees, folder, press, watches } = yield* started()
      const { folderId } = yield* watches.add(notes)
      yield* has(folderId, 1)
      const errors: ReadonlyArray<readonly [Effect.Effect<never, Unreadable>, string]> = [
        [Effect.fail(new Unreadable({ code: "EACCES", reason: planted })), "folder_denied"],
        [Effect.fail(new Unreadable({ code: "EIO", reason: planted })), "folder_unreadable"],
        [Effect.fail(new Unreadable({ code: null, reason: planted, store: "list" })), "list_unusable"],
        [Effect.fail(new Unreadable({ code: "EIO", reason: planted, store: "files" })), "storage_failed"],
        [Effect.die(new Error(planted)), "app_error"]
      ]
      for (const [error, code] of errors) {
        const at = vi.spyOn(folders, "folderAt").mockReturnValue(error)
        yield* press(notes)
        yield* eventually(Effect.map(folder(folderId), (one) => one.code === code))
        const told = JSON.stringify([yield* folder(folderId), yield* agentSees(folderId)])
        assert.notInclude(told, planted)
        assert.notInclude(JSON.stringify(yield* agentSees(folderId)), parent)
        at.mockRestore()
      }
      // The same of one file.
      writeFileSync(`${notes}/1.md`, "another")
      yield* Effect.sleep(Duration.millis(150))
      const put = vi.spyOn(blobs, "put").mockImplementation((_source, _look, op) => {
        if (op !== undefined) op.stage = "source"
        return Effect.fail(new Unreadable({ code: "EIO", reason: planted }))
      })
      yield* press(notes)
      yield* eventually(Effect.map(folder(folderId), (one) => one.state === "partly"))
      assert.deepInclude((yield* folder(folderId)).notRead, { path: "1.md", kind: "file", reason: "Reading it failed (EIO)." })
      assert.notInclude(JSON.stringify(yield* agentSees(folderId)), planted)
      put.mockRestore()
    }))
})
