// The Library: the page where the schema is kept, with a tab for types and a tab for properties.
// Each tab has its own address (src/paths.ts), and the tabs are links drawn as the sidebar's
// section switcher draws its segments. The behaviour of the forms lives in src/schemaForms.ts.
import type { Type, TypeId } from "@knowledge-os/domain/Type"
import { A, type RouteSectionProps } from "@solidjs/router"
import { ChevronRight, CircleArrowRight, CornerLeftUp, Hash, List, Plus } from "lucide-solid"
import { createSignal, For, onCleanup, onMount, Show } from "solid-js"
import { LIBRARY_PROPERTIES_PATH, LIBRARY_TYPES_PATH, typePath } from "./paths.ts"
import { createInlineText, InlineText, InlineTextError } from "./inlineText.tsx"
import { subtypesOf, typeById, types } from "./schema.ts"
import { createType, renameType } from "./schemaForms.ts"
import { createExpansion } from "./typeExpansion.ts"
import { ancestorsOf, parentOf, schemaLoaded } from "./typeTree.ts"
import { TypeChip, TypeTile } from "./typeMarks.tsx"

export function LibraryPage(props: RouteSectionProps) {
  return (
    <>
      <h1 class="kos-title">Library</h1>
      <p class="kos-lede">Types and properties give objects their structure.</p>
      <nav aria-label="Library" class="kos-segments kos-tabs">
        <A href={LIBRARY_TYPES_PATH} end class="kos-segment kos-tab" activeClass="kos-segment-on" inactiveClass="">
          <Hash size={15} aria-hidden="true" />
          Types
          <Show when={schemaLoaded()}>
            <span class="kos-count">{types().length}</span>
          </Show>
        </A>
        <A href={LIBRARY_PROPERTIES_PATH} end class="kos-segment kos-tab" activeClass="kos-segment-on" inactiveClass="">
          <List size={15} aria-hidden="true" />
          Properties
        </A>
      </nav>
      {props.children}
    </>
  )
}

// Every type in tree order: each type is followed by its subtypes, indented one step per level
// as in the sidebar. The Parent column says the same for screen readers, which don't see the
// indent. The rows are keyed by the type objects, which a reload keeps (src/schema.ts), so a
// name being edited keeps its draft and focus; tree rows are rebuilt on every read.
//
// A type's arrow expands and collapses its subtypes (src/typeExpansion.ts). An expanded type
// ends with a "+ New subtype" line, and the table ends with "+ New type". Each press adds an
// unsaved row just above its line, with the cursor in it. Naming it creates the type
// (src/schemaForms.ts); Escape or an empty name takes the row away, so a stray press creates
// nothing. Each press adds its own row, so a refused name in one row is never lost to another
// press.
//
// Collapsing a type hides the rows under it but never unmounts them, so a draft in a hidden
// row, a rename as well as a new type's name, is still there when the type is expanded again.
export function TypesTab() {
  const expansion = createExpansion()
  // True when the rows of `parentId`'s subtypes show: every type above them is expanded.
  const shown = (parentId: TypeId | null): boolean => {
    const parent = parentId === null ? undefined : typeById(parentId)
    return parent === undefined || (expansion.isExpanded(parent) && shown(parent.parentId))
  }
  const [newRows, setNewRows] = createSignal<ReadonlyArray<NewRow>>([])
  const add = (parentId: TypeId | null, opener: HTMLElement) => {
    setNewRows((rows) => [...rows, { parentId, opener }])
  }
  // A row that created nothing and loses focus to a press elsewhere in the table goes away
  // only once the press is over. Its field loses focus when the button goes down; if the row
  // went then, everything below it would move up under the pointer, and the click would land
  // on another row or on nothing. A tap counts too: the browser turns it into the same mouse
  // events. The press is noted in the capture phase, before anything in the table moves focus.
  let pressed = false
  const waiting: Array<() => void> = []
  const onMouseDown = (event: MouseEvent) => {
    // Another button makes no click, so there is nothing to protect.
    if (event.button === 0) pressed = true
  }
  const release = () => {
    if (!pressed) return
    pressed = false
    // After the click, which the browser sends in the same task as the mouseup.
    setTimeout(() => waiting.splice(0).forEach((go) => go()))
  }
  // A press can also end without a mouseup: dragging a link ends in a dragend, and a context
  // menu or another window can take the pointer. Each of them ends it too, so a row never
  // waits for a press that is over.
  const ends = ["mouseup", "dragend", "contextmenu", "blur"] as const
  for (const name of ends) window.addEventListener(name, release)
  onCleanup(() => {
    for (const name of ends) window.removeEventListener(name, release)
  })
  // A row that goes away while its field has focus (Enter or Escape) hands focus back to
  // the button that added it, so the next type is one more press away. A row whose type was
  // created goes at once: the type's own row has just come in, so the rows below the new row
  // don't move. The type's row takes its place by name among its siblings, so siblings that
  // sort after it still move down by one row.
  const remove = (row: NewRow, element: HTMLElement | undefined, created: boolean) => {
    const hadFocus = element?.contains(document.activeElement) === true
    const go = () => {
      setNewRows((rows) => rows.filter((other) => other !== row))
      if (hadFocus && row.opener.isConnected) row.opener.focus()
    }
    if (pressed && !hadFocus && !created) waiting.push(go)
    else go()
  }
  return (
    <table class="kos-grid" ref={(table) => table.addEventListener("mousedown", onMouseDown, true)}>
      <caption class="sr-only">Types</caption>
      <colgroup>
        <col />
        <col class="kos-col-parent" />
      </colgroup>
      <thead>
        <tr>
          <th scope="col">
            <span class="kos-th">
              <Hash size={14} aria-hidden="true" />
              Name
            </span>
          </th>
          <th scope="col">
            <span class="kos-th">
              <CornerLeftUp size={14} aria-hidden="true" />
              Parent
            </span>
          </th>
        </tr>
      </thead>
      <tbody>
        <For each={tableItems(newRows())}>
          {(item) =>
            "opener" in item ? (
              <NewTypeRow row={item} hidden={!shown(item.parentId)} remove={remove} />
            ) : "subtypeOf" in item ? (
              <NewLine
                label="New subtype"
                name={`New subtype of #${item.subtypeOf.name}`}
                depth={depthOf(item.subtypeOf.id)}
                hidden={!shown(item.subtypeOf.id)}
                add={(opener) => add(item.subtypeOf.id, opener)}
              />
            ) : (
              <TypeRow
                type={item}
                hidden={!shown(item.parentId)}
                expanded={expansion.isExpanded(item)}
                toggle={() => expansion.toggle(item)}
              />
            )}
        </For>
        <Show when={schemaLoaded() && types().length === 0 && newRows().length === 0}>
          <tr>
            <td colSpan={2} class="kos-grid-empty">No types yet. A type is a class of objects, such as #books.</td>
          </tr>
        </Show>
        <NewLine label="New type" depth={0} hidden={false} add={(opener) => add(null, opener)} />
      </tbody>
    </table>
  )
}

