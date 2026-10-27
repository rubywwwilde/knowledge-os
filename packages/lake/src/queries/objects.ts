// Objects and their values.
import type { LakeObject, ObjectValues } from "../Read.ts"
import { query } from "./query.ts"

export const object = query("object", (read, id: string): LakeObject | undefined => read.find(id))

// The object, when it is an individual object, such as a book, not in the trash: one with a type
// that is `#thing` or under it. These are the objects that have a page.
export const individual = query("individual", (read, id: string): LakeObject | undefined => {
  const found = read.find(id)
  return found !== undefined && !found.trashed && read.isThing(found) ? found : undefined
})

// The fields its types record, each with its values, then its extra fields (docs/model.md,
// "Field" and "Extra field").
export const valuesOf = query("valuesOf", (read, id: string): ObjectValues | undefined => {
  const found = read.find(id)
  return found === undefined ? undefined : read.valuesOf(found)
})

// The objects of a type and of its subtypes, trash left out, in creation order. Relations only
// for `#relation` or a type under it. Empty for what isn't a type.
export const elementsOf = query("elementsOf", (read, typeId: string): ReadonlyArray<LakeObject> => {
  const type = read.find(typeId)
  return type === undefined || !read.isType(type) ? [] : read.elementsOf(typeId)
})
