// The tables of the web app (MAR-122): the Library's Types table and a type's Objects table. TanStack
// Table keeps their columns, and this file draws what every table shares, with the controls of
// Notion's tables that TanStack gives:
//
// - A column's header opens a menu: sort ascending, sort descending, remove the sort, hide.
//   One column sorts at a time. Empty values go last either way.
// - A column's right edge is dragged to resize it, or focused and moved with the arrow keys.
//   Double-clicking the edge puts the width back.
// - The last header holds a menu of every column, on every table, to hide and show them. The
//   first column names the row and is never hidden, as in Notion: it is listed, always checked.
//
// None of this is remembered: a reload puts the sort, the widths and the hidden columns back.
//
// Each table draws its own rows, keyed by what they show (a type, an object's ID), never by
// TanStack's row objects, which are new whenever the data changes. So a row stays in the page
// while the Lake changes, and a name being edited or a picker open in a cell keeps what you
// typed. TanStack gives the order of the rows and which columns show, at what width.
import { DropdownMenu } from "@kobalte/core/dropdown-menu"
import {
  type Column,
  type ColumnDef,
  columnResizingFeature,
  columnSizingFeature,
  columnVisibilityFeature,
  createSortedRowModel,
  createTable,
  type Header,
  type Row,
  type RowData,
  rowSortingFeature,
  tableFeatures
} from "@tanstack/solid-table"
import { ArrowDown, ArrowUp, Check, EyeOff, type LucideProps, SlidersHorizontal, X } from "lucide-solid"
import { createMemo, For, type JSX, Show } from "solid-js"

const features = tableFeatures({
  rowSortingFeature,
  sortedRowModel: createSortedRowModel(),
  columnSizingFeature,
  columnResizingFeature,
  columnVisibilityFeature
})

type Features = typeof features

// Narrower than this, a header's icon and the start of its name no longer fit.
const MIN_WIDTH = 90
// Arrow keys on a column's edge move it by this much.
const KEY_STEP = 16
// The space after the last column, which holds the columns menu. Rows fill it too, so their
// hover reaches the table's right edge.
const END_WIDTH = 44

// A column's width in the table. The first column, which names the row and is never hidden,
// takes the page's width that the other columns leave, so a name isn't cut with an ellipsis
// while there is room for it, whatever columns follow it, as in `#file`'s table. Every other
// column keeps its own width. Narrowing the name column below its share then shows no change;
// once the columns are wider than the page, it has its own width too.
const colWidth = <Data extends RowData>(data: DataTable<Data>, id: string, index: number): string | undefined =>
  index === 0 ? undefined : `${data.table.getColumn(id)?.getSize() ?? MIN_WIDTH}px`

export interface ColumnSpec<Data> {
  readonly id: string
  readonly label: string
  readonly icon: (props: LucideProps) => JSX.Element
  readonly width: number
  // What the rows are sorted by in this column; undefined when the row has no value. A column
  // without it can't be sorted.
  readonly sortValue?: ((row: Data) => string | number | undefined) | undefined
  readonly hideable: boolean
}

const byText = new Intl.Collator(undefined, { sensitivity: "base", numeric: true })

const compareValues = <Data extends RowData>(a: Row<Features, Data>, b: Row<Features, Data>, columnId: string): number => {
  const x = a.getValue<string | number>(columnId)
  const y = b.getValue<string | number>(columnId)
  return typeof x === "number" && typeof y === "number" ? x - y : byText.compare(String(x), String(y))
}

const sameIds = (a: ReadonlyArray<string>, b: ReadonlyArray<string>) =>
  a.length === b.length && a.every((id, index) => id === b[index])

export type DataTable<Data extends RowData> = ReturnType<typeof createDataTable<Data>>

// `rows` are the top-level rows; `subRows`, when given, the rows under each, sorted within it.
// The `hidden` columns start hidden; the columns menu shows them.
export const createDataTable = <Data extends RowData>(options: {
  readonly rows: () => ReadonlyArray<Data>
  readonly columns: () => ReadonlyArray<ColumnSpec<Data>>
  readonly rowId: (row: Data) => string
  readonly subRows?: (row: Data) => ReadonlyArray<Data>
  readonly hidden?: ReadonlyArray<string> | undefined
}) => {
  const specs = createMemo(() => new Map(options.columns().map((spec) => [spec.id, spec])))
  const columns = createMemo(() =>
    options.columns().map((spec): ColumnDef<Features, Data> => ({
      id: spec.id,
      header: spec.label,
      size: spec.width,
      minSize: MIN_WIDTH,
      enableHiding: spec.hideable,
      ...(spec.sortValue === undefined
        ? { enableSorting: false }
        : { accessorFn: spec.sortValue, sortFn: compareValues, sortUndefined: "last" })
    }))
  )
  const table = createTable({
    features,
    get data() {
      return options.rows()
    },
    get columns() {
      return columns()
    },
    getRowId: (row) => options.rowId(row),
    ...(options.subRows === undefined ? {} : { getSubRows: options.subRows }),
    columnResizeMode: "onChange",
    enableMultiSort: false,
    initialState: { columnVisibility: Object.fromEntries((options.hidden ?? []).map((id) => [id, false])) }
  })
  // The IDs of the columns that show, in order. Equal lists are the same list, so the cells of a
  // row aren't drawn again when a column is resized or the rows are sorted.
  const columnIds = createMemo(() => table.getVisibleLeafColumns().map((column) => column.id), [], { equals: sameIds })
  return {
    table,
    spec: (id: string) => specs().get(id),
    header: (id: string) => table.getHeaderGroups()[0]?.headers.find((header) => header.column.id === id),
    columnIds,
    // A cell that spans the whole row, as an empty table's message does, spans this many.
    span: () => columnIds().length + 1,
    // The rows in order, top-level ones only; each holds its sorted `subRows`.
    rows: () => table.getRowModel().rows,
    // The IDs of the rows in order, for a table without sub-rows.
    rowIds: createMemo(() => table.getRowModel().rows.map((row) => row.id), [], { equals: sameIds })
  }
}

