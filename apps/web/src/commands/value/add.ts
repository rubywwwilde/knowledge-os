// A choice in a value picker: adds an object that exists, a number, a date, or a new object
// named by the text, to a property of an object (Values.add, one commit). Done, the picker closes
// and focus goes back to its "Add a value"; refused, it stays with the text and the reason.
import { Values } from "@knowledge-os/lake/operations"
import { Data, Effect } from "effect"
import { closePicker, type Editor, settle } from "../../screen/editors.ts"

const tag = "value:add"

export class Add extends Data.TaggedClass(tag)<{
  readonly editor: Editor
  readonly objectId: string
  readonly propertyId: string
  readonly value: Values.ValueInput
}> {
  static readonly tag = tag
  static readonly handle = Effect.fn(tag)(function*(command: Add) {
    yield* settle(
      command.editor,
      Values.add({ id: command.objectId, propertyId: command.propertyId, value: command.value }),
      () => closePicker(command.editor.key, true)
    )
  })
}
