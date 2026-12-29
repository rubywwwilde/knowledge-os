// Tabs that come and go beside one that stays open (docs/architecture.md, "When a tab goes").
import { expect, test } from "./fixtures.ts"
import { createType, sidebar } from "./steps.ts"

test("after 60 loads in other tabs the first tab still saves, and the next tab opens", async ({ open, context }) => {
  test.setTimeout(120_000)
  const first = await context.newPage()
  await open("/", first)
  // Every load left two requests at the leading tab for good, and it took 100 at once: about the 50th load didn't open.
  // Six tabs load at the same time, to be quicker; in the end one of them crashes and the others are closed.
  const others = await Promise.all(Array.from({ length: 6 }, () => context.newPage()))
  for (let load = 0; load < 10; load++) await Promise.all(others.map((other) => open("/", other)))
  const [crashing, ...closing] = others
  const crashed = crashing!.waitForEvent("crash")
  void (await context.newCDPSession(crashing!)).send("Page.crash").catch(() => {})
  await crashed
  await Promise.all(closing.map((other) => other.close()))

  await createType(first, "saved after them")
  const next = await context.newPage()
  await open("/", next)
  await sidebar(next).getByRole("link", { name: "Library" }).click()
  await expect(next.getByLabel("Name of #saved after them")).toBeVisible()
})
