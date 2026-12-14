// Properties: creating one on an object's page or a type's Settings, taking one that exists, its
// type picker, and where focus goes after each step.
import { expect, test } from "./fixtures.ts"
import { choice, choices, createObject, createType, enterNewProperty, openObject, openType, propertyNames, row, sheet, typePicker, valuesOf } from "./steps.ts"

// A type `books` with the object Dune, whose page is open.
const onDune = async (page: import("@playwright/test").Page, open: (path: string) => Promise<void>) => {
  await open("/")
  await createType(page, "books")
  await openType(page, "books")
  await createObject(page, "Dune")
  await openObject(page, "Dune")
}

test("Enter on 'Create' makes the property and opens its type picker in its row", async ({ open, page }) => {
  await onDune(page, open)
  await enterNewProperty(page, "Dune", "Author")
  const picker = typePicker(page, "Author")
  await expect(picker).toBeFocused()
  await expect.poll(valuesOf(propertyNames(page))).toEqual(["Author"])
  // The list holds every type a property can have, the current one (#thing) marked.
  await expect(choice(page, "Type of Author", "#Thing")).toHaveAttribute("aria-selected", "true")
  await expect(choices(page, "Type of Author")).toHaveText(["#Thing", "#books", "#Text", "#Date", "#Number"])
  // The new property's name row is gone; the property's own row took its place.
  await expect(page.getByRole("combobox", { name: "Name of the new property" })).toHaveCount(0)
})

test("taking a type in the picker sets it, and focus goes to the property's first value", async ({ open, page }) => {
  await onDune(page, open)
  await createType(page, "people")
  await openType(page, "books")
  await openObject(page, "Dune")
  await enterNewProperty(page, "Dune", "Author")
  await typePicker(page, "Author").fill("peo")
  await page.keyboard.press("Enter")
  await expect(typePicker(page, "Author")).toHaveCount(0)
  await expect(page.getByRole("button", { name: "Add a value to Author" })).toBeFocused()
  // Opened again from its icon, the picker marks the type it has now.
  await page.getByRole("button", { name: "Change the type of Author" }).click()
  await expect(choice(page, "Type of Author", "#people")).toHaveAttribute("aria-selected", "true")
})

test("Escape in the new property's type picker keeps #thing and returns focus to its first value", async ({ open, page }) => {
  await onDune(page, open)
  await enterNewProperty(page, "Dune", "Author")
  await expect(typePicker(page, "Author")).toBeFocused()
  await page.keyboard.press("Escape")
  await expect(typePicker(page, "Author")).toHaveCount(0)
  await expect(page.getByRole("button", { name: "Add a value to Author" })).toBeFocused()
  await expect(row(page, "Author")).toContainText("Empty")
})

test("'Create “#…”' in the type picker makes a top-level type and sets it", async ({ open, page }) => {
  await onDune(page, open)
  await enterNewProperty(page, "Dune", "Author")
  await typePicker(page, "Author").fill("people")
  await expect(choice(page, "Type of Author", "Create “#people”")).toBeVisible()
  await page.keyboard.press("ArrowDown")
  await expect(choice(page, "Type of Author", "Create “#people”")).toHaveAttribute("aria-selected", "true")
  await page.keyboard.press("Enter")
  await expect(typePicker(page, "Author")).toHaveCount(0)
  await expect(page.getByRole("navigation", { name: "Sidebar" }).getByRole("link", { name: "people", exact: true })).toBeVisible()
  // The picker opened from the property's icon later marks the type it has now.
  await page.getByRole("button", { name: "Change the type of Author" }).click()
  await expect(choice(page, "Type of Author", "#people")).toHaveAttribute("aria-selected", "true")
  await page.keyboard.press("Escape")
  await expect(page.getByRole("button", { name: "Change the type of Author" })).toBeFocused()
})

test("a refused new type in the type picker shows why and keeps the text", async ({ open, page }) => {
  await onDune(page, open)
  await enterNewProperty(page, "Dune", "Author")
  const tooLong = "p".repeat(101)
  await typePicker(page, "Author").fill(tooLong)
  await choices(page, "Type of Author").filter({ hasText: /^Create/ }).click()
  await expect(sheet(page).getByRole("alert")).toContainText("100")
  await expect(typePicker(page, "Author")).toHaveValue(tooLong)
  // Typing again clears the message.
  await typePicker(page, "Author").press("Backspace")
  await expect(sheet(page).getByRole("alert")).toHaveCount(0)
})

