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
// A folder at a new place on the same disk is known by its directory (WatchedFolders.ts). A copy of
// it, or one on another disk, is not, and would bring every file in once more. So when a folder
// comes that the list doesn't know, while one of the list isn't at its place, the server records
// nothing and asks which one it is, with how many of the known files are here. The answer is the ID
// of that folder, which then keeps its files, or null for a folder of its own (`sameAs`).
//
// How a folder is doing is what its watch last reported: its last pass, with what that pass
// couldn't read, or why no pass could be made. The server keeps it in memory, and the Lake
// doesn't record it. The web app (`GET /folders`) and MCP (McpFolders.ts) give it as one state a
// folder with a reason (`states`), which is known without asking any disk. A person who has put
// the reason right needn't wait for the next pass: asking for the folder again, or `look`, brings
// one now.
import { Caller, owner } from "@knowledge-os/lake/Caller"
import { LakeStore } from "@knowledge-os/lake/LakeStore"
import type { Lake } from "@knowledge-os/lake/operations"
import * as Queries from "@knowledge-os/lake/queries"
import {
  Cause,
  Context,
  Crypto,
  DateTime,
  Effect,
  Exit,
  FiberMap,
  FileSystem,
  Layer,
  Option,
  Path,
  Queue,
  Ref,
  Schema,
  Semaphore
} from "effect"
import { randomUUID } from "node:crypto"
import * as fs from "node:fs/promises"
import { BlobStore } from "./BlobStore.ts"
import { admitRoot, CantWatch, recordAdmission } from "./FolderAdmission.ts"
import { FirstFolder } from "./FirstFolder.ts"
import { type Fault, fault } from "./FolderFaults.ts"
import * as FolderListing from "./FolderListing.ts"
import * as FolderWatch from "./FolderWatch.ts"
import { FolderAccess, notOpened, onDisk, opens, stopped } from "./FolderWatchAccess.ts"
import { checkStorage } from "./FolderWatchStorage.ts"
import { isInside } from "./Inside.ts"
import { pipelineTrace } from "./PipelineProcess.ts"
import { pathKey } from "./Reconcile.ts"
import { attempt, type Unreadable } from "./Unreadable.ts"
import { WatchedFiles } from "./WatchedFiles.ts"
import { recognise, see, type Seen, type Watched, WatchedFolders } from "./WatchedFolders.ts"
import { CurrentWorkspace } from "./Workspace.ts"

export { CantWatch } from "./FolderAdmission.ts"

