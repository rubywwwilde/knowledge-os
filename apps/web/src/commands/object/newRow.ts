// "+ New object" in a type's Objects table: opens the table's unsaved row, with focus in its
// name. Naming it creates the object (text:save).
import { Data, Effect } from "effect"
import { focus } from "../../screen/editors.ts"
import { keys } from "../../screen/keys.ts"
import { Screen } from "../../screen/Screen.ts"

const tag = "object:newRow"

export class NewRow extends Data.TaggedClass(tag)<{ readonly typeId: string }> {
  static readonly tag = tag
  static readonly handle = Effect.fn(tag)(function*(command: NewRow) {
    const screen = yield* Screen
    yield* screen.update((tab) =>
      tab.newObjects.includes(command.typeId) ? tab : { ...tab, newObjects: [...tab.newObjects, command.typeId] }
    )
    yield* focus(keys.newObject(command.typeId))
  })
}
