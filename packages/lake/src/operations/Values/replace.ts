// Replaces one value of an object's property with another, in one commit: links the new value at
// the old value's place among the values on the object, and trashes the old value's relation
// (docs/model.md, "Value order"). The web app replaces a number or a date edited in place this
// way, since a number or a date itself never changes.
//
// - The same value as the old one changes nothing and commits nothing.
// - A value the property already has elsewhere on the object moves into the old value's place,
//   so the rule "a replaced value takes the old value's place" holds without exception.
// - A value whose relation is in the trash, as after a removal on another device, is refused, as
//   Relations.move refuses it: restore it first.
// - On the new value's own side its relation goes at the end, as any new link does; a relation
//   restored from the trash keeps its old place there.
// - A relation whose two objects are both this object shows on two of its properties; it is
//   replaced as a value of the property of place 1.
import { Effect } from "effect"
import { ChangeRefused } from "../../Errors.ts"
import { draft, type LakeService } from "../../Lake.ts"
import { keyBetween } from "../../Order.ts"
import { relationId } from "../../RelationId.ts"
import { label, require, requireNotSystem, requireNotTrashed } from "../internal/checks.ts"
import { checkLink, linkEvents } from "../internal/links.ts"
import { operation } from "../internal/operation.ts"
import { validOrNull } from "../internal/order.ts"
import { valueEnds, valueEvents, type ValueInput } from "../internal/values.ts"
import type { Added } from "./add.ts"

export interface ReplaceInput {
  // The object that shows the property.
  readonly id: string
  // The relation of the value to replace.
  readonly relationId: string
  readonly value: ValueInput
}

export const replace = operation("Values.replace", Effect.fnUntraced(function*(lake: LakeService, input: ReplaceInput) {
  const read = lake.read
  const object = yield* require(read, input.id)
  const old = yield* require(read, input.relationId)
  if (!read.isRelation(old)) {
    return yield* new ChangeRefused({ id: old.id, message: `${label(read, old)} isn't a relation, so it isn't a value to replace.` })
  }
  yield* requireNotSystem(read, old, "replaced")
  const ends = read.endsOf([old.id])
  const ownPlace = ([0, 1] as const).find((place) => ends.some((end) => end.place === place && end.objectId === object.id))
  if (ownPlace === undefined) {
    return yield* new ChangeRefused({ id: old.id, message: `${label(read, old)} isn't a value on ${label(read, object)}.` })
  }
  yield* requireNotTrashed(read, old, "replaced")
  // The value stands in the other place, the one the property names.
  const valuePlace: 0 | 1 = ownPlace === 0 ? 1 : 0
  const relationClassId = old.typeIds[0] ?? ""
  const property = yield* require(read, read.placesOf(relationClassId)[valuePlace] ?? "")
  const value = yield* valueEvents(lake, property, input.value)
  const objectIds = valueEnds(valuePlace, object.id, value.id)
  if (relationId(relationClassId, objectIds[0], objectIds[1]) === old.id) {
    const same: Added = { relation: old, value: yield* require(read, value.id).pipe(Effect.orDie) }
    return same
  }
  yield* checkLink(read, relationClassId, objectIds, value.fresh)

  // The old value's place: a key after its own and before the next key on this object, trash
  // included, so the new value stands where the old one did and shares no key with it if it
  // is restored. An old key that counts as missing (Order.ts) sorts last, so the new value
  // goes at the end, as a new value does.
  const oldKey = validOrNull(ends.find((end) => end.place === valuePlace)?.order)
  const nextKey = oldKey === null ? null : read.siblings(relationClassId, valuePlace, object.id)
    .map((sibling) => validOrNull(sibling.order))
    .find((key): key is string => key !== null && key > oldKey) ?? null
  const at = oldKey === null ? undefined : { place: valuePlace, key: keyBetween(oldKey, nextKey) }
  const linked = linkEvents(read, relationClassId, objectIds, new Map(), at)

  // No record of an extra property is needed, unlike in Values.remove: the property keeps a
  // value, the new one, so it stays on the object. Its position doesn't move either, because
  // an extra property without a record is placed by the earliest relation ever made with it,
  // and the old relation, in the trash, still counts.
  yield* lake.commit(...value.events, ...linked.events, draft("v1.ObjectTrashed", { id: old.id }))
  const replaced: Added = {
    relation: yield* require(read, linked.id).pipe(Effect.orDie),
    value: yield* require(read, value.id).pipe(Effect.orDie)
  }
  return replaced
}))
