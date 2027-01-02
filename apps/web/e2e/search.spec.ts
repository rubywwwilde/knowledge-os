// Search from the web app (SPEC-066): the page `/search`, and the passage a result opens in the Note panel.
//
// The e2e server runs with search and the pipeline off (e2e/childEnv.ts), so the tests that need an answer fake
// three paths in the browser with `page.route`: `POST /notes/search`, `POST /processing` and
// `GET /notes/<content ID>`. No production code changes for them. What this covers is the page, the passage address
// and the mark in the Note panel. Its limit: the Contents view (rows drawn as other text, a boundary moved to a
// row's edge) needs a verified enriched note, so it stays covered by src/notePassage.test.ts and by the live check;
// the real route and the module are covered by the server's tests and by a run on a real stand. The test on the
// disabled server below does use the real route.
import { createHash } from "node:crypto"
import type { Page, Route } from "@playwright/test"
import { expect, test } from "./fixtures.ts"
import { reload, sidebar } from "./steps.ts"

const sha = (bytes: Buffer): string => createHash("sha256").update(bytes).digest("hex")

const name = "Supply notes.md"
const file = Buffer.from("# Supply notes\n\nThe supplier delivers the goods in thirty days.\n")
const contentId = `sha256:${sha(file)}`

const passageText = "The Supplier delivers the Goods within 30 calendar days of the advance payment."
// A 4-byte character and two-byte Cyrillic before the passage, so its bytes and its characters differ.
const noteOf = (tail: string) => `# Supply contract\n\nПривет 😀 мир.\n\n${passageText}\n\n${tail}\n`
const note = noteOf("Penalty: 0.1% per day.")
const passage = { at: Buffer.byteLength(note.slice(0, note.indexOf(passageText))), bytes: Buffer.byteLength(passageText) }

const answerFor = (fileId: string, noteBytes: Buffer) => ({
  operationId: "6f1d2c9e-3b7a-4c55-9a21-0e8d4b6f7a13",
  search: { state: "ready" },
  index: { notes: 1, units: 3, pendingNotes: 0, pendingVectors: 0, complete: true },
  engines: { words: "used", exact: "no_terms", vectors: "used", reranker: "used" },
  notes: [{
    contentId,
    note: { contentId: `sha256:${sha(noteBytes)}`, epoch: 1, bytes: noteBytes.length },
    current: true,
    fileIds: [fileId],
    kind: "text",
    docType: "contract",
    topic: "Supply contract for office furniture",
    score: 3.412,
    units: [{
      unitId: "f12", family: "fragment", anchor: null,
      range: { offset: passage.at, bytes: passage.bytes },
      page: { first: 3, last: 3 },
      context: "Supply contract for office furniture · 4. Delivery",
      text: passageText,
      truncated: false,
      rank: 1, score: 3.412, relevance: 0.947,
      matched: ["words", "vector"], via: ["unit"]
    }]
  }]
})

// Uploads the invented file and returns its file ID, read from its page's address.
const upload = async (page: Page): Promise<string> => {
  await sidebar(page).getByRole("link", { name: "File", exact: true }).click()
  const [chooser] = await Promise.all([
    page.waitForEvent("filechooser"),
    page.getByRole("button", { name: "Upload file" }).click()
  ])
  await chooser.setFiles({ name, mimeType: "text/markdown", buffer: file })
  await page.getByRole("link", { name: `Open ${name}`, exact: true }).click()
  await expect(page).toHaveURL(/\/objects\/[^/?]+$/)
  return new URL(page.url()).pathname.split("/")[2]!
}

const json = (route: Route, body: unknown, status = 200) =>
  route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) })

const highlighted = (page: Page) =>
  page.evaluate(() => {
    const marks = CSS.highlights.get("kos-passage")
    return marks === undefined ? [] : [...marks].map((range) => range.toString())
  })

