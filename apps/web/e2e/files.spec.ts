// Files: a file in the folder the server watches shows in the app, and its page shows the file
// itself where the browser can, and downloads its bytes (docs/model.md, "File").
import { mkdir, readFile, rename, rm, writeFile } from "node:fs/promises"
import { join } from "node:path"
import type { Page } from "@playwright/test"
import { expect, test } from "./fixtures.ts"
import { choices, createObject, createType, enterNewProperty, openObject, openType, row, sheet, sidebar, typePicker } from "./steps.ts"

test.use({ watch: true })

// The file's own rows, the first of its page's sheet.
const fileRows = (page: Page) => sheet(page).getByLabel("File", { exact: true })

// The file's content, a section of its own under the sheet.
const fileContent = (page: Page) => page.getByRole("region", { name: "Content" })

// A pass of the folder watch starts once the folder has been quiet for 2 seconds.
const afterAPass = { timeout: 15_000 }

// The words the Processing column can show: the closed list of states (src/processingWords.ts).
const aLabel = new RegExp(`^(${
  [
    "Queued",
    "Converting",
    "Enriching",
    "Waiting to enrich",
    "Ready",
    "Not enriched",
    "Partly read",
    "Reread failed",
    "New description failed",
    "Key refused",
    "Not read",
    "Not supported",
    "Not handed over",
    "Not watched",
    "Waiting for the server",
    "Pipeline starting",
    "Pipeline not running",
    "Can't tell now"
  ].join("|")
})$`)

// The file's page, reached through the sidebar once the folder watch has recorded the file.
const openFile = async (page: Page, name: string) => {
  await sidebar(page).getByRole("link", { name: "File", exact: true }).click()
  await expect(page.getByRole("link", { name: `Open ${name}`, exact: true })).toBeVisible(afterAPass)
  await openObject(page, name)
}

test("a file in the watched folder has a page with its path and version, and downloads its bytes", async ({ lake, open, page }) => {
  // The name as Finder writes it: decomposed (NFD), which the path and the download keep.
  const name = "Ёжик в тумане.md".normalize("NFD")
  expect(name).not.toBe(name.normalize("NFC"))
  // Not text: a NUL and a byte that is no UTF-8, which must come down as they are.
  const bytes = Buffer.from([0x23, 0x20, 0xd0, 0x81, 0x0a, 0x00, 0xff])
  await mkdir(join(lake.folder, "notes"))
  await writeFile(join(lake.folder, "notes", name), bytes)

  await open("/")
  await sidebar(page).getByRole("link", { name: "File", exact: true }).click()
  await expect(page.getByRole("link", { name: `Open ${name}`, exact: true })).toBeVisible(afterAPass)
  // #file takes no new objects from the app: files come from the folder.
  await expect(page.getByRole("button", { name: "New object" })).toHaveCount(0)
  await openObject(page, name)

  // The file's rows and "Add property" are one sheet.
  const facts = fileRows(page)
  await expect(sheet(page).getByRole("button", { name: `Add a property to ${name}` })).toBeVisible()
  // A text file is shown as written; the byte that is no UTF-8 shows as the replacement character.
  await expect(fileContent(page).getByLabel(`Preview of ${name}`)).toHaveText("# Ё\n\u0000\ufffd", { useInnerText: false })
  await expect(facts).toContainText(`notes/${name}`)
  await expect(facts).toContainText(`${bytes.length} bytes`)
  await expect(facts).toContainText("text/markdown")

  const download = async () => {
    const [got] = await Promise.all([page.waitForEvent("download"), page.getByRole("link", { name: "Download" }).click()])
    return { name: got.suggestedFilename(), bytes: await readFile(await got.path()) }
  }
  expect(await download()).toEqual({ name, bytes })

  // Deleted in the folder: the page says so, and the bytes still come down.
  await rm(join(lake.folder, "notes", name))
  await expect(facts).toContainText("Gone from the watched folder", afterAPass)
  expect(await download()).toEqual({ name, bytes })
})

