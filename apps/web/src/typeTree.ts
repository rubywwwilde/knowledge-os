// Views of the schema that the pages draw: whether it failed to load, a type's ancestors, and
// the whole type tree in reading order. They only read src/schema.ts.
import type { Type, TypeId } from "@knowledge-os/domain/Type"
import { schema, subtypesOf, typeById } from "./schema.ts"

// The server's message when the schema couldn't be loaded, otherwise undefined.
export const loadError = (): string | undefined => {
  const result = schema()
  return result !== undefined && !result.ok ? result.message : undefined
}

// True once the schema has loaded, so a page can tell "no such type" from "still loading".
export const schemaLoaded = (): boolean => schema()?.ok === true

export const parentOf = (type: Type): Type | undefined =>
  type.parentId === null ? undefined : typeById(type.parentId)

// The type's parent, the parent's parent and so on, the top-level type first. A parent never
// changes after creation, so the chain can't loop.
export const ancestorsOf = (type: Type): ReadonlyArray<Type> => {
  const chain: Array<Type> = []
  for (let parent = parentOf(type); parent !== undefined; parent = parentOf(parent)) {
    chain.unshift(parent)
  }
  return chain
}

// The top-level type that the type descends from, or the type itself.
export const rootOf = (type: Type): Type => ancestorsOf(type)[0] ?? type

export interface TreeRow {
  readonly type: Type
  // 0 for the types directly under the starting parent.
  readonly depth: number
}

// Every type under `parentId`, each followed by its own subtypes. Siblings keep the server's
// order, by name.
export const treeRows = (parentId: TypeId | null = null, depth = 0): ReadonlyArray<TreeRow> =>
  subtypesOf(parentId).flatMap((type) => [{ type, depth }, ...treeRows(type.id, depth + 1)])

const conjunction = new Intl.ListFormat("en", { style: "long", type: "conjunction" })

// The types as tags in a sentence: "#books and #articles".
export const tagList = (list: ReadonlyArray<Type>): string => conjunction.format(list.map((type) => `#${type.name}`))
