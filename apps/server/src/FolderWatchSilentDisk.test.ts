// A watched folder on a disk that stopped answering: calls of Node's file system on it wait, as they do on a network disk
// that went away (FolderWatchAccess.ts).
import { NodeCrypto, NodeServices } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { LakeStore } from "@knowledge-os/lake/LakeStore"
import * as Queries from "@knowledge-os/lake/queries"
import { inMemory } from "@knowledge-os/lake/testing"
import { Clock, Context, Duration, Effect, Fiber, FileSystem, Layer, Logger } from "effect"
import { vi } from "vitest"
import { BlobStore } from "./BlobStore.ts"
import { pass, passOver } from "./FolderWatch.ts"
import { type Depth, findDisk, FolderAccess, HeldUp, notOpened, onDisk, othersFirst, slowRead, slowWalk, stopped } from "./FolderWatchAccess.ts"
import { FolderWatches } from "./FolderWatches.ts"
import { eventually } from "./testing.ts"
import { Unreadable } from "./Unreadable.ts"
import { WatchedFiles } from "./WatchedFiles.ts"
import { WatchedFolders } from "./WatchedFolders.ts"

// While `folder` is set, the named calls on a path in it wait, and are written down in `waited`. A folder in `apart` is on the
// disk of that number, and any other on the disk it is on.
const disk = vi.hoisted(() => ({
  folder: undefined as string | undefined,
  calls: [] as Array<string>,
  waited: [] as Array<string>,
  apart: new Map<string, number>(),
  holds: (folder: string | undefined, path: unknown) => folder !== undefined && `${String(path)}/`.startsWith(`${folder}/`)
}))
vi.mock("node:fs/promises", async (original) => {
  const real = await original<Record<string, (...args: Array<unknown>) => unknown>>()
  const calls = Object.fromEntries(["realpath", "stat", "lstat", "access", "readdir", "opendir"].map((name) => [
    name,
    async (path: unknown, ...rest: Array<unknown>) => {
      const waits = () => disk.calls.includes(name) && disk.holds(disk.folder, path)
      if (waits()) disk.waited.push(name)
      while (waits()) await new Promise((resolve) => setTimeout(resolve, 10))
      const found = await real[name]?.(path, ...rest)
      const apart = [...disk.apart].find(([folder]) => disk.holds(folder, path))
      if (apart !== undefined && name.endsWith("stat")) {
        const stats = found as { dev: number | bigint }
        stats.dev = typeof stats.dev === "bigint" ? BigInt(apart[1]) : apart[1]
      }
      return found
    }
  ]))
  return { ...real, ...calls, default: { ...real, ...calls } }
})

const services = Layer.mergeAll(NodeServices.layer, NodeCrypto.layer)
const watching = Layer.build(FolderWatches.layer({
  watch: { quiet: Duration.millis(50), settle: Duration.millis(100), retry: Duration.millis(200), recheck: Duration.millis(200) }
})).pipe(Effect.map((context) => Context.get(context, FolderWatches)))

const pathsIn = (folderId: string) =>
  LakeStore.use((store) =>
    Effect.sync(() => store.run(Queries.filesIn, folderId).filter((file) => !file.gone).map((file) => file.path).sort().join())
  )

// What the log says.
const logged: Array<string> = []

// The reading of a file in a folder of `held` waits. `waiting` has the files that wait now, and `most` how many there were at a
// time. `next` lets one of them go on.
const reads = { held: new Set<string>(), waiting: [] as Array<string>, most: 0, next: 0 }
const holding = Effect.gen(function*() {
  const blobs = yield* BlobStore
  const put = blobs.put
  const isHeld = (path: string) => [...reads.held].some((folder) => disk.holds(folder, path))
  vi.spyOn(blobs, "put").mockImplementation((path, look, op) =>
    Effect.gen(function*() {
      if (isHeld(path)) {
        reads.most = Math.max(reads.most, reads.waiting.push(path))
        while (isHeld(path) && reads.next === 0) yield* Effect.sleep(Duration.millis(5))
        if (isHeld(path)) reads.next -= 1
        reads.waiting.splice(reads.waiting.indexOf(path), 1)
      }
      return yield* put(path, look, op)
    }))
})

