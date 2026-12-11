import { afterEach, assert, beforeEach, describe, it, vi } from "@effect/vitest"
import { createGraphRunStore, type GraphRunDeps, idleEvery, progressEvery, retryAfter } from "./graphRun.ts"

interface Control {
  answer: Record<string, unknown>
  fail: boolean
  hidden: boolean
  /** What `POST /graph/run` answers; the status is `202` or `409`. */
  post: { status: number; body: Record<string, unknown> } | undefined
  never: boolean
}

// A fake server: the status it answers, whether it fails, and what a press gets.
const setup = () => {
  const control: Control = { answer: { available: true }, fail: false, hidden: false, post: undefined, never: false }
  const asked: Array<{ method: string; path: string }> = []
  let onVisible: () => void = () => {}
  const deps: GraphRunDeps = {
    fetch: (input, init) => {
      asked.push({ method: init.method ?? "GET", path: input })
      if (control.never) return new Promise<Response>(() => {})
      if (control.fail) return Promise.reject(new Error("down"))
      if (init.method === "POST") {
        const post = control.post ?? { status: 202, body: { operationId: "run-1" } }
        return Promise.resolve(Response.json(post.body, { status: post.status }))
      }
      return Promise.resolve(Response.json(control.answer))
    },
    setTimeout: (callback, ms) => globalThis.setTimeout(callback, ms),
    clearTimeout: (handle) => globalThis.clearTimeout(handle as ReturnType<typeof setTimeout>),
    hidden: () => control.hidden,
    onVisible: (callback) => {
      onVisible = callback
      return () => {}
    }
  }
  return { deps, control, asked, show: () => { control.hidden = false; onVisible() } }
}

const running = (over: Record<string, unknown> = {}) => ({
  operationId: "run-1", startedAt: "2027-02-01T10:00:00.000Z", phase: "processing", ms: 5,
  notes: { done: 1, unchanged: 0, skipped: 0, notDone: 0 }, ...over
})
const last = (over: Record<string, unknown> = {}) => ({
  operationId: "run-1", startedAt: "2027-02-01T10:00:00.000Z", finishedAt: "2027-02-01T10:01:00.000Z", outcome: "done", exitCode: 0, ...over
})

beforeEach(() => {
  vi.useFakeTimers()
})
afterEach(() => {
  vi.useRealTimers()
})

