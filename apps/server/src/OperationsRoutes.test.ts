import { NodeServices } from "@effect/platform-node"
import { ConfigProvider, Effect, Layer } from "effect"
import { HttpRouter, HttpServer } from "effect/http"
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { afterEach, beforeEach, describe, expect, it } from "vitest"
import { operationsShapeOk, unreadLines, updateWords } from "../../web/src/operationsWords.ts"
import { GraphRun } from "./GraphRun.ts"
import { OperationsRoutes } from "./OperationsRoutes.ts"
import { Search, SearchUnavailable, type SearchApi } from "./Search.ts"
import { ModelsPageCheck } from "./Pipeline.ts"
import { PipelineFailure } from "./PipelineResult.ts"
import { PipelineView, ReprocessRefused } from "./PipelineView.ts"
import { recordDiagnostic } from "./OperationsDiagnostics.ts"
import { Renewal, type RenewalState, RenewalRefused } from "./Renewal.ts"
import { registerService } from "./ServiceControl.ts"
import { CurrentWorkspace } from "./Workspace.ts"

let directory: string
let dispose: () => Promise<void>
beforeEach(() => { directory = mkdtempSync(join(tmpdir(), "operations-routes-")) })
afterEach(async () => {
  await dispose?.()
  rmSync(directory, { recursive: true, force: true })
})

/** What a test may put in place of the quiet defaults: the pipeline's availability, the worker's answer, the search service and the file list. */
interface World {
  readonly availability?: { state: "starting" } | { state: "ready" } | { state: "down"; reason: string }
  readonly worker?: "none" | "timeout" | "unavailable" | { groups: ReadonlyArray<unknown> }
  readonly search?: Partial<SearchApi>
  readonly pages?: (after: number) => unknown        // a page of the file list, or a throw for a page that cannot be read
  readonly dispatch?: ReadonlyArray<unknown>             // the groups of the server's own `dispatch` queue
  readonly refuseReprocess?: boolean                   // every file the list gives is refused when started again
  readonly updater?: string                          // the updater's state folder (`KWIZ_UPDATER_STATE`)
  readonly starts?: () => number                      // the pipeline's start counter, read twice by one health read
  readonly older?: RenewalState | "unread" | undefined   // what the renewal of older files says; without the field there is no such service
}

