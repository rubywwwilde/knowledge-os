// Folders: a folder on the server's disk is added in the app, and its files show (docs/model.md,
// "Folder" and "Folder watch").
import { mkdir, realpath, rm, writeFile } from "node:fs/promises"
import { dirname, join } from "node:path"
import type { Page } from "@playwright/test"
import { expect, test } from "./fixtures.ts"
import { openObject, reload, sidebar } from "./steps.ts"

// A pass of the folder watch records a file once nothing has written to it for 5 seconds.
const afterAPass = { timeout: 20_000 }

const folderType = (page: Page) => sidebar(page).getByRole("link", { name: "Folder", exact: true })

const fileType = (page: Page) => sidebar(page).getByRole("link", { name: "File", exact: true })

test("a folder picked in the app is watched: it shows at once, its files after a pass, and a file written later too", async ({ lake, open, page }) => {
  // The path as the file system spells it, which the server shows.
  const archive = await realpath(lake.archive)
  await mkdir(join(archive, "letters"))
  await writeFile(join(archive, "letters", "Paul.md"), "Dear Paul")
  // A name wider than the browser's window.
  const long = "A folder with a very long name ".repeat(7).trim()
  await mkdir(join(archive, long))

  await open("/")
  await folderType(page).click()
  await expect(page.getByText("No folders yet.")).toBeVisible()
  await page.getByRole("button", { name: "Add folder" }).click()
  const window = page.getByRole("dialog", { name: "Add a folder" })
  const path = window.getByRole("textbox", { name: "Path of the folder" })
  // It opens in a folder of the server's disk, with that folder's path in the field. That
  // folder isn't a choice yet: nothing is watched until the person picks one.
  await expect(path).not.toHaveValue("")
  await expect(window.getByRole("button", { name: "Watch a folder" })).toBeDisabled()

  // A path typed or pasted opens that folder; a folder in the list opens on a click.
  await path.fill(dirname(archive))
  await path.press("Enter")
  const inside = window.getByRole("group", { name: `Folders in ${dirname(archive)}` })
  await expect(inside.getByRole("button")).toHaveText(["Archive", "data", "folder"])
  const place = await window.boundingBox()
  await inside.getByRole("button", { name: "Archive" }).click()
  await expect(path).toHaveValue(archive)
  await expect(window.getByRole("group").getByRole("button")).toHaveText([long, "letters"])
  // The window stays where it was, as wide as it was, though a name in the list doesn't fit it.
  const now = await window.boundingBox()
  expect([now?.x, now?.width]).toEqual([place?.x, place?.width])

  // What can't be watched is refused in the window, with the reason.
  await path.fill(join(archive, "letters", "Paul.md"))
  await window.getByRole("button", { name: "Watch “Paul.md”" }).click()
  await expect(window.getByRole("alert")).toHaveText(`The server can't watch ${join(archive, "letters", "Paul.md")}. It isn't a folder.`)

  await path.fill(archive)
  await window.getByRole("button", { name: "Watch “Archive”" }).click()
  await expect(window).toHaveCount(0)
  // The folder is there at once, and its files after a pass.
  await expect(page.getByRole("link", { name: "Open Archive", exact: true })).toBeVisible()
  await fileType(page).click()
  await expect(page.getByRole("link", { name: "Open Paul.md", exact: true })).toBeVisible(afterAPass)

  // The server goes on watching: a file written later is taken in too.
  await writeFile(join(archive, "letters", "Chani.md"), "Dear Chani")
  await expect(page.getByRole("link", { name: "Open Chani.md", exact: true })).toBeVisible(afterAPass)
})