// What a folder's last pass found.
export const LastPass = Schema.Struct({
  // When, in UTC.
  at: Schema.String,
  // The files in the folder that the Lake has as they are there: neither what couldn't be recorded nor what a later pass takes in.
  files: Schema.Int,
  // What it couldn't read or record, each with the reason. The Lake's files at these paths were
  // left as they were.
  notRead: Schema.Array(Schema.Struct({
    path: Schema.String, kind: Schema.Literals(["file", "folder", "refused", "left_out"]), reason: Schema.String
  })),
  // The files written, or put there, too recently to record yet. A later pass records them.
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

// A folder as the web app and MCP show it. All words in it come from codes (FolderFaults.ts), so
// none names a path of this computer.
export const FolderReport = Schema.Struct({
  folderId: Schema.String,
  // Where it is on the server's disk; null when only the Lake knows of it.
  path: Schema.NullOr(Schema.String),
  // The first of these that fits. `stopped`: no watch reads it. `waiting`: it hasn't opened, or
  // doesn't answer any more. `away`: it isn't at its place. `failing`: no pass can be made.
  // `partly`: a pass was made, and couldn't read all of it. `reading`: no pass yet since the
  // server started, or the one that runs has got past what was wrong. `watching`: all of it was read.
  state: Schema.Literals(["stopped", "waiting", "away", "failing", "partly", "reading", "watching"]),
  // Why, for the first four.
  code: Schema.NullOr(Schema.String),
  reason: Schema.NullOr(Schema.String),
  // What makes the pass that runs now take long.
  slow: Schema.NullOr(Schema.String),
  // The file that was being copied when the app's own storage failed.
  file: Schema.NullOr(Schema.Struct({ path: Schema.String, size: Schema.Finite })),
  // Whether a pass runs, or one that a person asked for is owed.
  looking: Schema.Boolean,
  // When the last pass ended or couldn't be made, and the last one that was made, both since the server started.
  triedAt: Schema.NullOr(Schema.String),
  lastPass: Schema.NullOr(Schema.Struct({ at: Schema.String, files: LastPass.fields.files })),
  // The files that pass left to a later one, because they were written a moment before.
  waitingCount: Schema.Int,
  // What that pass couldn't read, and after it what is left out, such as a link: the first of them, and how many there are of each.
  notRead: LastPass.fields.notRead,
  notReadCount: Schema.Int,
  leftOutCount: Schema.Int
})
export interface FolderReport extends Schema.Schema.Type<typeof FolderReport> {}
const notReadShown = 20

interface Running {
  readonly folderId: string
  readonly lastPass: typeof LastPass.Type | null
  readonly problem: string | null
  readonly fault: Fault | null
  readonly triedAt: string | null
  readonly press: FolderWatch.Press
  readonly held: string | null
  readonly isLooking: boolean
  // The pass that runs has got past what was wrong before it.
  readonly isAgain: boolean
  // The watch's fiber ended on its own: the folder is still asked for, and adding it starts a new watch.
  readonly ended: boolean
}

// A folder that isn't at its place, and how many of the files the Lake has in it are at the place
// that was asked for, each at its own path.
export interface Away {
  readonly folderId: string
  readonly path: string
  readonly known: number
  readonly found: number
}

// The state of a folder that a watch reads, or read until it ended.
const reportOf = (path: string, { ended, fault: wrong, folderId, held, isAgain, isLooking, lastPass, press, triedAt }: Running): FolderReport => {
  const waits = held === notOpened ? "not_opened" : held === stopped ? "no_answer" : undefined
  const notRead = lastPass?.notRead ?? []
  const trouble = notRead.filter(({ kind }) => kind !== "left_out")
  const out = notRead.filter(({ kind }) => kind === "left_out")
  const state = ended ? "stopped"
    : waits !== undefined ? "waiting"
    : wrong !== null ? (wrong.code === "not_there" ? "away" : "failing")
    : isAgain || lastPass === null ? "reading"
    : trouble.length > 0 ? "partly"
    : "watching"
  const why = ended ? fault("ended") : waits !== undefined ? { code: waits, reason: held } : wrong
  return {
    folderId, path, state,
    code: why?.code ?? null,
    reason: why?.reason ?? null,
    slow: ended || waits !== undefined ? null : held,
    file: state === "failing" ? wrong?.file ?? null : null,
    looking: !ended && (press.isWanted || isLooking),
    triedAt,
    lastPass: lastPass === null ? null : { at: lastPass.at, files: lastPass.files },
    waitingCount: lastPass?.notSettled ?? 0,
    notRead: [...trouble, ...out].slice(0, notReadShown),
    notReadCount: trouble.length,
    leftOutCount: out.length
  }
}

// The state of one that no watch reads.
const stoppedOne = (folderId: string, path: string | null, { code, reason }: Fault): FolderReport => ({
  folderId, path, state: "stopped", code, reason, slow: null, file: null, looking: false, triedAt: null, lastPass: null, waitingCount: 0,
  notRead: [], notReadCount: 0, leftOutCount: 0
})

export interface Options {
  // The waits of each watch, which the tests shorten.
  readonly watch?: FolderWatch.Options | undefined
}

export class FolderWatches extends Context.Service<FolderWatches, {
  // Every folder the server watches or has watched, the watched ones first.
  readonly list: Effect.Effect<ReadonlyArray<FolderState>, Unreadable>
  // The same for the web app and MCP, and every folder besides that the Lake has files in: none is left out because the
  // server's list can't be used. It is answered from memory and from that list, so no disk can hold it up.
  readonly states: Effect.Effect<ReadonlyArray<FolderReport>>
  // Starts watching the folder at `directory`, a path on the server's disk, and keeps watching
  // it after a restart. A folder the server hasn't watched before is recorded in the Lake at
  // once. Asking for a folder that is watched already brings a look at it now, and changes nothing
  // else. While another folder isn't at
  // its place, a new one is refused with the folders it may be (`Away`), until `sameAs` says which it
  // is: the ID of one of them, or null for none.
  readonly add: (
    directory: string, operationId?: string, sameAs?: string | null
  ) => Effect.Effect<FolderState, CantWatch | Unreadable>
  // Asks once more for a folder that a person asked for before. Any other is refused: only the person connects a folder.
  readonly look: (folderId: string) => Effect.Effect<void, CantWatch | Unreadable>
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
        // The folders that weren't watched again when the server started, and why.
        const skipped = new Map<string, Fault>()
        const time = Effect.map(DateTime.now, DateTime.formatIso)

        const put = (root: string, change: (was: Running) => Running) =>
          Ref.update(running, (all) => {
            const was = all.get(root)
            return was === undefined ? all : new Map(all).set(root, change(was))
          })

        const start = Effect.fnUntraced(function*(
          root: string,
          folderId: string,
          resumed = false,
          wrong: Pick<Running, "problem" | "fault"> = { problem: null, fault: null },
          held: string | null = null
        ) {
          const press = { isWanted: false, signal: yield* Queue.sliding<void>(1) }
          const triedAt = wrong.fault === null ? null : yield* time
          yield* Ref.update(running, (all) =>
            new Map(all).set(root, {
              folderId, lastPass: null, problem: wrong.problem, fault: wrong.fault, triedAt, press, held, isLooking: wrong.problem === null,
              isAgain: false, ended: false
            }))
          yield* FiberMap.run(
            watches,
            root,
            FolderWatch.watch(root, options.watch, {
              folderId, press, pending: wrong.problem !== null,
              passed: (result, at) => {
                const passedAt = DateTime.formatIso(DateTime.makeUnsafe(at))
                const notHad = result.notSettled.filter(({ isUnread }) => isUnread !== true).length +
                  result.notRead.filter(({ refusal }) => refusal !== undefined).length
                return put(root, (was) => ({
                  ...was,
                  lastPass: {
                    at: passedAt,
                    files: result.inFolder - notHad,
                    notRead: result.notRead.map(({ kind, path, reason }) => ({ path, kind, reason })),
                    notSettled: result.notSettled.length
                  },
                  triedAt: passedAt,
                  problem: null,
                  fault: null,
                  isLooking: false,
                  isAgain: false
                }))
              },
              failed: (problem, wrong) => Effect.flatMap(time, (triedAt) =>
                put(root, (was) => ({ ...was, problem, fault: wrong, triedAt, isLooking: false, isAgain: false }))),
              looking: (isLooking) => put(root, (was) => ({ ...was, isLooking })),
              over: put(root, (was) => ({ ...was, problem: null, fault: null, isAgain: true })),
              held: (reason) => put(root, (was) => ({ ...was, held: reason })),
              recovered: Effect.flatMap(FolderWatch.PipelineReoffer, (reoffer) => reoffer(folderId))
            }, resumed).pipe(
              Effect.annotateLogs("folder_id", folderId),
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

        const states = Effect.gen(function*() {
          const watched = [...yield* Ref.get(running)].map(([root, state]) => reportOf(root, state))
          const listed = yield* Effect.option(folders.stored)
          // A Lake that has stopped answers nothing, and the watches say that.
          const inLake = store.isStopped() ? [] : store.run(Queries.folders).filter(({ id }) => !watched.some((each) => each.folderId === id))
          return [...watched, ...inLake.flatMap(({ id }) => {
            const entry = Option.getOrElse(listed, () => []).findLast((each) => each.folderId === id)
            if (entry === undefined) {
              // As a pass judges the list (WatchedFolders.ts): it is behind the Lake when a folder with files isn't in it.
              return Option.isNone(listed) || store.run(Queries.filesIn, id).length > 0 ? [stoppedOne(id, null, fault("list_unusable"))] : []
            }
            return [stoppedOne(id, entry.path, entry.asked === true ? skipped.get(id) ?? fault("not_started") : fault("not_asked"))]
          })]
        })

        const stateOf = (root: string) =>
          Effect.flatMap(list, (all) => {
            const state = all.find((each) => each.watched && each.path === root)
            return state === undefined ? Effect.die(new Error("No watch runs on the requested folder")) : Effect.succeed(state)
          })

        // The places that a person said are a folder of the list, by their real path, while the server couldn't take the answer: a
        // request without one must not then record all the files there a second time. Kept until the person answers, or the server stops.
        const claimed = new Map<string, string>()

        const setupFirst = yield* FirstFolder
        const store = yield* LakeStore
        const nameOf = (entry: { readonly folderId: string; readonly path: string }) =>
          store.run(Queries.folders).find((folder) => folder.id === entry.folderId)?.name ?? entry.path
        const pathsOf = (folderId: string) =>
          store.run(Queries.filesIn, folderId).flatMap((file) => file.gone || file.path === null ? [] : [file.path])

        // Whether a folder that files are known of is at its place. It is away when nothing is there, or an empty folder is, as
        // a disk leaves behind that was taken out. While its disk doesn't answer, nobody can say.
        const placeOf = Effect.fnUntraced(function*(entry: Watched) {
          if (!(yield* opens(entry.path, 0))) return "unknown"
          const { patience } = yield* FolderAccess
          return yield* see(entry.path).pipe(
            Effect.flatMap(({ directory }) => directory === entry.directory
              ? Effect.succeed("there")
              : Effect.map(FolderListing.list(entry.path), ({ files, notRead }) => files.length + notRead.length === 0 ? "away" : "there")),
            Effect.catch(({ code }) => Effect.succeed(code === "ENOENT" || code === "ENOTDIR" ? "away" : "unknown")),
            // A folder that takes longer to list isn't empty, or doesn't answer any more.
            Effect.timeoutOrElse({ duration: patience, orElse: () => Effect.succeed("unknown") })
          )
        })

        // Why the folder that a person says it is can't be the one, so nothing is changed. The words never send them to add the
        // folder once more: without the question, every file would be recorded a second time. `question_over` tells the window
        // (apps/web/src/addFolder.tsx) that the same answer can't be given again.
        const notSame = (message: string, isOver: boolean) =>
          new CantWatch({ message, reason: "same_folder_refused", step: "identity", ...(isOver ? { body: { code: "question_over" } } : {}) })

        // How many of the files at these paths there are in the folder at `root`, by the names a pass would find (Reconcile.ts).
        const countAt = Effect.fnUntraced(function*(root: string, paths: ReadonlyArray<string>, again: string) {
          const { patience } = yield* FolderAccess
          const inside = new Map<string, ReadonlySet<string>>()
          let found = 0
          for (const path of paths) {
            const parent = path.slice(0, path.lastIndexOf("/") + 1)
            const names = inside.get(parent) ?? (yield* attempt(() => fs.readdir(`${root}/${parent}`, { withFileTypes: true })).pipe(
              Effect.map((entries) => new Set(entries.filter((each) => each.isFile()).map((each) => pathKey(parent + each.name)))),
              Effect.orElseSucceed(() => new Set<string>()),
              Effect.timeoutOrElse({
                duration: patience,
                orElse: () => new CantWatch({
                  message: `The server can't watch ${root} yet. ${stopped} ${again}`, reason: "not_opened", step: "identity"
                })
              })
            ))
            inside.set(parent, names)
            if (names.has(pathKey(path))) found += 1
          }
          return found
        })

        // Says that the folder at `root` is the one that was at another place. Its watch there ends first: a pass that found a
        // folder there again would take it for a new one. The three steps are one, whoever stops waiting for the answer.
        const rebind = (seen: Seen, { folderId, found, known }: Away, now: ReadonlyMap<string, Running>, run: string) =>
          Effect.uninterruptible(Effect.gen(function*() {
            const before = [...now].filter(([, state]) => state.folderId === folderId)
            for (const [other] of before) yield* end(other)
            yield* folders.rebind(folderId, seen).pipe(
              Effect.tapError(() => Effect.forEach(before, ([other, state]) => start(other, folderId, true, state)))
            )
            yield* start(seen.path, folderId, true)
            pipelineTrace("FolderWatches", "FOLDER_REBOUND", { operation_id: run, folder_id: folderId, known, found })
          }))

        // `same` is the folder that a person says it is, once files of it were found at the new place. The answer is the folders
        // it may be, when nobody has said.
        const register = Effect.fnUntraced(function*(
          directory: string, run: string, sameAs: string | null | undefined, same?: Away
        ) {
          // Even an existing watch can now overlap storage. Check before
          // returning its ID, restarting it or touching the registry.
          const root = yield* admitRoot(directory)
          const now = yield* Ref.get(running)
          // A running watch keeps the path it began with. The folder can have another real path since: its name changed only in
          // upper and lower case, or a link left where it was. The page and an agent ask by the watch's path.
          const at = now.has(root) ? root : directory
          // A watch that ended on its own is started again; it catches up on what happened while nothing watched.
          const known = now.get(at)
          // Another window has answered the same question in another way.
          const isAnother = (folder: { readonly folderId: string } | undefined) =>
            typeof sameAs === "string" && folder !== undefined && folder.folderId !== sameAs
          const addedMeanwhile = () => notSame("This folder was added meanwhile, but not as the one you chose. Nothing was changed.", true)
          if (isAnother(known)) return yield* addedMeanwhile()
          if (known?.ended === true) {
            yield* start(at, known.folderId, true)
            yield* Effect.logInfo(`Folder watch: asked in the web app to watch folder ${known.folderId}; its watch had ended and starts again.`)
            return { state: yield* stateOf(at), decision: "restarted" as const }
          }
          if (known !== undefined) {
            known.press.isWanted = true
            yield* Queue.offer(known.press.signal, undefined)
            return { state: yield* stateOf(at), decision: "already_running" as const }
          }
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
          // The first folder of all: a new, empty library may have to be set up before it.
          if (previous.length === 0) yield* setupFirst(run)
          const seen = yield* see(root)
          const listed = recognise(previous, seen)
          if (isAnother(listed)) return yield* addedMeanwhile()
          if (sameAs !== null && listed === undefined) {
            // Those that a person stopped aren't missed. A list written before it said which to watch says nothing of that.
            const places = yield* Effect.forEach(
              previous.filter((entry) => entry.asked !== false && pathsOf(entry.folderId).length > 0),
              (entry) => Effect.map(placeOf(entry), (place) => ({ entry, place })),
              { concurrency: "unbounded" }
            )
            const claim = sameAs ?? claimed.get(root)
            const missing = places
              .filter(({ entry, place }) => place === "away" || (place === "unknown" && sameAs === undefined && entry.folderId === claim))
              .map(({ entry }) => entry)
            const said = places.find(({ entry }) => entry.folderId === claim)
            if (typeof sameAs === "string" && said === undefined) {
              return yield* notSame("The server has no such folder that this one could be.", false)
            }
            if (said !== undefined && !missing.includes(said.entry) && (sameAs !== undefined || missing.length === 0)) {
              claimed.set(root, said.entry.folderId)
              const name = `“${nameOf(said.entry)}”`
              return yield* said.place === "there"
                ? notSame(`${name} is at its place now, so nothing was changed. Added too, this folder becomes a folder of its own, with all its files.`, true)
                : notSame(`The server can't see now whether ${name} is at its place, so nothing was changed. If its disk doesn't answer, ` +
                  "connect it or take it out, then press Same folder again.", false)
            }
            if (same !== undefined && same.folderId === sameAs) {
              yield* rebind(seen, same, now, run)
              claimed.delete(root)
              yield* Effect.logInfo(`Folder watch: folder ${same.folderId} is at a new place, as asked in the web app.`)
              return { state: yield* stateOf(root), decision: "restarted" as const }
            }
            if (missing.length > 0) return { missing, root }
          }
          const folderId = yield* folders.folderAt(root).pipe(
            Effect.provideService(Caller, { channel: "folder", client: null, person: owner, run })
          )
          yield* folders.setAsked(folderId, true)
          claimed.delete(root)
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

        // What to do once a disk answers. Who has been asked answers again (`notSame`).
        const againFor = (sameAs: string | null | undefined) => sameAs === undefined ? "Then add the folder again." : "Then answer again."

        // Asked outside the turn, so that a large folder on a slow disk holds up no other request.
        const identify = Effect.fnUntraced(function*(directory: string, run: string, sameAs: string | null | undefined) {
          const first = yield* one.withPermit(register(directory, run, sameAs))
          if (first.missing === undefined) return first
          const away = yield* onDisk(first.root)(Effect.forEach(first.missing, ({ folderId, path }) =>
            Effect.suspend(() => {
              const paths = pathsOf(folderId)
              return Effect.map(countAt(first.root, paths, againFor(sameAs)), (found): Away => ({ folderId, path, known: paths.length, found }))
            })))
          away.sort((a, b) => b.found - a.found)
          const same = away.find((each) => each.folderId === sameAs && each.found > 0)
          const second = same === undefined ? first : yield* one.withPermit(register(directory, run, sameAs, same))
          if (second.missing === undefined) return second
          return yield* new CantWatch({
            reason: "folder_away", step: "identity",
            message: away.map((each) =>
              `“${nameOf(each)}” isn't at its place any more. Is this the same folder? ${each.found} of its ${each.known} known ` +
                `${each.known === 1 ? "file is" : "files are"} here.`).join(" "),
            body: { away }
          })
        })

        const add = Effect.fn("FolderWatches.add")(function*(directory: string, operationId?: string, sameAs?: string | null) {
          const run = operationId ?? randomUUID()
          // Before its turn, so that a folder that doesn't open holds up no other. One that the workspace doesn't take is
          // refused unopened.
          const isRefused = !!(yield* CurrentWorkspace).checkInput?.(directory)
          return yield* (isRefused ? Effect.succeed(true) : opens(directory, 1)).pipe(
            Effect.filterOrFail((isOpen) => isOpen, () =>
              new CantWatch({
                message: `The server can't watch ${directory} yet. ${notOpened} ${againFor(sameAs)}`,
                reason: "not_opened", step: "open"
              })),
            Effect.andThen(identify(directory, run, sameAs)),
            Effect.onExit((exit) => recordAdmission(run, exit)),
            Effect.map(({ state }) => state)
          )
        }, Effect.provideContext(context))

        const look = Effect.fn("FolderWatches.look")(function*(folderId: string) {
          const at = [...yield* Ref.get(running)].find(([, state]) => state.folderId === folderId)?.[0] ??
            (yield* folders.stored).findLast((entry) => entry.folderId === folderId && entry.asked === true)?.path
          if (at === undefined) {
            return yield* new CantWatch({ message: "Nobody asked the server to watch this folder.", reason: "not_asked", step: "identity" })
          }
          yield* add(at)
        })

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
            Effect.as(Effect.logWarning(`Folder watch: ${error.logged ?? error.reason} No folder is watched.`), [])
          )
        )
        // A disk that doesn't answer must not keep the server from starting. The watch of a folder on it waits for it.
        const there = yield* Effect.forEach(asked, (entry) => opens(entry.path, 0), { concurrency: "unbounded" })
        for (const [at, entry] of asked.entries()) {
          if (!there[at]) {
            yield* start(entry.path, entry.folderId, true, undefined, notOpened)
            continue
          }
          const check = yield* checkStorage(entry.path, entry.folderId, "resume")
          if (check.state !== "skipped") yield* start(entry.path, entry.folderId, true, check)
          else if (check.fault !== null) skipped.set(entry.folderId, check.fault)
        }

        return FolderWatches.of({ list, states, add, look, stop })
      })
    )
}
