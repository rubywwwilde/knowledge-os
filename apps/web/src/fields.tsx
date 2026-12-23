// Properties and values (docs/model.md, "Property", "Property record", "Extra property" and
// "Value"): the properties on an object's page with their values, the properties a type gives its
// elements, and the pickers that add a property or a value. A property's name is renamed by
// clicking it, and its type changed by clicking its icon on an object's page or its type on a
// type's Settings card (src/typePicker.tsx). The code still calls a property as it shows on one
// object a "field"; the app and the docs say "property" for both.
//
// Lists are keyed by ID, not by the objects read from the Lake, which are new on every read: a
// row stays in the page while the Lake changes, so a picker open in it keeps what you typed.
//
// Which pickers are open is the tab's state (src/screen/), under keys that name the place
// (src/screen/keys.ts): a property's value picker on an object's page and in a type's table are
// two pickers. The buttons that open them dispatch screen commands, and so do the choices.
import * as Queries from "@knowledge-os/lake/queries"
import type { ObjectValues, PropertyValues } from "@knowledge-os/lake/queries"
import { isSystemObject, SystemTypeId } from "@knowledge-os/lake/SystemObjects"
import { A } from "@solidjs/router"
import { ArrowUpToLine, Plus, Trash2, X } from "lucide-solid"
import { children, createMemo, For, type JSX, Show } from "solid-js"
import { OpenPicker } from "./commands/screen/index.ts"
import { Add, Remove } from "./commands/value/index.ts"
import { dateNote } from "./dateNote.ts"
import { createInlineText, InlineText, InlineTextError } from "./inlineText.tsx"
import { live } from "./lake/live.ts"
import { matchesWords } from "./names.ts"
import { altKeyName } from "./altKey.ts"
import { focusFromCell } from "./dataTable.tsx"
import { AddField } from "./newField.tsx"
import {
  editsInLine,
  individuals,
  isLiteral,
  isText,
  nameEdit,
  nameOf,
  shownTypeOf,
  preferredValueIds,
  valueKindOf
} from "./objects.ts"
import { objectPath, typeSettingsPath } from "./paths.ts"
import { type Choice, type Editor, Picker } from "./picker.tsx"
import { type Type, typeById } from "./schema.ts"
import { dispatch } from "./screen/CommandBus.ts"
import { screenElement } from "./screen/element.ts"
import { type Anchor, keys, type Place } from "./screen/keys.ts"
import { pickerOpen } from "./screen/tab.ts"
import { familyOf, KindIcon, ObjectTile, ObjectTypeMark, OpenTile, TypeTile, ValueTypeMark } from "./typeMarks.tsx"
import { TypePicker } from "./typePicker.tsx"
import { ancestorsOf } from "./typeTree.ts"

const MAX_MATCHES = 8

// Equal when both hold the same IDs in the same order, so a list of IDs read again after an
// unrelated change doesn't redraw its rows.
const sameIds = (a: ReadonlyArray<string>, b: ReadonlyArray<string>) =>
  a.length === b.length && a.every((id, index) => id === b[index])

// A quiet button that opens a picker in its place. `name` is what screen readers say, `children`
// what it shows. When the picker closes with focus still in it (Escape, or a choice that
// worked), focus comes back to the button (its key is the picker's `returnTo`), so you can add
// another value from the keyboard. When it closes because you left it, focus stays where you went.
function Adder(props: {
  // The picker's key and the button's.
  readonly editor: string
  readonly opener: string
  readonly name: string
  readonly class: string
  readonly title?: string | undefined
  readonly children: JSX.Element
  readonly picker: () => JSX.Element
}): JSX.Element {
  const button = screenElement(props.opener)
  return (
    <Show
      when={pickerOpen(props.editor)}
      fallback={
        <button
          ref={button.ref}
          type="button"
          class={props.class}
          aria-label={props.name}
          title={props.title}
          onClick={() => dispatch(new OpenPicker({ key: props.editor, returnTo: props.opener }))}
        >
          {props.children}
        </button>
      }
    >
      <div class="kos-adder-open">{props.picker()}</div>
    </Show>
  )
}

const entriesOf = (values: ObjectValues | undefined): ReadonlyArray<PropertyValues> =>
  values === undefined ? [] : [...values.fields, ...values.extra]

