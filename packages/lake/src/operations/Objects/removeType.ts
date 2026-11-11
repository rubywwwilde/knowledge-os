// Removes a type from an individual object, which keeps at least one. A text keeps `#text` and its
// format: a text stays a text, and its format changes only by setting another (Objects.setType).
// A file keeps `#file`.
import { Effect } from "effect"
import { ChangeRefused } from "../../Errors.ts"
import { draft, type LakeService } from "../../Lake.ts"
import { label, require, requireThing, tag } from "../internal/checks.ts"
import { operation } from "../internal/operation.ts"
import { fixedTypes, type TypeInput } from "../internal/types.ts"

export const removeType = operation("Objects.removeType", Effect.fnUntraced(function*(lake: LakeService, input: TypeInput) {
  const read = lake.read
  const object = yield* require(read, input.id)
  yield* requireThing(read, object)
  const type = yield* require(read, input.typeId)
  if (!object.typeIds.includes(type.id)) return object
  if (fixedTypes(read, object).includes(type.id)) {
    return yield* new ChangeRefused({
      id: object.id,
      message: read.isFile(object)
        ? `${label(read, object)} is a file, and keeps #file: a file stays a file.`
        : `${label(read, object)} is a text, and keeps #text and its format: a text stays a text, and its format changes only by setting another as its type.`
    })
  }
  if (object.typeIds.length === 1) {
    return yield* new ChangeRefused({
      id: object.id,
      message: `${tag(type)} is the only type of ${label(read, object)}, and an object keeps at least one type. Replace it instead.`
    })
  }
  yield* lake.commit(draft("v1.ObjectTypeRemoved", { id: object.id, typeId: type.id }))
  return yield* require(read, object.id).pipe(Effect.orDie)
}))

