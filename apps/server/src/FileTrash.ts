// The one check of the trash for what was made of a file's bytes (SPEC-094): its note, the note's passages, its
// processing state and its bytes are not served while the file is in the trash, and every path asks this module, so
// that no two of them can disagree.
//
// A file in the trash keeps its object (`get_object` shows it, marked `trashed`). One content may be the current version
// of several files, so the rule is for a content: it is in the trash when at least one file has it as its current version
// and every such file is in the trash. A content no file holds now (an earlier version) is not in the trash: the server's
// copy of the Lake keeps each file's current version only, not its history.
//
// The map from contents to their holders is one live query of the Lake, defined once per store and kept subscribed, as
// `Search.ts` keeps its own: it runs again only after the Lake changed (LakeStore.ts, `live`), so a call between two
// changes costs one lookup. Never one definition per call, which would read every file and its object each time.
import type { LakeStore } from "@knowledge-os/lake/LakeStore"
import * as Queries from "@knowledge-os/lake/queries"

/** The reason code of a refusal or an absent note because the file is in the trash. */
export const fileTrashed = "file_trashed"

/** A content ID of the app's form: `sha256:` and 64 lowercase hexadecimal digits. */
export const contentIdForm = /^sha256:[0-9a-f]{64}$/

export interface Holders {
  /** The files outside the trash that have the content as their current version, with whether each is gone from its folder. */
  readonly open: ReadonlyArray<{ readonly id: string; readonly gone: boolean }>
  /** The files in the trash that have it. */
  readonly trashed: ReadonlyArray<string>
}

type Map_ = ReadonlyMap<string, Holders>

// A query of this module's own: the Lake's read model gives every file and its object.
const holdersQuery: Queries.Query<[], Map_> = {
  name: "fileTrashHolders",
  key: "fileTrashHolders#spec094",
  run: (read) => {
    const found = new Map<string, { open: Array<{ id: string; gone: boolean }>; trashed: Array<string> }>()
    for (const file of read.allFiles()) {
      if (file.version === null) continue
      // The Lake takes any string as a content ID; the app's readers take only its own form.
      if (!contentIdForm.test(file.version.contentId)) continue
      const entry = found.get(file.version.contentId) ?? { open: [], trashed: [] }
      found.set(file.version.contentId, entry)
      if (read.find(file.id)?.trashed === false) entry.open.push({ id: file.id, gone: file.gone })
      else entry.trashed.push(file.id)
    }
    const byId = (a: string, b: string) => a < b ? -1 : a > b ? 1 : 0
    for (const entry of found.values()) {
      entry.open.sort((a, b) => byId(a.id, b.id))
      entry.trashed.sort(byId)
    }
    return found
  }
}

// One live definition per store, built the first time the store is asked and subscribed for the store's life.
const reads = new WeakMap<object, () => Map_>()

const readerOf = (store: LakeStore["Service"]): (() => Map_) => {
  const known = reads.get(store)
  if (known !== undefined) return known
  const def = store.live(holdersQuery)
  // Subscribing keeps the node, and so the last result, alive between calls.
  store.subscribe(def, () => {})
  const read = () => store.read(def)
  reads.set(store, read)
  return read
}

/**
 * For each content that is some file's current version: the files outside the trash and the files in it. Sorted by file
 * ID; contents not of the app's form are left out.
 */
export const holdersByContent = (store: LakeStore["Service"]): Map_ => readerOf(store)()

/** True when some file has the content as its current version and every such file is in the trash. */
export const contentInTrash = (store: LakeStore["Service"], contentId: string): boolean => {
  const holders = holdersByContent(store).get(contentId)
  return holders !== undefined && holders.open.length === 0 && holders.trashed.length > 0
}

/** True when the object exists and is in the trash. */
export const fileInTrash = (store: LakeStore["Service"], fileId: string): boolean =>
  store.run(Queries.object, fileId)?.trashed === true

/** Splits file IDs into those outside the trash (`kept`, in the order given) and those in it (`trashed`). */
export const openFileIds = (store: LakeStore["Service"], fileIds: ReadonlyArray<string>) => {
  const kept: Array<string> = []
  const trashed: Array<string> = []
  for (const id of fileIds) (fileInTrash(store, id) ? trashed : kept).push(id)
  return { kept, trashed }
}

/**
 * The shared step of `search` and `answer` for `filters.fileIds`: the IDs of files in the trash are dropped before the
 * child sees the request, so they match nothing under either `versions`. `allTrashed` is true when IDs were given and every
 * one is in the trash: the child is then not asked, since it would read an empty list as no filter.
 */
export const reduceFileIds = <F extends { readonly fileIds?: ReadonlyArray<string> | undefined }>(store: LakeStore["Service"], filters: F) => {
  if (filters.fileIds === undefined) return { filters, dropped: 0, allTrashed: false }
  const { kept, trashed } = openFileIds(store, filters.fileIds)
  if (trashed.length === 0) return { filters, dropped: 0, allTrashed: false }
  return { filters: { ...filters, fileIds: kept }, dropped: trashed.length, allTrashed: kept.length === 0 }
}