// The table: its columns at their widths, the header, and the rows the page draws as `children`.
// Each row draws its cells with `RowCells`; a cell that spans the row spans `span()` columns.
export function DataTableView<Data extends RowData>(props: {
  readonly data: DataTable<Data>
  readonly caption: string
  readonly class?: string
  readonly ref?: (element: HTMLTableElement) => void
  readonly children: JSX.Element
}): JSX.Element {
  const table = () => props.data.table
  return (
    <div class="kos-table-scroll">
      <table
        ref={props.ref}
        class={`kos-grid ${props.class ?? ""}`}
        style={{ width: `max(100%, ${table().getTotalSize() + END_WIDTH}px)` }}
      >
        <caption class="sr-only">{props.caption}</caption>
        <colgroup>
          <For each={props.data.columnIds()}>
            {(id, index) => <col style={{ width: colWidth(props.data, id, index()) }} />}
          </For>
          <col style={{ width: `${END_WIDTH}px` }} />
        </colgroup>
        <thead>
          <tr>
            <For each={props.data.columnIds()}>
              {(id) => (
                <Show when={props.data.header(id)}>
                  {(header) => <HeaderCell data={props.data} header={header()} />}
                </Show>
              )}
            </For>
            <th class="kos-th-end">
              <ColumnsMenu data={props.data} />
            </th>
          </tr>
        </thead>
        <tbody>{props.children}</tbody>
      </table>
    </div>
  )
}

// A row's cells: `cell` draws the one for each column that shows, in order, then the cell under
// the columns menu ends the row. A cell stays as long as its column shows.
export function RowCells(props: {
  readonly columns: () => ReadonlyArray<string>
  readonly cell: (columnId: string) => JSX.Element
}): JSX.Element {
  return (
    <>
      <For each={props.columns()}>{(id) => props.cell(id)}</For>
      <td class="kos-td-end" />
    </>
  )
}

const ariaSort = { asc: "ascending", desc: "descending" } as const

// A column's header: its icon and name, and an arrow while it sorts the rows. Pressing it opens
// the column's menu, unless the column can neither be sorted nor hidden.
function HeaderCell<Data extends RowData>(props: {
  readonly data: DataTable<Data>
  readonly header: Header<Features, Data, unknown>
}): JSX.Element {
  const column = () => props.header.column
  const spec = () => props.data.spec(column().id)
  const label = () => spec()?.label ?? column().id
  const sorted = () => column().getIsSorted()
  const content = () => (
    <>
      <Show when={spec()}>{(shown) => shown().icon({ size: 14, "aria-hidden": "true" })}</Show>
      <span class="kos-truncate">{label()}</span>
      {/* Keyed, so the arrow turns when the sort goes from one direction to the other. */}
      <Show when={sorted()} keyed>
        {(direction) =>
          direction === "asc"
            ? <ArrowUp size={14} aria-label="sorted ascending" class="kos-th-sort" />
            : <ArrowDown size={14} aria-label="sorted descending" class="kos-th-sort" />}
      </Show>
    </>
  )
  return (
    <th scope="col" aria-sort={sorted() === false ? undefined : ariaSort[sorted() as "asc" | "desc"]}>
      <Show
        when={column().getCanSort() || column().getCanHide()}
        fallback={<span class="kos-th">{content()}</span>}
      >
        <DropdownMenu gutter={4} placement="bottom-start">
          <DropdownMenu.Trigger class="kos-th kos-th-button" aria-label={`${label()}, column menu`}>
            {content()}
          </DropdownMenu.Trigger>
          <DropdownMenu.Portal>
            <DropdownMenu.Content class="kos-menu">
              <Show when={column().getCanSort()}>
                <MenuItem icon={ArrowUp} label="Sort ascending" on={sorted() === "asc"} select={() => column().toggleSorting(false)} />
                <MenuItem icon={ArrowDown} label="Sort descending" on={sorted() === "desc"} select={() => column().toggleSorting(true)} />
                <Show when={sorted() !== false}>
                  <MenuItem icon={X} label="Remove sort" select={() => column().clearSorting()} />
                </Show>
              </Show>
              <Show when={column().getCanHide()}>
                <Show when={column().getCanSort()}>
                  <DropdownMenu.Separator class="kos-menu-rule" />
                </Show>
                <MenuItem icon={EyeOff} label="Hide" select={() => column().toggleVisibility(false)} />
              </Show>
            </DropdownMenu.Content>
          </DropdownMenu.Portal>
        </DropdownMenu>
      </Show>
      <Resizer data={props.data} header={props.header} label={label()} />
    </th>
  )
}

