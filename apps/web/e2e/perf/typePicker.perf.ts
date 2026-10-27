// The speed checks of MAR-138, run with `pnpm -F @knowledge-os/web perf`. They aren't part of
// `pnpm test`, since timings on shared CI machines say little. docs/architecture.md has the
// protocol and the results.
//
// - Enter on 'Create “name”' opens the new property's type picker in the next frame: the issue's
//   bar.
// - A letter typed in a value picker shows, with the choices it filters, in the next frame.
//
// The Lake is seeded through MCP, so the lists the page reads have a realistic size: 40 types, 60
// properties, 300 objects, and Dune, whose page is measured, with 8 properties. The page is
// measured once the browser has the whole history (`openDune`). Each run is recorded as a Chrome
// timeline trace.
//
// A run passes when both hold:
//
// 1. What the key should show is in the first frame after it: an animation-frame callback
//    registered by the keydown finds it in the page, visible, and that frame is then painted.
// 2. The app's work for the key fits in one frame: the main thread's busy time from the keydown's
//    dispatch to the end of that frame's task is under 16 ms. Busy time sums the top-level tasks
//    (`ThreadControllerImpl::RunTask`) inside that window, so it leaves out the time the main
//    thread waits idle for the frame clock. It counts every task, the app's or not, so it is
//    never less than the app's work.
//
// The time from the keydown to the paint is reported too. It isn't the bar: Chrome draws on its
// frame clock (60 Hz, headless or not, whatever its flags), so a key waits up to 16.7 ms for the
// next frame however little it does. A letter typed with 0.2 ms of work took 1.6 to 17.4 ms.
//
// The trace rather than a timer in the page: a message posted from the frame's callback, a usual
// way to time "after paint", arrives only after the next frame in Chrome, a frame late.
import type { Browser, Page } from "@playwright/test"
import { writeFile } from "node:fs/promises"
import { expect, type Lake, test } from "../fixtures.ts"
import { typePicker } from "../steps.ts"

const TYPES = 40
const PROPERTIES = 60
const OBJECTS = 300
const WARMUPS = 5
const RUNS = 30
// The issue's bar: one frame, 16 ms, in every run.
const LIMIT_MS = 16
// With PROFILE=<file>, the last run's CPU profile is written there, for Chrome's DevTools. With
// TASKS=1, each run prints the main thread's tasks from the keydown to the paint.
// @effect-diagnostics-next-line processEnv:off
const profileTo = process.env["PROFILE"]
// @effect-diagnostics-next-line processEnv:off
const printTasks = process.env["TASKS"] === "1"

// What the page notes about a run.
interface Noted {
  // Whether what the key should show was in the page in the first frame after it.
  readonly present: boolean
  // From the keydown to the end of the app's keydown handler.
  readonly handled: number
}

// What the trace says about a run, in ms.
interface Timed {
  // From the keydown to the end of the paint of the first frame after it.
  readonly elapsed: number
  // The main thread's busy time from the keydown to the end of that frame's task.
  readonly work: number
}

type Run = Noted & Timed

interface TraceEvent {
  readonly name: string
  readonly ph: string
  readonly ts: number
  readonly dur?: number
  readonly tid: number
  readonly args?: { readonly data?: { readonly type?: string } }
}

// The frame is the one whose animation-frame callbacks ran first after the keydown's handler.
const timed = (trace: Buffer): Timed => {
  const events: ReadonlyArray<TraceEvent> = JSON.parse(trace.toString()).traceEvents
  const keydown = events.find((event) => event.name === "EventDispatch" && event.args?.data?.type === "keydown")
  if (keydown === undefined) throw new Error("The trace has no keydown")
  const onMain = (event: TraceEvent) => event.ph === "X" && event.tid === keydown.tid
  const first = (name: string, after: number) =>
    events.filter((event) => event.name === name && onMain(event) && event.ts >= after).sort((a, b) => a.ts - b.ts)[0]
  const frame = first("FireAnimationFrame", keydown.ts + (keydown.dur ?? 0))
  if (frame === undefined) throw new Error("The trace has no animation frame after the keydown")
  const paint = first("Paint", frame.ts + (frame.dur ?? 0))
  if (paint === undefined) throw new Error("The trace has no paint after the animation frame")
  const end = paint.ts + (paint.dur ?? 0)
  // The top-level tasks: a task inside another isn't counted again.
  const tasks: Array<TraceEvent> = []
  for (const task of events.filter((event) => event.name === "ThreadControllerImpl::RunTask" && onMain(event)).sort((a, b) => a.ts - b.ts)) {
    const last = tasks.at(-1)
    if (last === undefined || task.ts >= last.ts + (last.dur ?? 0)) tasks.push(task)
  }
  const frameTask = tasks.find((task) => task.ts <= paint.ts && paint.ts < task.ts + (task.dur ?? 0))
  const windowEnd = frameTask === undefined ? end : frameTask.ts + (frameTask.dur ?? 0)
  const busy = tasks.reduce((sum, task) =>
    sum + Math.max(0, Math.min(task.ts + (task.dur ?? 0), windowEnd) - Math.max(task.ts, keydown.ts)), 0)
  if (printTasks) {
    // Each top-level task with the timeline events directly in it, in ms from the keydown.
    const at = (ts: number) => ((ts - keydown.ts) / 1000).toFixed(1)
    const handled = keydown.ts + (keydown.dur ?? 0)
    const lines = events.filter((event) => onMain(event) && event.ts >= handled && event.ts < frame.ts && (event.dur ?? 0) > 300)
      .sort((a, b) => a.ts - b.ts)
      .map((event) =>
        `  ${event.name}${event.args?.data?.type === undefined ? "" : `(${event.args.data.type})`} at ${at(event.ts)} for ${
          ((event.dur ?? 0) / 1000).toFixed(1)
        }`
      )
    console.log(`run: handled at ${at(handled)}, frame callback at ${at(frame.ts)}, paint ends at ${at(end)}\n${lines.join("\n")}`)
  }
  return { elapsed: (end - keydown.ts) / 1000, work: busy / 1000 }
}

