// Properties.
import type { LakeObject } from "../Read.ts"
import { isSystemObject, SystemPropertyId, SystemTypeId } from "../SystemObjects.ts"
import { query } from "./query.ts"

// The properties people made, trash left out, in creation order. The built-in ones belong to the
// schema's own fields.
export const properties = query("properties", (read): ReadonlyArray<LakeObject> =>
  read.elementsOf(SystemTypeId.property).filter((property) => !isSystemObject(property.id))
)

// The IDs of the types a property's values are expected to have, in order: `#number` for
// numbers, `#date` for dates, types of objects, or none for any object (docs/model.md,
// "Expected type").
export const expectedTypesOf = query("expectedTypesOf", (read, propertyId: string): ReadonlyArray<string> =>
  read.valuesOfProperty(propertyId, SystemPropertyId.expectedTypes).map((value) => value.object.id)
)
