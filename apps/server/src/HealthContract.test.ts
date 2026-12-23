// The contract between the server's health answer and the Models page's strict reader (SPEC-324, Amendment 1, C3): the answer is the one the
// route really encodes, with a group in every state, `check` null and set, the index and graph, and a stopped service, and it goes through
// the page's own reader. The two shapes are kept by hand on both sides; this test is what keeps them one.
import { assert, describe, it } from "@effect/vitest"
import { ConfigProvider, DateTime, Effect, Layer, Schema } from "effect"
import { readFileSync } from "node:fs"
import { WorkerHealth } from "./PipelineHealth.ts"
import { HttpRouter } from "effect/http"
import { NodeHttpServer } from "@effect/platform-node"
import { mkdtempSync, rmSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { decodeHealth } from "../../web/src/healthSchema.ts"
import { decodeModelConfigCheck } from "./ModelConfigCheck.ts"
import { GraphRun } from "./GraphRun.ts"
import { ModelsPageCheck, type ModelsPageState } from "./Pipeline.ts"
import { ModelsRoutes } from "./ModelsRoutes.ts"
import { PipelineView } from "./PipelineView.ts"
import { Search } from "./Search.ts"
import { registerService } from "./ServiceControl.ts"
import { CurrentWorkspace } from "./Workspace.ts"

// The worker's health as the module really produces it (`apps/mdfy-pipeline/tests/test_a5_health_fixture.py` writes and checks the file),
// with the operation its HTTP layer adds, through the server's own strict decoder, as `PipelineClient.health` reads it.
const fixture = JSON.parse(readFileSync(new URL("../../mdfy-pipeline/tests/fixtures/worker_health.json", import.meta.url), "utf8"))
const worker = (groups: ReadonlyArray<Record<string, unknown>> = fixture.groups) =>
  Schema.decodeUnknownSync(WorkerHealth, { onExcessProperty: "error" })({
    operation: "01a29e8b-af11-7368-979b-562e8d355fc7", ...fixture, groups, latestError: fixture.latestError
  })
const group = (stage: string, state: string, reason: string, over: Record<string, unknown> = {}) =>
  ({ stage, state, reason, attempts: 1, count: 2, oldestWaitMs: 1000, retryInMs: null, ...over })

const checkJson = JSON.stringify({
  version: 1, valid: true, origin: "file", config_sha256: "0".repeat(64), layer: "owner", routes: { text: "harness", media: "harness" },
  jobs: [], leaves: [], consents: [], nothing_leaves: false, env_overrides: [], env_names: [], models: [], models_configured: false, errors: []
})

const read = (groups: ReadonlyArray<Record<string, unknown>>, extra: { index?: ReadonlyArray<Record<string, unknown>> | null; last?: unknown; vectors?: Record<string, unknown> } = {}) =>
  Effect.gen(function*() {
    const dir = mkdtempSync(join(tmpdir(), "health-contract-"))
    writeFileSync(join(dir, "models.toml"), "layer = 'invented'\n")
    const state: ModelsPageState = { kind: "read", check: decodeModelConfigCheck(checkJson)!.page, at: DateTime.toDate(DateTime.makeUnsafe("2026-12-08T10:00:00Z")) }
    const supervisor = { serverStartedAt: "2026-12-21T00:00:00.000Z", workerStartedAt: "2026-12-21T00:00:01.000Z", starts: 1, events: [] }
    const web = HttpRouter.toWebHandler(ModelsRoutes.pipe(Layer.provide([
      Layer.succeed(ModelsPageCheck, ModelsPageCheck.of({ latest: Effect.succeed(state), workerHealth: () => Promise.resolve(worker(groups)) })),
      Layer.mock(PipelineView)({ availability: Effect.succeed({ state: "ready" }), health: Effect.succeed({ availability: { state: "ready" }, ...supervisor }) } as any),
      Layer.mock(GraphRun)({ status: Effect.succeed({ available: true, last: extra.last } as any) }),
      Layer.succeed(Search, {
        state: Effect.succeed({ state: "ready" }),
        health: () => Effect.succeed({ supervisor, generation: 1, active: 0, groups: extra.index ?? [], queueReason: null, latestError: null,
          vectors: extra.vectors ?? (extra.index ? { state: "unavailable", pending: 3, retryInMs: 5000, reason: null } : null), reason: null }),
        healthGeneration: () => 1
      } as any),
      Layer.succeed(CurrentWorkspace, { id: "default", env: {}, dataDir: dir } as any),
      ConfigProvider.layer(ConfigProvider.fromUnknown({ DATA_DIR: dir })),
      NodeHttpServer.layerHttpServices
    ])), { disableLogger: true })
    try {
      const response = yield* Effect.promise(() => web.handler(new Request("http://127.0.0.1/configuration/models", { headers: { host: "127.0.0.1:8100" } })))
      return (yield* Effect.promise(() => response.json())) as any
    } finally {
      yield* Effect.promise(() => web.dispose())
      rmSync(dir, { recursive: true, force: true })
    }
  })

const pageReads = (answer: any) => {
  const result = decodeHealth(answer.health)
  assert.isTrue(result._tag === "Some", JSON.stringify(answer.health.queues))
}

describe("the health answer and the page's strict reader", () => {
  it.effect("reads a group in every state, with `check` null and set", () => Effect.gen(function*() {
    const answer = yield* read([
      group("describe", "running", "working"), group("describe", "eligible", "queued"),
      group("describe", "exhausted", "attempts_exhausted"), group("describe", "failed", "model_unreachable", { check: null }),
      group("describe", "held", "harness_runtime_unavailable", { check: "docker_unavailable", retryInMs: 30000 }),
      group("describe", "skipped", "model_not_configured", { check: "image_missing" }),
      group("convert", "skipped", "unsupported_source", { check: null }), group("convert", "held", "docling_unavailable"),
      group("convert", "failed", "pages_unread"), group("convert", "held", "weights_missing", { check: null }),
      group("convert", "running", "working"), group("describe", "held", "pages_waiting", { check: null })
    ])
    assert.isTrue(answer.health.queues.flatMap((queue: any) => queue.groups).some((g: any) => g.state === "held" && g.reason === "pages_waiting"))
    assert.isTrue(answer.health.queues.flatMap((queue: any) => queue.groups).some((g: any) => g.reason === "pages_unread"))
    assert.isTrue(answer.health.queues.flatMap((queue: any) => queue.groups).some((g: any) => g.check === "image_missing"))
    pageReads(answer)
  }))

  it.effect("reads the index's groups and a vector job that is down, and a failed graph run", () => Effect.gen(function*() {
    const answer = yield* read([], {
      index: [{ stage: "index", state: "retry_wait", reason: "retry", attempts: 1, count: 3, oldestWaitMs: 10, retryInMs: 5000 }],
      last: { operationId: "g", job: "process", outcome: "not_done", stopped: "model_endpoint_unavailable", finishedAt: "2026-12-21T00:00:00.000Z" }
    })
    pageReads(answer)
  }))

  it.effect("carries why the vector job is down to the page, and never a word that is no code", () => Effect.gen(function*() {
    for (const [given, shown] of [["model_unreadable", "model_unreadable"], ["model_load_failed", "model_load_failed"], [null, null],
      ["/an/invented path", "vectors_failed"]] as const) {
      const answer = yield* read([], { vectors: { state: "failed", pending: 3, retryInMs: null, reason: given } })
      assert.strictEqual(answer.health.services.search.vectors.reason, shown)
      pageReads(answer)
    }
  }))

  it.effect("reads what the worker really produced, with an error, and a stopped pipeline, search and graph", () => Effect.gen(function*() {
    const stop = (name: "pipeline" | "search" | "graph", count: number) => registerService("default", name,
      { stopped: () => ({ code: count > 1 ? "child_exited" : "worker_binding", at: "2026-12-21T00:00:00.000Z", count }), resume: () => true })
    const off = [stop("pipeline", 5), stop("search", 5), stop("graph", 1)]
    try {
      const answer = yield* read(fixture.groups)
      assert.isNotNull(answer.health.latestError)
      for (const name of ["pipeline", "search", "graph"]) assert.strictEqual(answer.health.services[name].state, "stopped", name)
      pageReads(answer)
    } finally { off.forEach((f) => f()) }
  }))
})
