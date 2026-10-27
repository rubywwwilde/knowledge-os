// "+ New type" or "+ New subtype" in the Library: adds an unsaved row above the line, with focus
// in its name. Each press adds its own row, so a refused name in one is never lost to another
// press. Naming the row creates the type (text:save).
import { Data, Effect } from "effect"
import { focus } from "../../screen/editors.ts"
import { keys } from "../../screen/keys.ts"
import { Screen } from "../../screen/Screen.ts"

const tag = "library:newType"

export class NewType extends Data.TaggedClass(tag)<{ readonly parentId: string | null }> {
  static readonly tag = tag
  static readonly handle = Effect.fn(tag)(function*(command: NewType) {
    const screen = yield* Screen
    const id = yield* screen.newId
    yield* screen.update((tab) => ({ ...tab, newTypes: [...tab.newTypes, { id, parentId: command.parentId }] }))
    yield* focus(keys.newType(id))
  })
}
