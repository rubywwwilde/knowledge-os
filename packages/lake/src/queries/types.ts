// Types and the fields they give their elements.
import type { LakeObject, Value } from "../Read.ts"
import { isSystemObject, SystemPropertyId, SystemTypeId } from "../SystemObjects.ts"
import { query } from "./query.ts"

// The types people made: every type under `#thing`, by the rule the operations use for the types
// that hold individual objects (Read.ts, `isThingType`), trash left out, in creation order. A
// type left in a loop by two merged offline moves counts too.
export const thingTypes = query("thingTypes", (read): ReadonlyArray<LakeObject> =>
  read.elementsOf(SystemTypeId.type).filter((type) => !isSystemObject(type.id) && read.isThingType(type.id))
)

// The fields the elements of a type show, in order: those its supertypes record first, then its
// own. Empty for what isn't a type.
export const fieldsOf = query("fieldsOf", (read, typeId: string): ReadonlyArray<LakeObject> => {
  const type = read.find(typeId)
  return type === undefined || !read.isType(type) ? [] : read.fieldsOf([typeId])
})

// The records ⟨property, object⟩ in *fields* on the object itself, in their order, those of a
// property in the trash left out. On a type, they are the fields it records for its elements.
export const recordsOn = query("recordsOn", (read, id: string): ReadonlyArray<Value> =>
  read.valuesOfProperty(id, SystemPropertyId.fields).filter((record) => !record.object.trashed)
)
