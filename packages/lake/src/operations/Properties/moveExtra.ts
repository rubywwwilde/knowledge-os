// Moves an extra field of an individual object among its extra fields. Every extra field without
// a record first gets one at its current position. A record ⟨P, object⟩ in *fields* on the object
// itself is stored only when an extra field needs it (docs/model.md, "Extra field").
import { Effect } from "effect"
import type { LakeService } from "../../Lake.ts"
import { ChangeRefused } from "../../Errors.ts"
import { lastValidKey } from "../../Order.ts"
import { label, require } from "../internal/checks.ts"
import { recordEvents, recordKeys } from "../internal/links.ts"
import { operation } from "../internal/operation.ts"
import { planMove, validOrNull } from "../internal/order.ts"

export interface MoveExtraInput {
  // The individual object whose extra field moves.
  readonly id: string
  readonly propertyId: string
  // The extra field to put it right after, or null to put it first.
  readonly after: string | null
}

export const moveExtra = operation("Properties.moveExtra", Effect.fnUntraced(function*(lake: LakeService, input: MoveExtraInput) {
  const read = lake.read
  const object = yield* require(read, input.id)
  if (!read.isIndividual(object)) {
    return yield* new ChangeRefused({
      id: object.id,
      message: `${label(read, object)} isn't an individual object, so its extra fields can't be moved.`
    })
  }
  const extras = read.valuesOf(object).extra
  const isExtra = (propertyId: string) => extras.some((extra) => extra.property.id === propertyId)
  if (!isExtra(input.propertyId)) {
    return yield* new ChangeRefused({
      id: object.id,
      message: `${input.propertyId} isn't an extra field of ${label(read, object)}. A type's fields are moved on the type.`
    })
  }
  if (input.after !== null && (input.after === input.propertyId || !isExtra(input.after))) {
    return yield* new ChangeRefused({
      id: object.id,
      message: `${input.after} isn't another extra field of ${label(read, object)}, so the field can't go after it.`
    })
  }
  const records = recordKeys(read, object.id)
  const keyOf = new Map(records.map((record) => [record.relationId, record.order]))
  const changes = planMove(
    extras.map((extra) => ({
      id: extra.property.id,
      key: extra.recordId === null ? null : validOrNull(keyOf.get(extra.recordId))
    })),
    lastValidKey(records.map((record) => record.order)),
    input.propertyId,
    input.after
  )
  if (changes === undefined) return
  yield* lake.commit(...recordEvents(read, object.id, extras, changes))
}))