// The fields of an individual object, as a sheet: the property's name in a column on the left,
// its values on the right. The fields its types record come first, then its extra fields below a
// thin line. A list of name and value pairs can't hold a line, so each group is its own list.
//
// `facts` are rows the Lake keeps itself about the object, such as a file's path
// (src/fileRows.tsx): a group the page gives, drawn first, with a thin line under it when
// properties follow. "+ Add property" is the sheet's last line whatever is above it.
export function ObjectFields(props: {
  readonly id: string
  readonly name: string
  readonly facts?: JSX.Element
}): JSX.Element {
  const values = () => live(Queries.valuesOf, props.id)
  const typeFieldIds = createMemo(() => values()?.fields.map((entry) => entry.property.id) ?? [], [], { equals: sameIds })
  const extraIds = createMemo(() => values()?.extra.map((entry) => entry.property.id) ?? [], [], { equals: sameIds })
  const entry = (propertyId: string) => entriesOf(values()).find((each) => each.property.id === propertyId)
  // The IDs are read inside `For`, never where the group is drawn: a `Show` that read them would
  // draw its rows anew whenever a property came or went, losing what a row's fields hold.
  const rows = (ids: () => ReadonlyArray<string>) => (
    <dl class="kos-sheet-group">
      <For each={ids()}>
        {(propertyId) => <FieldRow objectId={props.id} propertyId={propertyId} entry={() => entry(propertyId)} />}
      </For>
    </dl>
  )
  // Resolved once: reading `props.facts` again would draw the rows again.
  const facts = children(() => props.facts)
  const hasFacts = () => facts.toArray().length > 0
  return (
    <section class="kos-sheet" aria-label="Properties">
      {facts()}
      <Show when={hasFacts() && (typeFieldIds().length > 0 || extraIds().length > 0)}>
        <hr class="kos-sheet-rule" />
      </Show>
      <Show when={typeFieldIds().length > 0}>{rows(typeFieldIds)}</Show>
      <Show when={typeFieldIds().length > 0 && extraIds().length > 0}>
        <hr class="kos-sheet-rule" />
      </Show>
      <Show when={extraIds().length > 0}>{rows(extraIds)}</Show>
      <AddField targetId={props.id} targetName={props.name} place="sheet" />
    </section>
  )
}

type FieldValue = PropertyValues["values"][number]

