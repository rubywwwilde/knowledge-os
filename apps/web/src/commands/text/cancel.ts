// Escape in an inline text field: what was typed goes, the saved text shows again, and a new row
// goes away, handing focus back to the line that added it.
import { Data, Effect } from "effect"
import { endAll, focus, forgetRefusal, releaseFocus } from "../../screen/editors.ts"
import { keys } from "../../screen/keys.ts"
import type { TextTarget } from "./target.ts"

const tag = "text:cancel"

export class Cancel extends Data.TaggedClass(tag)<{ readonly key: string; readonly target: TextTarget }> {
  static readonly tag = tag
  static readonly handle = Effect.fn(tag)(function*(command: Cancel) {
    const { key, target } = command
    if ("rename" in target || "replace" in target || "setText" in target) {
      yield* forgetRefusal(key)
      return yield* releaseFocus(key)
    }
    yield* endAll(key)
    yield* focus("newType" in target ? keys.newTypeLine(target.newType.parentId) : keys.newObjectLine(target.newObject))
  })
}
