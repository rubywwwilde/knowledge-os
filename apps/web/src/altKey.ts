// While Alt (⌥ on a Mac) is held, the page's root element carries `data-alt`, so a control
// whose click does something else with Alt shows it before the click: a value's `+` adds above
// instead of below (src/fields.tsx). The key is read from every key and pointer event, so it is
// right however the key was pressed, and a window that loses focus forgets it.
const root = () => document.documentElement

const set = (held: boolean) => {
  if (root().hasAttribute("data-alt") === held) return
  if (held) root().setAttribute("data-alt", "")
  else root().removeAttribute("data-alt")
}

export const watchAltKey = (): void => {
  const follow = (event: KeyboardEvent | PointerEvent) => set(event.altKey)
  window.addEventListener("keydown", follow)
  window.addEventListener("keyup", follow)
  window.addEventListener("pointermove", follow, { passive: true })
  window.addEventListener("blur", () => set(false))
}

// How the key is named to the person: ⌥ on Apple's systems, Alt elsewhere.
export const altKeyName = /Mac|iPhone|iPad/.test(navigator.userAgent) ? "⌥" : "Alt"
