// The Library: the page where the schema is kept, with a tab for types and a tab for properties.
// Each tab has its own address (src/paths.ts), and the tabs are links drawn as the sidebar's
// section switcher draws its segments (src/tabs.tsx).
import type { Type, TypeId } from "./schema.ts"
import type { RouteSectionProps } from "@solidjs/router"
import { ChevronRight, CornerLeftUp, Hash, List, Plus } from "lucide-solid"
import { createMemo, onCleanup, Show } from "solid-js"
import { NewType } from "./commands/library/index.ts"
import { GraphRunPanel } from "./graphRunPanel.tsx"
import { type ColumnSpec, createDataTable, DataTableView, focusFromCell, RowCells } from "./dataTable.tsx"
import { LIBRARY_PROPERTIES_PATH, LIBRARY_TYPES_PATH, typePath } from "./paths.ts"
import { createInlineText, InlineText, InlineTextError } from "./inlineText.tsx"
import { subtypesOf, typeById, types } from "./schema.ts"
import { Tab, Tabs } from "./tabs.tsx"
import { dispatch } from "./screen/CommandBus.ts"
import { screenElement } from "./screen/element.ts"
import { keys } from "./screen/keys.ts"
import { newTypeRows } from "./screen/tab.ts"
import { isExpanded, toggle } from "./typeExpansion.ts"
import { ancestorsOf, isRecordedType, parentOf } from "./typeTree.ts"
import { OpenTile, TypeChip, TypeTile } from "./typeMarks.tsx"

export function LibraryPage(props: RouteSectionProps) {
  return (
    <>
      <h1 class="kos-title">Library</h1>
      <p class="kos-lede">Types and properties give objects their structure.</p>
      <GraphRunPanel />
      <Tabs label="Library">
        <Tab href={LIBRARY_TYPES_PATH} icon={Hash} label="Types" count={types().length} />
        <Tab href={LIBRARY_PROPERTIES_PATH} icon={List} label="Properties" />
      </Tabs>
      {props.children}
    </>
  )
}

// Every type in tree order: each type is followed by its subtypes, indented one step per level
// as in the sidebar. The Parent column says the same for screen readers, which don't see the
// indent. The rows are keyed by the type objects, which a reload keeps (src/schema.ts), so a
// name being edited keeps its draft and focus; tree rows are rebuilt on every read.
//
// The table's controls are every table's (src/dataTable.tsx). Sorting by name sorts each type's
// subtypes among themselves, so the tree holds; the Parent column can't be sorted, since
// siblings share their parent, but it can be hidden.
//
// A type's arrow expands and collapses its subtypes (src/typeExpansion.ts). An expanded type
// ends with a "+ New subtype" line, and the table ends with "+ New type". Each press adds an
// unsaved row just above its line, with the cursor in it (library:newType; the rows are the
// tab's state, src/screen/tables.ts). Naming it creates the type (text:save); Escape or an empty
// name takes the row away, so a stray press creates nothing, and Enter or Escape hands focus back
// to the line. Each press adds its own row, so a refused name in one row is never lost to another
// press.
//
// Collapsing a type hides the rows under it but never unmounts them, so a draft in a hidden
// row, a rename as well as a new type's name, is still there when the type is expanded again.
// So this table, unlike a type's, draws every row, not only those near the screen
// (src/dataTable.tsx, `TableRows`): a row taken out of the page saves what it holds.
export function TypesTab() {
  // True when the rows of `parentId`'s subtypes show: every type above them is expanded.
  const shown = (parentId: TypeId | null): boolean => {
    const parent = parentId === null ? undefined : typeById(parentId)
    return parent === undefined || (isExpanded(parent) && shown(parent.parentId))
  }
  // The top-level types, read again whenever any type is renamed, moved, created or trashed, so
  // TanStack takes the tree anew; the subtypes are read through `subRows`.
  const roots = createMemo(() => {
    for (const type of types()) void [type.name, type.parentId]
    return subtypesOf(null)
  })
  const data = createDataTable<Type>({
    rows: roots,
    subRows: (type) => subtypesOf(type.id),
    rowId: (type) => type.id,
    columns: () => typeColumns
  })
  const add = (parentId: TypeId | null) => dispatch(new NewType({ parentId }))
  // A blank row that loses focus to a press elsewhere in the table goes away only once the press
  // is over. Its field loses focus when the button goes down; if the row went then, everything
  // below it would move up under the pointer, and the click would land on another row or on
  // nothing. A tap counts too: the browser turns it into the same mouse events. The press is
  // noted in the capture phase, before anything in the table moves focus.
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
  // A row whose type was created goes at once: the type's own row has just come in, so the rows
  // below the new row don't move. The type's row takes its place by name among its siblings, so
  // siblings that sort after it still move down by one row.
  const whenPressEnds = (go: () => void) => {
    if (pressed) waiting.push(go)
    else go()
  }
  return (
    <DataTableView
      data={data}
      caption="Types"
      ref={(table) => table.addEventListener("mousedown", onMouseDown, true)}
      rows={{
        all: () => tableItems(data.rows(), newTypeRows()),
        row: (item: TableItem) =>
          "subtypeOf" in item ? (
            <NewLine
              label="New subtype"
              name={`New subtype of #${item.subtypeOf.name}`}
              parentId={item.subtypeOf.id}
              depth={depthOf(item.subtypeOf.id)}
              span={data.span()}
              hidden={!shown(item.subtypeOf.id)}
              add={() => add(item.subtypeOf.id)}
            />
          ) : "name" in item ? (
            <TypeRow
              type={item}
              columns={data.columnIds}
              hidden={!shown(item.parentId)}
              expanded={isExpanded(item)}
              toggle={() => toggle(item)}
            />
          ) : (
            <NewTypeRow row={item} columns={data.columnIds} hidden={!shown(item.parentId)} whenPressEnds={whenPressEnds} />
          )
      }}
      after={
        <>
          <Show when={types().length === 0 && newTypeRows().length === 0}>
            <tr>
              <td colSpan={data.span()} class="kos-grid-empty">
                No types of your own yet. A type is a class of objects, such as #books.
              </td>
            </tr>
          </Show>
          <NewLine label="New type" parentId={null} depth={0} span={data.span()} hidden={false} add={() => add(null)} />
        </>
      }
    />
  )
}

