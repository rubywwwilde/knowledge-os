// What changed in the watched folder: compares the files the Lake has in this folder with the
// files that are in it now, and says which operations bring the Lake up to date (docs/model.md,
// "Folder watch"). It reads no disk and changes nothing, so every case can be tested with plain
// values; FolderWatch.ts lists the folder before and applies the changes after. It is given only
// the files of one folder, so the files of another are never compared with these.
//
// Each file in the folder is the first of these that fits:
//
// 1. The file the Lake has at exactly this path. Other content there is its new version; the
//    same content with another modification time is the version it has.
// 2. The file the Lake has at this path spelled differently, in the case of its letters or in
//    its Unicode form, when that spelling is no longer in the folder. On macOS the two spellings
//    name one file, so `Дюна.epub` renamed to `дюна.epub` is the same file at a new path.
// 3. A file the Lake has at a path that is no longer in the folder, with the same content: it
//    moved.
// 4. A file that was gone from the folder, with the same content: it came back.
// 5. Otherwise a new file. So new content at a new path is always a new file.
//
// A file the Lake has that fits no file in the folder is gone, unless its path is hidden: it
// couldn't be read, or the file there isn't settled, which is one that was written to a moment
// ago and may be half-written (FolderWatch.ts). Then nothing is known about it, and it stays as
// it is: it gets no version, and it isn't gone.
//
// Content is what tells a moved file, so an empty file, which has the content of every other
// empty file, is never taken for a moved one.
import { lastName, type Version } from "@knowledge-os/lake/File"
import type { FileFacts } from "@knowledge-os/lake/queries"

// A file in the folder, with the version it has there.
export interface Entry {
  readonly path: string
  readonly version: Version
}

// A path whose file isn't known: it couldn't be read, or the file there isn't settled. A folder
// hides everything under it.
export interface Hidden {
  readonly path: string
  readonly directory: boolean
}

// One call of a file operation (packages/lake, operations/Files).
export type Change =
  | { readonly _tag: "Record"; readonly path: string; readonly version: Version }
  | { readonly _tag: "NewPlacement"; readonly id: string; readonly path: string }
  | { readonly _tag: "NewVersion"; readonly id: string; readonly version: Version }
  | { readonly _tag: "MarkGone"; readonly id: string }

// A file the Lake has that is or was in the folder. Every file of a folder has a path; the type
// says so here.
type WithPath = FileFacts & { readonly path: string }

// Two paths with the same key name the same file on a volume that compares names without regard
// to case or Unicode form, as APFS does by default. Used only to find a file whose exact path is
// no longer in the folder, so a volume that tells `a.md` from `A.md` keeps them as two files.
export const pathKey = (path: string): string => path.normalize("NFC").toLowerCase()

// Only other bytes are another version (docs/model.md, "File").
const sameVersion = (a: Version | null, b: Version): boolean => a !== null && a.contentId === b.contentId

const ordered = <A>(items: ReadonlyArray<A>, key: (item: A) => string): Array<A> =>
  [...items].sort((a, b) => key(a) < key(b) ? -1 : key(a) > key(b) ? 1 : 0)

// The items by key, each group in the order given. An item without a key is in no group.
const group = <A>(items: ReadonlyArray<A>, key: (item: A) => string | undefined): Map<string, Array<A>> => {
  const groups = new Map<string, Array<A>>()
  for (const item of items) {
    const itemKey = key(item)
    if (itemKey === undefined) continue
    const found = groups.get(itemKey)
    if (found === undefined) groups.set(itemKey, [item])
    else found.push(item)
  }
  return groups
}

// The content of the file at a path, when the Lake already knows it without reading the bytes:
// the file it has at exactly that path has the same size, and its version was first seen with
// this modification time. A change that keeps both, within one second, goes unnoticed; reading
// every byte on every start would cost more than that is worth. A file whose modification time
// changed while its bytes didn't is read at every pass: its version keeps the time it was first
// seen with, and nothing else remembers what the file looked like.
export const knownContent = (files: ReadonlyArray<FileFacts>) => {
  const byPath = new Map<string, WithPath>()
  for (const file of ordered(files, (file) => file.id)) {
    if (file.path === null) continue
    const known = byPath.get(file.path)
    // The file that is there now says more than one that was there once.
    if (known === undefined || (known.gone && !file.gone)) byPath.set(file.path, { ...file, path: file.path })
  }
  return (found: { readonly path: string; readonly size: number; readonly modifiedAt: string }): string | undefined => {
    const version = byPath.get(found.path)?.version
    return version?.size === found.size && version.modifiedAt === found.modifiedAt ? version.contentId : undefined
  }
}

