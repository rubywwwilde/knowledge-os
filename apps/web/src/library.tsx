// The Library: the page where the schema is kept, with a tab for types and a tab for properties.
// Each tab has its own address (src/paths.ts), and the tabs are links drawn as the sidebar's
// section switcher draws its segments. The behaviour of the forms lives in src/schemaForms.ts.
import type { Type, TypeId } from "@knowledge-os/domain/Type"
import { A, type RouteSectionProps } from "@solidjs/router"
import { CircleArrowRight, CornerLeftUp, Hash, List, Plus } from "lucide-solid"
import { createSignal, For, onMount, Show } from "solid-js"
import { cx } from "./lib/cva.ts"
import { LIBRARY_PROPERTIES_PATH, LIBRARY_TYPES_PATH, typePath } from "./paths.ts"
import { createInlineText, InlineText, InlineTextError } from "./inlineText.tsx"
import { typeById, types } from "./schema.ts"
import { createType, renameType } from "./schemaForms.ts"
import { ancestorsOf, parentOf, schemaLoaded, treeRows } from "./typeTree.ts"
import { TypeChip, TypeTile } from "./typeMarks.tsx"
import { buttonVariants } from "./ui/button.tsx"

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
// "+ New type" and a row's "+" add an unsaved row, at the end of the table or after the
// row's subtypes, with the cursor in it. Naming it creates the type (src/schemaForms.ts);
// Escape or an empty name takes the row away, so a stray press creates nothing. Each press
// adds its own row, so a refused name in one row is never lost to another press.
export function TypesTab() {
  const [newRows, setNewRows] = createSignal<ReadonlyArray<NewRow>>([])
  const add = (parentId: TypeId | null, opener: HTMLElement) => {
    setNewRows((rows) => [...rows, { parentId, opener }])
  }
  // A row that goes away while its field has focus (Enter or Escape) hands focus back to
  // the button that added it, so the next type is one more press away.
  const remove = (row: NewRow, element: HTMLElement | undefined) => {
    const hadFocus = element?.contains(document.activeElement) === true
    setNewRows((rows) => rows.filter((other) => other !== row))
    if (hadFocus && row.opener.isConnected) row.opener.focus()
  }
  return (
    <table class="kos-grid">
      <caption class="sr-only">Types</caption>
      <colgroup>
        <col />
        <col class="kos-col-parent" />
        <col class="kos-col-actions" />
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
          <th scope="col">
            <span class="sr-only">Actions</span>
          </th>
        </tr>
      </thead>
      <tbody>
        <For each={withNewRows(newRows())}>
          {(item) =>
            "opener" in item ? (
              <NewTypeRow row={item} remove={remove} />
            ) : (
              <TypeRow type={item} add={add} />
            )}
        </For>
        <Show when={schemaLoaded() && types().length === 0 && newRows().length === 0}>
          <tr>
            <td colSpan={3} class="kos-grid-empty">No types yet. A type is a class of objects, such as #books.</td>
          </tr>
        </Show>
        <tr class="kos-new-row">
          <td colSpan={3}>
            <button type="button" class="kos-new" onClick={(event) => add(null, event.currentTarget)}>
              <Plus size={16} aria-hidden="true" />
              New type
            </button>
          </td>
        </tr>
      </tbody>
    </table>
  )
}

// A type that exists only as a row until it is named.
interface NewRow {
  readonly parentId: TypeId | null
  readonly opener: HTMLElement
}

// The types in tree order with the new rows placed among them: a new subtype's row after
// its parent's last descendant, a new top-level type's row at the end.
const withNewRows = (rows: ReadonlyArray<NewRow>): ReadonlyArray<Type | NewRow> => {
  const items: Array<Type | NewRow> = treeRows().map((row) => row.type)
  for (const row of rows) {
    const parent = row.parentId === null ? undefined : typeById(row.parentId)
    let at = items.length
    if (parent !== undefined) {
      at = items.indexOf(parent) + 1
      while (at < items.length && isUnder(items[at], parent)) at++
    }
    items.splice(at, 0, row)
  }
  return items
}

// True when the item sits in `parent`'s subtree: its own parent is `parent` or under it.
const isUnder = (item: Type | NewRow | undefined, parent: Type): boolean => {
  if (item === undefined) return false
  const above = "opener" in item ? (item.parentId === null ? undefined : typeById(item.parentId)) : parentOf(item)
  return above !== undefined && (above === parent || ancestorsOf(above).includes(parent))
}

const depthOf = (parentId: TypeId | null): number => {
  const parent = parentId === null ? undefined : typeById(parentId)
  return parent === undefined ? 0 : ancestorsOf(parent).length + 1
}

// The name cell works like a cell in Craft's tables: the name is never a link. Clicking
// anywhere in the cell edits the name, and the round arrow at the cell's right edge opens the
// type's page.
function TypeRow(props: { readonly type: Type; readonly add: (parentId: TypeId, opener: HTMLElement) => void }) {
  let input: HTMLInputElement | undefined
  const type = (): Type => props.type
  const name = createInlineText({ saved: () => type().name, save: renameType(type) })
  const parent = () => parentOf(type())
  return (
    <tr class="kos-row">
      <td class="kos-tree-cell" style={{ "--depth": ancestorsOf(type()).length }}>
        <div class="kos-name-cell" onClick={(event) => focusFromCell(event, input)}>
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
        <InlineTextError field={name} />
      </td>
      <td>
        <Show when={parent()}>{(parent) => <TypeChip type={parent()} />}</Show>
      </td>
      <td class="kos-row-actions">
        <button
          type="button"
          aria-label={`New subtype of #${type().name}`}
          title={`New subtype of #${type().name}`}
          onClick={(event) => props.add(type().id, event.currentTarget)}
          class={cx(buttonVariants({ variant: "ghost", size: "sm" }), "w-7 px-0")}
        >
          <Plus size={15} aria-hidden="true" />
        </button>
      </td>
    </tr>
  )
}

// An unsaved row: the cursor is in its name from the start, and it goes away once the type is
// created (the type's own row takes its place), on Escape, or when it's left empty.
function NewTypeRow(props: {
  readonly row: NewRow
  readonly remove: (row: NewRow, element: HTMLElement | undefined) => void
}) {
  let tr: HTMLTableRowElement | undefined
  let input: HTMLInputElement | undefined
  const parent = () => (props.row.parentId === null ? undefined : typeById(props.row.parentId))
  const name = createInlineText({
    saved: () => "",
    save: createType(props.row.parentId),
    onDone: () => props.remove(props.row, tr)
  })
  onMount(() => input?.focus())
  return (
    <tr ref={tr} class="kos-row kos-row-new">
      <td class="kos-tree-cell" style={{ "--depth": depthOf(props.row.parentId) }}>
        <div class="kos-name-cell" onClick={(event) => focusFromCell(event, input)}>
          <span class="kos-tile-slot" aria-hidden="true" />
          <InlineText
            field={name}
            label={parent() === undefined ? "Name of the new type" : `Name of the new subtype of #${parent()?.name}`}
            placeholder="Name"
            class="kos-cell-input"
            ref={(element) => (input = element)}
          />
        </div>
        <InlineTextError field={name} />
      </td>
      <td>
        <Show when={parent()}>{(parent) => <TypeChip type={parent()} />}</Show>
      </td>
      <td />
    </tr>
  )
}

// A click on the cell around the field (the tile, the padding) edits the name too; a click on
// the field or the open arrow does what it does anyway.
const focusFromCell = (event: MouseEvent, input: HTMLInputElement | undefined) => {
  if (event.target instanceof Element && event.target.closest("input, a") !== null) return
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
