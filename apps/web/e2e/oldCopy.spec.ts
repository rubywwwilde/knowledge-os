// The notice about an old local copy of the Lake (src/lake/oldCopy.ts). After an installation switch the browser keeps the
// previous installation's copy, which may hold edits the server never took. These tests run a server that marks its
// installation (a `knowledge-os-store.json` record, which makes it send `x-kwiz-replica`), serve the app in front of it, and
// change the record between two visits of one browser: the Lake of the second installation is a new copy, and the first is "old".
import { expect, type BrowserContext, type Page, test as base } from "@playwright/test"
import { type ChildProcess, spawn } from "node:child_process"
import { once } from "node:events"
import { copyFile, mkdir, mkdtemp, rename, rm, writeFile } from "node:fs/promises"
import { createServer } from "node:net"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { fileURLToPath } from "node:url"
import { outDir, vite } from "./build.ts"
import { childEnv, pipelineEnv } from "./childEnv.ts"
import { createObject, createType, holdUp, openObject, openType, reload } from "./steps.ts"

const webDir = fileURLToPath(new URL("..", import.meta.url))
const serverDir = fileURLToPath(new URL("../../server", import.meta.url))
// Where to put screenshots of the notice, when asked for.
// @effect-diagnostics-next-line processEnv:off
const shots = process.env["OLD_COPY_SHOTS"]

const freePort = async (): Promise<number> => {
  const server = createServer()
  server.listen(0, "127.0.0.1")
  await once(server, "listening")
  const address = server.address()
  server.close()
  if (address === null || typeof address === "string") throw new Error("No port")
  return address.port
}

const reachable = async (url: string, child: ChildProcess) => {
  for (let tries = 0; tries < 300; tries++) {
    if (child.exitCode !== null) throw new Error(`exited with code ${child.exitCode}`)
    try {
      await fetch(url)
      return
    } catch {
      await new Promise((resolve) => setTimeout(resolve, 50))
    }
  }
  throw new Error(`${url} didn't start`)
}

const stop = async (child: ChildProcess | undefined) => {
  if (child === undefined || child.exitCode !== null || child.signalCode !== null) return
  const exited = once(child, "exit")
  child.kill("SIGTERM")
  await exited
}

interface App {
  readonly web: string
  // Starts the server as the installation `n` (a digit), stopping the one that ran. `earlier` is a version that can't read `aNewerType`.
  readonly installAs: (n: string, version?: "earlier") => Promise<void>
  // Stops the server: what a tab makes from now on stays unsent.
  readonly stopServer: () => Promise<void>
  // Puts a copy of the server's history in the place of the history, as a restore does: to every browser it is another one.
  readonly replaceHistory: () => Promise<void>
}

// What the server of an earlier version can't read: a type with this name, as if only a newer version made such a change. The
// server is the real one, and only its definition of a type's creation is narrower, so the refusal and the page are real too.
const aNewerType = "plays"
const earlierVersion = `
  import { registerHooks } from "node:module"
  registerHooks({
    load(url, context, next) {
      const loaded = next(url, context)
      if (!url.endsWith("/packages/lake/src/Schema.ts")) return loaded
      const type = /(typeId: Schema\\.Literal\\(SystemTypeId\\.type\\),\\s+name: Schema\\.String)/
      const source = String(loaded.source)
      if (!type.test(source)) throw new Error("The definition of a type's creation has changed: update oldCopy.spec.ts")
      return { ...loaded, source: source.replace(type, "$1.check(Schema.makeFilter((name) => name !== ${JSON.stringify(aNewerType).replaceAll('"', "'")}))") }
    }
  })`

