// Brings an object back from the trash, a relation class with both its properties.
import { Effect } from "effect"
import { draft, type LakeService } from "../../Lake.ts"
import { require } from "../internal/checks.ts"
import { operation } from "../internal/operation.ts"
import { type TrashInput, trashGroup } from "../internal/trash.ts"

export const restore = operation("Objects.restore", Effect.fnUntraced(function*(lake: LakeService, input: TrashInput) {
  const read = lake.read
  const object = yield* require(read, input.id)
  const members = read.findAll(trashGroup(read, object))
  const ids = [...members.values()].filter((member) => member.trashed).map((member) => member.id)
  yield* lake.commit(...ids.map((id) => draft("v1.ObjectRestored", { id })))
  return yield* require(read, object.id).pipe(Effect.orDie)
}))
