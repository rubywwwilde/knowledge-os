// Access keys (SPEC-362), as a person uses them: on an installed copy, where the server itself gives the page, with a state folder of its own. Keys
// are turned on, this browser goes on with everything, a second browser signs in and is signed out, and a damaged file of keys says so.
import { type Browser, expect, type Page, test as base } from "@playwright/test"
import { spawn } from "node:child_process"
import { once } from "node:events"
import { mkdir, mkdtemp, rm, writeFile } from "node:fs/promises"
import { createServer as createHttpServer } from "node:http"
import { createServer } from "node:net"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { fileURLToPath } from "node:url"
import { outDir } from "./build.ts"
import { childEnv, pipelineEnv } from "./childEnv.ts"
import { createType, leave, sidebar } from "./steps.ts"

interface Installed {
  readonly address: string
  /** The file of the keys. */
  readonly file: string
  /** An empty folder, which the server does not watch yet. */
  readonly folder: string
  /** What a program without a key gets at this address. */
  readonly status: (path: string) => Promise<number>
}

const test = base.extend<{ installed: Installed }>({
  installed: async ({}, use, testInfo) => {
    const free = createServer().listen(0, "127.0.0.1")
    await once(free, "listening")
    const { port } = free.address() as { port: number }
    free.close()
    const root = await mkdtemp(join(tmpdir(), "kos-keys-"))
    const state = join(root, "state")
    const folder = join(root, "folder")
    const data = join(root, "data")
    for (const made of [state, folder, data]) await mkdir(made)
    // What `setup` leaves, by which the server and the page know the installation.
    const install = { format: 1, install: "0123456789abcdef0123456789abcdef" }
    await writeFile(join(state, "setup.json"), JSON.stringify(install))
    await writeFile(join(data, "knowledge-os-store.json"), JSON.stringify({ ...install, role: "data" }))
    const address = `http://127.0.0.1:${port}`
    const server = spawn("node", ["src/main.ts"], {
      cwd: fileURLToPath(new URL("../../server", import.meta.url)),
      env: childEnv({ PORT: String(port), DATA_DIR: data, WEB_DIR: outDir, KWIZ_UPDATER_STATE: state, ...pipelineEnv(false) }),
      stdio: "pipe"
    })
    const output: Array<string> = []
    for (const stream of [server.stdout, server.stderr]) stream.on("data", (chunk: Buffer) => output.push(chunk.toString()))
    const status = (path: string) => fetch(address + path).then((response) => response.status, () => 0)
    try {
      await expect.poll(() => status("/workspaces"), { timeout: 15_000 }).toBe(200)
      await use({ address, file: join(state, "access.json"), folder, status })
    } finally {
      const ended = server.exitCode === null ? once(server, "exit") : undefined
      server.kill("SIGTERM")
      await ended
      if (testInfo.status !== testInfo.expectedStatus) await testInfo.attach("server output", { body: output.join("") })
      await rm(root, { recursive: true, force: true })
    }
  }
})

const opened = async (page: Page, address: string) => {
  await page.goto(address)
  await expect(page.getByText("Opening the Knowledge Lake…")).toHaveCount(0, { timeout: 15_000 })
}
const keys = (page: Page) => page.getByRole("region", { name: "Access keys" })
const press = (page: Page, name: string) => keys(page).getByRole("button", { name, exact: true }).click()
/** Takes the owner's key from its window and lets the page load itself again. */
const takeKey = async (page: Page): Promise<string> => {
  const shown = page.getByRole("dialog", { name: "Your key" })
  const key = await shown.getByText(/^kos_owner_/).innerText()
  await shown.getByRole("button", { name: "I have saved it" }).click()
  await expect(keys(page)).toContainText("Access keys are on since", { timeout: 15_000 })
  expect(await page.locator("body").innerText()).not.toContain(key)
  return key
}
const turnOn = async (page: Page, address: string) => {
  await opened(page, `${address}/models`)
  await press(page, "Turn on access keys…")
  await press(page, "Turn on")
  return takeKey(page)
}
const signIn = async (page: Page, key: string) => {
  await page.getByLabel("Your key").fill(key)
  await page.getByRole("button", { name: "Sign in", exact: true }).click()
}
const secondBrowser = async (browser: Browser, address: string) => {
  const page = await (await browser.newContext()).newPage()
  await page.goto(address)
  await expect(page.getByText("This Knowledge OS is closed with an access key.")).toBeVisible()
  return page
}

