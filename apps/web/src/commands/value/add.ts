// A choice in a value picker: adds an object that exists, a number, a date, or a new object
// named by the text, to a property of an object (Values.add, one commit), where the picker
// stands: at the end, or right after or before a value (`after`, as Values.add takes it). Done,
// an empty picker opens on the line under the new value, so the next value is one more choice
// away and lands after it; Enter with nothing typed or Escape closes it, and Escape gives focus
// to the new value's `+` (docs/model.md, "Inline editing"). Refused, the picker stays with the
// text and the reason.
import { Values } from "@knowledge-os/lake/operations"
import { Data, Effect } from "effect"
import { type Editor, movePicker, settle } from "../../screen/editors.ts"
import { keys, type Place } from "../../screen/keys.ts"

const tag = "value:add"

export class Add extends Data.TaggedClass(tag)<{
  readonly editor: Editor
  readonly place: Place
  readonly objectId: string
  readonly propertyId: string
  readonly value: Values.ValueInput
  readonly after?: string | null | undefined
}> {
  static readonly tag = tag
  static readonly handle = Effect.fn(tag)(function*(command: Add) {
    const { objectId, place, propertyId } = command
    yield* settle(
      command.editor,
      Values.add({ id: objectId, propertyId, value: command.value, after: command.after }),
      (added) =>
        movePicker(
          command.editor.key,
          keys.values(place, objectId, propertyId, { after: added.relation.id }),
          keys.addValue(place, objectId, propertyId, added.relation.id)
        )
    )
  })
}