test.describe("with a folder watched already", () => {
  test.use({ watch: true })

  test("two folders are watched side by side, and the same path in each is a file of its own", async ({ lake, open, page }) => {
    await writeFile(join(lake.folder, "a.md"), "in the first folder")
    await writeFile(join(lake.archive, "a.md"), "in the archive")

    await open("/")
    await fileType(page).click()
    await expect(page.getByRole("link", { name: "Open a.md", exact: true })).toHaveCount(1, afterAPass)
    await folderType(page).click()
    await page.getByRole("button", { name: "Add folder" }).click()
    const window = page.getByRole("dialog", { name: "Add a folder" })
    const path = window.getByRole("textbox", { name: "Path of the folder" })
    // Once the window has opened its first folder: its path arriving while the test types would
    // take the place of what the test selected to type over.
    await expect(path).not.toHaveValue("")
    await path.fill(lake.archive)
    await window.getByRole("button", { name: "Watch “Archive”" }).click()
    await expect(page.getByRole("link", { name: /^Open (folder|Archive)$/ })).toHaveCount(2)
    await fileType(page).click()
    await expect(page.getByRole("link", { name: "Open a.md", exact: true })).toHaveCount(2, afterAPass)
  })

  // A folder's Table tab is the table of objects, so it draws only the rows near the screen too
  // (src/dataTable.tsx), and the last file is reached by scrolling.
  test("a folder's Table tab with many files draws only some of them, and reaches the last", async ({ lake, open, page }) => {
    test.setTimeout(150_000)
    // More files than the table draws at once, and few enough to show in time on a slow machine:
    // on CI the Table tab's count rose by about 4 files a second, and 150 hadn't all shown after
    // 30 s.
    const count = 80
    const name = (i: number) => `f${String(i).padStart(3, "0")}.md`
    for (let i = 0; i < count; i++) await writeFile(join(lake.folder, name(i)), `file ${i}`)
    await open("/")
    await folderType(page).click()
    await openObject(page, "folder")
    const files = page.getByRole("region", { name: "Files", exact: true })
    await expect(files.getByRole("link", { name: /^Table/ })).toHaveText(new RegExp(`^Table\\s*${count}$`), { timeout: 90_000 })
    const table = files.getByRole("table")
    // The header and every file, for a screen reader.
    await expect(table).toHaveAttribute("aria-rowcount", String(count + 1))
    const drawn = await table.getByRole("link", { name: /^Open f\d{3}\.md$/ }).count()
    expect(drawn).toBeGreaterThan(0)
    expect(drawn).toBeLessThan(count)
    // Scrolled to the end, the last row is drawn and on the screen. The page is scrolled again
    // until it is, as the table grows to the measured heights of the rows it draws on the way.
    const last = table.locator(`tr[aria-rowindex="${count + 1}"]`)
    await expect(async () => {
      await page.locator(".kos-scroll").evaluate((scroll) => scroll.scrollTo(0, scroll.scrollHeight))
      await expect(last).toBeInViewport({ timeout: 1_000 })
    }).toPass({ timeout: 15_000 })
    await expect(last.getByRole("link", { name: /^Open f\d{3}\.md$/ })).toBeVisible()
  })

  // For now the files are found by their placement, and the tree is built from their paths: its
  // subfolders aren't objects (MAR-166, MAR-204).
  test("a folder's page lists its files in a table and as a tree, each tab with its address, without a file gone from it", async ({ lake, open, page }) => {
    await mkdir(join(lake.folder, "notes", "2026"), { recursive: true })
    await writeFile(join(lake.folder, "notes", "2026", "plan.md"), "# Plan")
    await writeFile(join(lake.folder, "notes", "old.md"), "old")
    await writeFile(join(lake.folder, "top.md"), "top")

    await open("/")
    await fileType(page).click()
    await expect(page.getByRole("link", { name: /^Open (plan|old|top)\.md$/ })).toHaveCount(3, afterAPass)
    await folderType(page).click()
    await openObject(page, "folder")
    const files = page.getByRole("region", { name: "Files", exact: true })
    const tabs = files.getByRole("navigation", { name: "Files of folder", exact: true })
    const tableTab = tabs.getByRole("link", { name: /^Table/ })
    const treeTab = tabs.getByRole("link", { name: "Tree", exact: true })
    const paths = files.getByRole("cell").filter({ hasText: /\.md$/ })
    const tree = files.getByRole("list").first()

    // The table first, with #file's columns but Folder, which is this folder in every row and
    // starts hidden.
    await expect(tableTab).toHaveAttribute("aria-current", "page")
    await expect(tableTab).toHaveText(/^Table\s*3$/)
    await expect(files.getByRole("columnheader")).toHaveText(["Name", "Processing", "Path", "Same content", "Size", "Media type", "Modified", ""])
    await files.getByRole("button", { name: "Path, column menu" }).click()
    await page.getByRole("menuitem", { name: "Sort ascending" }).click()
    await expect(paths).toHaveText(["notes/2026/plan.md", "notes/old.md", "top.md"])
    await expect(files.getByRole("button", { name: "Upload file" })).toHaveCount(0)

    // The tree, at its own address, which a reload keeps. The first level: the subfolder,
    // collapsed, then the file. A subfolder opens no page.
    await treeTab.click()
    await expect(page).toHaveURL(/\/tree$/)
    await reload(page)
    await expect(treeTab).toHaveAttribute("aria-current", "page")
    const notes = tree.getByRole("button", { name: /^notes, / })
    await expect(notes).toHaveAccessibleName("notes, 2 files")
    await expect(notes).toHaveAttribute("aria-expanded", "false")
    await expect(tree.getByRole("link")).toHaveText(["top.md"])
    await notes.focus()
    await page.keyboard.press("Enter")
    await expect(notes).toHaveAttribute("aria-expanded", "true")
    await expect(tree.getByRole("button", { name: "2026, 1 file", exact: true })).toHaveAttribute("aria-expanded", "false")
    await expect(tree.getByRole("link")).toHaveText(["old.md", "top.md"])

    // Deleted in the folder: it leaves the tree and the table, and the counts follow.
    await rm(join(lake.folder, "notes", "old.md"))
    await expect(tree.getByRole("link")).toHaveText(["top.md"], afterAPass)
    await expect(notes).toHaveAccessibleName("notes, 1 file")
    await tableTab.click()
    await expect(tableTab).toHaveText(/^Table\s*2$/)
    await expect(paths).toHaveCount(2)
    await expect(paths.filter({ hasText: "old.md" })).toHaveCount(0)

    // Back to the tree: the subfolder opened before is still open.
    await treeTab.click()
    await expect(notes).toHaveAttribute("aria-expanded", "true")
    await tree.getByRole("button", { name: "2026, 1 file", exact: true }).click()
    await tree.getByRole("link", { name: "plan.md", exact: true }).click()
    await expect(page.getByLabel("Name", { exact: true })).toHaveValue("plan.md")
  })
})
