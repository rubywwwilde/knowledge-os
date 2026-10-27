// An element of the page that has a key in the screen's state (src/screen/keys.ts): an editor, or
// an element focus goes back to. `screenElement(key)` in a component, with `ref` on the element:
//
// - The element registers under its key, and focuses itself whenever the tab's state says focus
//   is its, as when it mounts after a reload with its picker open.
// - When the person moves focus away from it while the app wants it focused, the app stops
//   wanting that (screen:releaseFocus), so the element doesn't take focus again later.
// - `ignoring()` says a blur isn't the person's: the element is being removed, or a render is
//   moving it (src/lake/updates.ts). Editors don't save or close then.
// - Once it has left the page, and no element took its key again, what the tab holds under the
//   key ends (screen:unmounted). `onUnmount` can give a last command first, such as saving what
//   an inline field holds, which its blur would have saved.
import { createEffect, onCleanup, untrack } from "solid-js"
import type { Command } from "../commands/index.ts"
import { ReleaseFocus, Unmounted } from "../commands/screen/index.ts"
import { rendering } from "../lake/updates.ts"
import { dispatch } from "./CommandBus.ts"
import { isRegistered, register, unregister } from "./focus.ts"
import { focusKey, holds } from "./tab.ts"

export interface ScreenElement {
  readonly ref: (element: HTMLElement) => void
  readonly ignoring: () => boolean
}

export const screenElement = (key: string, options?: { readonly onUnmount?: () => Command | undefined }): ScreenElement => {
  const owner = {}
  let element: HTMLElement | undefined
  let disposed = false
  createEffect(() => {
    if (focusKey() === key && element !== undefined && document.activeElement !== element) element.focus()
  })
  onCleanup(() => {
    disposed = true
    unregister(key, owner)
    const last = options?.onUnmount?.()
    // After the render that removed it, which a microtask never runs inside of.
    queueMicrotask(() => {
      if (last !== undefined) dispatch(last)
      if (!isRegistered(key) && holds(key)) dispatch(new Unmounted({ key }))
    })
  })
  const ignoring = () => disposed || rendering()
  return {
    ref: (el) => {
      element = el
      register(key, el, owner)
      el.addEventListener("focusout", (event) => {
        if (ignoring() || untrack(focusKey) !== key) return
        // The window lost focus, not the element: it gets it back with the window.
        if (event.relatedTarget === null && !document.hasFocus()) return
        dispatch(new ReleaseFocus({ key }))
      })
    },
    ignoring
  }
}