// A type that exists only as a row until it is named.
interface NewRow {
  readonly parentId: TypeId | null
  readonly opener: HTMLElement
}

// The "+ New subtype" line at the end of an expanded type.
interface SubtypeLine {
  readonly subtypeOf: Type
}

// One line per type, kept as long as the type is, so the line's button survives the table
// being rebuilt and focus can come back to it after its new row is named.
const subtypeLines = new WeakMap<Type, SubtypeLine>()
const subtypeLineOf = (type: Type): SubtypeLine => {
  let line = subtypeLines.get(type)
  if (line === undefined) {
    line = { subtypeOf: type }
    subtypeLines.set(type, line)
  }
  return line
}

// The table's rows in order. Under each type come its subtypes, each with everything under it,
// then the type's new rows, then its "+ New subtype" line, so a new row opens just above the
// line that added it. New top-level rows come last, above "+ New type", and so does a new row
// whose parent is gone (an agent can trash it meanwhile), so its draft isn't lost.
const tableItems = (rows: ReadonlyArray<NewRow>): ReadonlyArray<Type | NewRow | SubtypeLine> => {
  const under = (parentId: TypeId | null): ReadonlyArray<Type | NewRow | SubtypeLine> =>
    subtypesOf(parentId).flatMap((type) => [
      type,
      ...under(type.id),
      ...rows.filter((row) => row.parentId === type.id),
      subtypeLineOf(type)
    ])
  const parentless = rows.filter((row) => row.parentId === null || typeById(row.parentId) === undefined)
  return [...under(null), ...parentless]
}

const depthOf = (parentId: TypeId | null): number => {
  const parent = parentId === null ? undefined : typeById(parentId)
  return parent === undefined ? 0 : ancestorsOf(parent).length + 1
}