const test = base.extend<{ app: App }>({
  app: async ({}, use) => {
    const root = await mkdtemp(join(tmpdir(), "kos-e2e-copy-"))
    const dataDir = join(root, "data")
    await mkdir(dataDir)
    const ports = { web: await freePort(), server: await freePort() }
    let server: ChildProcess | undefined
    const preview = spawn(process.execPath, [vite, "preview", "--outDir", outDir, "--port", String(ports.web), "--strictPort"], {
      cwd: webDir, env: childEnv({ PORT: String(ports.server) }), stdio: "ignore"
    })
    try {
      await reachable(`http://localhost:${ports.web}`, preview)
      await use({
        web: `http://localhost:${ports.web}`,
        stopServer: async () => {
          await stop(server)
          server = undefined
        },
        replaceHistory: async () => {
          await stop(server)
          server = undefined
          const history = join(dataDir, "sync.sqlite")
          await copyFile(history, `${history}.copy`)
          await rename(`${history}.copy`, history)
        },
        installAs: async (n, version) => {
          await stop(server)
          await writeFile(join(dataDir, "knowledge-os-store.json"), JSON.stringify({ format: 1, install: n.repeat(32), role: "data" }))
          const hook = version === undefined ? [] : ["--import", `data:text/javascript,${encodeURIComponent(earlierVersion)}`]
          server = spawn("node", [...hook, "src/main.ts"], {
            cwd: serverDir, env: childEnv({ PORT: String(ports.server), DATA_DIR: dataDir, ...pipelineEnv(false) }), stdio: "ignore"
          })
          await reachable(`http://127.0.0.1:${ports.server}/`, server)
        }
      })
    } finally {
      await stop(server)
      await stop(preview)
      await rm(root, { recursive: true, force: true })
    }
  }
})

const status = (page: Page) => page.getByRole("status").filter({ hasText: "previous installation" })
const opened = (page: Page) => expect(page.getByText("Opening the Knowledge Lake…")).toHaveCount(0, { timeout: 15_000 })

// A tab of the first installation, closed once its Lake holds a type. With `offline` the server stops after the Lake
// was received, so what it makes stays unsent; otherwise the test waits until another browser sees the type.
const firstInstallation = async (app: App, context: BrowserContext, offline: boolean) => {
  await app.installAs("1")
  const page = await context.newPage()
  await page.goto(app.web)
  await opened(page)
  if (offline) await app.stopServer()
  await createType(page, "books")
  // The page leaves only once the Lake has saved the change (steps.ts): closing at once could drop it before it was written.
  await reload(page)
  await opened(page)
  if (!offline) {
    const other = await context.browser()!.newContext()
    const elsewhere = await other.newPage()
    await elsewhere.goto(app.web)
    await opened(elsewhere)
    await elsewhere.getByRole("navigation", { name: "Sidebar" }).getByRole("link", { name: "Library" }).click()
    await expect(elsewhere.getByLabel("Name of #books")).toBeVisible()
    await other.close()
  }
  await page.close()
}

// Opens the app as the second installation. An old tab's shared worker takes a moment to end after its page closes, and
// while it lives the copy counts as held, so the page is opened again until the verdict is the bytes' own.
const secondInstallation = async (app: App, context: BrowserContext, answered: string) => {
  await app.installAs("2")
  const page = await context.newPage()
  for (let tries = 0; tries < 20; tries++) {
    await page.goto(app.web)
    await opened(page)
    // The copy is read once the Lake is open; its verdict is kept as soon as it is known.
    if ((await verdicts(page)).includes(answered)) return page
    await page.waitForTimeout(500)
  }
  throw new Error("The old copy was never read")
}

const oldFolders = (page: Page) => page.evaluate(async () => {
  const names: Array<string> = []
  for await (const [name] of (await navigator.storage.getDirectory() as any).entries()) if (name.startsWith("livestore-")) names.push(name)
  return names.sort()
})

const verdicts = (page: Page) => page.evaluate(() => localStorage.getItem("knowledge-os-old-copy-verdicts") ?? "{}")

