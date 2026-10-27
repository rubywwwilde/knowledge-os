// A property that exists, taken in a new property's row: records it on the row's object or type
// (Properties.record). Done, the row closes and focus goes to `focusTo`, the property's first
// "Add a value" on an object's page, or back to "+ Add property" where values don't show.
import { Properties } from "@knowledge-os/lake/operations"
import { Data, Effect } from "effect"
import { closePicker, type Editor, focus, settle } from "../../screen/editors.ts"

const tag = "property:record"

export class RecordExisting extends Data.TaggedClass(tag)<{
  readonly editor: Editor
  readonly targetId: string
  readonly propertyId: string
  readonly focusTo: string | null
}> {
  static readonly tag = tag
  static readonly handle = Effect.fn(tag)(function*(command: RecordExisting) {
    yield* settle(
      command.editor,
      Properties.record({ id: command.targetId, propertyId: command.propertyId }),
      () =>
        Effect.andThen(
          closePicker(command.editor.key, true),
          command.focusTo === null ? Effect.void : focus(command.focusTo)
        )
    )
  })
}
