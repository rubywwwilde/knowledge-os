// Adds a value to a property of an object, in one commit: an object that exists, a number or a
// date (created if this device doesn't have it), or a new object made on the spot (docs/model.md,
// "Inline editing"). The value goes in the property's place of its relation class, the object in
// the other. Adding a value the property already has changes nothing.
import { Effect } from "effect"
import { draft, type Draft, type LakeService } from "../../Lake.ts"
import type { LakeObject, Read } from "../../Read.ts"
import { SystemPropertyId, SystemTypeId } from "../../SystemObjects.ts"
import { require, requireProperty } from "../internal/checks.ts"
import { checkLink, linkEvents } from "../internal/links.ts"
import { literalEvents } from "../internal/literals.ts"
import { operation } from "../internal/operation.ts"

export type ValueInput =
  | { readonly objectId: string }
  | { readonly number: string }
  | { readonly date: string }
  // A new object with this name.
  | { readonly newObject: string }

export interface AddInput {
  // The object that shows the property.
  readonly id: string
  readonly propertyId: string
  readonly value: ValueInput
}

export interface Added {
  // The relation that links the value.
  readonly relation: LakeObject
  readonly value: LakeObject
}

// The type a new object made as a value gets: the property's expected type when it is `#thing`
// or under it and not in the trash, otherwise `#thing`.
const typeForNewValue = (read: Read, property: LakeObject): string =>
  (read.valuesOf(property).fields.find((entry) => entry.property.id === SystemPropertyId.expectedTypes)?.values ?? [])
    .map((value) => value.object)
    .find((type) => !type.trashed && read.isThingType(type.id))?.id ?? SystemTypeId.thing

export const add = operation("Values.add", Effect.fnUntraced(function*(lake: LakeService, input: AddInput) {
  const read = lake.read
  const { place, property } = yield* requireProperty(read, input.propertyId, input.id, "it isn't a field to add a value to")
  const events: Array<Draft> = []
  const fresh = new Set<string>()
  let valueId: string
  if ("objectId" in input.value) {
    valueId = input.value.objectId
  } else if ("newObject" in input.value) {
    valueId = yield* lake.newId
    fresh.add(valueId)
    events.push(draft("v1.ObjectCreated", { id: valueId, typeId: typeForNewValue(read, property), name: input.value.newObject.trim() }))
  } else {
    const literal = "number" in input.value
      ? yield* literalEvents(read, "number", input.value.number)
      : yield* literalEvents(read, "date", input.value.date)
    valueId = literal.id
    if (literal.events.length > 0) fresh.add(valueId)
    events.push(...literal.events)
  }
  const objectIds = place.place === 0 ? [valueId, input.id] as const : [input.id, valueId] as const
  yield* checkLink(read, place.relationClassId, objectIds, fresh)
  const linked = linkEvents(read, place.relationClassId, objectIds, new Map())
  yield* lake.commit(...events, ...linked.events)
  const added: Added = {
    relation: yield* require(read, linked.id).pipe(Effect.orDie),
    value: yield* require(read, valueId).pipe(Effect.orDie)
  }
  return added
}))
