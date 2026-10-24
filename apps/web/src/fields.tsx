// Properties and values (docs/model.md, "Property", "Property record", "Extra property" and
// "Value"): the properties on an object's page with their values, the properties a type gives its
// elements, and the pickers that add a property or a value. The code still calls a property as it
// shows on one object a "field"; the app and the docs say "property" for both.
//
// Lists are keyed by ID, not by the objects read from the Lake, which are new on every read: a
// row stays in the page while the Lake changes, so a picker open in it keeps what you typed.
import type { ObjectValues, PropertyValues } from "@knowledge-os/lake/Lake"
import { SystemPropertyId } from "@knowledge-os/lake/SystemObjects"
import { A } from "@solidjs/router"
import { Plus, Trash2, X } from "lucide-solid"
import { createMemo, createSignal, For, type JSX, Show } from "solid-js"
import { createInlineText, InlineText, InlineTextError } from "./inlineText.tsx"
import { read } from "./lake.ts"
import { AddField, KindIcon } from "./newField.tsx"
import {
  addLiteral,
  addNewObject,
  addValue,
  expectedTypeOf,
  individuals,
  isLiteral,
  matchesWords,
  nameOf,
  preferredValueIds,
  removeValue,
  renameObject,
  typeTagOf,
  valueKindOf
} from "./objects.ts"
import { objectPath, typePath, typeSettingsPath } from "./paths.ts"
import { type Choice, Picker } from "./picker.tsx"
import { type Type, typeById } from "./schema.ts"
import { familyOf, ObjectTile, SystemTypeTile, TypeTile } from "./typeMarks.tsx"
import { ancestorsOf } from "./typeTree.ts"

const MAX_MATCHES = 8

// Equal when both hold the same IDs in the same order, so a list of IDs read again after an
// unrelated change doesn't redraw its rows.
const sameIds = (a: ReadonlyArray<string>, b: ReadonlyArray<string>) =>
  a.length === b.length && a.every((id, index) => id === b[index])

// A quiet button that opens a picker in its place. `name` is what screen readers say, `children`
// what it shows. When the picker closes with focus still in it (Escape, or a choice that
// worked), focus comes back to the button, so you can add another value from the keyboard.
// When it closes because you left it, focus stays where you went.
function Adder(props: {
  readonly name: string
  readonly class: string
  readonly title?: string | undefined
  readonly children: JSX.Element
  readonly picker: (close: () => void) => JSX.Element
}): JSX.Element {
  const [open, setOpen] = createSignal(false)
  let button: HTMLButtonElement | undefined
  let picker: HTMLDivElement | undefined
  const close = () => {
    const hadFocus = picker?.contains(document.activeElement) ?? false
    setOpen(false)
    if (hadFocus) queueMicrotask(() => button?.focus())
  }
  return (
    <Show
      when={open()}
      fallback={
        <button
          ref={button}
          type="button"
          class={props.class}
          aria-label={props.name}
          title={props.title}
          onClick={() => setOpen(true)}
        >
          {props.children}
        </button>
      }
    >
      <div ref={picker} class="kos-adder-open">{props.picker(close)}</div>
    </Show>
  )
}

const entriesOf = (values: ObjectValues | undefined): ReadonlyArray<PropertyValues> =>
  values === undefined ? [] : [...values.fields, ...values.extra]

// The fields of an individual object, as a sheet: the property's name in a column on the left,
// its values on the right. The fields its types record come first, then its extra fields below a
// thin line. A list of name and value pairs can't hold a line, so each group is its own list.
export function ObjectFields(props: { readonly id: string; readonly name: string }): JSX.Element {
  const values = () => read((lake) => lake.valuesOf(props.id))
  const typeFieldIds = createMemo(() => values()?.fields.map((entry) => entry.property.id) ?? [], [], { equals: sameIds })
  const extraIds = createMemo(() => values()?.extra.map((entry) => entry.property.id) ?? [], [], { equals: sameIds })
  const entry = (propertyId: string) => entriesOf(values()).find((each) => each.property.id === propertyId)
  const rows = (ids: ReadonlyArray<string>) => (
    <dl class="kos-sheet-group">
      <For each={ids}>
        {(propertyId) => <FieldRow objectId={props.id} propertyId={propertyId} entry={() => entry(propertyId)} />}
      </For>
    </dl>
  )
  return (
    <section class="kos-sheet" aria-label="Properties">
      <Show when={typeFieldIds().length > 0}>{rows(typeFieldIds())}</Show>
      <Show when={typeFieldIds().length > 0 && extraIds().length > 0}>
        <hr class="kos-sheet-rule" />
      </Show>
      <Show when={extraIds().length > 0}>{rows(extraIds())}</Show>
      <AddField targetId={props.id} targetName={props.name} variant="sheet" />
    </section>
  )
}

type FieldValue = PropertyValues["values"][number]

