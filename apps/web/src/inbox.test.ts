import { afterEach, assert, beforeEach, describe, it, vi } from "@effect/vitest"
import {
  applyBody,
  busyRetryWait,
  createInboxSummary,
  decisionBody,
  fetchEntry,
  fetchInbox,
  type InboxDeps,
  postApply,
  postDecision,
  summaryEvery
} from "./inbox.ts"

const setup = (answer: (method: string, path: string, body: unknown) => { status: number; body?: unknown } | "down") => {
  const asked: Array<{ method: string; path: string; body: unknown }> = []
  let hidden = false
  let onVisible: () => void = () => {}
  const deps: InboxDeps & { hidden: () => boolean; onVisible: (callback: () => void) => () => void } = {
    fetch: (input, init) => {
      const body = typeof init.body === "string" ? JSON.parse(init.body) : undefined
      asked.push({ method: init.method ?? "GET", path: input, body })
      const next = answer(init.method ?? "GET", input, body)
      if (next === "down") return Promise.reject(new Error("down"))
      return Promise.resolve(Response.json(next.body ?? {}, { status: next.status }))
    },
    setTimeout: (callback, ms) => globalThis.setTimeout(callback, ms),
    clearTimeout: (handle) => globalThis.clearTimeout(handle as ReturnType<typeof setTimeout>),
    hidden: () => hidden,
    onVisible: (callback) => {
      onVisible = callback
      return () => {}
    }
  }
  return { deps, asked, hide: (value: boolean) => { hidden = value }, show: () => { hidden = false; onVisible() } }
}

beforeEach(() => {
  vi.useFakeTimers()
})
afterEach(() => {
  vi.useRealTimers()
})

describe("the Inbox requests", () => {
  it("builds a decision body from the action, with the person's words only when given, and never `by`", () => {
    assert.deepStrictEqual(decisionBody("P-1", { action: "accept" }, "  "), { entry: "P-1", action: "accept" })
    assert.deepStrictEqual(decisionBody("P-1", { action: "accept", name: "Co-op", definition: "A shop." }, " because "),
      { entry: "P-1", action: "accept", name: "Co-op", definition: "A shop.", basis: "because" })
    assert.deepStrictEqual(decisionBody("P-1", { action: "merge", into: "organization" }, ""), { entry: "P-1", action: "merge", into: "organization" })
    assert.deepStrictEqual(decisionBody("P-1", { action: "reject" }, ""), { entry: "P-1", action: "reject" })
    for (const action of ["defer", "reopen"] as const) assert.notProperty(decisionBody("P-1", { action }, "x"), "by")
  })

  it("builds an apply body: the digest, the way, and the notes shown only for a re-read", () => {
    const digest = "b".repeat(64)
    assert.deepStrictEqual(applyBody(digest, "no_backfill", 5, ""), { preview: digest, way: "no_backfill" })
    assert.deepStrictEqual(applyBody(digest, "backfill", 5, "go"), { preview: digest, way: "backfill", maxCalls: 5, basis: "go" })
  })

  it("answers a done decision, a refusal and a graph that did not answer", async () => {
    const server = setup((_method, _path, body) => {
      const entry = (body as { entry: string }).entry
      if (entry === "done") return { status: 200, body: { entry, status: "accepted", openRelease: 2 } }
      if (entry === "taken") return { status: 409, body: { reason: "name_taken", entry } }
      if (entry === "bad") return { status: 400, body: { message: "no", field: "into" } }
      if (entry === "slow") return { status: 502, body: { reason: "graph_timeout" } }
      return "down"
    })
    const done = await postDecision(server.deps, "done", { action: "accept" }, "")
    assert.strictEqual(done.kind === "answer" && done.answer.openRelease, 2)
    const taken = await postDecision(server.deps, "taken", { action: "accept" }, "")
    assert.strictEqual(taken.kind === "refused" && taken.refusal.reason, "name_taken")
    const bad = await postDecision(server.deps, "bad", { action: "accept" }, "")
    assert.strictEqual(bad.kind === "refused" && bad.refusal.reason, "bad_request")
    assert.strictEqual((await postDecision(server.deps, "slow", { action: "accept" }, "")).kind, "failed")
    assert.strictEqual((await postDecision(server.deps, "gone", { action: "accept" }, "")).kind, "failed")
    assert.strictEqual(server.asked[0]!.path, "/graph/inbox/decision")
  })

  it("starts an apply only on 202, and shows a stale digest as a refusal", async () => {
    const server = setup((_method, _path, body) =>
      (body as { way: string }).way === "backfill" ? { status: 409, body: { reason: "preview_stale" } } : { status: 202, body: { operationId: "op-1" } }
    )
    const started = await postApply(server.deps, "d".repeat(64), "no_backfill", undefined, "")
    assert.strictEqual(started.kind === "answer" && started.answer.operationId, "op-1")
    const stale = await postApply(server.deps, "d".repeat(64), "backfill", 3, "")
    assert.strictEqual(stale.kind === "refused" && stale.refusal.reason, "preview_stale")
  })

  it("reads an entry out of its envelope, and the inbox view as the server gives it", async () => {
    const server = setup((_method, path) =>
      path.endsWith("/graph/inbox")
        ? { status: 200, body: { available: false, reason: "graph_not_set_up" } }
        : { status: 200, body: { available: true, entry: { entry: "P-1", kind: "object_type", name: "A", origin: "model", status: "pending", notes: 1, instances: 1 } } }
    )
    const entry = await fetchEntry(server.deps, "P-1")
    assert.strictEqual(entry.kind === "answer" && entry.answer.name, "A")
    const inbox = await fetchInbox(server.deps)
    assert.strictEqual(inbox.kind === "answer" && inbox.answer.reason, "graph_not_set_up")
  })
})

