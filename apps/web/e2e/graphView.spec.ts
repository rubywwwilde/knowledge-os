// The Graph page in a real Chrome (SPEC-098): on the invented world of 60 nodes, seeded over MCP.
// Three tests, each seeding once. They read the page through its `data-*` attributes and
// `window.__kosGraphView`, and click where a node is drawn, as a person does.
import { type Page } from "@playwright/test"
import { inventedWorld, type World, worldCounts } from "../src/graphView/inventedWorld.ts"
import { writeWorldOverMcp } from "./seedGraphWorld.ts"
import { expect, type Lake, test } from "./fixtures.ts"
import { sidebar } from "./steps.ts"

const GRAPH = "[data-graph-view]"

interface Seeded {
  readonly world: World
  readonly ids: ReadonlyMap<string, string>
}

const seed = async (lake: Lake, nodes = 60): Promise<Seeded> => {
  const world = inventedWorld({ nodes, seed: 1 })
  const { ids } = await writeWorldOverMcp(lake.mcp.call, world)
  return { world, ids }
}

const counts = (page: Page) =>
  page.evaluate(() => (window as any).__kosGraphView?.counts() as { nodes: number; edges: number } | undefined)

const selected = (page: Page) => page.evaluate(() => (window as any).__kosGraphView?.selected() as string | undefined)

const marks = (page: Page, name: string) =>
  page.evaluate((markName) => performance.getEntriesByName(markName).map((entry) => (entry as PerformanceMark).detail), name)

const stopped = (page: Page, timeout = 25_000) =>
  expect(page.locator(GRAPH)).toHaveAttribute("data-layout", "stopped", { timeout })

const drawn = async (page: Page, nodes: number) => {
  await expect(page.locator(GRAPH)).toHaveAttribute("data-nodes", String(nodes))
}

// Waits until the browser holds the whole history: "Refresh" reads the snapshot again until the page's model has
// every individual of the world, the Assertions' texts included. A browser short of processor time, as on a CI runner
// with two cores and a test beside it, took 70 to 100 seconds on its own to take in the world's 7,157 events, and its
// pull may be cut once on the way and resume (src/lake/resume.ts), so the wait is 4 minutes. "Refresh" is clicked
// every 5 seconds: each click lays the graph out again, which takes the processor the pull needs.
const holdsAll = async (page: Page, world: World) => {
  const counts = worldCounts(world)
  const wanted = counts.objects + counts.texts
  await expect.poll(async () => {
    await page.getByRole("button", { name: "Refresh", exact: true }).click()
    return ((await marks(page, "kos-graph:model")).at(-1) as { candidates: number } | undefined)?.candidates
  }, { timeout: 240_000, intervals: [5_000] }).toBe(wanted)
}

const clickNode = async (page: Page, id: string) => {
  const at = await page.evaluate((nodeId) => (window as any).__kosGraphView.viewportPosition(nodeId) as { x: number; y: number }, id)
  const box = (await page.locator(GRAPH).boundingBox())!
  await page.mouse.click(box.x + at.x, box.y + at.y)
}

// Drawn nodes, the one with the most room around it first: a click on a crowded spot may hit a neighbour.
const roomiest = (page: Page) =>
  page.evaluate(() => {
    const view = (window as any).__kosGraphView
    const points = (view.nodeIds() as Array<string>).map((id) => ({ id, ...(view.viewportPosition(id) as { x: number; y: number }) }))
    const gap = (a: { id: string; x: number; y: number }) =>
      Math.min(...points.filter((b) => b.id !== a.id).map((b) => Math.hypot(a.x - b.x, a.y - b.y)))
    const box = document.querySelector("[data-graph-view]")!.getBoundingClientRect()
    const inside = (a: { x: number; y: number }) => a.x > 40 && a.x < box.width - 40 && a.y > 40 && a.y < box.height - 40
    return points.filter(inside).map((a) => ({ id: a.id, gap: gap(a) })).sort((a, b) => b.gap - a.gap).map((a) => a.id)
  })