// The Lake the checks run on. Returns Dune's ID.
const seed = async (lake: Lake): Promise<string> => {
  const types: Array<{ id: string }> = []
  for (let i = 0; i < TYPES; i++) types.push(await lake.mcp.call("create_type", { name: `type ${i}` }))
  const books = types[0]!
  for (let i = 0; i < PROPERTIES; i++) {
    const on = i < 8 ? books : types[1 + (i % (TYPES - 1))]!
    await lake.mcp.call("create_property", { id: on.id, name: `property ${i}`, valueKind: "objects" })
  }
  let dune: { id: string } | undefined
  for (let i = 0; i < OBJECTS; i++) {
    const made = await lake.mcp.call("create_object", { name: i === 0 ? "Dune" : `object ${i}`, typeId: types[i % TYPES]!.id })
    dune ??= made
  }
  return dune!.id
}

// Opens Dune's page once the browser has the whole history, so the checks measure a page in
// steady use. The last object seeded is in the table of its type once the first pull is over.
// The page is left only through links: a reload during a new browser's first pull stops the pull
// (MAR-137), and a change made during it can stay unsent (MAR-140).
const openDune = async (page: Page, open: (path: string) => Promise<void>, duneId: string) => {
  await open(`/objects/${duneId}`)
  await page.getByRole("navigation", { name: "Sidebar" }).getByRole("link", { name: `type ${(OBJECTS - 1) % TYPES}`, exact: true })
    .click()
  await expect(page.getByRole("link", { name: `Open object ${OBJECTS - 1}`, exact: true })).toBeVisible({ timeout: 60_000 })
  await page.goBack()
  await expect(page.getByRole("region", { name: "Properties" }).getByRole("textbox", { name: "Property name" }))
    .toHaveCount(8, { timeout: 60_000 })
}

// One run: presses `key` and returns what the page noted with the times from the trace. `shown`
// runs in the page, in the first animation frame after the keydown, and says whether what the key
// should show is there.
const measure = async (
  browser: Browser,
  page: Page,
  options: { readonly key: string; readonly profile: boolean; readonly shown: (expected: string) => boolean; readonly expected: string }
): Promise<Run> => {
  const cdp = await page.context().newCDPSession(page)
  await page.evaluate(({ key, shown, expected }) => {
    const w = window as unknown as { __run?: Noted }
    delete w.__run
    // A function can't cross into the page, so `shown` comes as its source.
    const check = new Function("expected", `return (${shown})(expected)`) as (expected: string) => boolean
    document.addEventListener("keydown", (event) => {
      if (event.key !== key) return
      const pressed = event.timeStamp
      let handled = 0
      // After the app's own handler, which Solid runs on the document.
      window.addEventListener("keydown", () => {
        handled = performance.now() - pressed
      }, { once: true })
      requestAnimationFrame(() => {
        w.__run = { present: check(expected), handled }
      })
    }, { capture: true, once: true })
  }, { key: options.key, shown: options.shown.toString(), expected: options.expected })
  await browser.startTracing(page, { screenshots: false, categories: ["devtools.timeline", "toplevel"] })
  if (options.profile) {
    await cdp.send("Profiler.enable")
    await cdp.send("Profiler.setSamplingInterval", { interval: 100 })
    await cdp.send("Profiler.start")
  }
  await page.keyboard.press(options.key)
  // Polled on a timer, not in animation frames, so the wait itself adds no work to the frames.
  await page.waitForFunction(() => (window as unknown as { __run?: unknown }).__run !== undefined, undefined, { polling: 50 })
  const trace = await browser.stopTracing()
  if (options.profile && profileTo !== undefined) {
    const { profile } = await cdp.send("Profiler.stop")
    await writeFile(profileTo, JSON.stringify(profile))
  }
  await cdp.detach()
  const noted = await page.evaluate(() => (window as unknown as { __run: Noted }).__run)
  return { ...noted, ...timed(trace) }
}

