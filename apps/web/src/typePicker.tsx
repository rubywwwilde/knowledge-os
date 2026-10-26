// A property's type (docs/model.md, "Expected type"): the picker that sets it, in the line look,
// where the property's values go. One list holds every type it can have: `#thing` for any object,
// the types people made, `#date` and `#number`. The current type is marked; typing filters the
// list, and "Create “#…”" makes a new type at the top level. It opens in a property's row
// (src/fields.tsx): right after the property is created there (src/newField.tsx), and later from
// the property's icon on an object's page or its type on a type's Settings card.
import { SystemTypeId } from "@knowledge-os/lake/SystemObjects"
import { Plus } from "lucide-solid"
import { createSignal, type JSX } from "solid-js"
import { createTopType, expectedTypeOf, matchesWords, sameName, valueKindOf } from "./objects.ts"
import { type Choice, Picker } from "./picker.tsx"
import { type Type, types } from "./schema.ts"
import { TypeMark } from "./typeMarks.tsx"

// A type the list offers: one people made, or a system type, which has no `Type`.
interface Offer {
  readonly id: string
  readonly name: string
  readonly type?: Type | undefined
}

// Every type the list offers, in its order: `#thing`, the types people made by name, `#date`,
// `#number`.
const offers = (): ReadonlyArray<Offer> => [
  { id: SystemTypeId.thing, name: "thing" },
  ...[...types()].sort((a, b) => a.name.localeCompare(b.name)).map((type) => ({ id: type.id, name: type.name, type })),
  { id: SystemTypeId.date, name: "date" },
  { id: SystemTypeId.number, name: "number" }
]

// The type a property has now, as the list names it: `#thing` when any object will do.
export const currentTypeId = (propertyId: string): string => {
  const kind = valueKindOf(propertyId)
  if (kind === "numbers") return SystemTypeId.number
  if (kind === "dates") return SystemTypeId.date
  return expectedTypeOf(propertyId) ?? SystemTypeId.thing
}

// The expected type a choice in the list stands for: none for `#thing`.
const expected = (typeId: string): string | undefined => typeId === SystemTypeId.thing ? undefined : typeId

export function TypePicker(props: {
  readonly label: string
  // The type marked when nothing is typed.
  readonly current: string
  // Sets the expected type, undefined for any object; resolves to the refusal's message, if any.
  readonly pick: (typeId: string | undefined) => Promise<string | undefined>
  readonly close: () => void
}): JSX.Element {
  const currentName = offers().find((offer) => offer.id === props.current)?.name ?? "thing"
  const choices = (text: string): ReadonlyArray<Choice> => {
    const query = text.replace(/^#/, "").trim()
    const matching = offers().filter((offer) => query === "" || matchesWords(offer.name, query))
    const found = matching.map((offer): Choice => ({
      key: offer.id,
      label: offer.name,
      display: () => <TypeMark type={offer.type} systemName={offer.name} />,
      current: offer.id === props.current,
      take: () => props.pick(expected(offer.id))
    }))
    if (query === "" || matching.some((offer) => sameName(offer.name, query))) return found
    return [...found, {
      key: "create",
      label: `Create “#${query}”`,
      icon: () => <Plus size={16} aria-hidden="true" />,
      take: async () => {
        const made = await createTopType(query)
        return made.ok ? props.pick(made.value.id) : made.message
      }
    }]
  }
  return (
    <Picker look="line" openEmpty label={props.label} placeholder={`#${currentName}`} choices={choices} close={props.close} />
  )
}

// The property just created on a page, whose row opens its type picker as soon as the page draws
// it. The row is the property's on that page's object or type.
const [typeStep, setTypeStep] = createSignal<string | null>(null)
const stepKey = (targetId: string, propertyId: string) => `${targetId} ${propertyId}`

export const startTypeStep = (targetId: string, propertyId: string) => setTypeStep(stepKey(targetId, propertyId))

// True once, for the row that should open its type picker now.
export const takeTypeStep = (targetId: string, propertyId: string): boolean => {
  if (typeStep() !== stepKey(targetId, propertyId)) return false
  setTypeStep(null)
  return true
}
