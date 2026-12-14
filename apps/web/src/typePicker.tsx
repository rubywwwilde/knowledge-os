// A property's type (docs/model.md, "Expected type"): the picker that sets it, in the line look,
// where the property's values go. One list holds every type it can have: `#thing` for any object,
// the types people made, `#text`, `#date` and `#number`. The current type is marked; typing filters the
// list, and "Create “#…”" makes a new type at the top level. It opens in a property's row
// (src/fields.tsx): right after the property is created there (src/newField.tsx), and later from
// the property's icon on an object's page or its type on a type's Settings card. Every choice is
// the screen command property:setType (src/commands/).
import type { Properties } from "@knowledge-os/lake/operations"
import { SystemTypeId } from "@knowledge-os/lake/SystemObjects"
import { Plus } from "lucide-solid"
import { type JSX, untrack } from "solid-js"
import { SetType } from "./commands/property/index.ts"
import { matchesWords, sameName } from "./names.ts"
import { expectedTypeOf, valueKindOf } from "./objects.ts"
import { type Choice, type Editor, Picker } from "./picker.tsx"
import { type Type, types } from "./schema.ts"
import { TypeMark } from "./typeMarks.tsx"

// A type the list offers: one people made, or a system type, which has no `Type`.
interface Offer {
  readonly id: string
  readonly name: string
  readonly type?: Type | undefined
}

// Every type the list offers, in its order: `#thing`, the types people made by name, `#text`,
// `#date`, `#number`. A system type reads as a grown type does: its name starts with a capital.
const offers = (): ReadonlyArray<Offer> => [
  { id: SystemTypeId.thing, name: "Thing" },
  ...[...types()].sort((a, b) => a.name.localeCompare(b.name)).map((type) => ({ id: type.id, name: type.name, type })),
  { id: SystemTypeId.text, name: "Text" },
  { id: SystemTypeId.date, name: "Date" },
  { id: SystemTypeId.number, name: "Number" }
]

// The type a property has now, as the list names it: `#thing` when any object will do.
export const currentTypeId = (propertyId: string): string => {
  const kind = valueKindOf(propertyId)
  if (kind === "numbers") return SystemTypeId.number
  if (kind === "dates") return SystemTypeId.date
  if (kind === "texts") return SystemTypeId.text
  return expectedTypeOf(propertyId) ?? SystemTypeId.thing
}

// The expected type a choice in the list stands for: none for `#thing`.
const expected = (typeId: string): Properties.ExpectedType | null => typeId === SystemTypeId.thing ? null : { id: typeId }

export function TypePicker(props: {
  // The picker's key in the tab's state (src/screen/keys.ts).
  readonly editor: string
  readonly label: string
  readonly propertyId: string
}): JSX.Element {
  // The type marked when nothing is typed.
  const current = () => currentTypeId(props.propertyId)
  const currentName = untrack(() => offers().find((offer) => offer.id === current())?.name ?? "Thing")
  const setType = (editor: Editor, type: Properties.ExpectedType | null) =>
    new SetType({ editor, propertyId: props.propertyId, type })
  const choices = (text: string, editor: Editor): ReadonlyArray<Choice> => {
    const query = text.replace(/^#/, "").trim()
    const matching = offers().filter((offer) => query === "" || matchesWords(offer.name, query))
    const found = matching.map((offer): Choice => ({
      key: offer.id,
      label: offer.name,
      display: () => <TypeMark type={offer.type} systemName={offer.name} />,
      current: offer.id === current(),
      command: setType(editor, expected(offer.id))
    }))
    if (query === "" || matching.some((offer) => sameName(offer.name, query))) return found
    return [...found, {
      key: "create",
      label: `Create “#${query}”`,
      icon: () => <Plus size={16} aria-hidden="true" />,
      command: setType(editor, { name: query })
    }]
  }
  return (
    <Picker editor={props.editor} look="line" openEmpty label={props.label} placeholder={`#${currentName}`} choices={choices} />
  )
}
