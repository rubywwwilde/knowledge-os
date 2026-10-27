// Creates an individual object, such as a book, with a type and a name.
import { Effect } from "effect"
import { draft, type LakeService } from "../../Lake.ts"
import { SystemTypeId } from "../../SystemObjects.ts"
import { require, requireThingType } from "../internal/checks.ts"
import { operation } from "../internal/operation.ts"

export interface CreateInput {
  // A new object may stay unnamed (docs/model.md, "Name").
  readonly name?: string | undefined
  // Defaults to `#thing`. `#thing` or any type under it.
  readonly typeId?: string | undefined
}

export const create = operation("Objects.create", Effect.fnUntraced(function*(lake: LakeService, input: CreateInput) {
  const typeId = input.typeId ?? SystemTypeId.thing
  yield* requireThingType(lake.read, typeId, "the type of a new object", typeId)
  const name = (input.name ?? "").trim()
  const id = yield* lake.newId
  yield* lake.commit(draft("v1.ObjectCreated", { id, typeId, name }))
  return yield* require(lake.read, id).pipe(Effect.orDie)
}))
