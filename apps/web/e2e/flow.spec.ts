// How the app holds up in use: fast typing, navigation, several tabs, two browsers, and an
// agent working through MCP while the page is open.
import { expect, test } from "./fixtures.ts"
import {
  createObject,
  createType,
  literals,
  openObject,
  openType,
  propertyNames,
  reload,
  row,
  sidebar,
  typePicker,
  valuesOf
} from "./steps.ts"

// A save in the browser is synchronous (src/lake/runtime.ts), so every key is handled after the
// change before it. Before MAR-138 saves were asynchronous, and keys pressed while one ran went to
// a field that was about to go away.
test("properties typed and entered as fast as the keyboard goes all arrive, in order", async ({ open, page }) => {
  await open("/")
  await createType(page, "books")
  await openType(page, "books")
  await createObject(page, "Dune")
  await openObject(page, "Dune")
  const names = ["Author", "Published", "Pages", "Publisher", "Series"]
  for (const name of names) {
    await page.getByRole("button", { name: "Add a property to Dune" }).click()
    await page.keyboard.type(name)
    await page.keyboard.press("Enter")
    // Escape at once keeps #thing; it goes to the type picker as soon as it has focus.
    await page.keyboard.press("Escape")
  }
  await expect.poll(valuesOf(propertyNames(page))).toEqual(names)
  await expect(typePicker(page, "Series")).toHaveCount(0)
})

test("a value typed and entered at once is taken", async ({ open, page }) => {
  await open("/")
  await createType(page, "books")
  await openType(page, "books")
  await createObject(page, "Dune")
  await createObject(page, "Emma")
  await openObject(page, "Dune")
  await page.getByRole("button", { name: "Add a property to Dune" }).click()
  await page.keyboard.type("Sequel")
  await page.keyboard.press("Enter")
  await page.keyboard.press("Enter")
  await page.keyboard.press("Enter")
  await page.keyboard.type("Emma")
  await page.keyboard.press("Enter")
  await expect(row(page, "Sequel").getByRole("link", { name: "Emma" })).toBeVisible()
})

test("links, the breadcrumb and Back move between pages, and unknown addresses say so", async ({ open, page }) => {
  await open("/")
  await createType(page, "books")
  await openType(page, "books")
  await createObject(page, "Dune")
  await openObject(page, "Dune")
  const crumbs = page.getByRole("navigation", { name: "Breadcrumb" })
  await expect(crumbs.getByRole("listitem")).toHaveText(["Knowledge Lake", "books", "Dune"])
  await crumbs.getByRole("link", { name: "books" }).click()
  await expect(page.getByRole("link", { name: "Open Dune" })).toBeVisible()
  await page.goBack()
  await expect(page.getByLabel("Name", { exact: true })).toHaveValue("Dune")
  await crumbs.getByRole("link", { name: "Knowledge Lake" }).click()
  await expect(page.getByRole("heading", { name: "Knowledge Lake" })).toBeVisible()
  await page.getByRole("list").filter({ has: page.getByRole("link", { name: "books" }) }).getByRole("link", { name: "books" }).first().click()
  await expect(page.getByRole("heading", { level: 1 }).getByRole("textbox")).toHaveValue("books")

  await open("/types/nothing")
  await expect(page.getByText("There is no such type.")).toBeVisible()
  await open("/objects/nothing")
  await expect(page.getByText("There is no such object.")).toBeVisible()
  await open("/nowhere")
  await expect(page.getByText("There is no page here.")).toBeVisible()
  await open("/schema")
  await expect(page).toHaveURL(/\/library\/types$/)
})

// Playwright starts Chrome without the keeping of pages, so the browser's two events are made here. In WebKit and in an ordinary Chrome another
// address in the same tab, and Back, were tried by hand, alone and beside a second tab.
test("a page that the browser keeps for Back stops leading, and is loaded again when it is shown", async ({ context, open, page }) => {
  await open("/")
  await createType(page, "books")
  await reload(page)
  await expect(sidebar(page)).toContainText("books")
  await expect.poll(() => page.workers().length).toBe(1)
  const other = await context.newPage()
  await open("/", other)
  await expect(sidebar(other)).toContainText("books")
  expect(other.workers().length).toBe(0)
  const event = (name: string) =>
    page.evaluate((name) => void window.dispatchEvent(new PageTransitionEvent(name, { persisted: true })), name)
  await event("pagehide")
  await expect.poll(() => page.workers().length).toBe(0)
  // The other tab leads while the kept page is still there, and what is made in it is saved.
  await expect.poll(() => other.workers().length).toBe(1)
  await createType(other, "films")
  await reload(other)
  await expect(sidebar(other)).toContainText("films")
  await Promise.all([page.waitForEvent("load"), event("pageshow")])
  await expect(sidebar(page)).toContainText("films")
  await createType(page, "songs")
  await expect(sidebar(other)).toContainText("songs")
  await reload(page)
  await expect(sidebar(page)).toContainText("books")
  await expect(sidebar(page)).toContainText("songs")
})

test("a tab that waits to lead gives up its place when the browser keeps it for Back", async ({ context, open, page }) => {
  await open("/")
  const other = await context.newPage()
  await open("/", other)
  const waiting = () => page.evaluate(async () =>
    ((await navigator.locks.query()).pending ?? []).filter(({ name }) => name?.startsWith("livestore-tab-lock-")).length)
  await expect.poll(waiting).toBe(1)
  await other.evaluate(() => void window.dispatchEvent(new PageTransitionEvent("pagehide", { persisted: true })))
  await expect.poll(waiting).toBe(0)
  await createType(page, "books")
  await reload(page)
  await expect(sidebar(page)).toContainText("books")
})