export const plan = (
  files: ReadonlyArray<FileFacts>,
  entries: ReadonlyArray<Entry>,
  hidden: ReadonlyArray<Hidden>
): ReadonlyArray<Change> => {
  // A file the Lake has is hidden when a hidden path names it in its own spelling or in another:
  // on a volume that ignores case the two name one file. It isn't hidden when the folder has a
  // file in its own spelling that was read: then the volume tells the two spellings apart, and
  // has both files.
  const hiddenKeys = new Set(hidden.map((not) => pathKey(not.path)))
  const hiddenFolders = hidden.filter((not) => not.directory).map((not) => `${pathKey(not.path)}/`)
  const read = new Set(entries.map((entry) => entry.path))
  const isHidden = (path: string) => {
    const key = pathKey(path)
    return !read.has(path) && (hiddenKeys.has(key) || hiddenFolders.some((folder) => key.startsWith(folder)))
  }
  const withPath = ordered(
    files.flatMap((file): Array<WithPath> => file.path === null || isHidden(file.path) ? [] : [{ ...file, path: file.path }]),
    // By path, then by ID, so every pass picks the same file when two are at one path.
    (file) => `${file.path}\u0000${file.id}`
  )
  const live = withPath.filter((file) => !file.gone)
  const gone = withPath.filter((file) => file.gone)
  const fits = new Map<Entry, WithPath>()
  const taken = new Set<string>()
  const fit = (entry: Entry, file: WithPath | undefined) => {
    if (file === undefined) return
    fits.set(entry, file)
    taken.add(file.id)
  }
  const isFree = (file: WithPath) => !taken.has(file.id)
  const inOrder = ordered(entries, (entry) => entry.path)
  const rest = () => inOrder.filter((entry) => !fits.has(entry))
  const sameName = (entry: Entry) => (file: WithPath) => lastName(file.path) === lastName(entry.path)

  // 1. The same path.
  const byPath = group(live, (file) => file.path)
  for (const entry of rest()) fit(entry, byPath.get(entry.path)?.find(isFree))

  // 2. The same path spelled differently, when one file in the folder and one in the Lake fit.
  const bySpelling = group(live.filter(isFree), (file) => pathKey(file.path))
  for (const [key, found] of group(rest(), (entry) => pathKey(entry.path))) {
    const candidates = bySpelling.get(key) ?? []
    if (found.length === 1 && candidates.length === 1) fit(found[0]!, candidates[0])
  }

  // 3. Moved: the same content, at a path that is no longer in the folder. Of several, the one
  // that kept its name.
  const byContent = group(live.filter(isFree), (file) => file.version?.contentId)
  for (const entry of rest()) {
    if (entry.version.size === 0) continue
    const candidates = (byContent.get(entry.version.contentId) ?? []).filter(isFree)
    fit(entry, candidates.find(sameName(entry)) ?? candidates[0])
  }

  // 4. Came back: the same content as a file that was gone. Of several, the one that was at
  // this path, then the one with this name. An empty file comes back only to its own path.
  const goneByContent = group(gone, (file) => file.version?.contentId)
  for (const entry of rest()) {
    const candidates = (goneByContent.get(entry.version.contentId) ?? []).filter(isFree)
    const key = pathKey(entry.path)
    const here = candidates.find((file) => pathKey(file.path) === key)
    fit(entry, here ?? (entry.version.size === 0 ? undefined : candidates.find(sameName(entry)) ?? candidates[0]))
  }

  // A move never ends where the Lake has another file: that file would have fitted the path itself.
  const moves = [...fits].filter(([entry, file]) => file.gone || file.path !== entry.path)

  return [
    ...live.filter(isFree).map((file): Change => ({ _tag: "MarkGone", id: file.id })),
    ...moves.map(([entry, file]): Change => ({ _tag: "NewPlacement", id: file.id, path: entry.path })),
    // After the moves: a file that was gone takes a version only once it is in the folder again.
    ...[...fits].flatMap(([entry, file]): Array<Change> =>
      sameVersion(file.version, entry.version) ? [] : [{ _tag: "NewVersion", id: file.id, version: entry.version }]
    ),
    ...rest().map((entry): Change => ({ _tag: "Record", path: entry.path, version: entry.version }))
  ]
}
