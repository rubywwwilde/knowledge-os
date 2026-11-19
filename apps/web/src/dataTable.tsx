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
//
// A table of objects can have tens of thousands of rows, as `#file`'s has once a big folder is
// watched, and each row reads the Lake for its cells. So such a table draws only the rows on
// the screen and some above and below it, as the page scrolls (MAR-178, `WindowedRows`). The
// rows not drawn are an empty row of their height above and below, so the scrollbar is as long
// as the whole table. Their heights are measured once they have been drawn, since a row is as
// tall as its field with the most values; until then a row counts as one line. The row that has
// focus stays drawn, and in its place, when it is scrolled away, so a name being edited keeps its
// focus and draft and isn't saved; and when a new order moves it while it is on the screen, the
// page follows it. Every row the tab holds something for, such as a refused text or an open
// picker, stays drawn too: what the tab holds for an element ends when it leaves the page
// (src/screen/element.ts), and scrolling isn't leaving. A screen reader is told how many rows the
// table has and where each drawn row is in it. The cost: the browser's find in the page finds
// only drawn rows.
//
// A column sorts from values it reads once for every row (`ColumnSpec.sortValues`), never one
// read per row: a sort by a file's size on `#file`'s table is one query, not one per file.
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
import type { SortingState } from "@tanstack/solid-table"
import { createVirtualizer, defaultRangeExtractor, type Range } from "@tanstack/solid-virtual"
import { ArrowDown, ArrowUp, Check, EyeOff, type LucideProps, SlidersHorizontal, X } from "lucide-solid"
import { children, createEffect, createMemo, createRoot, createSignal, For, getOwner, type JSX, onCleanup, onMount, Show, untrack } from "solid-js"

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
  // What the rows are sorted by in this column: called once, it reads what it needs for every
  // row and gives the value of each, undefined when the row has none. The table calls it only
  // while the column sorts the rows, and again whenever what it read changes, so a column whose
  // values are in the Lake reads them with one query for all the rows, and only while it sorts.
  // A column without it can't be sorted.
  readonly sortValues?: (() => (row: Data) => string | number | undefined) | undefined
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
  // The sort is held here rather than in TanStack, so the values it sorts by can be read before
  // the table is made.
  const [sorting, setSorting] = createSignal<SortingState>([])
  // The sorted column's value for each row, read once for all of them while it sorts; the
  // column's own reads of the Lake stay subscribed meanwhile, and end with the sort.
  const sortValues = createMemo(() => {
    const id = sorting()[0]?.id
    const valueOf = id === undefined ? undefined : specs().get(id)?.sortValues?.()
    return id === undefined || valueOf === undefined ? undefined : { id, valueOf }
  })
  // TanStack keeps each row's value until the rows are new, so while a column sorts they are a
  // new list whenever its values change: the rows are sorted again by the new values.
  const data = createMemo(() => {
    const values = sortValues()
    const rows = options.rows()
    return values === undefined ? rows : [...rows]
  })
  const columns = createMemo(() =>
    options.columns().map((spec): ColumnDef<Features, Data> => ({
      id: spec.id,
      header: spec.label,
      size: spec.width,
      minSize: MIN_WIDTH,
      enableHiding: spec.hideable,
      ...(spec.sortValues === undefined
        ? { enableSorting: false }
        : {
          // Read without tracking: `data` above follows the values, and TanStack asks for one
          // row at a time.
          accessorFn: (row: Data) => {
            const values = untrack(sortValues)
            return values?.id === spec.id ? values.valueOf(row) : undefined
          },
          sortFn: compareValues,
          sortUndefined: "last" as const
        })
    }))
  )
  const table = createTable({
    features,
    get data() {
      return data()
    },
    get columns() {
      return columns()
    },
    getRowId: (row) => options.rowId(row),
    ...(options.subRows === undefined ? {} : { getSubRows: options.subRows }),
    columnResizeMode: "onChange",
    enableMultiSort: false,
    // The column menu always says which way to sort. Without this, TanStack would read the
    // values of a column that doesn't sort yet, to guess the way.
    sortDescFirst: false,
    state: {
      get sorting() {
        return sorting()
      }
    },
    onSortingChange: (updater) => setSorting((old) => typeof updater === "function" ? updater(old) : updater),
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

// How a table gives its rows: by ID, each drawn by `row` with `DataRow` and only while it is near
// the screen or `kept` names it (`ids`); or all of them, each drawn by `row` (`all`). Only the Library's Types
// table draws all its rows: it hides the rows of a collapsed type without removing them, so a
// draft in one is still there when the type is expanded again, and a row the window removed
// would save its draft instead (src/inlineText.tsx). It has as many rows as people made types.
export type TableRows<Key> =
  | {
    readonly ids: () => ReadonlyArray<string>
    readonly row: (id: string, place: RowPlace) => JSX.Element
    // The rows that stay drawn wherever they are: those the tab holds something for, which would
    // end if they left the page, such as a refused text or an open picker (src/screen/tab.ts).
    readonly kept?: () => ReadonlySet<string>
  }
  | { readonly all: () => ReadonlyArray<Key>; readonly row: (key: Key) => JSX.Element }

// The table: its columns at their widths, the header, the rows, then what the page puts `after`
// them, such as "+ New object" or the message of an empty table, which are always drawn. Each
// row draws its cells with `RowCells`; a cell that spans the row spans `span()` columns.
export function DataTableView<Data extends RowData, Key = string>(props: {
  readonly data: DataTable<Data>
  readonly caption: string
  readonly class?: string
  readonly ref?: (element: HTMLTableElement) => void
  readonly rows: TableRows<Key>
  readonly after?: JSX.Element
}): JSX.Element {
  const table = () => props.data.table
  const rows = props.rows
  let after: HTMLTableSectionElement | undefined
  // The rows after the table's own, which a screen reader counts too.
  const [afterRows, setAfterRows] = createSignal<ReadonlyArray<HTMLTableRowElement>>([])
  const ids = "ids" in rows ? rows.ids : undefined
  if (ids !== undefined) {
    onMount(() => {
      if (after === undefined) return
      const body = after
      const note = () => setAfterRows([...body.rows])
      note()
      const observer = new MutationObserver(note)
      observer.observe(body, { childList: true })
      onCleanup(() => observer.disconnect())
    })
    createEffect(() => {
      const first = ids().length + 2
      afterRows().forEach((row, index) => row.setAttribute("aria-rowindex", String(first + index)))
    })
  }
  return (
    <div class="kos-table-scroll">
      <table
        ref={props.ref}
        class={`kos-grid ${props.class ?? ""}`}
        style={{ width: `max(100%, ${table().getTotalSize() + END_WIDTH}px)` }}
        aria-rowcount={ids === undefined ? undefined : 1 + ids().length + afterRows().length}
      >
        <caption class="sr-only">{props.caption}</caption>
        <colgroup>
          <For each={props.data.columnIds()}>
            {(id, index) => <col style={{ width: colWidth(props.data, id, index()) }} />}
          </For>
          <col style={{ width: `${END_WIDTH}px` }} />
        </colgroup>
        <thead>
          <tr aria-rowindex={ids === undefined ? undefined : 1}>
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
        {"ids" in rows
          ? (
            <>
              <WindowedRows ids={rows.ids} row={rows.row} kept={rows.kept} span={props.data.span} />
              <tbody ref={after}>{props.after}</tbody>
            </>
          )
          : (
            <tbody>
              <For each={rows.all()}>{(key) => rows.row(key)}</For>
              {props.after}
            </tbody>
          )}
      </table>
    </div>
  )
}

// Where a drawn row is in the table: its index among the rows, and the ref that measures it.
export interface RowPlace {
  readonly index: () => number
  readonly ref: (row: HTMLTableRowElement) => void
}

// A row of a table that gives its rows by ID. A screen reader hears its place in the whole
// table, the header being row 1.
export function DataRow(props: { readonly place: RowPlace; readonly class?: string; readonly children: JSX.Element }) {
  return (
    <tr ref={props.place.ref} class={props.class} data-index={props.place.index()} aria-rowindex={props.place.index() + 2}>
      {props.children}
    </tr>
  )
}

// A row of one line: `.kos-grid td`'s height in styles/shell.css, and the space between rows,
// its `border-spacing`.
const ROW_HEIGHT = 36
const ROW_GAP = 2
// Rows drawn above and below the screen, so a short scroll shows rows already drawn.
const OVERSCAN = 12

// The rows near the screen, in order, each after an empty row as tall as the rows before it that
// aren't drawn, and an empty row for those after the last. The page scrolls, not the table
// (`.kos-scroll`, src/Layout.tsx), so the window is the part of the page on the screen, less
// what is above the rows: the page's header and the table's.
//
// The rows are placed here rather than by Solid's `For`, which moves a row's element among the
// others as rows come and go around it, and Chrome takes focus from an element that moves: the
// name being edited in a row kept far from the window would lose focus, and save, whenever rows
// came in on its other side. Here a row that stays is never moved; the rows that come are put
// before the next one that stays, and those that go are taken out. Only a new order, such as a
// sort, moves rows.
function WindowedRows(props: {
  readonly ids: () => ReadonlyArray<string>
  readonly row: (id: string, place: RowPlace) => JSX.Element
  readonly kept?: (() => ReadonlySet<string>) | undefined
  readonly span: () => number
}): JSX.Element {
  let body: HTMLTableSectionElement | undefined
  let rest: HTMLTableRowElement | undefined
  const scroller = () => body?.closest<HTMLElement>(".kos-scroll") ?? null
  // How far down the page the first row starts.
  const [margin, setMargin] = createSignal(0)
  // Each row's index among the rows, by its ID.
  const positions = createMemo(() => new Map(props.ids().map((id, index) => [id, index])))
  // The row with focus, kept drawn wherever it is (`rangeExtractor`, below).
  const [focused, setFocused] = createSignal<string | undefined>(undefined)
  const focusedIndex = createMemo(() => {
    const id = focused()
    return id === undefined ? undefined : positions().get(id)
  })
  // The indexes of the rows drawn wherever they are: the focused row and the `kept` ones.
  const keptIndexes = createMemo((): ReadonlyArray<number> => {
    const at = positions()
    const ids = new Set(props.kept?.() ?? [])
    const focusedId = focused()
    if (focusedId !== undefined) ids.add(focusedId)
    return [...ids].flatMap((id) => {
      const index = at.get(id)
      return index === undefined ? [] : [index]
    })
  }, [], { equals: (a, b) => a.length === b.length && a.every((index, i) => index === b[i]) })
  const virtualizer = createVirtualizer<HTMLElement, HTMLTableRowElement>({
    get count() {
      return props.ids().length
    },
    getScrollElement: scroller,
    estimateSize: () => ROW_HEIGHT,
    gap: ROW_GAP,
    overscan: OVERSCAN,
    get scrollMargin() {
      return margin()
    },
    // Heights are remembered by row, so a row sorted elsewhere keeps its own. A new function
    // for a new order, so the virtualizer lays the rows out again.
    get getItemKey() {
      const ids = props.ids()
      return (index: number) => ids[index] ?? index
    },
    get rangeExtractor() {
      const kept = keptIndexes()
      return (range: Range) => {
        const indexes = defaultRangeExtractor(range)
        const extra = kept.filter((index) => !indexes.includes(index))
        return extra.length === 0 ? indexes : [...indexes, ...extra].sort((a, b) => a - b)
      }
    }
  })
  // A focused row on the screen stays on the screen when a new order moves it, as when a name
  // saved with Enter sorts its row elsewhere (src/inlineText.tsx): the page follows the row. A
  // focused row kept far from the screen doesn't bring the page to it when rows come or go.
  let followed: { readonly id: string; readonly index: number } | undefined
  createEffect(() => {
    const id = focused()
    const index = focusedIndex()
    const before = followed
    followed = id === undefined || index === undefined ? undefined : { id, index }
    if (before === undefined || followed === undefined || before.id !== id || before.index === index) return
    const range = untrack(() => virtualizer.range)
    const shown = (at: number) => range !== null && at >= range.startIndex && at <= range.endIndex
    if (shown(before.index) && !shown(followed.index)) virtualizer.scrollToIndex(followed.index)
  })
  onMount(() => {
    const page = scroller()
    if (body === undefined || page === null) return
    const rows = body
    // The first row is a row's spacing below the top of the table's body.
    const measure = () =>
      setMargin(rows.getBoundingClientRect().top - page.getBoundingClientRect().top + page.scrollTop + ROW_GAP)
    measure()
    // Whatever above the rows changes height changes the page's height too.
    const observer = new ResizeObserver(measure)
    for (const child of page.children) observer.observe(child)
    observer.observe(page)
    // A row keeps focus as long as focus is in it, or in something outside the page, such as a
    // menu opened from one of its cells. Focus on something else in the page lets it go. Focus
    // that goes nowhere, as after a click on the page's background, keeps it: no event says so,
    // and the row drawn for nothing is one row.
    const onFocusIn = (event: FocusEvent) => {
      const target = event.target instanceof Element ? event.target : null
      if (target === null || !page.contains(target)) return
      const row = target.closest("tr")
      setFocused(row !== null && row.parentElement === rows ? drawnIds.get(row) : undefined)
    }
    document.addEventListener("focusin", onFocusIn)
    onCleanup(() => {
      observer.disconnect()
      document.removeEventListener("focusin", onFocusIn)
    })
  })
  // The ID of each drawn row's element, for the focus.
  const drawnIds = new WeakMap<Element, string>()
  // The rows to draw, in order. Each is found by its key, the row's ID: just after the rows
  // change, the virtualizer can still have the indexes of the rows before, which would name other
  // rows. A row that is gone is left out, and each takes its index now.
  const drawn = createMemo(() => {
    const at = positions()
    const items = virtualizer.getVirtualItems()
      .flatMap((item) => {
        const id = String(item.key)
        const index = at.get(id)
        return index === undefined ? [] : [{ id, index, start: item.start, end: item.end }]
      })
      .sort((a, b) => a.index - b.index)
    const ids: Array<string> = []
    const index = new Map<string, number>()
    const gap = new Map<string, number>()
    let end = margin() - ROW_GAP
    for (const item of items) {
      ids.push(item.id)
      index.set(item.id, item.index)
      // The rows between this one and the one drawn before it, and the spacing between them.
      gap.set(item.id, item.start - end - 2 * ROW_GAP)
      end = item.end
    }
    const last = items.at(-1)
    const restHeight = last === undefined || last.index === props.ids().length - 1
      ? 0
      : margin() + virtualizer.getTotalSize() - end - ROW_GAP
    return { ids, index, gap, rest: restHeight }
  })
  const ids = createMemo(() => drawn().ids, [], { equals: sameIds })
  // Each drawn row with the empty row before it, while it is drawn.
  interface Drawn {
    readonly gap: HTMLTableRowElement
    readonly row: HTMLTableRowElement
    readonly dispose: () => void
  }
  const placed = new Map<string, Drawn>()
  const owner = getOwner()
  const draw = (id: string): Drawn =>
    createRoot((dispose) => {
      let element: HTMLTableRowElement | undefined
      // A memo, so the row's attributes and its measuring run again only when its index changes,
      // not on every scroll frame, when `drawn` is new.
      const index = createMemo(() => drawn().index.get(id) ?? 0)
      const gap = oneRow(() => <Gap height={() => drawn().gap.get(id) ?? 0} span={props.span} />)
      const row = oneRow(() =>
        props.row(id, {
          index,
          ref: (each) => {
            element = each
            drawnIds.set(each, id)
          }
        })
      )
      // Measured once its index is in the page, and again when it moves.
      createEffect(() => {
        void index()
        if (element !== undefined) virtualizer.measureElement(element)
      })
      return { gap, row, dispose }
    }, owner)
  createEffect(() => {
    const next = ids()
    if (body === undefined || rest === undefined) return
    const staying = new Set(next)
    for (const [id, each] of placed) {
      if (staying.has(id)) continue
      each.dispose()
      each.gap.remove()
      each.row.remove()
      placed.delete(id)
    }
    // From the last row up, each row goes just before what follows it, unless it is there.
    let following: ChildNode = rest
    for (let i = next.length - 1; i >= 0; i--) {
      const id = next[i]!
      let each = placed.get(id)
      if (each === undefined) {
        each = untrack(() => draw(id))
        placed.set(id, each)
      }
      if (each.row.nextSibling !== following) body.insertBefore(each.row, following)
      if (each.gap.nextSibling !== each.row) body.insertBefore(each.gap, each.row)
      following = each.gap
    }
    // The elements of rows that are gone stop being watched.
    queueMicrotask(() => virtualizer.measureElement(null))
  })
  onCleanup(() => {
    for (const each of placed.values()) each.dispose()
    placed.clear()
  })
  return (
    <tbody ref={body}>
      <Gap ref={(element) => (rest = element)} height={() => drawn().rest} span={props.span} />
    </tbody>
  )
}

// The `<tr>` a row's JSX makes. Resolved through Solid's `children`, since what a component gives
// isn't always its element: in development, Vite's hot reload wraps every component, which then
// gives a function that makes the element.
const oneRow = (row: () => JSX.Element): HTMLTableRowElement => {
  const resolved = children(row)()
  if (!(resolved instanceof HTMLTableRowElement)) throw new Error("A row of a windowed table is one <tr>.")
  return resolved
}

// The place of rows that aren't drawn, hidden while there are none. A screen reader skips it: it
// hears the table's size from `aria-rowcount` instead.
function Gap(props: {
  readonly height: () => number
  readonly span: () => number
  readonly ref?: (element: HTMLTableRowElement) => void
}): JSX.Element {
  return (
    <tr ref={props.ref} class="kos-gap" aria-hidden="true" style={{ display: props.height() > 0 ? undefined : "none" }}>
      <td colSpan={props.span()} style={{ height: `${Math.max(props.height(), 0)}px`, padding: 0 }} />
    </tr>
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
