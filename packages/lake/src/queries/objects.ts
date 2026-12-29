// Objects and their values.
import type { LakeObject, ObjectValues, Value } from "../Read.ts"
import { query } from "./query.ts"

export const object = query("object", (read, id: string): LakeObject | undefined => read.find(id))

// The object, when it is an individual object, such as a book or a text, not in the trash: an
// element of `#thing`. These are the objects that have a page.
export const individual = query("individual", (read, id: string): LakeObject | undefined => {
  const found = read.find(id)
  return found !== undefined && !found.trashed && read.isIndividual(found) ? found : undefined
})

// The first objects that aren't built in, in creation order, those in the trash included, and at most three: whether
// somebody, or the graph's setup with its own type and object, has put anything into this Lake.
export const firstOwnObjects = query("firstOwnObjects", (read): ReadonlyArray<LakeObject> => read.firstOwnObjects())

// The fields its types record, each with its values, then its extra fields (docs/model.md,
// "Field" and "Extra field").
export const valuesOf = query("valuesOf", (read, id: string): ObjectValues | undefined => {
  const found = read.find(id)
  return found === undefined ? undefined : read.valuesOf(found)
})

// One property's values on every object that has some, each object's in order: what `valuesOf`
// gives in that property's field, on all of them at once, as a table sorting by the property
// reads them. An object without values isn't listed.
export const valuesOfPropertyOnAll = query(
  "valuesOfPropertyOnAll",
  (read, propertyId: string): ReadonlyArray<{ readonly id: string; readonly values: ReadonlyArray<Value> }> =>
    [...read.valuesOfPropertyOnAll(propertyId)].map(([id, values]) => ({ id, values }))
)

// The objects of a type and of its subtypes, trash left out, in creation order. Relations only
// for `#relation` or a type under it. Empty for what isn't a type.
export const elementsOf = query("elementsOf", (read, typeId: string): ReadonlyArray<LakeObject> => {
  const type = read.find(typeId)
  return type === undefined || !read.isType(type) ? [] : read.elementsOf(typeId)
})
