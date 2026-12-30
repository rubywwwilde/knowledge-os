// The library restored from a copy on Models → Storage and backup (SPEC-361): what the page says and asks from the first press to the end, without a
// reload and with one. The answers of the server about the restore are invented here; a real restore is tried on a Mac.
import type { Page } from "@playwright/test"
import { expect, test } from "./fixtures.ts"

const made = "2026-12-29T05:17:00.000Z"
const restoredAt = "2026-12-30T09:00:00.000Z"
const shown = (page: Page, iso: string) => page.evaluate((at) => new Date(at).toLocaleString(), iso)
const copy = (over: object = {}) => ({ id: "20261229T051700-abc123", date: made, bytes: 3.2e9, missing: 0, complete: true, problem: null, ...over })
const older = Array.from({ length: 11 }, (_, day) => copy({ id: `c${day}`, date: new Date(Date.parse(made) - (day + 1) * 86_400_000).toISOString() }))

interface World {
  restore: Record<string, unknown>
  /** The app is closed for the restore: nothing answers. */
  away: boolean
  /** How the server answers the next press. */
  press: { status: number; json: object }
  presses: Array<{ path: string; body: unknown }>
  readings: number
}
const setUp = async (page: Page, over: Record<string, unknown> = {}): Promise<World> => {
  const world: World = {
    away: false, press: { status: 202, json: { id: "r1" } }, presses: [], readings: 0,
    restore: { available: true, reason: null, copies: null, pending: null, answer: null, former: null, ...over }
  }
  const kinds: Record<string, string> = { look: "list", start: "restore", back: "back" }
  await page.route("**/configuration/models", (route) => world.away ? route.abort() : route.fallback())
  await page.route("**/operations/restore", (route) => {
    world.readings += 1
    return world.away ? route.abort() : route.fulfill({ json: world.restore })
  })
  await page.route(/\/operations\/restore\/(look|start|back)$/, (route) => {
    if (world.away) return route.abort()
    const path = route.request().url().split("/").pop()!
    world.presses.push({ path, body: route.request().postDataJSON() })
    if (world.press.status === 202) world.restore = { ...world.restore, pending: { id: "r1", kind: kinds[path], at: new Date().toISOString(), taken: true }, answer: null }
    return route.fulfill(world.press)
  })
  return world
}
const ended = (world: World, answer: object, over: object = {}) => {
  world.away = false
  world.restore = { ...world.restore, pending: null, answer: { id: "r1", kind: "restore", at: restoredAt, holds: true, copyDate: made, outcome: "done", reason: null, ...answer }, ...over }
}
const listed = (world: World, ...items: ReadonlyArray<object>) =>
  ended(world, { kind: "list", copyDate: null }, { copies: { at: restoredAt, total: items.length, items } })
const section = (page: Page) => page.locator("details").filter({ hasText: "Storage and backup" })
const openSection = async (page: Page) => { if (await section(page).getAttribute("open") === null) await section(page).locator("summary").click() }
const button = (page: Page, name: string | RegExp) => section(page).getByRole("button", { name, exact: true })
const slow = { timeout: 10_000 }
const seenAgain = async (page: Page, world: World) => {
  const readings = world.readings
  await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")))
  await expect.poll(() => world.readings).toBeGreaterThan(readings)
}
const lakeFolders = (page: Page) => page.evaluate(async () => {
  const names: Array<string> = []
  for await (const [name] of (await navigator.storage.getDirectory() as any).entries()) if (name.startsWith("livestore-")) names.push(name)
  return names.sort()
})
/** From the first press to the open list. */
const look = async (open: (path: string) => Promise<unknown>, page: Page, world: World, ...items: ReadonlyArray<object>) => {
  await open("/models")
  await openSection(page)
  await button(page, "Restore from a copy").click()
  await expect(section(page)).toContainText("Looking for the copies…")
  await expect(button(page, "Restore from a copy")).toBeDisabled()
  listed(world, ...items)
  await expect(button(page, "Look again")).toBeVisible(slow)
}

