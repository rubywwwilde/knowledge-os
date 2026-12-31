// The folder watch: keeps the Lake's files in step with one folder on the server's disk
// (docs/model.md, "Folder watch"). This file is the watch on one folder. Which folders the
// server watches, each with a watch of its own, is in FolderWatches.ts.
//
// One pass lists the whole folder (FolderListing.ts), finds the folder's object in the Lake
// (WatchedFolders.ts), reads the files that don't look as they did when the server last read
// them (WatchedFiles.ts) into the blob store (BlobStore.ts), works out what changed among the
// files the Lake has in this folder (Reconcile.ts), and makes each change through the file
// operations of packages/lake, calling with the channel `folder`. Then it remembers how the
// files it has recorded looked. The folder is only read, never written.
//
// The server makes a pass when it starts, so it catches up with what happened while it was down,
// and another after every change in the folder, once the folder has been quiet for a moment.
// Every pass is the same full comparison: what the file system reports about a change only says
// that it is time to look, so a report that is late, doubled or missing can't mislead it.
//
// A report that is missing would leave the change unseen, though, until the next one. Node hears
// nothing in the first moment after a watch opens, and macOS loses reports when much is written on
// the machine, and says nothing of it. So a pass also comes when nothing was reported for a while
// after the last one (`untilRecheck`). In a folder that is never quiet, because a program writes in it
// all the time, a pass comes as often as that too, in the middle of the reports.
//
// A pass records a file only once it is settled: nothing has written to it for a while, and
// nothing changed it while its bytes were copied. A file that was written to a moment ago may be
// half-written, as a download is while it runs: while a program writes through one open file,
// the file system reports nothing, so the folder looks quiet. The pass leaves such a file as the
// Lake has it, and asks for another pass for when the file is old enough: a write that has ended
// may bring no further report from the file system.
//
// In the same way it leaves a file that is no longer in its place, when it left a moment ago: a
// program may be about to put it back. The next pass believes it if the file is still away (`compare`).
import { Caller, owner } from "@knowledge-os/lake/Caller"
import { LakeStore } from "@knowledge-os/lake/LakeStore"
import {
  Files,
  type Lake
} from "@knowledge-os/lake/operations"
import * as Queries from "@knowledge-os/lake/queries"
import type { FileFacts } from "@knowledge-os/lake/queries"
import {
  Cause,
  Clock,
  Context,
  Crypto,
  Duration,
  Effect,
  FileSystem,
  Option,
  Path,
  Queue,
  Ref,
  Result,
  Schema,
  Stream
} from "effect"
import { failure, type Guard, Intake, ofStorage, reason as storageCode } from "./Intake.ts"
import { BlobStore } from "./BlobStore.ts"
import { datedAhead, emptyInstead, Fault, fault, faultOf, sourceFault } from "./FolderFaults.ts"
import * as FolderListing from "./FolderListing.ts"
import { CurrentWorkspace } from "./Workspace.ts"
import { findDisk, FolderAccess, GiveWay, HeldUp, notOpened, onDisk, othersFirst, patiently, slowRead, slowSave, slowWalk, stopped } from "./FolderWatchAccess.ts"
import { checkStorage, type Said } from "./FolderWatchStorage.ts"
import { pipelineTrace } from "./PipelineProcess.ts"
import { updatePaused } from "./UpdatePause.ts"
import * as Look from "./Look.ts"
import * as Reconcile from "./Reconcile.ts"
import type { Registration } from "./PipelineQueue.ts"
import { attempt, Unreadable, whyNot } from "./Unreadable.ts"
import { type Found, type Reason, toRemember, WatchedFiles, whyRead } from "./WatchedFiles.ts"
import { recognise, see, WatchedFolders } from "./WatchedFolders.ts"
import { reportingStoreErrors } from "./LakeStoreError.ts"
import * as nodeFs from "node:fs/promises"

export const mediaSuffix = /\.(?:ogg|oga|opus|wav|mp3|m4a|aac|flac|mp4|m4v|mov|mkv|webm)$/

