// Removes a type from an individual object, which keeps at least one.
import { Effect } from "effect"
import { ChangeRefused } from "../../Errors.ts"
import { draft, type LakeService } from "../../Lake.ts"
import { label, require, requireThing, tag } from "../internal/checks.ts"
import { operation } from "../internal/operation.ts"
import type { TypeInput } from "../internal/types.ts"

export const removeType = operation("Objects.removeType", Effect.fnUntraced(function*(lake: LakeService, input: TypeInput) {
  const read = lake.read
  const object = yield* require(read, input.id)
  yield* requireThing(read, object)
  const type = yield* require(read, input.typeId)
  if (!object.typeIds.includes(type.id)) return object
  if (object.typeIds.length === 1) {
    return yield* new ChangeRefused({
      id: object.id,
      message: `${tag(type)} is the only type of ${label(read, object)}, and an object keeps at least one type. Replace it instead.`
    })
  }
  yield* lake.commit(draft("v1.ObjectTypeRemoved", { id: object.id, typeId: type.id }))
  return yield* require(read, object.id).pipe(Effect.orDie)
}))

