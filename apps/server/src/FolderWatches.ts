// Which folders the server watches, and how each is doing (docs/model.md, "Folder watch"). Each
// watched folder has a watch of its own (FolderWatch.ts), and the watches run side by side: the
// files of two folders are different files, so their passes don't meet in the Lake.
//
// The server watches the folders a person asked for in the web app (FolderRoutes.ts). Its list
// of folders keeps that word (WatchedFolders.ts, `asked`), so it watches them again when it
// starts. Nothing else names a folder to watch: no setting does. A watch can be stopped here,
// but *for now* nothing in the web app asks for that.
//
// A folder is refused when the server can't list it, when it holds the server's own data, and
// when it is inside a folder the server watches or holds one: every file in the inner folder
// would be recorded twice, as two files.
//
// How a folder is doing is what its watch last reported: its last pass, with what that pass
// couldn't read, or why no pass could be made. The server keeps it in memory. *For now* it goes
// no further: the web app doesn't show it and the Lake doesn't record it, and what a pass
// couldn't read is in the server's log (FolderWatch.ts).
import { Caller, owner } from "@knowledge-os/lake/Caller"
import type { LakeStore } from "@knowledge-os/lake/LakeStore"
import type { Lake } from "@knowledge-os/lake/operations"
import { Cause, Context, Crypto, DateTime, Effect, Exit, FiberMap, FileSystem, Layer, Option, Path, Ref, Schema, Semaphore } from "effect"
import * as fs from "node:fs/promises"
import { BlobStore } from "./BlobStore.ts"
import * as FolderWatch from "./FolderWatch.ts"
import { isInside } from "./Inside.ts"
import { pipelineTrace } from "./PipelineProcess.ts"
import { attempt, type Unreadable } from "./Unreadable.ts"
import { WatchedFiles } from "./WatchedFiles.ts"
import { WatchedFolders } from "./WatchedFolders.ts"

// Why the server doesn't do what was asked about a folder, in words for the person who asked.
export class CantWatch extends Schema.TaggedError<CantWatch>()("CantWatch", {
  message: Schema.String
}) {}

// What a folder's last pass found.
export const LastPass = Schema.Struct({
  // When, in UTC.
  at: Schema.String,
  // The files in the folder that it read.
  files: Schema.Int,
  // What it couldn't read or record, each with the reason. The Lake's files at these paths were
  // left as they were.
  notRead: Schema.Array(Schema.Struct({ path: Schema.String, reason: Schema.String })),
  // The files written too recently to record yet. A later pass records them.
  notSettled: Schema.Int
})

// A folder as this server has it now.
export const FolderState = Schema.Struct({
  // The folder's object in the Lake.
  folderId: Schema.String,
  // Where it is on the server's disk, or was when the server last watched it.
  path: Schema.String,
  watched: Schema.Boolean,
  // Null until the first pass, and for a folder that isn't watched.
  lastPass: Schema.NullOr(LastPass),
  // Why the watch couldn't make its latest pass, such as a disk that isn't plugged in or a store
  // error, or, for a watch whose fiber ended on its own, that it stopped. Null when the latest
  // pass was made.
  problem: Schema.NullOr(Schema.String)
})
export interface FolderState extends Schema.Schema.Type<typeof FolderState> {}

interface Running {
  readonly folderId: string
  readonly lastPass: typeof LastPass.Type | null
  readonly problem: string | null
  // The watch's fiber ended on its own: the folder is still asked for, and adding it starts a new watch.
  readonly ended: boolean
}

export interface Options {
  // The waits of each watch, which the tests shorten.
  readonly watch?: FolderWatch.Options | undefined
}