// Until every file written before is old enough for a pass to read it.
const settled = Effect.sleep(Duration.millis(150))

const make = Effect.fnUntraced(function*(folder: string, files: number) {
  const fs = yield* FileSystem.FileSystem
  yield* fs.makeDirectory(folder, { recursive: true })
  for (let file = 0; file < files; file++) yield* fs.writeFileString(`${folder}/${file}.md`, `${folder} ${file}`)
  yield* settled
  return folder
})

// A test with a folder of one file and an empty one, on a server that has watched no folder yet. `ask` stands for the child
// that finds out whether a folder opens.
const withFolders = <E>(
  name: string,
  ask: (path: string, depth?: Depth) => Effect.Effect<void>,
  body: (library: string, inbox: string) => Effect.Effect<
    void, E, Effect.Services<typeof watching> | BlobStore | FileSystem.FileSystem | LakeStore
  >
) =>
  it.live(name, () =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const parent = yield* fs.realPath(yield* fs.makeTempDirectoryScoped())
      const data = yield* fs.makeTempDirectoryScoped()
      yield* fs.makeDirectory(`${parent}/Library`)
      yield* fs.makeDirectory(`${parent}/Inbox`)
      yield* fs.writeFileString(`${parent}/Library/a.md`, "a")
      const server = Layer.mergeAll(
        BlobStore.layer(yield* fs.makeTempDirectoryScoped()),
        WatchedFolders.layer(`${data}/watched-folders.json`),
        WatchedFiles.layer(`${data}/watched-files.sqlite`)
      ).pipe(Layer.provideMerge(services))
      logged.length = 0
      disk.apart.clear()
      Object.assign(reads, { waiting: [], most: 0, next: 0 })
      const answers = Effect.sync(() => {
        disk.folder = undefined
        reads.held.clear()
      })
      yield* inMemory(Effect.scoped(Effect.ensuring(body(`${parent}/Library`, `${parent}/Inbox`), answers)).pipe(
        Effect.provideService(FolderAccess, { ask, patience: Duration.millis(300) }),
        Effect.provide(Layer.merge(server, Logger.layer([Logger.make((options) => { logged.push(String(options.message)) })])))
      ))
    }).pipe(Effect.scoped, Effect.provide(services)), 60_000)