// For now these columns aren't properties (MAR-204 makes them so).
test("#file's table shows each file's folder, path, size, media type and modification time, and sorts by size as a number", async ({ lake, open, page }) => {
  await mkdir(join(lake.folder, "notes"))
  await writeFile(join(lake.folder, "notes", "plan.md"), "# Plan\n")
  await writeFile(join(lake.folder, "big.txt"), "x".repeat(2000))
  const fileRow = (name: string) => page.getByRole("row").filter({ has: page.getByRole("link", { name: `Open ${name}`, exact: true }) })

  await open("/")
  await sidebar(page).getByRole("link", { name: "File", exact: true }).click()
  await expect(fileRow("big.txt")).toBeVisible(afterAPass)
  await expect(page.getByRole("columnheader")).toHaveText(["Name", "Processing", "Folder", "Path", "Same content", "Size", "Media type", "Modified", ""])
  // The name cell holds the name's field, whose value isn't its text; the Processing cell holds
  // whatever state the pipeline has reached, which no test here waits for; the last cell ends the row.
  await expect(fileRow("plan.md").getByRole("cell")).toHaveText(["", aLabel, "folder", "notes/plan.md", "", "7 bytes", "text/markdown", /\d/, ""])
  await expect(fileRow("big.txt").getByRole("cell")).toHaveText(["", aLabel, "folder", "big.txt", "", "2 kB", "text/plain", /\d/, ""])
  await expect(fileRow("big.txt").getByRole("link", { name: "Open folder", exact: true })).toBeVisible()

  // As text, "2 kB" would come before "7 bytes".
  await page.getByRole("button", { name: "Size, column menu" }).click()
  await page.getByRole("menuitem", { name: "Sort ascending" }).click()
  const paths = page.getByRole("cell").filter({ hasText: /^(notes\/plan\.md|big\.txt)$/ })
  await expect(paths).toHaveText(["notes/plan.md", "big.txt"])
  await page.getByRole("button", { name: "Size, column menu" }).click()
  await page.getByRole("menuitem", { name: "Sort descending" }).click()
  await expect(paths).toHaveText(["big.txt", "notes/plan.md"])
})

test("a file's page shows a picture, shows an HTML file as its source without running it, and only offers a file it can't show", async ({ lake, open, page }) => {
  // A PNG of one pixel.
  const png = Buffer.from(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==",
    "base64"
  )
  const html = "<script>document.title = 'the file ran'</script><b>bold</b>"
  await writeFile(join(lake.folder, "pixel.png"), png)
  await writeFile(join(lake.folder, "page.html"), html)
  await writeFile(join(lake.folder, "contract.docx"), "not really a document")
  const body = fileContent(page)

  await open("/")
  await openFile(page, "pixel.png")
  const picture = body.getByRole("img", { name: "Preview of pixel.png" })
  await expect(picture).toBeVisible()
  await expect.poll(() => picture.evaluate((img) => (img as HTMLImageElement).naturalWidth)).toBe(1)

  // The page's source as text: nothing in it is an element of the app's page, and its script
  // didn't run.
  await openFile(page, "page.html")
  await expect(body.getByLabel("Preview of page.html")).toHaveText(html)
  await expect(body.locator("b, script")).toHaveCount(0)
  expect(await page.title()).not.toBe("the file ran")

  await openFile(page, "contract.docx")
  await expect(body.getByRole("link", { name: "Download" })).toBeVisible()
  await expect(body.getByLabel("Preview of contract.docx")).toHaveCount(0)
  await expect(body).toContainText("This kind of file isn't shown here.")
})

