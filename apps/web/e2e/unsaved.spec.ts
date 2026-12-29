// What the page says of a change that the browser's leading tab doesn't save (src/lake/unsaved.ts). That tab's worker is held
// up here, as a long pull or a fault of any kind would, or its disk is full.
import { type Dialog, type Page } from "@playwright/test"
import { expect, test } from "./fixtures.ts"
import { createType, holdUp } from "./steps.ts"

const unsaved = (page: Page) => page.getByRole("alert").filter({ hasText: "not saved in this browser" })

test("a change that isn't saved for long is announced with the number, and no longer once it is saved", async ({ open, context }) => {
  test.setTimeout(120_000)
  const leading = await context.newPage()
  await open("/", leading)
  await createType(leading, "saved at once")
  const other = await context.newPage()
  await open("/", other)
  await createType(other, "saved too")
  // Saved changes are never announced, however long the page is open.
  await other.waitForTimeout(12_000)
  await expect(unsaved(leading)).toHaveCount(0)
  await expect(unsaved(other)).toHaveCount(0)

  await holdUp(leading, 25_000)
  await createType(other, "waiting one")
  await createType(other, "waiting two")
  // A short wait is ordinary, so nothing is said of it.
  await other.waitForTimeout(3_000)
  await expect(unsaved(other)).toHaveCount(0)
  await expect(unsaved(other)).toContainText("The last 2 changes made on this page are not saved in this browser yet. Keep this tab open", { timeout: 15_000 })
  await expect(other.getByRole("alert")).toHaveCount(1)
  // The other tab made nothing, so it has nothing to say.
  await expect(unsaved(leading)).toHaveCount(0)

  await expect(unsaved(other)).toHaveCount(0, { timeout: 30_000 })
  await other.reload()
  await other.getByRole("navigation", { name: "Sidebar" }).getByRole("link", { name: "Library" }).click()
  await expect(other.getByLabel("Name of #waiting two")).toBeVisible()
  await expect(other.getByRole("alert")).toHaveCount(0)
})

test("a stop that leaves a change unsaved says so with the number, and the browser asks before the page is left", async ({ open, page }) => {
  await open("/")
  await createType(page, "saved")
  // The disk is full once this name is to be written, and stays so.
  for (const worker of page.workers()) {
    await worker.evaluate(() => {
      type Write = (this: unknown, data: Uint8Array, options?: unknown) => number
      const { prototype } = (globalThis as unknown as { readonly FileSystemSyncAccessHandle: { readonly prototype: { write: Write } } }).FileSystemSyncAccessHandle
      const { write } = prototype
      let full = false
      prototype.write = function(data, options) {
        full ||= new TextDecoder("latin1").decode(data).includes("not saved")
        if (full) throw new DOMException("No space left", "QuotaExceededError")
        return write.call(this, data, options)
      }
    })
  }
  await createType(page, "not saved")
  await expect(unsaved(page)).toContainText("The last change made on this page is not saved in this browser and is lost when you reload, so copy it first.")

  const asked: Array<string> = []
  const stay = (dialog: Dialog) => {
    asked.push(dialog.type())
    void dialog.dismiss()
  }
  page.on("dialog", stay)
  await unsaved(page).getByRole("button", { name: "Reload" }).click()
  await expect.poll(() => asked).toEqual(["beforeunload"])
  await expect(page.getByLabel("Name of #not saved")).toBeVisible()
  page.off("dialog", stay)
})
