// Moves a relation's end in `place` among the values on the object in the other place.
import { Effect } from "effect"
import { ChangeRefused } from "../../Errors.ts"
import { draft, type LakeService } from "../../Lake.ts"
import { lastValidKey } from "../../Order.ts"
import { label, require } from "../internal/checks.ts"
import { operation } from "../internal/operation.ts"
import { planMove, validOrNull } from "../internal/order.ts"

export interface MoveInput {
  // The relation whose end in `place` moves among the values on the object in
  // the other place.
  readonly id: string
  readonly place: 0 | 1
  // The relation to put it right after, or null to put it first.
  readonly after: string | null
}

export const move = operation("Relations.move", Effect.fnUntraced(function*(lake: LakeService, input: MoveInput) {
  const read = lake.read
  const relation = yield* require(read, input.id)
  if (!read.isRelation(relation)) {
    return yield* new ChangeRefused({ id: relation.id, message: `${label(read, relation)} isn't a relation, so it isn't a value to move.` })
  }
  if (relation.trashed) {
    return yield* new ChangeRefused({ id: relation.id, message: `${label(read, relation)} is in the trash. Restore it before moving it.` })
  }
  const relationClassId = relation.typeIds[0] ?? ""
  const other = read.endsOf([relation.id]).find((end) => end.place !== input.place)
  if (other === undefined) {
    return yield* new ChangeRefused({ id: relation.id, message: `${label(read, relation)} has no object in place ${1 - input.place}.` })
  }
  const all = read.siblings(relationClassId, input.place, other.objectId)
  const live = all.filter((sibling) => !sibling.trashed)
  if (input.after !== null && (input.after === relation.id || !live.some((sibling) => sibling.relationId === input.after))) {
    return yield* new ChangeRefused({
      id: relation.id,
      message: `${input.after} isn't another value next to ${label(read, relation)}, so it can't go after it.`
    })
  }
  const changes = planMove(
    live.map((sibling) => ({ id: sibling.relationId, key: validOrNull(sibling.order) })),
    lastValidKey(all.map((sibling) => sibling.order)),
    relation.id,
    input.after
  )
  if (changes === undefined) return
  yield* lake.commit(...[...changes].map(([id, order]) => draft("v1.RelationMoved", { id, place: input.place, order })))
}))