test("a search finds a note, and its passage opens in the Note panel, marked", async ({ open, page }) => {
  const errors: Array<string> = []
  page.on("pageerror", (error) => errors.push(error.message))
  await open("/")
  const fileId = await upload(page)

  // What the faked server holds now: the note and its digest, which a later step changes.
  let held = Buffer.from(note)
  let asked = 0
  await page.route((url) => url.pathname === "/notes/search", (route) => {
    asked++
    return json(route, answerFor(fileId, Buffer.from(note)))
  })
  await page.route((url) => url.pathname === "/processing", (route) => {
    const body = route.request().postDataJSON() as { versions: Array<{ contentId: string }> }
    return json(route, {
      pipeline: { state: "ready" },
      versions: body.versions.map((version) => ({
        contentId: version.contentId, state: "ready", final: true, note: true, noteSha256: sha(held)
      }))
    })
  })
  await page.route((url) => url.pathname.startsWith("/notes/sha256"), (route) =>
    json(route, { contentId, sha256: sha(held), markdown: held.toString() }))

  await sidebar(page).getByRole("link", { name: "Search", exact: true }).click()
  const field = page.getByRole("searchbox", { name: "Search the notes" })
  await expect(field).toBeFocused()
  await field.fill("when must the supplier deliver")
  await page.keyboard.press("Enter")

  await expect(page).toHaveURL(/\/search\?q=when%20must%20the%20supplier%20deliver$/)
  const result = page.getByRole("link", { name: passageText })
  await expect(result).toBeVisible()
  await expect(page.getByRole("link", { name, exact: true })).toBeVisible()
  await expect(page.getByText("words used · meaning used · reranker used")).toBeVisible()
  await expect(page.getByText("#1 · page 3 · score 3.41 · relevance 0.95 · words, meaning")).toBeVisible()
  expect(asked).toBe(1)

  // A reload asks again.
  await reload(page)
  await expect(field).toHaveValue("when must the supplier deliver")
  await expect(result).toBeVisible()
  expect(asked).toBe(2)

  await result.click()
  await expect(page).toHaveURL(new RegExp(`/objects/${fileId}\\?content=.*&note=.*&at=${passage.at}&bytes=${passage.bytes}$`))
  const panel = page.getByRole("region", { name: "Note", exact: true })
  await expect(panel.getByRole("status")).toContainText("Passage found by search: page 3")
  expect(await highlighted(page)).toEqual([passageText])
  await expect(panel.getByLabel("Note", { exact: true })).toBeFocused()

  // Back shows the results again with no new request.
  await page.goBack()
  await expect(page.getByRole("link", { name: passageText })).toBeVisible()
  expect(asked).toBe(2)
  expect(await highlighted(page)).toEqual([])

  // The note changed after the search indexed it: the panel says so, and marks nothing.
  held = Buffer.from(noteOf("Penalty: 0.2% per day."))
  await page.goForward()
  await reload(page)
  await expect(panel.getByRole("status")).toHaveText("This note changed after search indexed it; the passage may have moved.")
  expect(await highlighted(page)).toEqual([])

  // An address by hand: a passage past the note's end can't be placed.
  held = Buffer.from(note)
  await page.goto(`/objects/${fileId}?content=${contentId}&note=sha256:${sha(held)}&at=99999&bytes=10`)
  await expect(panel.getByRole("status")).toHaveText("The passage couldn't be placed in this note.")
  expect(await highlighted(page)).toEqual([])

  // A malformed address shows the page with no line about a passage.
  await page.goto(`/objects/${fileId}?content=nonsense&note=nonsense&at=1&bytes=1`)
  await expect(panel.getByLabel("Note", { exact: true })).toBeVisible()
  await expect(panel.getByRole("status")).toHaveCount(0)
  expect(errors).toEqual([])
})

test("the field on the first page searches", async ({ open, page }) => {
  await open("/")
  await page.getByRole("searchbox", { name: "Search the notes" }).fill("linen price")
  await page.keyboard.press("Enter")
  await expect(page).toHaveURL(/\/search\?q=linen%20price$/)
  await expect(page.getByRole("searchbox", { name: "Search the notes" })).toHaveValue("linen price")
  await expect(page.locator(".kos-search-state")).not.toHaveText("")
})

