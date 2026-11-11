// Values: picking an object, creating one on the spot, numbers and refusals, removing a value,
// and editing values in a type's table.
import type { Locator, Page } from "@playwright/test"
import { expect, test } from "./fixtures.ts"
import {
  choice,
  choices,
  createObject,
  createType,
  enterNewProperty,
  literals,
  openObject,
  openType,
  reload,
  row,
  typePicker,
  valuesOf
} from "./steps.ts"

// Types `books` and `people`, Frank Herbert in people, and Dune in books with the property Author
// for people; Dune's page is open.
const authorOfDune = async (page: Page, open: (path: string) => Promise<void>) => {
  await open("/")
  await createType(page, "books")
  await createType(page, "people")
  await openType(page, "people")
  await createObject(page, "Frank Herbert")
  await createObject(page, "Herbert Hoover")
  await openType(page, "books")
  await createObject(page, "Dune")
  await createObject(page, "Herbie")
  await openObject(page, "Dune")
  await enterNewProperty(page, "Dune", "Author")
  await typePicker(page, "Author").fill("people")
  await page.keyboard.press("Enter")
  await expect(page.getByRole("button", { name: "Add a value to Author" })).toBeFocused()
}

test("the value picker offers the expected type's objects first; Enter takes one and the picker stays for the next", async ({ open, page }) => {
  await authorOfDune(page, open)
  // "Empty", which goes once the field has a value.
  const add = page.getByRole("button", { name: "Add a value to Author", exact: true })
  await page.keyboard.press("Enter")
  const picker = page.getByRole("combobox", { name: "New value of Author" })
  await expect(picker).toBeFocused()
  await picker.fill("her")
  // People first (the expected type), then the rest, then Create.
  await expect(choices(page, "New value of Author")).toHaveText([/^Frank Herbert/, /^Herbert Hoover/, /^Herbie/, "Create “her”"])
  await picker.fill("her fr")
  await expect(choices(page, "New value of Author")).toHaveText([/^Frank Herbert/, "Create “her fr”"])
  // "her fr" isn't a name, so Create is marked; Up moves to Frank Herbert.
  await page.keyboard.press("ArrowUp")
  await page.keyboard.press("Enter")
  await expect(row(page, "Author").getByRole("link", { name: "Open Frank Herbert" })).toBeVisible()
  // The picker stays, empty, for the next value; Enter with nothing typed closes it.
  await expect(picker).toBeFocused()
  await expect(picker).toHaveValue("")
  await picker.fill("Herbert Hoover")
  await page.keyboard.press("Enter")
  await expect(row(page, "Author").getByRole("link", { name: "Open Herbert Hoover" })).toBeVisible()
  await expect(picker).toHaveValue("")
  await page.keyboard.press("Enter")
  await expect(picker).toHaveCount(0)
  await expect(add).toHaveCount(0)
  // Focus goes to the `+` of the value added last.
  await expect(page.getByRole("button", { name: "Add a value to Author after Herbert Hoover", exact: true })).toBeFocused()
  // A value's tile opens its page, where the partner property shows the value the other way round.
  await row(page, "Author").getByRole("link", { name: "Open Frank Herbert" }).click()
  await expect(page.getByLabel("Name", { exact: true })).toHaveValue("Frank Herbert")
  await expect(row(page, "Author of").getByRole("link", { name: "Open Dune" })).toBeVisible()
})

test("a card's open arrow appears over its name as well as its tile", async ({ open, page }) => {
  await authorOfDune(page, open)
  await page.keyboard.press("Enter")
  await page.getByRole("combobox", { name: "New value of Author" }).fill("Frank Herbert")
  await page.keyboard.press("Enter")
  await page.keyboard.press("Escape")

  const checkArrow = async (name: Locator, tile: Locator) => {
    const arrow = tile.locator(".kos-tile-open")
    const mark = tile.locator(".kos-tile > svg:not(.kos-tile-open)")
    await page.getByRole("heading", { level: 1 }).hover()
    await expect(arrow).toBeHidden()
    await expect(mark).toBeVisible()
    await name.hover()
    await expect(arrow).toBeVisible()
    await expect(mark).toBeHidden()
    await tile.hover()
    await expect(arrow).toBeVisible()
    await page.getByRole("heading", { level: 1 }).hover()
    await expect(arrow).toBeHidden()
    // The tile still shows its action when reached with the keyboard.
    await name.focus()
    await page.keyboard.press("Shift+Tab")
    await expect(tile).toBeFocused()
    await expect(arrow).toBeVisible()
    await name.focus()
    await expect(arrow).toBeHidden()
  }

  await checkArrow(
    row(page, "Author").getByRole("textbox", { name: "Name of Frank Herbert" }),
    row(page, "Author").getByRole("link", { name: "Open Frank Herbert" })
  )
  await openType(page, "books")
  await checkArrow(
    page.getByRole("textbox", { name: "Name of Dune", exact: true }),
    page.getByRole("link", { name: "Open Dune", exact: true })
  )
})

