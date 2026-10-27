// An element has left the page (navigation, or its row went away) and nothing took its key
// again: what the tab held under that key ends with it, an open picker, a refusal, an unsaved
// row, focus. A reload doesn't unmount anything, so it keeps them all.
import { Data, Effect } from "effect"
import { endAll } from "../../screen/editors.ts"

const tag = "screen:unmounted"

export class Unmounted extends Data.TaggedClass(tag)<{ readonly key: string }> {
  static readonly tag = tag
  static readonly handle = Effect.fn(tag)(function*(command: Unmounted) {
    yield* endAll(command.key)
  })
}
