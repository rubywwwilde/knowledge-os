// The updates of Knowledge OS on the page (SPEC-360): the notice above every page, the way of a press to the new version, and "Updates" on the
// Models page. The answers of the server about the updates are invented here; a real update is tried on a Mac.
import type { BrowserContext, Page } from "@playwright/test"
import { expect, test } from "./fixtures.ts"
import { createObject, createType, openObject, openType } from "./steps.ts"

const a = "a".repeat(40)
const b = "b".repeat(40)
const ready = { version: "1.0.3", commit: b, notes: "https://github.com/example/app/releases/tag/v1.0.3", minutes: 5, byHand: false }
const former = { commit: a, version: "1.0.2" }
const newer = { commit: b, version: "1.0.3" }

interface World {
  update: Record<string, unknown>
  /** The app is closed for the update: nothing answers. */
  away: boolean
  /** How the server answers the next press. */
  press: { status: number; json: object }
  presses: Array<unknown>
  looks: number
}
/** One server for all tabs of the browser. */
const setUp = async (context: BrowserContext, over: Record<string, unknown> = {}): Promise<World> => {
  const world: World = {
    away: false, press: { status: 202, json: { id: "r1" } }, presses: [], looks: 0,
    update: { available: true, reason: null, installed: former, checkedAt: "2026-12-29T09:00:00.000Z", failed: null, looking: false, ready, pending: null, answer: null, ...over }
  }
  const pending = { id: "r1", commit: b, taken: false }
  await context.route("**/operations/update", (route) => world.away ? route.abort() : route.fulfill({ json: world.update }))
  await context.route("**/operations/update/look", (route) => {
    world.looks++
    world.update = { ...world.update, looking: true }
    return route.fulfill({ status: 202, json: {} })
  })
  await context.route("**/operations/update/install", (route) => {
    world.presses.push(route.request().postDataJSON())
    if (world.press.status === 202) world.update = { ...world.update, pending, answer: null }
    return route.fulfill(world.press)
  })
  return world
}
const ended = (world: World, outcome: string, reason: string | null, installed = former) => {
  world.away = false
  world.update = { ...world.update, installed, ready: installed === former ? ready : null, pending: null, answer: { id: "r1", commit: b, outcome, reason } }
}
const seenAgain = async (page: Page) => {
  const answered = page.waitForResponse("**/operations/update")
  await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")))
  await answered
}
const offer = "Knowledge OS 1.0.3 is ready. It closes for about 5 minutes, makes a copy of the library and opens again by itself. Keep this page open."
const notice = (page: Page) => page.getByRole("status").filter({ hasText: "Knowledge OS" }).or(page.getByRole("status").filter({ hasText: /update|version/ })).first()
const button = (page: Page, name: string) => page.locator(".kos-main > div").getByRole("button", { name, exact: true }).first()
const section = (page: Page) => page.locator("details").filter({ has: page.locator("summary", { hasText: /^Updates$/ }) })
const slow = { timeout: 10_000 }

test("one press leads to the new version, and the page loads itself again", async ({ context, open, page }) => {
  const world = await setUp(context)
  const elsewhere: Array<string> = []
  page.on("request", (request) => { if (!["localhost", "127.0.0.1"].includes(new URL(request.url()).hostname) && request.url().startsWith("http")) elsewhere.push(request.url()) })
  await open("/")
  await expect(notice(page)).toHaveText(offer)
  await expect(page.getByRole("link", { name: "What's new" })).toHaveAttribute("href", ready.notes)
  await page.evaluate(() => { (window as unknown as { former: boolean }).former = true })
  // By the keyboard, whose place is not lost when the button goes.
  await button(page, "Update now").focus()
  await page.keyboard.press("Enter")
  await expect(notice(page)).toHaveText("Starting the update…")
  await expect(button(page, "Update now")).toHaveCount(0)
  expect(await page.evaluate(() => document.activeElement?.contains(document.querySelector(".kos-main [role=status] p")))).toBe(true)
  expect(world.presses).toEqual([{ commit: b }])
  world.away = true
  await expect(notice(page)).toContainText("Knowledge OS is closed for the update…", slow)
  await page.getByRole("navigation", { name: "Sidebar" }).getByRole("link", { name: "Search" }).click()
  await expect(notice(page)).toContainText("Knowledge OS is closed for the update…")
  world.away = false
  world.update = { ...world.update, installed: newer, ready: null, pending: { id: "r1", commit: b, taken: true } }
  await expect(notice(page)).toHaveText("Checking the new version…", slow)
  ended(world, "done", null, newer)
  await expect(notice(page)).toHaveText("Knowledge OS is updated to 1.0.3.", { timeout: 15_000 })
  expect(await page.evaluate(() => "former" in window)).toBe(false)
  await button(page, "Close").click()
  await expect(page.getByText("Knowledge OS is updated")).toHaveCount(0)
  await page.reload()
  await seenAgain(page)
  await expect(page.getByText("Knowledge OS is updated")).toHaveCount(0)
  expect(elsewhere).toEqual([])
})

