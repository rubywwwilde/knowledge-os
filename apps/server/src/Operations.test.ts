import { describe, expect, it } from "vitest"
import { dependencyRows, graphEndpoint, graphFailure, graphGroupOf, indexGroupOf, searchStateOf } from "./Operations.ts"
import { service } from "./WorkspaceHealth.ts"

const finishedAt = "2026-12-22T10:00:00.000Z"

describe("a failed run with nothing left stays a group", () => {
  it("is drawn with no note counted as waiting, never with a made-up 1", () => {
    const finishedAt = "2026-12-21T00:00:00.000Z"
    const own = { outcome: "not_done", finishedAt, stopped: "quota_exhausted" }
    expect(graphFailure({ ...own, counts: { notDone: 0, notStarted: 0 } })).toEqual({ code: "quota_exhausted", notes: 0 })
    expect(graphGroupOf({ ...own, counts: { notDone: 0, notStarted: 0 } }, Date.parse(finishedAt)))
      .toMatchObject([{ stage: "graph", state: "failed", reason: "quota_exhausted", count: 0 }])
    expect(graphFailure({ ...own, counts: { notDone: 1, notStarted: 3 } })).toEqual({ code: "quota_exhausted", notes: 4 })
    // A run that failed, was refused or was ended by the server has no number: not known, never 0 (SPEC-324 C3).
    expect(graphFailure({ outcome: "failed", finishedAt, reason: "spawn_failed" })).toEqual({ code: "spawn_failed", notes: null })
    expect(graphFailure({ outcome: "failed", finishedAt, reason: "time_limit", counts: { notDone: 0, notStarted: 40 } })).toEqual({ code: "time_limit", notes: null })
    expect(graphFailure({ outcome: "stopped", finishedAt, reason: "host_shutdown", counts: { notDone: 0, notStarted: 9 } })).toEqual({ code: "host_shutdown", notes: null })
    expect(graphFailure({ ...own, counts: { notDone: 0 } })).toEqual({ code: "quota_exhausted", notes: null })       // a stop without `not_started`
    expect(graphFailure({ outcome: "not_done", finishedAt, counts: { notDone: 5 }, notDoneReasons: { model_unavailable: 4 } }))
      .toEqual({ code: "model_unavailable", notes: 5 })                                                             // the run's own `notDone`, not the sum of the reasons
  })
})

