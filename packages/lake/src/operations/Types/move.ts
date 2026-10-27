// Moves a type under another direct supertype. A type can't go under itself or its own subtypes.
import { Effect } from "effect"
import { ChangeRefused } from "../../Errors.ts"
import { draft, type LakeService } from "../../Lake.ts"
import { label, require, requireNotSystem, requireThingType, tag } from "../internal/checks.ts"
import { operation } from "../internal/operation.ts"

export interface MoveInput {
  readonly id: string
  readonly supertypeId: string
}

export const move = operation("Types.move", Effect.fnUntraced(function*(lake: LakeService, input: MoveInput) {
  const read = lake.read
  const type = yield* require(read, input.id)
  if (!read.isType(type)) {
    return yield* new ChangeRefused({ id: type.id, message: `${label(read, type)} isn't a type, so it has no supertype to change.` })
  }
  yield* requireNotSystem(read, type, "moved")
  if (!read.isThingType(type.id)) {
    return yield* new ChangeRefused({ id: type.id, message: `${tag(type)} isn't under #thing and can't be moved.` })
  }
  const supertype = yield* requireThingType(read, input.supertypeId, "a direct supertype", type.id)
  if (supertype.id === type.supertypeId) return type
  if (read.lineage(supertype.id).includes(type.id)) {
    return yield* new ChangeRefused({
      id: type.id,
      message: `${tag(type)} can't go under ${supertype.id === type.id ? "itself" : `its own subtype ${tag(supertype)}`}.`
    })
  }
  yield* lake.commit(draft("v1.TypeSupertypeChanged", { id: type.id, supertypeId: supertype.id }))
  return yield* require(read, type.id).pipe(Effect.orDie)
}))