test("a copy is picked, asked about and restored, the page follows it over the closing and a reload, and leads back again", async ({ open, page }) => {
  test.setTimeout(60_000)
  const world = await setUp(page)
  await look(open, page, world, copy({ missing: 2, complete: false }), ...older)
  const date = await shown(page, made)
  const pick = button(page, `Restore this copy: ${date}`)
  await expect(section(page).getByRole("listitem")).toHaveCount(10)
  await expect(section(page).getByRole("listitem").first()).toContainText(`${date} · 3.2 GB · lacks 2 original files`)
  await button(page, "Show all 12 copies").click()
  await expect(section(page).getByRole("listitem")).toHaveCount(12)

  // Cancel has the focus, changes nothing and leads back to the whole list.
  await pick.focus()
  await page.keyboard.press("Enter")
  await expect(section(page)).toContainText(`The whole library, in all workspaces, goes back to how it was on ${date}.`)
  await expect(section(page).getByRole("listitem")).toHaveCount(0)
  await expect(button(page, "Cancel")).toBeFocused()
  await page.keyboard.press("Enter")
  await expect(section(page).getByRole("listitem")).toHaveCount(12)
  expect(world.presses.map(({ path }) => path)).toEqual(["look"])

  const folders = await lakeFolders(page)
  await pick.click()
  await button(page, "Restore").click()
  await expect(section(page)).toContainText("The restore is at work: the copy is checked, then Knowledge OS closes, opens again by itself and is checked too.")
  await expect(button(page, "Restore from a copy")).toBeDisabled()
  expect(world.presses.at(-1)).toEqual({ path: "start", body: { copy: "20261229T051700-abc123" } })
  world.away = true
  await expect(section(page)).toContainText("Knowledge OS is closed for the restore and opens again by itself. This page keeps looking.", slow)
  world.away = false
  await page.reload()
  await openSection(page)
  await expect(section(page)).toContainText("The restore is at work")
  ended(world, {}, { former: { kind: "restore", copyDate: made, at: restoredAt } })
  await expect(section(page)).toContainText(`The library is as it was on ${date}.`, slow)
  await expect(section(page)).toContainText("“Load restored history”")
  await expect(section(page)).toContainText(`This library was restored on ${await shown(page, restoredAt)} from the copy of ${date}.`)
  // This browser's own copy is not touched by the page.
  expect(folders.length).toBeGreaterThan(0)
  expect(await lakeFolders(page)).toEqual(folders)

  await button(page, "Go back to the library before that").click()
  await expect(section(page)).toContainText(`What was added or changed since ${await shown(page, restoredAt)} is not in the library before that.`)
  await expect(button(page, "Cancel")).toBeFocused()
  await button(page, "Go back").click()
  await expect(section(page)).toContainText("The change is at work")
  expect(world.presses.at(-1)).toEqual({ path: "back", body: {} })
  ended(world, { kind: "back", copyDate: null }, { former: { kind: "back", copyDate: null, at: restoredAt } })
  await expect(section(page)).toContainText("The library that was in use before is in use again.", slow)
  await expect(section(page)).toContainText("Reload this page.")
  await expect(section(page)).toContainText("You went back to this library on")
  await expect(button(page, "Open the other library again")).toBeEnabled()
})

test("a disk that is away gives its cause and no list, and an empty disk says so", async ({ open, page }) => {
  const world = await setUp(page, { copies: { at: made, total: 1, items: [copy()] } })
  await open("/models")
  await openSection(page)
  await button(page, "Restore from a copy").click()
  ended(world, { kind: "list", copyDate: null, outcome: "refused", reason: "disk_away" })
  await expect(section(page)).toContainText("The copies could not be listed. The disk with the copies isn't connected.", slow)
  await expect(section(page).getByRole("listitem")).toHaveCount(0)
  await button(page, "Restore from a copy").click()
  await expect(section(page)).not.toContainText("isn't connected")
  listed(world)
  await expect(section(page)).toContainText("There are no copies yet.", slow)
  await button(page, "Close").click()
  await expect(section(page)).not.toContainText("There are no copies yet.")
})

test("a restore that is not made says why and what is in use, also after it was cut", async ({ open, page }) => {
  test.setTimeout(60_000)
  const world = await setUp(page)
  await look(open, page, world, copy(), copy({ id: "c2", bytes: null, missing: null, complete: false, problem: "copy_damaged" }))
  await expect(section(page).getByRole("listitem").last()).toContainText("This copy is damaged and can't be restored.")
  await expect(section(page).getByRole("button", { name: /^Restore this copy/ })).toHaveCount(1)
  // Refused at the press: the question stays, with the cause under it.
  await section(page).getByRole("button", { name: /^Restore this copy/ }).click()
  world.press = { status: 422, json: { reason: "graph_running" } }
  await button(page, "Restore").click()
  await expect(section(page)).toContainText("Nothing was started. The graph is running")
  await expect(button(page, "Restore")).toBeEnabled()
  world.press = { status: 202, json: { id: "r1" } }
  await button(page, "Restore").click()
  await expect(section(page)).toContainText("The restore is at work")
  await expect(section(page)).not.toContainText("The graph is running")
  // The look was killed. The next one says what became of it, and the page shows that by itself.
  ended(world, { outcome: "cut" })
  await expect(section(page)).toContainText("The restore was interrupted, for example because this Mac went off. Nothing is lost.", slow)
  // A press before that is refused, and starts the look whose answer then takes the place of the refusal.
  world.press = { status: 409, json: { reason: "busy" } }
  await button(page, "Restore from a copy").click()
  await expect(section(page)).toContainText("The interrupted request is being looked at now. How it ended stands here after that.")
  ended(world, { outcome: "returned", reason: "interrupted" })
  await expect(section(page)).toContainText("The copy was not restored: the library you had is in use again.", slow)
  await expect(section(page)).not.toContainText("Nothing is lost.")
  await expect(section(page)).not.toContainText("is being looked at now")
})

