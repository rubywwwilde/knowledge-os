// Whether a directory is inside a folder, asked of the file system instead of read from the two
// paths. One folder has many spellings: on a volume that ignores case `Library` and `library`
// name the same one, a name has two Unicode forms, and a link, or a second path to the same
// volume, gives it another path altogether. So every directory from the given one up to the root
// is compared with the folder by device and inode number, which are the same whatever path led
// to a directory. The device number is part of it: the roots of two volumes often share an
// inode number.
//
// What it can't see: a directory that is mounted a second time on its own, as a container's
// volume can be. Its path up from that mount doesn't pass through the folder it is also in.
//
// It calls Node's file system itself: Effect's FileSystem gives an inode as a number, which
// can't hold every 64-bit one, and its `realPath` keeps a name's case as it was written.
import { Effect, Path } from "effect"
import * as fs from "node:fs/promises"
import { attempt, type Unreadable } from "./Unreadable.ts"

// Whether `directory` is `folder` or is somewhere inside it. A directory that isn't there yet
// is taken where it would be made, under the nearest directory above it that is there. Fails
// when the folder isn't there or can't be reached.
export const isInside = Effect.fnUntraced(function*(
  directory: string,
  folder: string
): Effect.fn.Return<boolean, Unreadable, Path.Path> {
  const path = yield* Path.Path

  // The real path, links followed, so that each step up from it is to the directory that holds
  // this one on the disk.
  const existing = (written: string): Effect.Effect<string, Unreadable> =>
    attempt(() => fs.realpath(written)).pipe(
      Effect.catchIf(
        (error) => error.code === "ENOENT" && path.dirname(written) !== written,
        () => existing(path.dirname(written))
      )
    )

  const target = yield* attempt(() => fs.stat(folder, { bigint: true }))
  let at = yield* existing(path.resolve(directory))
  while (true) {
    const here = at
    const stats = yield* attempt(() => fs.stat(here, { bigint: true }))
    if (stats.dev === target.dev && stats.ino === target.ino) return true
    at = path.dirname(here)
    if (at === here) return false
  }
})