test("a result names the other files with the same content, also when its own file is lost", async ({ lake, open, page }) => {
  await open("/")
  const fileId = await upload(page)
  // The same bytes under another name, kept as a file of their own.
  await sidebar(page).getByRole("link", { name: "File", exact: true }).click()
  const [chooser] = await Promise.all([
    page.waitForEvent("filechooser"),
    page.getByRole("button", { name: "Upload file" }).click()
  ])
  await chooser.setFiles({ name: "Supply copy.md", mimeType: "text/markdown", buffer: file })
  await page.getByRole("button", { name: "Create separate copy" }).click()
  await page.getByRole("link", { name: "Open Supply copy.md", exact: true }).click()
  await expect(page).toHaveURL(/\/objects\/[^/?]+$/)
  const copyId = new URL(page.url()).pathname.split("/")[2]!

  await page.route((url) => url.pathname === "/notes/search", (route) => {
    const answer = answerFor(fileId, Buffer.from(note))
    return json(route, { ...answer, notes: answer.notes.map((hit) => ({ ...hit, fileIds: [fileId, copyId] })) })
  })
  await page.goto("/search?q=delivery")
  await expect(page.getByRole("link", { name: passageText })).toHaveCount(1)
  await expect(page.getByText("Same content in 1 more file: Supply copy.md", { exact: true })).toBeVisible()
  await page.getByRole("link", { name: "Supply copy.md", exact: true }).click()
  await expect(page).toHaveURL(new RegExp(`/objects/${copyId}$`))

  // The file the result is shown under goes to the trash; Back shows the remembered result, which still names the copy.
  await lake.mcp.call("trash", { id: fileId })
  await expect(page.getByRole("listitem").filter({ hasText: "In the trash" })).toHaveCount(1)
  await page.goBack()
  await expect(page.getByRole("link", { name: passageText })).toHaveCount(1)
  await expect(page.getByText("Same content in 1 more file: Supply copy.md", { exact: true })).toBeVisible()
})

test("a question of more than 1,000 characters is not sent", async ({ open, page }) => {
  let asked = 0
  await page.route((url) => url.pathname === "/notes/search", (route) => {
    asked++
    return json(route, {}, 500)
  })
  await open("/search")
  await page.getByRole("searchbox", { name: "Search the notes" }).fill("a".repeat(1001))
  await page.keyboard.press("Enter")
  await expect(page.getByRole("alert")).toHaveText("A question is at most 1,000 characters.")
  expect(asked).toBe(0)
})

test("a refused question shows the server's words, and Try again asks once more", async ({ open, page }) => {
  let asked = 0
  await page.route((url) => url.pathname === "/notes/search", (route) => {
    asked++
    return asked === 1 ? json(route, { message: "limit is out of range.", operationId: "op" }, 400) : route.abort()
  })
  await open("/search?q=anything")
  await expect(page.getByRole("alert")).toHaveText("limit is out of range.")
  await page.getByRole("button", { name: "Try again" }).click()
  await expect(page.getByRole("alert")).toHaveText("The server didn't answer.")
  expect(asked).toBe(2)
})

test("a server with search turned off says so, and keeps the question in the address", async ({ open, page }) => {
  const errors: Array<string> = []
  page.on("pageerror", (error) => errors.push(error.message))
  await open("/search?q=payment%20terms")
  await expect(page.getByText("Search is turned off on this server.")).toBeVisible()
  await expect(page.getByRole("alert")).toHaveCount(0)
  await reload(page)
  await expect(page.getByRole("searchbox", { name: "Search the notes" })).toHaveValue("payment terms")
  await expect(page.getByText("Search is turned off on this server.")).toBeVisible()
  await expect(page).toHaveURL(/\/search\?q=payment%20terms$/)
  expect(errors).toEqual([])
})

test("the results don't scroll the page sideways at 375 px", async ({ open, page }) => {
  await open("/")
  const fileId = await upload(page)
  await page.route((url) => url.pathname === "/notes/search", (route) => json(route, answerFor(fileId, Buffer.from(note))))
  await page.setViewportSize({ width: 375, height: 800 })
  await open("/search?q=delivery")
  await expect(page.getByRole("link", { name: passageText })).toBeVisible()
  const wide = await page.evaluate(() =>
    [document.documentElement, ...document.querySelectorAll(".kos-scroll, .kos-page")].some((element) =>
      element.scrollWidth > element.clientWidth
    )
  )
  expect(wide).toBe(false)
})

