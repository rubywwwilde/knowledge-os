// Which object of the Lake stands for which folder on this server's disk (docs/model.md,
// "Folder"). The Lake doesn't record where a folder is: that path is true on one machine only,
// and the history goes to every device and stays. So the server keeps the list itself, in a file
// beside its other data (DataDir.ts), and the folder watch asks it in every pass.
//
// The folder at a path is the first of these that fits:
//
// 1. A folder the server watched before that is the same directory on the disk, at this path or
//    another: it was renamed or moved, or its path is spelled differently now.
// 2. The folder the server watched at this path last, though another directory is there now. A
//    folder restored from a backup is one, and so is another folder put in its place: the two
//    look the same, so both are taken for the folder that was there.
// 3. Otherwise a new folder, which is recorded in the Lake.
//
// A folder copied or moved to another disk fits none of them. While a watched folder isn't at its
// place, a person who adds one is asked whether it is that folder (FolderWatches.ts), and `rebind`
// writes the answer down.
//
// "The same directory" is the same inode number and the same creation time. The device number
// is left out: it can change each time a removable disk is plugged in. The inode number alone
// isn't enough: the roots of two disks often share one. Where the file system gives no creation
// time, only the path tells. A folder copied or moved to another disk is another directory.
//
// Paths are compared as the file system spells them now, links followed and, on a volume that
// ignores case, in the case the directory has: a path a person wrote into the list by hand finds
// its folder however it is spelled.
//
// The list also says which of the folders the server was asked in the web app to watch
// (`asked`): the server watches those again when it starts (FolderWatches.ts).
//
// Several folders are watched at a time, and each pass reads and may write the list, so one
// reader or writer has it at a time.
//
// Without the list every watched folder would be taken for a new one and all its files recorded
// a second time. So a list that can't be read or written fails the pass, and so does a list
// that doesn't name a folder the Lake has files in: one that is lost, damaged, or older than the
// Lake.
//
// It calls Node's file system itself: Effect's FileSystem gives an inode as a number, which
// can't hold every 64-bit one, and a creation time only to the millisecond.
import type { Caller } from "@knowledge-os/lake/Caller"
import { LakeStore } from "@knowledge-os/lake/LakeStore"
import { Folders, type Lake } from "@knowledge-os/lake/operations"
import * as Queries from "@knowledge-os/lake/queries"
import { Context, Effect, Layer, Path, Schema, Semaphore } from "effect"
import * as fs from "node:fs/promises"
import * as DataDir from "./DataDir.ts"
import { opens } from "./FolderWatchAccess.ts"
import { attempt, Unreadable } from "./Unreadable.ts"
import { reportingStoreErrors } from "./LakeStoreError.ts"

// What the server remembers of a folder it has watched.
export const Watched = Schema.Struct({
  // The folder's object in the Lake.
  folderId: Schema.String,
  // Its real path when it was last watched.
  path: Schema.String,
  // Which directory it was then: its inode number and its creation time in nanoseconds, joined by
  // `@`. Null where the file system gives no creation time.
  directory: Schema.NullOr(Schema.String),
  // Whether a person asked in the web app to watch it, and hasn't asked to stop. Left out of a
  // list written before folders were added in the app: such a folder isn't watched until it is
  // added there.
  asked: Schema.optionalKey(Schema.Boolean)
})
export interface Watched extends Schema.Schema.Type<typeof Watched> {}

// The folders in the order they were last written here, the latest last: a folder is written
// when the server first watches it, and when its path or its directory is another than the list
// has. So of two that were at one path, the later one was there last.
const List = Schema.fromJsonString(Schema.Struct({ folders: Schema.Array(Watched) }), { space: 2 })

// A folder as it is on the disk now.
export type Seen = Pick<Watched, "path" | "directory">

// The folder among those the server has watched that the one seen now is, by rules 1 and 2
// above; undefined for a new folder. `known` is in the order of the list: of
// two that were at one path, the later one was there last.
export const recognise = (known: ReadonlyArray<Watched>, seen: Seen): Watched | undefined =>
  (seen.directory === null ? undefined : known.find((folder) => folder.directory === seen.directory)) ??
    known.findLast((folder) => folder.path === seen.path)

// The folder at `root` as it is on the disk now.
export const see = (root: string) =>
  attempt(async (): Promise<Seen> => {
    const actual = await fs.realpath(root)
    const stats = await fs.stat(actual, { bigint: true })
    return { path: actual, directory: stats.birthtimeNs === 0n ? null : `${stats.ino}@${stats.birthtimeNs}` }
  })

