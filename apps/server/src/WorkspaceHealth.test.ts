import { assert, describe, it } from "@effect/vitest"
import { Schema } from "effect"
import { randomUUID } from "node:crypto"
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { failureClasses } from "./FailureClasses.ts"
import { checkCodes } from "./PipelineHealth.ts"
import { digest, identity } from "./KwizProfile.ts"
import { WorkerHealth } from "./PipelineHealth.ts"
import { backupEvidence } from "./StorageHealth.ts"
import { service } from "./WorkspaceHealth.ts"

describe("Workspace health evidence", () => {
  it("distinguishes timeouts, restarts, disabled and busy without copying an untrusted reason", () => {
    const at = "2026-01-01T00:00:00.000Z"
    const supervisor = { starts: 2, serverStartedAt: at, workerStartedAt: null,
      events: [{ event: "exited" as const, at, reason: "private_marker" }] }
    const restarting = service({ state: "starting" }, supervisor, null, null)
    assert.equal(restarting.state, "restarting")
    assert.deepEqual(restarting.latestError, { at, reason: "exited" })
    assert.equal(service({ state: "ready" }, supervisor, null, "status_timeout").state, "stalled")
    assert.equal(service({ state: "ready" }, supervisor, "busy", null).state, "busy")
    assert.equal(service({ state: "down", reason: "disabled" }, supervisor, null, null).state, "disabled")
  })

  it("rejects unrecognised fields and reasons in the worker summary", () => {
    const read = Schema.decodeUnknownSync(WorkerHealth, { onExcessProperty: "error" })
    const summary = { operation: "019063d0-b3a3-74de-a863-52dd960ea9fe", activity: "idle" as const,
      attemptLimit: 3, groups: [], latestError: null }
    assert.deepEqual(read(summary), summary)
    assert.throws(() => read({ ...summary, marker: "private" }))
    assert.throws(() => read({ ...summary, latestError: { at: "2026-01-01T00:00:00.000000+00:00", reason: "private_marker" } }))
  })

  it("passes every code of the class table and every check code as it is, and a skipped group with its check (Amendment 1, C3)", () => {
    const read = Schema.decodeUnknownSync(WorkerHealth, { onExcessProperty: "error" })
    const group = (reason: string, state = "failed", check?: string) => ({
      stage: "describe" as const, state, reason, attempts: 0, count: 1, oldestWaitMs: 0, retryInMs: null, ...(check ? { check } : {})
    })
    const codes = [...Object.values(failureClasses).flat(), ...checkCodes]
    const summary = { operation: "019063d0-b3a3-74de-a863-52dd960ea9fe", activity: "idle" as const, attemptLimit: 3,
      groups: codes.slice(0, 100).map((code) => group(code)), latestError: null }
    assert.equal(read(summary).groups.length, 100)
    for (const code of codes) assert.equal(read({ ...summary, groups: [group(code)] }).groups[0]!.reason, code)
    assert.equal(read({ ...summary, groups: [group("model_not_configured", "skipped", "image_missing")] }).groups[0]!.check, "image_missing")
    assert.throws(() => read({ ...summary, groups: [group("private_marker")] }))
  })

  it("knows every check code of the worker, and reads the groups of refused local rereads with their checks", () => {
    const worker = readFileSync(new URL("../../mdfy-pipeline/src/memory_os/door_health.py", import.meta.url), "utf8")
    const codes = /^CHECK_CODES = frozenset\(\{([\s\S]*?)\}\)/mu.exec(worker)?.[1] ?? ""
    assert.deepEqual([...codes.matchAll(/"([a-z_]+)"/gu)].map((match) => match[1]!).sort(), [...checkCodes].sort())
    // As `test_legacy_reread.py` sees it leave the worker.
    const groups = (["page_model_text_would_be_lost", "text_would_be_lost"] as const).map((check) =>
      ({ stage: "describe", state: "skipped", reason: "section_map_unavailable", attempts: 0, count: 1, oldestWaitMs: 0, retryInMs: null, check }) as const)
    const read = Schema.decodeUnknownSync(WorkerHealth, { onExcessProperty: "error" })
    assert.deepEqual(read({ operation: "019063d0-b3a3-74de-a863-52dd960ea9fe", activity: "idle", attemptLimit: 3, groups, latestError: null }).groups, groups)
  })

  it("says a stop at the first failure by its own code, not as repeating failures", () => {
    const supervisor = { starts: 1, serverStartedAt: "2026-12-21T00:00:00.000Z", workerStartedAt: null, events: [] }
    const first = service({ state: "down", reason: "worker_binding" } as any, supervisor, null, null, null, { code: "worker_binding", at: "2026-12-21T00:00:00.000Z", count: 1 })
    assert.include(first, { state: "stopped", reason: "worker_binding" })
    const repeated = service({ state: "down", reason: "x" } as any, supervisor, null, null, null, { code: "child_exited", at: "2026-12-21T00:00:00.000Z", count: 5 })
    assert.include(repeated, { state: "stopped", reason: "repeating_failure" })
  })

  it("keeps age without a policy and rejects incomplete, foreign or changed snapshot evidence", async () => {
    const root = mkdtempSync(join(tmpdir(), "health-"))
    try {
      const setup = randomUUID()
      const snapshot = randomUUID()
      const profile = digest("synthetic")
      const workspace = { id: "default", name: "Example", storeId: "store", dataDir: root, base: "", apart: [], env: {},
        checkInput: Object.assign(() => undefined, { setupId: setup, backupRoots: [{ path: root, identity: identity(root), profileHash: profile }] }) }
      const captured = "2020-01-01T00:00:00.000Z"
      const fileOf = (role: string) => ({ role, size: 10, sha256: digest(role) })
      const manifestBody = { format: 1, snapshot_id: snapshot, workspace: workspace.storeId, captured,
        source: { state: { id: setup, stage: "ready", binding: { hash: profile } } },
        files: { "sync.sqlite": fileOf("history"), "graph.sqlite": fileOf("graph"), "mention-types.json": fileOf("registry") },
        counts: { files: 3, events: 3, versions: 0, blobs: 0, receipts: 0, folders: 0 } }
      const published = JSON.stringify(manifestBody)
      const proof = { format: 1, snapshot, digest: digest(published), captured, verified: captured, setup, profile, workspace: workspace.storeId }
      const file = join(root, ".kwiz-verified-" + setup + ".json")
      assert.isNull((await backupEvidence(workspace)).verifiedAt)
      writeFileSync(file, JSON.stringify(proof), { mode: 0o600 })
      assert.isNull((await backupEvidence(workspace)).verifiedAt)
      mkdirSync(join(root, snapshot), { mode: 0o700 })
      const manifest = join(root, snapshot, "manifest.json")
      const incomplete = JSON.stringify({ ...manifestBody, files: {} })
      writeFileSync(manifest, incomplete, { mode: 0o600 })
      writeFileSync(file, JSON.stringify({ ...proof, digest: digest(incomplete) }))
      assert.isNull((await backupEvidence(workspace)).verifiedAt)
      writeFileSync(file, JSON.stringify(proof))
      writeFileSync(manifest, published)
      const result = await backupEvidence(workspace)
      assert.equal(result.verifiedAt, captured)
      assert.isAbove(result.ageMs!, 0)
      assert.equal(result.freshnessReason, "no_policy")
      assert.isNull((await backupEvidence({ ...workspace, storeId: "other" })).verifiedAt)
      writeFileSync(manifest, published + " ")
      assert.isNull((await backupEvidence(workspace)).verifiedAt)
    } finally {
      rmSync(root, { recursive: true, force: true })
    }
  })
})