test("a note that is still being enriched keeps the person's scroll and focus while the page polls", async ({ open, page }) => {
  await open("/")
  const fileId = await upload(page)
  // A long note, so the passage lies below the first screen of the note's box.
  const filler = Array.from({ length: 80 }, (_, line) => `Filler line ${line}.`).join("\n")
  const long = `# Supply contract\n\n${filler}\n\n${passageText}\n\n${filler}\n`
  const bytes = Buffer.from(long)
  const at = Buffer.byteLength(long.slice(0, long.indexOf(passageText)))
  let polls = 0
  await page.route((url) => url.pathname === "/processing", (route) => {
    polls++
    const body = route.request().postDataJSON() as { versions: Array<{ contentId: string }> }
    return json(route, {
      pipeline: { state: "ready" },
      versions: body.versions.map((version) => ({
        contentId: version.contentId, state: "enriching", running: true, final: false, note: true, noteSha256: sha(bytes)
      }))
    })
  })
  await page.route((url) => url.pathname.startsWith("/notes/sha256"), (route) =>
    json(route, { contentId, sha256: sha(bytes), markdown: long }))
  await open(`/objects/${fileId}?content=${contentId}&note=sha256:${sha(bytes)}&at=${at}&bytes=${Buffer.byteLength(passageText)}`)
  const panel = page.getByRole("region", { name: "Note", exact: true })
  const text = panel.getByLabel("Note", { exact: true })
  await expect(panel.getByRole("status")).toContainText("Passage found by search")
  await expect(text).toBeFocused()
  expect(await text.evaluate((element) => element.scrollTop)).toBeGreaterThan(0)

  // The person scrolls the note to its top and moves to the name field; the polls that follow
  // change neither.
  await text.evaluate((element) => {
    element.scrollTop = 0
  })
  await page.getByLabel("Name", { exact: true }).focus()
  const before = polls
  await expect.poll(() => polls, { timeout: 15_000 }).toBeGreaterThanOrEqual(before + 3)
  await expect(page.getByLabel("Name", { exact: true })).toBeFocused()
  expect(await text.evaluate((element) => element.scrollTop)).toBe(0)
  await expect(panel.getByRole("status")).toContainText("Passage found by search")
  expect(await highlighted(page)).toEqual([passageText])
})

test("asking a question again sends a new request, and Back keeps the answer; a module that is starting is not kept", async ({ open, page }) => {
  let asked = 0
  const starting = new Set<string>(["b"])
  await page.route((url) => url.pathname === "/notes/search", (route) => {
    asked++
    const query = (route.request().postDataJSON() as { query: string }).query
    return json(route, {
      operationId: "o",
      search: starting.has(query) ? { state: "starting" } : { state: "ready" },
      index: { notes: 0, units: 0, pendingNotes: 0, pendingVectors: 0, complete: true },
      engines: { words: "used", exact: "used", vectors: "used", reranker: "used" },
      notes: []
    })
  })
  await open("/search")
  const field = page.getByRole("searchbox", { name: "Search the notes" })
  const ask = async (question: string) => {
    await field.fill(question)
    await page.keyboard.press("Enter")
    await expect(page).toHaveURL(new RegExp(`q=${question}$`))
  }
  // One live region stays on the page and says what happened. It is the page's own: the sidebar has a live region of
  // its own, the workspace switcher's.
  const live = page.getByRole("main").getByRole("status")
  await expect(live).toHaveCount(1)
  await ask("a")
  await expect(live).toContainText("Nothing found for “a”.")
  await ask("b")
  await expect(live).toContainText("Search is starting; try again in a few seconds.")
  expect(asked).toBe(2)
  // Back to a ready answer reads the memory; Back to one that was starting asks again.
  await page.goBack()
  await expect(live).toContainText("Nothing found for “a”.")
  expect(asked).toBe(2)
  await page.goForward()
  await expect(live).toContainText("starting")
  expect(asked).toBe(3)
  // The same question again, by Enter, asks again.
  await ask("a")
  await expect(live).toContainText("Nothing found for “a”.")
  await ask("c")
  await ask("a")
  expect(asked).toBe(6)
  await expect(live).toHaveCount(1)
})

test("a question of only spaces sends nothing and says what to do", async ({ open, page }) => {
  let asked = 0
  await page.route((url) => url.pathname === "/notes/search", (route) => {
    asked++
    return json(route, {}, 500)
  })
  await open("/search")
  await page.getByRole("searchbox", { name: "Search the notes" }).fill("   ")
  await page.keyboard.press("Enter")
  await expect(page.getByRole("main").getByRole("status")).toHaveText("Type a question to search.")
  expect(asked).toBe(0)
  await expect(page).toHaveURL(/\/search$/)
})

