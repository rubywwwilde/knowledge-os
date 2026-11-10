// Renames an object, a type or a property. Numbers, dates, relations and texts have no name of
// their own to change. Nothing in the trash is renamed, a type or property included: restore it first.
// This is the only operation that changes a name, so the rule holds everywhere.
import { Effect } from "effect"
import { ChangeRefused } from "../../Errors.ts"
import { draft, type LakeService } from "../../Lake.ts"
import { ObjectName, RequiredName, TypeName } from "../../Name.ts"
import { decodeName, label, require, requireNotSystem, requireNotTrashed } from "../internal/checks.ts"
import { operation } from "../internal/operation.ts"

export interface RenameInput {
  readonly id: string
  readonly name: string
}

export const rename = operation("Objects.rename", Effect.fnUntraced(function*(lake: LakeService, input: RenameInput) {
  const read = lake.read
  const object = yield* require(read, input.id)
  yield* requireNotSystem(read, object, "renamed")
  if (read.isRelation(object)) {
    return yield* new ChangeRefused({ id: object.id, message: `${label(read, object)} has no name to change.` })
  }
  if (read.isText(object)) {
    return yield* new ChangeRefused({
      id: object.id,
      message: `${label(read, object)} has no name to change. Change its text instead.`
    })
  }
  if (read.isNumberOrDate(object)) {
    return yield* new ChangeRefused({
      id: object.id,
      message: `${object.name} is a value, and its name is its value. Link another value instead.`
    })
  }
  yield* requireNotTrashed(read, object, "renamed")
  // A relation class is a type and follows the type rules.
  const rule = read.isProperty(object) ? RequiredName : read.isType(object) ? TypeName : ObjectName
  const name = yield* decodeName(input.name, rule)
  // The same name changes nothing, so there is nothing to commit.
  if (name === object.name) return object
  yield* lake.commit(draft("v1.ObjectRenamed", { id: object.id, name }))
  return yield* require(read, object.id).pipe(Effect.orDie)
}))
