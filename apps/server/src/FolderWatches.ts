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
import { Cause, Context, Crypto, DateTime, Effect, Exit, FiberMap, FileSystem, Layer, Path, Ref, Schema, Semaphore } from "effect"
import { randomUUID } from "node:crypto"
import { BlobStore } from "./BlobStore.ts"
import { admitRoot, CantWatch, recordAdmission } from "./FolderAdmission.ts"
import * as FolderWatch from "./FolderWatch.ts"
import { notOpened, opens } from "./FolderWatchAccess.ts"
import { checkStorage } from "./FolderWatchStorage.ts"
import { isInside } from "./Inside.ts"
import { pipelineTrace } from "./PipelineProcess.ts"
import type { Unreadable } from "./Unreadable.ts"
import { WatchedFiles } from "./WatchedFiles.ts"
import { WatchedFolders } from "./WatchedFolders.ts"
import { CurrentWorkspace } from "./Workspace.ts"

export { CantWatch } from "./FolderAdmission.ts"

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
  // What holds the watch up now, such as a disk that doesn't answer. Or else why it couldn't make
  // its latest pass, such as a disk that isn't plugged in or a store error, or, for a watch whose
  // fiber ended on its own, that it stopped. Null when the latest pass was made.
  problem: Schema.NullOr(Schema.String)
})
export interface FolderState extends Schema.Schema.Type<typeof FolderState> {}

interface Running {
  readonly folderId: string
  readonly lastPass: typeof LastPass.Type | null
  readonly problem: string | null
  readonly held: string | null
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
  readonly add: (directory: string, operationId?: string) => Effect.Effect<FolderState, CantWatch | Unreadable>
  // Stops watching the folder. Its object and its files stay in the Lake as they are.
  readonly stop: (folderId: string) => Effect.Effect<void, CantWatch | Unreadable>
}>()("knowledge-os/server/FolderWatches") {
  // The watches of the folders added in the app.
  static readonly layer = (options: Options = {}) =>
    Layer.effect(
      FolderWatches,
      Effect.gen(function*() {
        const folders = yield* WatchedFolders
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

        const start = Effect.fnUntraced(function*(
          root: string,
          folderId: string,
          resumed = false,
          problem: string | null = null,
          held: string | null = null
        ) {
          yield* Ref.update(running, (all) => new Map(all).set(root, { folderId, lastPass: null, problem, held, ended: false }))
          yield* FiberMap.run(
            watches,
            root,
            FolderWatch.watch(root, options.watch, {
              folderId, pending: problem !== null,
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
              held: (reason) => put(root, (was) => ({ ...was, held: reason })),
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
                      : { ...was, ended: true, held: null, problem: `The watch of this folder stopped (${errorClass}).` })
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

        // Whether the folder at `root` is the watched one at `other` or is inside it, or holds it. Each must be there. While
        // the disk of the watched one doesn't answer, its path says it: both are real paths.
        const overlap = Effect.fnUntraced(function*(root: string, other: string, answers: boolean) {
          if (!answers) {
            const within = (path: string, folder: string) => path === folder || path.startsWith(folder === "/" ? "/" : `${folder}/`)
            return within(root, other) || within(other, root)
          }
          return yield* Effect.zipWith(isInside(root, other), isInside(other, root), (inside, holds) => inside || holds).pipe(
            Effect.orElseSucceed(() => false)
          )
        })

        const list = Effect.gen(function*() {
          const entries = yield* folders.list
          const now = yield* Ref.get(running)
          const watched = [...now].map(([root, state]): FolderState => ({
            folderId: state.folderId,
            path: root,
            watched: true,
            lastPass: state.lastPass,
            problem: state.held ?? state.problem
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
            return state === undefined ? Effect.die(new Error("No watch runs on the requested folder")) : Effect.succeed(state)
          })

        const register = Effect.fnUntraced(function*(directory: string, run: string) {
          // Even an existing watch can now overlap storage. Check before
          // returning its ID, restarting it or touching the registry.
          const root = yield* admitRoot(directory)
          const now = yield* Ref.get(running)
          // A watch that ended on its own is started again; it catches up on what happened while nothing watched.
          const known = now.get(root)
          if (known?.ended === true) {
            yield* start(root, known.folderId, true)
            yield* Effect.logInfo(`Folder watch: asked in the web app to watch folder ${known.folderId}; its watch had ended and starts again.`)
            return { state: yield* stateOf(root), decision: "restarted" as const }
          }
          if (known !== undefined) return { state: yield* stateOf(root), decision: "already_running" as const }
          // The disks are asked all at once, so those that don't answer are waited for together, and once.
          const others = yield* Effect.forEach(
            now.keys(),
            (other) => Effect.map(opens(other, 0), (answers) => [other, answers] as const),
            { concurrency: "unbounded" }
          )
          for (const [other, answers] of others) {
            if (yield* overlap(root, other, answers)) {
              return yield* new CantWatch({
                reason: "nested_watch", step: "nesting",
                message: `The server already watches ${other}. A folder and a folder inside it can't both be watched: ` +
                  "every file in the inner one would be recorded twice."
              })
            }
          }
          const previous = yield* folders.list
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
          yield* Effect.logInfo(`Folder watch: asked in the web app to watch folder ${folderId}.`)
          const decision: "restarted" | "new" = previous.some((entry) => entry.folderId === folderId) ? "restarted" : "new"
          return { state: yield* stateOf(root), decision } as const
        })

        const add = Effect.fn("FolderWatches.add")(function*(directory: string, operationId?: string) {
          const run = operationId ?? randomUUID()
          // Before its turn, so that a folder that doesn't open holds up no other. One that the workspace doesn't take is
          // refused unopened.
          const isRefused = !!(yield* CurrentWorkspace).checkInput?.(directory)
          return yield* (isRefused ? Effect.succeed(true) : opens(directory, 1)).pipe(
            Effect.filterOrFail((isOpen) => isOpen, () =>
              new CantWatch({
                message: `The server can't watch ${directory} yet. ${notOpened} Then add the folder again.`,
                reason: "not_opened", step: "open"
              })),
            Effect.andThen(one.withPermit(register(directory, run))),
            Effect.onExit((exit) => recordAdmission(run, exit)),
            Effect.map(({ state }) => state)
          )
        }, Effect.provideContext(context))

        const stop = Effect.fn("FolderWatches.stop")(function*(folderId: string) {
          const state = (yield* list).find((each) => each.folderId === folderId)
          if (state === undefined) return yield* new CantWatch({ message: "The server has no such folder." })
          yield* folders.setAsked(folderId, false)
          if (state.watched) {
            yield* end(state.path)
            yield* Effect.logInfo(`Folder watch: asked in the web app to stop watching folder ${folderId}.`)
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
        // A disk that doesn't answer must not keep the server from starting. The watch of a folder on it waits for it.
        const there = yield* Effect.forEach(asked, (entry) => opens(entry.path, 0), { concurrency: "unbounded" })
        for (const [at, entry] of asked.entries()) {
          if (!there[at]) {
            yield* start(entry.path, entry.folderId, true, null, notOpened)
            continue
          }
          const check = yield* checkStorage(entry.path, entry.folderId, "resume")
          if (check.state !== "skipped") yield* start(entry.path, entry.folderId, true, check.problem)
        }

        return FolderWatches.of({ list, add, stop })
      })
    )
}
