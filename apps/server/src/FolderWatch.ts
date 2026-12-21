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
// A pass records a file only once it is settled: nothing has written to it for a while, and
// nothing changed it while its bytes were copied. A file that was written to a moment ago may be
// half-written, as a download is while it runs: while a program writes through one open file,
// the file system reports nothing, so the folder looks quiet. The pass leaves such a file as the
// Lake has it, and asks for another pass for when the file is old enough: a write that has ended
// may bring no further report from the file system.
import { Caller, owner } from "@knowledge-os/lake/Caller"
import { LakeStore } from "@knowledge-os/lake/LakeStore"
import {
  Files,
  type Lake
} from "@knowledge-os/lake/operations"
import * as Queries from "@knowledge-os/lake/queries"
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
  Schedule,
  Schema,
  Stream
} from "effect"
import { failure, type Guard, Intake, reason as storageCode } from "./Intake.ts"
import { BlobStore } from "./BlobStore.ts"
import * as FolderListing from "./FolderListing.ts"
import { CurrentWorkspace } from "./Workspace.ts"
import { checkStorage } from "./FolderWatchStorage.ts"
import { pipelineTrace } from "./PipelineProcess.ts"
import { updatePaused } from "./UpdatePause.ts"
import * as Look from "./Look.ts"
import * as Reconcile from "./Reconcile.ts"
import type { Registration } from "./PipelineQueue.ts"
import type { Unreadable } from "./Unreadable.ts"
import { type Found, type Reason, toRemember, WatchedFiles, whyRead } from "./WatchedFiles.ts"
import { WatchedFolders } from "./WatchedFolders.ts"
import { reportingStoreErrors } from "./LakeStoreError.ts"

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
  // What the pass couldn't read or couldn't record, each with the reason, in the order of their
  // paths. The Lake's files at these paths were left as they were.
  readonly notRead: ReadonlyArray<{ readonly path: string; readonly reason: string }>
  // The files that weren't settled, in the order of their paths, each with when it was last
  // written to, in milliseconds since 1970. The pass left them as the Lake has them: none is new
  // yet, none has a new version, and none is gone.
  readonly notSettled: ReadonlyArray<NotSettled>
}

export interface NotSettled {
  readonly path: string
  readonly writtenAt: number
}

// How many files are read into the blob store at a time.
const readsAtOnce = 4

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

// Why a pass read a file's bytes, in words for the log, each after the number of such files:
// the three reasons of WatchedFiles.ts, and bytes that the blob store no longer has.
const reasons: ReadonlyArray<readonly [Reason | "NoBlob", string]> = [
  ["NotRemembered", "with no record at that path"],
  ["LooksDifferent", "looking different from when last read"],
  ["ReadTooSoon", "whose change time was less than a second before the last read, or later than it"],
  ["NoBlob", "whose bytes the blob store lacks"]
]

