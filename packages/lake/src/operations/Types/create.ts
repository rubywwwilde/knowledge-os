// Creates a type, such as books, under another type.
import { Effect } from "effect"
import { draft, type LakeService } from "../../Lake.ts"
import { TypeName } from "../../Name.ts"
import { SystemTypeId } from "../../SystemObjects.ts"
import { decodeName, require, requireThingType } from "../internal/checks.ts"
import { operation } from "../internal/operation.ts"

export interface CreateInput {
  readonly name: string
  // Defaults to `#thing`, which is the top level for the types people create.
  readonly supertypeId?: string | undefined
}

export const create = operation("Types.create", Effect.fnUntraced(function*(lake: LakeService, input: CreateInput) {
  const supertypeId = input.supertypeId ?? SystemTypeId.thing
  yield* requireThingType(lake.read, supertypeId, "the direct supertype of a new type", supertypeId)
  const name = yield* decodeName(input.name, TypeName)
  const id = yield* lake.newId
  yield* lake.commit(draft("v1.ObjectCreated", { id, typeId: SystemTypeId.type, name, supertypeId }))
  return yield* require(lake.read, id).pipe(Effect.orDie)
}))
