// The person moved focus away from the element the app had put it on, so the app no longer
// wants it there (src/screen/focus.ts). Nothing happens when focus was meant for another element.
import { Data, Effect } from "effect"
import { releaseFocus } from "../../screen/editors.ts"

const tag = "screen:releaseFocus"

export class ReleaseFocus extends Data.TaggedClass(tag)<{ readonly key: string }> {
  static readonly tag = tag
  static readonly handle = Effect.fn(tag)(function*(command: ReleaseFocus) {
    yield* releaseFocus(command.key)
  })
}
