// Folders: a folder on the server's disk is added in the app, and its files show (docs/model.md,
// "Folder" and "Folder watch").
import { chmod, cp, mkdir, realpath, rm, symlink, truncate, writeFile } from "node:fs/promises"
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

test("a folder's page names what could not be read, and has it after a press once it is put right", async ({ lake, open, page }) => {
  test.skip(process.getuid?.() === 0, "Nothing is closed to this user.")
  // On a Mac the system watches a folder with all that is in it. On Linux Node sets a watch on every folder in it, and
  // since 24.24 at the latest one that is closed refuses the watch of the whole folder, so no pass is made there.
  test.skip(process.platform !== "darwin", "Node on Linux can't watch a folder with a closed folder in it.")
  await mkdir(join(lake.archive, "private"))
  await writeFile(join(lake.archive, "private", "diary.md"), "a diary")
  await writeFile(join(lake.archive, "locked.md"), "a locked file")
  await writeFile(join(lake.archive, "open.md"), "an open file")
  await symlink(join(lake.archive, "open.md"), join(lake.archive, "link.md"))
  await chmod(join(lake.archive, "locked.md"), 0o000)
  await chmod(join(lake.archive, "private"), 0o000)
  try {
    await open("/")
    await folderType(page).click()
    await page.getByRole("button", { name: "Add folder" }).click()
    const window = page.getByRole("dialog", { name: "Add a folder" })
    const path = window.getByRole("textbox", { name: "Path of the folder" })
    await expect(path).not.toHaveValue("")
    await path.fill(lake.archive)
    await window.getByRole("button", { name: "Watch “Archive”" }).click()
    await expect(window).toHaveCount(0)
    await fileType(page).click()
    await expect(page.getByRole("link", { name: "Open open.md", exact: true })).toBeVisible(afterAPass)

    await folderType(page).click()
    await page.getByRole("link", { name: "Open Archive", exact: true }).click()
    const files = page.getByRole("region", { name: "Files" })
    await expect(files.getByRole("status")).toContainText("2 files or folders in “Archive” could not be read. What the library has of them stays as it was.")
    await expect(files.getByRole("listitem")).toHaveText([
      "locked.md: The server isn't allowed to read it.",
      "private (folder, with everything in it): The server isn't allowed to read it.",
      "link.md: Left out: the app doesn't follow links."
    ])
    // Whoever looks at the files, or adds one, is told where files may be missing from.
    await fileType(page).click()
    const line = page.getByText("Files may be missing from “Archive”.")
    await expect(line).toBeVisible()
    await line.getByRole("link", { name: "“Archive”" }).click()
    await expect(files.getByRole("status")).toContainText("could not be read")
  } finally {
    await chmod(join(lake.archive, "private"), 0o700)
    await chmod(join(lake.archive, "locked.md"), 0o600)
  }
  const files = page.getByRole("region", { name: "Files" })
  await files.getByRole("button", { name: "Look again now" }).click()
  await expect(files.getByRole("status")).toContainText(/^Last read .* · 3 files/, { timeout: 15_000 })
  await expect(files.getByRole("button", { name: "Look again now" })).toHaveCount(0)
  await expect(files.getByRole("link", { name: /^Open (locked|diary|open)\.md$/ })).toHaveCount(3)
  await fileType(page).click()
  await expect(page.getByRole("button", { name: "Upload file" })).toBeVisible()
  await expect(page.getByText("Files may be missing from")).toHaveCount(0)
})

// Adds the folder "Archive" with one file closed to the server, and opens its page.
const openPartly = async (page: Page, archive: string, open: (path: string) => Promise<unknown>) => {
  await writeFile(join(archive, "locked.md"), "a locked file")
  await writeFile(join(archive, "open.md"), "an open file")
  await chmod(join(archive, "locked.md"), 0o000)
  await open("/")
  expect((await page.request.post("/folders", { data: { path: archive } })).ok()).toBe(true)
  await folderType(page).click()
  await page.getByRole("link", { name: "Open Archive", exact: true }).click()
  const said = page.getByRole("region", { name: "Files" }).getByRole("status")
  await expect(said).toContainText("1 file or folder in “Archive” could not be read.", afterAPass)
  return said
}
interface Told { readonly looking: boolean; readonly lastPass: { readonly files: number } | null }
const told = async (page: Page): Promise<Told> => (await (await page.request.get("/folders")).json()).folders[0]

test("a press is followed to its end though the server has read the folder since the page last asked", async ({ lake, open, page }) => {
  test.skip(process.getuid?.() === 0, "Nothing is closed to this user.")
  const said = await openPartly(page, lake.archive, open)
  await expect.poll(async () => (await told(page)).looking).toBe(false)
  await writeFile(join(lake.archive, "later.md"), "a later file")
  await expect.poll(async () => (await told(page)).lastPass?.files, afterAPass).toBe(2)
  await chmod(join(lake.archive, "locked.md"), 0o600)
  await page.getByRole("button", { name: "Look again now" }).click()
  await expect(said).toContainText(/^Last read .* · 3 files/, { timeout: 15_000 })
})

