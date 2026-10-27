// The types people create, as the pages draw them, read from the Lake (Queries.thingTypes):
// every type under `#thing`. The system types aren't listed, and `#thing` itself is the top
// level, so a type directly under it has no parent here.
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
}

const byName = new Intl.Collator(undefined, { sensitivity: "base", numeric: true })

const toTypes = (all: ReadonlyArray<Queries.LakeObject>): Array<Type> =>
  all
    .map((type) => ({
      id: type.id,
      name: type.name,
      parentId: type.supertypeId === SystemTypeId.thing ? null : type.supertypeId
    }))
    .sort((a, b) => byName.compare(a.name, b.name) || (a.id < b.id ? -1 : 1))

const [loaded, setLoaded] = createStore<{ types: Array<Type> }>({ types: [] })

createRoot(() =>
  createComputed(() => {
    if (!lakeReady()) return
    setLoaded("types", reconcile(toTypes(live(Queries.thingTypes)), { key: "id" }))
  })
)

// Sorted by name. Empty until the Lake is ready.
export const types = (): ReadonlyArray<Type> => loaded.types

export const typeById = (id: string): Type | undefined => types().find((type) => type.id === id)

export const subtypesOf = (parentId: TypeId | null): ReadonlyArray<Type> =>
  types().filter((type) => type.parentId === parentId)