// A checkbox of the filters: its name is the label and, for types and links, the count that follows it.
const checkbox = (page: Page, label: string) =>
  page.getByRole("checkbox", { name: new RegExp(`^${label.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}( \\d+)?$`) })

const check = (page: Page, label: string, on: boolean) =>
  on ? checkbox(page, label).check({ timeout: 5_000 }) : checkbox(page, label).uncheck({ timeout: 5_000 })

test("WebGL is there", async ({ page, open, lake }) => {
  void lake
  await open("/links")
  const gl = await page.evaluate(() => document.createElement("canvas").getContext("webgl2") !== null)
  expect(gl, "headless Chrome has no WebGL: add the swiftshader launch options to this file").toBe(true)
})

test("the view is reached from the sidebar, an object's page and the address, and it searches, shows History and opens pages", async ({ page, open, lake }) => {
  test.setTimeout(480_000)
  const { world, ids } = await seed(lake)
  const dauren = ids.get(world.planted.dauren)!
  const cyrillic = ids.get("o:person1")!
  await open("/")
  await sidebar(page).getByRole("link", { name: "Graph", exact: true }).click()
  await holdsAll(page, world)
  await page.goto("/")
  // The sidebar's item, the breadcrumb, the start view and the trace.
  await sidebar(page).getByRole("link", { name: "Graph", exact: true }).click()
  await expect(page).toHaveURL(/\/links$/)
  await expect(page.getByRole("navigation", { name: "Breadcrumb" })).toContainText("Graph")
  await expect(page.getByText(/Dates and history as of \d\d:\d\d/)).toBeVisible()
  const expectedNodes = Object.values(world.expected.candidatesByType).reduce((a, b) => a + b, 0)
  await drawn(page, expectedNodes)
  await expect.poll(async () => (await marks(page, "kos-graph:first-draw")).length).toBeGreaterThan(0)
  const first = (await marks(page, "kos-graph:first-draw")).at(-1) as { nodes: number }
  expect(first.nodes).toBe(expectedNodes)
  expect(await page.locator(GRAPH).getAttribute("data-edges")).not.toBe("0")
  // A search: the Cyrillic name is found with a part of it, Enter selects it and centres it.
  await stopped(page)
  const search = page.getByRole("searchbox", { name: "Search nodes" })
  await search.fill("альжан")
  await expect(page.getByRole("list", { name: "Search results" }).getByRole("button")).toHaveCount(1)
  await search.press("Enter")
  await expect.poll(() => selected(page)).toBe(cyrillic)
  await expect(page.getByRole("complementary", { name: "Details" })).toContainText("Даурен Альжанов")
  await stopped(page)
  const centred = async () => {
    const at = await page.evaluate((id) => (window as any).__kosGraphView.viewportPosition(id) as { x: number; y: number }, cyrillic)
    const box = (await page.locator(GRAPH).boundingBox())!
    return Math.max(Math.abs(at.x - box.width / 2) / box.width, Math.abs(at.y - box.height / 2) / box.height)
  }
  await expect.poll(centred, { timeout: 5_000 }).toBeLessThan(0.1)
  // A node that is not drawn (an assertion, in the System group) is added and selected.
  await search.fill("assertion 7")
  const before = (await counts(page))!.nodes
  await page.getByRole("list", { name: "Search results" }).getByRole("button").first().click()
  await expect.poll(async () => (await counts(page))!.nodes).toBe(before + 1)
  const added = await selected(page)
  expect(added).toBeTruthy()
  // A name that is not there lists nothing and changes nothing.
  await search.fill("zzzzqq")
  await expect(page.getByRole("list", { name: "Search results" })).toHaveCount(0)
  expect((await counts(page))!.nodes).toBe(before + 1)
  expect(await selected(page)).toBe(added)

  // From Dauren's page: "Open in graph" focuses him; a reload shows the same.
  await open(`/objects/${dauren}`)
  await page.getByRole("link", { name: "Open in graph" }).click()
  await expect(page).toHaveURL(new RegExp(`/links\\?focus=${dauren}$`))
  await expect.poll(() => selected(page)).toBe(dauren)
  await expect(page.getByRole("complementary", { name: "Details" })).toContainText("Dauren Alzhanov")
  // His History: one row for each assertion of the world, with value, interval and status.
  const meta = world.assertions.filter((a) => a.subject === world.planted.dauren)
  const rows = page.getByRole("region", { name: "History" }).locator(".gv-hist")
  await expect(rows).toHaveCount(meta.length)
  const texts = await rows.allTextContents()
  for (const a of meta) {
    const range = `${a.validFrom ?? "…"} – ${a.validTo ?? "…"}`
    expect(texts.some((t) => t.includes(a.what) && t.includes(a.value) && t.includes(range) && t.includes(a.status)), `${a.what} ${a.value}`).toBe(true)
  }
  const starts = texts.map((t) => /\d{4}-\d{2}-\d{2}/.exec(t)?.[0] ?? "")
  expect(starts).toEqual([...starts].sort().reverse())
  await page.reload()
  await expect.poll(() => selected(page)).toBe(dauren)
  // "Open page" leads to his page, and Back returns to the view with the same focus.
  await page.getByRole("link", { name: "Open page" }).click()
  await expect(page).toHaveURL(new RegExp(`/objects/${dauren}$`))
  await page.goBack()
  await expect(page).toHaveURL(new RegExp(`/links\\?focus=${dauren}$`))
  await expect.poll(() => selected(page)).toBe(dauren)
  // An unknown focus shows the start view at once, and the notice only after 5 s.
  await page.goto("/links?focus=nope")
  await drawn(page, expectedNodes)
  await expect(page.getByText("This object is not in the Lake")).toHaveCount(0)
  await expect(page.getByText("This object is not in the Lake")).toBeVisible({ timeout: 8_000 })
})

