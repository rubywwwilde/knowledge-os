// What is in the watched folder now: every file under it with its path, size and modification
// time, how it looks (Look.ts) and when it was created, and everything that couldn't be read,
// with the reason (docs/model.md, "Folder watch").
//
// Paths are relative to the folder, names joined by `/`, each name exactly as the file system
// gives it: Finder writes Cyrillic names decomposed (NFD), and the path has to find the file again.
//
// Names that start with a dot are left out, files and folders alike: they are what programs keep
// for themselves, such as `.DS_Store` and `.git`. Symbolic links aren't followed, so a link out
// of the folder brings nothing in, and a link to a folder above can't make the walk endless; a
// link is listed among what couldn't be read.
//
// It reads one directory at a time rather than with `readdir`'s `recursive` option, which gives
// up on the whole tree when one directory can't be read. It calls Node's file system itself:
// Effect's FileSystem doesn't say what kind of thing a directory entry is without following links.
import { modifiedAt } from "@knowledge-os/lake/File"
import { DateTime, Effect } from "effect"
import * as fs from "node:fs/promises"
import * as Look from "./Look.ts"
import { attempt, type Unreadable } from "./Unreadable.ts"

export interface Listed {
  readonly path: string
  // In bytes.
  readonly size: number
  // In UTC to the second, as a file's version keeps it.
  readonly modifiedAt: string
  // How it looked when it was listed, which tells whether it has changed since.
  readonly look: Look.Look
  // When it was created, in nanoseconds since 1970; 0 where the file system doesn't say. The
  // server remembers it with the inode number (WatchedFiles.ts).
  readonly born: bigint
}

export interface NotRead {
  readonly path: string
  readonly reason: string
  // A folder that couldn't be read hides everything under it. What is left out, such as a link, is no trouble: the folder watch
  // never reads it.
  readonly kind: "file" | "folder" | "left_out"
}

export interface Listing {
  // In the order of their paths.
  readonly files: ReadonlyArray<Listed>
  readonly notRead: ReadonlyArray<NotRead>
}

const byPath = (a: { readonly path: string }, b: { readonly path: string }) => a.path < b.path ? -1 : a.path > b.path ? 1 : 0

// Lists the folder at `root`. Fails when the folder itself can't be read, because then nothing
// is known about any file in it.
export const list = Effect.fnUntraced(function*(root: string): Effect.fn.Return<Listing, Unreadable> {
  const files: Array<Listed> = []
  const notRead: Array<NotRead> = []
  const directories = [""]
  // A file or folder that went away while the folder was being read just isn't in it.
  const unlessGone = (found: NotRead, error: Unreadable) => {
    if (error.code !== "ENOENT") notRead.push(found)
  }
  for (let directory = directories.pop(); directory !== undefined; directory = directories.pop()) {
    const here = directory
    const absolute = here === "" ? root : `${root}/${here}`
    const entries = yield* attempt(() => fs.readdir(absolute, { withFileTypes: true })).pipe(
      Effect.catch((error) =>
        here === "" ? Effect.fail(error) : Effect.sync(() => {
          unlessGone({ path: here, reason: error.reason, kind: "folder" }, error)
          return []
        })
      )
    )
    for (const entry of entries) {
      if (entry.name.startsWith(".")) continue
      const path = here === "" ? entry.name : `${here}/${entry.name}`
      if (entry.isDirectory()) {
        directories.push(path)
      } else if (entry.isFile()) {
        yield* attempt(() => fs.lstat(`${root}/${path}`, { bigint: true })).pipe(
          Effect.match({
            onFailure: (error) => unlessGone({ path, reason: error.reason, kind: "file" }, error),
            onSuccess: (stats) => {
              files.push({
                path,
                size: Number(stats.size),
                modifiedAt: modifiedAt(DateTime.makeUnsafe(stats.mtime)),
                look: Look.of(stats),
                born: stats.birthtimeNs
              })
            }
          })
        )
      } else {
        notRead.push({
          path,
          reason: entry.isSymbolicLink()
            ? "The app doesn't follow links."
            : "It isn't a regular file.",
          // What a link leads to isn't looked at, so nothing is known to be under it.
          kind: "left_out"
        })
      }
    }
  }
  return { files: files.sort(byPath), notRead: notRead.sort(byPath) }
})