test("a value's name renames its object everywhere, unless it is in the trash", async ({ lake, open, page }) => {
  await authorOfDune(page, open)
  await page.keyboard.press("Enter")
  await page.getByRole("combobox", { name: "New value of Author" }).fill("Frank Herbert")
  await page.keyboard.press("Enter")
  await page.keyboard.press("Escape")
  const name = row(page, "Author").getByRole("textbox", { name: "Name of Frank Herbert" })
  await name.click()
  await name.fill("Frank P. Herbert")
  await page.keyboard.press("Enter")
  await expect(row(page, "Author").getByRole("textbox", { name: "Name of Frank P. Herbert" })).toBeFocused()
  await openType(page, "people")
  await expect(page.getByLabel("Name of Frank P. Herbert")).toHaveValue("Frank P. Herbert")
  // In the trash, the name is plain text and the tile opens nothing.
  // The server has the rename once it has synced.
  const herbertId = async (): Promise<string | undefined> => {
    const people = (await lake.mcp.call("list_types", {})).types.find((type: { name: string }) => type.name === "people")
    if (people === undefined) return undefined
    return (await lake.mcp.call("list_objects", { typeId: people.id })).objects
      .find((object: { name: string }) => object.name === "Frank P. Herbert")?.id
  }
  await expect.poll(herbertId, { timeout: 15_000 }).toBeDefined()
  await lake.mcp.call("trash", { id: await herbertId() })
  await openType(page, "books")
  await openObject(page, "Dune")
  await expect(row(page, "Author")).toContainText("In trash")
  await expect(row(page, "Author").getByRole("textbox", { name: "Name of Frank P. Herbert" })).toHaveCount(0)
  await expect(row(page, "Author").getByRole("link", { name: "Open Frank P. Herbert" })).toHaveCount(0)
})

test("Create in the value picker makes an object of the expected type", async ({ open, page }) => {
  await authorOfDune(page, open)
  await page.keyboard.press("Enter")
  await page.getByRole("combobox", { name: "New value of Author" }).fill("Brian Herbert")
  await expect(choice(page, "New value of Author", "Create “Brian Herbert”")).toHaveAttribute("aria-selected", "true")
  await page.keyboard.press("Enter")
  await expect(row(page, "Author").getByRole("link", { name: "Brian Herbert" })).toBeVisible()
  await openType(page, "people")
  await expect(page.getByRole("link", { name: "Open Brian Herbert" })).toBeVisible()
})

test("Create in the value picker of a property that expects a type under #text makes a note", async ({ open, page }) => {
  await open("/library/types")
  await page.getByRole("button", { name: "Subtypes of #text" }).click()
  await page.getByRole("button", { name: "New subtype of #text" }).click()
  await page.getByLabel("Name of the new subtype of #text").fill("notes")
  await page.keyboard.press("Enter")
  await expect(page.getByLabel("Name of #notes")).toBeVisible()
  await createType(page, "books")
  await openType(page, "books")
  await createObject(page, "Dune")
  await openObject(page, "Dune")
  await enterNewProperty(page, "Dune", "Remarks")
  await typePicker(page, "Remarks").fill("notes")
  await page.keyboard.press("Enter")
  await expect(page.getByRole("button", { name: "Add a value to Remarks" })).toBeFocused()
  await page.keyboard.press("Enter")
  await page.getByRole("combobox", { name: "New value of Remarks" }).fill("Thoughts on Dune")
  await page.keyboard.press("Enter")
  await row(page, "Remarks").getByRole("link", { name: "Open Thoughts on Dune" }).click()
  // The new object is a note as one made in the table of #notes: a text with that type, the name
  // typed and empty words.
  await expect(page.getByLabel("Name", { exact: true })).toHaveValue("Thoughts on Dune")
  await expect(page.getByRole("textbox", { name: "Text", exact: true })).toHaveValue("")
  const type = page.getByLabel("Type", { exact: true })
  await expect(type.getByRole("option", { name: "#notes" })).toHaveCount(1)
  await expect(type.getByRole("option", { name: "#thing" })).toHaveCount(0)
  await openType(page, "notes")
  await expect(page.getByRole("link", { name: "Open Thoughts on Dune", exact: true })).toBeVisible()
})

