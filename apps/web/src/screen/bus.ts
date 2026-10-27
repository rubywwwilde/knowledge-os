// The command bus's rules (CommandBus.ts wires them to the page): when a command runs, what
// happens when it fails, and where focus goes after it. Apart from the page, so they can be tried
// in Node (bus.test.ts).
import { type Cause, Exit } from "effect"
import type { Command } from "../commands/index.ts"
import { ReleaseFocus } from "../commands/screen/index.ts"

export interface BusParts {
  // Runs the command's handler on the tab's state and the Lake (`inScreen`, Screen.ts).
  readonly run: (command: Command) => Exit.Exit<void, unknown>
  // Shows `message` in the shell's alert, on its own: the failed command's changes are gone.
  readonly alert: (message: string) => void
  // Draws what `draw` changes as one render, and whether one is under way (src/lake/updates.ts).
  readonly render: (draw: () => void) => void
  readonly rendering: () => boolean
  readonly afterRender: (go: () => void) => void
  // Where the tab's state wants focus, and whether an element on the page has that key.
  readonly focusTarget: () => string | null
  readonly isRegistered: (key: string) => boolean
  readonly log: (message: string, cause: Cause.Cause<unknown>) => void
}

export const SOMETHING_WENT_WRONG = "Something went wrong. The details are in the browser's console."

// `dispatch`: runs a command, and says whether it ran to its end, a refusal included; false when
// it was dropped, put off, or failed with a bug, so an editor keeps what was typed.
//
// - A command dispatched while another runs comes from that command's own render (a blur, a
//   focusout) and is dropped: commands don't nest.
// - A command dispatched while a render from elsewhere is drawn waits until it is drawn.
// - A command that fails with a bug is logged, its changes are thrown away (`run` writes nothing
//   then), and the alert says something went wrong.
// - After a command, a focus meant for an element the page doesn't have is dropped, so it can't
//   take focus by surprise later.
export const makeBus = (parts: BusParts) => {
  let running = false
  const dispatch = (command: Command): boolean => {
    if (running) return false
    if (parts.rendering()) {
      parts.afterRender(() => void dispatch(command))
      return false
    }
    running = true
    let exit: Exit.Exit<void, unknown> | undefined
    try {
      parts.render(() => {
        exit = parts.run(command)
      })
    } finally {
      running = false
    }
    if (exit === undefined || Exit.isFailure(exit)) {
      if (exit !== undefined) parts.log(`The command ${command._tag} failed`, exit.cause)
      parts.alert(SOMETHING_WENT_WRONG)
      return false
    }
    const target = parts.focusTarget()
    if (target !== null && !parts.isRegistered(target)) dispatch(new ReleaseFocus({ key: target }))
    return true
  }
  return dispatch
}