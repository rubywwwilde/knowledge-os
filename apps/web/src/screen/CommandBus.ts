// The command bus (docs/architecture.md, "Screen commands"), as teloi's: `dispatch` runs a screen
// command's handler (src/commands/) at once, on the tab's state (`inScreen`, src/screen/Screen.ts)
// and the Lake. Handlers are synchronous, as the browser's operations are (src/lake/runtime.ts),
// so a key press is handled before the next one, and its whole change is drawn in one render. A
// refusal is the handler's to show. The bus's rules (nesting, renders from elsewhere, bugs, focus)
// are in bus.ts; after every render, focus goes where the tab's state says (src/screen/focus.ts).
import { Cause, Exit } from "effect"
import { untrack } from "solid-js"
import { handle } from "../commands/index.ts"
import { runNow } from "../lake/runtime.ts"
import { afterRender, render, rendering, whenRendered } from "../lake/updates.ts"
import { makeBus } from "./bus.ts"
import { alert } from "./editors.ts"
import { isRegistered, restoreFocus } from "./focus.ts"
import { inScreen } from "./Screen.ts"
import { focusKey } from "./tab.ts"

whenRendered(restoreFocus)

const log = (message: string, cause: Cause.Cause<unknown>) => console.error(message, Cause.pretty(cause))

export const dispatch = makeBus({
  run: (command) => runNow(inScreen(handle(command))),
  alert: (message) =>
    render(() => {
      const shown = runNow(inScreen(alert(message)))
      if (Exit.isFailure(shown)) log("The alert couldn't be shown", shown.cause)
    }),
  render,
  rendering,
  afterRender,
  focusTarget: () => untrack(focusKey),
  isRegistered,
  log
})
