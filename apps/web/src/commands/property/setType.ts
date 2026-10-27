// A choice in a property's type picker: a type that exists, a new top-level type, `#date`,
// `#number`, or none for any object (Properties.setExpectedType, one commit). Done, the picker
// closes and focus goes where it was opened from.
import { Properties } from "@knowledge-os/lake/operations"
import { Data, Effect } from "effect"
import { closePicker, type Editor, settle } from "../../screen/editors.ts"

const tag = "property:setType"

export class SetType extends Data.TaggedClass(tag)<{
  readonly editor: Editor
  readonly propertyId: string
  readonly type: Properties.ExpectedType | null
}> {
  static readonly tag = tag
  static readonly handle = Effect.fn(tag)(function*(command: SetType) {
    yield* settle(
      command.editor,
      Properties.setExpectedType({ propertyId: command.propertyId, type: command.type }),
      () => closePicker(command.editor.key, true)
    )
  })
}
