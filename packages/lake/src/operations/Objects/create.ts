// Creates an individual object, such as a book, with a type and a name. With `#text` or a type
// under it, the object is a text: it gets `#text`, the format named and the type, and its words
// start empty (docs/model.md, "Text"). This and a property's value (Values.add, as new words or
// as a new object of the property's expected type) are the only ways an object becomes a text.
import { Effect } from "effect"
import { ChangeRefused } from "../../Errors.ts"
import type { LakeService } from "../../Lake.ts"
import { SystemTypeId } from "../../SystemObjects.ts"
import { require, requireOpenType, tag } from "../internal/checks.ts"
import { operation } from "../internal/operation.ts"
import { individualCreated } from "../internal/texts.ts"

export interface CreateInput {
  // A new object may stay unnamed (docs/model.md, "Name").
  readonly name?: string | undefined
  // Defaults to `#thing`. `#thing`, `#text` or a type people made under either.
  readonly typeId?: string | undefined
  // A text's format, one of the format types (SystemObjects.ts). A text has no default format, so
  // a new text needs it; no other object takes one.
  readonly formatId?: string | undefined
}

export const create = operation("Objects.create", Effect.fnUntraced(function*(lake: LakeService, input: CreateInput) {
  const read = lake.read
  const typeId = input.typeId ?? SystemTypeId.thing
  const type = yield* requireOpenType(read, typeId, "the type of a new object", typeId)
  const name = (input.name ?? "").trim()
  if (!read.isTextType(typeId) && input.formatId !== undefined) {
    return yield* new ChangeRefused({
      id: typeId,
      message: `Only a text has a format, and ${tag(type)} isn't #text or under it. Leave the format out, or give the object such a type.`
    })
  }
  const id = yield* lake.newId
  yield* lake.commit(...(yield* individualCreated(read, id, type, name, input.formatId)))
  return yield* require(read, id).pipe(Effect.orDie)
}))