// One value of a field, a control as wide as the field's values (docs/model.md, "Inline
// editing"). An object is that object: its tile opens its page (src/typeMarks.tsx), and clicking
// its name renames it everywhere, as its page's title does. A name that can't be renamed (a system
// object's, or one in the trash) is plain text, so the field never offers an edit only to refuse
// it; an object in the trash also says so in words, and its tile opens nothing, because its page
// isn't shown. A number or a date is its text, edited in place: the edit replaces the value on this
// object, in its place, since the number itself never changes. A text is an object too: with a
// name it shows and renames its name, and without one it shows its words, and editing them changes
// the text itself, so every object it is a value of shows the new words. Words with a line break
// show on one line and are edited on the text's page, since a one-line field would drop the line
// breaks. Either way, a button takes the value off the field; it shows on hover and focus.
function ValueItem(props: {
  readonly place: Extract<Place, "sheet" | "cell">
  readonly objectId: string
  readonly propertyId: string
  readonly fieldName: string
  readonly value: FieldValue
}): JSX.Element {
  let input: HTMLInputElement | undefined
  const object = () => props.value.object
  const type = () => {
    const typeId = shownTypeOf(object().typeIds)
    return typeId === undefined ? undefined : typeById(typeId)
  }
  const key = keys.valueName(props.place, props.objectId, props.value.relationId)
  // A value's object never changes (a relation's objects are fixed), so whether it is a number, a
  // date or a text is read once.
  const literal = isLiteral(props.value.object)
  const text = isText(props.value.object)
  // SPEC-330: a day that an assertion of the graph made says where its year comes from; a day typed or changed by a person has no such
  // assertion and shows as it is. Read only for a date, and only when a store has assertions about this object.
  const isDate = props.value.object.typeIds.includes(SystemTypeId.date)
  const note = () =>
    isDate ? dateNote(live(Queries.assertionsAbout, props.objectId), props.propertyId, object().name, props.place) : undefined
  const edit = nameEdit(props.value.object.id, object)
  const field = createInlineText(
    literal
      ? {
        key,
        saved: () => object().name,
        target: {
          replace: {
            place: props.place,
            objectId: props.objectId,
            relationId: props.value.relationId,
            kind: props.value.object.typeIds.includes(SystemTypeId.number) ? "number" : "date"
          }
        }
      }
      : {
        key,
        saved: edit.saved,
        get target() {
          return edit.target
        }
      }
  )
  const renamable = () => !object().trashed && !isSystemObject(object().id) && editsInLine(object())
  // The label is read inside the field's props, so a rename updates it rather than drawing the
  // field anew, which would drop focus from it.
  const nameField = (label: () => string, placeholder?: string) => (
    <InlineText
      field={field}
      label={label()}
      placeholder={placeholder}
      class="kos-value-input"
      ref={(element) => (input = element)}
    />
  )
  const remove = () => (
    <button
      type="button"
      class="kos-value-x"
      aria-label={`Remove ${nameOf(object())} from ${props.fieldName}`}
      title="Remove"
      onClick={() => dispatch(new Remove({ objectId: props.objectId, relationId: props.value.relationId }))}
    >
      <X size={12} aria-hidden="true" />
    </button>
  )
  return (
    <div class="kos-value">
      <Show
        when={!literal}
        fallback={
          <span class="kos-control kos-literal" onMouseDown={(event) => focusFromCell(event, input)}>
            {nameField(() => `Value of ${props.fieldName}`)}
            {remove()}
            <Show when={note()}>
              {(shown) => (
                <span class="kos-date-words" classList={{ "kos-date-words-clipped": shown().clipped }} title={shown().title}>
                  {shown().text}
                </span>
              )}
            </Show>
          </span>
        }
      >
        <span
          class="kos-control kos-ref"
          classList={{ "kos-ref-trashed": object().trashed, "kos-ref-fixed": !renamable() }}
          onMouseDown={(event) => renamable() && focusFromCell(event, input)}
        >
          <Show when={!object().trashed} fallback={<ObjectTile type={type()} size="xs" />}>
            <OpenTile href={objectPath(object().id)} name={nameOf(object())}>
              <ObjectTile type={type()} size="xs" open />
            </OpenTile>
          </Show>
          <Show when={renamable()} fallback={<span class="kos-ref-name">{nameOf(object())}</span>}>
            {nameField(
              () => text && object().name === "" ? `Text of ${props.fieldName}` : `Name of ${nameOf(object())}`,
              text ? undefined : "Untitled"
            )}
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
      <InlineTextError field={field} />
    </div>
  )
}

// A property's type picker, open in its row's values column in place of what is there: right
// after the property was created on this page (property:create opens it), or once its icon or
// type was clicked. When it closes with focus in it (a type taken, or Escape), focus goes to its
// `returnTo`: the property's first "Add a value" after creating it on an object's page, the
// button that opened it otherwise.
const useTypeEditing = (place: "sheet" | "card", targetId: string, propertyId: string, name: () => string) => {
  const editor = keys.typePicker(place, targetId, propertyId)
  const opener = keys.typeButton(place, targetId, propertyId)
  const button = screenElement(opener)
  return {
    open: () => pickerOpen(editor),
    start: () => dispatch(new OpenPicker({ key: editor, returnTo: opener })),
    opener: button.ref,
    picker: () => <TypePicker editor={editor} label={`Type of ${name()}`} propertyId={propertyId} />
  }
}

function FieldRow(props: {
  readonly objectId: string
  readonly propertyId: string
  readonly entry: () => PropertyValues | undefined
}): JSX.Element {
  const name = () => props.entry()?.property.name ?? ""
  // The name is the property's, so renaming it here renames the field on every object that has it.
  const rename = createInlineText({
    key: keys.name("sheet", props.objectId, props.propertyId),
    saved: name,
    target: { rename: props.propertyId }
  })
  const type = useTypeEditing("sheet", props.objectId, props.propertyId, name)
  return (
    <div class="kos-sheet-row">
      <dt class="kos-sheet-label">
        <label class="kos-control kos-field-name">
          <button
            ref={type.opener}
            type="button"
            class="kos-kind-button"
            aria-label={`Change the type of ${name()}`}
            title="Change type"
            onClick={type.start}
          >
            <KindIcon kind={valueKindOf(props.propertyId)} />
          </button>
          <InlineText field={rename} label="Property name" class="kos-truncate" />
        </label>
      </dt>
      <dd class="kos-sheet-values">
        <Show
          when={type.open()}
          fallback={<FieldValues place="sheet" objectId={props.objectId} propertyId={props.propertyId} entry={props.entry} />}
        >
          {type.picker()}
        </Show>
      </dd>
      <InlineTextError field={rename} />
    </div>
  )
}

