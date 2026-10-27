// 'Create “name”' in a new property's row: makes the property and records it on the row's object
// or type, in one commit (Properties.create). Done, the row closes and the property's own row
// opens its type picker, with focus; when that picker closes with focus in it, focus goes to the
// property's first "Add a value" on an object's page, or to its type button on a type's card.
import { Properties } from "@knowledge-os/lake/operations"
import { Data, Effect } from "effect"
import { closePicker, type Editor, openPicker, settle } from "../../screen/editors.ts"
import { keys } from "../../screen/keys.ts"

const tag = "property:create"

export class Create extends Data.TaggedClass(tag)<{
  readonly editor: Editor
  readonly targetId: string
  readonly name: string
  // Where the row is: an individual object's sheet, or a type's Settings card.
  readonly place: "sheet" | "card"
}> {
  static readonly tag = tag
  static readonly handle = Effect.fn(tag)(function*(command: Create) {
    const { editor, place, targetId } = command
    yield* settle(editor, Properties.create({ id: targetId, name: command.name }), (created) => {
      const propertyId = created.property.id
      const returnTo = place === "sheet" ? keys.addValue("sheet", targetId, propertyId) : keys.typeButton("card", targetId, propertyId)
      return Effect.andThen(closePicker(editor.key, false), openPicker(keys.typePicker(place, targetId, propertyId), returnTo))
    })
  })
}
