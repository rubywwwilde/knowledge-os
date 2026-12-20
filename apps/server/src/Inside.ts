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
import { attempt, Unreadable } from "./Unreadable.ts"

// Whether `directory` is `folder` or is somewhere inside it. A directory that isn't there yet
// is taken where it would be made, under the nearest directory above it that is there. Fails
// when the folder isn't there or can't be reached.
// Workspace startup must check the location BlobStore opens after path.resolve.
export const isInside = (directory: string, folder: string) => inside(directory, folder, "normalized")

// Child processes receive the original spelling. Check only the given
// direction here: a parent of the protected folder is not inside it.
export const isInsideAsWritten = (directory: string, folder: string) => inside(directory, folder, "child")

// Two missing names have no identity yet. Only for a case-only conflict,
// look up a different spelling of a known directory on this same volume.
// lstat distinguishes a separate symlink from another spelling of the name.
// Never write a probe or infer this volume's rules from the host OS.
const distinguishesCase = Effect.fnUntraced(function*(directory: string) {
  const path = yield* Path.Path
  const info = (name: string) => attempt(() => fs.lstat(name, { bigint: true }))
  let here = directory
  let known = yield* info(here)
  while (path.dirname(here) !== here) {
    const parent = path.dirname(here)
    const above = yield* info(parent)
    if (above.dev !== known.dev) break
    const name = path.basename(here)
    const variant = name.replace(/[a-zA-Z]/, (c) => c === c.toLowerCase() ? c.toUpperCase() : c.toLowerCase())
    if (variant !== name) {
      const other = yield* info(path.join(parent, variant)).pipe(
        Effect.catchIf((error) => error.code === "ENOENT", () => Effect.void)
      )
      return !other || other.dev !== known.dev || other.ino !== known.ino
    }
    here = parent
    known = above
  }
  // No case-bearing ancestor on this volume. Keep the ambiguous name reserved.
  return false
})

const inside = Effect.fnUntraced(function*(
  directory: string,
  folder: string,
  mode: "normalized" | "watch" | "child"
): Effect.fn.Return<boolean, Unreadable, Path.Path> {
  const path = yield* Path.Path

  // The real path, links followed, so that each step up from it is to the directory that holds
  // this one on the disk.
  // Preserve ".." after a link until the filesystem resolves it. A link's
  // relative target starts at the directory holding the link.
  const absolute = (base: string, name: string) => path.isAbsolute(name) ? name : base + path.sep + name
  // A final slash forces readlink to follow the entry. To inspect a
  // dangling graph alias, strip only trailing separators, never "..".
  const linkName = (name: string) => name.replace(/\/+$/, "") || "/"
  const existing = (written: string, links = 0, missing?: Array<string>): Effect.Effect<string, Unreadable> =>
    attempt(() => fs.realpath(written)).pipe(
      Effect.catchIf(
        (error) => error.code === "ENOENT" && path.dirname(written) !== written,
        // A dangling alias can already name a future store under the
        // folder. Follow its target rather than the alias's own parent.
        () => mode === "normalized" ? existing(path.dirname(written)) : attempt(() => fs.readlink(linkName(written))).pipe(
          Effect.matchEffect({
            onFailure: (failure) => {
              if (failure.code !== "ENOENT") return Effect.fail(failure)
              missing?.unshift(path.basename(written))
              return existing(path.dirname(written), links, missing)
            },
            onSuccess: (target) => links >= 40
              ? Effect.fail(new Unreadable({ code: "ELOOP", reason: "Too many symbolic links." }))
              : existing(absolute(path.dirname(written), target), links + 1, missing)
          })
        )
      )
    )

  const stat = (name: string) => attempt(() => fs.stat(name, { bigint: true }))
  const target = yield* stat(folder).pipe(
    Effect.catchIf((error) => mode === "child" && error.code === "ENOENT", () => Effect.void)
  )
  // Before the first workspace, both destinations can be missing. Resolve
  // links on both sides first and retain each missing component. If the
  // existing parents are aliases, compare suffixes from the same parent.
  if (!target) {
    const storeTail: Array<string> = []
    const reservedTail: Array<string> = []
    const storeParent = yield* existing(directory, 0, storeTail)
    const reservedParent = yield* existing(folder, 0, reservedTail)
    const store = yield* stat(storeParent)
    const reserved = yield* stat(reservedParent)
    const sameParent = store.dev === reserved.dev && store.ino === reserved.ino
    const protectedPath = path.join(reservedParent, ...reservedTail)
    const candidate = path.join(sameParent ? reservedParent : storeParent, ...storeTail)
    const contained = (relative: string) =>
      relative !== ".." && !relative.startsWith(".." + path.sep) && !path.isAbsolute(relative)
    if (contained(path.relative(protectedPath, candidate))) return true
    const folded = (name: string) => name.normalize("NFD").toUpperCase()
    if (!contained(path.relative(folded(protectedPath), folded(candidate)))) return false
    return !(yield* distinguishesCase(reservedParent))
  }
  let at = yield* existing(mode === "normalized" ? path.resolve(directory) : absolute(path.resolve("."), directory))
  while (true) {
    const here = at
    const stats = yield* attempt(() => fs.stat(here, { bigint: true }))
    if (stats.dev === target.dev && stats.ino === target.ino) return true
    at = path.dirname(here)
    if (at === here) return false
  }
})

// The watch root must exist. A future store can be inside it, but cannot
// already contain it. Only a missing store allows skipping the reverse
// check. In particular, a denied lookup must reach the caller.
const touches = Effect.fnUntraced(function*(root: string, store: string) {
  if (yield* inside(store, root, "watch")) return true
  return yield* inside(root, store, "watch").pipe(
    Effect.catchIf((error) => error.code === "ENOENT", () => Effect.succeed(false))
  )
})

// Graph children receive the configured path, while joining a file name in
// the server normalizes it. Protect both when a parent step crosses a link.
export const overlaps = Effect.fnUntraced(function*(root: string, store: string) {
  if (yield* touches(root, store)) return true
  const normalized = (yield* Path.Path).resolve(store)
  return normalized !== store && (yield* touches(root, normalized))
})
