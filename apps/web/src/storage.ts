// What the app remembers in this browser: the theme button's position (src/theme.ts) and the
// types expanded or collapsed in the Library (src/typeExpansion.ts). These are preferences, not
// data: a lost one costs a click to set again, so every read and write may fail quietly.

// localStorage, if the browser allows it; Safari in a private window can throw.
export const browserStorage = (): Storage | undefined => {
  try {
    return window.localStorage
  } catch {
    return undefined
  }
}