export class WatchedFolders extends Context.Service<WatchedFolders, {
  // The ID of the Lake's object for the folder at `root`. A folder the server hasn't watched
  // before is recorded in the Lake first.
  readonly folderAt: (root: string) => Effect.Effect<string, Unreadable, Lake | LakeStore | Caller>
  // The folders the server has watched, each with its real path now.
  readonly list: Effect.Effect<ReadonlyArray<Watched>, Unreadable>
  // The same as they are written down. It asks no disk of a folder, and waits for nobody who does.
  readonly stored: Effect.Effect<ReadonlyArray<Watched>, Unreadable>
  // Writes down whether a person asked to watch the folder. Fails for a folder the list
  // doesn't name.
  readonly setAsked: (folderId: string, asked: boolean) => Effect.Effect<void, Unreadable>
  // Writes down that the folder is the one seen now, at another place, because a person said so, and
  // that it is to be watched there. Fails for a folder the list doesn't name.
  readonly rebind: (folderId: string, seen: Seen) => Effect.Effect<void, Unreadable>
}>()("knowledge-os/server/WatchedFolders") {
  // The list is kept in `file`.
  static readonly layer = (file: string) =>
    Layer.effect(
      WatchedFolders,
      Effect.gen(function*() {
        const path = yield* Path.Path
        // One reader or writer of the list at a time.
        const one = yield* Semaphore.make(1)

        // Whoever asked is told where the list lies and which folder it lacks; the log has the list's name and the folder's ID.
        const unusable = (how: string, code: string | null = null, logged = how) => {
          const said = (where: string, what: string) => `The server's list of the folders it has watched, ${where}, ${what}.`
          return new Unreadable({ code, reason: said(file, how), logged: said(path.basename(file), logged), store: "list" })
        }

        // The list; empty when there is none yet.
        const load = attempt(() => fs.readFile(file, "utf8")).pipe(
          Effect.flatMap((text) => Schema.decodeEffect(List)(text)),
          Effect.map((list) => list.folders),
          Effect.catchIf(
            (error) => error._tag === "Unreadable" && error.code === "ENOENT",
            () => Effect.succeed<ReadonlyArray<Watched>>([])
          ),
          Effect.mapError((error) => unusable("can't be read", error._tag === "Unreadable" ? error.code : null))
        )

        // Written beside the list, put on the disk, and moved onto the list in one step, so the
        // list is never half-written, even when the power goes. The move itself can still be lost
        // then, which leaves the list as it was before: `folderAt` refuses a list that is behind
        // the Lake.
        const save = (folders: ReadonlyArray<Watched>) =>
          Schema.encodeEffect(List)({ folders }).pipe(
            Effect.flatMap((text) =>
              attempt(async () => {
                const next = await fs.open(`${file}.new`, "w")
                try {
                  await next.writeFile(`${text}\n`)
                  await next.sync()
                } finally {
                  await next.close()
                }
                await fs.rename(`${file}.new`, file)
              })
            ),
            Effect.mapError((error) => unusable("can't be written", error._tag === "Unreadable" ? error.code : null))
          )

        // A path as the file system spells it now. One that leads nowhere stays as written, and so does one on a disk that
        // doesn't answer (FolderWatchAccess.ts): the others must not wait for it.
        const real = Effect.fnUntraced(function*(written: string) {
          if (!(yield* opens(written, 0))) return path.resolve(written)
          return yield* attempt(() => fs.realpath(written)).pipe(Effect.orElseSucceed(() => path.resolve(written)))
        })

        // The entries with the paths as the file system spells them now.
        const spelled = (entries: ReadonlyArray<Watched>) =>
          Effect.forEach(entries, (entry) => Effect.map(real(entry.path), (path): Watched => ({ ...entry, path })), {
            concurrency: "unbounded"
          })

        const folderAt = Effect.fn("WatchedFolders.folderAt")(function*(root: string) {
          const store = yield* LakeStore
          const seen = yield* see(root)
          const inLake = store.run(Queries.folders)
          const listed = yield* load

          // An entry whose object the Lake doesn't have as a folder is forgotten: the history was
          // replaced, or the entry was written with a wrong ID.
          const forgotten = listed.filter((entry) => !inLake.some((folder) => folder.id === entry.folderId))
          for (const entry of forgotten) {
            yield* Effect.logWarning(
              `Folder watch: its list names ${entry.folderId}, which is no folder in the Lake. It is forgotten.`
            )
          }
          const kept = listed.filter((entry) => !forgotten.includes(entry))

          // The list is behind the Lake when the Lake has files in a folder it doesn't name: going
          // on would record that folder's files a second time, in a new folder. A folder without
          // files can be left out: a server that stopped right after recording one leaves it so.
          const unnamed = inLake.filter((folder) =>
            !kept.some((entry) => entry.folderId === folder.id) && store.run(Queries.filesIn, folder.id).length > 0
          )
          if (unnamed.length > 0) {
            const lacks = (folders: ReadonlyArray<string>) => `doesn't name ${folders.join(", ")}, ` +
              "which the Lake has files in. Put the list back, or add what it lacks (docs/deployment.md, \"The watched folder\")"
            return yield* unusable(
              lacks(unnamed.map((folder) => `${JSON.stringify(folder.name)} (${folder.id})`)), null, lacks(unnamed.map((folder) => folder.id))
            )
          }

          // As the list has it, which is so in all but a few passes: the disks of the other folders aren't asked then.
          const same = kept.findLast((entry) => entry.path === seen.path)
          if (forgotten.length === 0 && same !== undefined && same.directory === seen.directory) return same.folderId

          const known = yield* spelled(kept)
          const found = recognise(known, seen)
          // Nothing to write: the list has the folder as it is now, and it is the last of those
          // that were at its path. With several folders watched, passes take turns, so the last
          // of the whole list is a different one each time.
          if (
            found !== undefined && found === known.findLast((entry) => entry.path === seen.path) &&
            forgotten.length === 0 && found.path === seen.path && found.directory === seen.directory
          ) {
            return found.folderId
          }
          const others = known.filter((entry) => entry !== found)
          if (found !== undefined) {
            if (found.path !== seen.path) {
              yield* Effect.logInfo(`Folder watch: folder ${found.folderId} moved.`)
            } else if (found.directory !== seen.directory && found.directory !== null && seen.directory !== null) {
              yield* Effect.logWarning(
                `Folder watch: another directory replaced folder ${found.folderId}. ` +
                  "It is taken for the same folder, as one restored from a backup is."
              )
            }
            yield* save([...others, { ...found, ...seen }])
            return found.folderId
          }
          // The list is written once before the Lake gets the folder: a list that can't be
          // written then fails the pass before anything changed, rather than leaving a new folder
          // in the Lake at every try. A server that stops between recording the folder and
          // writing it to the list records the folder once more when it starts, and leaves one
          // folder without files behind.
          yield* save(others)
          // The directory's name always makes a name for an object (Name.ts, `ObjectName`).
          const folder = yield* Folders.record({ name: path.basename(seen.path) }).pipe(
            reportingStoreErrors(store, { via: "watch", tool: "folder_watch", operation: "Folders.record" }),
            Effect.orDie
          )
          yield* Effect.logInfo(`Folder watch: new folder ${folder.id} in the Lake.`)
          yield* save([...others, { folderId: folder.id, ...seen }])
          return folder.id
        }, one.withPermit)

        const list = load.pipe(Effect.flatMap(spelled), one.withPermit)

        const setAsked = Effect.fn("WatchedFolders.setAsked")(function*(folderId: string, asked: boolean) {
          const listed = yield* load
          if (!listed.some((entry) => entry.folderId === folderId)) {
            return yield* unusable(`doesn't name the folder ${folderId}`)
          }
          yield* save(listed.map((entry) => entry.folderId === folderId ? { ...entry, asked } : entry))
        }, one.withPermit)

        const rebind = Effect.fn("WatchedFolders.rebind")(function*(folderId: string, seen: Seen) {
          const listed = yield* load
          const entry = listed.find((each) => each.folderId === folderId)
          if (entry === undefined) return yield* unusable(`doesn't name the folder ${folderId}`)
          yield* save([...listed.filter((each) => each !== entry), { ...entry, ...seen, asked: true }])
        }, one.withPermit)

        return WatchedFolders.of({ folderAt, list, stored: load, setAsked, rebind })
      })
    )

  // The list in the data directory.
  static readonly layerConfig = Layer.unwrap(Effect.gen(function*() {
    const path = yield* Path.Path
    return WatchedFolders.layer(path.join(yield* DataDir.ensured, "watched-folders.json"))
  }))
}