const typeColumns: ReadonlyArray<ColumnSpec<Type>> = [
  { id: "name", label: "Name", icon: Hash, width: 440, sortValues: () => (type) => type.name, hideable: false },
  { id: "parent", label: "Parent", icon: CornerLeftUp, width: 240, hideable: true }
]

// A type that exists only as a row until it is named, as the tab's state holds it.
interface NewRow {
  readonly id: string
  readonly parentId: TypeId | null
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

// A type in TanStack's rows: the type, and its subtypes in the table's order.
interface TypeNode {
  readonly original: Type
  readonly subRows: ReadonlyArray<TypeNode>
}

type TableItem = Type | NewRow | SubtypeLine

// The table's rows in order. Under each type come its subtypes, each with everything under it,
// then the type's new rows, then its "+ New subtype" line, so a new row opens just above the
// line that added it. `#file` and `#folder` have no such line: no type goes under them. New
// top-level rows come last, above "+ New type", and so does a new row whose parent is gone
// (another tab can trash it meanwhile), so its draft isn't lost.
const tableItems = (
  nodes: ReadonlyArray<TypeNode>,
  rows: ReadonlyArray<NewRow>
): ReadonlyArray<TableItem> => {
  const under = (level: ReadonlyArray<TypeNode>): ReadonlyArray<TableItem> =>
    level.flatMap(({ original: type, subRows }) => [
      type,
      ...under(subRows),
      ...rows.filter((row) => row.parentId === type.id),
      ...(isRecordedType(type) ? [] : [subtypeLineOf(type)])
    ])
  const parentless = rows.filter((row) => row.parentId === null || typeById(row.parentId) === undefined)
  return [...under(nodes), ...parentless]
}

const depthOf = (parentId: TypeId | null): number => {
  const parent = parentId === null ? undefined : typeById(parentId)
  return parent === undefined ? 0 : ancestorsOf(parent).length + 1
}

// The name cell works like a cell in Craft's tables: the name is never a link. Clicking
// anywhere in the cell edits the name, and the type's tile opens its page (docs/model.md, "Inline
// editing"). The disclosure arrow before the cell expands and collapses the type's subtypes.
// `#text`, `#file` and `#folder`, which are built in, only show their names.
function TypeRow(props: {
  readonly type: Type
  readonly columns: () => ReadonlyArray<string>
  readonly hidden: boolean
  readonly expanded: boolean
  readonly toggle: () => void
}) {
  let input: HTMLInputElement | undefined
  const type = (): Type => props.type
  const name = createInlineText({
    key: keys.name("library", type().id),
    saved: () => type().name,
    target: { rename: type().id }
  })
  const parent = () => parentOf(type())
  const nameCell = () => (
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
        <div class="kos-control kos-name-cell" onMouseDown={(event) => focusFromCell(event, input)}>
          <OpenTile href={typePath(type().id)} name={`#${type().name}`}>
            <TypeTile type={type()} size="sm" open />
          </OpenTile>
          <Show when={!type().builtIn} fallback={<span class="kos-cell-fixed">{type().name}</span>}>
            <InlineText
              field={name}
              label={`Name of #${type().name}`}
              class="kos-cell-input"
              ref={(element) => (input = element)}
            />
          </Show>
        </div>
      </div>
      <InlineTextError field={name} />
    </td>
  )
  return (
    <tr class="kos-row" hidden={props.hidden}>
      <RowCells columns={props.columns} cell={(id) => id === "parent" ? <ParentCell parent={parent()} /> : nameCell()} />
    </tr>
  )
}

function ParentCell(props: { readonly parent: Type | undefined }) {
  return (
    <td>
      <Show when={props.parent}>{(parent) => <TypeChip type={parent()} />}</Show>
    </td>
  )
}

// "+ New type" or "+ New subtype", at the indent of the rows it adds. `name` tells a screen
// reader whose subtype, since every such line reads the same. Focus comes back to it after its
// row is named or cancelled.
function NewLine(props: {
  readonly label: string
  readonly name?: string
  readonly parentId: TypeId | null
  readonly depth: number
  readonly span: number
  readonly hidden: boolean
  readonly add: () => void
}) {
  const button = screenElement(keys.newTypeLine(props.parentId))
  return (
    <tr class="kos-new-row" hidden={props.hidden}>
      <td colSpan={props.span}>
        <button
          ref={button.ref}
          type="button"
          class="kos-new"
          style={{ "--depth": props.depth }}
          aria-label={props.name}
          onClick={() => props.add()}
        >
          <Plus size={16} aria-hidden="true" />
          {props.label}
        </button>
      </td>
    </tr>
  )
}

// An unsaved row: the cursor is in its name from the start, and it goes away once the type is
// created (the type's own row takes its place), on Escape, or when it's left blank, after the
// press that took focus away has ended (`whenPressEnds`).
function NewTypeRow(props: {
  readonly row: NewRow
  readonly columns: () => ReadonlyArray<string>
  readonly hidden: boolean
  readonly whenPressEnds: (go: () => void) => void
}) {
  let input: HTMLInputElement | undefined
  const parent = () => (props.row.parentId === null ? undefined : typeById(props.row.parentId))
  const name = createInlineText({
    key: keys.newType(props.row.id),
    saved: () => "",
    target: { newType: { rowId: props.row.id, parentId: props.row.parentId } },
    leave: (save, text) => text.trim() === "" ? props.whenPressEnds(save) : save()
  })
  const nameCell = () => (
    <td class="kos-tree-cell" style={{ "--depth": depthOf(props.row.parentId) }}>
      <div class="kos-tree-line">
        <span class="kos-disclosure-slot" aria-hidden="true" />
        <div class="kos-control kos-name-cell" onMouseDown={(event) => focusFromCell(event, input)}>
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
  )
  return (
    <tr class="kos-row" hidden={props.hidden}>
      <RowCells columns={props.columns} cell={(id) => id === "parent" ? <ParentCell parent={parent()} /> : nameCell()} />
    </tr>
  )
}

// Properties are created from a field, on an object's page or a type's page. This tab doesn't
// list them yet.
export function PropertiesTab() {
  return (
    <p class="kos-empty kos-tab-empty">
      Properties aren't listed here yet. A property is what an object has values of, such as Author or
      Published. Create one with "Add property" on an object's page or a type's page.
    </p>
  )
}
