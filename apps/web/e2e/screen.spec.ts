// The screen's state (docs/architecture.md, "Screen state"): what a tab has open lives in the
// tab's own document, so a reload keeps it and another tab, even a duplicated one, doesn't share
// it; the Library's expanded types are the browser's, in every tab at once; focus follows the
// state, and stays where the person is when the page moves under it.
import type { Page } from "@playwright/test"
import { expect, test } from "./fixtures.ts"
import {
  createObject,
  createType,
  enterNewProperty,
  literals,
  openObject,
  openType,
  propertyNames,
  row,
  typePicker,
  valuesOf
} from "./steps.ts"

// Dune in books, with the number property Pages, whose value picker is open and refused "many".
const refusedPages = async (page: Page, open: (path: string) => Promise<void>) => {
  await open("/")
  await createType(page, "books")
  await openType(page, "books")
  await createObject(page, "Dune")
  await openObject(page, "Dune")
  await enterNewProperty(page, "Dune", "Pages")
  await typePicker(page, "Pages").fill("number")
  await page.keyboard.press("Enter")
  await page.keyboard.press("Enter")
  await page.getByRole("combobox", { name: "New value of Pages" }).fill("many")
  await page.keyboard.press("Enter")
  await expect(row(page, "Pages").getByRole("alert")).toContainText("isn't a number")
}

const sessionKey = "knowledge-os-session"

test("a reload keeps an open picker with its refused text, and its focus", async ({ open, page }) => {
  await refusedPages(page, open)
  // The browser asks for the refused text, because closing the tab would lose it. The person reloads all the same, once
  // nothing else would ask: a change that isn't saved yet.
  await expect.poll(() =>
    page.evaluate(() => {
      const typed = document.querySelectorAll("[data-typed]")
      typed.forEach((field) => field.removeAttribute("data-typed"))
      const asks = !window.dispatchEvent(new Event("beforeunload", { cancelable: true }))
      typed.forEach((field) => field.setAttribute("data-typed", ""))
      return asks
    })
  ).toBe(false)
  let asked = 0
  page.once("dialog", (dialog) => {
    asked++
    void dialog.accept()
  })
  await page.reload()
  expect(asked).toBe(1)
  const picker = page.getByRole("combobox", { name: "New value of Pages" })
  await expect(picker).toHaveValue("many")
  await expect(picker).toBeFocused()
  await expect(row(page, "Pages").getByRole("alert")).toContainText("isn't a number")
  // It still works as a picker.
  await picker.fill("412")
  await page.keyboard.press("Enter")
  await expect(literals(page, "Pages")).toHaveValue("412")
  // It stays open, empty, for the next value.
  await expect(picker).toHaveValue("")
  await expect(picker).toBeFocused()
})

test("a duplicated tab starts with nothing open", async ({ context, open, page }) => {
  await refusedPages(page, open)
  // Duplicating a tab copies its sessionStorage, where the app keeps the tab's session ID.
  const session = await page.evaluate((key) => sessionStorage.getItem(key), sessionKey)
  expect(session).not.toBeNull()
  const duplicate = await context.newPage()
  await duplicate.addInitScript(({ key, id }) => {
    if (sessionStorage.getItem(key) === null) sessionStorage.setItem(key, id)
  }, { key: sessionKey, id: session! })
  await open(page.url(), duplicate)
  await expect(duplicate.getByLabel("Name", { exact: true })).toHaveValue("Dune")
  expect(await duplicate.evaluate((key) => sessionStorage.getItem(key), sessionKey)).not.toBe(session)
  await expect(duplicate.getByRole("combobox", { name: "New value of Pages" })).toHaveCount(0)
  await expect(duplicate.getByRole("button", { name: "Add a value to Pages" })).toBeVisible()
  // The original keeps its picker.
  await expect(page.getByRole("combobox", { name: "New value of Pages" })).toHaveValue("many")
})