// One value of a field. An object is its tile (src/typeMarks.tsx) and a link to its page. One in
// the trash
// says so in words and isn't a link, because its page isn't shown. A number or a date is its
// value, as text: it has no page. Either way, a button takes the value off the field; it shows on
// hover and focus.
function ValueItem(props: {
  readonly objectId: string
  readonly fieldName: string
  readonly value: FieldValue
}): JSX.Element {
  const object = () => props.value.object
  const type = () => {
    const typeId = object().typeIds[0]
    return typeId === undefined ? undefined : typeById(typeId)
  }
  const remove = () => (
    <button
      type="button"
      class="kos-value-x"
      aria-label={`Remove ${nameOf(object())} from ${props.fieldName}`}
      title="Remove"
      onClick={() => void removeValue(props.objectId, props.value.relationId)}
    >
      <X size={12} aria-hidden="true" />
    </button>
  )
  return (
    <Show
      when={!isLiteral(object())}
      fallback={
        <span class="kos-control kos-literal">
          <span class="kos-literal-text">{object().name}</span>
          {remove()}
        </span>
      }
    >
      <span class="kos-control kos-ref" classList={{ "kos-ref-trashed": object().trashed }}>
        <ObjectTile type={type()} size="xs" />
        <Show
          when={!object().trashed}
          fallback={<span class="kos-ref-name">{nameOf(object())}</span>}
        >
          <A href={objectPath(object().id)} class="kos-ref-name">{nameOf(object())}</A>
        </Show>
        <Show when={object().trashed}>
          <span class="kos-ref-trash">
            <Trash2 size={12} aria-hidden="true" />
            In trash
          </span>
        </Show>
        {remove()}
      </span>
    </Show>
  )
}

function FieldRow(props: {
  readonly objectId: string
  readonly propertyId: string
  readonly entry: () => PropertyValues | undefined
}): JSX.Element {
  const name = () => props.entry()?.property.name ?? ""
  // The name is the property's, so renaming it here renames the field on every object that has it.
  const rename = createInlineText({ saved: name, save: renameObject(props.propertyId) })
  return (
    <div class="kos-sheet-row">
      <dt class="kos-sheet-label">
        <label class="kos-control kos-field-name">
          <KindIcon kind={valueKindOf(props.propertyId)} />
          <InlineText field={rename} label="Property name" class="kos-truncate" />
        </label>
      </dt>
      <dd class="kos-sheet-values">
        <FieldValues objectId={props.objectId} propertyId={props.propertyId} entry={props.entry} />
      </dd>
      <InlineTextError field={rename} />
    </div>
  )
}

// A field's values, then the button that adds one: beside the field's name on an object's page,
// and in the field's cell in a type's table, so a value is added and removed the same way in both.
export function FieldValues(props: {
  readonly objectId: string
  readonly propertyId: string
  readonly entry: () => PropertyValues | undefined
}): JSX.Element {
  const name = () => props.entry()?.property.name ?? ""
  const relationIds = createMemo(() => props.entry()?.values.map((value) => value.relationId) ?? [], [], { equals: sameIds })
  const value = (relationId: string) => props.entry()?.values.find((each) => each.relationId === relationId)
  const kind = () => valueKindOf(props.propertyId)
  const choices = (text: string): ReadonlyArray<Choice> => {
    const current = kind()
    if (current !== "objects") {
      return [{ key: "add", label: `Add ${text}`, fallback: true, take: () => addLiteral(props.objectId, props.propertyId, current, text) }]
    }
    return [
      // The elements of the field's expected type first, as the picker promises.
      ...(() => {
        const preferred = preferredValueIds(props.propertyId)
        const found = individuals().filter((object) => matchesWords(object.name, text))
        return [...found.filter((object) => preferred.has(object.id)), ...found.filter((object) => !preferred.has(object.id))]
      })().slice(0, MAX_MATCHES).map((object) => ({
        key: object.id,
        label: nameOf(object),
        detail: typeTagOf(object),
        take: () => addValue(props.objectId, props.propertyId, object.id)
      })),
      { key: "create", label: `Create “${text}”`, fallback: true, take: () => addNewObject(props.objectId, props.propertyId, text) }
    ]
  }
  const placeholder = () => ({ objects: "Name", numbers: "A number, such as 3 or 0.1", dates: "A day, as YYYY-MM-DD" })[kind()]
  // An empty field says "Empty", as Notion's do, and pressing it adds a value; a field with values
  // only shows a `+` after them. Screen readers hear what adding gives it.
  const addLabel = () => ({ objects: "Add a value", numbers: "Add a number", dates: "Add a date" })[kind()]
  const empty = () => relationIds().length === 0
  return (
    <>
      <For each={relationIds()}>
        {(relationId) => (
          <Show when={value(relationId)}>
            {(shown) => <ValueItem objectId={props.objectId} fieldName={name()} value={shown()} />}
          </Show>
        )}
      </For>
      <Adder
        name={`Add a value to ${name()}`}
        class={empty() ? "kos-control kos-value-add kos-value-add-empty" : "kos-control kos-value-add"}
        title={empty() ? undefined : addLabel()}
        picker={(close) => (
          <Picker label={`New value of ${name()}`} placeholder={placeholder()} choices={choices} close={close} />
        )}
      >
        <Show when={empty()} fallback={<Plus size={16} aria-hidden="true" />}>
          Empty
        </Show>
      </Adder>
    </>
  )
}