describe("what the operations status says of the graph, the index and the search (SPEC-324, Amendment 1, C3)", () => {
  it("names the stop and the notes of a run that exits 7, which has no reason of its own", () => {
    const stopped = { outcome: "not_done", stopped: "model_endpoint_unavailable", finishedAt, counts: { notDone: 0, notStarted: 30 } }
    expect(graphFailure(stopped)).toEqual({ code: "model_endpoint_unavailable", notes: 30 })
    expect(graphGroupOf(stopped, Date.parse(finishedAt) + 5000)).toMatchObject([{ stage: "graph", reason: "model_endpoint_unavailable", class: "dependency", count: 30, oldestWaitMs: 5000 }])
    const notes = { outcome: "not_done", finishedAt, counts: { notDone: 5 }, notDoneReasons: { model_unavailable: 4, model_unreachable: 1 } }
    expect(graphFailure(notes)).toEqual({ code: "model_unavailable", notes: 5 })
    expect(graphGroupOf(notes, 0)).toMatchObject([{ reason: "model_unavailable", class: "reversible", count: 5 }])
  })

  it("counts the notes the schedule left as attempts_exhausted in a group of their own, beside a failure", () => {
    const run = { outcome: "done", finishedAt, skippedReasons: { attempts_exhausted: 4, not_final: 2 } }
    expect(graphGroupOf(run, 0)).toMatchObject([{ stage: "graph", state: "exhausted", reason: "attempts_exhausted", count: 4 }])
    const both = { outcome: "not_done", stopped: "model_endpoint_unavailable", finishedAt, counts: { notDone: 0, notStarted: 3 }, skippedReasons: { attempts_exhausted: 1 } }
    expect(graphGroupOf(both, 0).map((g) => [g.reason, g.count])).toEqual([["model_endpoint_unavailable", 3], ["attempts_exhausted", 1]])
  })

  it("has no graph group for a run that finished, or that left nothing to name", () => {
    expect(graphGroupOf({ outcome: "done", finishedAt }, 0)).toEqual([])
    expect(graphGroupOf({ outcome: "done_with_refusals", finishedAt }, 0)).toEqual([])
    expect(graphGroupOf({ outcome: "not_done", finishedAt }, 0)).toEqual([])
    expect(graphGroupOf(undefined, 0)).toEqual([])
    expect(graphGroupOf({ outcome: "failed", reason: "spawn_failed", finishedAt }, 0)).toMatchObject([{ reason: "spawn_failed", count: null }])
  })

  it("reads the graph's endpoint from the stop, and calls it up once a run got as far as its notes", () => {
    expect(graphEndpoint({ outcome: "not_done", stopped: "model_endpoint_unavailable", finishedAt })).toMatchObject({ state: "down", reason: "model_endpoint_unavailable" })
    expect(graphEndpoint({ outcome: "not_done", finishedAt, notDoneReasons: { model_unavailable: 2 } })).toMatchObject({ state: "not_observed" })
    expect(graphEndpoint({ outcome: "failed", reason: "spawn_failed", finishedAt })).toMatchObject({ state: "not_observed" })
    expect(graphEndpoint({ outcome: "done", finishedAt, counts: { done: 3 } })).toMatchObject({ state: "ok", observedAt: finishedAt })
    expect(graphEndpoint(undefined)).toMatchObject({ state: "not_observed" })
  })

  it("lists a dependency once, whether the worker recorded it or the graph's last run gives it", () => {
    const graphRow = { dependency: "model_endpoint_extract_graph", state: "down" }
    expect(dependencyRows([{ dependency: "container_runtime", state: "up" }], graphRow).map((row) => row.dependency))
      .toEqual(["container_runtime", "model_endpoint_extract_graph"])
    expect(dependencyRows([{ dependency: "model_endpoint_extract_graph", state: "reported" }], graphRow)).toEqual([graphRow])      // the run's word wins over a label
    const none = { dependency: "model_endpoint_extract_graph", state: "not_observed" }
    expect(dependencyRows([{ dependency: "model_endpoint_extract_graph", state: "reported" }], none)).toEqual([{ dependency: "model_endpoint_extract_graph", state: "reported" }])
  })

  it("gives the index group of a vector job that is down or failed, with its count and next probe", () => {
    expect(indexGroupOf({ state: "unavailable", pending: 12, retryInMs: 30_000 })).toMatchObject([
      { stage: "index", state: "held", reason: "vectors_unavailable", class: "reversible", count: 12, retryInMs: 30_000 }])
    expect(indexGroupOf({ state: "failed", pending: 0, retryInMs: null })).toMatchObject([{ reason: "vectors_failed", count: 0, startsUsed: null, startsLimit: null }])   // read as 0, never a made-up 1
    // SPEC-327 B4: a local model's own code, with its class; a code outside the table keeps the group's general word.
    expect(indexGroupOf({ state: "failed", pending: 4, retryInMs: null, reason: "model_unreadable" })).toMatchObject([{ reason: "model_unreadable", class: "dependency" }])
    expect(indexGroupOf({ state: "failed", pending: 4, retryInMs: null, reason: "model_load_failed" })).toMatchObject([{ reason: "model_load_failed", class: "reversible" }])
    expect(indexGroupOf({ state: "unavailable", pending: 4, retryInMs: null, reason: "invented" })).toMatchObject([{ reason: "vectors_unavailable" }])
    expect(indexGroupOf({ state: "used", pending: 0, retryInMs: null })).toEqual([])
    expect(indexGroupOf(null)).toEqual([])
  })

  it("gives the search state the first of its words that is true, and says why when it is unknown (SPEC-324 C3)", () => {
    const base = { stopped: false, pipelinePhase: "ready", indexQueue: { reason: null, count: 0 }, vectorsWaiting: false }
    const state = (over: object) => searchStateOf({ ...base, ...over }).state
    expect(state({ stopped: true })).toBe("stopped")
    expect(state({ stopped: true, disabled: true, pipelinePhase: "starting", indexQueue: undefined })).toBe("stopped")
    expect(state({ disabled: true })).toBe("off")
    expect(state({ disabled: true, pipelinePhase: "starting" })).toBe("off")
    expect(state({ pipelineDisabled: true, pipelinePhase: "down", indexQueue: { reason: "worker_unavailable", count: null } })).toBe("pipeline_disabled")
    expect(state({ pipelinePhase: "starting" })).toBe("waiting_for_pipeline")
    expect(state({ searchState: "starting", indexQueue: { reason: "worker_unavailable", count: null } })).toBe("starting")
    expect(state({ searchState: "restarting", indexQueue: { reason: "worker_unavailable", count: null } })).toBe("restarting")
    expect(state({ indexQueue: { reason: "reconciling", count: null } })).toBe("rebuilding")
    expect(state({ indexQueue: { reason: null, count: 4 } })).toBe("rebuilding")
    expect(state({ vectorsWaiting: true })).toBe("vectors_waiting")
    expect(state({})).toBe("ready")
    expect(searchStateOf({ ...base, indexQueue: undefined })).toEqual({ state: "unknown", why: "not_observed" })
    // The service's own reason goes before the queue's.
    expect(searchStateOf({ ...base, searchReason: "status_timeout", indexQueue: { reason: "worker_unavailable", count: null } })).toEqual({ state: "unknown", why: "status_timeout" })
    expect(searchStateOf({ ...base, searchReason: "status_unavailable" })).toEqual({ state: "unknown", why: "status_unavailable" })
    expect(searchStateOf({ ...base, indexQueue: { reason: "observation_limit", count: null } })).toEqual({ state: "unknown", why: "observation_limit" })
  })

  it("shows a stopped service as stopped in the health read too, with the reason", () => {
    const supervisor = { starts: 5, serverStartedAt: finishedAt, workerStartedAt: null,
      events: [{ event: "start_failed" as const, at: finishedAt, reason: "child_exited" }] }
    expect(service({ state: "starting" }, supervisor, null, null).state).toBe("restarting")
    const stopped = service({ state: "starting" }, supervisor, null, null, null, { code: "child_exited", at: finishedAt })
    expect(stopped).toMatchObject({ state: "stopped", reason: "repeating_failure" })
    expect(stopped.latestError).toEqual({ at: finishedAt, reason: "child_exited" })
  })
})
