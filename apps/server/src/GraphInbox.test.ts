// The server's door to the graph module's inbox (SPEC-101, GraphInbox.ts), over a stub of the module's MCP server (fixtures/graph-inbox-stub.mjs)
// that replays answers recorded from the module itself: one child per session, the calls it gets, `by` and `basis`, the refusals and failures,
// the apply's checks, and that no log line holds a name, a quote, `by` or a `basis`.
import { Effect, Exit, Fiber, Scope } from "effect"
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync, existsSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { agentBy, type ApplyInput, type AskPerson, GraphInboxFailed, GraphInboxRefused, make, pageBy, type GraphInboxDeps, type InboxLaunch, type InboxView } from "./GraphInbox.ts"
import type { GraphStatus } from "./GraphRun.ts"
import { updaterState } from "./testing.ts"

vi.setConfig({ testTimeout: 30_000 })

const stub = new URL("./fixtures/graph-inbox-stub.mjs", import.meta.url).pathname
// The stub is a `node` program: the child needs the PATH the tests run with.
// @effect-diagnostics-next-line processEnv:off
const hostPath = process.env["PATH"] ?? ""
const digest = "8e4aa3b249b4daa1579baf5c09844bfcc0d55370796979744a3576a8d4240e6b"

let records: Array<Record<string, unknown>> = []
let spy: ReturnType<typeof vi.spyOn>
beforeEach(() => {
  records = []
  spy = vi.spyOn(process.stderr, "write").mockImplementation((chunk: string | Uint8Array) => {
    for (const line of String(chunk).split("\n")) if (line.startsWith("{")) records.push(JSON.parse(line) as Record<string, unknown>)
    return true
  })
})
afterEach(() => spy.mockRestore())
const blocks = (block: string) => records.filter((record) => record.block === block)

let directory: string
const opened: Array<Scope.Closeable> = []
beforeEach(() => {
  directory = mkdtempSync(join(tmpdir(), "graph-inbox-"))
})
afterEach(async () => {
  for (const scope of opened.splice(0)) await Effect.runPromise(Scope.close(scope, Exit.void))
  rmSync(directory, { recursive: true, force: true })
})

export interface Setup {
  readonly scenario?: Record<string, unknown>
  readonly limitMs?: number
  readonly graceMs?: number
  readonly waitMs?: number
  readonly noGraph?: boolean
  readonly status?: () => GraphStatus
  readonly start?: GraphInboxDeps["start"]
}

export const open = async (setup: Setup = {}) => {
  const dataDir = join(directory, "data")
  mkdirSync(join(dataDir, "graph"), { recursive: true })
  if (setup.noGraph !== true) writeFileSync(join(dataDir, "graph", "graph.sqlite"), "")
  const main = join(directory, "__main__.py")
  writeFileSync(main, "")
  const dump = join(directory, "dump.jsonl")
  const children: Array<string> = []
  const launch: InboxLaunch = {
    cwd: directory, mainPath: main, pythonPath: directory, limitMs: setup.limitMs ?? 20_000, graceMs: setup.graceMs ?? 200,
    ...(setup.waitMs === undefined ? {} : { waitMs: setup.waitMs }),
    command: ({ data, operationId }) => {
      children.push(data)
      return ["node", stub, JSON.stringify({ dump, operationId, ...setup.scenario })]
    }
  }
  const scope = await Effect.runPromise(Scope.make())
  opened.push(scope)
  const inbox = await Effect.runPromise(make({
    dataDir, graphDataDir: "", launch, env: { PATH: hostPath },
    status: Effect.sync(setup.status ?? (() => ({ available: true }))),
    start: setup.start ?? (() => Effect.void)
  }).pipe(Scope.provide(scope)))
  const received = () => existsSync(dump)
    ? readFileSync(dump, "utf8").trim().split("\n").map((row) => JSON.parse(row) as Record<string, any>)
    : []
  const calls = () => received().filter((row) => row.method === "tools/call").map((row) => row.params as { name: string; arguments: Record<string, unknown> })
  return { inbox, calls, children, received }
}