// The button "Write an answer" (SPEC-091). `GET /notes/answer` says the server can write one, `POST /notes/search` gives
// results, and `POST /notes/answer` is faked and counted: a second request about the same press would be paid for by the model
// and the day's cap, even when the page aborts it.
const writtenBody = {
  operationId: "w1",
  searchOperationId: "6f1d2c9e-3b7a-4c55-9a21-0e8d4b6f7a13",
  searchReused: true,
  answer: {
    state: "answered",
    statements: [{ id: "s1", text: "The supplier delivers within thirty days.", cites: [], facts: [], kinds: [], check: "not_needed", links: null }],
    missing: null,
    removed: 0,
    removedMeaning: 0,
    meaningCheck: { state: "not_needed" },
    graph: { state: "not_used", facts: [] },
    passages: []
  }
}

const fakeAnswers = async (page: Page) => {
  const posts: Array<{ graph: unknown; query: unknown }> = []
  // The browser's own count: a request the page aborts as it sends it never reaches the route below, but the server may still run it.
  const sent: Array<string> = []
  page.on("request", (request) => {
    if (request.method() === "POST" && new URL(request.url()).pathname === "/notes/answer") sent.push(request.postData() ?? "")
  })
  Object.defineProperty(posts, "sent", { value: sent })
  await page.route((url) => url.pathname === "/notes/answer", async (route) => {
    if (route.request().method() === "GET") return json(route, { state: "configured" })
    const body = route.request().postDataJSON() as { graph?: unknown; query?: unknown }
    posts.push({ graph: body.graph, query: body.query })
    // Slow enough that a second request would be sent while the first is still open.
    await new Promise((resolve) => setTimeout(resolve, 300))
    return json(route, writtenBody).catch(() => undefined)
  })
  await page.route((url) => url.pathname === "/notes/search", (route) => json(route, {
    operationId: "6f1d2c9e-3b7a-4c55-9a21-0e8d4b6f7a13",
    search: { state: "ready" },
    index: { notes: 0, units: 0, pendingNotes: 0, pendingVectors: 0, complete: true },
    engines: { words: "used", exact: "used", vectors: "used", reranker: "used" },
    notes: []
  }))
  return posts
}

const sentOf = (posts: unknown): Array<string> => (posts as { sent: Array<string> }).sent
const settle = (page: Page) => page.waitForTimeout(600)

test("one press of Write an answer sends one request with no graph, graph=1 sends one more asking for it, and Back to the address before shows the button with no request", async ({ open, page }) => {
  const posts = await fakeAnswers(page)
  await open("/search?q=delivery")
  const button = page.getByRole("button", { name: "Write an answer" })
  await expect(button).toBeVisible()
  await button.click()
  await expect(page).toHaveURL(/q=delivery&answer=1$/)
  await expect(page.getByText("The supplier delivers within thirty days.")).toBeVisible()
  await settle(page)
  expect(posts).toHaveLength(1)
  expect(sentOf(posts)).toHaveLength(1)

  expect(posts[0]!.graph).toBeUndefined()

  // The graph asked for on the same pressed answer: one more request, asking for the graph (SPEC-106).
  await page.evaluate(() => {
    history.pushState(null, "", `${location.pathname}${location.search}&graph=1`)
    dispatchEvent(new PopStateEvent("popstate"))
  })
  await expect(page).toHaveURL(/graph=1$/)
  await settle(page)
  await expect(page.getByText("The supplier delivers within thirty days.")).toBeVisible()
  expect(posts).toHaveLength(2)
  expect(sentOf(posts)).toHaveLength(2)
  expect(posts[1]!.graph).toBe(true)
  expect(sentOf(posts)).toHaveLength(2)

  // Back to the pressed address recalls the answer written without the graph; no request.
  await page.goBack()
  await expect(page).toHaveURL(/answer=1$/)
  await settle(page)
  await expect(page.getByText("The supplier delivers within thirty days.")).toBeVisible()
  expect(posts).toHaveLength(2)
  expect(sentOf(posts)).toHaveLength(2)

  // Back to the address before the press shows the button again, with no request.
  await page.goBack()
  await expect(page).toHaveURL(/q=delivery$/)
  await expect(button).toBeVisible()
  await settle(page)
  expect(posts).toHaveLength(2)
  expect(sentOf(posts)).toHaveLength(2)

  // Forward recalls the written answer from this tab, with no request.
  await page.goForward()
  await expect(page.getByText("The supplier delivers within thirty days.")).toBeVisible()
  await settle(page)
  expect(posts).toHaveLength(2)
  expect(sentOf(posts)).toHaveLength(2)
})

