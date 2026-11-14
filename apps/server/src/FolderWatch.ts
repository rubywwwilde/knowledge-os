// The folder watch: keeps the Lake's files in step with one folder on the server's disk
// (docs/model.md, "Folder watch"). WATCH_DIR names the folder; while it is unset the server
// watches nothing.
//
// One pass lists the whole folder (FolderListing.ts), finds the folder's object in the Lake
// (WatchedFolders.ts), puts the bytes it hasn't seen into the blob store (BlobStore.ts), works
// out what changed among the files the Lake has in this folder (Reconcile.ts), and makes each
// change through the file operations of packages/lake, calling with the channel `folder`. The
// folder is only read, never written.
//
// The server makes a pass when it starts, so it catches up with what happened while it was down,
// and another after every change in the folder, once the folder has been quiet for a moment.
// Every pass is the same full comparison: what the file system reports about a change only says
// that it is time to look, so a report that is late, doubled or missing can't mislead it.
import { Caller, owner } from "@knowledge-os/lake/Caller"
import { LakeStore } from "@knowledge-os/lake/LakeStore"
import {
  type ChangeRefused,
  Files,
  type InvalidName,
  type InvalidValue,
  type Lake,
  type ObjectNotFound
} from "@knowledge-os/lake/operations"
import * as Queries from "@knowledge-os/lake/queries"
import { Config, Crypto, Duration, Effect, FileSystem, Layer, Option, Path, Ref, Schedule, Schema, Stream } from "effect"
import { BlobStore } from "./BlobStore.ts"
import * as DataDir from "./DataDir.ts"
import * as FolderListing from "./FolderListing.ts"
import { isInside } from "./Inside.ts"
import * as Reconcile from "./Reconcile.ts"
import type { Unreadable } from "./Unreadable.ts"
import { WatchedFolders } from "./WatchedFolders.ts"

export const watchDir = Config.option(Config.String("WATCH_DIR"))

// What one pass found and did.
export interface PassResult {
  // Files in the folder that were read.
  readonly inFolder: number
  readonly recorded: number
  // Moved, or back after being gone.
  readonly moved: number
  readonly newVersions: number
  readonly gone: number
  // What the pass couldn't read or couldn't record, each with the reason, in the order of their
  // paths. The Lake's files at these paths were left as they were.
  readonly notRead: ReadonlyArray<{ readonly path: string; readonly reason: string }>
}

// How many files are read into the blob store at a time.
const readsAtOnce = 4

// Makes one change to the files of the folder `folderId`.
const change = (
  folderId: string,
  change: Reconcile.Change
): Effect.Effect<unknown, ObjectNotFound | ChangeRefused | InvalidName | InvalidValue, Lake | Caller> => {
  switch (change._tag) {
    case "Record":
      return Files.record({ placement: { folderId, path: change.path }, version: change.version })
    case "NewPlacement":
      return Files.newPlacement({ id: change.id, placement: { folderId, path: change.path } })
    case "NewVersion":
      return Files.newVersion({ id: change.id, version: change.version })
    case "MarkGone":
      return Files.markGone({ id: change.id })
  }
}

// One pass over the folder at `root`, its real path. Fails, changing nothing, when the folder
// itself can't be read: an unplugged disk must not mark every file as gone. So it does when the
// server's list of watched folders can't be used (WatchedFolders.ts). The files the Lake
// has in other folders are left alone: the server no longer looks at those.
export const pass = Effect.fn("FolderWatch.pass")(function*(
  root: string
): Effect.fn.Return<PassResult, Unreadable, BlobStore | WatchedFolders | Lake | LakeStore | Crypto.Crypto> {
  const blobs = yield* BlobStore
  const folders = yield* WatchedFolders
  const store = yield* LakeStore
  const crypto = yield* Crypto.Crypto
  const listing = yield* FolderListing.list(root)
  // One run: every change of this pass carries its ID (Caller.ts), the folder's own recording
  // included, the first time the server watches it.
  const caller = { channel: "folder" as const, client: null, person: owner, run: yield* crypto.randomUUIDv7().pipe(Effect.orDie) }
  const folderId = yield* folders.folderAt(root).pipe(Effect.provideService(Caller, caller))
  const files = store.run(Queries.filesIn, folderId)

  // Each file's content: the one the Lake knows it has, or the bytes read into the blob store.
  const known = Reconcile.knownContent(files)
  const read = yield* Effect.forEach(
    listing.files,
    Effect.fnUntraced(function*(found) {
      const trusted = known(found)
      const content = trusted !== undefined && (yield* blobs.has(trusted))
        ? { contentId: trusted, size: found.size }
        : yield* blobs.put(`${root}/${found.path}`)
      const version = { ...content, modifiedAt: found.modifiedAt }
      return { entries: [{ path: found.path, version }], notRead: [] }
    }, (effect, found) =>
      Effect.catch(effect, (error) =>
        Effect.succeed({ entries: [], notRead: [{ path: found.path, reason: error.reason, directory: false }] }))),
    { concurrency: readsAtOnce }
  )
  const entries = read.flatMap((file) => file.entries)
  const notRead = [...listing.notRead, ...read.flatMap((file) => file.notRead)]

  const pathOf = new Map(files.map((file) => [file.id, file.path]))
  const done = { Record: 0, NewPlacement: 0, NewVersion: 0, MarkGone: 0 }
  for (const next of Reconcile.plan(files, entries, notRead)) {
    yield* change(folderId, next).pipe(
      Effect.provideService(Caller, caller),
      Effect.match({
        onSuccess: () => {
          done[next._tag] += 1
        },
        // An operation refused, for example a name it doesn't take. The file is listed, not skipped.
        onFailure: (refusal) => {
          const path = "path" in next ? next.path : pathOf.get(next.id) ?? next.id
          notRead.push({ path, reason: refusal.message, directory: false })
        }
      })
    )
  }

  return {
    inFolder: entries.length,
    recorded: done.Record,
    moved: done.NewPlacement,
    newVersions: done.NewVersion,
    gone: done.MarkGone,
    notRead: notRead.map(({ path, reason }) => ({ path, reason })).sort((a, b) => a.path < b.path ? -1 : a.path > b.path ? 1 : 0)
  }
})

