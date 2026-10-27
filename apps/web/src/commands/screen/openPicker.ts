// Opens a picker in this tab and gives it focus: a value's, a new property's, a property's type.
// `returnTo` is the element focus goes back to when it closes with focus in it.
import { Data, Effect } from "effect"
import { openPicker } from "../../screen/editors.ts"

const tag = "screen:openPicker"

export class OpenPicker extends Data.TaggedClass(tag)<{ readonly key: string; readonly returnTo: string | null }> {
  static readonly tag = tag
  static readonly handle = Effect.fn(tag)(function*(command: OpenPicker) {
    yield* openPicker(command.key, command.returnTo)
  })
}
