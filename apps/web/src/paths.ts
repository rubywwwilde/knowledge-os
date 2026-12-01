// The app's paths, so the pages and the navigation build and read them the same way. App.tsx
// declares the matching routes.

// The Library and its tabs. `/library` alone, and `/schema` from before the Library, go to the
// Types tab.
export const LIBRARY_PATH = "/library"
export const LIBRARY_TYPES_PATH = "/library/types"
export const LIBRARY_PROPERTIES_PATH = "/library/properties"

export const isLibraryPath = (pathname: string): boolean => /^\/library(\/|$)/.test(pathname)

// A type's page opens on its Objects tab; its Settings tab has its own address.
export const typePath = (id: string): string => `/types/${id}`
export const typeSettingsPath = (id: string): string => `/types/${id}/settings`

// The ID in the path of a type's page, on either tab, otherwise undefined. For parts of a layout
// that sit outside the route and so can't read its parameters, such as a breadcrumb.
export const typeIdInPath = (pathname: string): string | undefined =>
  /^\/types\/([^/]+)(?:\/settings)?\/?$/.exec(pathname)?.[1]

export const objectPath = (id: string): string => `/objects/${id}`

// A folder's page lists its files in a table; its Tree tab, the one other tab of an object's
// page, has its own address (src/folderFiles.tsx). The route takes no other tab name.
export const OBJECT_TABS = ["tree"]
export const folderTreePath = (id: string): string => `/objects/${id}/tree`

export const objectIdInPath = (pathname: string): string | undefined =>
  /^\/objects\/([^/]+)(?:\/tree)?\/?$/.exec(pathname)?.[1]

// The page a path shows: the path itself, without the tab of a folder's files, which is under the
// page's sheet. Opening that tab is no new page, so it doesn't bring the page to its top
// (src/Layout.tsx).
export const pageOfPath = (pathname: string): string => {
  const id = objectIdInPath(pathname)
  return id === undefined ? pathname : objectPath(id)
}

// The search page: the question is in the address, `/search?q=<question>`, so a reload asks again and
// Back returns to the results (src/searchPage.tsx).
export const SEARCH_PATH = "/search"
export const searchPath = (query: string): string => `${SEARCH_PATH}?q=${encodeURIComponent(query)}`
export const isSearchPath = (pathname: string): boolean => /^\/search\/?$/.test(pathname)

// A passage a search found, as the address of the file's page carries it: the content the search
// ran on, the note it ran on and where the passage lies in that note, in UTF-8 bytes
// (src/notePassage.ts). The Note panel marks it (src/notePanel.tsx).
export interface PassageAddress {
  readonly content: string
  readonly note: string
  readonly at: number
  readonly bytes: number
}

export const passagePath = (fileId: string, passage: PassageAddress): string => {
  const query = new URLSearchParams({
    content: passage.content,
    note: passage.note,
    at: String(passage.at),
    bytes: String(passage.bytes)
  })
  return `${objectPath(fileId)}?${query.toString()}`
}

const digest = /^sha256:[0-9a-f]{64}$/
const count = /^(?:0|[1-9][0-9]*)$/

// The passage in a page's query, or undefined when a parameter is missing or malformed: the page
// then shows as it does with no passage.
export const passageInSearch = (search: string): PassageAddress | undefined => {
  const query = new URLSearchParams(search)
  const content = query.get("content")
  const note = query.get("note")
  const at = query.get("at")
  const bytes = query.get("bytes")
  if (content === null || note === null || at === null || bytes === null) return undefined
  if (!digest.test(content) || !digest.test(note) || !count.test(at) || !count.test(bytes)) return undefined
  const atNumber = Number(at)
  const bytesNumber = Number(bytes)
  if (!Number.isSafeInteger(atNumber) || !Number.isSafeInteger(bytesNumber)) return undefined
  return { content, note, at: atNumber, bytes: bytesNumber }
}
