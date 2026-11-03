// Adds a value to a property of an object, in one commit: an object that exists, a number or a
// date (created if this device doesn't have it), or a new object made on the spot (docs/model.md,
// "Inline editing"). The value goes in the property's place of its relation class, the object in
// the other.
//
// Where it goes among the property's values on the object (docs/model.md, "Value order"): at the
// end, or, with `after`, right after that value, or first when `after` is null, as Relations.move
// places a value. Adding a value the property already has changes nothing, unless `after` says
// where it goes: then it moves there. On the value's own side its relation goes at the end, as
// any new link does.
import { Effect } from "effect"
import { ChangeRefused } from "../../Errors.ts"
import { draft, type LakeService } from "../../Lake.ts"
import { lastValidKey } from "../../Order.ts"
import type { LakeObject, Read } from "../../Read.ts"
import { relationId } from "../../RelationId.ts"
import { label, require, requireProperty } from "../internal/checks.ts"
import { checkLink, linkEvents } from "../internal/links.ts"
import { operation } from "../internal/operation.ts"
import { planMove, validOrNull, withFreshKeys } from "../internal/order.ts"
import { valueEnds, valueEvents, type ValueInput } from "../internal/values.ts"

export type { ValueInput } from "../internal/values.ts"

export interface AddInput {
  // The object that shows the property.
  readonly id: string
  readonly propertyId: string
  readonly value: ValueInput
  // The relation of the value to put the new one right after, or null to put it first. Left out,
  // the new value goes at the end.
  readonly after?: string | null | undefined
}

export interface Added {
  // The relation that links the value.
  readonly relation: LakeObject
  readonly value: LakeObject
}

export const add = operation("Values.add", Effect.fnUntraced(function*(lake: LakeService, input: AddInput) {
  const read = lake.read
  const { place, property } = yield* requireProperty(read, input.propertyId, input.id, "it isn't a field to add a value to")
  const valuePlace = place.place as 0 | 1
  const value = yield* valueEvents(lake, property, input.value)
  const objectIds = valueEnds(valuePlace, input.id, value.id)
  yield* checkLink(read, place.relationClassId, objectIds, value.fresh)
  const id = relationId(place.relationClassId, objectIds[0], objectIds[1])
  const moves = input.after === undefined
    ? undefined
    : yield* positionOf(read, { relationClassId: place.relationClassId, place: valuePlace, objectId: input.id }, id, input.after)
  const own = moves?.get(id)
  const linked = linkEvents(read, place.relationClassId, objectIds, new Map(), own === undefined ? undefined : { place: valuePlace, key: own })
  const others = [...(moves ?? [])].filter(([moved]) => moved !== id)
    .map(([moved, order]) => draft("v1.RelationMoved", { id: moved, place: valuePlace, order }))
  if (value.events.length + linked.events.length + others.length === 0) {
    const unchanged: Added = { relation: yield* require(read, id).pipe(Effect.orDie), value: yield* require(read, value.id).pipe(Effect.orDie) }
    return unchanged
  }
  yield* lake.commit(...value.events, ...others, ...linked.events)
  const added: Added = {
    relation: yield* require(read, linked.id).pipe(Effect.orDie),
    value: yield* require(read, value.id).pipe(Effect.orDie)
  }
  return added
}))

// The keys that change to put the relation `id` right after `after`, or first, among the values
// on the object: its own key, and fresh keys for values whose key counts as missing (planMove).
// A relation that is new, or in the trash, is placed as if it were the last value. Undefined when
// it is already there.
const positionOf = Effect.fnUntraced(function*(
  read: Read,
  side: { readonly relationClassId: string; readonly place: 0 | 1; readonly objectId: string },
  id: string,
  after: string | null
) {
  const all = read.siblings(side.relationClassId, side.place, side.objectId)
  const live = all.filter((sibling) => !sibling.trashed && sibling.relationId !== id)
  if (after !== null && after !== id && !live.some((sibling) => sibling.relationId === after)) {
    const object = yield* require(read, side.objectId)
    return yield* new ChangeRefused({
      id: after,
      message: `${after} isn't a value of this property on ${label(read, object)}, so the new value can't go after it.`
    })
  }
  if (after === id) return undefined
  const current = all.find((sibling) => sibling.relationId === id)
  const slots = [
    ...live.map((sibling) => ({ id: sibling.relationId, key: validOrNull(sibling.order) })),
    { id, key: current === undefined || current.trashed ? null : validOrNull(current.order) }
  ].sort((a, b) => a.key === null ? (b.key === null ? 0 : 1) : b.key === null ? -1 : a.key < b.key ? -1 : a.key > b.key ? 1 : 0)
  const floor = lastValidKey(all.map((sibling) => sibling.order))
  const planned = planMove(slots, floor, id, after)
  if (planned !== undefined || (current !== undefined && !current.trashed)) return planned
  // Asked for the end, where a new or restored relation already stands among the slots: it gets
  // a fresh key there, so a restored one doesn't come back in its old place.
  return new Map(withFreshKeys(slots, floor).filter((slot) => slot.fresh).map((slot) => [slot.id, slot.key]))
})