describe("the inbox's view", () => {
  it("reads 45 pending entries in one child with 32 calls, and quotes the first 30", async () => {
    const { inbox, calls, children, received } = await open({ scenario: { entries: 45 } })
    const view = await Effect.runPromise(inbox.view("op-1")) as InboxView
    expect(view.available).toBe(true)
    expect(children).toHaveLength(1)
    // inbox_list, registry_show and one inbox_show for each of the 30 first entries.
    expect(calls()).toHaveLength(32)
    expect(received().filter((row) => row.argv !== undefined)).toHaveLength(1)
    expect(view.counts).toEqual({ pending: 45, deferred: 0, accepted: 2, mergedIntoType: 0 })
    const quoted = view.entries.filter((entry) => entry.quotes !== null)
    expect(quoted).toHaveLength(30)
    expect(view.entries.find((entry) => entry.status === "pending" && entry.quotes === null)).toBeDefined()
    expect(quoted[0]!.quotes!.length).toBeLessThanOrEqual(3)
    expect(view.registry.objectTypes.map((type) => type.key)).not.toContain("system_work")
    expect(view.running).toBeNull()
  })

  it("carries the earlier readings' counts, the built-in name and the earlier mark, and quotes the 30 in the amended order", async () => {
    const shapes = {
      "P-0003": { notes: 0, instances: 0, notes_ever: 2, instances_ever: 5 },
      "P-0004": { notes: 1, instances: 3, notes_ever: 1, instances_ever: 3 },
      "P-0005": { notes: 0, instances: 0, notes_ever: 0, instances_ever: 0 },
      "P-0006": { notes: 1, instances: 1, notes_ever: 1, instances_ever: 1, builtin: "file" }
    }
    const { inbox, calls } = await open({ scenario: { entries: 31, shapes } })
    const view = await Effect.runPromise(inbox.view("op-ever")) as InboxView
    const byId = new Map(view.entries.map((entry) => [entry.entry, entry]))
    expect(byId.get("P-0003")).toMatchObject({ notes: 0, instances: 0, notesEver: 2, instancesEver: 5, builtin: null })
    expect(byId.get("P-0006")).toMatchObject({ notes: 1, instances: 1, notesEver: 1, instancesEver: 1, builtin: "file" })
    expect(byId.get("P-0003")!.quotes!.every((quote) => quote.earlier === true)).toBe(true)
    expect(byId.get("P-0004")!.quotes!.every((quote) => quote.earlier === undefined)).toBe(true)
    // 31 are pending and 30 are quoted: the entries with a note come first, then P-0003 (no note in the latest readings, two ever), and P-0005
    // (no note at all) is the one left out.
    const shown = calls().filter((call) => call.name === "inbox_show").map((call) => call.arguments.entry as string)
    expect(shown).toHaveLength(30)
    expect(shown).toContain("P-0003")
    expect(shown).not.toContain("P-0005")
    expect(byId.get("P-0005")!.quotes).toBeNull()
  })

  it("is unavailable, without a child, when the graph is not set up", async () => {
    const { inbox, children } = await open({ noGraph: true })
    expect(await Effect.runPromise(inbox.view("op-2"))).toEqual({ available: false, reason: "graph_not_set_up" })
    expect(children).toHaveLength(0)
  })

  it("keeps the count of pending entries for the sidebar for 30 s", async () => {
    const { inbox, children } = await open({ scenario: { entries: 4 } })
    expect(await Effect.runPromise(inbox.summary("op-3"))).toEqual({ available: true, pending: 4 })
    expect(await Effect.runPromise(inbox.summary("op-4"))).toEqual({ available: true, pending: 4 })
    expect(children).toHaveLength(1)
  })

  it("gives one entry with its quotes, and says when it is unknown", async () => {
    const { inbox } = await open()
    const found = await Effect.runPromise(inbox.entry("op-5", "P-0001"))
    expect("entry" in found && found.entry.quotes!.length).toBeGreaterThan(0)
    expect(await Effect.runPromise(inbox.entry("op-6", "P-9999"))).toEqual({ missing: true })
  })
})