test("Escape or leaving a new property's name takes the row away and creates nothing", async ({ open, page }) => {
  await onDune(page, open)
  const add = page.getByRole("button", { name: "Add a property to Dune" })
  await add.click()
  const name = page.getByRole("combobox", { name: "Name of the new property" })
  await name.fill("Author")
  await page.keyboard.press("Escape")
  await expect(name).toHaveCount(0)
  await expect(add).toBeFocused()
  await add.click()
  await name.fill("Author")
  await page.getByRole("heading", { level: 1 }).click()
  await expect(name).toHaveCount(0)
  await expect(propertyNames(page)).toHaveCount(0)
})

test("typing a property's name offers the one that exists; taking it adds it and focuses its first value", async ({ open, page }) => {
  await onDune(page, open)
  await enterNewProperty(page, "Dune", "Author")
  await page.keyboard.press("Escape")
  await openType(page, "books")
  await createObject(page, "Emma")
  await openObject(page, "Emma")
  await page.getByRole("button", { name: "Add a property to Emma" }).click()
  await page.getByRole("combobox", { name: "Name of the new property" }).fill("auth")
  // The one that exists comes first, with the Create choice last and marked, since "auth" isn't
  // its name.
  const offered = choices(page, "Name of the new property")
  await expect(offered).toHaveText([/^Author/, /^Author of/, "Create “auth”"])
  await expect(choice(page, "Name of the new property", "Create “auth”")).toHaveAttribute("aria-selected", "true")
  await page.getByRole("combobox", { name: "Name of the new property" }).fill("author")
  await expect(offered.first()).toHaveAttribute("aria-selected", "true")
  await page.keyboard.press("Enter")
  await expect.poll(valuesOf(propertyNames(page))).toEqual(["Author"])
  await expect(page.getByRole("button", { name: "Add a value to Author" })).toBeFocused()
  await expect(typePicker(page, "Author")).toHaveCount(0)
})

test("renaming a property renames it on every object", async ({ open, page }) => {
  await onDune(page, open)
  await enterNewProperty(page, "Dune", "Author")
  await page.keyboard.press("Escape")
  const name = page.getByRole("textbox", { name: "Property name" })
  await name.fill("Writer")
  await page.keyboard.press("Enter")
  await openType(page, "books")
  await createObject(page, "Emma")
  await openObject(page, "Emma")
  await page.getByRole("button", { name: "Add a property to Emma" }).click()
  await page.getByRole("combobox", { name: "Name of the new property" }).fill("Wri")
  await expect(choices(page, "Name of the new property").first()).toContainText("Writer")
})

test("a property added on a type's Settings shows on its objects and as a column", async ({ open, page }) => {
  await open("/")
  await createType(page, "books")
  await openType(page, "books")
  await createObject(page, "Dune")
  await page.getByRole("link", { name: "Settings" }).click()
  await enterNewProperty(page, "#books", "Published")
  await typePicker(page, "Published").fill("date")
  await page.keyboard.press("Enter")
  const card = page.getByRole("listitem", { name: "Properties of #books" })
  await expect.poll(valuesOf(card.getByRole("textbox", { name: "Property name" }))).toEqual(["Published"])
  await expect(card).toContainText("Date")
  await page.getByRole("link", { name: /^Objects/ }).click()
  await expect(page.getByRole("columnheader", { name: /Published/ })).toBeVisible()
  await openObject(page, "Dune")
  await expect.poll(valuesOf(propertyNames(page))).toEqual(["Published"])
  // Taking it off the type takes it off the object.
  await openType(page, "books")
  await page.getByRole("link", { name: "Settings" }).click()
  await page.getByRole("button", { name: "Remove the property Published from #books" }).click()
  await expect(card.getByRole("textbox", { name: "Property name" })).toHaveCount(0)
  await page.getByRole("link", { name: /^Objects/ }).click()
  await expect(page.getByRole("columnheader", { name: /Published/ })).toHaveCount(0)
})