test("a click expands, filters and the date range narrow the view, and the layout works in its own worker", async ({ page, open, lake }) => {
  test.setTimeout(480_000)
  const { world, ids } = await seed(lake)
  const dauren = ids.get(world.planted.dauren)!
  const total = Object.values(world.expected.candidatesByType).reduce((a, b) => a + b, 0)
  // Workers made from a blob: URL: the layout's, besides LiveStore's own.
  const blobs: Array<{ closed: boolean }> = []
  page.on("worker", (worker) => {
    if (!worker.url().startsWith("blob:")) return
    const entry = { closed: false }
    blobs.push(entry)
    worker.on("close", () => (entry.closed = true))
  })
  // The seeded positions at the first draw, before the layout starts.
  await page.addInitScript(() => {
    const original = performance.mark.bind(performance)
    performance.mark = ((name: string, options?: PerformanceMarkOptions) => {
      if (name === "kos-graph:first-draw") {
        const view = (window as any).__kosGraphView
        ;(window as any).__firstPositions = Object.fromEntries(view.nodeIds().map((id: string) => [id, view.graphPosition(id)]))
      }
      return original(name, options)
    }) as typeof performance.mark
  })
  await open("/links")
  await holdsAll(page, world)
  await open(`/links?focus=${dauren}`)
  await expect.poll(() => selected(page)).toBe(dauren)
  const start = (await counts(page))!
  expect(start.nodes).toBeGreaterThan(1)
  expect(start.nodes).toBeLessThan(total)
  expect(blobs.length).toBeGreaterThan(0)
  await stopped(page, 12_000)
  expect(blobs.every((entry) => entry.closed)).toBe(true)
  const layoutStops = await marks(page, "kos-graph:layout-stopped")
  expect(layoutStops.length).toBeGreaterThan(0)
  // A click selects a node not yet expanded and brings its neighbours.
  // The roomiest nodes are tried in turn: the first one with hidden neighbours grows the view.
  let org = ""
  for (const id of (await roomiest(page)).slice(0, 8)) {
    await clickNode(page, id)
    await expect.poll(() => selected(page)).toBe(id)
    await page.waitForTimeout(1500)
    if ((await counts(page))!.nodes > start.nodes) {
      org = id
      break
    }
  }
  expect(org, "no clicked node brought neighbours").not.toBe("")
  await stopped(page)
  // "Reset" restores the start view: the focus stays in the address and is selected again.
  await page.getByRole("button", { name: "Reset" }).click()
  await expect(page).toHaveURL(new RegExp(`/links\\?focus=${dauren}$`))
  await expect.poll(() => selected(page)).toBe(dauren)
  await expect.poll(async () => (await counts(page))!.nodes).toBe(start.nodes)
  await open("/links")
  await drawn(page, total)
  await stopped(page)
  const whole = (await counts(page))!
  // Geometry determines which node is easy to click, never its type.
  const persons = world.expected.candidatesByType["Person"]!
  const ops = world.stages.flat()
  const types = new Map(ops.filter((op) => op.op === "type").map((op) => [op.key, op.name]))
  const byId = new Map<string, string>()
  for (const op of ops) {
    if (op.op === "object" && ids.has(op.key)) byId.set(ids.get(op.key)!, types.get(op.type)!)
  }
  const details = page.getByRole("complementary", { name: "Details" })
  for (const personSelected of [true, false]) {
    await test.step(personSelected ? "Keep the selected Person" : "Hide all Persons with another type selected", async () => {
      await stopped(page)
      const chosen = (await roomiest(page)).find((id) => byId.has(id) && (byId.get(id) === "Person") === personSelected)
      expect(chosen).toBeDefined()
      const id = chosen!
      await clickNode(page, id)
      await expect.poll(() => selected(page)).toBe(id)
      await expect(details.locator(".gv-type")).toHaveText(byId.get(id)!)
      await check(page, "Person", false)
      await drawn(page, total - persons + (personSelected ? 1 : 0))
      expect((await counts(page))!.edges).toBeLessThan(whole.edges)
      expect(await selected(page)).toBe(id)
      const visible = await page.evaluate(() => (window as any).__kosGraphView.nodeIds() as Array<string>)
      expect(visible).toContain(id)
      expect(visible.filter((key) => byId.get(key) === "Person")).toEqual(personSelected ? [id] : [])
      await check(page, "Person", true)
      await expect.poll(() => counts(page)).toEqual(whole)
      expect(await selected(page)).toBe(id)
    })
  }
  // Member of off removes exactly its edges.
  await check(page, "Member of", false)
  await expect.poll(async () => (await counts(page))!.edges).toBe(whole.edges - world.expected.relationEdgesByLink["Member of"]!)
  await check(page, "Member of", true)
  // System > Assertion draws the assertion nodes with no edges.
  await page.getByText("System", { exact: true }).click()
  await check(page, "Assertion", true)
  await expect.poll(async () => (await counts(page))!.nodes).toBe(total + world.expected.assertions)
  expect((await counts(page))!.edges).toBe(whole.edges)
  await check(page, "Assertion", false)
  await drawn(page, total)
  // The date range: with only Meetings and Persons on, a range covering half of the Meetings.
  const meetingDates = world.assertions
    .filter((a) => a.what === "Date" && a.status === "current")
    .map((a) => a.value)
    .sort()
  // A selected node is always drawn: Reset lets go of it first.
  await page.getByRole("button", { name: "Reset" }).click()
  for (const label of ["Organization", "Project", "Task"]) await check(page, label, false)
  const meetings = world.expected.candidatesByType["Meeting"]!
  await drawn(page, persons + meetings)
  const half = meetingDates.slice(0, Math.ceil(meetingDates.length / 2))
  await page.getByLabel("From day").fill(half[0]!)
  await page.getByLabel("To day").fill(half.at(-1)!)
  const inCount = await page.evaluate(() => (window as any).__kosGraphView.counts().nodes as number)
  expect(inCount).toBeLessThan(persons + meetings)
  expect(inCount).toBeGreaterThanOrEqual(persons)
  const meetingsDrawn = inCount - persons
  expect(meetingsDrawn).toBeGreaterThan(0)
  expect(meetingsDrawn).toBeLessThan(meetings)
  // With "Keep undated" off the undated Persons go: the dated Meetings and the Persons dated in the range stay.
  await check(page, "Keep undated", false)
  await expect.poll(async () => (await counts(page))!.nodes).toBeLessThan(inCount)
  expect((await counts(page))!.nodes).toBeGreaterThanOrEqual(meetingsDrawn)
  await check(page, "Keep undated", true)
  // Layout: one worker from a blob: URL was made, and it is closed after the layout stopped.
  await stopped(page)
  expect(blobs.length).toBeGreaterThan(1)
  expect(blobs.every((entry) => entry.closed)).toBe(true)
  // Two loads of the same world give the same positions at the first draw.
  const positions = async () => {
    await page.goto("/links")
    await expect.poll(() => page.evaluate(() => (window as any).__firstPositions !== undefined)).toBe(true)
    return page.evaluate(() => (window as any).__firstPositions)
  }
  const one = await positions()
  const two = await positions()
  expect(Object.keys(one).length).toBe(total)
  expect(two).toEqual(one)
  // Leaving the page while the layout runs closes its worker too.
  await page.getByRole("button", { name: "Re-layout" }).click()
  await expect(page.locator(GRAPH)).toHaveAttribute("data-layout", "running")
  const open0 = blobs.filter((entry) => !entry.closed).length
  expect(open0).toBeGreaterThan(0)
  await sidebar(page).getByRole("link", { name: "Library" }).click()
  await expect.poll(() => blobs.filter((entry) => !entry.closed).length).toBe(0)
})