test("changes the server never took are counted, and the notice can be closed for good", async ({ app, context }) => {
  await firstInstallation(app, context, true)
  const page = await secondInstallation(app, context, '"verdict":')
  const notice = status(page)
  await expect(notice).toContainText(/holds at least \d+ changes? from a previous installation that the server had not confirmed/)
  await expect(notice).toContainText("Do not start the old version yourself")
  expect(Number(/holds at least (\d+) change/.exec(await notice.innerText())?.[1])).toBeGreaterThan(0)
  const folders = await oldFolders(page)
  expect(folders.length).toBe(2)
  if (shots !== undefined) {
    await page.setViewportSize({ width: 1280, height: 700 })
    await page.screenshot({ path: `${shots}/desktop.png` })
    await page.setViewportSize({ width: 375, height: 700 })
    await page.screenshot({ path: `${shots}/narrow.png` })
  }
  // The button is reached by the keyboard, by its text.
  const close = notice.getByRole("button", { name: "Close" })
  await close.focus()
  await expect(close).toBeFocused()
  await page.keyboard.press("Enter")
  await expect(notice).toHaveCount(0)
  // It stays closed after a reload, and nothing was deleted. The verdict is forgotten before the page runs, so once it is
  // there again the page has read the copy anew: a notice for it would be drawn in that same turn, before the next look.
  await page.addInitScript(() => localStorage.removeItem("knowledge-os-old-copy-verdicts"))
  await page.reload()
  await opened(page)
  await expect.poll(() => verdicts(page)).toContain('"verdict":')
  await expect(notice).toHaveCount(0)
  expect(await oldFolders(page)).toEqual(folders)
})

test("the notice gives way to a change that waits to be saved, and is back once that is saved", async ({ app, context }) => {
  test.setTimeout(90_000)
  await firstInstallation(app, context, true)
  const leading = await secondInstallation(app, context, '"verdict":')
  const page = await context.newPage()
  await page.goto(app.web)
  await opened(page)
  await expect(status(page)).toBeVisible()
  await holdUp(leading, 20_000)
  await createType(page, "waiting")
  const waiting = page.getByRole("alert").filter({ hasText: "not saved in this browser yet" })
  await expect(waiting).toBeVisible({ timeout: 20_000 })
  await expect(status(page)).toHaveCount(0)
  await expect(waiting).toHaveCount(0, { timeout: 30_000 })
  await expect(status(page)).toBeVisible()
})

test("when the server has everything, there is no notice", async ({ app, context }) => {
  await firstInstallation(app, context, false)
  const page = await secondInstallation(app, context, '"verdict":0')
  await expect(status(page)).toHaveCount(0)
  expect((await oldFolders(page)).length).toBe(2)
})

// The alert of a page whose server got another history, and its buttons.
const stoppedPage = (page: Page) => {
  const alert = page.getByRole("alert").filter({ hasText: "history was replaced" })
  return {
    alert,
    load: alert.getByRole("button", { name: "Load restored history", exact: true }),
    remove: alert.getByRole("button", { name: "Delete and load the restored history" }),
    keep: alert.getByRole("button", { name: "Keep this copy" })
  }
}

// Makes "films" while the server is stopped, so it stays unsent, then replaces the server's history under the page.
const unsentThenReplaced = async (app: App, page: Page) => {
  await app.stopServer()
  await createType(page, "films")
  await reload(page)
  await opened(page)
  await app.replaceHistory()
  await app.installAs("1")
  await page.reload()
  await opened(page)
}

test("a restored history replaces this browser's copy only once that is confirmed", async ({ app, context }) => {
  // Three starts of a server and nine of the page.
  test.setTimeout(90_000)
  await app.installAs("1")
  const page = await context.newPage()
  await page.goto(app.web)
  await opened(page)
  await createType(page, "books")
  await reload(page)
  await opened(page)
  // The server holds "books" once another browser sees it; "films" is made while it is stopped.
  const elsewhere = await (await context.browser()!.newContext()).newPage()
  await elsewhere.goto(app.web)
  await opened(elsewhere)
  await elsewhere.getByRole("navigation", { name: "Sidebar" }).getByRole("link", { name: "Library" }).click()
  await expect(elsewhere.getByLabel("Name of #books")).toBeVisible()
  await elsewhere.context().close()
  await unsentThenReplaced(app, page)

  const { alert: stopped, keep, load, remove } = stoppedPage(page)
  const never = /At least \d+ changes? made in this browser never reached the server/
  await expect(stopped).toContainText(never, { timeout: 15_000 })
  await load.click()
  await expect(stopped).toContainText(/that never reached the server will be deleted from this browser/)
  // One click deleted nothing: declined, the copy still opens with "films" after a reload.
  await keep.click()
  await expect(remove).toHaveCount(0)
  await page.reload()
  await opened(page)
  await expect(stopped).toContainText(never, { timeout: 15_000 })
  await expect(page.getByLabel("Name of #films")).toBeVisible()
  await load.click()
  await remove.click()
  await expect(stopped).toHaveCount(0, { timeout: 15_000 })
  await expect(page.getByLabel("Name of #books")).toBeVisible()
  await expect(page.getByLabel("Name of #films")).toHaveCount(0)

  // The same with nothing unsent: the page has no number to tell, and one click still deletes nothing.
  await app.replaceHistory()
  await app.installAs("1")
  await page.reload()
  await opened(page)
  await expect(stopped).toBeVisible({ timeout: 15_000 })
  const folders = await oldFolders(page)
  await load.click()
  await expect(stopped).toContainText("If that history lacks a change, this copy may be the only one that has it")
  await expect(stopped).not.toContainText("never reached the server")
  expect(await oldFolders(page)).toEqual(folders)
  await remove.click()
  await expect(stopped).toHaveCount(0, { timeout: 15_000 })
  await expect(page.getByLabel("Name of #books")).toBeVisible()
})