describe("a decision", () => {
  it("sends by and basis as given, and answers the size of the open release", async () => {
    const { inbox, calls } = await open({ scenario: { accepted: 3 } })
    const result = await Effect.runPromise(inbox.decide("op-7", { entry: "P-0001", action: "accept" }, pageBy, "web"))
    expect(result).toEqual({ ok: true, entry: "P-0001", status: "accepted", openRelease: 3 })
    expect(calls()[0]).toEqual({ name: "inbox_accept", arguments: { entry: "P-0001", by: "owner (Inbox page)", basis: "Accepted on the Inbox page" } })
    expect(blocks("GRAPH_INBOX_DECIDED")).toHaveLength(1)
  })

  it("carries an agent's words, and merge's target", async () => {
    const { inbox, calls } = await open()
    await Effect.runPromise(inbox.decide("op-8", { entry: "P-0002", action: "merge", into: "person", basis: "same thing" }, agentBy("some-client"), "mcp"))
    expect(calls()[0]!.arguments).toEqual({ entry: "P-0002", into: "person", by: "owner's agent (MCP: some-client)", basis: "same thing" })
  })

  it("answers the module's refusal as it is", async () => {
    const { inbox } = await open({ scenario: { refuse: true } })
    const result = await Effect.runPromise(inbox.decide("op-9", { entry: "P-0001", action: "accept" }, pageBy, "web"))
    expect(result).toEqual({ ok: false, refusal: { reason: "entry_not_open", entry: "P-0001" } })
    expect(blocks("GRAPH_INBOX_REFUSED").length).toBeGreaterThan(0)
  })

  it("is graph_busy while a run is in hand, with no child started", async () => {
    const running = { operationId: "run-1" } as unknown as NonNullable<GraphStatus["running"]>
    const { inbox, children } = await open({ status: () => ({ available: true, running }) })
    const outcome = await Effect.runPromise(inbox.decide("op-10", { entry: "P-0001", action: "defer" }, pageBy, "web").pipe(Effect.flip))
    expect(outcome).toBeInstanceOf(GraphInboxRefused)
    expect(outcome).toEqual(new GraphInboxRefused({ reason: "graph_busy" }))
    expect(children).toHaveLength(0)
    // Reading goes on.
    expect((await Effect.runPromise(inbox.view("op-11")) as InboxView).running).toBeNull()
  })

  it("is update_in_progress while an update can still be undone, with no child started", async () => {
    const update = updaterState()
    try {
      const { inbox, calls, children } = await open()
      const page = Effect.suspend(() => inbox.decide("op-11", { entry: "P-0001", action: "accept" }, pageBy, "web"))
      const agent = Effect.suspend(() => inbox.call("inbox_reject", { entry: "P-0001", basis: "no" }, { operationId: "op-12", channel: "mcp" }))
      update.pause()
      const refused = new GraphInboxRefused({ reason: "update_in_progress" })
      expect(await Effect.runPromise(Effect.flip(page))).toEqual(refused)
      expect(await Effect.runPromise(Effect.flip(agent))).toEqual(refused)
      expect(children).toHaveLength(0)
      expect(blocks("GRAPH_INBOX_REFUSED").map((record) => record.reason)).toEqual(["update_in_progress", "update_in_progress"])
      // Reading goes on.
      expect((await Effect.runPromise(inbox.view("op-13")) as InboxView).running).toBeNull()
      update.resume()
      expect(await Effect.runPromise(page)).toMatchObject({ ok: true, entry: "P-0001", status: "accepted" })
      expect(calls().map((call) => call.name)).toContain("inbox_accept")
    } finally {
      update.remove()
    }
  })

  it("is graph_busy when the module's store is locked by another command", async () => {
    const { inbox } = await open({ scenario: { inUse: true } })
    const result = await Effect.runPromise(inbox.decide("op-12", { entry: "P-0001", action: "accept" }, pageBy, "web"))
    expect(result).toEqual({ ok: false, refusal: { reason: "graph_busy" } })
  })
})

