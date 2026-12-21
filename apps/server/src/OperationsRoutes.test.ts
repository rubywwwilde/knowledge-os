import { NodeServices } from "@effect/platform-node"
import { Effect, Layer } from "effect"
import { HttpRouter, HttpServer } from "effect/http"
import { mkdtempSync, rmSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { afterEach, beforeEach, describe, expect, it } from "vitest"
import { GraphRun } from "./GraphRun.ts"
import { OperationsRoutes } from "./OperationsRoutes.ts"
import { Search, SearchUnavailable } from "./Search.ts"
import { PipelineView } from "./PipelineView.ts"
import { recordDiagnostic } from "./OperationsDiagnostics.ts"
import { registerService } from "./ServiceControl.ts"
import { CurrentWorkspace } from "./Workspace.ts"

let directory: string
let dispose: () => Promise<void>
beforeEach(() => { directory = mkdtempSync(join(tmpdir(), "operations-routes-")) })
afterEach(async () => {
  await dispose?.()
  rmSync(directory, { recursive: true, force: true })
})

const setup = (indexRetry?: { probing: boolean; resent: number } | "down") => {
  const reprocessed: Array<string> = []
  const indexCalls: Array<string> = []
  const web = HttpRouter.toWebHandler(OperationsRoutes.pipe(Layer.provide([
    Layer.mock(PipelineView)({
      availability: Effect.succeed({ state: "ready" }),
      health: Effect.succeed({ availability: { state: "ready" }, serverStartedAt: "2026-12-21T00:00:00.000Z", workerStartedAt: null, starts: 1, events: [] }),
      items: () => Effect.succeed({ rows: [{ state: "failed", stage: "convert", reason: "model_timeout", contentId: "sha256:" + "0".repeat(64) }], queued: [], next: 1, more: false } as any),
      reprocess: (contentId, step) => Effect.sync(() => { reprocessed.push(step); return { contentId, step, baseline: 1, epoch: null } })
    }),
    Layer.mock(GraphRun)({ status: Effect.succeed({ available: true } as any), readStatus: () => Effect.succeed({ available: true } as any), start: () => Effect.void }),
    ...(indexRetry === undefined ? [] : [Layer.succeed(Search, {
      state: Effect.succeed({ state: "ready" }), progress: Effect.succeed({ notes: 0, units: 0, pendingVectors: 0, pendingNotes: 0, complete: true }),
      query: () => Effect.die("unused"),
      retryIndex: (id: string) => { indexCalls.push(id); return indexRetry === "down" ? Effect.fail(new SearchUnavailable({ state: { state: "down", reason: "worker_unavailable" } })) : Effect.succeed(indexRetry) }
    } as any)]),
    Layer.succeed(CurrentWorkspace, { id: "ws-routes", env: {}, dataDir: directory } as any),
    HttpServer.layerServices, NodeServices.layer
  ])), { disableLogger: true })
  dispose = async () => { await web.dispose() }
  const call = (method: string, path: string, body?: unknown, type = "application/json") => web.handler(new Request("http://127.0.0.1" + path, {
    method, headers: { host: "127.0.0.1:8100", ...(body === undefined ? {} : { "content-type": type }) },
    ...(body === undefined ? {} : { body: typeof body === "string" ? body : JSON.stringify(body) })
  }))
  return { call, reprocessed, indexCalls }
}

describe("the operations routes of the web view", () => {
  it("answers the status without a retry or a write, and exports diagnostics as one download", async () => {
    const world = setup()
    const status = await world.call("GET", "/operations/status")
    expect(status.status).toBe(200)
    expect(await status.json()).toMatchObject({ workspace: "ws-routes", update: { known: false } })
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
  })

  it("retries the index: the vector probe and the pending deliveries, through the Search service only", async () => {
    const world = setup({ probing: true, resent: 2 })
    const done = await world.call("POST", "/operations/retry", { stage: "index", reason: "index_unreachable" })
    expect(done.status).toBe(202)
    expect(await done.json()).toMatchObject({ outcome: "queued", units: 2 })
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
})