export class FolderWatches extends Context.Service<FolderWatches, {
  // Every folder the server watches or has watched, the watched ones first.
  readonly list: Effect.Effect<ReadonlyArray<FolderState>, Unreadable>
  // Starts watching the folder at `directory`, a path on the server's disk, and keeps watching
  // it after a restart. A folder the server hasn't watched before is recorded in the Lake at
  // once. Asking for a folder that is watched already changes nothing.
  readonly add: (directory: string) => Effect.Effect<FolderState, CantWatch | Unreadable>
  // Stops watching the folder. Its object and its files stay in the Lake as they are.
  readonly stop: (folderId: string) => Effect.Effect<void, CantWatch | Unreadable>
}>()("knowledge-os/server/FolderWatches") {
  // The watches of the folders added in the app.
  static readonly layer = (options: Options = {}) =>
    Layer.effect(
      FolderWatches,
      Effect.gen(function*() {
        const folders = yield* WatchedFolders
        const crypto = yield* Crypto.Crypto
        const path = yield* Path.Path
        const context = yield* Effect.context<
          BlobStore | WatchedFolders | WatchedFiles | Lake | LakeStore | Crypto.Crypto | FileSystem.FileSystem | Path.Path
        >()
        // The watches that run, and what each last reported, both by the folder's real path.
        const watches = yield* FiberMap.make<string>()
        const running = yield* Ref.make<ReadonlyMap<string, Running>>(new Map())
        // One change to which folders are watched at a time.
        const one = yield* Semaphore.make(1)

        const put = (root: string, change: (was: Running) => Running) =>
          Ref.update(running, (all) => {
            const was = all.get(root)
            return was === undefined ? all : new Map(all).set(root, change(was))
          })

        const start = Effect.fnUntraced(function*(root: string, folderId: string, resumed = false) {
          yield* Ref.update(running, (all) => new Map(all).set(root, { folderId, lastPass: null, problem: null, ended: false }))
          yield* FiberMap.run(
            watches,
            root,
            FolderWatch.watch(root, options.watch, {
              passed: (result, at) =>
                put(root, (was) => ({
                  ...was,
                  lastPass: {
                    at: DateTime.formatIso(DateTime.makeUnsafe(at)),
                    files: result.inFolder,
                    notRead: result.notRead,
                    notSettled: result.notSettled.length
                  },
                  problem: null
                })),
              failed: (reason) => put(root, (was) => ({ ...was, problem: reason })),
              recovered: Effect.flatMap(FolderWatch.PipelineReoffer, (reoffer) => reoffer(folderId))
            }, resumed).pipe(
              Effect.provideContext(context),
              // A watch that ends for any reason but interruption says so, from inside its own fiber so the line names
              // its workspace, and the folder's state records it. A watch only ends this way by a defect outside its loop.
              Effect.onExit((exit) => {
                if (Exit.isFailure(exit) && Cause.hasInterruptsOnly(exit.cause)) return Effect.void
                const errorClass = Exit.isFailure(exit) ? FolderWatch.classOfCause(exit.cause) : "-"
                return Effect.sync(() =>
                  pipelineTrace("FolderWatches", "FOLDER_WATCH_ENDED", {
                    folder_id: folderId,
                    outcome: Exit.isFailure(exit) ? "defect" : "success",
                    error_class: errorClass
                  }, 10)
                ).pipe(
                  Effect.andThen(
                    put(root, (was) => was.folderId !== folderId || was.ended
                      ? was
                      : { ...was, ended: true, problem: `The watch of this folder stopped (${errorClass}).` })
                  )
                )
              })
            )
          )
        })

        const end = Effect.fnUntraced(function*(root: string) {
          yield* FiberMap.remove(watches, root)
          yield* Ref.update(running, (all) => {
            const next = new Map(all)
            next.delete(root)
            return next
          })
        })

        // Whether one of the two folders is the other or is inside it. Each must be there.
        const overlap = (a: string, b: string) =>
          Effect.zipWith(isInside(a, b), isInside(b, a), (inside, holds) => inside || holds).pipe(
            Effect.orElseSucceed(() => false)
          )

        const list = Effect.gen(function*() {
          const entries = yield* folders.list
          const now = yield* Ref.get(running)
          const watched = [...now].map(([root, state]): FolderState => ({
            folderId: state.folderId,
            path: root,
            watched: true,
            lastPass: state.lastPass,
            problem: state.problem
          }))
          const rest = entries
            .filter((entry) => !watched.some((state) => state.folderId === entry.folderId))
            .map((entry): FolderState => ({
              folderId: entry.folderId,
              path: entry.path,
              watched: false,
              lastPass: null,
              problem: null
            }))
          return [...watched, ...rest]
        })

        const stateOf = (root: string) =>
          Effect.flatMap(list, (all) => {
            const state = all.find((each) => each.watched && each.path === root)
            return state === undefined ? Effect.die(new Error(`No watch runs on ${root}`)) : Effect.succeed(state)
          })

        const add = Effect.fn("FolderWatches.add")(function*(directory: string) {
          if (!path.isAbsolute(directory)) {
            return yield* new CantWatch({ message: "Give the folder's whole path on the server's disk, from its root." })
          }
          const cant = (error: Unreadable) => new CantWatch({ message: `The server can't watch ${directory}. ${error.reason}` })
          const root = yield* attempt(() => fs.realpath(directory)).pipe(Effect.mapError(cant))
          // Listing it once says that it is a folder, and one the server may read.
          yield* attempt(() => fs.readdir(root)).pipe(Effect.mapError(cant))
          yield* FolderWatch.refuseDataInside(root).pipe(
            Effect.mapError((error) => new CantWatch({ message: error.message }))
          )
          const now = yield* Ref.get(running)
          // A watch that ended on its own is started again; it catches up on what happened while nothing watched.
          const known = now.get(root)
          if (known?.ended === true) {
            yield* start(root, known.folderId, true)
            yield* Effect.logInfo(`Folder watch: asked in the web app to watch ${root}; its watch had ended and starts again.`)
            return yield* stateOf(root)
          }
          if (known !== undefined) return yield* stateOf(root)
          for (const other of now.keys()) {
            if (yield* overlap(root, other)) {
              return yield* new CantWatch({
                message: `The server already watches ${other}. A folder and a folder inside it can't both be watched: ` +
                  "every file in the inner one would be recorded twice."
              })
            }
          }
          const run = yield* crypto.randomUUIDv7().pipe(Effect.orDie)
          const folderId = yield* folders.folderAt(root).pipe(
            Effect.provideService(Caller, { channel: "folder", client: null, person: owner, run })
          )
          yield* folders.setAsked(folderId, true)
          // The folder moved since the server watched it: the watch on where it was would only
          // report that it isn't there.
          for (const [other, state] of now) {
            if (state.folderId === folderId) yield* end(other)
          }
          yield* start(root, folderId)
          yield* Effect.logInfo(`Folder watch: asked in the web app to watch ${root}.`)
          return yield* stateOf(root)
        }, Effect.provideContext(context), one.withPermit)

        const stop = Effect.fn("FolderWatches.stop")(function*(folderId: string) {
          const state = (yield* list).find((each) => each.folderId === folderId)
          if (state === undefined) return yield* new CantWatch({ message: "The server has no such folder." })
          yield* folders.setAsked(folderId, false)
          if (state.watched) {
            yield* end(state.path)
            yield* Effect.logInfo(`Folder watch: asked in the web app to stop watching ${state.path}.`)
          }
        }, one.withPermit)

        // The folders asked for before this start. A list that can't be read starts no watch,
        // and the log says so.
        const asked = yield* folders.list.pipe(
          Effect.map((entries) => entries.filter((entry) => entry.asked === true)),
          Effect.catch((error) =>
            Effect.as(Effect.logWarning(`Folder watch: ${error.reason} No folder is watched.`), [])
          )
        )
        for (const entry of asked) {
          // The server's data was moved into the folder since it was added: watching it would
          // take in the server's own files.
          const refusal = yield* FolderWatch.refuseDataInside(entry.path).pipe(
            Effect.as(Option.none<string>()),
            Effect.catch((error) => Effect.succeedSome(error.message))
          )
          if (Option.isSome(refusal)) {
            yield* Effect.logWarning(`Folder watch: ${entry.path} isn't watched now. ${refusal.value}`)
            continue
          }
          yield* start(entry.path, entry.folderId, true)
        }

        return FolderWatches.of({ list, add, stop })
      })
    )
}