test("a picker left by going back is closed when the page comes back, and a typed name is saved", async ({ open, page }) => {
  await open("/")
  await createType(page, "books")
  await openType(page, "books")
  await createObject(page, "Dune")
  await openObject(page, "Dune")
  // A name typed and not entered, then a picker opened by keyboard elsewhere on the page.
  await page.getByLabel("Name", { exact: true }).fill("Dune Messiah")
  await page.getByRole("button", { name: "Add a property to Dune" }).focus()
  await expect(page.getByLabel("Name", { exact: true })).toHaveValue("Dune Messiah")
  await page.keyboard.press("Enter")
  await expect(page.getByRole("combobox", { name: "Name of the new property" })).toBeFocused()
  await page.goBack()
  await expect(page.getByRole("link", { name: "Open Dune Messiah" })).toBeVisible()
  await page.goForward()
  await expect(page.getByLabel("Name", { exact: true })).toHaveValue("Dune Messiah")
  await expect(page.getByRole("combobox", { name: "Name of the new property" })).toHaveCount(0)
})

test("the Library's expanded types show in every tab at once", async ({ context, open, page }) => {
  await open("/")
  await createType(page, "resources")
  const other = await context.newPage()
  await open("/library/types", other)
  const here = page.getByRole("button", { name: "Subtypes of #resources" })
  const there = other.getByRole("button", { name: "Subtypes of #resources" })
  await expect(there).toHaveAttribute("aria-expanded", "false")
  await here.click()
  await expect(there).toHaveAttribute("aria-expanded", "true")
  await there.click()
  await expect(here).toHaveAttribute("aria-expanded", "false")
})

test("Enter on a rename that moves its row keeps focus in the field", async ({ open, page }) => {
  await open("/")
  await createType(page, "alpha")
  await createType(page, "beta")
  // The Library sorts types by name, so "zeta" moves below "beta".
  await page.getByLabel("Name of #alpha").fill("zeta")
  await page.keyboard.press("Enter")
  await expect(page.getByLabel("Name of #zeta")).toBeFocused()
  await expect.poll(valuesOf(page.getByRole("textbox", { name: /^Name of #/ }))).toEqual(["beta", "zeta"])
  // Typing goes on in the same field.
  await page.keyboard.type("s")
  await page.keyboard.press("Enter")
  await expect(page.getByLabel("Name of #zetas")).toBeFocused()
})

test("a property added from elsewhere doesn't save or drop a name being typed", async ({ lake, open, page }) => {
  await open("/")
  await createType(page, "books")
  await openType(page, "books")
  await createObject(page, "Dune")
  await openObject(page, "Dune")
  await enterNewProperty(page, "Dune", "Author")
  await page.keyboard.press("Escape")
  // The server has Author before the agent adds Pages, so Pages goes after it there too.
  const duneId = new URL(page.url()).pathname.split("/").at(-1)!
  const extraNames = async () =>
    (await lake.mcp.call("get_object", { id: duneId })).extraProperties.map((property: { name: string }) => property.name)
  // Dune reaches the server a moment after the page has it, and until then the server refuses
  // to give it. A throw would end `expect.poll` at once, so a refusal reads as nothing yet.
  await expect.poll(() => extraNames().catch(() => undefined)).toEqual(["Author"])
  const name = row(page, "Author").getByRole("textbox", { name: "Property name" })
  await name.fill("Auth")
  // An agent gives Dune another property while the name is being typed.
  await lake.mcp.call("create_property", { id: duneId, name: "Pages", valueKind: "numbers" })
  await expect.poll(valuesOf(propertyNames(page))).toEqual(["Auth", "Pages"])
  await expect(page.getByRole("textbox", { name: "Property name" }).first()).toBeFocused()
  // Nothing was saved: the server still has Author.
  expect(await extraNames()).toEqual(["Author", "Pages"])
  // Enter saves it.
  await page.keyboard.press("Enter")
  await expect.poll(extraNames).toEqual(["Auth", "Pages"])
})

test("Escape in a new object's row takes it away and gives focus back to New object", async ({ open, page }) => {
  await open("/")
  await createType(page, "books")
  await openType(page, "books")
  await page.getByRole("button", { name: "New object" }).click()
  await expect(page.getByLabel("Name of the new object")).toBeFocused()
  await page.keyboard.type("Du")
  await page.keyboard.press("Escape")
  await expect(page.getByLabel("Name of the new object")).toHaveCount(0)
  await expect(page.getByRole("button", { name: "New object" })).toBeFocused()
  await expect(page.getByText("No objects yet.")).toBeVisible()
})