test("files with the same content name each other on their pages and in the table, and follow a change, a move and the trash", async ({ lake, open, page, ports }) => {
  test.setTimeout(400_000)
  // A change in a folder shows after a pass, or a minute later when the system's notice of it was lost.
  const afterAChange = { timeout: 90_000 }
  const pdf = Buffer.from("%PDF-1.4\n% an invented contract\n")
  const watched = await fetch(`http://127.0.0.1:${ports.server}/folders`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ path: lake.archive })
  })
  expect(watched.ok).toBe(true)

  await open("/")
  await sidebar(page).getByRole("link", { name: "File", exact: true }).click()
  const [chooser] = await Promise.all([
    page.waitForEvent("filechooser"),
    page.getByRole("button", { name: "Upload file" }).click()
  ])
  await chooser.setFiles({ name: "contract.pdf", mimeType: "application/pdf", buffer: pdf })
  await expect(page.getByRole("link", { name: "Open contract.pdf", exact: true })).toBeVisible()
  await writeFile(join(lake.archive, "archived.pdf"), pdf)
  await writeFile(join(lake.folder, "noted.pdf"), pdf)
  // As many files with another content, whose names fall between the first ones.
  const second = ["b second.md", "d second.md", "z second.md"]
  for (const name of second) await writeFile(join(lake.folder, name), "# The second content")
  await writeFile(join(lake.folder, "alone.md"), "# Alone")
  await writeFile(join(lake.folder, "empty 1.md"), "")
  await writeFile(join(lake.folder, "empty 2.md"), "")

  // The table counts the other files that are here; an empty file has none.
  const cell = (name: string) =>
    page.getByRole("row").filter({ has: page.getByRole("link", { name: `Open ${name}`, exact: true }) }).getByRole("cell").nth(4)
  for (const name of ["contract.pdf", "archived.pdf", "noted.pdf", ...second]) await expect(cell(name)).toHaveText("2 other files", afterAChange)
  for (const name of ["alone.md", "empty 1.md", "empty 2.md"]) await expect(cell(name)).toHaveText("", afterAChange)
  // Sorted, the files of each content stand together at the top, whichever way.
  for (const way of ["Sort ascending", "Sort descending"]) {
    await page.getByRole("button", { name: "Same content, column menu" }).click()
    await page.getByRole("menuitem", { name: way }).click()
    const names = page.getByRole("row").getByRole("link", { name: /^Open (?!folder$|Archive$)/ })
    await expect.poll(async () =>
      (await names.evaluateAll((links) => links.map((link) => link.getAttribute("aria-label") ?? ""))).slice(0, 6)
        .map((name) => name.endsWith("second.md") ? "2" : name.endsWith(".pdf") ? "1" : "-").join("")
    ).toMatch(/^(111222|222111)$/)
  }

  // Each page names the other two, with a link and the folder; the upload has none.
  const others = fileRows(page).getByRole("listitem")
  await openObject(page, "contract.pdf")
  await expect(others).toHaveCount(2)
  await expect(others.filter({ hasText: "archived.pdf" })).toHaveText("archived.pdf · Archive · archived.pdf")
  await expect(others.filter({ hasText: "noted.pdf" })).toHaveText("noted.pdf · folder · noted.pdf")
  await others.getByRole("link", { name: "archived.pdf" }).click()
  await expect(others.filter({ hasText: "contract.pdf" })).toHaveText("contract.pdf")
  await expect(others).toHaveCount(2)

  // Changed in its folder: the page says nothing of the others any more, and with the bytes back it does again.
  await writeFile(join(lake.archive, "archived.pdf"), "other bytes")
  await expect(others).toHaveCount(0, afterAChange)
  await writeFile(join(lake.archive, "archived.pdf"), pdf)
  await expect(others).toHaveCount(2, afterAChange)

  // Moved to the other folder: one file here and one gone, which the page names and the table doesn't count.
  await others.getByRole("link", { name: "contract.pdf" }).click()
  await rename(join(lake.archive, "archived.pdf"), join(lake.folder, "moved.pdf"))
  await expect(others).toHaveCount(3, afterAChange)
  await expect(others.filter({ hasText: "archived.pdf" })).toHaveText("archived.pdf · Archive · archived.pdf · Gone from its folder", afterAChange)
  await expect(others.last()).toContainText("archived.pdf")

  // In the trash, a file has no page to open.
  const { objects } = await lake.mcp.call("list_objects", { typeId: "system:file" })
  const noted = (objects as Array<{ id: string; name: string }>).find((object) => object.name === "noted.pdf")!
  await lake.mcp.call("trash", { id: noted.id })
  await expect(others.last()).toHaveText("noted.pdf · folder · noted.pdf · In the trash")
  await expect(others.last().getByRole("link")).toHaveCount(0)
  await sidebar(page).getByRole("link", { name: "File", exact: true }).click()
  await expect(cell("contract.pdf")).toHaveText("1 other file")
  await expect(cell("moved.pdf")).toHaveText("1 other file")
  await expect(cell("archived.pdf")).toHaveText("2 other files")
  await lake.mcp.call("restore", { id: noted.id })
  await expect(cell("contract.pdf")).toHaveText("2 other files")
})

test("a page names five of a file's 300 copies and counts the rest", async ({ lake, open, page }) => {
  test.setTimeout(240_000)
  await mkdir(join(lake.folder, "copies"))
  await Promise.all(Array.from({ length: 300 }, (_, i) => writeFile(join(lake.folder, "copies", `copy ${String(i).padStart(3, "0")}.md`), "# The same")))
  await open("/")
  await sidebar(page).getByRole("link", { name: "File", exact: true }).click()
  const first = page.getByRole("row").nth(1)
  await expect(first.getByRole("cell").nth(4)).toHaveText("299 other files", { timeout: 120_000 })
  await first.getByRole("link", { name: /^Open copy/ }).click()
  const others = fileRows(page).getByRole("listitem")
  await expect(others).toHaveCount(6)
  await expect(others.last()).toHaveText("and 294 more")
})

