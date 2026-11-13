// Views of the types that the pages draw: a type's ancestors and the whole type tree in
// reading order. They only read src/schema.ts.
import { recordedTypeIds, SystemTypeId } from "@knowledge-os/lake/SystemObjects"
import { subtypesOf, type Type, typeById, type TypeId } from "./schema.ts"

export const parentOf = (type: Type): Type | undefined =>
  type.parentId === null ? undefined : typeById(type.parentId)

// The type's parent, the parent's parent and so on, the top-level type first. Two type moves
// merged from two offline devices can make a loop, so the walk stops at a type it has seen.
export const ancestorsOf = (type: Type): ReadonlyArray<Type> => {
  const chain: Array<Type> = []
  for (let parent = parentOf(type); parent !== undefined && parent !== type && !chain.includes(parent); parent = parentOf(parent)) {
    chain.unshift(parent)
  }
  return chain
}

// The top-level type that the type descends from, or the type itself.
export const rootOf = (type: Type): Type => ancestorsOf(type)[0] ?? type

// Whether the type is `#text` or under it: such a type is only for texts, and an object created
// in it is a text (docs/model.md, "Text").
export const isTextType = (type: Type): boolean => rootOf(type).id === SystemTypeId.text

// Whether the type is `#file`: only the folder watch and uploads make its objects, and no type
// goes under it (docs/model.md, "File").
export const isFileType = (type: Type): boolean => type.id === SystemTypeId.file

// Whether the type is `#folder`: only the folder watch makes its objects, and no type goes under
// it (docs/model.md, "Folder").
export const isFolderType = (type: Type): boolean => type.id === SystemTypeId.folder

// Whether the type is one whose objects the server records, `#file` or `#folder`: people create
// nothing in it and put no type under it, and only an object that has it is offered it.
export const isRecordedType = (type: Type): boolean => recordedTypeIds.has(type.id)

export interface TreeRow {
  readonly type: Type
  // 0 for the types directly under the starting parent.
  readonly depth: number
}

// Every type under `parentId`, each followed by its own subtypes. Siblings are in name order.
export const treeRows = (parentId: TypeId | null = null, depth = 0): ReadonlyArray<TreeRow> =>
  subtypesOf(parentId).flatMap((type) => [{ type, depth }, ...treeRows(type.id, depth + 1)])

const conjunction = new Intl.ListFormat("en", { style: "long", type: "conjunction" })

// The types as tags in a sentence: "#books and #articles".
export const tagList = (list: ReadonlyArray<Type>): string => conjunction.format(list.map((type) => `#${type.name}`))