function MenuItem(props: {
  readonly icon: (props: LucideProps) => JSX.Element
  readonly label: string
  readonly on?: boolean
  readonly select: () => void
}): JSX.Element {
  return (
    <DropdownMenu.Item class="kos-option kos-menu-item" onSelect={() => props.select()}>
      {props.icon({ size: 16, "aria-hidden": "true" })}
      <span class="kos-truncate">{props.label}</span>
      <Show when={props.on}>
        <Check size={16} aria-label="current" class="kos-option-more" />
      </Show>
    </DropdownMenu.Item>
  )
}

// A column's right edge. TanStack resizes on a drag; the arrow keys are this file's, since
// TanStack gives a pointer only.
function Resizer<Data extends RowData>(props: {
  readonly data: DataTable<Data>
  readonly header: Header<Features, Data, unknown>
  readonly label: string
}): JSX.Element {
  const column = () => props.header.column
  const resizeBy = (delta: number) =>
    props.data.table.setColumnSizing((sizes) => ({
      ...sizes,
      [column().id]: Math.max(MIN_WIDTH, column().getSize() + delta)
    }))
  return (
    <div
      role="separator"
      aria-orientation="vertical"
      aria-label={`Width of ${props.label}`}
      aria-valuenow={column().getSize()}
      aria-valuemin={MIN_WIDTH}
      tabIndex={0}
      class="kos-resizer"
      classList={{ "kos-resizing": column().getIsResizing() }}
      onMouseDown={(event) => props.header.getResizeHandler()(event)}
      onTouchStart={(event) => props.header.getResizeHandler()(event)}
      onDblClick={() => column().resetSize()}
      onKeyDown={(event) => {
        if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return
        event.preventDefault()
        resizeBy(event.key === "ArrowLeft" ? -KEY_STEP : KEY_STEP)
      }}
    />
  )
}

// Every column, each with a check while it shows. One that can't be hidden is listed too, checked
// and unavailable, so the menu is the same on every table, whatever columns it has.
function ColumnsMenu<Data extends RowData>(props: { readonly data: DataTable<Data> }): JSX.Element {
  const columns = (): ReadonlyArray<Column<Features, Data, unknown>> => props.data.table.getAllLeafColumns()
  const hidden = () => columns().filter((column) => !column.getIsVisible()).length
  return (
    <DropdownMenu gutter={4} placement="bottom-end">
      <DropdownMenu.Trigger
        class="kos-th-columns"
        classList={{ "kos-th-columns-hiding": hidden() > 0 }}
        aria-label={hidden() > 0 ? `Columns, ${hidden()} hidden` : "Columns"}
        title="Columns"
      >
        <SlidersHorizontal size={15} aria-hidden="true" />
      </DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content class="kos-menu">
          <DropdownMenu.Group>
            <DropdownMenu.GroupLabel class="kos-group-label">Show columns</DropdownMenu.GroupLabel>
            <For each={columns()}>
              {(column) => (
                <DropdownMenu.CheckboxItem
                  class="kos-option kos-menu-item"
                  checked={column.getIsVisible()}
                  disabled={!column.getCanHide()}
                  onChange={(shown) => column.toggleVisibility(shown)}
                  closeOnSelect={false}
                >
                  <Show when={props.data.spec(column.id)}>
                    {(spec) => spec().icon({ size: 16, "aria-hidden": "true" })}
                  </Show>
                  <span class="kos-truncate">{props.data.spec(column.id)?.label ?? column.id}</span>
                  <DropdownMenu.ItemIndicator class="kos-option-more">
                    <Check size={16} aria-hidden="true" />
                  </DropdownMenu.ItemIndicator>
                </DropdownMenu.CheckboxItem>
              )}
            </For>
          </DropdownMenu.Group>
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu>
  )
}

// A name cell, as in Craft's tables, is the name's field, and so is a value shown by its name: a
// press on the control around the field (its padding) edits the name too; a press on the field,
// the tile that opens the page or a button does what it does anyway. The press doesn't take focus
// first, so a field already being edited keeps it: it isn't saved, and an empty new row isn't
// removed.
export const focusFromCell = (event: MouseEvent, input: HTMLInputElement | undefined) => {
  if (event.target instanceof Element && event.target.closest("input, a, button") !== null) return
  event.preventDefault()
  input?.focus()
}
