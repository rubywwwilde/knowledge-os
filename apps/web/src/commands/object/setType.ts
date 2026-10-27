// The object page's type select: replaces the object's types with one (Objects.setType). A
// refusal shows under the select until the next change.
import { Objects } from "@knowledge-os/lake/operations"
import { Data, Effect } from "effect"
import { settle } from "../../screen/editors.ts"
import { keys } from "../../screen/keys.ts"

const tag = "object:setType"

export class SetType extends Data.TaggedClass(tag)<{ readonly objectId: string; readonly typeId: string }> {
  static readonly tag = tag
  static readonly handle = Effect.fn(tag)(function*(command: SetType) {
    const editor = { key: keys.typeChoice(command.objectId), text: command.typeId }
    yield* settle(editor, Objects.setType({ id: command.objectId, typeId: command.typeId }), () => Effect.void)
  })
}