test("when the copy gains changes after the question, a double click deletes nothing", async ({ app, context }) => {
  test.setTimeout(90_000)
  await app.installAs("1")
  const page = await context.newPage()
  await page.goto(app.web)
  await opened(page)
  await unsentThenReplaced(app, page)
  const { alert: stopped, load, remove } = stoppedPage(page)
  const atLeast = async () => Number(/At least (\d+) changes? made in this browser/.exec(await stopped.innerText())?.[1])
  await expect.poll(atLeast, { timeout: 15_000 }).toBeGreaterThan(0)
  const asked = await atLeast()
  await load.click()
  await expect(remove).toBeVisible()

  // Another tab opens the same copy while the server is away (only the answer that names the installation is served), and
  // adds a type to it.
  const registry = await fetch(`${app.web}/workspaces`)
  const answer = { status: registry.status, headers: Object.fromEntries(registry.headers), body: await registry.text() }
  await app.stopServer()
  const other = await context.newPage()
  await other.route("**/workspaces", (route) => route.fulfill(answer))
  await other.goto(app.web)
  await opened(other)
  await createType(other, "plays")
  await reload(other)
  await opened(other)
  await other.close()
  await app.installAs("1")

  const folders = await oldFolders(page)
  // A slow double click: the second press comes after the copy was read again.
  const button = (await remove.boundingBox())!
  const at = [button.x + button.width / 2, button.y + button.height / 2] as const
  await page.mouse.click(...at)
  await expect.poll(atLeast).toBeGreaterThan(asked)
  await page.mouse.click(...at)
  await page.waitForTimeout(1000)
  await expect(stopped).toBeVisible()
  await expect(remove).toHaveCount(0)
  expect(await atLeast()).toBeGreaterThan(asked)
  expect(await oldFolders(page)).toEqual(folders)
  // The first button asks about the copy as it is now.
  await load.click()
  await expect(remove).toBeVisible()
})

test("a tab left open while the server became another installation offers a reload, and keeps its copy", async ({ app, context }) => {
  await app.installAs("1")
  const page = await context.newPage()
  await page.goto(app.web)
  await opened(page)
  await app.stopServer()
  await createType(page, "films")
  // A name that was typed and not taken when the page stops.
  await page.getByRole("button", { name: "New type", exact: true }).click()
  const field = page.getByLabel("Name of the new type")
  await field.fill("half typed")
  // No reload: without a server the page could not open again, and this tab has to stay open.
  await app.installAs("2")
  const stopped = page.getByRole("alert").filter({ hasText: "The app now serves another installation" })
  await expect(stopped).toContainText("stays in this browser", { timeout: 15_000 })
  await expect(stopped).not.toContainText(/restored history|never reached the server|delete/)
  const folders = await oldFolders(page)
  // The page says that it takes no more changes, and it takes none: the name stays in the field.
  await expect(stopped).toContainText("This page takes no more changes.")
  await field.press("Enter")
  await expect(field).toHaveValue("half typed")
  await expect(page.getByLabel("Name of #half typed", { exact: true })).toHaveCount(0)
  // Nothing was unsaved at the stop, so the browser asks before the page is left only while the field holds that name.
  const asked: Array<string> = []
  page.on("dialog", (dialog) => {
    asked.push(dialog.type())
    void dialog.dismiss()
  })
  const again = stopped.getByRole("button", { name: "Reload", exact: true })
  await again.click()
  await expect.poll(() => asked).toEqual(["beforeunload"])
  await expect(field).toHaveValue("half typed")
  // Escape gives it up, here too, and then nothing is asked.
  await field.press("Escape")
  await expect(field).toHaveValue("")
  await again.click()
  await expect(status(page)).toContainText(/holds at least \d+ changes?/, { timeout: 15_000 })
  expect(await oldFolders(page)).toEqual(expect.arrayContaining(folders))
  await expect(stopped).toHaveCount(0)
  expect(asked).toEqual(["beforeunload"])
})

