// A type's arrow in the Library: expands or collapses its subtypes, for every tab of this browser
// (src/typeExpansion.ts).
import { Data, Effect } from "effect"
import { Screen } from "../../screen/Screen.ts"

const tag = "library:toggle"

export class Toggle extends Data.TaggedClass(tag)<{ readonly typeId: string; readonly expanded: boolean }> {
  static readonly tag = tag
  static readonly handle = Effect.fn(tag)(function*(command: Toggle) {
    const screen = yield* Screen
    yield* screen.expand(command.typeId, command.expanded)
  })
}