test("keys are turned on once no other page is open, and this browser goes on with everything", async ({ context, installed, page }) => {
  test.setTimeout(60_000)
  const other = await context.newPage()
  await opened(other, installed.address)
  await opened(page, `${installed.address}/models`)
  await expect(keys(page)).toContainText("Keys close the address, not the disk.")
  await press(page, "Turn on access keys…")
  await expect(keys(page).getByRole("button", { name: "Cancel" })).toBeFocused()
  await press(page, "Turn on")
  await expect(keys(page)).toContainText("Close the other page of Knowledge OS in this browser first. What you changed there is kept.")
  expect(await installed.status("/folders")).toBe(200)

  await other.close()
  await press(page, "Look again")
  // The window of the key has one way out.
  await page.keyboard.press("Escape")
  const key = await takeKey(page)
  expect(await installed.status("/folders")).toBe(401)

  const [diagnostics] = await Promise.all([page.waitForEvent("download"), page.getByRole("button", { name: "Save diagnostics" }).click()])
  expect(diagnostics.suggestedFilename()).toBe("diagnostics.json")

  // A picture comes by the cookie of the files, for an element of the page sends no header.
  await writeFile(join(installed.folder, "dot.png"), Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==", "base64"))
  const headers = { authorization: `Bearer ${key}`, "content-type": "application/json" }
  await fetch(`${installed.address}/folders`, { method: "POST", headers, body: JSON.stringify({ path: installed.folder }) })
  await sidebar(page).getByRole("link", { name: "File", exact: true }).click()
  await page.getByRole("link", { name: "Open dot.png", exact: true }).click({ timeout: 15_000 })
  await expect.poll(() => page.locator("img.kos-file-image").evaluate((image: HTMLImageElement) => image.naturalWidth)).toBe(1)
  const [file] = await Promise.all([page.waitForEvent("download"), page.getByRole("link", { name: "Download" }).click()])
  expect(file.suggestedFilename()).toBe("dot.png")
})

test("a second browser signs in with the owner's key alone, is signed out when it is replaced, and loses nothing", async ({ browser, installed, page }) => {
  test.setTimeout(90_000)
  const first = await turnOn(page, installed.address)
  await press(page, "New key…")
  const making = page.getByRole("dialog", { name: "New key" })
  await making.getByLabel("Name").fill("Invented agent")
  await making.getByLabel("Workspace").selectOption({ index: 1 })
  await making.getByRole("button", { name: "Make the key" }).click()
  const given = page.getByRole("dialog", { name: "The key of Invented agent" })
  const header = await given.getByText(/^Authorization: Bearer kos_agent_/).innerText()
  // In a low window too, for the button is the one way out.
  await page.setViewportSize({ width: 1280, height: 513 })
  await given.getByRole("button", { name: "Done" }).click()
  await page.setViewportSize({ width: 1280, height: 720 })
  await expect(keys(page)).toContainText("Invented agent")
  await createType(page, "Meadow")

  const second = await secondBrowser(browser, installed.address)
  await signIn(second, "kos_owner_wrong")
  await expect(second.getByRole("alert")).toContainText("This key does not open Knowledge OS. Check that you copied all of it.")
  await signIn(second, header.replace("Authorization: Bearer ", ""))
  await expect(second.getByRole("alert")).toContainText("This is an agent's key.")
  await signIn(second, first)
  await expect(sidebar(second).getByRole("link", { name: "Meadow", exact: true })).toBeVisible({ timeout: 15_000 })

  await opened(page, `${installed.address}/models`)
  await press(page, "New owner's key…")
  await press(page, "Make a new key")
  const next = await takeKey(page)
  await expect(second.getByText("This browser is signed out.")).toBeVisible({ timeout: 15_000 })
  await createType(second, "Brook")
  // Another tab of that browser can't sign in while this page syncs with the old key.
  const beside = await second.context().newPage()
  await beside.goto(installed.address)
  await signIn(beside, next)
  await expect(beside.getByRole("alert")).toContainText("Close the other page of Knowledge OS in this browser first. What you changed there is kept.")
  await leave(second, async () => {
    await second.getByRole("button", { name: "Sign in", exact: true }).click()
    await second.getByLabel("Your key").waitFor()
  })
  await beside.getByRole("button", { name: "Look again", exact: true }).click()
  await expect(sidebar(page).getByRole("link", { name: "Brook", exact: true })).toBeVisible({ timeout: 15_000 })

  await press(page, "Take away: Invented agent")
  await press(page, "Take away")
  await expect(keys(page)).toContainText("No agent has a key yet.")
  await press(page, "Turn off access keys…")
  await press(page, "Turn off")
  await expect(keys(page).getByRole("button", { name: "Turn on access keys…" })).toBeVisible()
  expect(await installed.status("/folders")).toBe(200)
  await second.context().close()
})

test("a page of another local server shows nothing of the library in a frame, also where this browser kept the page from before the keys", async ({ context, installed, page }) => {
  test.setTimeout(60_000)
  const other = createHttpServer((_, response) => {
    response.setHeader("content-type", "text/html")
    response.end(`<!doctype html><iframe src="${installed.address}/models" width="1200" height="700"></iframe>`)
  }).listen(0, "127.0.0.1")
  await once(other, "listening")
  const address = `http://127.0.0.1:${(other.address() as { port: number }).port}`
  const framed = page.frameLocator("iframe")
  try {
    await page.goto(address)
    await expect(framed.getByRole("button", { name: "Turn on access keys…" })).toBeVisible({ timeout: 15_000 })
    await page.goto("about:blank")
    await turnOn(await context.newPage(), installed.address)
    // Back takes the page as the browser kept it. Opened anew, the browser asks whether it changed and keeps its former headers.
    for (const open of [() => page.goBack(), () => page.goto(address)]) {
      await open()
      await expect(framed.getByText("This Knowledge OS is closed with an access key.")).toBeVisible({ timeout: 15_000 })
      await expect(framed.getByRole("region", { name: "Access keys" })).toHaveCount(0)
    }
  } finally {
    other.close()
    other.closeAllConnections()
  }
})

test("a window that keeps nothing says why the right key does not open it", async ({ browser, installed, page }) => {
  const key = await turnOn(page, installed.address)
  const context = await browser.newContext()
  // As a private window of WebKit, whose storage is empty after a reload.
  await context.addInitScript(() => void caches.delete("knowledge-os-access"))
  const closed = await context.newPage()
  await closed.goto(installed.address)
  await expect(closed.getByLabel("Your key")).toBeVisible()
  await expect(closed.getByRole("alert")).toHaveText("")
  await signIn(closed, key)
  await expect(closed.getByRole("alert")).toHaveText("This window does not keep the key. Open Knowledge OS in an ordinary window.", { timeout: 15_000 })
  await context.close()
})

test("a damaged file of keys lets nobody in and says so, and without it the page opens by itself", async ({ installed, page }) => {
  await writeFile(installed.file, `{"version":1,"id":"3f9a`)
  await page.goto(installed.address)
  await expect(page.getByRole("alert")).toContainText("The keys' file cannot be read, so nobody is let in. See below.")
  await expect(page.getByText("open the file “Состояние”")).toBeVisible()
  await rm(installed.file)
  await page.evaluate(() => window.dispatchEvent(new Event("focus")))
  await expect(sidebar(page)).toBeVisible({ timeout: 15_000 })
})