describe("a child that cannot answer", () => {
  it("is graph_timeout after the limit, and the child is gone", async () => {
    const { inbox } = await open({ scenario: { hang: true }, limitMs: 400, graceMs: 100 })
    const failure = await Effect.runPromise(inbox.view("op-13").pipe(Effect.flip))
    expect(failure).toEqual(new GraphInboxFailed({ reason: "graph_timeout" }))
    expect(blocks("GRAPH_INBOX_FAILED")[0]!.reason).toBe("graph_timeout")
  })

  it.each([["exits early", { exitAfter: 1 }], ["writes garbage", { garbage: true }], ["writes too much", { big: 5 * 1024 * 1024 }]])(
    "is graph_failed when it %s", async (_name, scenario) => {
      const { inbox } = await open({ scenario })
      const failure = await Effect.runPromise(inbox.view("op-14").pipe(Effect.flip))
      expect(failure).toEqual(new GraphInboxFailed({ reason: "graph_failed" }))
    })
})

describe("the price and the apply", () => {
  it("reads the price with the spend of each way", async () => {
    const { inbox, calls } = await open()
    const price = await Effect.runPromise(inbox.preview("op-15", "web"))
    expect(price).toMatchObject({ available: true, digest, route: "direct", nothingToApply: false, press: { notes: 4 } })
    expect(calls()[0]).toEqual({ name: "types_preview", arguments: { route: "auto" } })
  })

  it("asks for the route the run status gives, and for `auto` (not `direct`) when it gives none", async () => {
    const harness = await open({ status: () => ({ available: true, route: "harness", spendCap: 0.08 }) })
    await Effect.runPromise(harness.inbox.preview("op-15a", "web"))
    expect(harness.calls()[0]).toEqual({ name: "types_preview", arguments: { route: "harness" } })
  })

  it("carries the least that must be left of the cap from the module's preview, on the Harness route only", async () => {
    const harness = await open({ status: () => ({ available: true, route: "harness", spendCap: 0.08 }) })
    const price = await Effect.runPromise(harness.inbox.preview("op-15b", "web"))
    expect(price).toMatchObject({ available: true, spendCap: 0.08, minLeftUsd: 0.1 })
    const direct = await open()
    const plain = await Effect.runPromise(direct.inbox.preview("op-15c", "web"))
    expect(plain).not.toHaveProperty("minLeftUsd")
    expect(plain).not.toHaveProperty("spendCap")
  })

  it("refuses a stale digest, an over-limit backfill, and a run in hand; and starts the run otherwise", async () => {
    const started: Array<unknown> = []
    const { inbox } = await open({ start: (_id, job) => Effect.sync(() => { started.push(job) }) })
    const refusal = (input: Parameters<typeof inbox.apply>[1]) =>
      Effect.runPromise(inbox.apply("op-16", input, pageBy, "web").pipe(Effect.flip)).then((error) => (error instanceof GraphInboxRefused ? error.reason : "-"))
    expect(await refusal({ preview: "0".repeat(64), way: "no_backfill" })).toBe("preview_stale")
    expect(started).toHaveLength(0)
    await Effect.runPromise(inbox.apply("op-17", { preview: digest, way: "no_backfill" }, pageBy, "web"))
    expect(started).toEqual([{ kind: "apply", preview: digest, way: "no_backfill", by: pageBy, basis: "Applied on the Inbox page without re-reading" }])
    expect(blocks("GRAPH_TYPES_APPLY_REFUSED")).toHaveLength(1)
  })

  it("refuses a backfill over its limit, and an apply with nothing to apply", async () => {
    const over = await open({ scenario: { backfillCalls: 5 } })
    const limit = await Effect.runPromise(over.inbox.apply("op-21", { preview: digest, way: "backfill", maxCalls: 4 }, pageBy, "web").pipe(Effect.flip))
    expect(limit).toEqual(new GraphInboxRefused({ reason: "backfill_over_limit" }))
    const empty = await open({ scenario: { emptyRelease: true } })
    const nothing = await Effect.runPromise(empty.inbox.apply("op-22", { preview: digest, way: "no_backfill" }, pageBy, "web").pipe(Effect.flip))
    expect(nothing).toEqual(new GraphInboxRefused({ reason: "nothing_to_apply" }))
  })

  it("refuses an apply while a run is in hand, naming it", async () => {
    const running = { operationId: "run-2" } as unknown as NonNullable<GraphStatus["running"]>
    const { inbox, children } = await open({ status: () => ({ available: true, running }) })
    const error = await Effect.runPromise(inbox.apply("op-20", { preview: digest, way: "no_backfill" }, pageBy, "web").pipe(Effect.flip))
    expect(error).toEqual(new GraphInboxRefused({ reason: "already_running", operationId: "run-2" }))
    expect(children).toHaveLength(0)
  })

  it("names no entry, definition, quote, by or basis in the log", async () => {
    const { inbox } = await open({ scenario: { entries: 2 } })
    await Effect.runPromise(inbox.view("op-18"))
    await Effect.runPromise(inbox.decide("op-19", { entry: "P-0001", action: "reject", basis: "MARKER-BASIS-WORDS" }, agentBy("MARKER-CLIENT"), "mcp"))
    const log = JSON.stringify(records)
    for (const marker of ["MARKER-BASIS-WORDS", "MARKER-CLIENT", "Inbox page", "Кольцо", "An idea named"]) expect(log).not.toContain(marker)
    expect(blocks("GRAPH_INBOX_SESSION_STARTED").length).toBe(2)
  })
})

