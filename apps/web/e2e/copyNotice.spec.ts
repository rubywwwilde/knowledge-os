// The notice that the last copy of the library is too old (SPEC-357, AC-3): above every page, said once, and never in the way of typing.
// The server's answer is its own, with an invented age and cause in it.
import type { Page } from "@playwright/test"
import { expect, test } from "./fixtures.ts"

const answerWith = async (page: Page, backup: () => Record<string, unknown>) => {
  await page.route("**/configuration/models", async (route) => {
    const response = await route.fetch()
    const body = await response.json()
    Object.assign(body.health.backup, { source: "whole_store_copy", verifiedAt: "2026-01-02T03:30:00.000Z", capturedAt: "2026-01-02T03:30:00.000Z",
      freshnessReason: null, reason: null, causeSince: null }, backup())
    await route.fulfill({ response, json: body })
  })
}
const old = { ageMs: 3 * 86_400_000 + 1, freshness: "old", freshnessReason: "disk_away", cause: "disk_away", noticeDue: true, originalsMissing: 2 }
const fresh = { ageMs: 60_000, freshness: "current", cause: null, noticeDue: false }
// The page asks again when it is seen again.
const seenAgain = async (page: Page) => {
  const answered = page.waitForResponse("**/configuration/models")
  await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")))
  await answered
}

test("the notice stands above every page, is written once, and Storage and backup opens by itself", async ({ open, page }) => {
  let now: Record<string, unknown> = old
  await answerWith(page, () => now)
  await open("/")
  const notice = page.getByRole("status").filter({ hasText: "The last copy of this library is 3 days old: the backup disk wasn't connected when it was last looked for." })
  await expect(notice).toContainText("The last copy lacks 2 original files")
  await notice.evaluate((region) => {
    new MutationObserver(() => region.setAttribute("data-rewritten", "")).observe(region, { childList: true, characterData: true, subtree: true })
  })
  for (const name of ["Library", "Search", "Graph", "Models"]) {
    await page.getByRole("navigation", { name: "Sidebar" }).getByRole("link", { name }).click()
    await expect(notice).toBeVisible()
  }
  const section = page.locator("details").filter({ hasText: "Storage and backup" })
  await expect(section).toHaveAttribute("open", "")
  await expect(section).toContainText("snapshot age 3 d")
  await seenAgain(page)
  await expect(notice).not.toHaveAttribute("data-rewritten")
  now = fresh
  await page.getByRole("button", { name: "Refresh" }).click()
  await expect(notice).toHaveCount(0)
  await expect(section).not.toHaveAttribute("open")
})

test("the notice waits while the person types, and comes when they have left the field", async ({ open, page }) => {
  let now: Record<string, unknown> = fresh
  await answerWith(page, () => now)
  await open("/search")
  const field = page.getByRole("main").getByRole("textbox").or(page.getByRole("main").getByRole("searchbox")).first()
  await field.click()
  await page.keyboard.type("invented wor")
  const before = await field.boundingBox()
  now = old
  await seenAgain(page)
  await page.keyboard.type("ds")
  const notice = page.getByText("The last copy of this library is 3 days old")
  await expect(notice).toHaveCount(0)
  await expect(field).toBeFocused()
  await expect(field).toHaveValue("invented words")
  expect(await field.boundingBox()).toEqual(before)
  await field.blur()
  await expect(notice).toBeVisible()
  await expect(field).toHaveValue("invented words")
})
