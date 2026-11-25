// How often the page reads the Lake again while changes arrive from other devices. Apart from the
// page, so its rules can be tried in Node (pace.test.ts); runtime.ts wires them to the page.
//
// Every live query runs again after every change to the Lake (packages/lake, LakeStore.ts), and a
// page that lists every file reads them all each time. A folder watch that records thousands of
// files sends changes many times a second, and reading everything again after each one froze the
// page for as long as they kept coming (docs/architecture.md, "The speed of a long table").
//
// So after the page has read the Lake again for changes that came by sync, it rests: for `REST`
// times as long as that reading and drawing took, the live queries keep their results
// (`LakeStore.keepResults`) while more changes arrive, and at the end of the rest they all run
// once (`LakeStore.refresh`). Reading the Lake again then takes at most one part in `REST + 1`
// of the page's time, and synced changes show late by at most the rest. Each change that comes
// during a rest still costs a little, as LiveStore takes it in and calls every subscriber with the
// result it kept, and that grows with how fast they come. A change that comes when the page
// isn't resting shows at once, as before. "Synced" here is anything that doesn't come from this
// tab's own render: another device's change, and another tab's.
//
// This rests on LiveStore behaviour it doesn't document (docs/architecture.md, "Reading"), which
// LakeStore.test.ts and pace.test.ts pin.
//
// A rest is never longer than `LONGEST_REST`: one read that took long for a reason of its own,
// such as the first drawing of the app or a machine that slept in the middle of it, doesn't
// leave the page showing an old Lake for minutes. Once a read takes more than a `REST`th of it,
// the page is busy for a larger part of the time than that.
//
// What this tab itself changes never waits: a command's commit comes from inside a render
// (src/screen/bus.ts), and the live queries run for it at once, also in the middle of a rest.
// They then read everything that has arrived, so the page never shows the tab's own change on
// top of an older Lake.
export interface PaceParts {
  // Milliseconds on a clock that only goes forward.
  readonly now: () => number
  // Calls `go` once, `ms` milliseconds from now.
  readonly later: (go: () => void, ms: number) => void
  // Draws what `draw` changes as one render, and whether one is under way (updates.ts).
  readonly render: (draw: () => void) => void
  readonly rendering: () => boolean
  // `LakeStore.refresh`.
  readonly refresh: () => void
}

// The rest after reading the Lake again, in times that reading took: reading takes a fifth of the
// page's time at most, while a reading is shorter than `LONGEST_REST / REST`.
export const REST = 4

// The longest rest, in milliseconds.
export const LONGEST_REST = 5000

export const makePace = (parts: PaceParts) => {
  // Whether the live queries asked now keep their results: only while a synced change that came
  // during a rest is passed on.
  let keeping = false
  // When the rest ends, and whether the read at its end is already due.
  let restUntil = 0
  let due = false

  // Reads the Lake again and draws it, then rests in proportion.
  const read = (draw: () => void): void => {
    const start = parts.now()
    parts.render(draw)
    const end = parts.now()
    restUntil = end + Math.min(REST * (end - start), LONGEST_REST)
  }

  // Runs what LiveStore tells its subscribers after a change (LiveStore's `batchUpdates`).
  const update = (run: () => void): void => {
    // This tab's own change, or the read at the end of a rest.
    if (parts.rendering()) return parts.render(run)
    const rest = restUntil - parts.now()
    if (!due && rest <= 0) return read(run)
    // LiveStore still tells every subscriber: the live queries answer with the results they have,
    // and what isn't the Lake's, such as the tab's document, is drawn as it is now.
    parts.render(() => {
      keeping = true
      try {
        run()
      } finally {
        keeping = false
      }
    })
    if (due) return
    due = true
    parts.later(() => {
      due = false
      read(parts.refresh)
    }, Math.max(rest, 0))
  }

  return { update, keeping: (): boolean => keeping }
}
