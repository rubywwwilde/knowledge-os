// The names under which the person keeps a file, for the pipeline's describing model (SPEC-113, part 1): for a content,
// the name of every file that holds its bytes, is not gone and is not in the trash. A watched file's name is its path in
// its folder (never where the folder is on the disk); an upload has no placement, and its name is the one `UploadNames.ts`
// gives. The door refuses a name that breaks its rules (SPEC-113, part 2), so the host leaves such a name out, counts it and
// never writes it: a name is personal, and no line, here or in the pipeline, carries one.
//
// The map from contents to their open holders is one live query of the Lake, defined once per store and kept subscribed,
// as `FileTrash.ts` keeps its own: it runs again only after the Lake changed, so a call between two changes costs one
// lookup and never a read of every file. The upload names are read at the call, since the record of them is not the Lake.
import type { LakeStore } from "@knowledge-os/lake/LakeStore"
import * as Queries from "@knowledge-os/lake/queries"

/** The most names the door takes for one content. */
export const maxNames = 8
/** The most bytes of UTF-8 in one name. */
export const maxNameBytes = 1024

/** The names to send for a content, and how many were left out (a name the door would refuse, or the ninth and later). */
export interface NamesOfContent {
  readonly names: ReadonlyArray<string>
  readonly leftOut: number
}

// U+0000 to U+001F, U+007F to U+009F, and the line and paragraph separators.
// eslint-disable-next-line no-control-regex
const forbidden = /[\u0000-\u001f\u007f-\u009f\u2028\u2029]/u

/** Whether the door accepts the name: the rules of SPEC-113, part 2. */
export const passesDoorRules = (name: string): boolean => {
  if (name.length === 0 || name.startsWith("/") || forbidden.test(name)) return false
  // A lone surrogate cannot be encoded as UTF-8.
  if (!name.isWellFormed()) return false
  if (Buffer.byteLength(name, "utf8") > maxNameBytes) return false
  return !name.split("/").some((segment) => segment === ".." || segment === ".")
}

/** The names of one content as they go to the door: without duplicates, those the door would refuse left out, sorted by their UTF-8 bytes, at most 8. */
export const listNames = (candidates: ReadonlyArray<string>): NamesOfContent => {
  const unique = [...new Set(candidates)]
  const accepted = unique.filter(passesDoorRules)
  accepted.sort((a, b) => Buffer.compare(Buffer.from(a, "utf8"), Buffer.from(b, "utf8")))
  const names = accepted.slice(0, maxNames)
  return { names, leftOut: unique.length - names.length }
}

interface Open {
  readonly paths: Array<string>
  readonly uploads: Array<string>
}

type Map_ = ReadonlyMap<string, Open>

const openHoldersQuery: Queries.Query<[], Map_> = {
  name: "fileNamesOpenHolders",
  key: "fileNamesOpenHolders#spec113",
  run: (read) => {
    const found = new Map<string, Open>()
    for (const file of read.allFiles()) {
      if (file.version === null || file.gone) continue
      if (read.find(file.id)?.trashed !== false) continue
      const entry = found.get(file.version.contentId) ?? { paths: [], uploads: [] }
      found.set(file.version.contentId, entry)
      // A file with no folder is an upload (the Lake leaves its path null).
      if (file.folderId === null) entry.uploads.push(file.id)
      else if (file.path !== null) entry.paths.push(file.path)
    }
    return found
  }
}

// One live definition per store, built the first time the store is asked and subscribed for the store's life.
const reads = new WeakMap<object, () => Map_>()

const readerOf = (store: LakeStore["Service"]): (() => Map_) => {
  const known = reads.get(store)
  if (known !== undefined) return known
  const def = store.live(openHoldersQuery)
  store.subscribe(def, () => {})
  const read = () => store.read(def)
  reads.set(store, read)
  return read
}

/**
 * `namesOf(contentId)` for a store: the names of the content's open holders. `uploadName` gives an upload's name as
 * `UploadNames.ts` keeps it (`""` for none, which is left out).
 */
export const makeNamesOf = (store: LakeStore["Service"], uploadName: (fileId: string) => string) => {
  const read = readerOf(store)
  return (contentId: string): NamesOfContent => {
    const holders = read().get(contentId)
    if (holders === undefined) return { names: [], leftOut: 0 }
    return listNames([...holders.paths, ...holders.uploads.map(uploadName)])
  }
}