describe("A watched folder on a disk that stopped answering", () => {
  // Starting a native watch opens the folder on the thread that serves everything.
  withFolders("has no native watch until the server itself has opened it on another thread", () => Effect.void, (library) =>
    Effect.gen(function*() {
      const native = yield* FileSystem.FileSystem
      const started: Array<string> = []
      const watches = yield* watching.pipe(Effect.provideService(FileSystem.FileSystem, FileSystem.FileSystem.of({
        ...native,
        watch: (path, options) => {
          started.push(path)
          return native.watch(path, options)
        }
      })))
      disk.calls = ["opendir"]
      disk.folder = library
      const { folderId } = yield* watches.add(library)
      yield* eventually(Effect.map(watches.list, (all) => all[0]?.problem === notOpened))
      assert.deepStrictEqual(started, [])
      disk.folder = undefined
      yield* eventually(Effect.map(pathsIn(folderId), (paths) => paths === "a.md"))
      assert.deepStrictEqual(started, [library])
    }))

  withFolders(
    "holds up neither the start of the server nor another folder, and is asked nothing by the server itself",
    Effect.fnUntraced(function*(path) {
      while (disk.holds(disk.folder, path)) yield* Effect.sleep(Duration.millis(10))
    }),
    (library, inbox) =>
      Effect.gen(function*() {
        const fs = yield* FileSystem.FileSystem
        const [id, other] = yield* Effect.scoped(Effect.gen(function*() {
          const watches = yield* watching
          const added = yield* watches.add(library)
          const second = yield* watches.add(inbox)
          yield* eventually(Effect.map(pathsIn(added.folderId), (paths) => paths === "a.md"))
          return [added.folderId, second.folderId] as const
        }))
        disk.calls = ["realpath", "stat", "lstat", "access", "readdir", "opendir"]
        disk.folder = library
        disk.waited.length = 0
        const watches = yield* watching
        yield* fs.writeFileString(`${inbox}/c.md`, "c")
        yield* eventually(Effect.map(pathsIn(other), (paths) => paths === "c.md"))
        const third = `${inbox}-2`
        yield* fs.makeDirectory(third)
        yield* watches.add(third)
        assert.strictEqual((yield* watches.list).find((state) => state.folderId === id)?.problem, notOpened)
        assert.deepStrictEqual(disk.waited, [])
        assert.strictEqual(yield* pathsIn(id), "a.md")

        disk.folder = undefined
        yield* fs.writeFileString(`${library}/b.md`, "b")
        yield* eventually(Effect.map(pathsIn(id), (paths) => paths === "a.md,b.md"))
      })
  )

  const silent = Effect.fnUntraced(function*(path: string) {
    while (disk.holds(disk.folder, path)) yield* Effect.sleep(Duration.millis(10))
  })
  const everyCall = ["realpath", "stat", "lstat", "access", "readdir", "opendir"]

  // Which folder holds the other is told by the disk, or by the paths while the disk says nothing.
  withFolders("still keeps a folder above it from being watched too, and no other folder", silent, (library, inbox) =>
    Effect.gen(function*() {
      const watches = yield* watching
      const inner = yield* make(`${library}/Shares/disk`, 1)
      const { folderId } = yield* watches.add(inner)
      yield* eventually(Effect.map(pathsIn(folderId), (paths) => paths === "0.md"))
      disk.calls = everyCall
      disk.folder = inner
      const refused = yield* Effect.flip(watches.add(library))
      assert.strictEqual(refused.reason, "nested_watch")
      assert.include(refused.message, `The server already watches ${inner}. A folder and a folder inside it can't both be watched`)
      yield* watches.add(inbox)
      yield* watches.add(yield* make(`${library}/Shares/disk-2`, 1))
      assert.strictEqual(disk.folder, inner)
    }))
})