// Median, 95th percentile and worst of `values`, in ms.
const spread = (values: ReadonlyArray<number>) => {
  const sorted = [...values].sort((a, b) => a - b)
  const at = (q: number) => sorted[Math.min(sorted.length - 1, Math.floor(q * sorted.length))]!.toFixed(1)
  return `median ${at(0.5)}, p95 ${at(0.95)}, worst ${at(1)}`
}

const report = (runs: ReadonlyArray<Run>, what: string) => {
  const passed = runs.filter((run) => run.present && run.work < LIMIT_MS).length
  const summary = `${passed}/${RUNS} with ${what} in the next frame and under ${LIMIT_MS} ms of work; work ${
    spread(runs.map((run) => run.work))
  }; keydown to paint ${spread(runs.map((run) => run.elapsed))}; handler done at median ${
    spread(runs.map((run) => run.handled)).split(",")[0]!.replace("median ", "")
  } ms`
  console.log(summary)
  test.info().annotations.push({ type: "result", description: summary })
  expect(passed).toBe(RUNS)
}

const lastRun = (i: number) => profileTo !== undefined && i === WARMUPS + RUNS - 1

test("Enter on 'Create' shows the type picker in the next frame", async ({ browser, lake, open, page }) => {
  test.setTimeout(600_000)
  const duneId = await seed(lake)
  await openDune(page, open, duneId)
  const runs: Array<Run> = []
  for (let i = 0; i < WARMUPS + RUNS; i++) {
    const name = `New ${i}`
    await page.getByRole("button", { name: "Add a property to Dune" }).click()
    await page.getByRole("combobox", { name: "Name of the new property" }).fill(name)
    const run = await measure(browser, page, {
      key: "Enter",
      profile: lastRun(i),
      expected: `Type of ${name}`,
      shown: (label) => {
        const picker = document.querySelector(`[role="combobox"][aria-label="${label}"]`)
        return picker !== null && picker.checkVisibility()
      }
    })
    if (i >= WARMUPS) runs.push(run)
    await expect(typePicker(page, name)).toBeFocused()
    await page.keyboard.press("Escape")
    // The property goes to the trash again, so every run measures Dune with its 8 properties.
    let made: { propertyId: string } | undefined
    await expect.poll(async () => {
      made = (await lake.mcp.call("get_object", { id: duneId })).extraProperties
        .find((property: { name: string }) => property.name === name)
      return made !== undefined
    }, { timeout: 15_000 }).toBe(true)
    await lake.mcp.call("trash", { id: made!.propertyId })
    await expect(page.getByRole("button", { name: `Change the type of ${name}` })).toHaveCount(0, { timeout: 15_000 })
  }
  report(runs, "the picker drawn")
})

test("a letter typed in a value picker shows with its choices in the next frame", async ({ browser, lake, open, page }) => {
  test.setTimeout(600_000)
  const duneId = await seed(lake)
  await openDune(page, open, duneId)
  await page.getByRole("button", { name: "Add a value to property 0" }).click()
  const picker = page.getByRole("combobox", { name: "New value of property 0" })
  await expect(picker).toBeFocused()
  // Each run types the next letter of an object's name after a part of it, so the choices it
  // filters vary as they do while a name is typed.
  const typed = "object 12"
  const runs: Array<Run> = []
  for (let i = 0; i < WARMUPS + RUNS; i++) {
    const before = typed.slice(0, i % (typed.length - 1))
    const letter = typed[before.length]!
    await picker.fill(before)
    await expect(picker).toHaveValue(before)
    const run = await measure(browser, page, {
      key: letter,
      profile: lastRun(i),
      expected: before + letter,
      shown: (text) => {
        const field = document.querySelector<HTMLInputElement>(`[role="combobox"][aria-label="New value of property 0"]`)
        const options = document.querySelectorAll(`[role="listbox"][aria-label="New value of property 0"] [role="option"]`)
        const last = options[options.length - 1]
        // The picker offers what is typed without the spaces around it.
        return field?.value === text && last?.textContent === `Create “${text.trim()}”`
      }
    })
    if (i >= WARMUPS) runs.push(run)
  }
  report(runs, "the letter and its choices drawn")
})