// The name cell works like a cell in Craft's tables: the name is never a link. Clicking
// anywhere in the cell edits the name, and the round arrow at the cell's right edge opens the
// type's page. The disclosure arrow before the cell expands and collapses the type's subtypes.
function TypeRow(props: {
  readonly type: Type
  readonly hidden: boolean
  readonly expanded: boolean
  readonly toggle: () => void
}) {
  let input: HTMLInputElement | undefined
  const type = (): Type => props.type
  const name = createInlineText({ saved: () => type().name, save: renameType(type) })
  const parent = () => parentOf(type())
  return (
    <tr class="kos-row" hidden={props.hidden}>
      <td class="kos-tree-cell" style={{ "--depth": ancestorsOf(type()).length }}>
        <div class="kos-tree-line">
          <button
            type="button"
            class="kos-disclosure"
            classList={{ "kos-disclosure-leaf": subtypesOf(type().id).length === 0 }}
            aria-expanded={props.expanded}
            aria-label={`Subtypes of #${type().name}`}
            onClick={() => props.toggle()}
          >
            <ChevronRight size={14} aria-hidden="true" />
          </button>
          <div class="kos-name-cell" onMouseDown={(event) => focusFromCell(event, input)}>
            <TypeTile type={type()} size="sm" />
            <InlineText
              field={name}
              label={`Name of #${type().name}`}
              class="kos-cell-input"
              ref={(element) => (input = element)}
            />
            <A
              href={typePath(type().id)}
              aria-label={`Open #${type().name}`}
              title={`Open #${type().name}`}
              class="kos-open"
            >
              <CircleArrowRight size={17} aria-hidden="true" />
            </A>
          </div>
        </div>
        <InlineTextError field={name} />
      </td>
      <td>
        <Show when={parent()}>{(parent) => <TypeChip type={parent()} />}</Show>
      </td>
    </tr>
  )
}

// "+ New type" or "+ New subtype", at the indent of the rows it adds. `name` tells a screen
// reader whose subtype, since every such line reads the same.
function NewLine(props: {
  readonly label: string
  readonly name?: string
  readonly depth: number
  readonly hidden: boolean
  readonly add: (opener: HTMLElement) => void
}) {
  return (
    <tr class="kos-new-row" hidden={props.hidden}>
      <td colSpan={2}>
        <button
          type="button"
          class="kos-new"
          style={{ "--depth": props.depth }}
          aria-label={props.name}
          onClick={(event) => props.add(event.currentTarget)}
        >
          <Plus size={16} aria-hidden="true" />
          {props.label}
        </button>
      </td>
    </tr>
  )
}

// An unsaved row: the cursor is in its name from the start, and it goes away once the type is
// created (the type's own row takes its place), on Escape, or when it's left empty.
function NewTypeRow(props: {
  readonly row: NewRow
  readonly hidden: boolean
  readonly remove: (row: NewRow, element: HTMLElement | undefined, created: boolean) => void
}) {
  let tr: HTMLTableRowElement | undefined
  let input: HTMLInputElement | undefined
  const parent = () => (props.row.parentId === null ? undefined : typeById(props.row.parentId))
  const create = createType(props.row.parentId)
  // Whether the last save created the type. A blank name saves without a refusal too, but
  // creates nothing.
  let created = false
  const name = createInlineText({
    saved: () => "",
    save: async (text) => {
      const refusal = await create(text)
      created = refusal === undefined && text.trim() !== ""
      return refusal
    },
    onDone: () => props.remove(props.row, tr, created)
  })
  onMount(() => input?.focus())
  return (
    <tr ref={tr} class="kos-row" hidden={props.hidden}>
      <td class="kos-tree-cell" style={{ "--depth": depthOf(props.row.parentId) }}>
        <div class="kos-tree-line">
          <span class="kos-disclosure-slot" aria-hidden="true" />
          <div class="kos-name-cell" onMouseDown={(event) => focusFromCell(event, input)}>
            <span class="kos-tile-slot" aria-hidden="true" />
            <InlineText
              field={name}
              label={parent() === undefined ? "Name of the new type" : `Name of the new subtype of #${parent()?.name}`}
              placeholder="Name"
              class="kos-cell-input"
              ref={(element) => (input = element)}
            />
          </div>
        </div>
        <InlineTextError field={name} />
      </td>
      <td>
        <Show when={parent()}>{(parent) => <TypeChip type={parent()} />}</Show>
      </td>
    </tr>
  )
}

// A press on the cell around the field (the tile, the padding) edits the name too; a press on
// the field or the open arrow does what it does anyway. The press doesn't take focus first, so
// a field already being edited keeps it: it isn't saved, and an empty new row isn't removed.
const focusFromCell = (event: MouseEvent, input: HTMLInputElement | undefined) => {
  if (event.target instanceof Element && event.target.closest("input, a") !== null) return
  event.preventDefault()
  input?.focus()
}

// Properties are defined and attached to types in MAR-103, which also decides how this tab
// shows them. Until then it only says what a property is.
export function PropertiesTab() {
  return (
    <p class="kos-empty kos-tab-empty">
      Properties aren't available yet. A property is a field, such as Published or Status, that is defined once and
      attached to types.
    </p>
  )
}
