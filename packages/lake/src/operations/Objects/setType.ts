// Gives an individual object one type in place of every type it has, in one commit. A refused
// change leaves its types as they were.
//
// A text keeps `#text` and gets the type in place of its own types; `#thing` or `#text` leaves it
// with none of its own. With a format, a text gets that format in place of the one it has, and
// keeps its own types: a text's format is a type of it (docs/model.md, "Format").
//
// A file keeps `#file` the same way; `#thing` or `#file` leaves it with no type of its own. So
// does a folder with `#folder`.
import { Effect } from "effect"
import { draft, type LakeService } from "../../Lake.ts"
import { formatTypeIds, SystemTypeId } from "../../SystemObjects.ts"
import { require, requireOpenType, requireThing, requireTypeFits } from "../internal/checks.ts"
import { operation } from "../internal/operation.ts"
import { formatChanged, requireText } from "../internal/texts.ts"
import { fixedTypes, type TypeInput, typeAdded } from "../internal/types.ts"

export const setType = operation("Objects.setType", Effect.fnUntraced(function*(lake: LakeService, input: TypeInput) {
  const read = lake.read
  if (formatTypeIds.has(input.typeId)) {
    // As its words, a text's format doesn't change in the trash.
    const text = yield* requireText(read, input.id, "get another format")
    const events = formatChanged(read, text, input.typeId)
    if (events.length === 0) return text
    yield* lake.commit(...events)
    return yield* require(read, text.id).pipe(Effect.orDie)
  }
  const object = yield* require(read, input.id)
  yield* requireThing(read, object)
  // No other object gets `#file` or `#folder`, so each names a type here only for an object that
  // has it already.
  const typeId = input.typeId === read.recordedTypeOf(object) ? SystemTypeId.thing : input.typeId
  const type = yield* requireOpenType(read, typeId, "an object's type", object.id)
  yield* requireTypeFits(read, object, type)
  const fixed = fixedTypes(read, object)
  const add = object.typeIds.includes(type.id) || (fixed.length > 0 && type.id === SystemTypeId.thing) ? [] : [type.id]
  const remove = object.typeIds.filter((typeId) => typeId !== type.id && !fixed.includes(typeId))
  if (add.length + remove.length === 0) return object
  // Adding first means the object never passes through having no type.
  yield* lake.commit(
    ...add.map((typeId) => typeAdded(read, object, typeId)),
    ...remove.map((typeId) => draft("v1.ObjectTypeRemoved", { id: object.id, typeId }))
  )
  return yield* require(read, object.id).pipe(Effect.orDie)
}))
