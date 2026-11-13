// The events that change an individual object's types: `#thing`, `#text` or any type people made
// under either, in any direction. An object keeps at least one. Adding or removing a type writes
// and removes no values.
//
// A text keeps `#text` and its format whatever happens to its other types: those are its fixed
// types. `#text` is set at its creation, and its format changes only for another format
// (docs/model.md, "Text"). Its own types are the types people made, such as `#notes`. For a
// text, `#thing` or `#text` means no type of its own.
//
// A file keeps `#file` the same way, and takes the types people made under `#thing` beside it,
// such as `#invoices`; for a file, `#thing` means no type of its own. So does a folder with
// `#folder`.
import { draft } from "../../Lake.ts"
import { keyAfter, lastValidKey } from "../../Order.ts"
import type { LakeObject, Read } from "../../Read.ts"
import { formatTypeIds, SystemTypeId } from "../../SystemObjects.ts"

export interface TypeInput {
  readonly id: string
  readonly typeId: string
}

// The types of the object that the object operations never add or remove: a text's `#text` and
// its format, a file's `#file` and a folder's `#folder` (SystemObjects.ts, `recordedTypeIds`).
// None for any other object.
export const fixedTypes = (read: Read, object: LakeObject): ReadonlyArray<string> => {
  if (read.isText(object)) {
    return object.typeIds.filter((typeId) => typeId === SystemTypeId.text || formatTypeIds.has(typeId))
  }
  const recorded = read.recordedTypeOf(object)
  return recorded === undefined ? [] : [recorded]
}

// The event that adds a type at the end of the object's types.
export const typeAdded = (read: Read, object: LakeObject, typeId: string) =>
  draft("v1.ObjectTypeAdded", { id: object.id, typeId, order: keyAfter(lastValidKey(read.typeOrders(object.id))) })