test("a reload in the middle goes on with the request", async ({ context, open, page }) => {
  const world = await setUp(context)
  await open("/")
  await button(page, "Update now").click()
  await expect(notice(page)).toHaveText("Starting the update…")
  world.away = true
  await page.reload()
  await expect(notice(page)).toContainText("Knowledge OS is closed for the update…", slow)
  ended(world, "returned", "check_failed")
  await expect(notice(page)).toContainText("The update to 1.0.3 was taken back. Knowledge OS 1.0.2 is in use again, and the library is as it was.", slow)
  await expect(notice(page)).toContainText("Give the code check_failed to whoever helps you.")
  // The person has read it and has seen the offer: it does not come back at once.
  await button(page, "Close").click()
  await expect(button(page, "Update now")).toHaveCount(0)
})

test("a version that was taken back is not offered as if nothing had happened, on any page", async ({ context, open, page }) => {
  await setUp(context, { answer: { id: "r1", commit: b, outcome: "returned", reason: "check_failed" } })
  await open("/models")
  const words = "The new version did not pass its check on this Mac. Keep using the installed one."
  await expect(notice(page)).toContainText(words)
  await expect(section(page)).toContainText(words)
  // The section keeps it and has nothing to press that cannot help.
  await expect(section(page).getByRole("button")).toHaveText(["Check now"])
  await button(page, "Close").click()
  await expect(page.getByText(words)).toHaveCount(1)
  await expect(section(page)).toContainText(words)
})

test("a version that was put off and then asked for tells its end on every page", async ({ context, open, page }) => {
  const world = await setUp(context)
  await open("/models")
  await button(page, "Later").click()
  await section(page).getByRole("button", { name: "Update now" }).click()
  await expect(notice(page)).toHaveText("Starting the update…")
  ended(world, "returned", "interrupted")
  await expect(notice(page)).toContainText("It was cut", slow)
  const second = await context.newPage()
  await open("/", second)
  await expect(notice(second)).toContainText("The update to 1.0.3 was taken back.")
  await expect(button(second, "Try again")).toBeVisible()
})

test("the section stays open for the answer to a check, also after the end of an update was read", async ({ context, open, page }) => {
  const world = await setUp(context)
  await open("/models")
  await section(page).getByRole("button", { name: "Update now" }).click()
  ended(world, "done", null, newer)
  await expect(section(page)).toContainText("Knowledge OS is updated to 1.0.3.", { timeout: 15_000 })
  await section(page).getByRole("button", { name: "Check now" }).click()
  await expect(section(page).getByRole("status")).toHaveText("Looking for a newer version. This can take a few minutes.")
  world.update = { ...world.update, looking: false, checkedAt: "2026-12-29T10:00:00.000Z" }
  await expect(section(page).getByRole("status")).toHaveText("There is no newer version.", slow)
  await expect(section(page).getByRole("status")).toBeVisible()
})

test("a notice comes to a page whose field keeps the cursor once nothing was typed for a minute", async ({ context, open, page }) => {
  const world = await setUp(context, { ready: null })
  await page.clock.install()
  await open("/search")
  const field = page.getByRole("main").getByRole("searchbox")
  await field.fill("invented words")
  world.update = { ...world.update, ready }
  await seenAgain(page)
  await expect(page.getByText(offer)).toHaveCount(0)
  await page.clock.fastForward(61_000)
  await seenAgain(page)
  await expect(notice(page)).toHaveText(offer)
  await expect(field).toBeFocused()
  await expect(field).toHaveValue("invented words")
})

