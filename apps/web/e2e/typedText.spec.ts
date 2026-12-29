// The browser asks before the page is left while a field or picker holds typed text that was not taken, and only then
// (docs/architecture.md, "Typing stays in the component").
import type { Page } from "@playwright/test"
import { expect, test } from "./fixtures.ts"
import { createObject, createType, openObject, openType, reload, sidebar } from "./steps.ts"

// Whether the browser would ask now, without leaving. It asks for a change that is on its way to the disk too, so a test that
// expects no question waits for that.
const wouldAsk = (page: Page) => () => page.evaluate(() => !window.dispatchEvent(new Event("beforeunload", { cancelable: true })))

test("a reload and closing the tab ask while a field or picker holds typed text, and not otherwise", async ({ open, page }) => {
  await open("/")
  await createType(page, "books")
  await openType(page, "books")
  // A refused text was not taken.
  const type = page.getByRole("heading", { level: 1 }).getByRole("textbox")
  await type.fill("x".repeat(101))
  await type.press("Enter")
  await expect(type).toHaveAttribute("aria-invalid", "true")
  expect(await wouldAsk(page)()).toBe(true)
  await type.press("Escape")
  await expect(type).toHaveValue("books")

  await createObject(page, "Dune")
  await openObject(page, "Dune")
  await expect.poll(wouldAsk(page)).toBe(false)

  const asked: Array<string> = []
  page.on("dialog", (dialog) => {
    asked.push(dialog.type())
    void dialog.dismiss()
  })
  const name = page.getByLabel("Name", { exact: true })
  await name.fill("Dune Messiah")
  void page.reload().catch(() => {})
  await expect.poll(() => asked).toEqual(["beforeunload"])
  await page.close({ runBeforeUnload: true })
  await expect.poll(() => asked).toEqual(["beforeunload", "beforeunload"])
  await expect(name).toHaveValue("Dune Messiah")

  // What the field held before, typed again; Escape; and the field left, which saves what was typed.
  await name.fill("Dune")
  expect(await wouldAsk(page)()).toBe(false)
  await name.fill("Dune Messiah")
  expect(await wouldAsk(page)()).toBe(true)
  await name.press("Escape")
  await expect(name).toHaveValue("Dune")
  await expect.poll(wouldAsk(page)).toBe(false)
  await name.fill("Children of Dune")
  await name.press("Tab")
  await expect.poll(wouldAsk(page)).toBe(false)

  await page.getByRole("button", { name: "Add a property to Children of Dune" }).click()
  const picker = page.getByRole("combobox", { name: "Name of the new property" })
  await expect(picker).toBeFocused()
  await expect.poll(wouldAsk(page)).toBe(false)
  await picker.fill("Author")
  expect(await wouldAsk(page)()).toBe(true)
  await picker.press("Escape")
  await expect(picker).toHaveCount(0)
  await expect.poll(wouldAsk(page)).toBe(false)

  await sidebar(page).getByRole("link", { name: "Search" }).click()
  await page.getByRole("searchbox", { name: "Search the notes" }).fill("a question")
  await expect.poll(wouldAsk(page)).toBe(false)
  await reload(page)
  expect(asked).toHaveLength(2)
})

test("a new workspace opens without a question, though its name was typed", async ({ open, page }) => {
  await open("/")
  await page.getByRole("button", { name: /^Workspace:/ }).click()
  await page.getByRole("menuitem", { name: "New workspace…" }).click()
  await page.getByLabel("Name", { exact: true }).fill("Second")
  expect(await wouldAsk(page)()).toBe(true)
  const asked: Array<string> = []
  page.on("dialog", (dialog) => {
    asked.push(dialog.type())
    void dialog.accept()
  })
  await page.getByRole("button", { name: "Create", exact: true }).click()
  await expect(page).toHaveURL(/\/w\/[a-z0-9-]+\/?$/)
  await expect(page.getByRole("button", { name: "Workspace: Second" })).toBeVisible({ timeout: 15_000 })

  // Going to another workspace leaves the field first, which saves what was typed.
  await createType(page, "books")
  await page.getByLabel("Name of #books").fill("novels")
  await page.getByRole("button", { name: "Workspace: Second" }).click()
  // LiveStore asks until the change is in the browser, for less than a tenth of a second: a person is slower, a test isn't.
  await expect.poll(wouldAsk(page)).toBe(false)
  await page.getByRole("menuitem", { name: "Knowledge OS", exact: true }).click()
  await expect(page.getByRole("button", { name: "Workspace: Knowledge OS" })).toBeVisible({ timeout: 15_000 })
  await page.goBack()
  await expect(page.getByLabel("Name of #novels")).toBeVisible({ timeout: 15_000 })
  expect(asked).toEqual([])
})