describe("Several watched folders", () => {
  withFolders("on one disk go on when the files of one of them can't be read", () => Effect.void, (library, inbox) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      yield* holding
      const watches = yield* watching
      const other = yield* watches.add(inbox)
      reads.held.add(library)
      yield* make(library, 6)
      const { folderId } = yield* watches.add(library)
      yield* eventually(Effect.sync(() => reads.waiting.length > 0))
      yield* fs.writeFileString(`${inbox}/c.md`, "c")
      yield* eventually(Effect.map(pathsIn(other.folderId), (paths) => paths === "c.md"))
      assert.strictEqual(yield* pathsIn(folderId), "")
      // The one that waits says why.
      yield* eventually(Effect.map(watches.list, (all) => all.find((each) => each.folderId === folderId)?.problem === slowRead))
      assert.isNull((yield* watches.list).find((each) => each.folderId === other.folderId)?.problem)
    }))

  withFolders("are taken in when the only one on their disk had files that can't be read before", () => Effect.void, (library, inbox) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      yield* holding
      const watches = yield* watching
      reads.held.add(library)
      yield* make(library, 6)
      yield* watches.add(library)
      yield* eventually(Effect.sync(() => reads.waiting.length > 0))
      yield* fs.writeFileString(`${inbox}/c.md`, "c")
      const { folderId } = yield* watches.add(inbox)
      yield* eventually(Effect.map(pathsIn(folderId), (paths) => paths === "c.md"))
      assert.strictEqual(reads.most, 1)
    }))

  // A call on a thread goes on when nobody waits for it any more, so each try after a failed pass could leave one more.
  withFolders("use one thread for a file that hangs, however often the blob store fails beside it", () => Effect.void, (library) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      let hanging = 0
      vi.spyOn(yield* BlobStore, "put").mockImplementation((path, _look, op) =>
        Effect.suspend(() => {
          if (path.endsWith("/a.md")) {
            hanging += 1
            return Effect.never
          }
          if (op !== undefined) op.stage = "copy"
          return Effect.fail(new Unreadable({ code: "ENOSPC", reason: "The disk is full." }))
        }))
      yield* fs.writeFileString(`${library}/b.md`, "b")
      yield* settled
      const watches = yield* watching
      yield* watches.add(library)
      yield* eventually(Effect.sync(() => hanging > 0))
      // Several times as long as the watch waits before it tries again.
      yield* Effect.sleep(Duration.millis(1500))
      assert.strictEqual(hanging, 1)
    }))

  // The time a pass waits for its turn is none that the file was away.
  withFolders("don't lose a file that was away for a moment as the turn came", () => Effect.void, (_library, inbox) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const note = `${inbox}/n.md`
      yield* fs.writeFileString(note, "one")
      yield* pass(inbox, Duration.zero)

      // The others have every turn. The pass begins to wait two minutes before they end.
      const clock = yield* Clock.Clock
      let before = Duration.toMillis(Duration.minutes(2))
      const earlier: Clock.Clock = {
        currentTimeMillisUnsafe: () => clock.currentTimeMillisUnsafe() - before,
        currentTimeMillis: Effect.map(clock.currentTimeMillis, (now) => now - before),
        currentTimeNanosUnsafe: () => clock.currentTimeNanosUnsafe() - BigInt(before) * 1_000_000n,
        currentTimeNanos: Effect.map(clock.currentTimeNanos, (now) => now - BigInt(before) * 1_000_000n),
        monotonicTimeNanosUnsafe: () => clock.monotonicTimeNanosUnsafe() - BigInt(before) * 1_000_000n,
        monotonicTimeNanos: Effect.map(clock.monotonicTimeNanos, (now) => now - BigInt(before) * 1_000_000n),
        sleep: (duration) => clock.sleep(duration)
      }
      let isRead = false
      const busy = Effect.gen(function*() {
        while (!isRead) yield* Effect.sleep(Duration.millis(5))
      })
      for (const other of ["1", "2"]) yield* Effect.forkScoped(onDisk(`${inbox}-${other}`)(busy))
      const asked = { settle: Duration.zero, quiet: Duration.minutes(1) }
      let isWaiting = false
      const first = yield* Effect.forkScoped(passOver(inbox, asked).pipe(
        Effect.provideService(Clock.Clock, earlier),
        Effect.provideService(HeldUp, (reason) =>
          Effect.andThen(Effect.sync(() => { isWaiting = reason === othersFirst }), Effect.never))
      ))
      yield* eventually(Effect.sync(() => isWaiting))
      yield* fs.remove(note)
      before = 0
      isRead = true
      const one = yield* Fiber.join(first)
      const two = yield* passOver(inbox, { ...asked, left: one.left })
      assert.deepStrictEqual([one.gone, two.gone], [0, 0])
      yield* fs.writeFileString(note, "two")
      const three = yield* passOver(inbox, { ...asked, left: two.left })
      assert.deepStrictEqual([three.recorded, three.newVersions], [0, 1])
    }))

  let asks: Array<string> = []
  withFolders("take turns while big ones are read", (path) => Effect.sync(() => { asks.push(path) }), (library, inbox) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      yield* holding
      const watches = yield* watching
      const small = yield* watches.add(inbox)
      const big = [yield* make(library, 200), yield* make(`${library}-2`, 200)]
      for (const folder of big) {
        reads.held.add(folder)
        yield* watches.add(folder)
      }
      yield* eventually(Effect.sync(() => big.every((folder) => reads.waiting.some((path) => path.startsWith(`${folder}/`)))))
      yield* fs.writeFileString(`${inbox}/c.md`, "c")
      // It begins to look, or waits for its turn in the middle of a pass, before any file of the big ones is read.
      asks = []
      yield* eventually(Effect.map(watches.list, (all) =>
        asks.includes(inbox) || all.find((each) => each.folderId === small.folderId)?.problem === othersFirst))
      // One file after another is read, and the small folder's before the last of them.
      for (let file = 0; file < 380 && (yield* pathsIn(small.folderId)) === ""; file++) {
        yield* eventually(Effect.sync(() => reads.waiting.length > 0 && reads.next === 0))
        reads.next = 1
        yield* Effect.sleep(Duration.millis(20))
      }
      assert.strictEqual(yield* pathsIn(small.folderId), "c.md")
    }))

  // A large file is read part by part.
  withFolders("are recorded beside two that read a large file all the time", () => Effect.void, (library, inbox) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const blobs = yield* BlobStore
      const put = blobs.put
      const large = new Set<string>()
      let isRead = false
      vi.spyOn(blobs, "put").mockImplementation((path, look, op) =>
        path.startsWith(inbox) ? put(path, look, op) : Effect.andThen(
          Effect.promise(async () => {
            large.add(path)
            while (!isRead) {
              await new Promise((resolve) => setTimeout(resolve, 5))
              await op?.between?.()
            }
          }),
          put(path, look, op)
        ))
      const watches = yield* watching
      const big = [yield* watches.add(yield* make(library, 0)), yield* watches.add(yield* make(`${library}-2`, 1))]
      yield* eventually(Effect.sync(() => large.size === 2))
      yield* fs.writeFileString(`${inbox}/c.md`, "c")
      const { folderId } = yield* watches.add(inbox)
      yield* eventually(Effect.map(pathsIn(folderId), (paths) => paths === "c.md"))
      isRead = true
      for (const { folderId } of big) yield* eventually(Effect.map(pathsIn(folderId), (paths) => paths !== ""))
    }))

  withFolders("leave no wait behind when one of them is stopped between two parts of a large file", () => Effect.void, (library, inbox) =>
    Effect.gen(function*() {
      const blobs = yield* BlobStore
      const put = blobs.put
      let part: "read" | "waits" | "over" | undefined
      let isRead = false
      vi.spyOn(blobs, "put").mockImplementation((path, look, op) => Effect.andThen(
        Effect.promise(async () => {
          part = "read"
          while (!isRead) await new Promise((resolve) => setTimeout(resolve, 5))
          part = "waits"
          await op?.between?.().catch(() => undefined).finally(() => { part = "over" })
        }),
        put(path, look, op)
      ))
      const watches = yield* watching
      const { folderId } = yield* watches.add(library)
      yield* eventually(Effect.sync(() => part === "read"))
      // Two others wait for the turns of the disk, and keep them.
      let holders = 0
      for (const other of ["1", "2"]) {
        const root = yield* make(`${inbox}-${other}`, 0)
        yield* findDisk(root)
        yield* Effect.forkScoped(onDisk(root)(Effect.andThen(Effect.sync(() => { holders += 1 }), Effect.never)))
      }
      isRead = true
      yield* eventually(Effect.sync(() => part === "waits" && holders === 2))
      yield* watches.stop(folderId)
      yield* eventually(Effect.sync(() => part === "over"))
    }))

  withFolders("on another disk go on when every folder of a disk waits for it", () => Effect.void, (library, inbox) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      yield* holding
      const watches = yield* watching
      const other = yield* watches.add(inbox)
      for (const folder of [library, `${library}-2`, `${library}-3`]) {
        disk.apart.set(folder, 1)
        reads.held.add(folder)
        yield* watches.add(yield* make(folder, 4))
      }
      yield* eventually(Effect.sync(() => reads.waiting.length === 2))
      yield* fs.writeFileString(`${inbox}/c.md`, "c")
      yield* eventually(Effect.map(pathsIn(other.folderId), (paths) => paths === "c.md"))
      assert.strictEqual(reads.most, 2)
      // The folder that has no turn because of the others says so.
      yield* eventually(Effect.map(watches.list, (all) => all.some((each) => each.problem === othersFirst)))
      assert.isNull((yield* watches.list).find((each) => each.folderId === other.folderId)?.problem)
    }))

  withFolders("go on when two other disks have stopped with a folder on each", () => Effect.void, (library, inbox) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      yield* holding
      const watches = yield* watching
      const other = yield* watches.add(inbox)
      yield* eventually(Effect.map(watches.list, (all) => all[0]?.lastPass !== null))
      for (const [number, folder] of [library, `${library}-2`].entries()) {
        disk.apart.set(folder, number + 1)
        reads.held.add(folder)
        yield* watches.add(yield* make(folder, 4))
      }
      yield* eventually(Effect.sync(() => reads.waiting.length >= 2))
      yield* fs.writeFileString(`${inbox}/c.md`, "c")
      yield* eventually(Effect.map(pathsIn(other.folderId), (paths) => paths === "c.md"))
      assert.strictEqual(reads.most, 2)
    }))

  withFolders("leave one of Node's threads to the rest of the server, and say it when they wait for each other", () => Effect.void, (library, inbox) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      yield* holding
      const watches = yield* watching
      const other = yield* watches.add(inbox)
      yield* eventually(Effect.map(watches.list, (all) => all[0]?.lastPass !== null))
      for (const [number, folder] of [library, `${library}-2`, `${library}-3`].entries()) {
        disk.apart.set(folder, number + 1)
        reads.held.add(folder)
        yield* watches.add(yield* make(folder, 4))
      }
      yield* eventually(Effect.sync(() => reads.waiting.length === 3))
      yield* fs.writeFileString(`${inbox}/c.md`, "c")
      const problem = Effect.map(watches.list, (all) => all.find((each) => each.folderId === other.folderId)?.problem)
      yield* eventually(Effect.map(problem, (now) => now === othersFirst))
      assert.strictEqual(reads.most, 3)
      assert.include(logged, `Folder watch is held up: ${othersFirst} It goes on by itself.`)
      reads.held.clear()
      yield* eventually(Effect.map(problem, (now) => now === null))
      yield* eventually(Effect.map(pathsIn(other.folderId), (paths) => paths === "c.md"))
    }))
})