const setup = (indexRetry?: { probing: boolean; resent: number } | "down", graphLast?: unknown, world: World = {}) => {
  const graphStarts: Array<string> = []
  const reprocessed: Array<string> = []
  const converted: Array<string> = []
  const indexCalls: Array<string> = []
  const renewals: Array<string> = []
  let running = false
  const web = HttpRouter.toWebHandler(OperationsRoutes.pipe(Layer.provide([
    Layer.mock(PipelineView)({
      availability: Effect.succeed(world.availability ?? { state: "ready" }),
      health: Effect.sync(() => ({ availability: world.availability ?? { state: "ready" }, serverStartedAt: "2026-12-21T00:00:00.000Z", workerStartedAt: null, starts: world.starts?.() ?? 1, events: [] })),
      items: ({ after = 0 }: { after?: number } = {}) => world.pages ? Effect.try({ try: () => world.pages!(after) as any, catch: () => "page" }) as any : Effect.succeed({ rows: [
        { state: "failed", stage: "convert", reason: "model_timeout", convert: { state: "failed", reason: "model_timeout" }, describe: { state: "waiting" }, contentId: "sha256:" + "0".repeat(64) },
        // A row whose conversion is done and whose description was skipped is the row of a skipped group, not of a failed one.
        { state: "waiting", stage: "describe", reason: "-", convert: { state: "done" }, describe: { state: "skipped", reason: "model_not_configured" }, contentId: "sha256:" + "1".repeat(64) },
        // A file the readers do not know ends its conversion `unsupported`, with a reason of its own.
        { state: "failed", stage: "convert", reason: "unsupported_source", convert: { state: "unsupported", reason: "unsupported_source" }, describe: { state: "waiting" }, contentId: "sha256:" + "2".repeat(64) },
        // Converted files with unread pictures (SPEC-327 B2.6): one that will be read by itself, one that waits for a person, and one whose
        // only loss is a loss that another conversion does not change, for which the worker says nothing.
        ...(["due", "person", undefined] as const).map((unreadPages, index) => ({ state: "done", stage: "describe", reason: "described",
          convert: { state: "done", jobsNotRun: [{ job: "read_pages", reason: "model_refused", units: 1 }] }, describe: { state: "done" },
          contentId: "sha256:" + String(index + 3).repeat(64), ...(unreadPages === undefined ? {} : { unreadPages }) })),
        // A file whose last whole start failed and whose note stands.
        { state: "done", stage: "describe", reason: "described", convert: { state: "done", rereadFailed: "docling_timeout" }, describe: { state: "done" },
          contentId: "sha256:" + "6".repeat(64) },
        // One whose new description failed after a whole start, and whose described note stands.
        { state: "done", stage: "describe", reason: "described", convert: { state: "done" }, describe: { state: "done", rereadFailed: "model_budget" },
          contentId: "sha256:" + "7".repeat(64) }
      ], queued: [], next: 1, more: false } as any),
      reprocess: (contentId: string, step: "describe" | "full") => world.refuseReprocess ? Effect.fail(new ReprocessRefused({ reason: "busy", retryable: true })) : Effect.sync(() => { reprocessed.push(step); converted.push(contentId); return { contentId, step, baseline: 1, epoch: null } })
    }),
    Layer.mock(GraphRun)({ status: Effect.succeed({ available: true, last: graphLast } as any), readStatus: () => Effect.succeed({ available: true } as any),
      start: (id: string) => Effect.sync(() => { graphStarts.push(id) }) as any }),
    Layer.succeed(ModelsPageCheck, ModelsPageCheck.of({
      latest: Effect.succeed({ kind: "not_checked" }),
      ...(world.dispatch === undefined ? {} : { hostHealth: () => world.dispatch as any }),
      ...(world.worker === undefined || world.worker === "none" ? {} : { workerHealth: async () => {
        if (world.worker === "timeout") throw PipelineFailure.withReason("request_timeout")
        if (world.worker === "unavailable") throw PipelineFailure.withReason("worker_gone")
        return { operation: "019063d0-b3a3-74de-a863-52dd960ea9fe", activity: "idle", attemptLimit: 3, latestError: null, ...(world.worker as object) } as any
      } })
    })),
    ...(world.search !== undefined ? [Layer.succeed(Search, { state: Effect.succeed({ state: "ready" }), progress: Effect.succeed({}), query: () => Effect.die("unused"), ...world.search } as any)]
      : indexRetry === undefined ? [] : [Layer.succeed(Search, {
      state: Effect.succeed({ state: "ready" }), progress: Effect.succeed({ notes: 0, units: 0, pendingVectors: 0, pendingNotes: 0, complete: true }),
      query: () => Effect.die("unused"),
      retryIndex: (id: string) => { indexCalls.push(id); return indexRetry === "down" ? Effect.fail(new SearchUnavailable({ state: { state: "down", reason: "worker_unavailable" } })) : Effect.succeed(indexRetry) }
    } as any)]),
    ...(!("older" in world) ? [] : [Layer.succeed(Renewal, Renewal.of({
      state: world.older === "unread" ? Effect.fail(new RenewalRefused({ reason: "not_available" })) : Effect.succeed(world.older),
      start: (operationId) => Effect.gen(function*() {
        if (running) return yield* new RenewalRefused({ reason: "busy" })
        renewals.push(operationId)
        running = world.older !== undefined && world.older !== "unread" && world.older.files > 0
        return running ? (world.older as RenewalState).files : 0
      }),
      stop: () => Effect.sync(() => { const was = running; running = false; return was })
    }))]),
    Layer.succeed(CurrentWorkspace, { id: "ws-routes", env: {}, dataDir: directory } as any),
    ...(world.updater === undefined ? [] : [ConfigProvider.layer(ConfigProvider.fromUnknown({ KWIZ_UPDATER_STATE: world.updater }))]),
    HttpServer.layerServices, NodeServices.layer
  ])), { disableLogger: true })
  dispose = async () => { await web.dispose() }
  const call = (method: string, path: string, body?: unknown, type = "application/json") => web.handler(new Request("http://127.0.0.1" + path, {
    method, headers: { host: "127.0.0.1:8100", ...(body === undefined ? {} : { "content-type": type }) },
    ...(body === undefined ? {} : { body: typeof body === "string" ? body : JSON.stringify(body) })
  }))
  return { call, reprocessed, converted, indexCalls, graphStarts, renewals }
}

