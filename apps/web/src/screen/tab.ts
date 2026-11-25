// The screen's state as components read it: the tab's document and the Library's expanded types
// (src/screen/tables.ts), mirrored into Solid stores. A document changes as a whole, and the
// store takes it with `reconcile`, so a component runs again only when the part it reads changed:
// one picker opening doesn't redraw the others. Components only read here; they change the
// state by dispatching screen commands.
//
// `reconcile` edits the store's objects in place, and puts an object it hasn't seen into the store
// as it is, to be edited in place later. So the store is given only copies of its own: a value
// it shared with `emptyTab` or with a result of LiveStore's would change behind LiveStore's back.
import { createComputed, createMemo, createRoot, onCleanup, untrack } from "solid-js"
import { createStore, reconcile } from "solid-js/store"
import { lake, lakeReady } from "../lake/runtime.ts"
import { keys } from "./keys.ts"
import { expandedQuery, tabQuery } from "./Screen.ts"
import { emptyTab, type TabState } from "./tables.ts"

const [tab, setTab] = createStore<TabState>(structuredClone(emptyTab))
const [expanded, setExpanded] = createStore<Record<string, boolean>>({})

createRoot(() => {
  const ready = createMemo(lakeReady)
  createComputed(() => {
    if (!ready()) return
    const store = lake()
    const stopTab = store.subscribe(tabQuery(store.sessionId), (value) => setTab(reconcile(structuredClone(value), { key: "id" })))
    const stopExpanded = store.subscribe(
      expandedQuery,
      (rows) => setExpanded(reconcile(Object.fromEntries(rows.map((row) => [row.id, row.value.expanded]))))
    )
    onCleanup(() => {
      stopTab()
      stopExpanded()
    })
  })
})

export const pickerOpen = (key: string): boolean => tab.pickers[key] !== undefined

export const refusalOf = (key: string): { readonly text: string; readonly message: string } | undefined => tab.refusals[key]

export const newTypeRows = (): TabState["newTypes"] => tab.newTypes

export const newObjectOpen = (typeId: string): boolean => tab.newObjects.includes(typeId)

export const focusKey = (): string | null => tab.focus

export const alertMessage = (): string | null => tab.alert

// The person's choice for a type in the Library, or undefined when they made none.
export const expandedChoice = (typeId: string): boolean | undefined => expanded[typeId]

// The keys of the elements the tab holds something for that ends when the element leaves the page:
// focus, an open picker, a refused text. A long table keeps their rows drawn (src/dataTable.tsx).
export const heldKeys = (): ReadonlyArray<string> => [
  ...(tab.focus === null ? [] : [tab.focus]),
  ...Object.keys(tab.pickers),
  ...Object.keys(tab.refusals)
]

// Whether the tab holds anything under `key` that ends when its element leaves the page.
export const holds = (key: string): boolean =>
  untrack(() =>
    tab.focus === key || tab.pickers[key] !== undefined || tab.refusals[key] !== undefined ||
    tab.newTypes.some((row) => keys.newType(row.id) === key) || tab.newObjects.some((typeId) => keys.newObject(typeId) === key)
  )