test("a value is removed with its button", async ({ open, page }) => {
  await authorOfDune(page, open)
  await page.keyboard.press("Enter")
  await page.getByRole("combobox", { name: "New value of Author" }).fill("Frank Herbert")
  await page.keyboard.press("Enter")
  await expect(row(page, "Author").getByRole("link", { name: "Frank Herbert" })).toBeVisible()
  await page.getByRole("button", { name: "Remove Frank Herbert from Author" }).click()
  await expect(row(page, "Author").getByRole("link", { name: "Frank Herbert" })).toHaveCount(0)
  await expect(row(page, "Author")).toContainText("Empty")
})

test("a number property takes numbers, refuses other text and keeps it", async ({ open, page }) => {
  await open("/")
  await createType(page, "books")
  await openType(page, "books")
  await createObject(page, "Dune")
  await openObject(page, "Dune")
  await enterNewProperty(page, "Dune", "Pages")
  await typePicker(page, "Pages").fill("number")
  await page.keyboard.press("Enter")
  await expect(page.getByRole("button", { name: "Add a value to Pages" })).toBeFocused()
  await page.keyboard.press("Enter")
  const picker = page.getByRole("combobox", { name: "New value of Pages" })
  await picker.fill("many")
  await page.keyboard.press("Enter")
  await expect(row(page, "Pages").getByRole("alert")).toContainText("isn't a number")
  await expect(picker).toHaveValue("many")
  await expect(picker).toBeFocused()
  await picker.fill("412")
  await expect(row(page, "Pages").getByRole("alert")).toHaveCount(0)
  await page.keyboard.press("Enter")
  await picker.fill("10")
  await page.keyboard.press("Enter")
  await page.keyboard.press("Escape")
  await expect.poll(valuesOf(literals(page, "Pages"))).toEqual(["412", "10"])
  await expect(page.getByRole("button", { name: "Add a value to Pages after 10", exact: true })).toBeFocused()
  // A number is edited in place: the one typed takes the old one's place, and text is refused.
  await literals(page, "Pages").first().fill("lots")
  await page.keyboard.press("Enter")
  await expect(row(page, "Pages").getByRole("alert")).toContainText("isn't a number")
  await literals(page, "Pages").first().fill("500")
  await page.keyboard.press("Enter")
  await expect.poll(valuesOf(literals(page, "Pages"))).toEqual(["500", "10"])
  await expect(literals(page, "Pages").first()).toBeFocused()
  await expect(row(page, "Pages").getByRole("alert")).toHaveCount(0)
})

test("a text property takes texts, kept as typed, and a text is edited in place", async ({ open, page }) => {
  const texts = (scope: Page) => scope.getByRole("textbox", { name: "Text of Description" })
  await open("/")
  await createType(page, "books")
  await openType(page, "books")
  await createObject(page, "Dune")
  await openObject(page, "Dune")
  await enterNewProperty(page, "Dune", "Description")
  await typePicker(page, "Description").fill("text")
  await page.keyboard.press("Enter")
  await expect(page.getByRole("button", { name: "Add a value to Description" })).toBeFocused()
  await page.keyboard.press("Enter")
  const picker = page.getByRole("combobox", { name: "New value of Description" })
  await picker.fill("A novel")
  await page.keyboard.press("Enter")
  await page.keyboard.press("Escape")
  await expect.poll(valuesOf(texts(page))).toEqual(["A novel"])
  // Edited in place, the text keeps its place and takes the words exactly as typed.
  await texts(page).first().fill("A novel about the desert")
  await page.keyboard.press("Enter")
  await expect.poll(valuesOf(texts(page))).toEqual(["A novel about the desert"])
  await expect(texts(page).first()).toBeFocused()
  // A text may be left with no words: it stays a value of the property.
  await texts(page).first().fill("")
  await page.keyboard.press("Enter")
  await expect(row(page, "Description").getByRole("alert")).toHaveCount(0)
  await reload(page)
  await expect.poll(valuesOf(texts(page))).toEqual([""])
})