describe("the operations routes of the web view", () => {
  it("shows a stopped service as stopped with its reason, in the status and in the search state, and logs the real channel (L1, L2, L3)", async () => {
    const world = setup()
    const lines: Array<string> = []
    const write = process.stderr.write.bind(process.stderr)
    process.stderr.write = ((chunk: string | Uint8Array) => { lines.push(String(chunk)); return true }) as typeof process.stderr.write
    const stop = (name: "pipeline" | "search") => registerService("ws-routes", name, {
      stopped: () => ({ code: "child_exited", at: "2026-12-21T00:00:00.000Z", count: 5 }), resume: () => true })
    const unregister = [stop("pipeline"), stop("search")]
    try {
      const body = await (await world.call("GET", "/operations/status")).json() as { services: Record<string, { state: string; reason: string }>; search: { state: string } }
      expect(body.services.pipeline).toMatchObject({ state: "stopped", reason: "repeating_failure" })
      expect(body.services.search).toMatchObject({ state: "stopped", reason: "repeating_failure" })
      expect(body.search.state).toBe("stopped")
    } finally {
      process.stderr.write = write
      unregister.forEach((off) => off())
    }
    const read = lines.flatMap((line) => line.split("\n")).filter((line) => line.includes("WORKSPACE_HEALTH_READ")).map((line) => JSON.parse(line))
    expect(read.at(-1)).toMatchObject({ channel: "http" })
  })

  it("answers the status without a retry or a write, and exports diagnostics as one download", async () => {
    const world = setup()
    const status = await world.call("GET", "/operations/status")
    expect(status.status).toBe(200)
    const answer = await status.json()
    expect(answer).toMatchObject({ workspace: "ws-routes", update: { known: false } })
    expect(operationsShapeOk(answer)).toBe(true)      // the page's tolerant reader accepts what the server really sends
    expect(world.reprocessed).toEqual([])
    recordDiagnostic(directory, { stage: "pipeline", code: "child_exited" }, { maxRecords: 200, maxBytes: 1_000_000 })
    const exported = await world.call("GET", "/operations/diagnostics")
    expect(exported.headers.get("content-disposition")).toContain("attachment")
    expect(JSON.parse(await exported.text()).records).toHaveLength(1)
  })

  it("retries one group on a press, refuses other content types, unknown fields and a group that is not a failure", async () => {
    const world = setup()
    expect((await world.call("POST", "/operations/retry", "x", "text/plain")).status).toBe(415)
    expect((await world.call("POST", "/operations/retry", { stage: "convert", reason: "model_timeout", confirm: true })).status).toBe(400)
    expect((await world.call("POST", "/operations/retry", { stage: "convert", reason: "stopping" })).status).toBe(422)
    const done = await world.call("POST", "/operations/retry", { stage: "convert", reason: "model_timeout" })
    expect(done.status).toBe(202)
    expect(await done.json()).toMatchObject({ outcome: "queued", units: 1 })
    expect(world.reprocessed).toEqual(["full"])
    // A skipped description is retried by its own stage and reason, though the row's top-level state is `waiting`.
    const skipped = await world.call("POST", "/operations/retry", { stage: "describe", reason: "model_not_configured" })
    expect(skipped.status).toBe(202)
    expect(world.reprocessed).toEqual(["full", "describe"])
    const unsupported = await world.call("POST", "/operations/retry", { stage: "convert", reason: "unsupported_source" })
    expect(unsupported.status).toBe(202)
    expect(world.reprocessed).toEqual(["full", "describe", "full"])
  })

  it("retries the files whose pictures wait for a person, whole, and no other converted file (SPEC-327 B2.6)", async () => {
    const world = setup()
    const done = await world.call("POST", "/operations/retry", { stage: "convert", reason: "pages_unread" })
    expect(done.status).toBe(202)
    expect(await done.json()).toMatchObject({ outcome: "queued", units: 1, refused: 0 })
    expect([world.converted, world.reprocessed]).toEqual([["sha256:" + "4".repeat(64)], ["full"]])
  })

  it("retries a file whose last whole start failed and whose note stands, whole, by the reason of that failure alone", async () => {
    const world = setup()
    const press = async (stage: string, reason: string) => (await world.call("POST", "/operations/retry", { stage, reason })).json()
    expect(await press("describe", "docling_timeout")).toMatchObject({ outcome: "nothing_to_retry", units: 0 })
    expect(await press("convert", "docling_failed")).toMatchObject({ outcome: "nothing_to_retry", units: 0 })
    expect(await press("convert", "docling_timeout")).toMatchObject({ outcome: "queued", units: 1, refused: 0 })
    expect([world.converted, world.reprocessed]).toEqual([["sha256:" + "6".repeat(64)], ["full"]])
    // A new description belongs to the text that was read with it, so that file is started whole too.
    expect(await press("convert", "model_budget")).toMatchObject({ outcome: "nothing_to_retry", units: 0 })
    expect(await press("describe", "model_budget")).toMatchObject({ outcome: "queued", units: 1, refused: 0 })
    expect([world.converted[1], world.reprocessed[1]]).toEqual(["sha256:" + "7".repeat(64), "full"])
  })

  const older: RenewalState = { running: false, files: 40, read: 38, described: 2, describedOnly: 1, recordings: 3, pages: 5, notNow: [], notRenewed: {}, waiting: null, ended: null }

  it("shows the files an older method made as one group that is no failure, renews them on a press, and starts nothing twice", async () => {
    const { call, renewals, reprocessed } = setup(undefined, undefined, { older })
    const status = await (await call("GET", "/operations/status")).json() as any
    expect(status.groups).toEqual([expect.objectContaining({ stage: "convert", state: "older", reason: "older_method", class: "not_a_failure", count: 40, renewal: older })])
    expect(operationsShapeOk(status)).toBe(true)
    expect(renewals).toEqual([])      // a read starts nothing
    const started = await call("POST", "/operations/retry", { stage: "convert", reason: "older_method" })
    expect([started.status, await started.json()]).toEqual([202, expect.objectContaining({ outcome: "started", units: 40, refused: 0 })])
    const second = await call("POST", "/operations/retry", { stage: "convert", reason: "older_method" })
    expect([second.status, await second.json()]).toEqual([409, expect.objectContaining({ reason: "busy" })])
    expect([renewals.length, reprocessed]).toEqual([1, []])
    expect((await call("POST", "/operations/renewal/stop", {})).status).toBe(202)
    expect((await call("POST", "/operations/renewal/stop", {})).status).toBe(422)
    expect((await call("POST", "/operations/renewal/stop", { now: true })).status).toBe(400)
  })

  it("has no group of older files when there are none or the pipeline is away, and names the part it could not read", async () => {
    for (const none of [{ ...older, files: 0, read: 0, described: 0 }, undefined]) {
      const { call } = setup(undefined, undefined, { older: none })
      const status = await (await call("GET", "/operations/status")).json() as any
      expect([status.groups, status.unread.filter((entry: any) => entry.part === "files")]).toEqual([[], []])
      expect(await (await call("POST", "/operations/retry", { stage: "convert", reason: "older_method" })).json()).toMatchObject({ outcome: "nothing_to_retry", units: 0 })
      await dispose()
    }
    const { call } = setup(undefined, undefined, { older: "unread" })
    const status = await (await call("GET", "/operations/status")).json() as any
    expect(status.unread).toContainEqual({ part: "files", reason: "unreadable" })
  })

  it("starts a graph run only for a reason a graph group carries, and has nothing to retry for any other", async () => {
    const failed = { outcome: "failed", reason: "spawn_failed", finishedAt: "2026-12-21T00:00:00.000Z", notDoneReasons: { model_unavailable: 2 } }
    const world = setup(undefined, failed)
    const lines: Array<string> = []
    const write = process.stderr.write.bind(process.stderr)
    process.stderr.write = ((chunk: string | Uint8Array) => { lines.push(String(chunk)); return true }) as typeof process.stderr.write
    const unknown = await world.call("POST", "/operations/retry", { stage: "graph", reason: "nothing_here" }).finally(() => { process.stderr.write = write })
    expect(await unknown.json()).toMatchObject({ outcome: "nothing_to_retry", units: 0, unread: [] })
    // A word that is no failure code of the app is the caller's own, and doesn't get into the log.
    expect(lines.join("")).toMatch(/RETRY_STARTED/u)
    expect(lines.join("")).toMatch(/"reason":"other"/u)
    expect(lines.join("")).not.toContain("nothing_here")
    expect(world.graphStarts).toEqual([])
    const known = await world.call("POST", "/operations/retry", { stage: "graph", reason: "spawn_failed" })
    expect(await known.json()).toMatchObject({ outcome: "started", units: 1, unread: [] })
    expect(world.graphStarts).toHaveLength(1)
  })

  it("retries the index: the vector probe and the pending deliveries, through the Search service only", async () => {
    const world = setup({ probing: true, resent: 2 })
    const done = await world.call("POST", "/operations/retry", { stage: "index", reason: "index_unreachable" })
    expect(done.status).toBe(202)
    expect(await done.json()).toMatchObject({ outcome: "queued", units: 2, unread: [] })
    expect(world.indexCalls).toHaveLength(1)
    expect(world.reprocessed).toEqual([])
    const idle = setup({ probing: false, resent: 0 })
    expect(await (await idle.call("POST", "/operations/retry", { stage: "index", reason: "index_unreachable" })).json()).toMatchObject({ outcome: "nothing_to_retry" })
  })

  it("refuses an index retry when search is not there or is down", async () => {
    expect((await setup().call("POST", "/operations/retry", { stage: "index", reason: "index_unreachable" })).status).toBe(422)
    expect((await setup("down").call("POST", "/operations/retry", { stage: "index", reason: "index_unreachable" })).status).toBe(422)
  })

  it("resumes a stopped service once", async () => {
    const world = setup()
    let stopped = true
    const unregister = registerService("ws-routes", "pipeline", {
      stopped: () => stopped ? { code: "child_exited", at: "2026-12-21T00:00:00.000Z", count: 5 } : null,
      resume: () => { stopped = false; return true }
    })
    try {
      expect((await world.call("POST", "/operations/resume", { service: "pipeline" })).status).toBe(202)
      const again = await world.call("POST", "/operations/resume", { service: "pipeline" })
      expect(again.status).toBe(422)
      expect(await again.json()).toMatchObject({ reason: "not_stopped" })
    } finally {
      unregister()
    }
  })

  // ---- What nobody could read is not shown as empty or good (SPEC-324 A1, C3, tests 16 to 23): the real routes, the real health read ----
  const status = async (world: ReturnType<typeof setup>) => await (await world.call("GET", "/operations/status")).json() as {
    search: { state: string }; unread: Array<{ part: string; reason: string }>; groups: Array<Record<string, unknown>>
    update: Record<string, unknown> }
  const supervisor = (events: Array<unknown> = []) => ({ starts: 1, serverStartedAt: "2026-12-21T00:00:00.000Z", workerStartedAt: null, events })
  // What the search service says of itself: its queue read (`groups`), or why not.
  const observed = (over: Record<string, unknown> = {}) => ({ supervisor: supervisor(), generation: 1, active: 0, groups: [], queueReason: null,
    latestError: null, vectors: null, reason: null, ...over })
  const searchOf = (answer: Record<string, unknown> | undefined, phase: Record<string, unknown> = { state: "ready" }): Partial<SearchApi> => ({
    state: Effect.succeed(phase as any), healthGeneration: () => 1,
    ...(answer === undefined ? {} : { health: () => Effect.succeed(observed(answer) as any) }) })
  const quiet = { worker: { groups: [] } } as const

  it("says unknown, and names why, for each reason the search state could not be read (test 16)", async () => {
    const unknown: Array<[string, Record<string, unknown> | undefined]> = [
      ["status_timeout", { reason: "status_timeout", groups: [] }],
      ["status_unavailable", { reason: "status_unavailable", groups: [] }],
      ["worker_unavailable", { groups: null, queueReason: "worker_unavailable" }],
      ["not_observed", undefined],
      ["generation_changed", { reason: "generation_changed", groups: null, queueReason: "generation_changed" }],
      ["observation_limit", { groups: null, queueReason: null }]
    ]
    for (const [why, answer] of unknown) {
      const body = await status(setup(undefined, undefined, { ...quiet, search: searchOf(answer) }))
      expect(body.search.state, why).toBe("unknown")
      expect(body.unread, why).toContainEqual({ part: "search", reason: why })
      expect(unreadLines(body.unread), why).toContain("The state of search could not be read.")   // the page's sentence for what the server sent
    }
    // A change of the pipeline between the two readings of one health read: the same word, from the pipeline's side.
    let reads = 0
    const body = await status(setup(undefined, undefined, { ...quiet, starts: () => ++reads, search: searchOf(observed()) }))
    expect(body.search.state).toBe("unknown")
    expect(body.unread).toContainEqual({ part: "search", reason: "generation_changed" })
  })

  it("says rebuilding, starting, restarting, pipeline_disabled and ready with no entry; stopped, off and a pipeline not ready win (test 16)", async () => {
    const none = async (state: string, world: World, stopped = false) => {
      const answer = setup(undefined, undefined, world)
      const unregister = stopped ? registerService("ws-routes", "search", { stopped: () => ({ code: "child_exited", at: "2026-12-21T00:00:00.000Z", count: 5 }), resume: () => true }) : () => {}
      try {
        const body = await status(answer)
        expect(body.search.state).toBe(state)
        expect(body.unread.filter((entry) => entry.part === "search")).toEqual([])
        expect(unreadLines(body.unread)).not.toContain("The state of search could not be read.")     // no sentence for a state that was read
      } finally { unregister() }
    }
    const unreadQueue = { groups: null, queueReason: "worker_unavailable" }
    await none("rebuilding", { ...quiet, search: searchOf({ groups: null, queueReason: "reconciling" }) })
    await none("starting", { ...quiet, search: searchOf(unreadQueue, { state: "starting" }) })
    await none("restarting", { ...quiet, search: searchOf({ ...unreadQueue, supervisor: supervisor([{ event: "exited", at: "2026-12-21T00:00:00.000Z", reason: "child_exited" }]) },
      { state: "starting" }) })
    await none("pipeline_disabled", { availability: { state: "down", reason: "disabled" }, search: searchOf(unreadQueue) })
    await none("waiting_for_pipeline", { availability: { state: "starting" }, search: searchOf(unreadQueue) })
    await none("off", { ...quiet, search: searchOf(unreadQueue, { state: "down", reason: "disabled" }) })
    await none("stopped", { ...quiet, search: searchOf(unreadQueue) }, true)
    await none("ready", { ...quiet, search: searchOf({ groups: [] }) })
  })

  it("says that the pipeline's groups could not be read when its worker gave none, and nothing when it answered or is disabled (test 21)", async () => {
    const worker = (name: NonNullable<World["worker"]>) => status(setup(undefined, undefined, { worker: name, search: searchOf({ groups: [] }) }))
    for (const gone of ["timeout", "unavailable", "none"] as const) {
      const answer = await worker(gone)
      expect(answer.unread.map((entry) => entry.part), gone).toContain("pipeline_groups")
      expect(unreadLines(answer.unread), gone).toContain("The groups of the pipeline could not be read: failed or waiting files may be missing here.")
    }
    expect((await status(setup(undefined, undefined, { availability: { state: "starting" }, search: searchOf({ groups: [] }) }))).unread.map((entry) => entry.part)).toContain("pipeline_groups")
    expect((await worker({ groups: [] })).unread).toEqual([])
    expect(unreadLines((await worker({ groups: [] })).unread)).toEqual([])
    const disabled = await status(setup(undefined, undefined, { availability: { state: "down", reason: "disabled" }, search: searchOf({ groups: [] }) }))
    expect(disabled.unread.map((entry) => entry.part)).not.toContain("pipeline_groups")
    // The export holds the same list, and so does the page's own reader accept the answer.
    const world = setup(undefined, undefined, { worker: "timeout", search: searchOf({ groups: [] }) })
    const exported = JSON.parse(await (await world.call("GET", "/operations/diagnostics")).text()) as { health: { unread: unknown } }
    expect(exported.health.unread).toContainEqual({ part: "pipeline_groups", reason: "status_timeout" })
  })

  it("has no number for a failed or refused graph run, over HTTP, and keeps the number a run reported itself (test 18)", async () => {
    const at = "2026-12-21T00:00:00.000Z"
    const full = { notes: 3, done: 3, unchanged: 0, skipped: 0, notDone: 0 }
    const count = async (last: unknown) => (await status(setup(undefined, last, { ...quiet, search: searchOf({ groups: [] }) }))).groups.find((group) => group["stage"] === "graph")?.["count"]
    // The Lake fails after 3 of 100 notes: complete totals, no stop, outcome `failed`.
    expect(await count({ outcome: "failed", reason: "lake_unreachable", finishedAt: at, counts: full })).toBeNull()
    for (const reason of ["time_limit", "spawn_failed", "host_shutdown"]) {
      expect(await count({ outcome: reason === "host_shutdown" ? "stopped" : "failed", reason, finishedAt: at, counts: { ...full, notStarted: 97 } }), reason).toBeNull()
    }
    expect(await count({ outcome: "refused", reason: "store_in_use", finishedAt: at })).toBeNull()
    expect(await count({ outcome: "failed", reason: "totals_inconsistent", finishedAt: at, counts: { ...full, notStarted: 2 } })).toBeNull()
    expect(await count({ outcome: "not_done", stopped: "quota_exhausted", reason: "quota_exhausted", finishedAt: at, counts: { notes: 3, notDone: 0 } })).toBeNull()   // a stop without `not_started`
    expect(await count({ outcome: "not_done", stopped: "model_endpoint_unavailable", finishedAt: at, counts: { notes: 0, notDone: 0, notStarted: 30 } })).toBe(30)
    expect(await count({ outcome: "not_done", stopped: "quota_exhausted", reason: "quota_exhausted", finishedAt: at, counts: { notes: 3, notDone: 1, notStarted: 0 } })).toBe(1)
    expect(await count({ outcome: "not_done", finishedAt: at, counts: { notes: 7, notDone: 5, notStarted: undefined }, notDoneReasons: { model_unavailable: 4 } })).toBe(5)   // a dropped log line does not make it 4
    expect(await count({ outcome: "stopped", stopped: "quota_exhausted", reason: "quota_exhausted", finishedAt: at, counts: { notes: 1, notDone: 0, notStarted: 0 } })).toBe(0)   // a reported 0 stays 0
    // "Retry now" works on a group with no number.
    const world = setup(undefined, { outcome: "failed", reason: "time_limit", finishedAt: at }, quiet)
    expect(await (await world.call("POST", "/operations/retry", { stage: "graph", reason: "time_limit" })).json()).toMatchObject({ outcome: "started" })
  })

  it("gives no starts to the index and graph groups and a limit only to conversion and description (test 20)", async () => {
    const at = "2026-12-21T00:00:00.000Z"
    const group = (stage: string, state: string, reason: string, attempts = 3) => ({ stage, state, reason, attempts, count: 2, oldestWaitMs: 1000, retryInMs: null })
    const world = setup(undefined, { outcome: "not_done", stopped: "model_endpoint_unavailable", finishedAt: at, counts: { notes: 0, notDone: 0, notStarted: 3 } }, {
      worker: { groups: [group("convert", "failed", "model_timeout"), group("describe", "failed", "model_timeout")], attemptLimit: 3 } as any,
      dispatch: [group("dispatch", "failed", "queue_full", 2)],
      search: searchOf({ groups: [group("index", "failed", "index_unreachable", 2)], vectors: { state: "failed", pending: 0, retryInMs: null, reason: null } })
    })
    const body = await status(world)
    const of = (stage: string) => body.groups.filter((entry) => entry["stage"] === stage)
    expect(of("convert")[0]).toMatchObject({ startsUsed: 3, startsLimit: 3 })
    expect(of("describe")[0]).toMatchObject({ startsLimit: 3 })
    const indexGroups = of("index")
    expect(indexGroups.length).toBeGreaterThan(0)
    for (const entry of indexGroups) expect(entry).toMatchObject({ startsLimit: null })
    expect(indexGroups.find((entry) => entry["reason"] === "index_unreachable")).toMatchObject({ startsUsed: 2, startsLimit: null })   // a real count of tries, no limit
    expect(of("dispatch")[0]).toMatchObject({ startsUsed: 2, startsLimit: null })
    expect(indexGroups.find((entry) => entry["reason"] === "vectors_failed")).toMatchObject({ count: 0, startsUsed: null })   // read as 0, never a made-up 1
    expect(of("graph")[0]).toMatchObject({ startsUsed: null, startsLimit: null, count: 3 })
  })

  const journal = (name: string, text: string) => {
    mkdirSync(join(directory, "updates", name), { recursive: true })
    writeFileSync(join(directory, "updates", name, "journal.json"), text)
  }
  const withUpdater = async (act: () => Promise<void>) => { await act() }
  const quietWorld = (): World => ({ ...quiet, search: searchOf({ groups: [] }), updater: directory })

  it("says what the updater recorded could not be read, with the update's real state where the journal is good (test 22)", async () => {
    await withUpdater(async () => {
      const read = async () => status(setup(undefined, undefined, quietWorld()))
      expect((await read()).unread.map((entry) => entry.part)).not.toContain("update")                      // no `updates` folder: none yet
      mkdirSync(join(directory, "updates"))
      expect((await read()).unread).toEqual([])                                                             // an empty one
      writeFileSync(join(directory, "status.json"), '{"reason": ')                                          // no journal, a damaged status file
      const damaged = await read()
      expect(damaged.unread).toEqual([{ part: "update", reason: "unreadable" }])
      expect(damaged.update).toMatchObject({ state: null, journalUnreadable: false })
      expect(updateWords(damaged.update as any, (code) => code ?? "")).toBe("none yet")                      // "not known" depends on the journal only
      expect(unreadLines(damaged.unread)).toEqual(["What the updater recorded could not be read in full."])
      rmSync(join(directory, "status.json"))
      journal("a", '{"state": "applied", "histo')                                                           // cut in the middle
      const cut = await read()
      expect(cut.unread).toContainEqual({ part: "update", reason: "unreadable" })
      expect(cut.update).toMatchObject({ state: null, journalUnreadable: true })
      expect(updateWords(cut.update as any, (code) => code ?? "")).toBe("not known")
      journal("a", JSON.stringify({ state: "Not A State!", history: [] }))                                  // an invalid state
      expect((await read()).unread).toContainEqual({ part: "update", reason: "unreadable" })
      journal("a", JSON.stringify({ state: "applied", history: [["x", "y", "done"]] }))
      writeFileSync(join(directory, "status.json"), '{"reason": ')                                          // a good journal, an unreadable status file
      const both = await read()
      expect(both.unread).toContainEqual({ part: "update", reason: "unreadable" })
      expect(both.update).toMatchObject({ state: "applied", startStopped: null })                           // the update's real state
      writeFileSync(join(directory, "status.json"), JSON.stringify({ reason: "intake_paused" }))
      const good = await read()
      expect(good.unread).toEqual([])
      expect(good.update).toMatchObject({ state: "applied", startStopped: "intake_paused" })
      const world = setup(undefined, undefined, quietWorld())
      journal("a", "{")
      expect(await (await world.call("GET", "/operations/status")).json()).toMatchObject({ unread: [{ part: "update" }] })
    })
  })

  it("says what a retry started when the list of files could not be read to its end (test 23)", async () => {
    const row = (index: number, reason: string) => ({ state: "failed", stage: "convert", reason, convert: { state: "failed", reason }, describe: { state: "waiting" }, contentId: "sha256:" + String(index).repeat(64) })
    const page = (rows: Array<unknown>, next: number, more: boolean) => ({ rows, queued: [], next, more })
    const press = async (world: World) => (await setup(undefined, undefined, { ...quiet, ...world }).call("POST", "/operations/retry", { stage: "convert", reason: "model_timeout" })).json()
    // Fails at its first page: nothing was found, nothing started.
    expect(await press({ pages: () => { throw new Error("page") } })).toMatchObject({ outcome: "not_read", units: null, unread: [{ part: "files", reason: "unreadable" }] })
    // Fails at the second page after files that can start: they are started, and the list is said to be unread.
    expect(await press({ pages: (after) => { if (after === 0) return page([row(1, "model_timeout"), row(2, "model_timeout")], 2, true); throw new Error("page") } }))
      .toMatchObject({ outcome: "queued", units: 2, unread: [{ part: "files" }] })
    // Later page unread, and each file found was refused: nothing was started, so `not_read` and not `nothing_to_retry`.
    expect(await press({ refuseReprocess: true, pages: (after) => { if (after === 0) return page([row(1, "model_timeout")], 1, true); throw new Error("page") } }))
      .toMatchObject({ outcome: "not_read", units: null, refused: 1, unread: [{ part: "files" }] })
    // A whole list without a match: nothing to retry, and nothing unread.
    expect(await press({ pages: () => page([row(1, "other_reason")], 1, false) })).toMatchObject({ outcome: "nothing_to_retry", units: 0, unread: [] })
  })
})