describe("the graph run store", () => {
  it("asks when the page opens, then every 30 s while idle", async () => {
    const world = setup()
    const store = createGraphRunStore(world.deps)
    const leave = store.open()
    await vi.advanceTimersByTimeAsync(0)
    assert.deepStrictEqual(world.asked, [{ method: "GET", path: "/graph/run" }])
    assert.deepStrictEqual(store.view().answer, { available: true })
    await vi.advanceTimersByTimeAsync(idleEvery - 1)
    assert.strictEqual(world.asked.length, 1)
    await vi.advanceTimersByTimeAsync(1)
    assert.strictEqual(world.asked.length, 2)
    leave()
    await vi.advanceTimersByTimeAsync(idleEvery * 3)
    assert.strictEqual(world.asked.length, 2)
  })

  it("asks every 2 s while a run is in hand, and goes back to 30 s when it ends", async () => {
    const world = setup()
    world.control.answer = { available: true, running: running() }
    const store = createGraphRunStore(world.deps)
    store.open()
    await vi.advanceTimersByTimeAsync(0)
    await vi.advanceTimersByTimeAsync(progressEvery * 3)
    assert.strictEqual(world.asked.length, 4)
    world.control.answer = { available: true, last: last() }
    await vi.advanceTimersByTimeAsync(progressEvery)
    assert.strictEqual(world.asked.length, 5)
    await vi.advanceTimersByTimeAsync(progressEvery * 3)
    assert.strictEqual(world.asked.length, 5)
    await vi.advanceTimersByTimeAsync(idleEvery)
    assert.strictEqual(world.asked.length, 6)
  })

  it("asks nothing while the document is hidden, and once when it is shown again", async () => {
    const world = setup()
    world.control.hidden = true
    const store = createGraphRunStore(world.deps)
    store.open()
    await vi.advanceTimersByTimeAsync(idleEvery * 3)
    assert.strictEqual(world.asked.length, 0)
    world.show()
    await vi.advanceTimersByTimeAsync(0)
    assert.strictEqual(world.asked.length, 1)
  })

  it("disables the button from the press to the end of its run, and sends no second POST", async () => {
    const world = setup()
    const store = createGraphRunStore(world.deps)
    store.open()
    await vi.advanceTimersByTimeAsync(0)
    assert.isTrue(store.view().canPress)
    world.control.answer = { available: true, running: running() }
    const pressed = store.press()
    assert.isFalse(store.view().canPress)
    await pressed
    assert.isFalse(store.view().canPress)
    await store.press()
    await store.press()
    assert.strictEqual(world.asked.filter((each) => each.method === "POST").length, 1)
    // The run is over: the answer names it as the last one.
    world.control.answer = { available: true, last: last() }
    await vi.advanceTimersByTimeAsync(progressEvery)
    assert.isTrue(store.view().canPress)
    assert.isFalse(store.view().pressing)
  })

  it("keeps the button disabled until the pressed run is over even when no run is in hand yet, and lets go after two answers that never name it", async () => {
    const world = setup()
    const store = createGraphRunStore(world.deps)
    store.open()
    await vi.advanceTimersByTimeAsync(0)
    await store.press()
    // The answer right after the press shows no run and not the pressed one as the last: the first of two such answers.
    assert.isTrue(store.view().pressing)
    assert.isFalse(store.view().canPress)
    await vi.advanceTimersByTimeAsync(progressEvery)
    assert.isFalse(store.view().pressing)
    assert.isTrue(store.view().canPress)
  })

  it("is disabled while not available, with the reason", async () => {
    const world = setup()
    world.control.answer = { available: false, reason: "graph_not_set_up" }
    const store = createGraphRunStore(world.deps)
    store.open()
    await vi.advanceTimersByTimeAsync(0)
    assert.isFalse(store.view().canPress)
    assert.strictEqual(store.view().answer?.reason, "graph_not_set_up")
    await store.press()
    assert.strictEqual(world.asked.filter((each) => each.method === "POST").length, 0)
  })

  it("shows a 409 already_running as the run in hand, not as an error", async () => {
    const world = setup()
    const store = createGraphRunStore(world.deps)
    store.open()
    await vi.advanceTimersByTimeAsync(0)
    world.control.post = { status: 409, body: { reason: "already_running", operationId: "run-9" } }
    world.control.answer = { available: true, running: running({ operationId: "run-9" }) }
    await store.press()
    assert.isUndefined(store.view().refused)
    assert.isFalse(store.view().pressing)
    assert.strictEqual(store.view().answer?.running?.operationId, "run-9")
    assert.isFalse(store.view().canPress)
  })

  it("keeps another refusal's reason, in the store's view, for the panel to show in words", async () => {
    const world = setup()
    const store = createGraphRunStore(world.deps)
    store.open()
    await vi.advanceTimersByTimeAsync(0)
    world.control.post = { status: 409, body: { reason: "key_missing" } }
    await store.press()
    assert.strictEqual(store.view().refused, "key_missing")
    assert.isFalse(store.view().pressing)
  })

  it("shows a failed request as failed and asks again after 10 s; a request that never answers is a failed one", async () => {
    const world = setup()
    world.control.fail = true
    const store = createGraphRunStore(world.deps)
    store.open()
    await vi.advanceTimersByTimeAsync(0)
    assert.isTrue(store.view().failed)
    assert.isFalse(store.view().canPress)
    world.control.fail = false
    await vi.advanceTimersByTimeAsync(retryAfter - 1)
    assert.strictEqual(world.asked.length, 1)
    await vi.advanceTimersByTimeAsync(1)
    assert.strictEqual(world.asked.length, 2)
    assert.isFalse(store.view().failed)

    const slow = setup()
    slow.control.never = true
    const stuck = createGraphRunStore(slow.deps)
    stuck.open()
    await vi.advanceTimersByTimeAsync(10_000)
    assert.isTrue(stuck.view().failed)
  })

  it("keeps an answer it cannot decode as a failed request", async () => {
    const world = setup()
    world.control.answer = { available: "yes" }
    const store = createGraphRunStore(world.deps)
    store.open()
    await vi.advanceTimersByTimeAsync(0)
    assert.isTrue(store.view().failed)
    assert.isUndefined(store.view().answer)
  })

  it("keeps the route and the Harness figures of the server's answer, and the button works as on the direct route", async () => {
    const world = setup()
    world.control.answer = {
      available: true, route: "harness", spendCap: 0.08,
      last: last({
        route: "harness",
        harness: { notes: 3, published: 3, passes: 9, drafts: 3, described: 7, unchanged: 2, noOutput: 0, costUsd: 0.0067, costFrom: "line", refused: {} }
      })
    }
    const store = createGraphRunStore(world.deps)
    const leave = store.open()
    await vi.advanceTimersByTimeAsync(0)
    const view = store.view()
    assert.strictEqual(view.answer?.route, "harness")
    assert.strictEqual(view.answer?.spendCap, 0.08)
    assert.strictEqual(view.answer?.last?.harness?.passes, 9)
    assert.isTrue(view.canPress)
    leave()
  })
})
