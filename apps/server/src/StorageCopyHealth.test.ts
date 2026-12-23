import { assert, describe, it } from "@effect/vitest"
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { wholeStoreCopyEvidence } from "./StorageHealth.ts"

// SPEC-329, B2: the page's backup line for an install without a protected profile, read from the updater's `last-copy.json`.
describe("The whole-store copy in the health of a workspace", () => {
  const stamp = (offsetMs: number) => new Date(Date.now() - offsetMs).toISOString()
  const world = () => {
    const root = mkdtempSync(join(tmpdir(), "kos-copy-health-"))
    const copies = join(root, "copies")
    mkdirSync(copies)
    return { root, copies, write: (name: string, value: unknown) => writeFileSync(join(root, name), JSON.stringify(value)) }
  }

  it("says why there is no copy to show, in the codes of the specification", async () => {
    const { root, copies, write } = world()
    try {
      assert.equal((await wholeStoreCopyEvidence(undefined)).reason, "not_set_up")
      assert.equal((await wholeStoreCopyEvidence(root)).reason, "not_set_up")
      write("setup.json", { backups: copies })
      assert.equal((await wholeStoreCopyEvidence(root)).reason, "no_copy")
      write("last-copy.json", { format: 1, id: "c1", finished: stamp(1000), complete: true, originals_missing: 0, originals_damaged: 0 })
      assert.equal((await wholeStoreCopyEvidence(root)).reason, "copy_missing")   // the folder the record names is not there
    } finally {
      rmSync(root, { recursive: true, force: true })
    }
  })

  it("reads a current whole copy, an old one and one with originals missing, and hashes nothing", async () => {
    const { root, copies, write } = world()
    try {
      write("setup.json", { backups: copies })
      mkdirSync(join(copies, "c1"))
      writeFileSync(join(copies, "c1", "copy.json"), "not even json: only its presence is read")
      write("last-copy.json", { format: 1, id: "c1", finished: stamp(1000), complete: true, originals_missing: 0, originals_damaged: 0 })
      const current = await wholeStoreCopyEvidence(root)
      assert.deepInclude(current, { source: "whole_store_copy", freshness: "current", restorability: "checksums_verified",
        restoreReason: "verified_at_capture", reason: null, freshnessReason: null })
      write("last-copy.json", { format: 1, id: "c1", finished: stamp(8 * 86_400_000), complete: true, originals_missing: 0, originals_damaged: 0 })
      assert.deepInclude(await wholeStoreCopyEvidence(root), { freshness: "old", freshnessReason: "older_than_limit" })
      write("ops.json", { notice_after_days: 30 })
      assert.equal((await wholeStoreCopyEvidence(root)).freshness, "current")
      write("last-copy.json", { format: 1, id: "c1", finished: stamp(1000), complete: false, originals_missing: 2, originals_damaged: 0 })
      assert.deepInclude(await wholeStoreCopyEvidence(root), { restorability: "incomplete", restoreReason: "originals_missing" })
    } finally {
      rmSync(root, { recursive: true, force: true })
    }
  })
})
