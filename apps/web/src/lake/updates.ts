// Every render of the page that comes from the Lake goes through `render`: what a screen command
// changes (src/screen/CommandBus.ts), and what LiveStore tells its subscribers after any commit,
// this tab's or one that came from another tab or by sync (runtime.ts passes LiveStore's
// `batchUpdates` on to `render`, through pace.ts, which decides whether the live queries run
// again for it or keep their results for now). Solid draws each render once, in one batch.
//
// While a render runs, the page can move or remove the element that has focus, and Chrome then
// blurs it. Such a blur isn't the person leaving, so editors ignore blurs while `rendering()`
// (src/screen/focus.ts), and once the outermost render ends, the element that had focus gets it
// back if it is still in the page and focus went nowhere else.
import { batch } from "solid-js"

let depth = 0
let hadFocus: Element | null = null
const afterwards: Array<() => void> = []
const onRendered: Array<() => void> = []

export const rendering = (): boolean => depth > 0

// Runs `go` once the render under way has ended, or now when none is.
export const afterRender = (go: () => void): void => {
  if (depth === 0) go()
  else afterwards.push(go)
}

// Calls `callback` after every outermost render, once focus is back (src/screen/CommandBus.ts uses
// it to move focus where the tab's state says).
export const whenRendered = (callback: () => void): void => {
  onRendered.push(callback)
}

export const render = (run: () => void): void => {
  if (depth === 0) hadFocus = document.activeElement
  depth++
  try {
    batch(run)
  } finally {
    depth--
    if (depth === 0) {
      const element = hadFocus
      hadFocus = null
      const lost = document.activeElement === null || document.activeElement === document.body
      if (lost && element instanceof HTMLElement && element.isConnected) element.focus()
      for (const callback of onRendered) callback()
      for (const go of afterwards.splice(0)) go()
    }
  }
}