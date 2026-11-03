// What screen commands do to the tab's state (src/screen/tables.ts), through the screen service.
// Each change is conditional on what it changes still being there, so a late or repeated command
// changes nothing and writes nothing.
import { Effect } from "effect"
import { keys } from "./keys.ts"
import { Screen } from "./Screen.ts"
import type { TabState } from "./tables.ts"

// The editor a command came from: its key, and the text it held, which a refusal keeps.
export interface Editor {
  readonly key: string
  readonly text: string
}

const update = (change: (tab: TabState) => TabState) => Screen.use((screen) => screen.update(change))

const without = <V>(record: Readonly<Record<string, V>>, key: string): Readonly<Record<string, V>> => {
  if (!(key in record)) return record
  const { [key]: _, ...rest } = record
  return rest
}

// Focus leaves `key`: the element it named isn't to be focused any more.
const released = (tab: TabState, key: string): TabState => tab.focus === key ? { ...tab, focus: null } : tab

export const focus = (key: string | null) => update((tab) => ({ ...tab, focus: key }))

export const releaseFocus = (key: string) => update((tab) => released(tab, key))

// Opens a picker and gives it focus; `returnTo` is where focus goes when it closes with focus in
// it.
export const openPicker = (key: string, returnTo: string | null) =>
  update((tab) => ({ ...tab, pickers: { ...tab.pickers, [key]: { returnTo } }, focus: key }))

// Closes a picker that is open, with its refusal. `refocus` when focus was in it (Escape, or a
// choice that worked): focus goes where it was opened from. Otherwise the person left it, and
// focus stays where they went.
export const closePicker = (key: string, refocus: boolean) =>
  update((tab) => {
    const open = tab.pickers[key]
    if (open === undefined) return tab
    const closed = { ...tab, pickers: without(tab.pickers, key), refusals: without(tab.refusals, key) }
    return refocus ? { ...closed, focus: open.returnTo } : released(closed, key)
  })

// Closes the picker `from` and opens `to` in its place, with focus, as the value picker moves to
// the line under the value just added. Escape in it gives focus to `returnTo`.
export const movePicker = (from: string, to: string, returnTo: string | null) =>
  update((tab) => ({
    ...tab,
    pickers: { ...without(tab.pickers, from), [to]: { returnTo } },
    refusals: without(tab.refusals, from),
    focus: to
  }))

export const refuse = (key: string, text: string, message: string) =>
  update((tab) => ({ ...tab, refusals: { ...tab.refusals, [key]: { text, message } } }))

export const forgetRefusal = (key: string) => update((tab) => ({ ...tab, refusals: without(tab.refusals, key) }))

export const currentRefusal = (key: string) => Screen.use((screen) => Effect.map(screen.tab, (tab) => tab.refusals[key]))

export const alert = (message: string | null) => update((tab) => ({ ...tab, alert: message }))

// Runs an operation for `editor`. A refusal is kept with the editor's text, and the editor stays;
// otherwise its refusal goes and `done` runs. Only refusals are caught: anything else is a bug,
// for the command bus.
export const settle = <A, E extends { readonly message: string }, R, R2>(
  editor: Editor,
  operation: Effect.Effect<A, E, R>,
  done: (result: A) => Effect.Effect<void, never, R2>
) =>
  operation.pipe(Effect.matchEffect({
    onFailure: (refusal) => refuse(editor.key, editor.text, refusal.message),
    onSuccess: (result) => Effect.andThen(forgetRefusal(editor.key), done(result))
  }))

// Ends whatever the tab holds under `key`, once its element has left the page: an open picker, a
// refusal, an unsaved row, focus.
export const endAll = (key: string) =>
  update((tab) => ({
    ...released(tab, key),
    pickers: without(tab.pickers, key),
    refusals: without(tab.refusals, key),
    newTypes: tab.newTypes.some((row) => keys.newType(row.id) === key)
      ? tab.newTypes.filter((row) => keys.newType(row.id) !== key)
      : tab.newTypes,
    newObjects: tab.newObjects.some((typeId) => keys.newObject(typeId) === key)
      ? tab.newObjects.filter((typeId) => keys.newObject(typeId) !== key)
      : tab.newObjects
  }))