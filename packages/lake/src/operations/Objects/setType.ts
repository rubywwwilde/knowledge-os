// Gives an individual object one type in place of every type it has, in one commit. A refused
// change leaves its types as they were.
import { Effect } from "effect"
import { draft, type LakeService } from "../../Lake.ts"
import { require, requireThing, requireThingType } from "../internal/checks.ts"
import { operation } from "../internal/operation.ts"
import { type TypeInput, typeAdded } from "../internal/types.ts"

export const setType = operation("Objects.setType", Effect.fnUntraced(function*(lake: LakeService, input: TypeInput) {
  const read = lake.read
  const object = yield* require(read, input.id)
  yield* requireThing(read, object)
  const type = yield* requireThingType(read, input.typeId, "an object's type", object.id)
  if (object.typeIds.length === 1 && object.typeIds[0] === type.id) return object
  // Adding first means the object never passes through having no type.
  yield* lake.commit(
    ...(object.typeIds.includes(type.id) ? [] : [typeAdded(read, object, type.id)]),
    ...object.typeIds.filter((typeId) => typeId !== type.id)
      .map((typeId) => draft("v1.ObjectTypeRemoved", { id: object.id, typeId }))
  )
  return yield* require(read, object.id).pipe(Effect.orDie)
}))
