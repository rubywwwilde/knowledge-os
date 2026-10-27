// Closes a picker without taking a choice: Escape (`refocus`, focus goes back where the picker
// was opened from) or the person leaving it (focus stays where they went). Nothing happens when
// the picker isn't open, as when a choice has closed it already.
import { Data, Effect } from "effect"
import { closePicker } from "../../screen/editors.ts"

const tag = "screen:closePicker"

export class ClosePicker extends Data.TaggedClass(tag)<{ readonly key: string; readonly refocus: boolean }> {
  static readonly tag = tag
  static readonly handle = Effect.fn(tag)(function*(command: ClosePicker) {
    yield* closePicker(command.key, command.refocus)
  })
}
