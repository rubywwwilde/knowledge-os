// What goes to the trash and comes back together: a relation class with both its properties,
// whichever of the three is asked for.
import type { LakeObject, Read } from "../../Read.ts"

export interface TrashInput {
  readonly id: string
}

export const trashGroup = (read: Read, object: LakeObject): Array<string> => {
  if (read.isRelationClass(object)) return [object.id, ...read.placesOf(object.id)]
  const place = read.isProperty(object) ? read.placeOf(object.id) : undefined
  return place === undefined ? [object.id] : [place.relationClassId, ...read.placesOf(place.relationClassId)]
}
