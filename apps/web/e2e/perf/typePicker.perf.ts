// The speed check of MAR-138: Enter on 'Create “name”' opens the new property's type picker in
// the next frame. Run with `pnpm -F @knowledge-os/web perf`; it isn't part of `pnpm test`, since
// timings on shared CI machines say little. docs/architecture.md has the protocol and results.
//
// The Lake is seeded through MCP, so the lists the page reads have a realistic size: 40 types, 60
// properties, 300 objects, and Dune, whose page is measured, with 8 properties. Each run is
// recorded as a Chrome timeline trace: the time is from the keydown's dispatch to the end of the
// first paint after it. In the page, the first animation frame after the keydown checks that the
// type picker is there, so that paint is the one that draws it. A run passes when it is, within
// 16 ms.
//
// The trace rather than a timer in the page: a message posted from the frame's callback, a usual
// way to time "after paint", arrives only after the next frame in Chrome, a frame late.
import { writeFile } from "node:fs/promises"
import { expect, test } from "../fixtures.ts"
import { typePicker } from "../steps.ts"

const TYPES = 40
const PROPERTIES = 60
const OBJECTS = 300
const WARMUPS = 5
const RUNS = 30
// The issue's bar: under 16 ms, in every run.
const LIMIT_MS = 16
// With PROFILE=<file>, the last run's CPU profile is written there, for Chrome's DevTools.
// @effect-diagnostics-next-line processEnv:off
const profileTo = process.env["PROFILE"]

// What the page notes about a run.
interface Noted {
  readonly present: boolean
  // From the keydown to the end of the app's handler, and to the start of the next frame.
  readonly handled: number
  readonly frame: number
}

interface Run extends Noted {
  // From the keydown to the end of the paint that draws the picker, from the trace.
  readonly ms: number
}

interface TraceEvent {
  readonly name: string
  readonly ph: string
  readonly ts: number
  readonly dur?: number
  readonly tid: number
  readonly args?: { readonly data?: { readonly type?: string } }
}

// From the keydown's dispatch to the end of the first paint after its handler, in ms.
const keydownToPaint = (trace: Buffer): number => {
  const events: ReadonlyArray<TraceEvent> = JSON.parse(trace.toString()).traceEvents
  const keydown = events.find((event) => event.name === "EventDispatch" && event.args?.data?.type === "keydown")
  if (keydown === undefined) throw new Error("The trace has no keydown")
  const handled = keydown.ts + (keydown.dur ?? 0)
  const paint = events.filter((event) => event.name === "Paint" && event.ph === "X" && event.tid === keydown.tid && event.ts >= handled)
    .sort((a, b) => a.ts - b.ts)[0]
  if (paint === undefined) throw new Error("The trace has no paint after the keydown")
  return (paint.ts + (paint.dur ?? 0) - keydown.ts) / 1000
}

test("Enter on 'Create' shows the type picker in the next frame", async ({ browser, lake, open, page }) => {
  test.setTimeout(600_000)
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

  await open(`/objects/${dune!.id}`)
  await expect(page.getByRole("region", { name: "Properties" }).getByRole("textbox", { name: "Property name" }))
    .toHaveCount(8, { timeout: 60_000 })

  const cdp = await page.context().newCDPSession(page)
  const runs: Array<Run> = []
  for (let i = 0; i < WARMUPS + RUNS; i++) {
    const profiling = profileTo !== undefined && i === WARMUPS + RUNS - 1
    const name = `New ${i}`
    await page.getByRole("button", { name: "Add a property to Dune" }).click()
    await page.getByRole("combobox", { name: "Name of the new property" }).fill(name)
    await page.evaluate((label) => {
      const w = window as unknown as { __run?: Noted }
      delete w.__run
      document.addEventListener("keydown", (event) => {
        if (event.key !== "Enter") return
        const pressed = event.timeStamp
        let handled = 0
        // After the app's own handler, which Solid runs on the document.
        window.addEventListener("keydown", () => {
          handled = performance.now() - pressed
        }, { once: true })
        requestAnimationFrame(() => {
          w.__run = {
            present: document.querySelector(`[role="combobox"][aria-label="${label}"]`) !== null,
            handled,
            frame: performance.now() - pressed
          }
        })
      }, { capture: true, once: true })
    }, `Type of ${name}`)
    await browser.startTracing(page, { screenshots: false, categories: ["devtools.timeline"] })
    if (profiling) {
      await cdp.send("Profiler.enable")
      await cdp.send("Profiler.setSamplingInterval", { interval: 100 })
      await cdp.send("Profiler.start")
    }
    await page.keyboard.press("Enter")
    // Polled on a timer, not in animation frames, so the wait itself adds no work to the frames.
    await page.waitForFunction(() => (window as unknown as { __run?: unknown }).__run !== undefined, undefined, { polling: 50 })
    const trace = await browser.stopTracing()
    if (profiling) {
      const { profile } = await cdp.send("Profiler.stop")
      await writeFile(profileTo, JSON.stringify(profile))
    }
    const noted = await page.evaluate(() => (window as unknown as { __run: Noted }).__run)
    if (i >= WARMUPS) runs.push({ ...noted, ms: keydownToPaint(trace) })
    await expect(typePicker(page, name)).toBeFocused()
    await page.keyboard.press("Escape")
    // The property goes to the trash again, so every run measures Dune with its 8 properties.
    let made: { propertyId: string } | undefined
    await expect.poll(async () => {
      made = (await lake.mcp.call("get_object", { id: dune!.id })).extraProperties
        .find((property: { name: string }) => property.name === name)
      return made !== undefined
    }, { timeout: 15_000 }).toBe(true)
    await lake.mcp.call("trash", { id: made!.propertyId })
    await expect(page.getByRole("button", { name: `Change the type of ${name}` })).toHaveCount(0, { timeout: 15_000 })
  }

  const times = runs.map((run) => run.ms).sort((a, b) => a - b)
  const passed = runs.filter((run) => run.present && run.ms < LIMIT_MS).length
  const at = (q: number) => times[Math.min(times.length - 1, Math.floor(q * times.length))]!.toFixed(1)
  const summary = `${passed}/${RUNS} under ${LIMIT_MS} ms with the picker drawn; ms median ${at(0.5)}, p95 ${at(0.95)}, worst ${
    at(1)
  }; all: ${times.map((ms) => ms.toFixed(1)).join(" ")}`
  console.log(summary)
  const median = (values: Array<number>) => [...values].sort((a, b) => a - b)[Math.floor(values.length / 2)]!.toFixed(1)
  console.log(`handler done at median ${median(runs.map((run) => run.handled))} ms, next frame at median ${
    median(runs.map((run) => run.frame))
  } ms`)
  test.info().annotations.push({ type: "result", description: summary })
  expect(passed).toBe(RUNS)
})
