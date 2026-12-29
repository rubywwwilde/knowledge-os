// The disk for the daily copies on Models → Storage and backup (SPEC-359): what the page says after a press, without a reload. The answers of
// the server about the copies are invented here; choosing a real disk is tried on a Mac.
import type { Page } from "@playwright/test"
import { expect, test } from "./fixtures.ts"

const before = "2026-12-29T05:17:00.000Z"
const after = "2026-12-29T05:25:00.000Z"
const shown = (page: Page, iso: string) => page.evaluate((at) => new Date(at).toLocaleString(), iso)

interface World {
  backup: Record<string, unknown>
  copies: Record<string, unknown>
  /** The app is closed for a copy: nothing answers. */
  away: boolean
  disks: ReadonlyArray<object>
  /** Its parts are still starting, and their queues are not known. */
  starting: boolean
  readings: number
}
const setUp = async (page: Page): Promise<World> => {
  const world: World = {
    readings: 0, away: false, starting: false, disks: [],
    backup: { source: "whole_store_copy", verifiedAt: before, capturedAt: before, ageMs: 60_000, freshness: "current", freshnessReason: null, reason: null,
      cause: null, causeSince: null, restorability: "checksums_verified", restoreReason: "verified_at_capture", noticeDue: false },
    copies: { available: true, reason: null, chosen: { name: "Backup", ready: true }, pending: null, answer: null }
  }
  await page.route("**/configuration/models", async (route) => {
    if (world.away) return route.abort()
    const response = await route.fetch()
    const body = await response.json()
    world.readings += 1
    body.health.backup = world.backup
    const service = { state: world.starting ? "starting" : "idle", phase: null, reason: null, latestError: null }
    Object.assign(body.health.services.pipeline, service)
    Object.assign(body.health.services.search, service)
    const group = { stage: "convert", count: 1, attempts: 1, state: "failed", reason: "empty_source", oldestWaitMs: null, retryInMs: null }
    body.health.queues = [{ stage: "convert", count: world.starting ? null : 0, oldestWaitMs: null, reason: world.starting ? "worker_unavailable" : null,
      groups: world.starting ? [] : [group] }]
    await route.fulfill({ response, json: body })
  })
  await page.route("**/operations/copies", (route) => world.away ? route.abort() : route.fulfill({ json: world.copies }))
  await page.route("**/operations/copies/disks", (route) => route.fulfill({ json: { disks: world.disks } }))
  await page.route("**/operations/copies/now", (route) => {
    if (world.away) return route.abort()
    world.copies = { ...world.copies, pending: { id: "r1", at: new Date().toISOString(), taken: true } }
    return route.fulfill({ status: 202, json: { id: "r1" } })
  })
  return world
}
const answer = (over: object) => ({ id: "r1", copied: false, interrupted: false, ...over })
const part = (page: Page, name: string) => page.locator("details").filter({ hasText: name })
const section = (page: Page) => part(page, "Storage and backup")
const openSection = async (page: Page) => { if (await section(page).getAttribute("open") === null) await section(page).locator("summary").click() }
const copyNow = (page: Page) => page.getByRole("button", { name: "Make a copy now" })
const press = async (open: (path: string) => Promise<unknown>, page: Page) => {
  await open("/models")
  await openSection(page)
  await copyNow(page).click()
  await expect(section(page)).toContainText("The disk is being checked")
}
const away = "the backup disk wasn't connected when it was last looked for."

test("a copy that is made shows one date and its lost originals, and nothing moves while the app is starting", async ({ open, page }) => {
  const world = await setUp(page)
  await press(open, page)
  await expect(part(page, "Processing queues")).toHaveAttribute("open", "")
  const place = await copyNow(page).boundingBox()
  world.away = true
  await expect(section(page)).toContainText("Knowledge OS is closed for the copy", { timeout: 10_000 })
  world.backup = { ...world.backup, verifiedAt: after, capturedAt: after, originalsMissing: 2, restorability: "incomplete", restoreReason: "originals_missing" }
  world.copies = { ...world.copies, pending: null, answer: answer({ copied: true }) }
  // Its parts are not up yet: the queues above the section are not known, and the page keeps what it shows.
  world.starting = true
  world.away = false
  const readings = world.readings
  await expect.poll(() => world.readings, { timeout: 10_000 }).toBeGreaterThan(readings)
  await expect(part(page, "Processing queues")).toHaveAttribute("open", "")
  await expect(section(page)).toContainText("Knowledge OS is closed for the copy")
  expect(await copyNow(page).boundingBox()).toEqual(place)
  world.starting = false
  await expect(section(page)).toContainText("The copy is made.", { timeout: 10_000 })
  expect(await copyNow(page).boundingBox()).toEqual(place)
  const words = await section(page).innerText()
  expect(words).not.toContain(await shown(page, before))
  expect(words.split(await shown(page, after)).length - 1).toBe(2)
  expect(words).toContain("The last copy lacks 2 original files")
})

