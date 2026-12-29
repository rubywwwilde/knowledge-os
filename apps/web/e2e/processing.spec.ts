// Processing: the "Processing" column of a folder's files and the "Note" panel of a file's page
// show where the pipeline stands with a file (SPEC-050). The tests don't depend on a model or the
// network, and pass whether or not the pipeline starts in the test's environment.
import { mkdir, writeFile } from "node:fs/promises"
import { join } from "node:path"
import type { Locator, Page } from "@playwright/test"
import { expect, test } from "./fixtures.ts"
import { openObject, sidebar } from "./steps.ts"

test.use({ watch: true })

// A pass of the folder watch records a file once nothing has written to it for 5 seconds.
const afterAPass = { timeout: 20_000 }

// The words the column can show: the closed list of states (src/processingWords.ts).
const labels = [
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
]
const aLabel = new RegExp(`^(${labels.map((label) => label.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("|")})$`)

// The files of the watched folder, in the Files section of its page, once the folder has been
// recorded by a pass.
const openFolder = async (page: Page, file: string) => {
  await sidebar(page).getByRole("link", { name: "File", exact: true }).click()
  await expect(page.getByRole("link", { name: `Open ${file}`, exact: true })).toBeVisible(afterAPass)
  await sidebar(page).getByRole("link", { name: "Folder", exact: true }).click()
  await openObject(page, "folder")
  return page.getByRole("region", { name: "Files", exact: true })
}

// The row of a file in the files' table: the row that holds the link to the file's page.
const rowOf = (page: Page, files: Locator, name: string) =>
  files.getByRole("row").filter({ has: page.getByRole("link", { name: `Open ${name}`, exact: true }) })

test("a file of no kind the app reads keeps the pipeline's own answer in the folder's Processing column and on its page", async ({ lake, open, page }) => {
  // Bytes that don't start with "%PDF-", under a name that is neither text nor media. Only the service tells that a
  // kind is not read (SPEC-022), so a server with the pipeline switched off shows where the pipeline is, never a
  // verdict the host did not get: "Not supported" appears here only when the pipeline runs.
  await writeFile(join(lake.folder, "mystery.bin"), Buffer.from([0x01, 0x02, 0x03, 0x04, 0x05, 0x06]))

  await open("/")
  const files = await openFolder(page, "mystery.bin")
  await expect(files.getByRole("columnheader", { name: /Processing/ })).toBeVisible()
  const cell = rowOf(page, files, "mystery.bin").locator(".kos-processing")
  // With the pipeline switched off the service is never asked, so no kind can be judged: the pipeline's own
  // state is the one true answer, and "Not supported" would be a verdict nobody gave (SPEC-022, SPEC-051 U2).
  await expect(cell).toHaveText("Pipeline not running", afterAPass)

  await openObject(page, "mystery.bin")
  const note = page.getByRole("region", { name: "Note", exact: true })
  // The panel says one sentence of its own, and not the label before it.
  await expect(note).toContainText("The pipeline is switched off on this server.", afterAPass)
  await expect(note).not.toContainText("Pipeline not running")
})

test("a text file shows a state from the closed list, and its note once the pipeline has made it", async ({ lake, open, page }) => {
  await mkdir(join(lake.folder, "letters"))
  await writeFile(join(lake.folder, "letters", "plan.txt"), "A short plan for the week.\nBuy bread.\nCall Paul.\n")

  await open("/")
  const files = await openFolder(page, "plan.txt")
  const cell = rowOf(page, files, "plan.txt").locator(".kos-processing")
  await expect(cell).toBeVisible(afterAPass)
  await expect(cell).toHaveText(aLabel)

  await openObject(page, "plan.txt")
  const note = page.getByRole("region", { name: "Note", exact: true })
  await expect(note).toBeVisible()
  // The pipeline may not start here, or may not get to the end: then the panel says where it
  // stands, in one of its own sentences. A note begins with its header. Anything else, an empty
  // body, the waiting line or an error, fails.
  const stands = [
    "Waiting to be handed to the pipeline\\.",
    "In the pipeline's queue\\.",
    "Converting now\\.",
    "Converted; (enriching now|waiting to be enriched)\\.",
    "Converted and enriched\\.",
    "The server hasn't handed this file",
    "Not handed to the pipeline",
    "The server hasn't got this version yet\\.",
    "The pipeline (is starting|is stopping|isn't running)",
    "The pipeline is switched off on this server\\.",
    "Not read:",
    "Knowledge OS doesn't read this kind of file, or can't tell its kind",
    "This file isn't in a watched folder now, so it isn't processed\\."
  ]
  await expect.poll(async () => (await note.innerText()).replace(/^Note\s*/, "").trim(), { timeout: 30_000 })
    .toMatch(new RegExp(`^(---|${stands.join("|")})`))
})

test("the Processing column can be hidden like the other file columns", async ({ lake, open, page }) => {
  await writeFile(join(lake.folder, "mystery.bin"), Buffer.from([0x01, 0x02, 0x03]))

  await open("/")
  const files = await openFolder(page, "mystery.bin")
  await expect(files.getByRole("columnheader", { name: /Processing/ })).toBeVisible()
  await files.getByRole("button", { name: "Processing, column menu" }).click()
  await page.getByRole("menuitem", { name: "Hide" }).click()
  await expect(files.getByRole("columnheader", { name: /Processing/ })).toHaveCount(0)
  await expect(files.getByRole("columnheader", { name: /^Size/ })).toBeVisible()
})

test("the folder's page shows each file's name and Processing without scrolling sideways", async ({ lake, open, page }) => {
  await writeFile(join(lake.folder, "mystery.bin"), Buffer.from([0x01, 0x02, 0x03]))
  await page.setViewportSize({ width: 1280, height: 720 })

  await open("/")
  const files = await openFolder(page, "mystery.bin")
  const row = rowOf(page, files, "mystery.bin")
  await expect(row.locator(".kos-processing")).toHaveText(aLabel, afterAPass)
  // The table's scroll area is what lies between the page and the cells' horizontal reach.
  const area = await files.locator(".kos-table-scroll").first().boundingBox()
  const inside = async (locator: Locator) => {
    const box = await locator.boundingBox()
    expect(box).not.toBeNull()
    expect(box!.x).toBeGreaterThanOrEqual(area!.x)
    expect(box!.x + box!.width).toBeLessThanOrEqual(area!.x + area!.width + 1)
  }
  expect(area).not.toBeNull()
  await inside(files.getByRole("columnheader", { name: /Processing/ }))
  await inside(row.getByRole("link", { name: "Open mystery.bin", exact: true }))
  await inside(row.locator(".kos-processing"))
})