const changed = (result: PassResult) => result.recorded + result.moved + result.newVersions + result.gone > 0

const summary = (result: PassResult) =>
  `Folder watch: ${result.inFolder} files in the folder; ${result.recorded} new, ${result.moved} moved or back, ` +
  `${result.newVersions} new versions, ${result.gone} gone, ${result.notRead.length} not read.`

// The server keeps its data in the folder it watches: it would take in its own files, and every
// pass would change the folder it has just read. It refuses to start, however the folder's path
// is spelled (Inside.ts).
export class DataInWatchedFolder extends Schema.TaggedError<DataInWatchedFolder>()("DataInWatchedFolder", {
  message: Schema.String
}) {}

export interface Options {
  // How long the folder has to be quiet after a change before the next pass. Saving one file
  // often takes several changes, and a pass in the middle would see a half-written file.
  readonly quiet?: Duration.Input | undefined
}

// Watches the folder at `directory` for as long as the layer lives.
export const layer = (directory: string, options: Options = {}) =>
  Layer.effectDiscard(Effect.gen(function*() {
    const fs = yield* FileSystem.FileSystem
    const path = yield* Path.Path
    const blobs = yield* BlobStore
    // A folder that isn't there yet, such as a disk not plugged in, keeps the path as given.
    const real = (directory: string) => fs.realPath(directory).pipe(Effect.orElseSucceed(() => path.resolve(directory)))
    const root = yield* real(directory)
    // The data directory first: by default the blob store is in it, and the message then names
    // the one the person set.
    for (const [name, kept] of [["data directory", yield* DataDir.dataDir], ["blob store", blobs.directory]] as const) {
      // A folder that isn't there yet holds nothing, and one the server can't reach it can't
      // read either. The question isn't asked again when such a folder turns up later.
      if (yield* isInside(kept, root).pipe(Effect.orElseSucceed(() => false))) {
        return yield* new DataInWatchedFolder({
          message: `The ${name} is inside the watched folder ${root}. Set WATCH_DIR to a folder that doesn't hold it.`
        })
      }
    }

    // The first pass always reports. A later one reports when it changed something, or when what
    // it couldn't read is no longer the same.
    const reported = yield* Ref.make<string | undefined>(undefined)
    const look = Effect.gen(function*() {
      const result = yield* pass(root)
      const notRead = JSON.stringify(result.notRead)
      const before = yield* Ref.getAndSet(reported, notRead)
      if (!changed(result) && before === notRead) return
      yield* Effect.logInfo(summary(result))
      for (const { path, reason } of result.notRead) {
        yield* Effect.logWarning(`Folder watch couldn't read ${JSON.stringify(path)}: ${reason}`)
      }
    })

    // Whether a change is to something the listing leaves out (FolderListing.ts).
    const leftOut = (changed: string) => changed.split(path.sep).some((name) => name.startsWith("."))
    // Watching starts together with the first pass, so a change during that pass brings another.
    const watching = fs.watch(root, { recursive: true }).pipe(
      Stream.filter((event) => !leftOut(event.path)),
      Stream.as(undefined),
      Stream.merge(Stream.succeed(undefined)),
      Stream.debounce(options.quiet ?? Duration.seconds(2)),
      Stream.runForEach(() => look)
    )
    yield* watching.pipe(
      Effect.catch((error) =>
        Effect.logWarning(
          `Folder watch made no pass over the watched folder ${root}: ${
            error._tag === "Unreadable" ? error.reason : error.message
          } It changed nothing, and tries again in a minute.`
        )
      ),
      Effect.repeat(Schedule.spaced(Duration.minutes(1))),
      Effect.forkScoped
    )
  }))

// The watch on WATCH_DIR, or none when it is unset.
export const layerConfig = Layer.unwrap(
  Effect.map(watchDir, Option.match({ onNone: () => Layer.empty, onSome: (directory) => layer(directory) }))
)
