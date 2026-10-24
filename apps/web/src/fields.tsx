// Fields and values (docs/model.md, "Field", "Extra field" and "Value"): the fields on an
// object's page with their values, the fields a type gives its elements, and the pickers that
// add a field or a value.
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
import { AddField, KindIcon, kindName } from "./newField.tsx"
import {
  addLiteral,
  addNewObject,
  addValue,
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
import { objectPath } from "./paths.ts"
import { type Choice, Picker } from "./picker.tsx"
import { typeById } from "./schema.ts"
import { TypeTile } from "./typeMarks.tsx"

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
    <section class="kos-sheet" aria-label="Fields">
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

// One value of a field. An object is its type's tile and a link to its page; one in the trash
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
        <Show when={type()} fallback={<span class="kos-tile-slot kos-tile-slot-xs" aria-hidden="true" />}>
          {(shown) => <TypeTile type={shown()} size="xs" />}
        </Show>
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
    <div class="kos-sheet-row">
      <dt class="kos-sheet-label">
        <label class="kos-control kos-field-name">
          <KindIcon kind={kind()} />
          <InlineText field={rename} label="Field name" class="kos-truncate" />
        </label>
      </dt>
      <dd class="kos-sheet-values">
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
      </dd>
      <InlineTextError field={rename} />
    </div>
  )
}

// The fields a type gives its elements: those of its supertypes first, from `#thing` down, then
// its own. Only its own can be taken off here; an inherited one says where it comes from.
export function TypeFields(props: { readonly typeId: string; readonly name: string }): JSX.Element {
  const fieldIds = createMemo(
    () => (read((lake) => lake.fieldsOf(props.typeId)) ?? []).map((property) => property.id),
    [],
    { equals: sameIds }
  )
  // The type's own records ⟨property, type⟩ in *fields*, by property.
  const own = () => {
    const values = read((lake) => lake.valuesOf(props.typeId))
    const records = values?.fields.find((entry) => entry.property.id === SystemPropertyId.fields)?.values ?? []
    return new Map(records.map((record) => [record.object.id, record.relationId]))
  }
  // The nearest supertype that records the field, for an inherited one.
  const recordedOn = (propertyId: string) => {
    for (let type = typeById(props.typeId); type !== undefined; type = type.parentId === null ? undefined : typeById(type.parentId)) {
      const records = read((lake) => lake.valuesOf(type!.id))?.fields
        .find((entry) => entry.property.id === SystemPropertyId.fields)?.values ?? []
      if (records.some((record) => record.object.id === propertyId)) return type
    }
    return undefined
  }
  return (
    <section class="kos-section" aria-labelledby="kos-type-fields">
      <h2 id="kos-type-fields" class="kos-h2">Fields</h2>
      <p class="kos-hint">Every object of #{props.name} shows these fields, even when they are empty.</p>
      <ul class="kos-type-fields">
        <For each={fieldIds()}>
          {(propertyId) => {
            const property = () => read((lake) => lake.get(propertyId))
            const record = () => own().get(propertyId)
            return (
              <li class="kos-type-field">
                <KindIcon kind={valueKindOf(propertyId)} />
                <span class="kos-truncate">{property()?.name}</span>
                <span class="kos-picker-detail">{kindName[valueKindOf(propertyId)]}</span>
                <Show
                  when={record()}
                  fallback={<span class="kos-picker-detail">from #{recordedOn(propertyId)?.name ?? "thing"}</span>}
                >
                  {(relationId) => (
                    <button
                      type="button"
                      class="kos-value-remove"
                      aria-label={`Remove the field ${property()?.name ?? ""} from #${props.name}`}
                      title="Remove"
                      onClick={() => void removeValue(props.typeId, relationId())}
                    >
                      <X size={12} aria-hidden="true" />
                    </button>
                  )}
                </Show>
              </li>
            )
          }}
        </For>
      </ul>
      <AddField targetId={props.typeId} targetName={`#${props.name}`} />
    </section>
  )
}