// A field's values, one per line, each with the `+` that adds a value right after it, or right
// before it with Alt; an empty field shows "Empty" instead (docs/model.md, "Inline editing").
// Beside the field's name on an object's page (`place` "sheet"), and in the field's cell in a
// type's table ("cell"), so a value is added and removed the same way in both. A picker opens as
// a line of its own where it adds: under or above its value, or in place of "Empty".
export function FieldValues(props: {
  readonly place: Extract<Place, "sheet" | "cell">
  readonly objectId: string
  readonly propertyId: string
  readonly entry: () => PropertyValues | undefined
}): JSX.Element {
  const name = () => props.entry()?.property.name ?? ""
  const relationIds = createMemo(() => props.entry()?.values.map((value) => value.relationId) ?? [], [], { equals: sameIds })
  const value = (relationId: string) => props.entry()?.values.find((each) => each.relationId === relationId)
  const kind = () => valueKindOf(props.propertyId)
  const editorAt = (anchor?: Anchor) => keys.values(props.place, props.objectId, props.propertyId, anchor)
  // Where a picker's value goes, as Values.add takes it: after its value, or after the one before
  // its value (first when there is none), or at the end.
  const afterOf = (anchor: Anchor | undefined): string | null | undefined => {
    if (anchor === undefined) return undefined
    if ("after" in anchor) return anchor.after
    const ids = relationIds()
    return ids[ids.indexOf(anchor.before) - 1] ?? null
  }
  const choicesAt = (anchor: Anchor | undefined) => (text: string, editor: Editor): ReadonlyArray<Choice> => {
    const add = (value: Add["value"]) =>
      new Add({ editor, place: props.place, objectId: props.objectId, propertyId: props.propertyId, value, after: afterOf(anchor) })
    return choices(text, add)
  }
  const choices = (text: string, add: (value: Add["value"]) => Add): ReadonlyArray<Choice> => {
    const current = kind()
    // A text typed here is plain text: the field gives it no markup.
    if (current === "texts") {
      return [{ key: "add", label: `Add “${text}”`, fallback: true, command: add({ text, formatId: SystemTypeId.plaintext }) }]
    }
    if (current !== "objects") {
      const literal = current === "numbers" ? { number: text } : { date: text }
      return [{ key: "add", label: `Add ${text}`, fallback: true, command: add(literal) }]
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
        detail: () => <ObjectTypeMark typeIds={object.typeIds} />,
        command: add({ objectId: object.id })
      })),
      // When the field expects a type of texts, such as #notes, the new object is a text, and one
      // made here is plain text, as in that type's table.
      {
        key: "create",
        label: `Create “${text}”`,
        fallback: true,
        command: add({ newObject: text, formatId: SystemTypeId.plaintext })
      }
    ]
  }
  const placeholder = () =>
    ({ objects: "Name", numbers: "A number, such as 3 or 0.1", dates: "A day, as YYYY-MM-DD", texts: "Text" })[kind()]
  const pickerAt = (anchor?: Anchor) => (
    <Show when={pickerOpen(editorAt(anchor))}>
      <div class="kos-adder-open">
        <Picker
          editor={editorAt(anchor)}
          label={`New value of ${name()}`}
          placeholder={placeholder()}
          choices={choicesAt(anchor)}
        />
      </div>
    </Show>
  )
  return (
    <>
      <For each={relationIds()}>
        {(relationId) => (
          <Show when={value(relationId)}>
            {(shown) => (
              <>
                {pickerAt({ before: relationId })}
                <div class="kos-value-line">
                  <ValueItem
                    place={props.place}
                    objectId={props.objectId}
                    propertyId={props.propertyId}
                    fieldName={name()}
                    value={shown()}
                  />
                  <AddNext
                    place={props.place}
                    objectId={props.objectId}
                    propertyId={props.propertyId}
                    relationId={relationId}
                    label={`Add a value to ${name()} after ${nameOf(shown().object)}`}
                  />
                </div>
                {pickerAt({ after: relationId })}
              </>
            )}
          </Show>
        )}
      </For>
      {/* An empty field says "Empty", as Notion's do, and pressing it adds the first value. */}
      <Show when={relationIds().length === 0} fallback={pickerAt()}>
        <Adder
          editor={editorAt()}
          opener={keys.addValue(props.place, props.objectId, props.propertyId)}
          name={`Add a value to ${name()}`}
          class="kos-control kos-value-add kos-value-add-empty"
          picker={() => (
            <Picker editor={editorAt()} label={`New value of ${name()}`} placeholder={placeholder()} choices={choicesAt(undefined)} />
          )}
        >
          Empty
        </Adder>
      </Show>
    </>
  )
}