test("a restore that the Mac going off has cut is told by a page that did not follow it, until something newer is asked for", async ({ open, page }) => {
  const world = await setUp(page, { copies: { at: made, total: 1, items: [copy()] }, former: { kind: "restore", copyDate: older[0]!.date, at: made } })
  ended(world, { outcome: "cut" })
  await open("/models")
  await openSection(page)
  await expect(section(page)).toContainText("The restore was interrupted, for example because this Mac went off. Nothing is lost.")
  world.press = { status: 409, json: { reason: "busy" } }
  await button(page, "Restore from a copy").click()
  await expect(section(page)).toContainText("The interrupted request is being looked at now.")
  // One reading without an answer does not end the wait for the true end, which stands after a reload too.
  world.away = true
  await expect(section(page)).toContainText("Knowledge OS is closed for the restore", slow)
  ended(world, { outcome: "returned", reason: "interrupted" })
  const told = "The copy was not restored: the library you had is in use again."
  await expect(section(page)).toContainText(told, slow)
  await page.reload()
  await openSection(page)
  await expect(section(page)).toContainText(`The last restore, from the copy of ${await shown(page, made)}, was asked for on ${await shown(page, restoredAt)}.`)
  await expect(section(page)).toContainText(told)
  await expect(section(page)).toContainText("It was interrupted, for example because this Mac went off. Try again.")
  await expect(section(page)).toContainText(`This library was restored on ${await shown(page, made)}`)
  world.press = { status: 202, json: { id: "r1" } }
  await button(page, "Restore from a copy").click()
  listed(world, copy())
  await expect(button(page, "Look again")).toBeVisible(slow)
  await expect(section(page)).not.toContainText("The last restore")
})

test("what a refused press says stays when the page hears only then of an older restore that was interrupted", async ({ open, page }) => {
  const world = await setUp(page)
  await open("/models")
  await openSection(page)
  await expect(button(page, "Restore from a copy")).toBeVisible()
  ended(world, { outcome: "returned", reason: "interrupted" })
  world.press = { status: 422, json: { reason: "insufficient_space" } }
  const readings = world.readings
  await button(page, "Restore from a copy").click()
  await expect.poll(() => world.readings).toBeGreaterThan(readings)
  await seenAgain(page, world)
  await expect(section(page)).toContainText("Nothing was started: this Mac's own disk is full.")
  await expect(section(page)).not.toContainText("The last restore")
})

test("a press while Knowledge OS is closed says so, keeps looking and says whether to press again", async ({ open, page }) => {
  const world = await setUp(page)
  await open("/models")
  await openSection(page)
  await expect(button(page, "Restore from a copy")).toBeVisible()
  world.away = true
  await button(page, "Restore from a copy").click()
  await expect(section(page)).toContainText("Knowledge OS doesn't answer. It may be closed for a copy. This page keeps looking.")
  await expect(button(page, "Restore from a copy")).toBeDisabled()
  world.away = false
  await expect(section(page)).toContainText("Knowledge OS answers again. It may not have taken your request: press again if you still need it.", slow)
  await expect(button(page, "Restore from a copy")).toBeEnabled()
})

test("a restore that keeps Knowledge OS closed for half an hour says where to look, and the page still follows it", async ({ open, page }) => {
  const world = await setUp(page, { copies: { at: made, total: 1, items: [copy()] }, pending: { id: "r1", kind: "restore", at: new Date().toISOString(), taken: true } })
  await page.clock.install()
  await open("/models")
  await openSection(page)
  await expect(section(page)).toContainText("The restore is at work")
  world.away = true
  await page.clock.runFor(3100)
  await expect(section(page)).toContainText("Knowledge OS is closed for the restore and opens again by itself.")
  // One reading a minute, as in a tab in the background.
  const minutes = async (count: number) => {
    for (let minute = 0; minute < count; minute++) {
      const readings = world.readings
      await page.clock.fastForward(60_000)
      await expect.poll(() => world.readings).toBeGreaterThan(readings)
    }
  }
  await minutes(28)
  await expect(section(page)).not.toContainText("half an hour")
  await minutes(3)
  await expect(section(page)).toContainText("A large library can take longer. Open «Состояние» in the folder “Knowledge OS” in your home folder: it says whether the restore still goes on.")
  await expect(section(page)).toContainText("This page keeps looking.")
  ended(world, {}, { former: { kind: "restore", copyDate: made, at: restoredAt } })
  await page.clock.runFor(3100)
  await expect(section(page)).toContainText("The library is as it was on")
  await expect(section(page)).not.toContainText("half an hour")
})