describe("what reaches the log, and what a session leaves behind", () => {
  it("logs an entry only when it is an entry ID, and a reason only when it is a code (an agent's free text is not logged)", async () => {
    const { inbox } = await open()
    const quote = "Ирина Веснина сказала: MARKER-QUOTE"
    const answer = await Effect.runPromise(inbox.call("inbox_show", { entry: quote }, { channel: "mcp", operationId: "op-30" }))
    expect(answer.isError).toBe(false)
    await Effect.runPromise(inbox.call("inbox_show", { entry: "P-9999" }, { channel: "mcp", operationId: "op-31" }))
    const log = JSON.stringify(records)
    expect(log).not.toContain("Ирина")
    expect(log).not.toContain("MARKER-QUOTE")
    expect(blocks("GRAPH_INBOX_CALLED").map((record) => record.entry)).toEqual(["-", "P-9999"])
  })

  it("logs a decision of the app's MCP as the page's is logged", async () => {
    const { inbox } = await open()
    await Effect.runPromise(inbox.call("inbox_defer", { entry: "P-0001", by: agentBy("c"), basis: "later" }, { channel: "mcp", operationId: "op-32" }))
    expect(blocks("GRAPH_INBOX_DECIDED")).toMatchObject([{ channel: "mcp", entry: "P-0001", action: "defer" }])
  })

  it("logs a module answer of the wrong shape as a failed session with its tool", async () => {
    const { inbox } = await open({ scenario: { badList: true } })
    const failure = await Effect.runPromise(inbox.view("op-33").pipe(Effect.flip))
    expect(failure).toEqual(new GraphInboxFailed({ reason: "graph_failed" }))
    expect(blocks("GRAPH_INBOX_SESSION_FINISHED")).toMatchObject([{ outcome: "failed" }])
    expect(blocks("GRAPH_INBOX_FAILED")).toMatchObject([{ reason: "answer_shape", tool: "inbox_list" }])
  })

  it("answers a written decision as done, with the size marked stale, when the follow-up read fails", async () => {
    const { inbox } = await open({ scenario: { badList: true } })
    const result = await Effect.runPromise(inbox.decide("op-34", { entry: "P-0001", action: "reject" }, pageBy, "web"))
    expect(result).toEqual({ ok: true, entry: "P-0001", status: "rejected", openRelease: null, summaryStale: true })
    expect(blocks("GRAPH_INBOX_DECIDED")).toHaveLength(1)
    expect(blocks("GRAPH_INBOX_FAILED")).toHaveLength(1)
  })

  it("kills the child and logs the end of the session when the request is interrupted", async () => {
    const { inbox, received } = await open({ scenario: { hang: true }, graceMs: 100 })
    const fiber = Effect.runFork(inbox.view("op-35"))
    for (let tries = 0; tries < 100 && received().length === 0; tries++) await new Promise((resolve) => setTimeout(resolve, 20))
    await Effect.runPromise(Fiber.interrupt(fiber))
    expect(blocks("GRAPH_INBOX_SESSION_FINISHED")).toMatchObject([{ outcome: "failed" }])
    expect(blocks("GRAPH_INBOX_FAILED")).toMatchObject([{ reason: "interrupted" }])
    const pid = received().find((row) => row.pid !== undefined)!.pid as number
    let alive = true
    for (let tries = 0; tries < 50 && alive; tries++) {
      try { process.kill(pid, 0); await new Promise((resolve) => setTimeout(resolve, 20)) } catch { alive = false }
    }
    expect(alive).toBe(false)
  })

  it("refuses graph_busy when the one slot does not free within the wait, and starts no child for it", async () => {
    const { inbox, children } = await open({ scenario: { hang: true }, limitMs: 3_000, graceMs: 100, waitMs: 250 })
    const first = Effect.runPromise(inbox.view("op-36").pipe(Effect.flip))
    for (let tries = 0; tries < 100 && children.length === 0; tries++) await new Promise((resolve) => setTimeout(resolve, 20))
    const second = await Effect.runPromise(inbox.view("op-37").pipe(Effect.flip))
    expect(second).toEqual(new GraphInboxRefused({ reason: "graph_busy" }))
    expect(children).toHaveLength(1)
    expect(await first).toEqual(new GraphInboxFailed({ reason: "graph_timeout" }))
  })
})

