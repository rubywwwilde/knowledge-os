// What the app remembers in this browser outside the Lake: the theme button's position
// (src/theme.ts). index.html reads it before anything boots, so the first paint has the right
// colours; the screen's other state lives in client documents (src/screen/tables.ts). It is a
// preference, not data: a lost one costs a click to set again, so every read and write may fail
// quietly.

// localStorage, if the browser allows it; Safari in a private window can throw.
export const browserStorage = (): Storage | undefined => {
  try {
    return window.localStorage
  } catch {
    return undefined
  }
}
