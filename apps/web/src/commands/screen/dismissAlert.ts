// Takes the shell's alert away (src/Layout.tsx).
import { Data, Effect } from "effect"
import { alert } from "../../screen/editors.ts"

const tag = "screen:dismissAlert"

export class DismissAlert extends Data.TaggedClass(tag)<{}> {
  static readonly tag = tag
  static readonly handle = Effect.fn(tag)(function*(_command: DismissAlert) {
    yield* alert(null)
  })
}