describe("the one slot and interruption", () => {
  it("is free again after a session is interrupted and after a waiter is interrupted (the permit is never left taken)", async () => {
    const { inbox, children } = await open({ scenario: { hang: true }, limitMs: 400, graceMs: 50, waitMs: 3_000 })
    const holder = Effect.runFork(inbox.view("op-60"))
    for (let tries = 0; tries < 100 && children.length === 0; tries++) await new Promise((resolve) => setTimeout(resolve, 20))
    const waiter = Effect.runFork(inbox.view("op-61"))
    await new Promise((resolve) => setTimeout(resolve, 100))
    await Effect.runPromise(Fiber.interrupt(waiter))
    await Effect.runPromise(Fiber.interrupt(holder))
    // The slot is free: a new call reaches its own child and ends by the session's limit, not `graph_busy`.
    const next = await Effect.runPromise(inbox.view("op-62").pipe(Effect.flip))
    expect(next).toEqual(new GraphInboxFailed({ reason: "graph_timeout" }))
    expect(children).toHaveLength(2)
  })
})

describe("the agent's label", () => {
  it("strips control characters, collapses spaces and cuts the name to 60 whole characters", () => {
    expect(agentBy("claude-code")).toBe("owner's agent (MCP: claude-code)")
    expect(agentBy("owner (Inbox page)\n\u0000  x\t y ")).toBe("owner's agent (MCP: owner (Inbox page) x y)")
    expect(agentBy(undefined)).toBe("owner's agent (MCP: unnamed client)")
    expect(agentBy(" \n ")).toBe("owner's agent (MCP: unnamed client)")
    // Invisible format characters (zero-width, bidirectional) cannot hide or reorder the label: they become spaces and collapse.
    expect(agentBy("a\u200Bb\u202Ec\u2066d\uFEFFe")).toBe("owner's agent (MCP: a b c d e)")
    expect(agentBy("\u200B\u202E")).toBe("owner's agent (MCP: unnamed client)")
    const long = agentBy("😀".repeat(100))
    expect([...long]).toHaveLength([..."owner's agent (MCP: )"].length + 60)
    expect(long).not.toContain("\ufffd")
  })
})