test("a press during a reading is followed to the end of the one after it", async ({ lake, open, page }) => {
  test.skip(process.getuid?.() === 0, "Nothing is closed to this user.")
  test.setTimeout(120_000)
  const said = await openPartly(page, lake.archive, open)
  // It takes a while to read, and hardly any room on a disk that keeps no empty parts.
  await writeFile(join(lake.archive, "film.bin"), "")
  await truncate(join(lake.archive, "film.bin"), 1024 ** 3)
  // Not one of the short readings before the file has settled.
  let times = 0
  await expect.poll(async () => times = (await told(page)).looking ? times + 1 : 0, { ...afterAPass, intervals: [50] }).toBeGreaterThan(5)
  await chmod(join(lake.archive, "locked.md"), 0o600)
  await page.getByRole("button", { name: "Look again now" }).click()
  await expect(said).toContainText("It is being read again now.")
  await expect(said).toContainText(/^Last read .* · 3 files/, { timeout: 30_000 })
})

// The server judges whether a new library is set up while its pipeline is on. The test doesn't wait for the pipeline.
test.describe("with the pipeline on", () => {
  test.use({ pipeline: true })

  test("a new, empty library says what to set up before its first folder, and takes it once it holds something", async ({ lake, open, page }) => {
    await writeFile(join(lake.archive, "a.md"), "in the archive")
    await open("/")
    await folderType(page).click()
    await page.getByRole("button", { name: "Add folder" }).click()
    const window = page.getByRole("dialog", { name: "Add a folder" })
    const path = window.getByRole("textbox", { name: "Path of the folder" })
    await expect(path).not.toHaveValue("")
    await path.fill(lake.archive)
    await window.getByRole("button", { name: "Watch “Archive”" }).click()
    const setup = window.getByRole("alert")
    await expect(setup).toContainText("Set up the owner and the graph first. This library is new and empty.")
    await expect(setup).toContainText("Still missing: the owner, the graph.")
    await expect(setup).toContainText(/Graph folder: \/.*\/data\/graph/)
    await expect(setup).toContainText(/Address: http:\/\/127\.0\.0\.1:\d+\/mcp/)
    await expect(setup).toContainText("Nothing was added. When it is done, press Watch “Archive” again.")
    await page.context().grantPermissions(["clipboard-read", "clipboard-write"])
    await window.getByRole("button", { name: "Copy: Graph folder" }).click()
    expect(await page.evaluate(() => navigator.clipboard.readText())).toMatch(/\/data\/graph$/)
    // The same press is taken without a restart, here because the library is no longer empty.
    await lake.mcp.call("create_object", { name: "An invented book" })
    await window.getByRole("button", { name: "Watch “Archive”" }).click()
    await expect(window).toHaveCount(0)
    await expect(page.getByRole("link", { name: "Open Archive", exact: true })).toBeVisible()
  })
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

  test("a folder copied to another place is asked about, and as the same one keeps its files", async ({ lake, open, page }) => {
    for (const name of ["a.md", "b.md"]) await writeFile(join(lake.folder, name), `the text of ${name}`)
    await open("/")
    await fileType(page).click()
    const files = page.getByRole("link", { name: /^Open [ab]\.md$/ })
    await expect(files).toHaveCount(2, afterAPass)
    await cp(lake.folder, join(lake.archive, "moved"), { recursive: true, preserveTimestamps: true })
    await rm(lake.folder, { recursive: true })

    await folderType(page).click()
    await page.getByRole("button", { name: "Add folder" }).click()
    const window = page.getByRole("dialog", { name: "Add a folder" })
    const path = window.getByRole("textbox", { name: "Path of the folder" })
    await expect(path).not.toHaveValue("")
    const question = window.getByRole("alert")
    const same = window.getByRole("button", { name: "Same folder", exact: true })
    // One with none of its files can only be another folder.
    await path.fill(lake.archive)
    await window.getByRole("button", { name: "Watch “Archive”" }).click()
    await expect(question).toContainText("“folder” isn't at its place any more. Is this the same folder? 0 of its 2 known files are here.")
    await expect(same).toBeDisabled()
    await expect(window.getByRole("button", { name: "Another folder", exact: true })).toBeEnabled()
    // Another path is another question.
    await path.fill(join(lake.archive, "moved"))
    await expect(question).toHaveCount(0)
    await window.getByRole("button", { name: "Watch “moved”" }).click()
    await expect(question).toContainText("“folder” isn't at its place any more. Is this the same folder? 2 of its 2 known files are here.")
    // It comes back before the answer. The window says so, and "Watch", which would record the files a second time, stays away.
    await cp(join(lake.archive, "moved"), lake.folder, { recursive: true, preserveTimestamps: true })
    await same.click()
    await expect(question).toHaveText(
      "“folder” is at its place now, so nothing was changed. Added too, this folder becomes a folder of its own, with all its files."
    )
    await expect(window.getByRole("button", { name: /^(Watch|Same folder)/ })).toHaveCount(0)
    await expect(window.getByRole("button", { name: "Another folder", exact: true })).toBeEnabled()
    // Nor does it once the path is opened again: the same words come back, and nothing is added.
    await path.press("Enter")
    await window.getByRole("button", { name: "Watch “moved”" }).click()
    await expect(question).toContainText("“folder” is at its place now, so nothing was changed.")
    await expect(window.getByRole("button", { name: /^(Watch|Same folder)/ })).toHaveCount(0)
    await expect(window.getByRole("button", { name: "Another folder", exact: true })).toBeEnabled()
    await rm(lake.folder, { recursive: true })
    await path.fill("")
    await path.fill(join(lake.archive, "moved"))
    await window.getByRole("button", { name: "Watch “moved”" }).click()
    // A refusal that may pass leaves the question where it is, and the same answer can be given again.
    await page.route("**/folders", (route) => route.abort(), { times: 1 })
    await same.click()
    await expect(question).toContainText(["The server can't be reached.", "Is this the same folder?"])
    // Its words can be read at once, however long the list of folders above them is.
    await expect(question.last()).toBeInViewport({ ratio: 0.99 })
    await expect(window.getByRole("button", { name: /^Watch/ })).toHaveCount(0)
    await same.click()
    await expect(window).toHaveCount(0)
    await expect(page.getByRole("link", { name: /^Open (folder|moved|Archive)$/ })).toHaveCount(1)
    await fileType(page).click()
    await writeFile(join(lake.archive, "moved", "c.md"), "later")
    await expect(page.getByRole("link", { name: "Open c.md", exact: true })).toBeVisible(afterAPass)
    await expect(files).toHaveCount(2)
  })

  test("each of many folders of one name that are away says where it was, and the window's buttons stay in reach", async ({ lake, open, page }) => {
    await page.setViewportSize({ width: 1280, height: 720 })
    await open("/")
    const disks = Array.from({ length: 8 }, (_, disk) => join(lake.folder, "..", `Disk ${disk}`))
    for (const [at, disk] of disks.entries()) {
      await mkdir(join(disk, "Notes"), { recursive: true })
      await writeFile(join(disk, "Notes", `${at}.md`), `the text of ${at}`)
      const added = await page.request.post("/folders", { data: { path: join(disk, "Notes") } })
      expect(added.ok()).toBe(true)
    }
    await fileType(page).click()
    await expect(page.getByRole("link", { name: /^Open \d\.md$/ })).toHaveCount(8, { timeout: 40_000 })
    const places = await Promise.all(disks.map((disk) => realpath(join(disk, "Notes"))))
    for (const disk of disks) await rm(disk, { recursive: true })

    await folderType(page).click()
    await page.getByRole("button", { name: "Add folder" }).click()
    const window = page.getByRole("dialog", { name: "Add a folder" })
    const path = window.getByRole("textbox", { name: "Path of the folder" })
    await expect(path).not.toHaveValue("")
    await writeFile(join(lake.archive, "3.md"), "the text of 3")
    const recipes = join(lake.archive, "..", "Recipes")
    await mkdir(recipes)
    // The path changes before the question comes, so the question is about another one, and isn't shown.
    await page.route("**/folders", async (route) => {
      await path.fill(lake.archive)
      await route.continue()
    }, { times: 1 })
    await path.fill(recipes)
    await window.getByRole("button", { name: "Watch “Recipes”" }).click()
    await expect(window.getByRole("button", { name: "Watch “Archive”" })).toBeEnabled()
    await expect(window.getByRole("alert")).toHaveCount(0)

    await window.getByRole("button", { name: "Watch “Archive”" }).click()
    await expect(window.getByRole("alert")).toHaveCount(8)
    const said = await window.getByRole("alert").allInnerTexts()
    for (const place of places) expect(said.filter((each) => each.includes(`It was at ${place}`))).toHaveLength(1)
    // The one that has a file here stands first.
    expect(said[0]).toContain(`It was at ${places[3]}`)
    await expect(window.getByRole("alert").first()).toBeInViewport({ ratio: 0.99 })
    const other = window.getByRole("button", { name: "Another folder", exact: true })
    const [button, sheet] = [await other.boundingBox(), await window.boundingBox()]
    expect(button!.y + button!.height).toBeLessThan(sheet!.y + sheet!.height)
    expect(sheet!.y + sheet!.height).toBeLessThan(720)
    await other.click()
    await expect(window).toHaveCount(0)
    await expect(page.getByRole("link", { name: "Open Archive", exact: true })).toBeVisible()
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
