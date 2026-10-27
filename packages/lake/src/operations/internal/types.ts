// The events that change an individual object's types: `#thing` or any type under it, in any
// direction. An object keeps at least one. Adding or removing a type writes and removes no
// values.
import { draft } from "../../Lake.ts"
import { keyAfter, lastValidKey } from "../../Order.ts"
import type { LakeObject, Read } from "../../Read.ts"

export interface TypeInput {
  readonly id: string
  readonly typeId: string
}

// The event that adds a type at the end of the object's types.
export const typeAdded = (read: Read, object: LakeObject, typeId: string) =>
  draft("v1.ObjectTypeAdded", { id: object.id, typeId, order: keyAfter(lastValidKey(read.typeOrders(object.id))) })
