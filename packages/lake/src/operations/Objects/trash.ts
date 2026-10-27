// Moves an object to the trash. A relation class goes with both its properties, whichever of the
// three is asked for; trashing a relation removes a value. Trashing something already in the
// trash, or restoring something that isn't, commits nothing.
import { Effect } from "effect"
import { ChangeRefused } from "../../Errors.ts"
import { draft, type LakeService } from "../../Lake.ts"
import { require, requireNotSystem } from "../internal/checks.ts"
import { operation } from "../internal/operation.ts"
import { type TrashInput, trashGroup } from "../internal/trash.ts"

export const trash = operation("Objects.trash", Effect.fnUntraced(function*(lake: LakeService, input: TrashInput) {
  const read = lake.read
  const object = yield* require(read, input.id)
  yield* requireNotSystem(read, object, "moved to the trash")
  if (read.isNumberOrDate(object)) {
    return yield* new ChangeRefused({
      id: object.id,
      message: `${object.name} is a value that never changes and can't be moved to the trash. Remove its relation instead.`
    })
  }
  const members = read.findAll(trashGroup(read, object))
  const ids = [...members.values()].filter((member) => !member.trashed).map((member) => member.id)
  yield* lake.commit(...ids.map((id) => draft("v1.ObjectTrashed", { id })))
  return yield* require(read, object.id).pipe(Effect.orDie)
}))

