// A choice in a value picker: adds an object that exists, a number, a date, or a new object
// named by the text, to a property of an object (Values.add, one commit). Done, the picker stays
// open, empty, on the line under the new value, so the next value is one more choice away; Enter
// with nothing typed or Escape closes it (docs/model.md, "Inline editing"). Refused, it stays with
// the text and the reason.
import { Values } from "@knowledge-os/lake/operations"
import { Data, Effect } from "effect"
import { type Editor, settle } from "../../screen/editors.ts"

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
      () => Effect.void
    )
  })
}
