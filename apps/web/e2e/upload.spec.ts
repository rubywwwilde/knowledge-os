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

// What a row's Processing cell can say (src/processingWords.ts), and what the Note panel says
// where it has no note. The test servers run with the pipeline switched off, and whether the
// pipeline layer takes uploads over yet is not what these tests are about.
const kindSentence = "Knowledge OS doesn't read this kind of file, or can't tell its kind: it goes by the extension of the file's name, and by the content for a PDF. If it is a kind Knowledge OS reads, give the file a name with its extension (an uploaded file: upload it again under that name)."
const notWatchedSentence = "This file isn't in a watched folder now, so it isn't processed."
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

test("an uploaded text gets a label from the closed list in its row and a note or a sentence on its page", async ({ open, page }) => {
  await open("/")
  await sidebar(page).getByRole("link", { name: "file", exact: true }).click()
  await uploadAs(page, {
    name: "memo.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("A short memo about the week.\nBuy bread.\nCall Paul.\n")
  })
  const cell = rowOf(page, "memo.txt").locator(".kos-processing")
  // The test servers run with the pipeline switched off. Before the pipeline layer takes uploads
  // over, an upload is "Not watched"; after, it waits in the server's queue: "Pipeline not running".
  await expect(cell).toHaveText(/^(Not watched|Pipeline not running)$/, labelDeadline)
  const sentence = (await cell.innerText()) === "Not watched" ? notWatchedSentence : switchedOffSentence
  await expect(cell).toHaveAttribute("title", sentence)

  await openObject(page, "memo.txt")
  const note = page.getByRole("region", { name: "Note", exact: true })
  // Its note, if the pipeline ran, begins with its header; with it off, the panel says the state.
  await expect.poll(async () => (await note.innerText()).replace(/^Note\s*/, "").trim(), { timeout: 30_000 })
    .toMatch(new RegExp(`^(---|${notWatchedSentence.replace(/[.']/g, "\\$&")}|${switchedOffSentence.replace(/\./g, "\\.")})`))
})

test("an uploaded file of random bytes is not read: its row and page say so with the sentence for it", async ({ open, page }) => {
  await open("/")
  await sidebar(page).getByRole("link", { name: "file", exact: true }).click()
  await uploadAs(page, {
    name: "mystery.bin",
    mimeType: "application/octet-stream",
    buffer: Buffer.from([0x01, 0x9f, 0x7a, 0x00, 0xc3, 0x28, 0x55, 0xe0, 0x13, 0x8d])
  })
  const cell = rowOf(page, "mystery.bin").locator(".kos-processing")
  // "Not supported" once the pipeline layer takes uploads over (and with the pipeline running);
  // until then the server says the upload isn't in a watched folder.
  await expect(cell).toHaveText(/^(Not supported|Not watched|Pipeline not running)$/, labelDeadline)
  const label = await cell.innerText()
  const sentence = label === "Not supported"
    ? kindSentence
    : label === "Not watched"
    ? notWatchedSentence
    : switchedOffSentence
  await expect(cell).toHaveAttribute("title", sentence)

  await openObject(page, "mystery.bin")
  const note = page.getByRole("region", { name: "Note", exact: true })
  await expect(note).toContainText(sentence, labelDeadline)
  await expect(note.getByLabel("Note", { exact: true })).toHaveCount(0)
})