test("a page that stays at opening says to close the other windows", async ({ context, open, page }) => {
  test.setTimeout(60_000)
  await open("/")
  const lock = await page.evaluate(async () =>
    (await navigator.locks.query()).held?.flatMap(({ name }) => name?.startsWith("livestore-tab-lock-") ? [name] : [])[0])
  // A page that leads and answers nobody, as a tab of an earlier version after an update.
  await page.goto("/llms.txt")
  await page.evaluate((name) => void navigator.locks.request(name!, () => new Promise(() => {})), lock)
  const other = await context.newPage()
  await other.goto("/")
  await expect(other.getByText("Opening the Knowledge Lake…")).toBeVisible()
  const hint = other.getByText("close every window and tab of Knowledge OS in this browser")
  await expect(hint).toHaveCount(0)
  await expect(hint).toBeVisible({ timeout: 30_000 })
  await page.close()
  await expect(hint).toHaveCount(0)
})

test("a browser without locks, as at a plain http address, says that the library can't open", async ({ page }) => {
  await page.addInitScript(() => Object.defineProperty(Navigator.prototype, "locks", { value: undefined }))
  await page.goto("/")
  await expect(page.getByText(/^Can't open the Knowledge Lake/)).toBeVisible({ timeout: 15_000 })
})

test("two tabs share the Lake but not what is being edited", async ({ context, open, page }) => {
  await open("/")
  await createType(page, "books")
  await openType(page, "books")
  await createObject(page, "Dune")
  await openObject(page, "Dune")
  const other = await context.newPage()
  await open(page.url(), other)
  await expect(other.getByLabel("Name", { exact: true })).toHaveValue("Dune")

  // A picker open in one tab is not open in the other.
  await page.getByRole("button", { name: "Add a property to Dune" }).click()
  await page.keyboard.type("Auth")
  await expect(other.getByRole("combobox", { name: "Name of the new property" })).toHaveCount(0)
  await page.keyboard.press("Enter")
  await expect(typePicker(page, "Auth")).toBeFocused()
  // The property itself shows in both; its type picker only where it was made.
  await expect.poll(valuesOf(propertyNames(other))).toEqual(["Auth"])
  await expect(typePicker(other, "Auth")).toHaveCount(0)
  await page.keyboard.press("Escape")

  // A rename in the other tab shows here.
  await other.getByLabel("Name", { exact: true }).fill("Dune Messiah")
  await other.keyboard.press("Enter")
  await expect(page.getByLabel("Name", { exact: true })).toHaveValue("Dune Messiah")
  await expect(sidebar(page).getByRole("link", { name: "books" })).toBeVisible()
})

test("two browsers sync through the server", async ({ browser, open, page }) => {
  await open("/")
  await createType(page, "books")
  const second = await browser.newContext()
  try {
    const elsewhere = await second.newPage()
    await open("/", elsewhere)
    await expect(sidebar(elsewhere).getByRole("link", { name: "books" })).toBeVisible({ timeout: 15_000 })
    await openType(elsewhere, "books")
    await createObject(elsewhere, "Dune")
    await openType(page, "books")
    await expect(page.getByRole("link", { name: "Open Dune" })).toBeVisible({ timeout: 15_000 })
  } finally {
    await second.close()
  }
})

// A new browser joining a Lake with a long history used to keep its own events unsent: it made
// the built-in objects before its first pull, and the push LiveStore's leader refused in that race
// stayed parked until another device changed something (packages/lake, LakeStore.ts, `builtIns`).
test("a new browser opening a Lake with a long history sends what it changes", async ({ lake, open, page }) => {
  test.setTimeout(90_000)
  const books = await lake.mcp.call("create_type", { name: "books" })
  for (let i = 0; i < 300; i++) await lake.mcp.call("create_object", { name: `object ${i}`, typeId: books.id })
  await open(`/types/${books.id}`)
  await expect(page.getByRole("link", { name: /^Objects/ })).toContainText("300", { timeout: 15_000 })
  await createObject(page, "Dune")
  await expect.poll(async () => (await lake.mcp.call("list_objects", { typeId: books.id })).objects.length, { timeout: 15_000 })
    .toBe(301)
})

test("what an agent makes through MCP shows in the open page, and the reverse", async ({ lake, open, page }) => {
  await open("/")
  const books = await lake.mcp.call("create_type", { name: "books" })
  await expect(sidebar(page).getByRole("link", { name: "books" })).toBeVisible({ timeout: 15_000 })
  const dune = await lake.mcp.call("create_object", { name: "Dune", typeId: books.id })
  await lake.mcp.call("create_property", { id: books.id, name: "Pages", valueKind: "numbers" })
  await openType(page, "books")
  await expect(page.getByRole("link", { name: "Open Dune" })).toBeVisible({ timeout: 15_000 })
  await expect(page.getByRole("columnheader", { name: /Pages/ })).toBeVisible()

  // Made in the page, read by the agent.
  await openObject(page, "Dune")
  await page.getByRole("button", { name: "Add a value to Pages" }).click()
  await page.keyboard.type("412")
  await page.keyboard.press("Enter")
  await expect(literals(page, "Pages")).toHaveValue("412")
  await expect.poll(async () => {
    const details = await lake.mcp.call("get_object", { id: dune.id })
    return details.properties.find((property: { name: string }) => property.name === "Pages")?.values.map((value: { object: { name: string } }) => value.object.name)
  }, { timeout: 15_000 }).toEqual(["412"])

  // An agent's refusal names what was wrong, and changes nothing in the page.
  const refusal = await lake.mcp.refusal("add_value", { id: dune.id, propertyId: "nothing", value: { number: "1" } })
  expect(refusal).toContain("nothing")
  await reload(page)
  await expect(literals(page, "Pages")).toHaveValue("412")
})
