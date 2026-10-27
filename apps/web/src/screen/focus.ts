// Focus follows the tab's state (docs/architecture.md, "Focus"), as in teloi: a command says
// which element should have focus by its key (src/screen/keys.ts), and the element with that key
// focuses itself. The elements register here under their keys (src/screen/element.ts). Nothing
// else calls `focus()`, except the render guard that gives focus back to an element a render
// moved (src/lake/updates.ts), and `focusFromCell` (src/dataTable.tsx), which makes a press in a
// name cell land in its field, as a press on the field itself would.
import { untrack } from "solid-js"
import { focusKey } from "./tab.ts"

const registered = new Map<string, { readonly element: HTMLElement; readonly owner: object }>()

export const register = (key: string, element: HTMLElement, owner: object): void => {
  registered.set(key, { element, owner })
}

// Only the element that registered last under `key` takes it away: an element that replaces
// another under the same key (a keyed row drawn anew) registers before the old one is cleaned up.
export const unregister = (key: string, owner: object): void => {
  if (registered.get(key)?.owner === owner) registered.delete(key)
}

export const isRegistered = (key: string): boolean => registered.has(key)

// Gives focus to the element the tab's state names, if it is in the page and lost focus, as an
// element moved by a render does. Run after every render (src/screen/CommandBus.ts).
export const restoreFocus = (): void => {
  const key = untrack(focusKey)
  if (key === null) return
  const element = registered.get(key)?.element
  if (element !== undefined && element.isConnected && document.activeElement !== element) element.focus()
}