test("a value's + adds right after it, and with Alt right before it", async ({ open, page }) => {
  await open("/")
  await createType(page, "books")
  await openType(page, "books")
  await createObject(page, "Dune")
  await openObject(page, "Dune")
  await enterNewProperty(page, "Dune", "Pages")
  await typePicker(page, "Pages").fill("number")
  await page.keyboard.press("Enter")
  await page.keyboard.press("Enter")
  const picker = page.getByRole("combobox", { name: "New value of Pages" })
  const enter = async (...numbers: ReadonlyArray<string>) => {
    for (const number of numbers) {
      await picker.fill(number)
      await page.keyboard.press("Enter")
      await expect(picker).toHaveValue("")
    }
    await page.keyboard.press("Escape")
  }
  const shown = valuesOf(literals(page, "Pages"))
  const plus = (value: string) => row(page, "Pages").getByRole("button", { name: `Add a value to Pages after ${value}`, exact: true })
  await enter("1", "3")
  await expect.poll(shown).toEqual(["1", "3"])

  // Under the pointer, a line shows its own `+`, and the last line's shows too.
  await literals(page, "Pages").first().hover()
  await expect(plus("1")).toHaveCSS("opacity", "1")
  await expect(plus("3")).toHaveCSS("opacity", "1")
  await literals(page, "Pages").last().hover()
  await expect(plus("1")).toHaveCSS("opacity", "0")

  // A click adds right after the value, and the next one after that.
  await plus("1").click()
  await enter("2", "2.5")
  await expect.poll(shown).toEqual(["1", "2", "2.5", "3"])
  await expect(plus("2.5")).toBeFocused()

  // While Alt is held, the `+` shows the add-above arrow, and a click adds right before.
  await literals(page, "Pages").first().hover()
  await expect(plus("1").locator(".kos-add-below")).toBeVisible()
  await expect(plus("1").locator(".kos-add-above")).toBeHidden()
  await page.keyboard.down("Alt")
  await expect(plus("1").locator(".kos-add-above")).toBeVisible()
  await expect(plus("1").locator(".kos-add-below")).toBeHidden()
  await plus("1").click({ modifiers: ["Alt"] })
  await page.keyboard.up("Alt")
  await expect(plus("1").locator(".kos-add-below")).toBeVisible()
  await enter("0")
  await expect.poll(shown).toEqual(["0", "1", "2", "2.5", "3"])

  // From the keyboard: Enter on a `+` adds after, Alt+Enter before.
  await plus("3").focus()
  await page.keyboard.press("Alt+Enter")
  await enter("2.9")
  await plus("0").focus()
  await page.keyboard.press("Enter")
  await enter("0.5")
  await expect.poll(shown).toEqual(["0", "0.5", "1", "2", "2.5", "2.9", "3"])
})

test("Escape and leaving close the value picker without a value", async ({ open, page }) => {
  await authorOfDune(page, open)
  const add = page.getByRole("button", { name: "Add a value to Author" })
  await page.keyboard.press("Enter")
  const picker = page.getByRole("combobox", { name: "New value of Author" })
  await picker.fill("Frank")
  await page.keyboard.press("Escape")
  await expect(picker).toHaveCount(0)
  await expect(add).toBeFocused()
  await add.click()
  await picker.fill("Frank")
  await page.getByRole("heading", { level: 1 }).click()
  await expect(picker).toHaveCount(0)
  await expect(row(page, "Author")).toContainText("Empty")
})

