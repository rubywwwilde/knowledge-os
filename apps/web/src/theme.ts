// The theme. The theme button has three positions in a cycle: "like the system",
// "light", "dark". The effective theme follows from the position and the system setting and is
// written as `data-theme` on <html>, where styles/app.css reads it. The position lives in
// localStorage under `knowledge-os-theme`; "like the system" is the absence of an entry, so a new
// user follows the system. The inline script in index.html repeats this rule before the app
// loads, so a page set to "dark" doesn't flash light. Change the two together.
import { type Accessor, createContext, createEffect, createSignal, onCleanup, untrack, useContext } from "solid-js"

export type ThemeChoice = "system" | "light" | "dark"
export type Theme = "light" | "dark"

export const THEME_KEY = "knowledge-os-theme"
const DARK_QUERY = "(prefers-color-scheme: dark)"

// How long <html> carries the cross-fade attribute after a press, in ms: the length of the
// cross-fade in styles/app.css. Change the two together.
const CROSSFADE_MS = 250

const choiceOf = (stored: string | null | undefined): ThemeChoice =>
  stored === "light" || stored === "dark" ? stored : "system"

const themeOf = (choice: ThemeChoice, systemDark: boolean): Theme =>
  choice === "system" ? (systemDark ? "dark" : "light") : choice

const NEXT: Record<ThemeChoice, ThemeChoice> = { system: "light", light: "dark", dark: "system" }

export interface ThemeControl {
  readonly choice: Accessor<ThemeChoice>
  // The theme the system gives; the button's label names it in the "system" position.
  readonly systemTheme: Accessor<Theme>
  readonly cycle: () => void
}

// localStorage, if the browser allows it; Safari in a private window can throw.
const browserStorage = (): Storage | undefined => {
  try {
    return window.localStorage
  } catch {
    return undefined
  }
}

const createMediaQuery = (query: string): Accessor<boolean> => {
  const list = window.matchMedia(query)
  const [matches, setMatches] = createSignal(list.matches)
  const onChange = (event: MediaQueryListEvent) => setMatches(event.matches)
  list.addEventListener("change", onChange)
  onCleanup(() => list.removeEventListener("change", onChange))
  return matches
}

// Call once, in the root layout.
export const createTheme = (storage = browserStorage(), root: HTMLElement = document.documentElement): ThemeControl => {
  const [choice, setChoice] = createSignal(choiceOf(storage?.getItem(THEME_KEY)))
  const systemDark = createMediaQuery(DARK_QUERY)
  const systemTheme = () => themeOf("system", systemDark())
  const theme = () => themeOf(choice(), systemDark())

  root.dataset["theme"] = untrack(theme)
  createEffect(() => {
    root.dataset["theme"] = theme()
  })

  let crossfade: ReturnType<typeof setTimeout> | undefined
  onCleanup(() => clearTimeout(crossfade))
  const cycle = () => {
    const next = NEXT[choice()]
    // A press cross-fades; a change that follows the system happens at once, like the system's.
    root.dataset["themeCrossfade"] = ""
    clearTimeout(crossfade)
    crossfade = setTimeout(() => delete root.dataset["themeCrossfade"], CROSSFADE_MS)
    setChoice(next)
    try {
      if (next === "system") storage?.removeItem(THEME_KEY)
      else storage?.setItem(THEME_KEY, next)
    } catch {
      // Storage is full or forbidden: the position holds until the page reloads.
    }
  }

  return { choice, systemTheme, cycle }
}

const ThemeContext = createContext<ThemeControl>()

export const ThemeProvider = ThemeContext.Provider

export const useTheme = (): ThemeControl => {
  const control = useContext(ThemeContext)
  if (control === undefined) throw new Error("ThemeProvider is missing above this component")
  return control
}
