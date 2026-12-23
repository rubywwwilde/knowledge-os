import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { afterEach, beforeEach, describe, expect, it } from "vitest"
import { readDependencies } from "./OperationsState.ts"
import { readModelVersions } from "./WorkspaceHealth.ts"

let dir: string
beforeEach(() => { dir = mkdtempSync(join(tmpdir(), "ops-deps-")); mkdirSync(join(dir, "mdfy-pipeline")) })
afterEach(() => rmSync(dir, { recursive: true, force: true }))

describe("dependency rows and model versions read from what the worker recorded", () => {
  it("reports a dependency the worker has not looked at as not observed, and never probes", () => {
    const rows = readDependencies(dir)
    expect(rows.map((row) => [row.dependency, row.state])).toEqual([["container_runtime", "not_observed"], ["docling_runtime", "not_observed"]])
  })

  it("takes the worker's last observation with its time, and one row per recorded local endpoint", () => {
    writeFileSync(join(dir, "mdfy-pipeline", "dependencies.json"), JSON.stringify({
      container_runtime: { state: "down", check: "docker_unavailable", observed_at: "2026-12-21T10:00:00+00:00" }
    }))
    writeFileSync(join(dir, "mdfy-pipeline", "model-versions.json"), JSON.stringify({
      describe: { version: "local-model-7", reason: null }, answer: { version: null, reason: "endpoint_unreported" }
    }))
    const rows = readDependencies(dir)
    expect(rows[0]).toMatchObject({ dependency: "container_runtime", state: "down", reason: "docker_unavailable", observedAt: "2026-12-21T10:00:00+00:00" })
    expect(rows.find((row) => row.dependency === "model_endpoint_describe")).toMatchObject({ state: "reported" })
    expect(rows.find((row) => row.dependency === "model_endpoint_answer")).toMatchObject({ state: "unreported", reason: "endpoint_unreported" })
  })

  it("shows a dependency that last answered as ok, with the time of that observation", () => {
    writeFileSync(join(dir, "mdfy-pipeline", "dependencies.json"), JSON.stringify({
      docling_runtime: { state: "up", check: "-", observed_at: "2026-12-21T11:00:00+00:00" }
    }))
    expect(readDependencies(dir).find((row) => row.dependency === "docling_runtime")).toMatchObject({ state: "ok", observedAt: "2026-12-21T11:00:00+00:00" })
  })

  it("shows the page model and the speech weights once the worker has looked at them (SPEC-327)", () => {
    writeFileSync(join(dir, "mdfy-pipeline", "dependencies.json"), JSON.stringify({
      model_endpoint_read_pages: { state: "down", check: "endpoint_unreachable", observed_at: "2026-12-21T11:00:00+00:00" },
      speech_weights: { state: "down", check: "weights_missing", observed_at: "2026-12-21T12:00:00+00:00" }
    }))
    const rows = readDependencies(dir)
    expect(rows.find((row) => row.dependency === "model_endpoint_read_pages")).toMatchObject({ state: "down", reason: "endpoint_unreachable" })
    expect(rows.find((row) => row.dependency === "speech_weights")).toMatchObject({ state: "down", reason: "weights_missing" })
  })

  it("keeps a plain label and drops an address, a path or an unknown reason", () => {
    writeFileSync(join(dir, "mdfy-pipeline", "model-versions.json"), JSON.stringify({
      a: { version: "good-label-1", reason: null }, b: { version: "http://x.invalid/m", reason: "whatever" }
    }))
    expect(readModelVersions(dir)).toEqual({ a: { version: "good-label-1", reason: null }, b: { version: null, reason: "not_checked" } })
    expect(readModelVersions(join(dir, "missing"))).toEqual({})
  })
})
