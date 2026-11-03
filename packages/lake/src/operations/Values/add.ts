// Adds a value to a property of an object, in one commit: an object that exists, a number or a
// date (created if this device doesn't have it), or a new object made on the spot (docs/model.md,
// "Inline editing"). The value goes in the property's place of its relation class, the object in
// the other. Adding a value the property already has changes nothing.
import { Effect } from "effect"
import type { LakeService } from "../../Lake.ts"
import type { LakeObject } from "../../Read.ts"
import { require, requireProperty } from "../internal/checks.ts"
import { checkLink, linkEvents } from "../internal/links.ts"
import { operation } from "../internal/operation.ts"
import { valueEnds, valueEvents, type ValueInput } from "../internal/values.ts"

export type { ValueInput } from "../internal/values.ts"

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

export const add = operation("Values.add", Effect.fnUntraced(function*(lake: LakeService, input: AddInput) {
  const read = lake.read
  const { place, property } = yield* requireProperty(read, input.propertyId, input.id, "it isn't a field to add a value to")
  const value = yield* valueEvents(lake, property, input.value)
  const objectIds = valueEnds(place.place, input.id, value.id)
  yield* checkLink(read, place.relationClassId, objectIds, value.fresh)
  const linked = linkEvents(read, place.relationClassId, objectIds, new Map())
  yield* lake.commit(...value.events, ...linked.events)
  const added: Added = {
    relation: yield* require(read, linked.id).pipe(Effect.orDie),
    value: yield* require(read, value.id).pipe(Effect.orDie)
  }
  return added
}))