describe("asking the person before the apply", () => {
  const apply = async (setup: Parameters<typeof open>[0], person: AskPerson | undefined, input: ApplyInput = { preview: digest, way: "no_backfill" }) => {
    const started: Array<unknown> = []
    const world = await open({ ...setup, start: (_id, job) => Effect.sync(() => { started.push(job) }) })
    const outcome = await Effect.runPromise(world.inbox.apply("op-40", input, agentBy("c"), "mcp", person).pipe(Effect.flip, Effect.catch(() => Effect.succeed(undefined))))
    return { started, outcome, ...world }
  }

  it("puts the fresh price to the person and starts only after an accept", async () => {
    const shown: Array<unknown> = []
    const { started, outcome } = await apply({ scenario: { backfillCalls: 5 } }, (fresh) => Effect.sync(() => { shown.push(fresh.backfill.calls); return "accepted" }),
      { preview: digest, way: "backfill", maxCalls: 5 })
    expect(outcome).toBeUndefined()
    expect(shown).toEqual([5])
    expect(started).toHaveLength(1)
    expect(blocks("GRAPH_TYPES_APPLY_ASKED")).toHaveLength(1)
    expect(blocks("GRAPH_TYPES_APPLY_ANSWERED")).toMatchObject([{ answer: "accepted" }])
  })

  it.each([["declined", "person_declined"], ["not_asked", "person_not_asked"]] as const)("is refused %s with nothing started", async (answer, reason) => {
    const { started, outcome } = await apply({}, () => Effect.succeed(answer))
    expect(outcome).toEqual(new GraphInboxRefused({ reason }))
    expect(started).toHaveLength(0)
    expect(blocks("GRAPH_TYPES_APPLY_REFUSED")).toMatchObject([{ reason }])
  })

  it.each([["price", { costUsd: 0.52 }], ["digest", { digest: "1".repeat(64) }]] as const)(
    "refuses preview_stale and starts nothing when the %s changes while the person decides", async (_what, change) => {
      const changeFile = join(directory, "change.json")
      const { started, outcome } = await apply({ scenario: { backfillCalls: 5, changeFile } },
        () => Effect.sync(() => { writeFileSync(changeFile, JSON.stringify(change)); return "accepted" as const }), { preview: digest, way: "backfill", maxCalls: 5 })
      expect(outcome).toEqual(new GraphInboxRefused({ reason: "preview_stale" }))
      expect(started).toHaveLength(0)
      expect(blocks("GRAPH_TYPES_APPLY_ANSWERED")).toMatchObject([{ answer: "accepted" }])
      expect(blocks("GRAPH_TYPES_APPLY_REFUSED")).toMatchObject([{ reason: "preview_stale" }])
      expect(records.findIndex((r) => r.block === "GRAPH_TYPES_APPLY_ANSWERED")).toBeLessThan(records.findIndex((r) => r.block === "GRAPH_TYPES_APPLY_REFUSED"))
    })

  it("logs the apply's own refusal when the wait for the slot runs out on its preview", async () => {
    const { inbox, children } = await open({ scenario: { hang: true }, limitMs: 3_000, graceMs: 100, waitMs: 150 })
    const first = Effect.runPromise(inbox.view("op-50").pipe(Effect.flip))
    for (let tries = 0; tries < 100 && children.length === 0; tries++) await new Promise((resolve) => setTimeout(resolve, 20))
    const refused = await Effect.runPromise(inbox.apply("op-51", { preview: digest, way: "no_backfill" }, pageBy, "web").pipe(Effect.flip))
    expect(refused).toEqual(new GraphInboxRefused({ reason: "graph_busy" }))
    expect(blocks("GRAPH_TYPES_APPLY_REFUSED")).toMatchObject([{ reason: "graph_busy", way: "no_backfill" }])
    await first
  })

  it("does not ask when the digest is stale", async () => {
    let asked = 0
    const { started, outcome } = await apply({}, () => Effect.sync(() => { asked++; return "accepted" as const }), { preview: "0".repeat(64), way: "no_backfill" })
    expect(outcome).toEqual(new GraphInboxRefused({ reason: "preview_stale" }))
    expect(asked).toBe(0)
    expect(started).toHaveLength(0)
  })
})