test("a value added in a type's table shows on the object's page", async ({ open, page }) => {
  await authorOfDune(page, open)
  await openType(page, "books")
  await page.getByRole("link", { name: "Settings" }).click()
  // Author is on Dune only; recording it on #books makes it a column.
  await page.getByRole("button", { name: "Add a property to #books" }).click()
  await page.getByRole("combobox", { name: "Name of the new property" }).fill("Author")
  await page.keyboard.press("Enter")
  await page.getByRole("link", { name: /^Objects/ }).click()
  const herbieRow = page.getByRole("row").filter({ has: page.getByRole("link", { name: "Open Herbie", exact: true }) })
  await herbieRow.getByRole("button", { name: "Add a value to Author" }).click()
  await page.getByRole("combobox", { name: "New value of Author" }).fill("Herbert Hoover")
  await page.keyboard.press("Enter")
  await page.keyboard.press("Escape")
  await expect(herbieRow.getByRole("link", { name: "Herbert Hoover" })).toBeVisible()
  await openObject(page, "Herbie")
  await expect(row(page, "Author").getByRole("link", { name: "Herbert Hoover" })).toBeVisible()
})

// A row is as tall as its field with the most values: a long name is cut rather than pushing the
// field's `+` onto a line of its own, and two values stand one under the other, from the top, with
// the `+` at the end of the last. An empty field's "Empty" is a control as tall as the name cell
// beside it, on the same line.
test("a type's table lists a field's values one per line and keeps the + on the last", async ({ open, page }) => {
  await authorOfDune(page, open)
  await openType(page, "books")
  await createObject(page, "Plain")
  await page.getByRole("link", { name: "Settings" }).click()
  await page.getByRole("button", { name: "Add a property to #books" }).click()
  await page.getByRole("combobox", { name: "Name of the new property" }).fill("Author")
  await page.keyboard.press("Enter")
  await page.getByRole("link", { name: /^Objects/ }).click()
  const rowOf = (name: string) =>
    page.getByRole("row").filter({ has: page.getByRole("link", { name: `Open ${name}`, exact: true }) })
  const addTo = async (object: string, value: string) => {
    await rowOf(object).getByRole("button", { name: "Add a value to Author" }).click()
    await page.getByRole("combobox", { name: "New value of Author" }).fill(value)
    await page.keyboard.press("Enter")
    await page.keyboard.press("Escape")
    await expect(rowOf(object).getByRole("link", { name: value })).toBeVisible()
  }
  const long = "The International Society of Twentieth Century Scholars"
  await addTo("Herbie", long)
  await addTo("Dune", "Frank Herbert")
  await addTo("Dune", "Herbert Hoover")
  const box = async (locator: Locator) => {
    const found = await locator.boundingBox()
    expect(found).not.toBeNull()
    return found!
  }
  const middle = (found: { y: number; height: number }) => found.y + found.height / 2
  const plain = await box(rowOf("Plain"))
  const herbie = await box(rowOf("Herbie"))
  const value = await box(rowOf("Herbie").getByRole("textbox", { name: `Name of ${long}` }))
  const add = await box(rowOf("Herbie").getByRole("button", { name: "Add a value to Author" }))
  expect(herbie.height).toBe(plain.height)
  expect(Math.abs(middle(add) - middle(value))).toBeLessThan(1)
  expect(add.x).toBeGreaterThanOrEqual(value.x + value.width)
  const dune = await box(rowOf("Dune"))
  const name = await box(rowOf("Dune").getByLabel("Name of Dune"))
  const first = await box(rowOf("Dune").getByRole("link", { name: "Frank Herbert" }))
  const second = await box(rowOf("Dune").getByRole("textbox", { name: "Name of Herbert Hoover" }))
  expect(second.y).toBeGreaterThan(first.y + first.height)
  expect(dune.height).toBeGreaterThan(plain.height)
  expect(Math.abs(middle(name) - middle(first))).toBeLessThan(1)
  // Each value's `+` is on its own line, after it.
  for (const [field, value] of [[first, "Frank Herbert"], [second, "Herbert Hoover"]] as const) {
    const plus = await box(rowOf("Dune").getByRole("button", { name: `Add a value to Author after ${value}`, exact: true }))
    expect(Math.abs(middle(plus) - middle(field))).toBeLessThan(1)
    expect(plus.x).toBeGreaterThanOrEqual(field.x + field.width)
  }
  const plainName = await box(rowOf("Plain").getByLabel("Name of Plain"))
  const empty = await box(rowOf("Plain").getByRole("button", { name: "Add a value to Author" }))
  expect(empty.height).toBe(plainName.height)
  expect(empty.y).toBe(plainName.y)
})
