// Adds a type to an individual object, after its other types.
import { Effect } from "effect"
import { draft, type LakeService } from "../../Lake.ts"
import { require, requireThing, requireThingType } from "../internal/checks.ts"
import { operation } from "../internal/operation.ts"
import { type TypeInput, typeAdded } from "../internal/types.ts"

export const addType = operation("Objects.addType", Effect.fnUntraced(function*(lake: LakeService, input: TypeInput) {
  const read = lake.read
  const object = yield* require(read, input.id)
  yield* requireThing(read, object)
  const type = yield* requireThingType(read, input.typeId, "a type of an object", object.id)
  if (object.typeIds.includes(type.id)) return object
  // An object left showing only the type removed last, after two merged
  // removals, keeps that type when another is added: it is added back
  // in the same commit, at its old position.
  const kept = object.typeIds[0]
  const keep = kept !== undefined && read.keepsOnlyRemovedType(object.id)
    ? [draft("v1.ObjectTypeAdded", { id: object.id, typeId: kept, order: read.typeOrder(object.id, kept) })]
    : []
  yield* lake.commit(...keep, typeAdded(read, object, type.id))
  return yield* require(read, object.id).pipe(Effect.orDie)
}))

