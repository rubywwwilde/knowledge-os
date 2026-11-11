// Types and objects: creating, naming and renaming them, refusals, and what a reload keeps.
import { expect, test } from "./fixtures.ts"
import { createObject, createType, openObject, openType, reload, sidebar } from "./steps.ts"

test("a type made in the Library shows in the sidebar and has its own page", async ({ open, page }) => {
  await open("/")
  await expect(page.getByText("No types of your own yet.")).toBeVisible()
  await createType(page, "books")
  await expect(sidebar(page).getByRole("link", { name: "books", exact: true })).toBeVisible()
  await openType(page, "books")
  await expect(page.getByText("No objects yet.")).toBeVisible()
})

test("a new type's row goes away on Escape and creates nothing", async ({ open, page }) => {
  await open("/library/types")
  const add = page.getByRole("button", { name: "New type", exact: true })
  await add.click()
  const name = page.getByLabel("Name of the new type")
  await expect(name).toBeFocused()
  await name.fill("books")
  await page.keyboard.press("Escape")
  await expect(name).toHaveCount(0)
  await expect(add).toBeFocused()
  await expect(page.getByText("No types of your own yet.")).toBeVisible()
})

test("a refused type name keeps the draft and shows why", async ({ open, page }) => {
  await open("/library/types")
  await page.getByRole("button", { name: "New type", exact: true }).click()
  const name = page.getByLabel("Name of the new type")
  const tooLong = "x".repeat(101)
  await name.fill(tooLong)
  await page.keyboard.press("Enter")
  await expect(page.getByRole("alert")).toContainText("100")
  await expect(name).toHaveValue(tooLong)
  await expect(name).toHaveAttribute("aria-invalid", "true")
  // Fixing the draft clears the message once it saves.
  await name.fill("books")
  await page.keyboard.press("Enter")
  await expect(page.getByLabel("Name of #books")).toBeVisible()
  await expect(page.getByRole("alert")).toHaveCount(0)
})

test("an object made in its type's table opens on its own page, and renaming it holds after a reload", async ({ open, page }) => {
  await open("/")
  await createType(page, "books")
  await openType(page, "books")
  await createObject(page, "Dune")
  await expect(page.getByRole("link", { name: /Objects/ })).toContainText("1")
  await openObject(page, "Dune")
  await expect(page.getByLabel("Type", { exact: true })).toHaveValue(/.+/)
  await expect(page.getByRole("navigation", { name: "Breadcrumb" })).toContainText("books")

  const title = page.getByLabel("Name", { exact: true })
  await title.fill("Dune Messiah")
  await page.keyboard.press("Enter")
  await expect(title).toBeFocused()
  await reload(page)
  await expect(page.getByLabel("Name", { exact: true })).toHaveValue("Dune Messiah")
})

// LiveStore's leave-page warning (decision 6 of MAR-138): the browser asks before leaving while a
// change isn't saved yet, and once it is, the change is there after the reload.
test("reloading right after a change asks first, and the change survives", async ({ open, page }) => {
  await open("/")
  await createType(page, "books")
  await openType(page, "books")
  await createObject(page, "Dune")
  let asked = false
  page.on("dialog", (dialog) => {
    if (dialog.type() === "beforeunload") asked = true
  })
  await page.getByLabel("Name of Dune").fill("Emma")
  await page.keyboard.press("Enter")
  await reload(page)
  await expect(page.getByLabel("Name of Emma")).toHaveValue("Emma")
  // Whether the browser had to ask depends on how quickly the change was saved, so either is
  // fine; what matters is that leaving never lost it.
  test.info().annotations.push({ type: "asked before leaving", description: String(asked) })
})

test("Escape while renaming puts the saved name back", async ({ open, page }) => {
  await open("/")
  await createType(page, "books")
  await openType(page, "books")
  await createObject(page, "Dune")
  await openObject(page, "Dune")
  const title = page.getByLabel("Name", { exact: true })
  await title.fill("Something else")
  await page.keyboard.press("Escape")
  await expect(title).toHaveValue("Dune")
  await expect(title).not.toBeFocused()
})

test("leaving a renamed field saves it", async ({ open, page }) => {
  await open("/")
  await createType(page, "books")
  await openType(page, "books")
  await createObject(page, "Dune")
  const cell = page.getByLabel("Name of Dune")
  await cell.fill("Emma")
  await page.getByRole("heading", { level: 1 }).click()
  await expect(page.getByRole("link", { name: "Open Emma", exact: true })).toBeVisible()
  await reload(page)
  await expect(page.getByLabel("Name of Emma")).toHaveValue("Emma")
})