describe("the sidebar's count", () => {
  it("asks when opened, every 60 s while visible, none while hidden, and once when shown again", async () => {
    const server = setup(() => ({ status: 200, body: { available: true, pending: 3 } }))
    const summary = createInboxSummary(server.deps)
    const close = summary.open()
    await vi.advanceTimersByTimeAsync(0)
    assert.strictEqual(summary.pending(), 3)
    assert.strictEqual(server.asked.length, 1)
    await vi.advanceTimersByTimeAsync(summaryEvery)
    assert.strictEqual(server.asked.length, 2)
    server.hide(true)
    await vi.advanceTimersByTimeAsync(summaryEvery * 3)
    assert.strictEqual(server.asked.length, 3)
    server.show()
    await vi.advanceTimersByTimeAsync(0)
    assert.strictEqual(server.asked.length, 4)
    close()
  })

  it("shows no badge when the graph is unavailable or does not answer, and asks again at once after a decision", async () => {
    let state: "unavailable" | "down" | "ok" = "unavailable"
    const server = setup(() =>
      state === "down" ? "down" : state === "unavailable" ? { status: 200, body: { available: false, reason: "graph_not_set_up" } } : { status: 200, body: { available: true, pending: 0 } }
    )
    const summary = createInboxSummary(server.deps)
    const close = summary.open()
    await vi.advanceTimersByTimeAsync(0)
    assert.strictEqual(summary.pending(), undefined)
    state = "down"
    await summary.refresh()
    assert.strictEqual(summary.pending(), undefined)
    state = "ok"
    await summary.refresh()
    assert.strictEqual(summary.pending(), 0)
    close()
  })

  it("keeps the last known count when the graph is busy or does not answer, and drops it when the inbox is unavailable", async () => {
    let state: "ok" | "busy" | "down" | "unavailable" = "ok"
    const server = setup(() =>
      state === "down" ? "down"
        : state === "busy" ? { status: 409, body: { reason: "graph_busy" } }
        : state === "unavailable" ? { status: 200, body: { available: false, reason: "graph_not_set_up" } }
        : { status: 200, body: { available: true, pending: 3 } }
    )
    const summary = createInboxSummary(server.deps)
    const close = summary.open()
    await vi.advanceTimersByTimeAsync(0)
    assert.strictEqual(summary.pending(), 3)
    state = "busy"
    await summary.refresh()
    assert.strictEqual(summary.pending(), 3)
    state = "down"
    await summary.refresh()
    assert.strictEqual(summary.pending(), 3)
    state = "unavailable"
    await summary.refresh()
    assert.strictEqual(summary.pending(), undefined)
    close()
  })
})

describe("busyRetryWait", () => {
  it("retries a busy read twice, after 1.5 s and 3 s, and nothing else", () => {
    assert.strictEqual(busyRetryWait(true, 0), 1_500)
    assert.strictEqual(busyRetryWait(true, 1), 3_000)
    assert.isUndefined(busyRetryWait(true, 2))
    assert.isUndefined(busyRetryWait(false, 0))
  })
})
