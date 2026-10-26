// A new property, as a row in creation (docs/model.md, "Expected type"). "+ Add property" puts a
// new row above itself that looks like a finished row: the cursor in the name, and a faint
// `#thing` where the values go, the type a new property has until one is chosen.
//
// - Typing lists the properties that exist and match, then "Create", in the picker's line look
//   (src/picker.tsx). Enter takes the property whose name is the text, or else creates one.
// - Taking a property that exists adds it to the page's object or type, and the cursor goes to
//   its first value.
// - Creating one makes it at once, as `#thing`, and its row on the page takes this row's place
//   with its type picker open (src/typePicker.tsx). Escape or leaving there keeps `#thing`.
// - Escape, or leaving, while the name is typed takes the row away.
import { Plus } from "lucide-solid"
import { createSignal, type JSX, Show } from "solid-js"
import { addField, createField, matchesWords, properties, sameName, valueKindOf } from "./objects.ts"
import { type Choice, Picker } from "./picker.tsx"
import { KindIcon, TypeMark, ValueTypeMark } from "./typeMarks.tsx"
import { startTypeStep } from "./typePicker.tsx"

const MAX_MATCHES = 8

// Focus moves to a property's "Add a value" once the Lake has drawn it, so the next thing to
// type is its first value. Where there is none, as on a type's Settings tab, focus stays.
const focusAddValue = (propertyName: string) => {
  let tries = 20
  const look = () => {
    const buttons = document.querySelectorAll<HTMLButtonElement>(`button[aria-label="${CSS.escape(`Add a value to ${propertyName}`)}"]`)
    const button = buttons[buttons.length - 1]
    if (button !== undefined) button.focus()
    else if (--tries > 0) requestAnimationFrame(look)
  }
  requestAnimationFrame(look)
}

function NewField(props: { readonly targetId: string; readonly close: (refocus: boolean) => void }): JSX.Element {
  let row: HTMLDivElement | undefined

  // The property whose name is the text first, then those whose name starts with it, then the
  // rest; shorter names first within each, so "Au" offers Author before Author of.
  const choices = (text: string): ReadonlyArray<Choice> => {
    const rank = (name: string) => sameName(name, text) ? 0 : name.toLocaleLowerCase().startsWith(text.toLocaleLowerCase()) ? 1 : 2
    const found = properties()
      .filter((property) => matchesWords(property.name, text))
      .sort((a, b) => rank(a.name) - rank(b.name) || a.name.length - b.name.length || a.name.localeCompare(b.name))
      .slice(0, MAX_MATCHES)
    return [
      ...found.map((property): Choice => ({
        key: property.id,
        label: property.name,
        icon: () => <KindIcon kind={valueKindOf(property.id)} />,
        detail: () => <ValueTypeMark propertyId={property.id} />,
        take: async () => {
          const refusal = await addField(props.targetId, property.id)
          if (refusal === undefined) focusAddValue(property.name)
          return refusal
        }
      })),
      {
        key: "create",
        label: `Create “${text}”`,
        icon: () => <Plus size={16} aria-hidden="true" />,
        fallback: true,
        take: async () => {
          const made = await createField(props.targetId, text)
          if (!made.ok) return made.message
          startTypeStep(props.targetId, made.value)
          return undefined
        }
      }
    ]
  }

  // After a choice, Escape or leaving. Focus still in the row (Escape) goes back to "+ Add
  // property"; once the new property's type picker has taken it, it is no longer here.
  const close = () => props.close(row?.contains(document.activeElement) ?? false)

  return (
    <div ref={row} class="kos-sheet-row kos-new-field">
      <div class="kos-sheet-label">
        <Picker
          look="line"
          lead={<KindIcon kind="objects" />}
          label="Name of the new property"
          placeholder="Property name"
          choices={choices}
          close={close}
        />
      </div>
      <div class="kos-sheet-values">
        <span class="kos-new-field-type">
          <TypeMark type={undefined} systemName="thing" />
        </span>
      </div>
    </div>
  )
}

// "+ Add property", with the new property's row above it while one is open. On an object's page
// it is the sheet's last line; on a type's Settings tab, its card's.
export function AddField(props: {
  readonly targetId: string
  readonly targetName: string
  readonly variant?: "sheet" | undefined
}): JSX.Element {
  const [open, setOpen] = createSignal(false)
  let button: HTMLButtonElement | undefined
  // After Escape, focus goes back to the button, so another property is one press away.
  const close = (refocus: boolean) => {
    setOpen(false)
    if (refocus) queueMicrotask(() => button?.focus())
  }
  return (
    <>
      <Show when={open()}>
        <div class="kos-new-field-holder">
          <NewField targetId={props.targetId} close={close} />
        </div>
      </Show>
      <button
        ref={button}
        type="button"
        class={props.variant === "sheet" ? "kos-control kos-sheet-new" : "kos-control kos-add"}
        aria-label={`Add a property to ${props.targetName}`}
        onClick={() => setOpen(true)}
      >
        <Plus size={16} aria-hidden="true" />
        Add property
      </button>
    </>
  )
}
