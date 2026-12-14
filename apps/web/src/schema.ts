// The types people create, as the pages draw them, read from the Lake (Queries.thingTypes):
// every type under `#thing`. `#thing` itself is the top level, so a type directly under it has no
// parent here. Of the system types three are drawn, as three more top-level types. People make
// types such as `#notes` under `#text`, and create texts in it (docs/model.md, "Text"). `#file`
// holds the files, which the folder watch and uploads record, and `#folder` the folders the server
// watches; nothing is created in either or put under it (docs/model.md, "File" and "Folder").
//
// The types live in a store that each read is merged into by ID. A type that is still there
// keeps its object, so the rows drawn for it stay in the page: a rename redraws one name, and a
// row being renamed keeps its draft and its focus.
import * as Queries from "@knowledge-os/lake/queries"
import { SystemTypeId } from "@knowledge-os/lake/SystemObjects"
import { createComputed, createRoot } from "solid-js"
import { createStore, reconcile } from "solid-js/store"
import { live } from "./lake/live.ts"
import { lakeReady } from "./lake/runtime.ts"

export type TypeId = string

export interface Type {
  readonly id: TypeId
  readonly name: string
  // The direct supertype, or null when it is `#thing`.
  readonly parentId: TypeId | null
  // True for `#text`, `#file` and `#folder`, the types drawn that people didn't make, and can't
  // rename.
  readonly builtIn: boolean
}

const builtInTypes: ReadonlyArray<Type> = [
  { id: SystemTypeId.text, name: "Text", parentId: null, builtIn: true },
  { id: SystemTypeId.file, name: "File", parentId: null, builtIn: true },
  { id: SystemTypeId.folder, name: "Folder", parentId: null, builtIn: true }
]

const byName = new Intl.Collator(undefined, { sensitivity: "base", numeric: true })

const inNameOrder = (a: Type, b: Type) => byName.compare(a.name, b.name) || (a.id < b.id ? -1 : 1)

const toTypes = (all: ReadonlyArray<Queries.TypeRow>): Array<Type> =>
  all
    .map((type) => ({
      id: type.id,
      name: type.name,
      parentId: type.supertypeId === SystemTypeId.thing ? null : type.supertypeId,
      builtIn: false
    }))
    .sort(inNameOrder)

const [loaded, setLoaded] = createStore<{ types: Array<Type> }>({ types: [] })

createRoot(() =>
  createComputed(() => {
    if (!lakeReady()) return
    setLoaded("types", reconcile(toTypes(live(Queries.thingTypes)), { key: "id" }))
  })
)

// The types people made, sorted by name. Empty until the Lake is ready.
export const types = (): ReadonlyArray<Type> => loaded.types

// A type people made, `#text`, `#file` or `#folder`.
export const typeById = (id: string): Type | undefined =>
  builtInTypes.find((type) => type.id === id) ?? types().find((type) => type.id === id)

// The types directly under a type, or the top-level types, `#text`, `#file` and `#folder` among
// them, sorted by name.
export const subtypesOf = (parentId: TypeId | null): ReadonlyArray<Type> => {
  const under = types().filter((type) => type.parentId === parentId)
  return parentId === null ? [...under, ...builtInTypes].sort(inNameOrder) : under
}