test("graph=0 in an address is retired: it sends no graph, as an address without it does (SPEC-106 AC-7)", async ({ open, page }) => {
  const posts = await fakeAnswers(page)
  await open("/search?q=delivery&answer=1&graph=0")
  await expect(page.getByText("The supplier delivers within thirty days.")).toBeVisible()
  await settle(page)
  expect(sentOf(posts)).toHaveLength(1)
  expect(posts[0]!.graph).toBeUndefined()
  expect(JSON.parse(sentOf(posts)[0]!)).not.toHaveProperty("graph")
})

// A refused answer says why (SPEC-106 AC-3). `POST /notes/answer` is faked, answering with the body of the case; the other
// paths as above.
const rejectedBody = (over: Record<string, unknown>) => ({
  ...writtenBody,
  answer: { ...writtenBody.answer, state: "rejected", statements: [], ...over }
})

const fakeRejected = async (page: Page, body: unknown) => {
  const queries: Array<string> = []
  await page.route((url) => url.pathname === "/notes/answer", (route) => {
    if (route.request().method() === "GET") return json(route, { state: "configured" })
    queries.push((route.request().postDataJSON() as { query: string }).query)
    return json(route, body)
  })
  await page.route((url) => url.pathname === "/notes/search", (route) => json(route, {
    operationId: "6f1d2c9e-3b7a-4c55-9a21-0e8d4b6f7a13",
    search: { state: "ready" },
    index: { notes: 0, units: 0, pendingNotes: 0, pendingVectors: 0, complete: true },
    engines: { words: "used", exact: "used", vectors: "used", reranker: "used" },
    notes: []
  }))
  return queries
}

const wrongLanguage = "The answer came back in another language than the question, so it is not shown."
const noStatements = "The model wrote no statement from the passages."
const noneShown = "No statement of the answer could be shown."

for (const [label, reason, words] of [
  ["Russian statements to an English question", "wrong_language", wrongLanguage],
  ["no statement with answerable true", "no_statements", noStatements]
] as const) {
  test(`a refused answer says why and asks again: ${label}`, async ({ open, page }) => {
    const queries = await fakeRejected(page, rejectedBody({ reason }))
    await open("/search?q=who%20is%20on%20the%20team%3F")
    await expect(page.getByText(words)).toBeVisible()
    await expect(page.getByText("could not be checked against the passages")).toHaveCount(0)
    expect(queries).toHaveLength(1)
    // One press, one request.
    await page.getByRole("button", { name: "Try again" }).click()
    await expect(page.getByText(words)).toBeVisible()
    await settle(page)
    expect(queries).toHaveLength(2)
    // The answer is not kept: another question, then Back and Forward, ask once each.
    const field = page.getByRole("searchbox", { name: "Search the notes" })
    await field.fill("other question?")
    await page.keyboard.press("Enter")
    await expect(page).toHaveURL(/q=other/)
    await settle(page)
    const before = queries.length
    await page.goBack()
    await expect(page.getByText(words)).toBeVisible()
    await settle(page)
    expect(queries.length - before).toBe(1)
    expect(queries.at(-1)).toBe("who is on the team?")
    await page.goForward()
    await expect(page.getByText(words)).toBeVisible()
    await settle(page)
    expect(queries.length - before).toBe(2)
    expect(queries.at(-1)).toBe("other question?")
  })
}

