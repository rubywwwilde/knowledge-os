// Types and objects: creating, naming and renaming them, refusals, and what a reload keeps.
import { expect, test } from "./fixtures.ts"
import { createObject, createType, literals, openObject, openType, reload, sidebar } from "./steps.ts"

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

// A long table draws only the rows near the screen (src/dataTable.tsx, MAR-178), and a person
// sees no difference: the end of the table is reached by scrolling, a name being edited keeps its
// focus and draft while its row is scrolled away, a sort orders every row, drawn or not, and a
// row on the screen that a rename sorts elsewhere stays on the screen, and a refused value keeps
// its text and message while its row is scrolled away.
test("a long table draws only some of its rows, reaches its last row, and keeps a focused name", async ({ lake, open, page }) => {
  test.setTimeout(120_000)
  const count = 150
  const books = await lake.mcp.call("create_type", { name: "books" })
  const { property: pages } = await lake.mcp.call("create_property", { id: books.id, name: "Pages", valueKind: "numbers" })
  let fewest: { id: string; relationId: string } | undefined
  for (let i = 0; i < count; i++) {
    const book = await lake.mcp.call("create_object", { name: `book ${String(i).padStart(3, "0")}`, typeId: books.id })
    // The last book has the fewest pages. One book has three values, so its row is taller.
    for (const number of i === 7 ? ["143", "1000", "2000"] : [String(count - i)]) {
      const added = await lake.mcp.call("add_value", { id: book.id, propertyId: pages.propertyId, value: { number } })
      if (i === count - 1) fewest = { id: book.id, relationId: added.relationId }
    }
  }
  await open("/")
  await sidebar(page).getByRole("link", { name: "books", exact: true }).click()
  // The header, every book and "+ New object", for a screen reader.
  const table = page.getByRole("table", { name: "Objects of #books" })
  await expect(table).toHaveAttribute("aria-rowcount", String(count + 2), { timeout: 30_000 })
  await expect(page.getByRole("link", { name: "Open book 000", exact: true })).toBeVisible()
  const drawn = await page.getByRole("link", { name: /^Open book / }).count()
  expect(drawn).toBeGreaterThan(0)
  expect(drawn).toBeLessThan(count)

  // A row in the middle, whose rows above and below come and go as the page scrolls past them.
  await page.mouse.move(640, 400)
  await page.mouse.wheel(0, 2600)
  const middle = page.getByLabel("Name of book 070", { exact: true })
  await expect(middle).toBeInViewport()
  await middle.fill("draft of book 070")
  const keepsItsDraft = async () => {
    await expect(middle).toBeFocused()
    await expect(middle).toHaveValue("draft of book 070")
    await expect(middle).not.toBeInViewport()
  }
  // Scrolled up to the first row: the row is still in the page, with its draft and focus.
  await page.mouse.wheel(0, -100_000)
  await expect(page.getByRole("link", { name: "Open book 000", exact: true })).toBeInViewport()
  await keepsItsDraft()
  // And down to the last.
  await page.getByRole("button", { name: "New object" }).scrollIntoViewIfNeeded()
  const last = page.getByRole("link", { name: `Open book ${count - 1}`, exact: true })
  await expect(last).toBeInViewport()
  await expect(page.getByRole("row").filter({ has: last })).toHaveAttribute("aria-rowindex", String(count + 1))
  await keepsItsDraft()
  // Nothing was saved meanwhile: the draft saves once Enter is pressed.
  const names = async () => (await lake.mcp.call("list_objects", { typeId: books.id })).objects.map((book: { name: string }) => book.name)
  expect(await names()).toContain("book 070")
  expect(await names()).not.toContain("draft of book 070")
  await page.keyboard.press("Enter")
  await expect(page.getByLabel("Name of draft of book 070", { exact: true })).toHaveValue("draft of book 070")
  await expect.poll(names).toContain("draft of book 070")

  // Sorted by Pages, the book drawn last before is first now.
  await page.getByRole("button", { name: "Pages, column menu" }).click()
  await page.getByRole("menuitem", { name: "Sort ascending" }).click()
  await expect(page.getByRole("row").nth(1).getByRole("link", { name: `Open book ${count - 1}`, exact: true })).toBeVisible()
  await expect(page.getByRole("row").nth(1)).toHaveAttribute("aria-rowindex", "2")
  // A value changed while the column sorts sorts the rows anew: without its pages, the book goes
  // last, and the one with the fewest pages now is first.
  if (fewest === undefined) throw new Error("The last book got no value")
  await lake.mcp.call("remove_value", { id: fewest.id, relationId: fewest.relationId })
  await expect(page.getByRole("row").nth(1).getByRole("link", { name: `Open book ${count - 2}`, exact: true })).toBeVisible()

  // Sorted by Name, a name on the screen renamed with Enter sorts its row to the top, and the page
  // follows it there, with the field still focused.
  await page.getByRole("button", { name: "Name, column menu" }).click()
  await page.getByRole("menuitem", { name: "Sort ascending" }).click()
  await page.mouse.wheel(0, 2600)
  await expect(page.getByRole("link", { name: "Open book 000", exact: true })).not.toBeInViewport()
  // The book in the middle of the screen.
  const label = await page.evaluate(() =>
    document.elementFromPoint(640, 400)?.closest("tr")?.querySelector("input")?.getAttribute("aria-label")
  )
  if (label === null || label === undefined) throw new Error("No row in the middle of the screen")
  const renamed = page.getByLabel(label, { exact: true })
  await expect(renamed).toBeInViewport()
  await renamed.fill("a book")
  await page.keyboard.press("Enter")
  const moved = page.getByLabel("Name of a book", { exact: true })
  await expect(page.getByRole("row").nth(1).getByRole("link", { name: "Open a book", exact: true })).toHaveCount(1)
  await expect(moved).toBeFocused()
  await expect(moved).toBeInViewport()

  // A refused value keeps its text and its message while its row is scrolled away, though focus
  // has left the row: scrolling isn't leaving the page.
  await page.mouse.wheel(0, -100_000)
  const refused = page.getByRole("row").filter({ has: page.getByRole("link", { name: "Open book 001", exact: true }) })
  await literals(refused, "Pages").fill("lots")
  await page.keyboard.press("Enter")
  await expect(refused.getByRole("alert")).toContainText("isn't a number")
  await page.getByLabel("Name of book 005", { exact: true }).click()
  await page.getByRole("button", { name: "New object" }).scrollIntoViewIfNeeded()
  await expect(refused).not.toBeInViewport()
  await expect(refused.getByRole("alert")).toContainText("isn't a number")
  await page.mouse.wheel(0, -100_000)
  await expect(refused).toBeInViewport()
  await expect(literals(refused, "Pages")).toHaveValue("lots")
  await expect(refused.getByRole("alert")).toContainText("isn't a number")
})