test("a change to the Lake shows without a reload, and the view writes nothing", async ({ page, open, lake }) => {
  test.setTimeout(480_000)
  const { world, ids } = await seed(lake)
  const total = Object.values(world.expected.candidatesByType).reduce((a, b) => a + b, 0)
  const dauren = ids.get(world.planted.dauren)!
  await open("/links")
  // The browser pulls the history in; "Refresh" brings the snapshot in until it holds all (the page re-reads nothing by itself).
  await holdsAll(page, world)
  await drawn(page, total)
  await stopped(page)
  await page.evaluate(() => ((window as any).__survives = "yes"))
  await page.getByRole("searchbox", { name: "Search nodes" }).fill("Dauren")
  await page.getByRole("list", { name: "Search results" }).getByRole("button").first().click()
  await expect.poll(() => selected(page)).toBe(dauren)
  const updates = async () => (await marks(page, "kos-graph:update")).length
  // 1. A new person joins a drawn organization through its "Member of of".
  const org = ids.get("o:org1")!
  const base = (await counts(page))!
  const newcomer = await lake.mcp.call("create_object", { name: "Invented Newcomer", typeId: ids.get("t:person")! })
  const u0 = await updates()
  await lake.mcp.call("add_value", { id: org, propertyId: ids.get("p:member~")!, value: { objectId: newcomer.id } })
  await expect.poll(async () => (await counts(page))!, { timeout: 5_000 }).toEqual({ nodes: base.nodes + 1, edges: base.edges + 1 })
  // 2. The organization is renamed.
  await lake.mcp.call("rename", { id: org, name: "Renamed Org" })
  await expect.poll(() => updates(), { timeout: 5_000 }).toBeGreaterThan(u0)
  await page.getByRole("searchbox", { name: "Search nodes" }).fill("Renamed Org")
  await expect(page.getByRole("list", { name: "Search results" }).getByRole("button")).toHaveCount(1, { timeout: 5_000 })
  await page.getByRole("searchbox", { name: "Search nodes" }).fill("")
  // 3. A drawn task goes to the trash.
  const task = ids.get("o:task5")!
  const afterRename = (await counts(page))!
  await lake.mcp.call("trash", { id: task })
  await expect.poll(async () => (await counts(page))!.nodes, { timeout: 5_000 }).toBe(afterRename.nodes - 1)
  expect(await page.evaluate(() => (window as any).__survives)).toBe("yes")
  expect(await selected(page)).toBe(dauren)
  expect(await updates()).toBeGreaterThanOrEqual(3)
})