// One pass over the folder at `root`, its real path. Fails, changing nothing, when the folder
// itself can't be read: an unplugged disk must not mark every file as gone. So it does when the
// server's list of watched folders can't be used (WatchedFolders.ts). The files the Lake
// has in other folders are left alone: the server no longer looks at those.
//
// A file is settled when nothing has written to it for `settle`: by the earlier of its change
// time and its modification time (Look.ts, `writtenAt`), and by the server's clock. So a file
// that was only renamed or moved a moment ago is settled, and is read at once. A file written at
// a time that is ahead of the clock isn't settled: the clock is wrong, or was.
//
// A settled file's bytes are read unless the server remembers reading them from a file that
// looked exactly as this one does (WatchedFiles.ts, `whyRead`). The log says in one line how
// many files the pass read, and why.
export const pass = Effect.fn("FolderWatch.pass")(function*(
  root: string,
  settle: Duration.Input,
  catchUpRenames?: true | ReadonlySet<string>,
  passRun?: string,
  boundFolder?: string
): Effect.fn.Return<
  PassResult,
  Unreadable,
  BlobStore | WatchedFolders | WatchedFiles | Lake | LakeStore | Crypto.Crypto
> {
  const blobs = yield* BlobStore
  const handoff = yield* PipelineHandoff
  const folders = yield* WatchedFolders
  const watched = yield* WatchedFiles
  const store = yield* LakeStore
  const crypto = yield* Crypto.Crypto
  // Before the folder is listed, so a file that changes during the pass is younger than this.
  const started = yield* Clock.currentTimeMillis
  const settleMillis = Duration.toMillis(Duration.fromInputUnsafe(settle))
  const listing = yield* FolderListing.list(root)
  // One run: every change of this pass carries its ID (Caller.ts), the folder's own recording
  // included, the first time the server watches it.
  const caller = { channel: "folder" as const, client: null, person: owner, run: passRun ?? (yield* crypto.randomUUIDv7().pipe(Effect.orDie)) }
  const checked = (op: Intake, guard: Guard) => Effect.tapError(guard, (error) =>
    Effect.sync(() => op.log(storageCode(error.code))))
  const initial = new Intake(boundFolder ?? "-", caller.run)
  initial.stage = "scan"
  yield* checked(initial, blobs.guard)
  const folderId = yield* folders.folderAt(root).pipe(Effect.provideService(Caller, caller))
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
  const notYet = (path: string, writtenAt: number) => ({ entries: [], notRead: [], notSettled: [{ path, writtenAt }] })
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
        : yield* blobs.put(`${root}/${found.path}`, found.look, op)
      if (trusted === undefined) {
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
        // stop the entire pass and enter the delayed retry loop.
        Effect.catchIf(() => attempts.get(found.path)?.stage === "source", (error) =>
          Effect.succeed({
            entries: [],
            notRead: [{ path: found.path, reason: error.reason, directory: false }],
            notSettled: []
          })
        )
      )),
    { concurrency: readsAtOnce }
  )
  const entries = read.flatMap((file) => file.entries)
  const notRead = [...listing.notRead, ...read.flatMap((file) => file.notRead)]
  // The listing is in the order of the paths, and so are these.
  const notSettled = read.flatMap((file) => file.notSettled)
  // What isn't settled is hidden from the comparison, as what couldn't be read is.
  const hidden = [...notRead, ...notSettled.map(({ path }) => ({ path, directory: false }))]

  const reads = reasons.flatMap(([why, words]) => readFor[why] > 0 ? [`${readFor[why]} ${words}`] : [])
  if (reads.length > 0) {
    const all = Object.values(readFor).reduce((sum, count) => sum + count, 0)
    yield* Effect.logInfo(`Folder watch: read ${all} ${all === 1 ? "file" : "files"}: ${reads.join(", ")}.`)
  }

  const pathOf = new Map(files.map((file) => [file.id, file.path]))
  const done = { Record: 0, NewPlacement: 0, NewVersion: 0, MarkGone: 0 }
  const changes = Reconcile.plan(files, entries, hidden)
  const byPath = new Map(entries.map((entry) => [entry.path, entry.version.contentId]))
  const confirm = Effect.fnUntraced(function*(path: string, phase: "plan" | "commit" | "cache") {
    const op = verified.get(path)
    const id = byPath.get(path)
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
    for (const next of changes) {
      if (next._tag === "MarkGone") {
        passOp.stage = "gone"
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
            const path = "path" in next ? next.path : pathOf.get(next.id) ?? next.id
            notRead.push({ path, reason: refusal.message, directory: false })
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
    notRead: notRead.map(({ path, reason }) => ({ path, reason })).sort((a, b) => a.path < b.path ? -1 : a.path > b.path ? 1 : 0),
    notSettled
  }
})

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

// The first few of the paths, for a line of the log.
const some = (paths: ReadonlyArray<string>) =>
  paths.slice(0, 3).map((path) => JSON.stringify(path)).join(", ") + (paths.length > 3 ? ` and ${paths.length - 3} more` : "")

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

class Pending extends Schema.TaggedError<Pending, { readonly brand: unique symbol }>()("WatchPending", { message: Schema.String }) {}

// What a watch tells whoever started it, so the web app can show how a folder is doing
// (FolderWatches.ts).
export interface Report {
  readonly folderId: string
  readonly pending: boolean
  // A pass was made, at `at` in milliseconds since 1970.
  readonly passed: (result: PassResult, at: number) => Effect.Effect<void>
  // No pass could be made over the folder, and why. The watch tries again in a minute.
  readonly failed: (reason: string) => Effect.Effect<void>
  // The first pass that succeeded after a pass that died with a defect: the folder's versions are offered to the pipeline again.
  readonly recovered?: Effect.Effect<void> | undefined
}

// Watches the folder at `root`, its real path, until it is interrupted: a pass now, and another
// after every change in the folder.
export const watch = (root: string, options: Options = {}, report?: Report, resumed = false) =>
  Effect.gen(function*() {
    const fs = yield* FileSystem.FileSystem
    const path = yield* Path.Path

    const redact = !!(yield* CurrentWorkspace).checkInput
    const quiet = Duration.fromInputUnsafe(options.quiet ?? Duration.seconds(2))
    const settle = Duration.fromInputUnsafe(options.settle ?? Duration.seconds(5))
    const retry = Duration.fromInputUnsafe(options.retry ?? Duration.minutes(1))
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
    // How long after the last pass the folder watch gives itself a reason for the next, for the
    // files that pass left, or none when it left no file. Only the latest pass's answer counts.
    const again = yield* Queue.sliding<Option.Option<Duration.Duration>>(1)
    const folderId = report?.folderId ?? "-"
    const guard = Effect.fnUntraced(function*(step: "watch" | "scan") {
      const check = yield* checkStorage(root, folderId, step)
      if (check.problem !== null) return yield* new Pending({ message: check.problem })
      return check.run
    })
    const look = Effect.fnUntraced(function*(native: { readonly failed: boolean }) {
      // Debounce can flush its last event when the native stream fails.
      // Drop that event, including a failure during storage resolution.
      if (native.failed) return
      if (updatePaused()) {
        // SPEC-324, B5: while an update closes the app the watched folder is not read; the pass comes again soon after.
        yield* Queue.offer(again, Option.some(Duration.seconds(5)))
        return
      }
      const run = yield* guard("scan")
      if (native.failed) return
      const catchingUp = yield* Ref.get(catchUpRenames)
      const result = yield* pass(root, settle, catchingUp, run, folderId)
      if (catchingUp !== undefined) {
        const remaining = new Set(result.notSettled.map(({ path }) => path).filter((path) => catchingUp === true || catchingUp.has(path)))
        yield* Ref.set(catchUpRenames, remaining.size === 0 ? undefined : remaining)
      }
      const notRead = JSON.stringify(result.notRead)
      const before = yield* Ref.getAndSet(reported, notRead)
      if (changed(result) || before !== notRead) {
        yield* Effect.logInfo(summary(result))
        for (const { path, reason } of result.notRead) {
          yield* Effect.logWarning(redact ? "Folder watch could not read an entry." : `Folder watch couldn't read ${JSON.stringify(path)}: ${reason}`)
        }
      }

      // A file that isn't settled is no fault, and most are a save of a moment ago that the next
      // pass records: the log doesn't name those. It names a file once, as information, when a
      // second pass leaves it and it was written to in between: that one is being written slowly,
      // and someone may wonder why the Lake doesn't have it yet. A file written at a time ahead of
      // the server's clock is a fault of the clock, and waits until the clock has passed that
      // time: the log warns of it once.
      const now = yield* Clock.currentTimeMillis
      if (report !== undefined) yield* report.passed(result, now)
      if (yield* Ref.getAndSet(afterDefect, false)) {
        // Beside the watch, as its child (a stop interrupts it), and not waited for: a slow or retried lookup never holds the passes.
        if (report?.recovered !== undefined) yield* Effect.forkChild(report.recovered)
      }
      const waited = yield* Ref.get(waiting)
      const waits = new Map<string, { readonly writtenAt: number; readonly named: boolean }>()
      const written: Array<string> = []
      const ahead: Array<string> = []
      for (const { path, writtenAt } of result.notSettled) {
        const was = waited.get(path)
        const named = was?.named === true
        const isAhead = writtenAt > now
        const isWritten = was !== undefined && was.writtenAt !== writtenAt
        if (!named && isAhead) ahead.push(path)
        else if (!named && isWritten) written.push(path)
        waits.set(path, { writtenAt, named: named || isAhead || isWritten })
      }
      yield* Ref.set(waiting, waits)
      const once = `once nothing has written to it for ${Duration.toSeconds(settle)} seconds`
      if (written.length > 0) {
        yield* Effect.logInfo(`Folder watch: still being written: ${redact ? written.length : some(written)}. A file is recorded ${once}.`)
      }
      if (ahead.length > 0) {
        yield* Effect.logWarning(
          `Folder watch: last written at a time that is ahead of the server's clock: ${redact ? ahead.length : some(ahead)}. ` +
            `A file is recorded ${once}, by the server's clock.`
        )
      }

      yield* Queue.offer(again, untilReason(result.notSettled, (path) => waited.has(path), { quiet, settle }, now))
    })

    // Whether a change is to something the listing leaves out (FolderListing.ts).
    const leftOut = (changed: string) => changed.split(path.sep).some((name) => name.startsWith("."))
    // A pass that left files gives one more reason for a pass, as a report from the file system
    // is one: a write that has ended may bring no report (see `untilReason`).
    const retries = Stream.fromQueue(again).pipe(
      Stream.switchMap(Option.match({
        onNone: () => Stream.empty,
        onSome: (wait) => Stream.fromEffect(Effect.sleep(wait))
      }))
    )
    // Watching starts together with the first pass, so a change during that pass brings another.
    const watching = Effect.gen(function*() {
      const run = yield* guard("watch")
      const native = { failed: false }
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
          return Stream.fail(new Pending({ message: `The server can't watch this folder (${errorClass}).` }))
        }),
        Stream.filter((event) => !leftOut(event.path)),
        Stream.as(undefined),
        Stream.merge(Stream.succeed(undefined)),
        Stream.merge(retries),
        Stream.debounce(quiet),
        Stream.runForEach(() => look(native))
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
    if (report?.pending) yield* Effect.sleep(retry)
    yield* watching.pipe(
      Effect.catchCause((cause) => {
        const failure = Cause.findErrorOption(cause)
        if (Option.isSome(failure) && failure.value instanceof Pending) {
          return report === undefined ? Effect.void : report.failed(failure.value.message)
        }
        const reason = redact ? "Folder unavailable." : why(cause)
        const typed = Option.isSome(Cause.findErrorOption(cause))
        return Effect.logWarning(
          `Folder watch made no pass over the watched folder: ${reason} It tries again in a minute.`
        ).pipe(
          Effect.andThen(typed ? Effect.void : Ref.set(afterDefect, true)),
          Effect.andThen(report === undefined ? Effect.void : report.failed(reason))
        )
      }),
      Effect.repeat(Schedule.spaced(retry))
    )
  })
