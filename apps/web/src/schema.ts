// The schema as the web app knows it. Every page reads it from here, and a page
// that changes the schema awaits `reloadSchema` afterwards.
//
// The types live in a store that each load is merged into by ID. A type that is still
// there keeps its object, so the rows drawn for it stay in the page: a rename redraws
// one name, and a row being renamed keeps its draft and its focus.
import type { Type, TypeId } from "@knowledge-os/domain/Type"
import { createResource, createRoot } from "solid-js"
import { createStore, reconcile } from "solid-js/store"
import { callApi } from "./api.ts"

const [loaded, setLoaded] = createStore<{ types: Array<Type> }>({ types: [] })

const load = async () => {
  const result = await callApi((client) => client.schema.get_schema())
  if (result.ok) {
    setLoaded("types", reconcile([...result.value.types], { key: "id" }))
  }
  return result
}

// The outcome of the latest load: the types, or the server's message.
const [schema, { refetch }] = createRoot(() => createResource(load))

export { schema }

export const reloadSchema = async (): Promise<void> => {
  await refetch()
}

// An agent can change the schema over MCP while the app is open, so coming back to
// the window loads it again.
window.addEventListener("focus", () => void reloadSchema())

// Sorted by name, as the server returns them. Empty until the schema has loaded; after
// a failed reload, the types of the last load that worked.
export const types = (): ReadonlyArray<Type> => loaded.types

export const typeById = (id: string): Type | undefined => types().find((type) => type.id === id)

export const subtypesOf = (parentId: TypeId | null): ReadonlyArray<Type> =>
  types().filter((type) => type.parentId === parentId)
