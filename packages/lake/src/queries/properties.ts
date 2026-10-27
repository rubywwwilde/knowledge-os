// Properties.
import type { Named } from "../Read.ts"
import { SystemRelationClassId } from "../SystemObjects.ts"
import { query } from "./query.ts"

// The properties people made, trash left out, in creation order. The built-in ones belong to the
// schema's own fields.
export const properties = query("properties", (read): ReadonlyArray<Named> => read.propertyNames())

// The IDs of the types a property's values are expected to have, in order: `#number` for
// numbers, `#date` for dates, types of objects, or none for any object (docs/model.md,
// "Expected type").
export const expectedTypesOf = query("expectedTypesOf", (read, propertyId: string): ReadonlyArray<string> =>
  read.linkedInPlace0(SystemRelationClassId.expectedTypes, propertyId)
)