test("an answer refused because the model is held says so, with Try again, and never No answer this time (SPEC-106 AC-3)", async ({ open, page }) => {
  const queries = await fakeRejected(page, {
    ...writtenBody,
    answer: { ...writtenBody.answer, state: "unavailable", reason: "job_held", statements: [] }
  })
  await open("/search?q=who%20is%20on%20the%20team%3F")
  await expect(page.getByText("The model failed on an answer a moment ago, so this one was not asked. Try again shortly.")).toBeVisible()
  await expect(page.getByText("No answer this time")).toHaveCount(0)
  expect(queries).toHaveLength(1)
  await page.getByRole("button", { name: "Try again" }).click()
  await expect(page.getByText("The model failed on an answer a moment ago")).toBeVisible()
  await settle(page)
  expect(queries).toHaveLength(2)
})

test("an answer written while the index was still being built says so after its other lines and before Try again, and a search that found nothing says it alone (SPEC-068 Amendment 1, AC-18)", async ({ open, page }) => {
  const index = { pendingNotes: 2, pendingVectors: 1, complete: false }
  const wrong = await fakeRejected(page, { ...rejectedBody({ reason: "wrong_language" }), index })
  await open("/search?q=who%20is%20on%20the%20team%3F")
  const line = "Indexing wasn't finished (2 notes, 1 passage waiting): this answer may miss something."
  await expect(page.getByText(line)).toBeVisible()
  const block = page.getByRole("region", { name: "Answer" })
  const lines = await block.locator("p, button").allTextContents()
  expect(lines.slice(-2)).toEqual([line, "Try again"])
  expect(wrong).toHaveLength(1)
  // Nothing to write from while the index is incomplete: the heading and the line alone.
  await page.route((url) => url.pathname === "/notes/answer", (route) =>
    route.request().method() === "GET"
      ? json(route, { state: "configured" })
      : json(route, { ...writtenBody, index, answer: { ...writtenBody.answer, state: "no_passages", statements: [] } }))
  await open("/search?q=something%20unindexed%3F")
  const alone = "Indexing wasn't finished (2 notes, 1 passage waiting): the search may have missed what isn't indexed yet."
  await expect(page.getByText(alone)).toBeVisible()
  await expect(block.locator("p, button")).toHaveText([alone])
})

test("an answer whose statements were all removed says so, then the lines that say why (SPEC-106 AC-3)", async ({ open, page }) => {
  // The citation check removed them.
  await fakeRejected(page, rejectedBody({ reason: "all_statements_removed", removed: 2, removedMeaning: 0, meaningCheck: { state: "not_needed" } }))
  await open("/search?q=who%20is%20on%20the%20team%3F")
  await expect(page.getByText(noneShown)).toBeVisible()
  await expect(page.getByText("2 statements removed: not supported by the passages")).toBeVisible()
  await expect(page.getByText("the check did not confirm")).toHaveCount(0)
  await expect(page.getByRole("button", { name: "Try again" })).toHaveCount(0)
  await expect(page.getByText("could not be checked against the passages")).toHaveCount(0)
})

test("the meaning check's removals are named when it ran, and only its failure when it could not (SPEC-106 AC-3)", async ({ open, page }) => {
  await fakeRejected(page, rejectedBody({ reason: "all_statements_removed", removed: 2, removedMeaning: 2, meaningCheck: { state: "done" } }))
  await open("/search?q=who%20decided%3F")
  await expect(page.getByText(noneShown)).toBeVisible()
  await expect(page.getByText("The answer may be incomplete: 2 statements were removed, because the check did not confirm them in the sources. The passages found are below.")).toBeVisible()
  await expect(page.getByText("could not be checked this time")).toHaveCount(0)
})

test("when the meaning check could not run, only that line shows beside the removals (SPEC-106 AC-3)", async ({ open, page }) => {
  await fakeRejected(page, rejectedBody({ reason: "all_statements_removed", removed: 2, removedMeaning: 2, meaningCheck: { state: "failed" } }))
  await open("/search?q=who%20decided%3F")
  await expect(page.getByText(noneShown)).toBeVisible()
  await expect(page.getByText("The answer could not be checked this time, so nothing unchecked is shown")).toBeVisible()
  await expect(page.getByText("the check did not confirm")).toHaveCount(0)
  await expect(page.getByText("could not be checked against the passages")).toHaveCount(0)
})

test("a `missing` the check refused is said to be removed, and a half answer does not look whole (SPEC-325 AC-12)", async ({ open, page }) => {
  const removedLine = "A sentence about what the passages do not say was removed: the check did not confirm it."
  await fakeRejected(page, { ...writtenBody, answer: { ...writtenBody.answer, missingOutcome: "withheld_verdict", meaningCheck: { state: "done" } } })
  await open("/search?q=who%20decided%3F")
  await expect(page.getByText("The supplier delivers within thirty days.")).toBeVisible()
  await expect(page.getByText(removedLine)).toBeVisible()
})

