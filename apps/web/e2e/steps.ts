// Steps that many tests take, written as a person takes them: through what the page shows, by
// role and label. They wait for what the step shows when it's done.
import type { Dialog, Locator, Page } from "@playwright/test"
import { expect } from "./fixtures.ts"

export const sidebar = (page: Page) => page.getByRole("navigation", { name: "Sidebar" })

// Leaves the page by `go` (a reload, another address) as a careful person does: while the app
// still has changes it hasn't saved, the browser asks whether to leave (LiveStore's leave-page
// warning); the person stays, and tries again a moment later. Leaving anyway would lose the
// changes, which is what the warning is for.
export const leave = async (page: Page, go: () => Promise<unknown>) => {
  let asked = 0
  const stay = (dialog: Dialog) => {
    if (dialog.type() !== "beforeunload") return
    asked++
    void dialog.dismiss()
  }
  page.on("dialog", stay)
  try {
    for (let tries = 0; tries < 100; tries++) {
      const before = asked
      // A navigation the person stayed for never finishes; it is left to time out unseen.
      const left = go().then(() => ({ left: true as const }), (error: unknown) => ({ left: false as const, error }))
      let settled = false
      const stayed = new Promise<"stayed">((resolve) => {
        const look = () => {
          if (asked > before) resolve("stayed")
          else if (!settled) setTimeout(look, 10)
        }
        look()
      })
      const outcome = await Promise.race([left, stayed])
      settled = true
      if (outcome === "stayed") {
        await page.waitForTimeout(50)
        continue
      }
      if (outcome.left) return
      throw outcome.error
    }
    throw new Error("The page kept asking before leaving: its changes were never saved")
  } finally {
    page.off("dialog", stay)
  }
}

export const reload = (page: Page) => leave(page, () => page.reload())

// A top-level type, made in the Library, reached through the sidebar.
export const createType = async (page: Page, name: string) => {
  await sidebar(page).getByRole("link", { name: "Library" }).click()
  await page.getByRole("button", { name: "New type", exact: true }).click()
  await page.getByLabel("Name of the new type").fill(name)
  await page.keyboard.press("Enter")
  await expect(page.getByLabel(`Name of #${name}`)).toBeVisible()
  await expect(page.getByLabel("Name of the new type")).toHaveCount(0)
}

export const openType = async (page: Page, name: string) => {
  await sidebar(page).getByRole("link", { name, exact: true }).click()
  await expect(page.getByRole("heading", { level: 1 }).getByRole("textbox")).toHaveValue(name)
}

// An object of the type whose page is open, made in its Objects table.
export const createObject = async (page: Page, name: string) => {
  await page.getByRole("button", { name: "New object" }).click()
  await page.getByLabel("Name of the new object").fill(name)
  await page.keyboard.press("Enter")
  await expect(page.getByRole("link", { name: `Open ${name}`, exact: true })).toBeVisible()
  await expect(page.getByLabel("Name of the new object")).toHaveCount(0)
}

export const openObject = async (page: Page, name: string) => {
  await page.getByRole("link", { name: `Open ${name}`, exact: true }).click()
  await expect(page.getByLabel("Name", { exact: true })).toHaveValue(name)
}

// Types `name` into a new property's row on the open page and presses Enter.
export const enterNewProperty = async (page: Page, target: string, name: string) => {
  await page.getByRole("button", { name: `Add a property to ${target}` }).click()
  await page.getByRole("combobox", { name: "Name of the new property" }).fill(name)
  await page.keyboard.press("Enter")
}

// The type picker of a property, open in its row.
export const typePicker = (page: Page, property: string) => page.getByRole("combobox", { name: `Type of ${property}` })

// The sheet of properties on an object's page.
export const sheet = (page: Page) => page.getByRole("region", { name: "Properties" })

// A property's row on an object's page: its name, then its values or its type picker.
export const row = (page: Page, property: string) =>
  sheet(page).getByRole("term").filter({ has: page.getByRole("button", { name: `Change the type of ${property}`, exact: true }) })
    .locator("xpath=..")

// The numbers or dates of a property in `scope` (an object's page, or a row of a type's table), in
// order: each is a field, edited in place.
export const literals = (scope: Page | Locator, property: string) => scope.getByRole("textbox", { name: `Value of ${property}` })

// The names of the properties on an object's page, in order.
export const propertyNames = (page: Page) => sheet(page).getByRole("textbox", { name: "Property name" })

// The values of text fields, in order, for `expect.poll`.
export const valuesOf = (fields: Locator) => () => fields.evaluateAll((inputs) => inputs.map((input) => (input as HTMLInputElement).value))

// The choices a picker lists under its field, the picker named by its field's label.
export const choices = (page: Page, picker: string) => page.getByRole("listbox", { name: picker }).getByRole("option")

// One of them, by its text: a type's choice reads "#people".
export const choice = (page: Page, picker: string, text: string) => choices(page, picker).filter({ hasText: new RegExp(`^${text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}$`) })

// Holds up every worker of the page for that long. In the browser's leading tab that is the one that saves the changes.
export const holdUp = async (page: Page, ms: number) => {
  for (const worker of page.workers()) {
    void worker.evaluate((ms) => {
      const end = Date.now() + ms
      while (Date.now() < end);
    }, ms).catch(() => {})
  }
}
