// The value Values.add and Values.replace link, from what the caller gave: an object that exists,
// a number or a date (created if this device doesn't have it), a new text, or a new object made
// on the spot.
import { Effect } from "effect"
import type { Draft, LakeService } from "../../Lake.ts"
import type { LakeObject, Read } from "../../Read.ts"
import { SystemPropertyId, SystemTypeId } from "../../SystemObjects.ts"
import { require } from "./checks.ts"
import { literalEvents } from "./literals.ts"
import { individualCreated, newText } from "./texts.ts"

export type ValueInput =
  | { readonly objectId: string }
  | { readonly number: string }
  | { readonly date: string }
  // A new text with this text and format, one of the format types (SystemObjects.ts). Each one
  // is a new object, even when another text has the same text.
  | { readonly text: string; readonly formatId: string }
  // A new object with this name, of the property's expected type. `formatId` is the format it
  // gets when that type makes it a text, such as `#notes` under `#text`: the caller can't be sure
  // which type the Lake picks, so it names the format in case. Any other type takes none.
  | { readonly newObject: string; readonly formatId?: string | undefined }

// The type a new object made as a value gets: the property's expected type when people can give
// it to an object (checks.ts, `requireOpenType`) and it isn't in the trash, otherwise `#thing`.
const typeForNewValue = (read: Read, property: LakeObject): string =>
  (read.valuesOf(property).fields.find((entry) => entry.property.id === SystemPropertyId.expectedTypes)?.values ?? [])
    .map((value) => value.object)
    .find((type) => !type.trashed && (read.isThingType(type.id) || read.isTextType(type.id)))?.id ?? SystemTypeId.thing

// The value's ID, the events that create it when it is new, and the objects those events
// create, which checkLink takes as `fresh`. `property` is the property the value goes to.
export const valueEvents = Effect.fnUntraced(function*(lake: LakeService, property: LakeObject, value: ValueInput) {
  const events: Array<Draft> = []
  const fresh = new Set<string>()
  let id: string
  if ("objectId" in value) {
    id = value.objectId
  } else if ("newObject" in value) {
    id = yield* lake.newId
    fresh.add(id)
    const type = yield* require(lake.read, typeForNewValue(lake.read, property)).pipe(Effect.orDie)
    events.push(...(yield* individualCreated(lake.read, id, type, value.newObject.trim(), value.formatId)))
  } else if ("text" in value) {
    const text = yield* newText(lake.read, lake.newId, value, property.id)
    id = text.id
    fresh.add(id)
    events.push(...text.events)
  } else {
    const literal = "number" in value
      ? yield* literalEvents(lake.read, "number", value.number)
      : yield* literalEvents(lake.read, "date", value.date)
    id = literal.id
    if (literal.events.length > 0) fresh.add(id)
    events.push(...literal.events)
  }
  return { id, events, fresh: fresh as ReadonlySet<string> }
})

// The objects in place 0 and place 1 of the relation that links `valueId` to `objectId`, when
// the property names `propertyPlace`: the value goes in the property's place, the object in the
// other.
export const valueEnds = (propertyPlace: number, objectId: string, valueId: string): readonly [string, string] =>
  propertyPlace === 0 ? [valueId, objectId] : [objectId, valueId]
