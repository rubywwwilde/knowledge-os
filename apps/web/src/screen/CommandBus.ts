// The command bus (docs/architecture.md, "Screen commands"), as teloi's: `dispatch` runs a screen
// command's handler (src/commands/) at once, on the tab's state (`inScreen`, src/screen/Screen.ts)
// and the Lake. Handlers are synchronous, as the browser's operations are (src/lake/runtime.ts),
// so a key press is handled before the next one, and its whole change is drawn in one render.
//
// - A command dispatched while another runs comes from that command's own render (a blur, a
//   focusout) and is dropped: commands don't nest.
// - A command dispatched while LiveStore draws a change from elsewhere waits until it is drawn.
// - A refusal is the handler's to show. Anything else that fails a command is a bug: it is logged
//   with its details, the tab's state stays as it was, and the shell shows an alert.
// - After each command, focus goes where the tab's state says (src/screen/focus.ts), and a focus
//   meant for an element the page doesn't have is dropped.
import { Cause, Exit } from "effect"
import { untrack } from "solid-js"
import { type Command, handle } from "../commands/index.ts"
import { ReleaseFocus } from "../commands/screen/index.ts"
import { runNow } from "../lake/runtime.ts"
import { afterRender, render, rendering, whenRendered } from "../lake/updates.ts"
import { alert } from "./editors.ts"
import { isRegistered, restoreFocus } from "./focus.ts"
import { inScreen } from "./Screen.ts"
import { focusKey } from "./tab.ts"

whenRendered(restoreFocus)

let running = false

const SOMETHING_WENT_WRONG = "Something went wrong. The details are in the browser's console."

// Runs `command`. True once it has run to its end, a refusal included; false when it was dropped,
// put off, or failed with a bug, so an editor keeps what was typed.
export const dispatch = (command: Command): boolean => {
  if (running) return false
  if (rendering()) {
    afterRender(() => void dispatch(command))
    return false
  }
  running = true
  // The runtime can also fail to start the Lake (UnknownError), which is a bug here too.
  let exit: Exit.Exit<void, unknown> | undefined
  try {
    render(() => {
      exit = runNow(inScreen(handle(command)))
    })
  } finally {
    running = false
  }
  if (exit !== undefined && Exit.isFailure(exit)) {
    console.error(`The command ${command._tag} failed`, Cause.pretty(exit.cause))
    render(() => {
      const shown = runNow(inScreen(alert(SOMETHING_WENT_WRONG)))
      if (Exit.isFailure(shown)) console.error("The alert couldn't be shown", Cause.pretty(shown.cause))
    })
    return false
  }
  const key = untrack(focusKey)
  if (key !== null && !isRegistered(key)) dispatch(new ReleaseFocus({ key }))
  return true
}
