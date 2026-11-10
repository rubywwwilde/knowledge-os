// Removes a value from an object's field by trashing its relation. If it was the last value of an
// extra field without a record, the field is recorded first, in the same commit, so it stays on
// the object, empty.
import { Effect } from "effect"
import { ChangeRefused } from "../../Errors.ts"
import { draft, type Draft, type LakeService } from "../../Lake.ts"
import { lastValidKey } from "../../Order.ts"
import { label, require, requireNotSystem } from "../internal/checks.ts"
import { recordEvents, recordKeys } from "../internal/links.ts"
import { operation } from "../internal/operation.ts"
import { validOrNull, withFreshKeys } from "../internal/order.ts"

export interface RemoveInput {
  // The object whose field has the value.
  readonly id: string
  // The value's relation.
  readonly relationId: string
}

export const remove = operation("Values.remove", Effect.fnUntraced(function*(lake: LakeService, input: RemoveInput) {
  const read = lake.read
  const object = yield* require(read, input.id)
  const relation = yield* require(read, input.relationId)
  if (!read.isRelation(relation)) {
    return yield* new ChangeRefused({ id: relation.id, message: `${label(read, relation)} isn't a relation, so it isn't a value.` })
  }
  yield* requireNotSystem(read, relation, "removed")
  const own = read.endsOf([relation.id]).find((end) => end.objectId === object.id)
  if (own === undefined) {
    return yield* new ChangeRefused({ id: relation.id, message: `${label(read, relation)} isn't a value on ${label(read, object)}.` })
  }
  if (relation.trashed) return
  const recorded: Array<Draft> = []
  // Only an individual object keeps an empty extra field. On the other
  // object of the relation, the field goes when its last value does.
  if (read.isIndividual(object)) {
    const propertyId = read.placesOf(relation.typeIds[0] ?? "")[1 - own.place]
    const extras = read.valuesOf(object).extra
    const index = extras.findIndex((extra) => extra.property.id === propertyId)
    const field = extras[index]
    if (
      field !== undefined && field.recordId === null && field.values.length === 1 &&
      field.values[0]?.relationId === relation.id
    ) {
      // Record the field at its current position. The extra fields
      // without a record before it are recorded too, so none of them
      // moves.
      const before = extras.slice(0, index + 1)
      const records = recordKeys(read, object.id)
      const keyOf = new Map(records.map((record) => [record.relationId, record.order]))
      const keyed = withFreshKeys(
        before.map((extra) => ({ id: extra.property.id, key: extra.recordId === null ? null : validOrNull(keyOf.get(extra.recordId)) })),
        lastValidKey(records.map((record) => record.order))
      )
      const keys = new Map(keyed.filter((slot) => slot.fresh).map((slot) => [slot.id, slot.key]))
      recorded.push(...recordEvents(read, object.id, before, keys))
    }
  }
  yield* lake.commit(...recorded, draft("v1.ObjectTrashed", { id: relation.id }))
}))
