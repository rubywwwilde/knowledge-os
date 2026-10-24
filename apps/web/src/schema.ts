// The types people create, as the pages draw them, read from the Lake (src/lake.ts): every type
// under `#thing`. The system types aren't listed, and `#thing` itself is the top level, so a
// type directly under it has no parent here.
//
// The types live in a store that each read is merged into by ID. A type that is still there
// keeps its object, so the rows drawn for it stay in the page: a rename redraws one name, and a
// row being renamed keeps its draft and its focus.
import type { LakeObject } from "@knowledge-os/lake/Lake"
import { isSystemObject, SystemTypeId } from "@knowledge-os/lake/SystemObjects"
import { createComputed, createRoot } from "solid-js"
import { createStore, reconcile } from "solid-js/store"
import { lakeReady, read } from "./lake.ts"

export type TypeId = string

export interface Type {
  readonly id: TypeId
  readonly name: string
  // The direct supertype, or null when it is `#thing`.
  readonly parentId: TypeId | null
}

const byName = new Intl.Collator(undefined, { sensitivity: "base", numeric: true })

// A type counts when no system type other than `#thing` and `#object` is above it, the rule
// the Lake uses for the types that hold individual objects. Types left in a loop by two merged
// offline moves count too; they have no parent chain to `#thing`, so the tree doesn't show
// them until one is moved out.
const thingTypes = (all: ReadonlyArray<LakeObject>): Array<Type> => {
  const supertypeOf = new Map(all.map((type) => [type.id, type.supertypeId]))
  const counts = (id: string) => {
    const seen = new Set<string>()
    for (let next: string | null | undefined = supertypeOf.get(id); next != null && !seen.has(next); next = supertypeOf.get(next)) {
      seen.add(next)
      if (isSystemObject(next) && next !== SystemTypeId.thing && next !== SystemTypeId.object) return false
    }
    return true
  }
  return all
    .filter((type) => !isSystemObject(type.id) && counts(type.id))
    .map((type) => ({
      id: type.id,
      name: type.name,
      parentId: type.supertypeId === SystemTypeId.thing ? null : type.supertypeId
    }))
    .sort((a, b) => byName.compare(a.name, b.name) || (a.id < b.id ? -1 : 1))
}

const [loaded, setLoaded] = createStore<{ types: Array<Type> }>({ types: [] })

createRoot(() =>
  createComputed(() => {
    if (!lakeReady()) return
    setLoaded("types", reconcile(thingTypes(read((lake) => lake.elementsOf(SystemTypeId.type)) ?? []), { key: "id" }))
  })
)

// Sorted by name. Empty until the Lake is ready.
export const types = (): ReadonlyArray<Type> => loaded.types

export const typeById = (id: string): Type | undefined => types().find((type) => type.id === id)

export const subtypesOf = (parentId: TypeId | null): ReadonlyArray<Type> =>
  types().filter((type) => type.parentId === parentId)