test("a start that lasts keeps nobody waiting for the end of the copy", async ({ open, page }) => {
  await page.clock.install()
  const world = await setUp(page)
  await press(open, page)
  world.backup = { ...world.backup, verifiedAt: after, capturedAt: after }
  world.copies = { ...world.copies, pending: null, answer: answer({ copied: true }) }
  world.starting = true
  await expect(async () => {
    await page.clock.runFor(3000)
    await expect(section(page)).toContainText("The copy is made.", { timeout: 200 })
  }).toPass({ timeout: 20_000 })
  await expect(page.locator(".kos-health-services")).toContainText("starting")
  await expect(section(page)).toContainText(await shown(page, after))
  world.starting = false
  await page.clock.runFor(5000)
  await expect(page.locator(".kos-health-services")).not.toContainText("starting")
})

test("a copy that is not made says why by the health as it is now, and a reload remembers no request", async ({ open, page }) => {
  const world = await setUp(page)
  await press(open, page)
  world.backup = { ...world.backup, cause: "disk_away", causeSince: after, nextWaits: true }
  world.copies = { ...world.copies, pending: null, answer: answer({}) }
  await expect(section(page)).toContainText(`The copy is not made: ${away}`, { timeout: 10_000 })
  await expect(section(page)).toContainText("usually within a day")
  world.backup = { ...world.backup, cause: "tab_open" }       // the disk is back, and a later look has found it
  await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")))
  await expect(section(page)).toContainText("Knowledge OS is open in a browser.")
  await expect(section(page)).not.toContainText(away)
  await page.reload()
  await openSection(page)
  await expect(section(page)).toContainText("The next copy waits: Knowledge OS is open in a browser.")
})

test("a press while the app is closed for another copy says so, keeps looking and shows the new date", async ({ open, page }) => {
  const world = await setUp(page)
  await open("/models")
  await openSection(page)
  await expect(section(page)).toContainText(await shown(page, before))
  world.away = true
  await copyNow(page).click()
  await expect(section(page)).toContainText("Knowledge OS doesn't answer. It may be closed for a copy. This page keeps looking.")
  await expect(copyNow(page)).toBeDisabled()
  world.backup = { ...world.backup, verifiedAt: after, capturedAt: after }
  world.away = false
  await expect(section(page)).toContainText("Knowledge OS answers again.", { timeout: 10_000 })
  await expect(section(page)).toContainText(await shown(page, after))
  await expect(section(page)).not.toContainText(await shown(page, before))
  await expect(copyNow(page)).toBeEnabled()
})

test("an open page reads the health again every five minutes and leaves the queues as the person has set them", async ({ open, page }) => {
  await page.clock.install()
  const world = await setUp(page)
  await open("/models")
  await openSection(page)
  await expect(copyNow(page)).toBeVisible()
  await part(page, "Processing queues").locator("summary").click()
  await expect(part(page, "Processing queues")).not.toHaveAttribute("open")
  world.backup = { ...world.backup, cause: "graph_running", causeSince: null }
  const readings = world.readings
  await page.clock.fastForward(5 * 60_000 + 1000)
  await expect(section(page)).toContainText("The next copy waits: the graph has been running.")
  expect(world.readings - readings).toBeLessThanOrEqual(2)      // the notice above every page and this page
  await expect(part(page, "Processing queues")).not.toHaveAttribute("open")
})

test("a page that was open while the installation was set up shows the disks by itself, and stops asking when it is left", async ({ open, page }) => {
  await page.clock.install()
  const world = await setUp(page)
  world.disks = [{ uuid: "7E2F0000-0000-0000-0000-000000000001", name: "Backup", free: 5e11, encrypted: true }]
  world.copies = { available: false, reason: "not_set_up", chosen: null, pending: null, answer: null }
  await open("/models")
  await openSection(page)
  await expect(section(page)).toContainText("Last verified backup")
  await expect(section(page)).not.toContainText("Daily copies")
  world.copies = { available: true, reason: null, chosen: null, pending: null, answer: null }
  await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")))
  await expect(section(page)).toContainText("500 GB free")
  await expect(section(page)).not.toContainText("No disk that can hold the copies is connected")
  // The page is left while its section still waits for an answer, and the request has ended meanwhile.
  world.copies = { ...world.copies, chosen: { name: "Backup", ready: true }, pending: { id: "r1", at: new Date().toISOString(), taken: true } }
  await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")))
  await expect(section(page)).toContainText("The disk is being checked")
  let release = () => {}
  const held = new Promise<void>((resolve) => { release = resolve })
  let asked = () => {}
  const asking = new Promise<void>((resolve) => { asked = resolve })
  await page.route("**/operations/copies", async (route) => {
    asked()
    await held
    await route.fulfill({ json: { ...world.copies, pending: null, answer: answer({ copied: true }) } })
  })
  await page.clock.fastForward(3100)
  await asking
  await page.getByRole("navigation", { name: "Sidebar" }).getByRole("link", { name: "Search" }).click()
  await expect(section(page)).toHaveCount(0)
  const answered = page.waitForResponse("**/operations/copies")
  const readings = world.readings
  release()
  await answered
  await page.clock.fastForward(5 * 60_000 + 1000)
  await expect.poll(() => world.readings).toBe(readings + 1)       // only the notice above every page
  await page.clock.fastForward(5 * 60_000 + 1000)
  await expect.poll(() => world.readings).toBe(readings + 2)
})
