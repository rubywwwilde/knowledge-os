// The speed check of MAR-178, run with `pnpm -F @knowledge-os/web perf` (or this file alone, with
// `pnpm -F @knowledge-os/web perf tables`): a folder of 10,000 files on its page and on `#file`'s.
// docs/architecture.md has the protocol and the results.
//
// The issue's bar: the first screen of rows of 10,000 files shows within a few seconds, read here
// as five, and a pass of the folder watch that records 1,000 more files leaves an open page
// usable. The check fails on the first, when 200 or more rows are drawn, when the last row or a
// sort's new first row can't be reached, and when a column's menu doesn't open within a minute
// after the 1,000 more files. The main thread's longest tasks are reported, with no bar of their
// own, since how long a task may take for a page to stay usable isn't something the issue says.
//
// The files are written into the watched folder, 100 to a subfolder, so the server records them
// as it would a person's folder, and the browser opens once the server has them all, as a device
// does that comes back to a Lake that grew meanwhile. It is measured once it has pulled them all.
//
// The main thread's tasks are those Chrome reports as long tasks, over 50 ms: shorter ones aren't
// reported, so "none" means none over 50 ms.
import type { Page } from "@playwright/test"
import { mkdir, writeFile } from "node:fs/promises"
import { join } from "node:path"
import { expect, type Lake, test } from "../fixtures.ts"
import { sidebar } from "../steps.ts"

const FILES = 10_000
const MORE = 1_000
const PER_FOLDER = 100
// "Within a few seconds".
const FIRST_ROWS_MS = 5_000
// With PROFILE=<file>, a CPU profile of the main thread while the 1,000 files arrive is written
// there, for Chrome's DevTools.
// @effect-diagnostics-next-line processEnv:off
const profileTo = process.env["PROFILE"]

test.use({ watch: true })

// Files `from` to `from + count`, each a few bytes, in subfolders of 100.
const writeFiles = async (folder: string, from: number, count: number) => {
  for (let i = from; i < from + count; i += PER_FOLDER) {
    const subfolder = join(folder, `d${String(i / PER_FOLDER).padStart(3, "0")}`)
    await mkdir(subfolder, { recursive: true })
    await Promise.all(
      Array.from({ length: Math.min(PER_FOLDER, from + count - i) }, (_, j) =>
        writeFile(join(subfolder, `f${String(i + j).padStart(5, "0")}.md`), `file ${i + j}`))
    )
  }
}

// Waits until the server's Lake has `count` files.
const recorded = async (lake: Lake, count: number) => {
  await expect.poll(
    async () => (await lake.mcp.call("list_objects", { typeId: "system:file" })).objects.length,
    { timeout: 600_000, intervals: [2_000] }
  ).toBe(count)
}

interface Task {
  readonly start: number
  readonly duration: number
}

declare global {
  interface Window {
    __tasks: Array<Task>
    __shown?: number
    __firstRow?: number
  }
}

// Every long task of the page, from its start, and when a table's first row came into it.
const notePage = () => {
  window.__tasks = []
  new PerformanceObserver((list) => {
    for (const entry of list.getEntries()) window.__tasks.push({ start: entry.startTime, duration: entry.duration })
  }).observe({ type: "longtask", buffered: true })
  const rows = new MutationObserver(() => {
    if (document.querySelector("tr.kos-row") === null) return
    rows.disconnect()
    requestAnimationFrame(() => setTimeout(() => (window.__firstRow = performance.now())))
  })
  rows.observe(document, { childList: true, subtree: true })
}

// The long tasks since `from`, in ms of the page's clock, summed up.
const tasksSince = async (page: Page, from: number) => {
  const tasks = await page.evaluate((from) => window.__tasks.filter((task) => task.start >= from), from)
  if (tasks.length === 0) return "no task over 50 ms"
  const longest = Math.max(...tasks.map((task) => task.duration))
  const total = tasks.reduce((sum, task) => sum + task.duration, 0)
  return `longest task ${longest.toFixed(0)} ms, ${tasks.length} over 50 ms, ${total.toFixed(0)} ms in them`
}

const now = (page: Page) => page.evaluate(() => performance.now())

// The time from the next click to the frame after a row of the table `caption` is in the page.
const untilRows = async (page: Page, caption: string, click: () => Promise<void>): Promise<number> => {
  await page.evaluate((caption) => {
    delete window.__shown
    document.addEventListener("click", (event) => {
      const start = event.timeStamp
      const found = () =>
        [...document.querySelectorAll("table")].some((table) =>
          table.caption?.textContent === caption && table.querySelector("tr.kos-row") !== null
        )
      const done = () => requestAnimationFrame(() => setTimeout(() => (window.__shown = performance.now() - start)))
      if (found()) return done()
      const observer = new MutationObserver(() => {
        if (!found()) return
        observer.disconnect()
        done()
      })
      observer.observe(document.body, { childList: true, subtree: true })
    }, { capture: true, once: true })
  }, caption)
  await click()
  await page.waitForFunction(() => window.__shown !== undefined, undefined, { timeout: 120_000, polling: 50 })
  return page.evaluate(() => window.__shown!)
}

const report = (line: string) => {
  console.log(line)
  test.info().annotations.push({ type: "result", description: line })
}

