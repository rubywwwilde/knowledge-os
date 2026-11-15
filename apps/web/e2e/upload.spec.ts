// Upload: a file picked with the button under `#file`'s table goes to the server, shows in the
// table, and its page has its size and downloads its bytes under its name (docs/model.md, "File").
import { readFile } from "node:fs/promises"
import type { Page } from "@playwright/test"
import { expect, test } from "./fixtures.ts"
import { openObject, sheet, sidebar } from "./steps.ts"

// The name as Finder writes it: decomposed (NFD), which the object's name and the download keep.
const name = "Ёжик в тумане.pdf".normalize("NFD")
// Not text: a NUL and a byte that is no UTF-8, which must come down as they went up.
const bytes = Buffer.from([0x25, 0x50, 0x44, 0x46, 0x2d, 0x00, 0xff, 0x0a])

// Picks the file in the browser's own window, which "Upload file" opens.
const upload = async (page: Page) => {
  const [chooser] = await Promise.all([
    page.waitForEvent("filechooser"),
    page.getByRole("button", { name: "Upload file" }).click()
  ])
  await chooser.setFiles({ name, mimeType: "application/pdf", buffer: bytes })
}

test("a file uploaded with the button shows under #file, and its page downloads the same bytes under the same name", async ({ open, page }) => {
  expect(name).not.toBe(name.normalize("NFC"))
  await open("/")
  await sidebar(page).getByRole("link", { name: "file", exact: true }).click()
  await expect(page.getByText("No files yet.")).toBeVisible()

  await upload(page)
  await expect(page.getByRole("link", { name: `Open ${name}`, exact: true })).toBeVisible()
  // The line is ready for another file, and nothing failed.
  await expect(page.getByRole("button", { name: "Upload file" })).toBeVisible()
  await expect(page.getByRole("alert")).toHaveCount(0)
  await openObject(page, name)

  // It was never in a folder: it has no folder and no path.
  const facts = sheet(page).getByLabel("File", { exact: true })
  await expect(facts.getByRole("term")).toHaveText(["Size", "Media type", "Modified"])
  await expect(facts).toContainText(`${bytes.length} bytes`)
  // For now a file without a path has no media type of its own, so the page only offers it.
  await expect(facts).toContainText("application/octet-stream")
  const content = page.getByRole("region", { name: "Content" })
  await expect(content).toContainText("This kind of file isn't shown here.")

  const [got] = await Promise.all([page.waitForEvent("download"), content.getByRole("link", { name: "Download" }).click()])
  expect({ name: got.suggestedFilename(), bytes: await readFile(await got.path()) }).toEqual({ name, bytes })
})

test("an upload that doesn't reach the server says so under the button", async ({ open, page }) => {
  await open("/")
  await sidebar(page).getByRole("link", { name: "file", exact: true }).click()
  // The request is cut off, as it is when the server is down.
  await page.route("**/files?*", (route) => route.abort())
  await upload(page)
  await expect(page.getByRole("alert")).toHaveText(
    "The file didn't reach the server. Check that the server is running and the file is still where you picked it."
  )
  await expect(page.getByRole("link", { name: `Open ${name}`, exact: true })).toHaveCount(0)

  // The next try gets through, and the failure is gone.
  await page.unroute("**/files?*")
  await upload(page)
  await expect(page.getByRole("link", { name: `Open ${name}`, exact: true })).toBeVisible()
  await expect(page.getByRole("alert")).toHaveCount(0)
})