test("a `missing` that was supported or unchecked has no removal line (SPEC-325 AC-12)", async ({ open, page }) => {
  await fakeRejected(page, { ...writtenBody, answer: { ...writtenBody.answer, missingOutcome: "supported", meaningCheck: { state: "done" } } })
  await open("/search?q=who%20decided%3F")
  await expect(page.getByText("The supplier delivers within thirty days.")).toBeVisible()
  await expect(page.getByText("A sentence about what the passages do not say was removed")).toHaveCount(0)
})

test("leaving a pressed answer for another question and coming back by Back or Forward asks for no answer of the other question", async ({ open, page }) => {
  const posts = await fakeAnswers(page)
  await open("/search?q=aaa")
  await page.getByRole("button", { name: "Write an answer" }).click()
  await expect(page).toHaveURL(/q=aaa&answer=1$/)
  await expect(page.getByText("The supplier delivers within thirty days.")).toBeVisible()
  await settle(page)
  expect(posts.map((post) => post.query)).toEqual(["aaa"])

  const field = page.getByRole("searchbox", { name: "Search the notes" })
  await field.fill("bbb")
  await page.keyboard.press("Enter")
  await expect(page).toHaveURL(/q=bbb$/)
  await expect(page.getByRole("button", { name: "Write an answer" })).toBeVisible()
  await settle(page)

  // Back: `q` and `answer` change together. The answer for aaa was written and is remembered, so it comes from the memory: no request at all, and none for bbb.
  await page.goBack()
  await expect(page).toHaveURL(/q=aaa&answer=1$/)
  await expect(page.getByText("The supplier delivers within thirty days.")).toBeVisible()
  await settle(page)
  expect(posts.map((post) => post.query)).toEqual(["aaa"])

  // Forward onto a pressed address from another question: from bbb to the address aaa&answer=1 (a link or a typed address), Back, Forward.
  await page.goBack()
  await expect(page).toHaveURL(/q=aaa$/)
  await page.goForward()
  await expect(page).toHaveURL(/q=aaa&answer=1$/)
  await field.fill("bbb")
  await page.keyboard.press("Enter")
  await expect(page).toHaveURL(/q=bbb$/)
  await page.evaluate(() => {
    history.pushState(null, "", "/search?q=aaa&answer=1")
    dispatchEvent(new PopStateEvent("popstate"))
  })
  await expect(page.getByText("The supplier delivers within thirty days.")).toBeVisible()
  await page.goBack()
  await expect(page).toHaveURL(/q=bbb$/)
  await settle(page)
  await page.goForward()
  await expect(page).toHaveURL(/q=aaa&answer=1$/)
  await expect(page.getByText("The supplier delivers within thirty days.")).toBeVisible()
  await settle(page)
  expect(posts.map((post) => post.query)).toEqual(["aaa"])
  // Every request the browser sent, aborted ones too: one, for aaa.
  expect(sentOf(posts)).toHaveLength(1)
  expect(sentOf(posts)[0]).toContain("aaa")
})

test("arriving on a pressed address, searching another question and going Back asks for nothing of the other question", async ({ open, page }) => {
  const posts = await fakeAnswers(page)
  // Arrives on the pressed address by its address, not by the button.
  await open("/search?q=aaa&answer=1")
  await expect(page.getByText("The supplier delivers within thirty days.")).toBeVisible()
  await settle(page)
  const before = sentOf(posts).length
  const field = page.getByRole("searchbox", { name: "Search the notes" })
  await field.fill("bbb")
  await page.keyboard.press("Enter")
  await expect(page).toHaveURL(/q=bbb$/)
  await settle(page)
  await page.goBack()
  await expect(page).toHaveURL(/q=aaa&answer=1$/)
  await expect(page.getByText("The supplier delivers within thirty days.")).toBeVisible()
  await settle(page)
  // Whatever was asked after the arrival was asked for aaa only.
  expect(sentOf(posts).slice(before).filter((body) => body.includes("bbb"))).toEqual([])
})