// The hand-off predicate (SPEC-030, SPEC-022): which placements the pipeline is offered by their names, and under which
// hint. The folder watch, the reconciliation and the view of the pipeline all ask it, so the three agree. Every
// placement is handed over: a name with no hint is submitted without one, and the service decides it by its bytes (a PDF
// signature, or an item that says the file is not read). The rules are a value so that a test can hand its own rules to
// the three callers.
export type FormatHint = "image" | "docx" | "pptx" | "xlsx" | "csv" | "html" | "epub"
export interface HandOffRules {
  readonly text: ReadonlyArray<string>
  readonly media: RegExp
  readonly formats: ReadonlyArray<{ readonly hint: FormatHint; readonly suffixes: ReadonlyArray<string> }>
}
export const handOffRules: HandOffRules = {
  // JSON and XML are structured text: they go whole to the text route, and the Harness describes them like any text.
  text: [".txt", ".md", ".json", ".xml", ".ics"],
  media: mediaSuffix,
  formats: [
    {
      hint: "image",
      suffixes: [".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".tif", ".tiff", ".heic", ".heif", ".avif"]
    },
    { hint: "docx", suffixes: [".docx"] },
    { hint: "pptx", suffixes: [".pptx"] },
    { hint: "xlsx", suffixes: [".xlsx", ".xlsm", ".xltx", ".xltm", ".xls"] },
    { hint: "csv", suffixes: [".csv", ".tsv"] },
    { hint: "html", suffixes: [".html", ".htm"] },
    { hint: "epub", suffixes: [".epub"] }
  ]
}

/**
 * The hint of a bare file name (no folder needed, so an upload that has only a name can ask it too): `text`, `media`, one
 * of the formats' hints, or none. Text and media come first; the rules' lists do not overlap.
 */
export const hintOfName = (name: string, rules: HandOffRules = handOffRules): "text" | "media" | FormatHint | undefined => {
  const lower = name.toLowerCase()
  if (rules.text.some((suffix) => lower.endsWith(suffix))) return "text"
  if (rules.media.test(lower)) return "media"
  return rules.formats.find((entry) => entry.suffixes.some((suffix) => lower.endsWith(suffix)))?.hint
}

export const placementOf = (path: string, rules: HandOffRules = handOffRules) => {
  const hint = hintOfName(path, rules)
  return {
    textCandidate: hint === "text",
    mediaCandidate: hint === "media",
    ...(hint === undefined || hint === "text" || hint === "media" ? {} : { format: hint })
  }
}

/** The hand-off of one version of a file, as the pipeline is asked to take it. */
export const registrationFor = (
  fileId: string, run: string, contentId: string, path: string, rules: HandOffRules = handOffRules
): Registration => ({ fileId, run, contentId, ...placementOf(path, rules) })

// The normal server installs a pipeline sink. Isolated watches can run without a worker.
export const PipelineHandoff = Context.Reference<(registration: Registration) => Effect.Effect<void>>(
  "knowledge-os/server/PipelineHandoff",
  { defaultValue: () => () => Effect.void }
)

// The pipeline's offer of one folder's current versions again, as a partial reconciliation (`complete: false`, the
// offer `reoffer` makes): lookup, then submit or observe. The watch asks for it once, after the first pass that
// succeeds following a pass that died with a defect, so a version whose commit landed but whose pass died before
// its hand-off is offered without a restart. The normal server installs it (`Pipeline.layer`); isolated watches ask nothing.
export const PipelineReoffer = Context.Reference<(folderId: string) => Effect.Effect<void>>(
  "knowledge-os/server/PipelineReoffer",
  { defaultValue: () => () => Effect.void }
)

// How many passes have started their step of Lake changes and hand-offs, and how many have ended it (also by failing or
// being interrupted): process-wide, in memory, written by the folder watch and read by the pipeline's view.
export interface PassCountersState {
  passesStarted: number
  passesHandedOff: number
}
// The default counts nothing anyone reads; the server's composition (`Pipeline.layer`) provides the instance the view reads.
export const PassCounters = Context.Reference<PassCountersState>("knowledge-os/server/PassCounters", {
  defaultValue: () => ({ passesStarted: 0, passesHandedOff: 0 })
})

// What one pass found and did.
export interface PassResult {
  // Files in the folder whose content the pass knows: read now, or remembered from an earlier pass.
  readonly inFolder: number
  readonly recorded: number
  // Moved, or back after being gone.
  readonly moved: number
  readonly newVersions: number
  readonly gone: number
  // What the pass couldn't read, left out or couldn't record, in the order of their paths. The
  // Lake's files at these paths were left as they were.
  readonly notRead: ReadonlyArray<NotRead>
  // The files that weren't settled, in the order of their paths, each with when it was last
  // written to, or came to its place, in milliseconds since 1970. The pass left them as the Lake
  // has them: none is new yet, none has a new version, and none is gone.
  readonly notSettled: ReadonlyArray<NotSettled>
  // The files that are away from their place and may be back in a moment, in the order of their
  // paths. The pass left them as the Lake has them, and the next pass is given them (`Asked`).
  readonly left: ReadonlyArray<Away>
}

export interface NotRead {
  readonly path: string
  // `refused` is a file whose name the Lake doesn't take.
  readonly kind: FolderListing.NotRead["kind"] | "refused"
  // Why, in words that name no path of this computer and no object.
  readonly reason: string
  // The class of the Lake's refusal, for the log: its words may name the file.
  readonly refusal?: string | undefined
}

export interface NotSettled {
  readonly path: string
  readonly writtenAt: number
  // The pass read nothing of it, so `inFolder` is without it.
  readonly isUnread?: boolean | undefined
}

// A file that isn't where the Lake has it.
export interface Away {
  // Its object, and the path the Lake has it at.
  readonly id: string
  readonly place: string
  // Where it was last seen: where it went, or its place when it was seen nowhere else.
  readonly path: string
  // Whether it was there when it was last looked for.
  readonly there: boolean
  // When the pass started that first missed it where it had been before, by `moment`.
  readonly since: number
}

// What a pass goes by, beside the folder.
export interface Asked {
  // How long nothing must have written to a file before the pass records it.
  readonly settle: Duration.Input
  // How long a file has to be away from its place before the pass believes that it left.
  readonly quiet: Duration.Input
  // The files the pass before this one left because they were away, less those that were back since (`stillAway`).
  readonly left?: ReadonlyArray<Away> | undefined
  // The renames to catch up on after the server was off: all, or those to these paths.
  readonly catchUpRenames?: true | ReadonlySet<string> | undefined
  // The ID of the run (Caller.ts), a new one when left out, and the folder's object, for the log.
  readonly run?: string | undefined
  readonly folderId?: string | undefined
  // Done once the folder, the app's storage as a whole and the list of folders have been found in order.
  readonly entered?: Effect.Effect<void> | undefined
  // Done once the file at this path has been copied.
  readonly copied?: ((path: string) => Effect.Effect<void>) | undefined
}

// Now, in milliseconds of the clock that nobody can set: it says how long ago something was, not when.
const moment = Effect.map(Clock.monotonicTimeNanos, (nanos) => Number(nanos / 1_000_000n))

// How many files are read into the blob store at a time.
const readsAtOnce = 4

// The steps in which a file has been read and is being saved (BlobStore.ts, `put`).
const saving: ReadonlySet<string> = new Set(["copy", "publication", "final"])

// Makes one change to the files of the folder `folderId`.
const change = (folderId: string, next: Reconcile.Change) =>
  Effect.gen(function*() {
    switch (next._tag) {
      case "Record":
        return yield* Files.recordWithOutcome({ placement: { folderId, path: next.path }, version: next.version })
      case "NewPlacement":
        yield* Files.newPlacement({ id: next.id, placement: { folderId, path: next.path } })
        return undefined
      case "NewVersion":
        return yield* Files.newVersionWithOutcome({ id: next.id, version: next.version })
      case "MarkGone":
        yield* Files.markGone({ id: next.id })
        return undefined
    }
  })

// The Lake operation each change makes, for the log of a store error (LakeStoreError.ts).
const operationOf: Record<Reconcile.Change["_tag"], string> = {
  Record: "Files.recordWithOutcome",
  NewPlacement: "Files.newPlacement",
  NewVersion: "Files.newVersionWithOutcome",
  MarkGone: "Files.markGone"
}

// What changed in the folder (Reconcile.ts), without what may be over in a moment, and what was
// left out for that.
//
// A program that saves a file by taking the old one away first leaves it missing, or under another
// name, for a moment. A pass that believed it would mark the file as gone, or as moved, and take
// the one the program writes next for a new file. So a pass believes that a file left its place
// only when that was at least `quiet` ago, as one of these says:
//
// 1. The disk. A file that leaves a directory moves the times of that directory, and a directory
//    that goes, those of the one above it. When they are old, so is whatever left it.
// 2. The pass before. Any other file, a hidden one too, moves the times of its directory, and some
//    disks keep no times for the topmost one. So a pass that can't tell leaves the file and says so
//    (`Away`), and one that finds it still away `quiet` later believes it, whatever the times say.
//    In between it is looked for (`stillAway`): a program that deletes a file and writes it anew all
//    the time can have it away at two passes.
//
// A file that a pass saw at another path is the file there from then on: when the next pass
// believes the move, it makes that move first, and what was written to the file meanwhile is its
// new version. It isn't, once there is a file at its old place again or none at the new one. When
// it went on from there, it is given `quiet` anew.
//
// A file that is new in the folder, or back in it, waits as well when it came to its place less than
// `quiet` ago: a program that saves may keep it for a moment only. It counts as not settled.
const compare = Effect.fnUntraced(function*(
  root: string,
  files: ReadonlyArray<FileFacts>,
  listed: ReadonlyArray<FolderListing.Listed>,
  entries: ReadonlyArray<Reconcile.Entry>,
  hidden: ReadonlyArray<Reconcile.Hidden>,
  // When the pass started, in milliseconds since 1970, and by `moment`.
  started: number,
  now: number,
  asked: Asked
) {
  const quiet = Duration.toMillis(Duration.fromInputUnsafe(asked.quiet))
  const inFolder = new Map(listed.map((file) => [file.path, file]))
  // Where the Lake has each file that isn't gone.
  const places = new Map(files.flatMap((file) => file.gone || file.path === null ? [] : [[file.id, file.path] as const]))
  const before = new Map((asked.left ?? []).filter(({ id, place }) => places.get(id) === place).map((away) => [away.id, away]))

  // The files that are where a pass before saw them, and not in their place.
  const seen = new Map<string, string>()
  const taken = new Set(places.values())
  for (const { id, path, place } of before.values()) {
    if (inFolder.has(place) || !inFolder.has(path) || taken.has(path)) continue
    seen.set(id, path)
    taken.add(path)
  }
  const placed = files.map((file) => ({ ...file, path: seen.get(file.id) ?? file.path }))
  const plan = Reconcile.plan(placed, entries, hidden)

  // A file moved while the folder was being listed can be in the listing at both places, and would
  // be taken for a new file at the second. So the place of each file with the content of a new one
  // is asked for once more, and the comparison is made again without what is no longer there.
  const contents = new Set(
    plan.flatMap((next) => next._tag === "Record" && next.version.size > 0 ? [next.version.contentId] : [])
  )
  const leaving = new Set(plan.flatMap((next) => next._tag === "MarkGone" || next._tag === "NewPlacement" ? [next.id] : []))
  const missing = new Set<string>()
  if (contents.size > 0) {
    for (const { gone, id, path, version } of placed) {
      if (gone || path === null || version === null || leaving.has(id) || !contents.has(version.contentId)) continue
      const isMissing = yield* attempt(() => nodeFs.lstat(`${root}/${path}`)).pipe(
        Effect.match({ onFailure: (error) => error.code === "ENOENT", onSuccess: () => false })
      )
      if (isMissing) missing.add(path)
    }
  }
  const isThere = ({ path }: { readonly path: string }) => !missing.has(path)
  const planned = missing.size === 0 ? plan : Reconcile.plan(placed, entries.filter(isThere), hidden.filter(isThere))

  // When the directory at this path in the folder last changed, or the nearest one above it that is
  // there. Where not even the folder is there any more, or the disk keeps no such time, that is
  // unknown, and counts as this moment.
  const above = (path: string) => path.slice(0, Math.max(path.lastIndexOf("/"), 0))
  const times = new Map<string, number>()
  const changedAt = Effect.fnUntraced(function*(path: string): Effect.fn.Return<number> {
    const known = times.get(path)
    if (known !== undefined) return known
    const found = yield* Effect.option(attempt(() => nodeFs.stat(path === "" ? root : `${root}/${path}`)))
    const time = Option.isSome(found) && found.value.isDirectory()
      ? Math.floor(Math.max(found.value.mtimeMs, found.value.ctimeMs)) || Infinity
      : path === "" ? Infinity : yield* changedAt(above(path))
    times.set(path, time)
    return time
  })

  // Where each file is now that isn't in its place: a path, or null for nowhere.
  const away = new Map<string, string | null>(seen)
  for (const next of planned) {
    if (next._tag === "MarkGone") away.set(next.id, null)
    else if (next._tag === "NewPlacement" && places.has(next.id)) away.set(next.id, next.path)
  }
  const moves: Array<Reconcile.Change> = []
  const left = new Map<string, Away>()
  for (const [id, path] of away) {
    const was = before.get(id)
    const place = places.get(id) ?? ""
    // The path it left last, and since when it is known to have left that.
    const from = was === undefined || was.path === path ? place : was.path
    const since = was === undefined || (was.there && was.path !== path) ? now : was.since
    // A name that is only spelled differently now leaves nothing missing.
    const isBelieved = now - since >= quiet || (path !== null && Reconcile.pathKey(path) === Reconcile.pathKey(from)) ||
      (yield* changedAt(above(from))) <= started - quiet
    if (!isBelieved) left.set(id, { id, place, path: path ?? from, there: path !== null, since })
    else if (path !== null && seen.get(id) === path) moves.push({ _tag: "NewPlacement", id, path })
  }

  const early: Array<NotSettled> = []
  const changes = planned.filter((next) => {
    // Every change of a file that was left waits with it.
    if ("id" in next && left.has(next.id)) return false
    if (next._tag !== "Record" && (next._tag !== "NewPlacement" || places.has(next.id))) return true
    const cameAt = Number((inFolder.get(next.path)?.look.changed ?? 0n) / 1_000_000n)
    if (Math.abs(started - cameAt) >= quiet) return true
    early.push({ path: next.path, writtenAt: cameAt })
    return false
  })
  return { moves, changes, left: [...left.values()], early }
})

// The files that are still away, of those a pass left: without the ones there is a file for at their
// place again. One that is back where it was last seen is there.
const stillAway = Effect.fnUntraced(function*(root: string, left: ReadonlyArray<Away>) {
  const isFile = (path: string) =>
    attempt(() => nodeFs.lstat(`${root}/${path}`)).pipe(Effect.match({ onFailure: () => false, onSuccess: (stats) => stats.isFile() }))
  const still: Array<Away> = []
  for (const away of left) {
    if (yield* isFile(away.place)) continue
    still.push(away.there || !(yield* isFile(away.path)) ? away : { ...away, there: true })
  }
  return still
})

// Whether an empty folder has taken the place of the one at `root`, in which the Lake has files.
// A disk that is taken out can leave the folder behind that it was at. It is known by its path
// alone then, and a pass over it would mark every file as gone.
const isEmptyInstead = Effect.fnUntraced(function*(root: string) {
  const folders = yield* WatchedFolders
  const store = yield* LakeStore
  const seen = yield* see(root)
  const known = recognise(yield* folders.list, seen)
  return known !== undefined && known.directory !== seen.directory &&
    store.run(Queries.filesIn, known.folderId).some((file) => !file.gone)
})

// The paths of what a pass found, in order.
const byPath = (a: { readonly path: string }, b: { readonly path: string }) => a.path < b.path ? -1 : a.path > b.path ? 1 : 0

// Why a pass read a file's bytes, in words for the log, each after the number of such files:
// the three reasons of WatchedFiles.ts, and bytes that the blob store no longer has.
const reasons: ReadonlyArray<readonly [Reason | "NoBlob", string]> = [
  ["NotRemembered", "with no record at that path"],
  ["LooksDifferent", "looking different from when last read"],
  ["ReadTooSoon", "whose change time was less than a second before the last read, or later than it"],
  ["NoBlob", "whose bytes the blob store lacks"]
]

// One pass over the folder at `root`, its real path. Fails, changing nothing, when the folder
// itself can't be read: an unplugged disk must not mark every file as gone. So it does when an
// empty folder is at its place (`isEmptyInstead`), and when the server's list of watched folders
// can't be used (WatchedFolders.ts). The files the Lake has in other folders are left alone: the
// server no longer looks at those.
//
// A file is settled when nothing has written to it for `settle`: by the earlier of its change
// time and its modification time (Look.ts, `writtenAt`), and by the server's clock. So a file
// that was only renamed or moved a moment ago is settled, and is read at once. A file written at
// a time that is ahead of the clock isn't settled: the clock is wrong, or was.
//
// A file that is no longer in its place left it at least `quiet` ago, or stays as the Lake has it
// (`compare`).
//
// A settled file's bytes are read unless the server remembers reading them from a file that
// looked exactly as this one does (WatchedFiles.ts, `whyRead`). The log says in one line how
// many files the pass read, and why.
export const passOver = Effect.fn("FolderWatch.pass")(function*(root: string, asked: Asked): Effect.fn.Return<
  PassResult,
  Unreadable,
  BlobStore | WatchedFolders | WatchedFiles | Lake | LakeStore | Crypto.Crypto
> {
  const { catchUpRenames } = asked
  const blobs = yield* BlobStore
  const handoff = yield* PipelineHandoff
  const folders = yield* WatchedFolders
  const watched = yield* WatchedFiles
  const store = yield* LakeStore
  const crypto = yield* Crypto.Crypto
  const settleMillis = Duration.toMillis(Duration.fromInputUnsafe(asked.settle))
  // Both times are taken before the folder is listed, so a file that changes during the pass is younger, and only once the
  // pass has its turn: the wait for it isn't time that a file was away.
  const [started, startedAt, listing] = yield* onDisk(root)(
    Effect.all([Clock.currentTimeMillis, moment, Effect.suspend(() => FolderListing.list(root))])
  )
  // One run: every change of this pass carries its ID (Caller.ts), the folder's own recording
  // included, the first time the server watches it.
  const caller = { channel: "folder" as const, client: null, person: owner, run: asked.run ?? (yield* crypto.randomUUIDv7().pipe(Effect.orDie)) }
  const checked = (op: Intake, guard: Guard) => Effect.tapError(guard, (error) =>
    Effect.sync(() => op.log(storageCode(error.code))))
  const initial = new Intake(asked.folderId ?? "-", caller.run)
  initial.stage = "scan"
  yield* checked(initial, blobs.guard)
  // Before the server writes down which directory the folder is now.
  if (listing.files.length === 0 && listing.notRead.length === 0 && (yield* onDisk(root, () => othersFirst)(isEmptyInstead(root)))) {
    return yield* new Unreadable({ code: emptyInstead, reason: "An empty folder is at its place." })
  }
  // It may ask the disks of the other folders too.
  const folderId = yield* onDisk(root, () => othersFirst)(folders.folderAt(root)).pipe(Effect.provideService(Caller, caller))
  if (asked.entered !== undefined) yield* asked.entered
  const files = store.run(Queries.filesIn, folderId)
  const live = new Map(files.filter((file) => !file.gone).map((file) => [file.id, file]))
  const passOp = new Intake(folderId, caller.run)
  const verified = new Map<string, Intake>()
  const attempts = new Map<string, Intake>()

  // Each file's content: the one the server remembers reading from it, or the bytes read into
  // the blob store now. A file that isn't settled has none yet.
  const remembered = yield* watched.inFolder(folderId)
  // The files whose content is known, each as the server is to remember it, and how many of
  // them were read, by the reason.
  const known: Array<Found> = []
  const readFor = { NotRemembered: 0, LooksDifferent: 0, ReadTooSoon: 0, NoBlob: 0 }
  const notYet = (path: string, writtenAt: number) => ({ entries: [], notRead: [], notSettled: [{ path, writtenAt, isUnread: true }] })
  const read = yield* Effect.forEach(
    listing.files,
    Effect.fnUntraced(function*(found) {
      // It was written to a moment ago: a program may be in the middle of writing it.
      const writtenAt = Look.writtenAt(found.look)
      if (started - writtenAt < settleMillis) return notYet(found.path, writtenAt)
      const was = remembered.get(found.path)
      const why = whyRead(was, found.look)
      // What the server remembers of a file is of no use when the blob store lacks the bytes.
      // A remembered file may be gone, moved, or have a different version
      // in the Lake. Only a fully unchanged placement can skip verification.
      const prior = was && live.get(was.fileId)
      const trusted = was !== undefined && why === undefined && was.born === found.born && prior?.path === found.path &&
        prior.version?.contentId === was.contentId && (yield* blobs.has(was.contentId)) ? was : undefined
      const op = new Intake(folderId, caller.run)
      attempts.set(found.path, op)
      const content = trusted !== undefined
        ? { contentId: trusted.contentId, size: found.size }
        : yield* onDisk(root, () => saving.has(op.stage) ? slowSave : slowRead)(Effect.scoped(Effect.gen(function*() {
          const giveWay = yield* GiveWay
          const context = yield* Effect.context<never>()
          // The wait between two parts ends with the read it is a part of.
          const ended = yield* Effect.acquireRelease(Effect.sync(() => new AbortController()), (read) => Effect.sync(() => read.abort()))
          op.between = () => Effect.runPromiseWith(context)(giveWay, { signal: ended.signal })
          return yield* blobs.put(`${root}/${found.path}`, found.look, op)
        })))
      if (trusted === undefined) {
        if (asked.copied !== undefined) yield* asked.copied(found.path)
        readFor[why ?? "NoBlob"] += 1
        verified.set(found.path, op)
      }
      // A file that wasn't read now keeps the time of the pass that read it.
      known.push({
        path: found.path,
        look: found.look,
        born: found.born,
        contentId: content.contentId,
        readAt: trusted?.readAt ?? started
      })
      const version = { ...content, modifiedAt: found.modifiedAt }
      return { entries: [{ path: found.path, version }], notRead: [], notSettled: [] }
    }, (effect, found) =>
      effect.pipe(
        // It changed after it was listed, or while its bytes were copied, and the copy was
        // dropped. That was during this pass, whatever its times say: a file put in its place by a
        // rename keeps the times it had.
        Effect.tapError((error) => Effect.sync(() => attempts.get(found.path)?.log(
          error._tag === "Changed" ? "SOURCE_CHANGED" : storageCode(error.code)
        ))),
        Effect.catchTag("Changed", (changed) =>
          Effect.succeed(notYet(found.path, Math.max(Look.writtenAt(changed.now), started)))),
        // An unreadable source hides one path. A failed destination must
        // stop the entire pass and enter the delayed retry loop. The step
        // `source` reads nothing but the file. The steps after it read it
        // too, so when one of them fails the file is looked at once more.
        Effect.catchTag("Unreadable", Effect.fnUntraced(function*(error) {
          const stage = attempts.get(found.path)?.stage
          const wrong = stage === "source"
            ? error
            : error.store === undefined
            ? yield* onDisk(root)(sourceFault(`${root}/${found.path}`))
            : undefined
          if (wrong === undefined) {
            return yield* new Unreadable({
              ...ofStorage(error), ...(stage === "before_copy" ? {} : { path: found.path, size: found.size })
            })
          }
          if (wrong.code === "ENOENT") {
            // It went away meanwhile, which the next pass judges, unless the whole folder did.
            yield* onDisk(root)(attempt(() => nodeFs.stat(root)))
            return notYet(found.path, started)
          }
          return { entries: [], notRead: [{ path: found.path, reason: whyNot(wrong.code), kind: "file" as const }], notSettled: [] }
        }))
      )),
    { concurrency: readsAtOnce }
  )
  const entries = read.flatMap((file) => file.entries)
  const notRead: Array<NotRead> = [...listing.notRead, ...read.flatMap((file) => file.notRead)]
  const beingWritten = read.flatMap((file) => file.notSettled)
  // What isn't settled is hidden from the comparison, as what couldn't be read is.
  const hidden = [
    ...notRead.map(({ kind, path }) => ({ path, directory: kind === "folder" })),
    ...beingWritten.map(({ path }) => ({ path, directory: false }))
  ]

  const reads = reasons.flatMap(([why, words]) => readFor[why] > 0 ? [`${readFor[why]} ${words}`] : [])
  if (reads.length > 0) {
    const all = Object.values(readFor).reduce((sum, count) => sum + count, 0)
    yield* Effect.logInfo(`Folder watch: read ${all} ${all === 1 ? "file" : "files"}: ${reads.join(", ")}.`)
  }

  const pathOf = new Map(files.map((file) => [file.id, file.path]))
  const done = { Record: 0, NewPlacement: 0, NewVersion: 0, MarkGone: 0 }
  const { early, left, moves, changes: found } = yield* onDisk(root)(
    compare(root, files, listing.files, entries, hidden, started, startedAt, asked)
  )
  const changes = [...moves, ...found]
  const madeFirst = new Set(moves)
  const contentAt = new Map(entries.map((entry) => [entry.path, entry.version.contentId]))
  const confirm = Effect.fnUntraced(function*(path: string, phase: "plan" | "commit" | "cache") {
    const op = verified.get(path)
    const id = contentAt.get(path)
    if (!op || !id) return yield* checked(passOp, failure("FINAL_MISMATCH"))
    yield* checked(op, blobs.confirm(op, id))
    op.stage = phase
    op.log()
  })
  // MarkGone may be first. Check every newly verified entry before
  // committing anything, even if it has waited for other copies.
  passOp.stage = "plan"
  yield* checked(passOp, blobs.guard)
  for (const path of verified.keys()) yield* confirm(path, "plan")

  const contents = catchUpRenames ? new Map(files.map((file) => [file.id, file.version?.contentId])) : undefined
  const newVersions = catchUpRenames ? new Set(changes.flatMap((change) => change._tag === "NewVersion" ? [change.id] : [])) : undefined
  // The step of a pass in which its Lake changes are made and each started version is handed to the pipeline. The
  // view of the pipeline reads these two counters (SPEC-030): while a pass has started and not handed off, a version it
  // committed may not have reached the pipeline's intake yet. The second counter rises however the step ends.
  const counters = yield* PassCounters
  // Raising the first counter and registering the release that raises the second are one uninterruptible step, so the
  // first is never raised without the second.
  yield* Effect.acquireUseRelease(
    Effect.sync(() => { counters.passesStarted += 1 }),
    () => Effect.gen(function*() {
    // The files whose move was refused: they are not where their new bytes are.
    const refused = new Set<string>()
    for (const next of changes) {
      if ("id" in next && refused.has(next.id)) continue
      if (next._tag === "MarkGone" || madeFirst.has(next)) {
        // No bytes are taken: the file there may have others by now, which are its next version.
        passOp.stage = next._tag === "MarkGone" ? "gone" : "commit"
        yield* checked(passOp, blobs.guard)
      } else {
        yield* confirm(next._tag === "NewVersion" ? pathOf.get(next.id) ?? "" : next.path, "commit")
      }
      yield* change(folderId, next).pipe(
        reportingStoreErrors(store, { via: "watch", tool: "folder_watch", operation: operationOf[next._tag] }),
        Effect.provideService(Caller, caller),
        Effect.matchEffect({
          onSuccess: (outcome) => {
            done[next._tag] += 1
            if (next._tag === "NewPlacement") {
              const before = pathOf.get(next.id)
              pathOf.set(next.id, next.path)
              const catchingUp = catchUpRenames === true || catchUpRenames?.has(next.path)
              const contentId = catchingUp ? contents?.get(next.id) : undefined
              const hint = hintOfName(next.path)
              // Startup reconciliation may already have seen the Lake's old name. Offer the current name of a
              // file renamed while the server was off, even if the first pass had to leave it until it settled.
              // A saved new version has its own hand-off below.
              if (contentId !== undefined && !newVersions?.has(next.id) && hint !== undefined && hint !== hintOfName(before ?? "")) {
                return handoff(registrationFor(next.id, caller.run, contentId, next.path))
              }
              return Effect.void
            }
            if (!outcome?.versionStarted || !("version" in next)) return Effect.void
            const path = next._tag === "Record" ? next.path : pathOf.get(next.id) ?? ""
            return handoff(registrationFor(outcome.object.id, caller.run, next.version.contentId, path))
          },
          // An operation refused, for example a name it doesn't take. The file is listed, not skipped.
          onFailure: (refusal) => Effect.sync(() => {
            if ("id" in next) refused.add(next.id)
            const path = "path" in next ? next.path : pathOf.get(next.id) ?? next.id
            const isName = refusal._tag === "InvalidName" || refusal._tag === "InvalidValue"
            notRead.push({
              path,
              kind: isName ? "refused" : "file",
              reason: isName ? "The library doesn't take its name." : "The library didn't take the change.",
              refusal: refusal._tag
            })
          })
        })
      )
    }
    }),
    () => Effect.sync(() => { counters.passesHandedOff += 1 })
  )

  // After the changes, so the server never remembers a file the Lake doesn't have: a row is
  // written for a file the Lake now has at its path with the content found there, and removed
  // where the Lake has no file any more.
  const recorded = changes.length === 0 ? files : store.run(Queries.filesIn, folderId)
  const cache = toRemember(remembered, recorded, known)
  passOp.stage = "cache"
  yield* checked(passOp, blobs.guard)
  for (const entry of cache.write) yield* confirm(entry.path, "cache")
  yield* watched.remember(folderId, cache)

  return {
    inFolder: entries.length,
    recorded: done.Record,
    moved: done.NewPlacement,
    newVersions: done.NewVersion,
    gone: done.MarkGone,
    notRead: notRead.sort(byPath),
    notSettled: [...beingWritten, ...early].sort(byPath),
    left: left.sort(byPath)
  }
})

// One pass that no other follows. It has nothing to wait for, so it believes every file it misses.
export const pass = (root: string, settle: Duration.Input) => passOver(root, { settle, quiet: Duration.zero })

const changed = (result: PassResult) => result.recorded + result.moved + result.newVersions + result.gone > 0

const summary = (result: PassResult) =>
  `Folder watch: ${result.inFolder} files in the folder; ${result.recorded} new, ${result.moved} moved or back, ` +
  `${result.newVersions} new versions, ${result.gone} gone, ${result.notRead.length} not read, ` +
  `${result.notSettled.length} written too recently to record yet.`

// A file whose time is ahead of the server's clock is looked at again after this long, in case
// the clock has been put right meanwhile.
const longestWait = Duration.minutes(1)

// How long from `now`, in milliseconds since 1970, until the folder watch gives itself a reason
// for a pass, for the files a pass left. None when the pass left no file.
//
// The pass is due when the first of those files is old enough to be settled, if nothing writes
// to it again, and those saved together with it are too: the files written within `quiet` of it.
// A pass for the first alone would leave the others to a pass that can't follow it sooner than
// `quiet`. A file that the pass before left too (`leftBefore`) isn't waited for in this way: it
// is being written slowly, and every write to it would put the others off.
//
// The reason comes `quiet` before the pass is due, because a pass follows its last reason by
// `quiet`: so that pass too waits for the folder to be quiet, and comes just when it is due if
// the folder is quiet until then.
export const untilReason = (
  notSettled: ReadonlyArray<NotSettled>,
  leftBefore: (path: string) => boolean,
  times: { readonly quiet: Duration.Duration; readonly settle: Duration.Duration },
  now: number
): Option.Option<Duration.Duration> => {
  if (notSettled.length === 0) return Option.none()
  const quiet = Duration.toMillis(times.quiet)
  const first = notSettled.reduce((earliest, file) => Math.min(earliest, file.writtenAt), Infinity)
  const last = notSettled.reduce(
    (latest, file) => file.writtenAt <= first + quiet && !leftBefore(file.path) ? Math.max(latest, file.writtenAt) : latest,
    first
  )
  // One millisecond more, because `writtenAt` is rounded down.
  const due = last + Duration.toMillis(times.settle) + 1
  return Option.some(Duration.millis(Math.min(Math.max(due - quiet - now, 0), Duration.toMillis(longestWait))))
}

// How long after a pass that left no file the folder watch gives itself a reason for the next, though
// nothing was reported: `recheck`, and longer where a pass is long, so that looking at a folder
// that doesn't change takes about a hundredth of the time, but never longer than ten times
// `recheck`. A pass that changed something took longer than looking does (`took` is then left out).
export const untilRecheck = (recheck: Duration.Duration, took?: Duration.Duration): Duration.Duration =>
  took === undefined
    ? recheck
    : Duration.clamp(Duration.times(took, 100), { minimum: recheck, maximum: Duration.times(recheck, 10) })

// How many files, for a line of the log.
const files = (count: number) => `${count} ${count === 1 ? "file" : "files"}`

export interface Options {
  // How long the folder has to be quiet before a pass. One change to the folder is often several
  // to the file system, such as a file deleted and written again, and a pass in the middle would
  // take the first for the whole: it would mark that file as gone. 2 seconds when left out.
  readonly quiet?: Duration.Input | undefined
  // How long nothing must have written to a file before a pass records it (see `pass`). It has to
  // be longer than the pauses of a program that writes a file in parts, and it is how long a
  // saved file takes to show in the Lake. 5 seconds when left out.
  readonly settle?: Duration.Input | undefined
  // How long the watch waits after a failed pass before it tries again. The tests shorten it. 1 minute when left out.
  readonly retry?: Duration.Input | undefined
  // How long after a pass the watch looks again though the file system reported nothing (`untilRecheck`), or reports so
  // much that the folder is never quiet: how long a change can go unseen. 1 minute when left out, and up to 10 for a
  // folder with very many files, or when the pass waited for its turn because other folders were being read.
  readonly recheck?: Duration.Input | undefined
}

// The class of a defect, for a sentence that must name no message: its `_tag`, else its `name`, else `unknown`; a name that isn't a plain identifier is no class.
const className = /^[A-Za-z_][A-Za-z0-9_]{0,63}$/
export const classOf = (defect: unknown): string => {
  if (typeof defect === "object" && defect !== null) {
    const { _tag, name } = defect as { readonly _tag?: unknown; readonly name?: unknown }
    for (const each of [_tag, name]) {
      if (typeof each === "string" && className.test(each)) return each
    }
  }
  return "unknown"
}

// The class of the first defect in a cause; `interrupted` for a cause that holds only an inner interruption, `unknown`
// when it has none.
export const classOfCause = (cause: Cause.Cause<unknown>): string => {
  const defect = Cause.findDefect(cause)
  if (Result.isSuccess(defect)) return classOf(defect.success)
  return Cause.hasInterrupts(cause) ? "interrupted" : "unknown"
}

class Pending extends Schema.TaggedError<Pending, { readonly brand: unique symbol }>()("WatchPending", {
  message: Schema.String,
  fault: Fault
}) {}

// A person asked for a look at the folder now (FolderWatches.ts). It ends the wait before the next pass, and cuts none that
// runs. `isWanted` holds until a pass begins, so asking many times during one brings one more.
export interface Press {
  isWanted: boolean
  readonly signal: Queue.Queue<void>
}

// What a watch tells whoever started it, so the web app can show how a folder is doing
// (FolderWatches.ts).
export interface Report {
  readonly folderId: string
  readonly pending: boolean
  // A reading of the folder begins, or is put off by an update. It ends with `passed` or `failed`.
  readonly looking?: ((isLooking: boolean) => Effect.Effect<void>) | undefined
  // The reading has got past what `failed` told last, though it isn't over yet.
  readonly over?: Effect.Effect<void> | undefined
  // A pass was made, at `at` in milliseconds since 1970.
  readonly passed: (result: PassResult, at: number) => Effect.Effect<void>
  // No pass could be made over the folder, and why, in words for the log and for the web app and MCP (FolderFaults.ts). The
  // watch tries again in a minute.
  readonly failed: (reason: string, fault: Fault) => Effect.Effect<void>
  // What holds the watch up now, though it goes on by itself. Null when nothing does any more.
  readonly held?: ((reason: string | null) => Effect.Effect<void>) | undefined
  // The first pass that succeeded after a pass that died with a defect: the folder's versions are offered to the pipeline again.
  readonly recovered?: Effect.Effect<void> | undefined
  readonly press?: Press | undefined
}

// Watches the folder at `root`, its real path, until it is interrupted: a pass now, another after
// every change in the folder, and another when none came for a while.
export const watch = (root: string, options: Options = {}, report?: Report, resumed = false) =>
  Effect.gen(function*() {
    const fs = yield* FileSystem.FileSystem
    const path = yield* Path.Path

    const redact = !!(yield* CurrentWorkspace).checkInput
    const quiet = Duration.fromInputUnsafe(options.quiet ?? Duration.seconds(2))
    const settle = Duration.fromInputUnsafe(options.settle ?? Duration.seconds(5))
    const retry = Duration.fromInputUnsafe(options.retry ?? Duration.minutes(1))
    const recheck = Duration.fromInputUnsafe(options.recheck ?? Duration.minutes(1))
    const store = yield* LakeStore
    // Whether the last failed pass died with a defect, and no pass has succeeded since.
    const afterDefect = yield* Ref.make(false)

    // The first pass always reports. A later one reports when it changed something, or when what
    // it couldn't read is no longer the same.
    const reported = yield* Ref.make<string | undefined>(undefined)
    // The files the last pass left because they weren't settled: when each was last written to,
    // and whether the log has named it.
    const waiting = yield* Ref.make<ReadonlyMap<string, { readonly writtenAt: number; readonly named: boolean }>>(new Map())
    // A resumed watch catches up on renames. Keep the paths its first pass had to leave until they settle.
    const catchUpRenames = yield* Ref.make<true | ReadonlySet<string> | undefined>(resumed ? true : undefined)
    // The files the last pass left because they were away from their place. They are kept over a pass
    // that fails and one that an update puts off, and lost when the watch stops: the file is then
    // missed anew, and one that moved and was written to meanwhile is a new file.
    const left = yield* Ref.make<ReadonlyArray<Away>>([])
    // How long after the last pass the folder watch gives itself a reason for the next: for the
    // files that pass left, or to look for a change that was never reported. Only the latest pass's
    // answer counts.
    const again = yield* Queue.sliding<Duration.Duration>(1)
    // How many passes were made or put off, and how long after the last of them the next one comes
    // though the folder is never quiet. `after` is the count it was asked for at: it isn't made
    // when another came first.
    let passes = 0
    const late = yield* Queue.sliding<{ readonly wait: Duration.Duration; readonly after: number }>(1)
    const askAgain = (wait: Duration.Duration, atLatest: Duration.Duration) =>
      Effect.andThen(
        Queue.offer(again, wait),
        // Later than the pass that comes `quiet` after its reason in a folder that is quiet.
        Queue.offer(late, { wait: Duration.sum(atLatest, Duration.times(quiet, 2)), after: ++passes })
      )
    const folderId = report?.folderId ?? "-"
    // What the log last said of the check before a pass. It says the same again only for a pass that a report brought.
    let said: Said | undefined
    let isReported = false
    // Why no pass can be made. The log says the same again only after a pass, because the watch finds out the same every minute.
    let lacked: string | undefined
    // Whether the reading that runs has found the folder, the storage and the list in order, and whether what was wrong at the
    // last try was one of them: that is over then. What came later is over once the file it came at is copied. So a fault that
    // lasts is told all the time, and one that was put right only until the reading is past it.
    let hasEntered = false
    let wrong = report?.pending === true ? { isEarly: true, file: undefined as string | undefined } : undefined
    const over = Effect.suspend(() => {
      wrong = undefined
      return report?.over ?? Effect.void
    })
    const entered = Effect.suspend(() => {
      hasEntered = true
      return wrong?.isEarly === true ? over : Effect.void
    })
    const copied = (path: string) => Effect.suspend(() => wrong?.file === path ? over : Effect.void)
    const failed = (reason: string, fault: Fault) => Effect.suspend(() => {
      wrong = { isEarly: !hasEntered, file: fault.file?.path }
      return report === undefined ? Effect.void : report.failed(reason, fault)
    })
    const lacks = Effect.fnUntraced(function*(reason: string, fault: Fault, next: string) {
      if (reason !== lacked) {
        yield* Effect.logWarning(
          `Folder watch made no pass over the watched folder: ${redact ? "Folder unavailable." : reason} ${next}`
        )
      }
      lacked = reason
      yield* failed(reason, fault)
    })
    // The wait before another try, which a person can end.
    const press = report?.press
    const pause = press === undefined ? Effect.sleep(retry) : Effect.raceFirst(
      Effect.sleep(retry),
      Effect.gen(function*() { while (!press.isWanted) yield* Queue.take(press.signal) })
    )
    const looking = (isLooking: boolean) => report?.looking === undefined ? Effect.void : report.looking(isLooking)
    const begins = Effect.suspend(() => {
      if (press !== undefined) press.isWanted = false
      hasEntered = false
      return looking(true)
    })
    // What holds the watch up now, though it goes on by itself (FolderWatchAccess.ts), what did since the last pass, and what
    // the log has said of it. The log says a reason again only after a pass that it didn't hold up: a slow disk holds up every
    // pass.
    const holds: Array<string> = []
    const heldSince = new Set<string>()
    const told = new Set<string>()
    let hasPassed = false
    const show = Effect.suspend(() => report?.held === undefined ? Effect.void : report.held(holds.at(-1) ?? null))
    const isHeldUp = Effect.fnUntraced(function*(reason: string) {
      holds.push(reason)
      heldSince.add(reason)
      if (!told.has(reason)) {
        told.add(reason)
        const words = redact ? "Folder unavailable." : reason
        yield* Effect.logWarning(reason === notOpened
          ? `Folder watch made no pass over the watched folder: ${words} The watch goes on by itself once it opens.`
          : `Folder watch is held up: ${words} It goes on by itself.`)
      }
      yield* show
    })
    const heldUp = (reason: string) =>
      Effect.acquireUseRelease(isHeldUp(reason), () => Effect.never, () =>
        Effect.andThen(Effect.sync(() => { holds.splice(holds.indexOf(reason), 1) }), show))
    // A folder that doesn't open is waited for: first the folder itself, then the folders in it, which macOS asks about apart.
    const noAnswer = () => hasPassed ? stopped : notOpened
    const opened = Effect.gen(function*() {
      const { ask } = yield* FolderAccess
      yield* patiently(ask(root, 1), Effect.sync(noAnswer))
      yield* show
      yield* patiently(ask(root), Effect.succeed(slowWalk))
      yield* findDisk(root)
    })
    const guard = Effect.fnUntraced(function*(step: "watch" | "scan") {
      const check = yield* onDisk(root)(checkStorage(root, folderId, step, step === "scan" && !isReported ? said : undefined))
      if (step === "scan") {
        said = check.said
        isReported = false
      }
      if (check.problem !== null) return yield* new Pending({ message: check.problem, fault: check.fault ?? fault("app_error") })
      return check.run
    })
    const look = Effect.fnUntraced(function*(native: { readonly failed: boolean }) {
      // Debounce can flush its last event when the native stream fails.
      // Drop that event, including a failure during storage resolution.
      if (native.failed) return
      yield* begins
      if (!updatePaused()) yield* opened
      if (updatePaused()) {
        yield* looking(false)
        // SPEC-324, B5: while an update closes the app no pass is made and no file is read; the pass comes again soon after.
        yield* askAgain(Duration.seconds(5), Duration.seconds(5))
        return
      }
      const run = yield* guard("scan")
      if (native.failed) return
      const catchingUp = yield* Ref.get(catchUpRenames)
      const [took, result] = yield* Effect.timed(passOver(root, {
        settle,
        quiet,
        left: yield* Ref.get(left),
        catchUpRenames: catchingUp,
        run,
        folderId,
        entered,
        copied
      }))
      yield* Ref.set(left, result.left)
      if (catchingUp !== undefined) {
        const waiting = [...result.notSettled, ...result.left].map(({ path }) => path)
        const remaining = new Set(waiting.filter((path) => catchingUp === true || catchingUp.has(path)))
        yield* Ref.set(catchUpRenames, remaining.size === 0 ? undefined : remaining)
      }
      const notRead = JSON.stringify(result.notRead)
      const before = yield* Ref.getAndSet(reported, notRead)
      if (changed(result) || before !== notRead) {
        yield* Effect.logInfo(summary(result))
        // The log names no file: how many there are, for each reason. The folder's page names the first of them (FolderWatches.ts, `states`).
        const reasons = new Map<string, number>()
        for (const { reason, refusal } of result.notRead) {
          const why = refusal === undefined ? reason : `${reason} (${refusal})`
          reasons.set(why, (reasons.get(why) ?? 0) + 1)
        }
        for (const [reason, count] of reasons) yield* Effect.logWarning(`Folder watch: ${count} not read: ${reason}`)
      }

      // A file that isn't settled is no fault, and most are a save of a moment ago that the next
      // pass records: the log doesn't count those. It counts a file once, as information, when a
      // second pass leaves it and it was written to in between: that one is being written slowly,
      // and someone may wonder why the Lake doesn't have it yet. A file written at a time ahead of
      // the server's clock is a fault of the clock, and waits until the clock has passed that
      // time: the log warns of it once.
      const now = yield* Clock.currentTimeMillis
      lacked = undefined
      hasPassed = true
      for (const reason of told) if (!heldSince.has(reason)) told.delete(reason)
      heldSince.clear()
      wrong = undefined
      // A file that waits for the clock isn't taken in soon, and is told like one that couldn't be read.
      const isAhead = ({ writtenAt }: NotSettled) => writtenAt > now + Duration.toMillis(settle)
      if (report !== undefined) {
        yield* report.passed({
          ...result,
          notRead: [...result.notRead, ...result.notSettled.filter(isAhead).map(({ path }) => ({ path, kind: "file" as const, reason: datedAhead }))]
            .sort(byPath),
          notSettled: result.notSettled.filter((file) => !isAhead(file))
        }, now)
      }
      if (yield* Ref.getAndSet(afterDefect, false)) {
        // Beside the watch, as its child (a stop interrupts it), and not waited for: a slow or retried lookup never holds the passes.
        if (report?.recovered !== undefined) yield* Effect.forkChild(report.recovered)
      }
      const waited = yield* Ref.get(waiting)
      const waits = new Map<string, { readonly writtenAt: number; readonly named: boolean }>()
      const written: Array<string> = []
      const ahead: Array<string> = []
      for (const file of result.notSettled) {
        const { path, writtenAt } = file
        const was = waited.get(path)
        const named = was?.named === true
        const isWritten = was !== undefined && was.writtenAt !== writtenAt
        if (!named && isAhead(file)) ahead.push(path)
        else if (!named && isWritten) written.push(path)
        waits.set(path, { writtenAt, named: named || isAhead(file) || isWritten })
      }
      yield* Ref.set(waiting, waits)
      const once = `once nothing has written to it for ${Duration.toSeconds(settle)} seconds`
      if (written.length > 0) {
        yield* Effect.logInfo(`Folder watch: ${files(written.length)} still being written. A file is recorded ${once}.`)
      }
      if (ahead.length > 0) {
        yield* Effect.logWarning(
          `Folder watch: ${files(ahead.length)} last written at a time that is ahead of the server's clock. ` +
            `A file is recorded ${once}, by the server's clock.`
        )
      }

      const unasked = untilRecheck(recheck, changed(result) ? undefined : took)
      yield* askAgain(
        // A pass comes `quiet` after its reason, and that is when a file that was away can be believed.
        result.left.length > 0
          ? Duration.millis(1)
          : Option.getOrElse(untilReason(result.notSettled, (path) => waited.has(path), { quiet, settle }, now), () => unasked),
        unasked
      )
    })

    // Whether a change is to something the listing leaves out (FolderListing.ts).
    const leftOut = (changed: string) => changed.split(path.sep).some((name) => name.startsWith("."))
    // Every pass gives one more reason for a pass, as a report from the file system is one: a write
    // that has ended may bring no report (see `untilReason`), and any report can be lost.
    const retries = Stream.fromQueue(again).pipe(
      Stream.switchMap((wait) => Stream.fromEffect(Effect.sleep(wait)))
    )
    // Until the next pass, the files the last one left are looked for, a few times in `quiet`, and less
    // often when there are so many that it would take more than about a tenth of the time.
    const lookForLeft = Effect.gen(function*() {
      const those = yield* Ref.get(left)
      if (those.length === 0) return yield* Effect.never
      const [took, still] = yield* onDisk(root)(Effect.timed(stillAway(root, those)))
      // Not when a pass has just left others.
      yield* Ref.update(left, (now) => now === those ? still : now)
      return yield* Effect.sleep(Duration.max(Duration.times(quiet, 1 / 8), Duration.times(took, 10)))
    }).pipe(Effect.forever)
    const overdue = Stream.fromQueue(late).pipe(
      Stream.switchMap(({ after, wait }) =>
        Stream.fromEffect(Effect.timeoutOrElse(lookForLeft, { duration: wait, orElse: () => Effect.succeed(after) }))
      )
    )
    // Watching starts together with the first pass, so a change during that pass brings another.
    const watching = Effect.gen(function*() {
      yield* begins
      yield* opened
      const run = yield* guard("watch")
      // Starting the native watch opens the folder on the thread that serves everything. So the server first opens it as it
      // reads files, on another thread, and a refusal says why.
      yield* onDisk(root, noAnswer)(attempt(async () => (await nodeFs.opendir(root)).close()))
      const native = { failed: false }
      yield* askAgain(Duration.zero, recheck)
      // Some backends throw on opening, others fail their stream. Keep both
      // inside the retry loop and never log a platform error's path or message.
      yield* Stream.suspend(() => fs.watch(root, { recursive: true })).pipe(
        Stream.catchCause((cause) => {
          native.failed = true
          const error = Cause.findErrorOption(cause)
          const name = Option.isSome(error) ? "PlatformError" : classOfCause(cause)
          const errorClass = ["PlatformError", "Error", "TypeError", "RangeError", "interrupted"].includes(name) ? name : "unknown"
          pipelineTrace("FolderWatch", "WATCH_NATIVE_FAILED", {
            folder_id: folderId, operation_id: run, phase: "pass", step: "watch",
            outcome: "failed", state: "pending", error_class: errorClass
          })
          return Stream.fail(new Pending({ message: `The server can't watch this folder (${errorClass}).`, fault: fault("app_error") }))
        }),
        Stream.filter((event) => !leftOut(event.path)),
        Stream.map(() => { isReported = true }),
        Stream.merge(retries),
        Stream.debounce(quiet),
        Stream.merge(overdue),
        Stream.merge(press === undefined ? Stream.empty : Stream.map(Stream.fromQueue(press.signal), () => "pressed" as const)),
        Stream.runForEach((after) =>
          (after === "pressed" ? press?.isWanted === true : after === undefined || after === passes) ? look(native) : Effect.void)
      )
    })
    // A pass that failed, whatever the cause, is a failed pass: a typed failure says why itself, a defect (a store error
    // included, which `reportingStoreErrors` logs and raises again) is told in words that carry no message. A stop of the
    // watch is no failure: it ends the loop and reaches no handler.
    const why = (cause: Cause.Cause<unknown>): string => {
      const error = Cause.findErrorOption(cause)
      if (Option.isSome(error)) {
        const typed = error.value as { readonly _tag?: string; readonly reason?: string; readonly message?: string }
        return typed._tag === "Unreadable" ? typed.reason ?? "" : typed.message ?? ""
      }
      return store.isStopped()
        ? "The Lake store of this workspace has stopped; the server must be restarted."
        : `An error inside the server stopped the pass (${classOfCause(cause)}).`
    }
    // A cause that reaches this handler is a failed pass whatever it holds: a defect, and an inner interruption (class
    // `interrupted`) too. A real stop of the watch's own fiber skips every recovery handler and reaches none.
    if (report?.pending) yield* pause
    yield* watching.pipe(
      Effect.catchCause((cause) => {
        const failure = Cause.findErrorOption(cause)
        if (Option.isSome(failure) && failure.value instanceof Pending) {
          return lacks(failure.value.message, failure.value.fault, "It tries again in a minute.")
        }
        const reason = redact ? "Folder unavailable." : why(cause)
        const typed = Option.isSome(failure)
        const error = Option.isSome(failure) && failure.value instanceof Unreadable ? failure.value : undefined
        const told = error !== undefined ? faultOf(error) : fault(store.isStopped() ? "library_stopped" : "app_error")
        // The words for a fault of the storage send whoever reads them here for the rest.
        const code = error?.store === "files" ? ` (${error.code})` : ""
        return Effect.logWarning(
          `Folder watch made no pass over the watched folder: ${(redact ? undefined : error?.logged) ?? reason}${code} It tries again in a minute.`
        ).pipe(
          Effect.andThen(typed ? Effect.void : Ref.set(afterDefect, true)),
          Effect.andThen(failed(reason, told))
        )
      }),
      Effect.andThen(pause),
      Effect.forever,
      Effect.asVoid,
      Effect.provideService(HeldUp, heldUp)
    )
  })