test("a stopped page asks before it is left while a picker holds typed text", async ({ app, context }) => {
  await app.installAs("1")
  const page = await context.newPage()
  await page.goto(app.web)
  await opened(page)
  await createType(page, "books")
  await openType(page, "books")
  await createObject(page, "Dune")
  await openObject(page, "Dune")
  await page.getByRole("button", { name: "Add a property to Dune" }).click()
  const picker = page.getByRole("combobox", { name: "Name of the new property" })
  await picker.fill("half typed")
  await app.stopServer()
  await app.installAs("2")
  const stopped = page.getByRole("alert").filter({ hasText: "The app now serves another installation" })
  await expect(stopped).toBeVisible({ timeout: 15_000 })
  await expect(picker).toHaveValue("half typed")
  const asked: Array<string> = []
  page.on("dialog", (dialog) => {
    asked.push(dialog.type())
    void dialog.dismiss()
  })
  await stopped.getByRole("button", { name: "Reload", exact: true }).click()
  await expect.poll(() => asked).toEqual(["beforeunload"])
  await expect(picker).toHaveValue("half typed")

  await picker.press("Escape")
  await expect(page.locator("[data-typed]")).toHaveCount(0)
  await stopped.getByRole("button", { name: "Reload", exact: true }).click()
  await expect(stopped).toHaveCount(0, { timeout: 15_000 })
  expect(asked).toEqual(["beforeunload"])
})

test("a change the running version can't read survives a reload, and is sent once when the newer version runs again", async ({ app, context }) => {
  test.setTimeout(90_000)
  await app.installAs("1", "earlier")
  const page = await context.newPage()
  await page.goto(app.web)
  await opened(page)
  await createType(page, aNewerType)
  const stopped = page.getByRole("alert").filter({ hasText: "a change made in a newer version of the app" })
  await expect(stopped).toContainText("Until then this browser keeps every change it holds", { timeout: 15_000 })
  await expect(page.getByRole("alert").filter({ hasText: "history was replaced" })).toHaveCount(0)
  // Nothing in it deletes the copy.
  await expect(stopped.getByRole("button")).toHaveText(["Reload"])
  if (shots !== undefined) await page.screenshot({ path: `${shots}/newer-change.png` })

  // Another browser's change meanwhile: the reload puts the unsent one on top of it, which rolls it back and writes it again.
  const elsewhere = await (await context.browser()!.newContext()).newPage()
  await elsewhere.goto(app.web)
  await opened(elsewhere)
  await createType(elsewhere, "meanwhile")
  await stopped.getByRole("button", { name: "Reload" }).click()
  await opened(page)
  await page.getByRole("navigation", { name: "Sidebar" }).getByRole("link", { name: "Library" }).click()
  await expect(page.getByLabel("Name of #meanwhile")).toBeVisible({ timeout: 15_000 })
  await expect(page.getByLabel(`Name of #${aNewerType}`)).toHaveCount(1)
  await expect(stopped).toBeVisible({ timeout: 15_000 })

  await app.installAs("1")
  await stopped.getByRole("button", { name: "Reload" }).click()
  await opened(page)
  await elsewhere.reload()
  await opened(elsewhere)
  await elsewhere.getByRole("navigation", { name: "Sidebar" }).getByRole("link", { name: "Library" }).click()
  await expect(elsewhere.getByLabel(`Name of #${aNewerType}`)).toHaveCount(1, { timeout: 15_000 })
  await elsewhere.context().close()
  await expect(stopped).toHaveCount(0)
})