test("a page with typed text is not loaded again by itself, whether a field holds it or a question that was not asked", async ({ context, open, page }) => {
  const world = await setUp(context, { ready: null })
  await open("/")
  await createType(page, "books")
  await openType(page, "books")
  await createObject(page, "Dune")
  await openObject(page, "Dune")
  world.update = { ...world.update, ready }
  await seenAgain(page)
  await button(page, "Update now").click()
  const name = page.getByLabel("Name", { exact: true })
  await name.fill("Dune Messiah")
  ended(world, "done", null, newer)
  // The page has to hear of the end while the name is typed. An answer that was on its way already says nothing of it, so wait for a question
  // that is asked from now on.
  const asked = await page.waitForRequest("**/operations/update", slow)
  await (await asked.response())?.finished()
  await expect(name).toHaveValue("Dune Messiah")
  await expect(name).toBeFocused()
  await name.press("Escape")
  await name.blur()
  await expect(notice(page)).toContainText("This page did not reload by itself, so that nothing you typed here is lost.", slow)

  const other = await context.newPage()
  world.update = { ...world.update, installed: former, ready, answer: null }
  await open("/search", other)
  await other.getByRole("main").getByRole("searchbox").fill("invented words")
  await button(other, "Update now").click()
  ended(world, "done", null, newer)
  await expect(notice(other)).toContainText("This page did not reload by itself", slow)
  await expect(other.getByRole("main").getByRole("searchbox")).toHaveValue("invented words")
  await other.getByRole("main").getByRole("searchbox").fill("")
  await button(other, "Reload").click()
  await expect(notice(other)).toHaveText("Knowledge OS is updated to 1.0.3.", slow)
})

test("a second tab says what goes on, and offers to reload without doing it", async ({ context, open, page }) => {
  const world = await setUp(context)
  await open("/")
  const second = await context.newPage()
  await open("/search", second)
  await expect(notice(second)).toHaveText(offer)
  await button(page, "Update now").click()
  await seenAgain(second)
  await expect(notice(second)).toHaveText("Starting the update…")
  ended(world, "done", null, newer)
  await expect(notice(page)).toHaveText("Knowledge OS is updated to 1.0.3.", { timeout: 15_000 })
  await expect(notice(second)).toHaveText("Knowledge OS is now version 1.0.3. Reload this page to use it.", slow)
  await button(second, "Reload").click()
  await expect(second.getByText("Knowledge OS is now version")).toHaveCount(0)
  await seenAgain(second)
  await expect(second.locator(".kos-main > div").getByRole("button", { name: "Reload" })).toHaveCount(0)
})

test("another tab in sight hears of a press at once, and both offer the next version later", async ({ context, open, page }) => {
  const world = await setUp(context)
  await open("/")
  const second = await context.newPage()
  await open("/search", second)
  await expect(notice(second)).toHaveText(offer)
  await button(page, "Later").click()
  await expect(second.getByText(offer)).toHaveCount(0)
  await open("/models")
  await section(page).getByRole("button", { name: "Update now" }).click()
  await expect(notice(second)).toHaveText("Starting the update…")
  ended(world, "done", null, newer)
  await expect(notice(page)).toHaveText("Knowledge OS is updated to 1.0.3.", { timeout: 15_000 })
  await expect(notice(second)).toHaveText("Knowledge OS is now version 1.0.3. Reload this page to use it.", slow)
  await button(second, "Reload").click()
  await expect(second.getByText("Knowledge OS is now version")).toHaveCount(0)
  await seenAgain(second)
  world.update = { ...world.update, ready: { ...ready, version: "1.0.4", commit: "c".repeat(40) } }
  for (const tab of [page, second]) {
    await seenAgain(tab)
    await expect(notice(tab)).toContainText("Knowledge OS 1.0.4 is ready.")
  }
})

test("Later hides this version in every tab, while the Models page keeps the offer, and a newer version shows again", async ({ context, open, page }) => {
  const world = await setUp(context)
  await open("/")
  const second = await context.newPage()
  await open("/", second)
  await expect(notice(second)).toHaveText(offer)
  await button(page, "Later").click()
  await expect(page.getByText(offer)).toHaveCount(0)
  await expect(second.getByText(offer)).toHaveCount(0)
  await open("/models")
  await expect(section(page)).toContainText(offer)
  await expect(section(page).getByRole("button")).toHaveText(["Update now", "Check now"])
  await expect(page.getByText(offer)).toHaveCount(1)
  world.update = { ...world.update, ready: { ...ready, version: "1.0.4", commit: "c".repeat(40) } }
  await seenAgain(page)
  await expect(notice(page)).toContainText("Knowledge OS 1.0.4 is ready.")
})

