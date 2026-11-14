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
// - Escape, or leaving, while the name is typed takes the row away; Escape gives focus back to
//   "+ Add property".
//
// The row is a picker (src/picker.tsx) open in the tab's state under `newProperty/<target>`, and
// its choices are the screen commands property:record and property:create (src/commands/).
import { Plus } from "lucide-solid"
import { type JSX, Show } from "solid-js"
import { Create, RecordExisting } from "./commands/property/index.ts"
import { OpenPicker } from "./commands/screen/index.ts"
import { matchesWords, sameName, startsWithTyped } from "./names.ts"
import { properties, valueKindOf } from "./objects.ts"
import { type Choice, type Editor, Picker } from "./picker.tsx"
import { dispatch } from "./screen/CommandBus.ts"
import { screenElement } from "./screen/element.ts"
import { keys, type Place as KeyPlace } from "./screen/keys.ts"
import { pickerOpen } from "./screen/tab.ts"
import { KindIcon, TypeMark, ValueTypeMark } from "./typeMarks.tsx"

const MAX_MATCHES = 8

// Where the row is: an individual object's sheet, where a property's values show, or a type's
// Settings card, where they don't.
type Place = Extract<KeyPlace, "sheet" | "card">

function NewField(props: { readonly targetId: string; readonly place: Place }): JSX.Element {
  // The property whose name is the text first, then those whose name starts with it, then the
  // rest; shorter names first within each, so "Au" offers Author before Author of.
  const choices = (text: string, editor: Editor): ReadonlyArray<Choice> => {
    const rank = (name: string) => sameName(name, text) ? 0 : startsWithTyped(name, text) ? 1 : 2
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
        // Taken, the property shows on the page, and focus goes to its first "Add a value", so
        // the next thing to type is its first value; on a card, back to "+ Add property".
        command: new RecordExisting({
          editor,
          targetId: props.targetId,
          propertyId: property.id,
          focusTo: props.place === "sheet" ? keys.addValue("sheet", props.targetId, property.id) : null
        })
      })),
      {
        key: "create",
        label: `Create “${text}”`,
        icon: () => <Plus size={16} aria-hidden="true" />,
        fallback: true,
        command: new Create({ editor, targetId: props.targetId, name: text, place: props.place })
      }
    ]
  }

  return (
    <div class="kos-sheet-row kos-new-field">
      <div class="kos-sheet-label">
        <Picker
          editor={keys.newProperty(props.targetId)}
          look="line"
          lead={<KindIcon kind="objects" />}
          label="Name of the new property"
          placeholder="Property name"
          choices={choices}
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
// it is the sheet's last line; on a type's Settings tab, its card's. After Escape, focus goes back
// to the button (the row's `returnTo`), so another property is one press away.
export function AddField(props: {
  readonly targetId: string
  readonly targetName: string
  readonly place: Place
}): JSX.Element {
  const editor = () => keys.newProperty(props.targetId)
  const opener = () => keys.addProperty(props.targetId)
  const button = screenElement(opener())
  return (
    <>
      <Show when={pickerOpen(editor())}>
        <div class="kos-new-field-holder">
          <NewField targetId={props.targetId} place={props.place} />
        </div>
      </Show>
      <button
        ref={button.ref}
        type="button"
        class={props.place === "sheet" ? "kos-control kos-sheet-new" : "kos-control kos-add"}
        aria-label={`Add a property to ${props.targetName}`}
        onClick={() => dispatch(new OpenPicker({ key: editor(), returnTo: opener() }))}
      >
        <Plus size={16} aria-hidden="true" />
        Add property
      </button>
    </>
  )
}