// The `+` after a value: a click adds a value right after it, and an Alt-click, or Alt+Enter,
// right before it. While Alt is held its `+` turns into the add-above arrow (src/altKey.ts), so
// the hidden half says what it does before the click.
function AddNext(props: {
  readonly place: Extract<Place, "sheet" | "cell">
  readonly objectId: string
  readonly propertyId: string
  readonly relationId: string
  readonly label: string
}): JSX.Element {
  const opener = keys.addValue(props.place, props.objectId, props.propertyId, props.relationId)
  const button = screenElement(opener)
  const open = (above: boolean) =>
    dispatch(
      new OpenPicker({
        key: keys.values(props.place, props.objectId, props.propertyId, above ? { before: props.relationId } : { after: props.relationId }),
        returnTo: opener
      })
    )
  return (
    <button
      ref={button.ref}
      type="button"
      class="kos-control kos-value-add"
      aria-label={props.label}
      aria-keyshortcuts="Alt+Enter"
      title={`Add below · ${altKeyName}-click to add above`}
      onClick={(event) => open(event.altKey)}
      onKeyDown={(event) => {
        if (event.key !== "Enter" || !event.altKey) return
        event.preventDefault()
        open(true)
      }}
    >
      <Plus class="kos-add-below" size={16} aria-hidden="true" />
      <ArrowUpToLine class="kos-add-above" size={16} aria-hidden="true" />
    </button>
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
  const records = () => live(Queries.recordsOn, props.type.id)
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
          <AddField targetId={props.type.id} targetName={`#${props.type.name}`} place="card" />
        </div>
      </div>
    </li>
  )
}

// A property in a type's card, as a row of the object page's sheet: its name with what it holds,
// then, in the values column, the type its values have, and the button that takes it off the type.
// Clicking the name renames the property; clicking its type opens the type picker in its place.
function PropertyLine(props: {
  readonly type: Type
  readonly propertyId: string
  readonly relationId: string | undefined
}): JSX.Element {
  const name = () => live(Queries.object, props.propertyId)?.name ?? ""
  const rename = createInlineText({
    key: keys.name("card", props.type.id, props.propertyId),
    saved: name,
    target: { rename: props.propertyId }
  })
  const type = useTypeEditing("card", props.type.id, props.propertyId, name)
  return (
    <div class="kos-sheet-row kos-props-row">
      <dt class="kos-sheet-label">
        <label class="kos-props-name">
          <KindIcon kind={valueKindOf(props.propertyId)} />
          <InlineText field={rename} label="Property name" class="kos-truncate" />
        </label>
      </dt>
      <dd class="kos-props-values">
        <Show
          when={type.open()}
          fallback={
            <button
              ref={type.opener}
              type="button"
              class="kos-props-takes"
              aria-label={`Change the type of ${name()}`}
              title="Change type"
              onClick={type.start}
            >
              <ValueTypeMark propertyId={props.propertyId} />
            </button>
          }
        >
          {type.picker()}
        </Show>
        <Show when={props.relationId} fallback={<span class="kos-props-end" aria-hidden="true" />}>
          {(relationId) => (
            <button
              type="button"
              class="kos-value-remove"
              aria-label={`Remove the property ${name()} from #${props.type.name}`}
              title="Remove"
              onClick={() => dispatch(new Remove({ objectId: props.type.id, relationId: relationId() }))}
            >
              <X size={14} aria-hidden="true" />
            </button>
          )}
        </Show>
      </dd>
      <InlineTextError field={rename} />
    </div>
  )
}