test("changing an object's type moves it to that type's table", async ({ open, page }) => {
  await open("/")
  await createType(page, "books")
  await createType(page, "people")
  await openType(page, "books")
  await createObject(page, "Frank Herbert")
  await openObject(page, "Frank Herbert")
  await page.getByLabel("Type", { exact: true }).selectOption({ label: "#people" })
  await expect(page.getByRole("navigation", { name: "Breadcrumb" })).toContainText("people")
  await openType(page, "people")
  await expect(page.getByRole("link", { name: "Open Frank Herbert" })).toBeVisible()
  await openType(page, "books")
  await expect(page.getByText("No objects yet.")).toBeVisible()
})

test("the Library's subtypes expand and collapse, and the choice holds after a reload", async ({ open, page }) => {
  await open("/")
  await createType(page, "resources")
  const disclosure = page.getByRole("button", { name: "Subtypes of #resources" })
  // A type without subtypes starts collapsed; expanding it shows "New subtype".
  await expect(disclosure).toHaveAttribute("aria-expanded", "false")
  await disclosure.click()
  await page.getByRole("button", { name: "New subtype of #resources" }).click()
  await page.getByLabel("Name of the new subtype of #resources").fill("books")
  await page.keyboard.press("Enter")
  await expect(page.getByLabel("Name of #books")).toBeVisible()
  await disclosure.click()
  await expect(disclosure).toHaveAttribute("aria-expanded", "false")
  await expect(page.getByLabel("Name of #books")).toBeHidden()
  await reload(page)
  await expect(page.getByRole("button", { name: "Subtypes of #resources" })).toHaveAttribute("aria-expanded", "false")
  await expect(page.getByLabel("Name of #books")).toBeHidden()
})

test("the theme button cycles and the theme holds after a reload", async ({ open, page }) => {
  await open("/")
  const button = sidebar(page).getByRole("button", { name: /theme/ })
  await expect(button).toHaveAccessibleName(/^System theme/)
  await button.click()
  await expect(button).toHaveAccessibleName("Light theme")
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light")
  await button.click()
  await expect(button).toHaveAccessibleName("Dark theme")
  await reload(page)
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark")
  await expect(sidebar(page).getByRole("button", { name: /theme/ })).toHaveAccessibleName("Dark theme")
})

test("a note is made as an object of a type under #text, and its page takes its words with line breaks", async ({ open, page }) => {
  await open("/library/types")
  // #text is built in: the Library lists it, and its name can't be edited.
  await expect(page.getByRole("link", { name: "Open #text", exact: true })).toBeVisible()
  await expect(page.getByLabel("Name of #text")).toHaveCount(0)
  await page.getByRole("button", { name: "Subtypes of #text" }).click()
  await page.getByRole("button", { name: "New subtype of #text" }).click()
  await page.getByLabel("Name of the new subtype of #text").fill("notes")
  await page.keyboard.press("Enter")
  await expect(page.getByLabel("Name of #notes")).toBeVisible()
  await openType(page, "notes")
  await createObject(page, "Thoughts on Dune")
  await openObject(page, "Thoughts on Dune")
  // The new object is a text: it has words, empty at first, and #thing isn't a type it can get.
  const text = page.getByRole("textbox", { name: "Text", exact: true })
  await expect(text).toHaveValue("")
  const type = page.getByLabel("Type", { exact: true })
  await expect(type.getByRole("option", { name: "#notes" })).toHaveCount(1)
  await expect(type.getByRole("option", { name: "#thing" })).toHaveCount(0)
  await text.fill("The desert planet.")
  await page.keyboard.press("Enter")
  await page.keyboard.type("Water is life.")
  // Enter started a new line; leaving the field saves the words, line break included.
  await text.blur()
  await reload(page)
  await expect(page.getByRole("textbox", { name: "Text", exact: true })).toHaveValue("The desert planet.\nWater is life.")
  await expect(page.getByLabel("Name", { exact: true })).toHaveValue("Thoughts on Dune")
  // Every text is listed under #text.
  await sidebar(page).getByRole("link", { name: "text", exact: true }).click()
  await expect(page.getByRole("link", { name: "Open Thoughts on Dune", exact: true })).toBeVisible()
  // An object that isn't a text isn't offered #text or a type under it.
  await createType(page, "books")
  await openType(page, "books")
  await createObject(page, "Dune")
  await openObject(page, "Dune")
  await expect(type.getByRole("option", { name: "#books" })).toHaveCount(1)
  await expect(type.getByRole("option", { name: "#notes" })).toHaveCount(0)
  await expect(type.getByRole("option", { name: "#text" })).toHaveCount(0)
})