test("a folder of 10,000 files opens with its first rows within seconds, and its last rows are reached", async ({ lake, open, page }) => {
  test.setTimeout(1_800_000)
  let started = Date.now()
  await writeFiles(lake.folder, 0, FILES)
  await recorded(lake, FILES)
  report(`The server recorded ${FILES} files in ${((Date.now() - started) / 1000).toFixed(0)} s`)

  await page.addInitScript(notePage)
  started = Date.now()
  await open("/")
  await sidebar(page).getByRole("link", { name: "folder", exact: true }).click()
  await page.getByRole("link", { name: "Open folder", exact: true }).click()
  // The Tree tab until the browser has every file: it shows 100 subfolders, not the files.
  const tabs = page.getByRole("navigation", { name: "Files of folder" })
  await tabs.getByRole("link", { name: /^Tree/ }).click()
  const tableTab = tabs.getByRole("link", { name: /^Table/ })
  await expect(tableTab).toContainText(String(FILES), { timeout: 900_000 })
  report(`The browser pulled them in ${((Date.now() - started) / 1000).toFixed(0)} s`)

  let from = await now(page)
  const folderRows = await untilRows(page, "Files of folder", () => tableTab.click())
  report(`Folder's page, Table tab: first rows in ${folderRows.toFixed(0)} ms; ${await tasksSince(page, from)}`)

  from = await now(page)
  const fileRows = await untilRows(page, "Objects of #file", () => sidebar(page).getByRole("link", { name: "file", exact: true }).click())
  report(`#file's page: first rows in ${fileRows.toFixed(0)} ms; ${await tasksSince(page, from)}`)

  const table = page.getByRole("table", { name: "Objects of #file" })
  // The header, every file and "Upload file".
  // Right after the page opened, as after each heavy step below, with time to spare: a check that
  // waits only as long as the end-to-end tests do can fail on a busy machine.
  await expect(table).toHaveAttribute("aria-rowcount", String(FILES + 2), { timeout: 60_000 })
  const drawn = await table.locator("tr.kos-row").count()
  report(`#file's page draws ${drawn} of its ${FILES} rows`)
  expect(drawn).toBeLessThan(200)

  // The page opened afresh: the app starts, opens the browser's copy of the Lake and draws.
  await page.reload()
  await expect(table.locator("tr.kos-row").first()).toBeVisible({ timeout: 120_000 })
  await page.waitForFunction(() => window.__firstRow !== undefined)
  const reloaded = await page.evaluate(() => window.__firstRow!)
  report(`#file's page reloaded: first rows ${reloaded.toFixed(0)} ms after the navigation started; ${await tasksSince(page, 0)}`)

  // Scrolled to its end, the table shows its last rows.
  from = await now(page)
  await page.getByRole("button", { name: "Upload file" }).scrollIntoViewIfNeeded()
  const last = table.locator(`tr[aria-rowindex="${FILES + 1}"]`)
  await expect(last).toBeInViewport({ timeout: 30_000 })
  await expect(last.getByRole("link", { name: /^Open f\d{5}\.md$/ })).toBeVisible()
  report(`Scrolled to the end: the last row shows; ${await tasksSince(page, from)}`)

  // Sorted by path, from the facts of every file read in one query.
  from = await now(page)
  const firstRow = table.locator(`tr[aria-rowindex="2"]`)
  await page.getByRole("button", { name: "Path, column menu" }).click({ timeout: 30_000 })
  const sortStart = Date.now()
  await page.getByRole("menuitem", { name: "Sort descending" }).click()
  await expect(firstRow.getByRole("link", { name: `Open f${String(FILES - 1).padStart(5, "0")}.md`, exact: true })).toBeVisible({ timeout: 60_000 })
  report(`Sorted by path, descending: ${Date.now() - sortStart} ms to the new first row (Playwright's poll included); ${await tasksSince(page, from)}`)

  // A pass that records 1,000 more files while the folder's table is open.
  await sidebar(page).getByRole("link", { name: "folder", exact: true }).click()
  await page.getByRole("link", { name: "Open folder", exact: true }).click()
  await expect(page.getByRole("table", { name: "Files of folder" }).locator("tr.kos-row").first()).toBeVisible({ timeout: 60_000 })
  await page.waitForTimeout(2_000)
  from = await now(page)
  report(`Folder's page open, idle for 2 s before: ${await tasksSince(page, from - 2_000)}`)
  started = Date.now()
  const cdp = profileTo === undefined ? undefined : await page.context().newCDPSession(page)
  if (cdp !== undefined) {
    await cdp.send("Profiler.enable")
    await cdp.send("Profiler.setSamplingInterval", { interval: 1000 })
    await cdp.send("Profiler.start")
  }
  await writeFiles(lake.folder, FILES, MORE)
  await expect(tableTab).toContainText(String(FILES + MORE), { timeout: 600_000 })
  if (cdp !== undefined && profileTo !== undefined) {
    const { profile } = await cdp.send("Profiler.stop")
    await writeFile(profileTo, JSON.stringify(profile))
    await cdp.detach()
  }
  const took = (Date.now() - started) / 1000
  report(`${MORE} more files recorded and shown in ${took.toFixed(0)} s; ${await tasksSince(page, from)}`)
  // The page still answers: a column's menu opens.
  await page.getByRole("button", { name: "Size, column menu" }).click({ timeout: 60_000 })
  await expect(page.getByRole("menuitem", { name: "Sort ascending" })).toBeVisible({ timeout: 60_000 })

  expect(folderRows).toBeLessThan(FIRST_ROWS_MS)
  expect(fileRows).toBeLessThan(FIRST_ROWS_MS)
})
