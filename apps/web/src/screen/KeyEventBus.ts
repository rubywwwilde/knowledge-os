// The key event bus (docs/architecture.md, "Keys"), as teloi's: an editor hands its key presses
// here with its keymap, the keys it answers and the screen command each one dispatches. A key
// that is in the keymap is the app's: its default action is prevented. A key mapped to nothing
// is one the editor handles itself, as Up and Down move a picker's marked choice.
//
// Keys pressed while an input method composes text (Japanese, Chinese, accents) belong to the
// input method, and so do keys with Command, Control or Option.
import type { Command } from "../commands/index.ts"
import { dispatch } from "./CommandBus.ts"

export type Key = "Enter" | "Escape" | "ArrowUp" | "ArrowDown"

export type KeyMap = Partial<Record<Key, () => Command | undefined>>

const isKey = (key: string): key is Key => key === "Enter" || key === "Escape" || key === "ArrowUp" || key === "ArrowDown"

// Whether the key was the app's. `run` dispatches the command; an editor that must know how it
// ended passes its own (src/inlineText.tsx).
export const onKey = (event: KeyboardEvent, keymap: KeyMap, run: (command: Command) => void = dispatch): boolean => {
  // Safari ends a composition with an Enter whose `isComposing` is already false; its key code
  // is still 229.
  if (event.isComposing || event.keyCode === 229) return false
  if (event.altKey || event.ctrlKey || event.metaKey) return false
  if (!isKey(event.key)) return false
  const action = keymap[event.key]
  if (action === undefined) return false
  event.preventDefault()
  const command = action()
  if (command !== undefined) run(command)
  return true
}