test("a workspace made after the copy says after the restore where its data is, and leads to the main page and the way back there", async ({ open, page, web }) => {
  test.setTimeout(60_000)
  const world = await setUp(page, { copies: { at: made, total: 1, items: [copy()] } })
  const answer = await fetch(`${web}/workspaces`, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ name: "Later", id: "later" }) })
  expect(answer.status).toBe(201)
  await open("/w/later/models")
  await openSection(page)
  await button(page, "Restore from a copy").click()
  listed(world, copy())
  await section(page).getByRole("button", { name: /^Restore this copy/ }).click(slow)
  await expect(section(page)).toContainText("Workspaces made since then leave the list. What is in them stays in the library of now.")
  await button(page, "Restore").click()
  await expect(section(page)).toContainText("The restore is at work")
  // The restored library, whose server knows no such workspace.
  let known = false
  await page.route("**/workspaces", async (route) => {
    const response = await route.fetch()
    const { workspaces } = await response.json() as { workspaces: ReadonlyArray<{ id: string }> }
    return route.fulfill({ response, json: { workspaces: workspaces.filter(({ id }) => known || id !== "later") } })
  })
  await page.route("**/w/later/**/*", (route) => known || route.request().resourceType() !== "fetch" ? route.fallback()
    : route.fulfill({ status: 404, json: { message: "The server has no such workspace." } }))
  ended(world, {}, { former: { kind: "restore", copyDate: made, at: restoredAt } })
  await expect(section(page)).toContainText("This workspace is not in the copy: it was made later. Its data is kept on this Mac, in the library of before.", slow)
  await expect(section(page)).not.toContainText("Knowledge OS is closed")
  await expect(button(page, "Restore from a copy")).toBeDisabled()
  // Somebody goes back on the main page: this page goes on by itself.
  known = true
  await expect(section(page)).not.toContainText("This workspace is not in the copy", slow)
  await expect(button(page, "Restore from a copy")).toBeEnabled()
  known = false
  await button(page, "Restore from a copy").click()
  await expect(section(page)).toContainText("This workspace is not in the copy")
  await section(page).getByRole("link", { name: "Open the main page" }).click()
  await expect(page).toHaveURL(`${web}/models`)
  await openSection(page)
  await expect(button(page, "Go back to the library before that")).toBeEnabled()
})

test("the page's own readings leave the focus and the list where they are, and an end that takes the pressed button away keeps the place", async ({ open, page }) => {
  const world = await setUp(page)
  await open("/models")
  await openSection(page)
  await button(page, "Restore from a copy").focus()
  await page.keyboard.press("Enter")
  await expect(section(page)).toContainText("Looking for the copies…")
  await expect(button(page, "Restore from a copy")).toBeFocused()
  listed(world, copy(), ...older)
  await expect(button(page, "Look again")).toBeVisible(slow)
  expect(await page.evaluate(() => document.activeElement?.querySelector("h3")?.textContent)).toBe("Restore")
  const pick = section(page).getByRole("button", { name: /^Restore this copy/ }).nth(3)
  await pick.focus()
  await pick.evaluate((element) => element.setAttribute("data-same", ""))
  await seenAgain(page, world)
  await seenAgain(page, world)
  await expect(pick).toHaveAttribute("data-same")
  await expect(pick).toBeFocused()
  // A focus elsewhere is not taken when a request of another page ends.
  const search = page.getByRole("navigation", { name: "Sidebar" }).getByRole("link", { name: "Search" })
  await search.focus()
  world.restore = { ...world.restore, pending: { id: "r2", kind: "restore", at: new Date().toISOString(), taken: true }, answer: null }
  await seenAgain(page, world)
  await expect(section(page)).toContainText("The restore is at work")
  ended(world, { id: "r2" }, { former: { kind: "restore", copyDate: made, at: restoredAt } })
  await expect(section(page)).toContainText("The library is as it was on", slow)
  await expect(search).toBeFocused()
})

test("an installation without the programs for it, or another device, shows nothing of it", async ({ open, page }) => {
  const world = await setUp(page, { available: false, reason: "not_set_up" })
  await open("/models")
  await openSection(page)
  await expect.poll(() => world.readings).toBeGreaterThan(0)
  await expect(section(page)).toContainText("Last verified backup")
  await expect(section(page)).not.toContainText("Bring the whole library back")
  await page.route("**/operations/restore", (route) => route.fulfill({ status: 403, body: "Forbidden" }))
  await page.reload()
  await openSection(page)
  await expect(section(page)).not.toContainText("Bring the whole library back")
})