test("a refusal says why and can be tried again", async ({ context, open, page }) => {
  const world = await setUp(context)
  world.press = { status: 422, json: { reason: "graph_running" } }
  await open("/models")
  await section(page).getByRole("button", { name: "Update now" }).click()
  const words = "The graph is running, and the update would cut it. Wait until it has finished, then try again."
  await expect(section(page)).toContainText(words)
  await expect(notice(page)).toContainText(words)
  world.press = { status: 202, json: { id: "r1" } }
  await section(page).getByRole("button", { name: "Try again" }).click()
  await expect(notice(page)).toHaveText("Starting the update…")
  await expect(section(page)).toContainText("Starting the update…")
  await expect(section(page).getByRole("button", { name: "Check now" })).toHaveAttribute("aria-disabled", "true")
  ended(world, "refused", "a_code_from_later")
  await expect(section(page)).toContainText("The updater gave the code a_code_from_later.", slow)
})

test("Updates on the Models page looks for a newer version and says what it found", async ({ context, open, page }) => {
  const world = await setUp(context, { ready: null })
  await open("/models")
  await section(page).locator("summary").click()
  await expect(section(page)).toContainText("Knowledge OS 1.0.2 is installed.")
  await expect(section(page)).toContainText("There is no newer version.")
  const check = section(page).getByRole("button", { name: "Check now" })
  await check.click()
  await expect(section(page).getByRole("status")).toHaveText("Looking for a newer version. This can take a few minutes.")
  // One at a time: a second press does nothing, and the button keeps the focus.
  await expect(check).toBeFocused()
  await page.keyboard.press("Enter")
  expect(world.looks).toBe(1)
  world.update = { ...world.update, looking: false, failed: "offline" }
  await expect(section(page).getByRole("status")).toContainText("could not be reached. Check the network", slow)
  await expect(page.locator(".kos-main > div").getByText("could not be reached")).toHaveCount(1)
  await check.click()
  world.update = { ...world.update, looking: false, failed: null, ready }
  await expect(notice(page)).toHaveText(offer, slow)
})

test("the notice waits while the person types, and comes when they have left the field", async ({ context, open, page }) => {
  const world = await setUp(context, { ready: null })
  await open("/search")
  const field = page.getByRole("main").getByRole("searchbox")
  await field.click()
  await page.keyboard.type("invented wor")
  const before = await field.boundingBox()
  world.update = { ...world.update, ready }
  await seenAgain(page)
  await page.keyboard.type("ds")
  await expect(page.getByText(offer)).toHaveCount(0)
  await expect(field).toBeFocused()
  expect(await field.boundingBox()).toEqual(before)
  await field.blur()
  await expect(notice(page)).toHaveText(offer)
  await expect(field).toHaveValue("invented words")
})

test("both notices fit a small window and leave the page half of it", async ({ context, open, page }) => {
  await page.setViewportSize({ width: 640, height: 480 })
  await setUp(context)
  await page.route("**/configuration/models", async (route) => {
    const response = await route.fetch()
    const body = await response.json()
    Object.assign(body.health.backup, { source: "whole_store_copy", verifiedAt: "2026-01-02T03:30:00.000Z", capturedAt: "2026-01-02T03:30:00.000Z", freshnessReason: "copy_failed", reason: null,
      causeSince: null, ageMs: 3 * 86_400_000 + 1, freshness: "old", cause: "copy_failed", causeReason: "not_set_up", noticeDue: true, originalsMissing: 2 })
    await route.fulfill({ response, json: body })
  })
  await open("/")
  await expect(page.getByText(offer)).toBeVisible()
  await expect(page.getByText("The last copy of this library is 3 days old")).toBeAttached()
  await expect(button(page, "Update now")).toBeInViewport()
  const height = async (selector: string) => (await page.locator(selector).boundingBox())!.height
  expect(await height(".kos-bar + div")).toBeLessThanOrEqual(240)
  expect(await height(".kos-scroll")).toBeGreaterThan(150)
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true)
  await page.getByText("The last copy of this library is 3 days old").scrollIntoViewIfNeeded()
  await expect(page.getByText("The last copy of this library is 3 days old")).toBeInViewport()
})

test("an installation without an updater shows nothing and reports no error", async ({ context, open, page }) => {
  const errors: Array<string> = []
  page.on("console", (message) => { if (message.type() === "error") errors.push(message.text()) })
  await setUp(context, { available: false, reason: "not_set_up", installed: null, checkedAt: null, ready: null })
  const answered = page.waitForResponse("**/operations/update")
  await open("/models")
  await answered
  await expect(page.getByText("Workspace health", { exact: true })).toBeVisible()
  await expect(section(page)).toHaveCount(0)
  expect(errors).toEqual([])
})