test("a long file name shows whole in #file's table while the page has room for it", async ({ lake, open, page }) => {
  // Wider than the name column's own width, narrower than the page. All of `#file`'s columns are
  // wider than this window together, so the test hides all but Size: the page then has room, and
  // the name column takes it though Size comes after it.
  const name = "Notes from the meeting about the folder import, with every question asked.md"
  await writeFile(join(lake.folder, name), "# Notes")

  await open("/")
  await sidebar(page).getByRole("link", { name: "File", exact: true }).click()
  const tile = page.getByRole("link", { name: `Open ${name}`, exact: true })
  await expect(tile).toBeVisible(afterAPass)
  for (const column of ["Folder", "Path", "Same content", "Media type", "Modified", "Processing"]) {
    await page.getByRole("button", { name: `${column}, column menu` }).click()
    await page.getByRole("menuitem", { name: "Hide" }).click()
  }
  await expect(page.getByRole("columnheader")).toHaveText(["Name", "Size", ""])
  const shown = page.getByRole("row").filter({ has: tile }).locator("input, .kos-ref-name")
  await expect.poll(() => shown.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(true)
})

test("a file opened from far down #file's table opens at the top of its page", async ({ lake, open, page }) => {
  // Enough rows to scroll the low window below.
  const names = Array.from({ length: 20 }, (_, index) => `note ${String(index).padStart(2, "0")}.md`)
  await Promise.all(names.map((name) => writeFile(join(lake.folder, name), "# Note")))
  // A window lower than a file's page, so the browser can't bring the page to its top by having
  // it end above the place the table was scrolled to.
  await page.setViewportSize({ width: 1280, height: 400 })

  await open("/")
  await sidebar(page).getByRole("link", { name: "File", exact: true }).click()
  await expect(page.getByRole("link", { name: /^Open note \d\d\.md$/ })).toHaveCount(names.length, afterAPass)
  // The pages scroll in the main pane (src/Layout.tsx).
  const scrolled = () => page.locator(".kos-scroll").evaluate((element) => element.scrollTop)
  const last = page.getByRole("link", { name: /^Open note \d\d\.md$/ }).last()
  await last.scrollIntoViewIfNeeded()
  expect(await scrolled()).toBeGreaterThan(0)
  await last.click()
  await expect(page.getByRole("link", { name: "Download" })).toBeVisible()
  expect(await scrolled()).toBe(0)
})

test("a file named in Finder is found by its name typed on a keyboard", async ({ lake, open, page }) => {
  // Finder writes "Ё" and "й" as a letter and a combining mark (NFD); a keyboard types each as
  // one code point.
  const typed = "Ёжик в тумане, йога.md"
  const name = typed.normalize("NFD")
  expect(name).not.toBe(typed)
  await writeFile(join(lake.folder, name), "# Ёжик")

  await open("/")
  await sidebar(page).getByRole("link", { name: "File", exact: true }).click()
  await expect(page.getByRole("link", { name: `Open ${name}`, exact: true })).toBeVisible(afterAPass)
  await createType(page, "books")
  await openType(page, "books")
  await createObject(page, "Dune")
  await openObject(page, "Dune")
  // A property that takes any object.
  await enterNewProperty(page, "Dune", "Source")
  await expect(typePicker(page, "Source")).toBeFocused()
  await page.keyboard.press("Enter")
  await expect(page.getByRole("button", { name: "Add a value to Source" })).toBeFocused()
  await page.keyboard.press("Enter")

  const picker = page.getByRole("combobox", { name: "New value of Source" })
  await picker.fill("йога ёж")
  await expect(choices(page, "New value of Source")).toHaveText([new RegExp(`^${name}`), "Create “йога ёж”"])
  // The whole name typed is the file's name, so the file is marked and Enter takes it, not "Create".
  await picker.fill(typed)
  await expect(choices(page, "New value of Source").first()).toHaveAttribute("aria-selected", "true")
  await page.keyboard.press("Enter")
  await expect(row(page, "Source").getByRole("link", { name: `Open ${name}`, exact: true })).toBeVisible()
})
