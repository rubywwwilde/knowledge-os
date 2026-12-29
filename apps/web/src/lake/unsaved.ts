// Whether a change made on this page waits too long to be saved in this browser.
//
// A page keeps what the person does in its own memory until the browser's leading tab has saved it, which takes some
// milliseconds, or as long as a pull of other people's changes lasts. When no word comes, LiveStore reports nothing: the
// change stays on the page, looks like every other, and is gone with it. So the page looks for itself, once in `EVERY`
// milliseconds, at which of its changes it hasn't been told are saved, and says so (Layout.tsx) when one of them has waited
// for `LONG`. It doesn't matter why: the leading tab is busy with a long pull, it is of another version of the app, or
// something failed that nobody thought of.
//
// The time is counted in turns of a page that runs, not on the clock: a Mac that slept, a page that a long task held up and a
// tab in the background, whose timers a browser slows down, don't add to it more than a turn each. `LONG` is six times the
// longest that a change waited behind a pull of 2,000 events on a very busy Mac (docs/architecture.md).
export const EVERY = 1_000
export const LONG = 10_000

// `look` takes the changes that are not saved, the oldest first, and returns how many there are when one of them has waited
// too long, otherwise 0. Call it once in `EVERY` milliseconds.
export const makeWatch = () => {
  let waited = new Map<unknown, number>()
  return {
    look: (unsaved: ReadonlySet<unknown>): number => {
      const before = waited
      waited = new Map()
      let long = false
      for (const change of unsaved) {
        const time = (before.get(change) ?? -EVERY) + EVERY
        waited.set(change, time)
        long ||= time >= LONG
      }
      return long ? unsaved.size : 0
    }
  }
}
