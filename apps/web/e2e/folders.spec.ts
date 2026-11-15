// Folders: a folder on the server's disk is added in the app, and its files show (docs/model.md,
// "Folder" and "Folder watch").
import { mkdir, realpath, writeFile } from "node:fs/promises"
import { dirname, join } from "node:path"
import type { Page } from "@playwright/test"
import { expect, test } from "./fixtures.ts"
import { sidebar } from "./steps.ts"

// A pass of the folder watch records a file once nothing has written to it for 5 seconds.
const afterAPass = { timeout: 20_000 }

const folderType = (page: Page) => sidebar(page).getByRole("link", { name: "folder", exact: true })

const fileType = (page: Page) => sidebar(page).getByRole("link", { name: "file", exact: true })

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
})