describe("A watched folder that takes long to look through", () => {
  let isWalked = false
  const walk = Effect.fnUntraced(function*(_path: string, depth?: Depth) {
    while (depth === undefined && !isWalked) yield* Effect.sleep(Duration.millis(10))
  })
  withFolders("is not taken for one that doesn't open", walk, (library) =>
    Effect.gen(function*() {
      isWalked = false
      yield* holding
      reads.held.add(library)
      const watches = yield* watching
      const { folderId } = yield* watches.add(library)
      const state = Effect.map(watches.list, (all) => all[0])
      yield* eventually(Effect.map(state, (now) => now?.problem !== null))
      assert.strictEqual((yield* state)?.problem, slowWalk)
      // Said no longer than it is so, which is before the pass is over.
      isWalked = true
      yield* eventually(Effect.map(state, (now) => now?.problem !== slowWalk))
      assert.isNull((yield* state)?.lastPass)
      reads.held.clear()
      yield* eventually(Effect.map(pathsIn(folderId), (paths) => paths === "a.md"))
      assert.isEmpty(logged.filter((line) => line.includes(notOpened) || line.includes("made no pass")))
    }))

  // Every walk takes until it is said to take long.
  let isOpen = true
  let shown: Effect.Effect<string | null | undefined> = Effect.succeed(slowWalk)
  const outage = Effect.fnUntraced(function*(_path: string, depth?: Depth) {
    while (depth === undefined ? (yield* shown) !== slowWalk : !isOpen) yield* Effect.sleep(Duration.millis(10))
  })
  withFolders("says each time that it has stopped answering, and once that it takes long", outage, (library) =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const watches = yield* watching
      shown = Effect.map(Effect.orDie(watches.list), (all) => all[0]?.problem)
      const { folderId } = yield* watches.add(library)
      yield* eventually(Effect.map(pathsIn(folderId), (paths) => paths === "a.md"))
      const last = Effect.map(watches.list, (all) => all[0]?.lastPass)
      for (const name of ["b", "c"]) {
        // At least one pass more, which only the walk held up.
        for (const _ of [1, 2]) {
          const before = yield* last
          yield* eventually(Effect.map(last, (now) => now !== before))
        }
        isOpen = false
        yield* eventually(Effect.map(shown, (reason) => reason === stopped))
        yield* fs.writeFileString(`${library}/${name}.md`, name)
        isOpen = true
        yield* eventually(Effect.map(pathsIn(folderId), (paths) => paths.includes(`${name}.md`)))
      }
      const lines = (reason: string) => logged.filter((line) => line.includes(reason)).length
      assert.deepStrictEqual([stopped, slowWalk, notOpened].map(lines), [2, 1, 0])
    }).pipe(Effect.ensuring(Effect.sync(() => {
      isOpen = true
      shown = Effect.succeed(slowWalk)
    }))))
})
