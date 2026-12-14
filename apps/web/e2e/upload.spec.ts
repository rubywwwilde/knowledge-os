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
  await sidebar(page).getByRole("link", { name: "File", exact: true }).click()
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
  await sidebar(page).getByRole("link", { name: "File", exact: true }).click()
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

// What the row and the Note panel say where the pipeline is switched off on the test's server
// (src/processingWords.ts): the pipeline's own state, since no kind can be judged without it.
const switchedOffSentence = "The pipeline is switched off on this server."
const labelDeadline = { timeout: 20_000 }

const uploadAs = async (page: Page, file: { name: string; mimeType: string; buffer: Buffer }) => {
  const [chooser] = await Promise.all([
    page.waitForEvent("filechooser"),
    page.getByRole("button", { name: "Upload file" }).click()
  ])
  await chooser.setFiles(file)
}

const rowOf = (page: Page, fileName: string) =>
  page.getByRole("row").filter({ has: page.getByRole("link", { name: `Open ${fileName}`, exact: true }) })

test("an uploaded text waits for a pipeline that is switched off, in its row and on its page", async ({ open, page }) => {
  await open("/")
  await sidebar(page).getByRole("link", { name: "File", exact: true }).click()
  await uploadAs(page, {
    name: "memo.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("A short memo about the week.\nBuy bread.\nCall Paul.\n")
  })
  const cell = rowOf(page, "memo.txt").locator(".kos-processing")
  // The test servers run with the pipeline switched off: an upload is handed over like a watched file, and the
  // column says where the pipeline is, never that the file is "Not watched" (SPEC-051, U2).
  await expect(cell).toHaveText("Pipeline not running", labelDeadline)
  await expect(cell).toHaveAttribute("title", switchedOffSentence)

  await openObject(page, "memo.txt")
  const note = page.getByRole("region", { name: "Note", exact: true })
  // The pipeline is switched off here, so no note can be made and the panel says the state, in its own words.
  await expect.poll(async () => (await note.innerText()).replace(/^Note\s*/, "").trim(), { timeout: 30_000 })
    .toMatch(new RegExp(`^${switchedOffSentence.replace(/\./g, "\\.")}`))
})

test("an uploaded file of random bytes waits for the pipeline too: with it off, its row and page say so", async ({ open, page }) => {
  await open("/")
  await sidebar(page).getByRole("link", { name: "File", exact: true }).click()
  await uploadAs(page, {
    name: "mystery.bin",
    mimeType: "application/octet-stream",
    buffer: Buffer.from([0x01, 0x9f, 0x7a, 0x00, 0xc3, 0x28, 0x55, 0xe0, 0x13, 0x8d])
  })
  const cell = rowOf(page, "mystery.bin").locator(".kos-processing")
  // Only the service judges a kind, and it is switched off here: the row says where the pipeline is, and the page
  // says the same, with no note (there is none to read).
  await expect(cell).toHaveText("Pipeline not running", labelDeadline)
  await expect(cell).toHaveAttribute("title", switchedOffSentence)

  await openObject(page, "mystery.bin")
  const note = page.getByRole("region", { name: "Note", exact: true })
  await expect(note).toContainText(switchedOffSentence, labelDeadline)
  await expect(note.getByLabel("Note", { exact: true })).toHaveCount(0)
})