// The properties a type gives its elements, on its Settings tab (docs/model.md, "Sidebar"): the
// type's line of descent, from its top-level type down to itself, joined by a line in the family's
// colour. Under each type is a card, in the family's tint, with the properties that type records
// and "+ Add property". Each card edits its own type: a property added to or taken off
// #resources' card on #books' page changes #resources, and so every type under it. A property
// recorded on two types of the line shows in both cards, since each has its own record.
export function TypeProperties(props: { readonly typeId: string }): JSX.Element {
  const line = (): ReadonlyArray<Type> => {
    const type = typeById(props.typeId)
    return type === undefined ? [] : [...ancestorsOf(type), type]
  }
  return (
    <section class="kos-section" aria-labelledby="kos-type-properties">
      <h2 id="kos-type-properties" class="kos-h2 kos-lineage-title">Properties</h2>
      <ol class="kos-lineage">
        <For each={line()}>{(type) => <LineageStep type={type} current={type.id === props.typeId} />}</For>
      </ol>
    </section>
  )
}

// One type of the line: its tile and name, a link to its own Settings unless it is this page's
// type, then its card.
function LineageStep(props: { readonly type: Type; readonly current: boolean }): JSX.Element {
  // The type's own records ⟨property, type⟩ in *fields*, in their order; a property in the trash
  // isn't shown.
  const records = createMemo(() =>
    (read((lake) => lake.valuesOf(props.type.id))?.fields
      .find((entry) => entry.property.id === SystemPropertyId.fields)?.values ?? [])
      .filter((record) => !record.object.trashed)
  )
  const ids = createMemo(() => records().map((record) => record.object.id), [], { equals: sameIds })
  const recordOf = (propertyId: string) => records().find((record) => record.object.id === propertyId)?.relationId
  return (
    <li class="kos-lineage-step" data-family={familyOf(props.type)} aria-label={`Properties of #${props.type.name}`}>
      <div class="kos-lineage-head">
        <TypeTile type={props.type} size="sm" />
        <Show
          when={!props.current}
          fallback={<span class="kos-lineage-type"><span class="sr-only">#</span>{props.type.name}</span>}
        >
          <A href={typeSettingsPath(props.type.id)} class="kos-lineage-type kos-lineage-link">
            <span class="sr-only">#</span>
            {props.type.name}
          </A>
        </Show>
      </div>
      <div class="kos-props-card">
        <Show when={ids().length > 0}>
          <dl class="kos-props-rows">
            <For each={ids()}>
              {(propertyId) => <PropertyLine type={props.type} propertyId={propertyId} relationId={recordOf(propertyId)} />}
            </For>
          </dl>
        </Show>
        <div class="kos-props-foot">
          <AddField targetId={props.type.id} targetName={`#${props.type.name}`} />
        </div>
      </div>
    </li>
  )
}

// A property in a type's card, as a row of the object page's sheet: its name with what it holds,
// then, in the values column, the type its values have, and the button that takes it off the type.
function PropertyLine(props: {
  readonly type: Type
  readonly propertyId: string
  readonly relationId: string | undefined
}): JSX.Element {
  const name = () => read((lake) => lake.get(props.propertyId))?.name ?? ""
  return (
    <div class="kos-sheet-row kos-props-row">
      <dt class="kos-sheet-label">
        <span class="kos-props-name">
          <KindIcon kind={valueKindOf(props.propertyId)} />
          <span class="kos-truncate">{name()}</span>
        </span>
      </dt>
      <dd class="kos-props-values">
        <ValueType propertyId={props.propertyId} />
        <Show when={props.relationId} fallback={<span class="kos-props-end" aria-hidden="true" />}>
          {(relationId) => (
            <button
              type="button"
              class="kos-value-remove"
              aria-label={`Remove the property ${name()} from #${props.type.name}`}
              title="Remove"
              onClick={() => void removeValue(props.type.id, relationId())}
            >
              <X size={14} aria-hidden="true" />
            </button>
          )}
        </Show>
      </dd>
    </div>
  )
}

// The type a property's values have: its expected type, a link to that type's page, or else the
// system type the web app gives them, `#date`, `#number`, or `#thing` for any object.
function ValueType(props: { readonly propertyId: string }): JSX.Element {
  const kind = () => valueKindOf(props.propertyId)
  const expected = () => {
    const id = kind() === "objects" ? expectedTypeOf(props.propertyId) : undefined
    return id === undefined ? undefined : typeById(id)
  }
  const systemName = () => ({ dates: "date", numbers: "number", objects: "thing" })[kind()]
  return (
    <span class="kos-props-takes">
      <Show
        when={expected()}
        fallback={
          <span class="kos-props-type kos-props-system">
            <SystemTypeTile size="xs" />
            <span class="sr-only">#</span>
            {systemName()}
          </span>
        }
      >
        {(type) => (
          <A href={typePath(type().id)} class="kos-props-type" data-family={familyOf(type())}>
            <TypeTile type={type()} size="xs" />
            <span class="sr-only">#</span>
            <span class="kos-truncate">{type().name}</span>
          </A>
        )}
      </Show>
    </span>
  )
}
