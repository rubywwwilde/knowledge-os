// What a field or picker says of itself to the browser, which asks before the page is left while one says it
// (`data-typed`; src/lake/runtime.ts, `openLake`): it holds text that was typed and that nothing took yet, or that was refused.
// A reload shows a refused text again, but the browser doesn't say whether the page is reloaded or closed.
// `held` is what it showed before anything was typed. Spaces around either don't count, as where the text is taken. A field for
// searching or filtering says nothing: nothing takes its text.
export const typedMark = (text: string, held = ""): "" | undefined => text.trim() === held.trim() ? undefined : ""
