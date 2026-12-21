import { mkdirSync, mkdtempSync, readdirSync, readFileSync, rmSync, symlinkSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { afterEach, beforeEach, describe, expect, it } from "vitest"
import { instanceDigest, markName, markScratch, sweepScratch } from "./ScratchSweep.ts"

let root: string
beforeEach(() => { root = mkdtempSync(join(tmpdir(), "scratch-sweep-")) })
afterEach(() => { rmSync(root, { recursive: true, force: true }) })

const listing = (path: string): string => JSON.stringify(readdirSync(path, { recursive: true }).sort())
const made = (name: string, mark?: { instance: string; start: string; pid: number }) => {
  const directory = join(root, name)
  mkdirSync(directory)
  writeFileSync(join(directory, "payload.bin"), "payload " + name)
  if (mark) markScratch(directory, mark)
  return directory
}

describe("the sweep of the app's own scratch directories (SPEC-324, B4)", () => {
  it("removes marked directories of earlier starts of this instance and leaves every decoy as it was", () => {
    const mine = instanceDigest("<data>/a")
    const other = instanceDigest("<data>/b")
    const earlier = made("backup-1", { instance: mine, start: "s0", pid: 1 })
    const earlierToo = made("graph-1", { instance: mine, start: "s-1", pid: 2 })
    const decoys = [
      made("unmarked-lookalike"),
      made("another-instance", { instance: other, start: "s0", pid: 1 }),
      made("same-start", { instance: mine, start: "s1", pid: 1 }),
      made("still-running", { instance: mine, start: "s0", pid: 3 }),
      made(".kwiz-restoring"),
      made("snapshot-0123")
    ]
    writeFileSync(join(root, "user-notes.txt"), "user file")
    symlinkSync(earlier, join(root, "link-to-marked"))
    const before = decoys.map((path) => [path, listing(path), readFileSync(join(path, "payload.bin"), "utf8")])
    const result = sweepScratch([root], mine, "s1", "op", (pid) => pid === 3)
    expect(result.removed).toBe(2)
    expect(result.failed).toBe(0)
    expect(readdirSync(root).includes("backup-1")).toBe(false)
    expect(readdirSync(root).includes("graph-1")).toBe(false)
    for (const [path, files, content] of before as Array<[string, string, string]>) {
      expect(listing(path)).toBe(files)
      expect(readFileSync(join(path, "payload.bin"), "utf8")).toBe(content)
    }
    expect(readFileSync(join(root, "user-notes.txt"), "utf8")).toBe("user file")
    expect(earlierToo).toBeTruthy()
    // The decoys count as kept: 6 directories, the file and the link.
    expect(result.kept).toBe(8)
  })

  it("never follows a mark file that is a link, and an unreadable mark keeps the directory", () => {
    const mine = instanceDigest("<data>/a")
    const tricky = made("tricky")
    writeFileSync(join(root, "elsewhere.json"), JSON.stringify({ kwiz: 1, instance: mine, start: "old", pid: 1 }))
    symlinkSync(join(root, "elsewhere.json"), join(tricky, markName))
    const broken = made("broken")
    writeFileSync(join(broken, markName), "{not json")
    const result = sweepScratch([root], mine, "s1", "op", () => false)
    expect(result.removed).toBe(0)
    expect(readdirSync(root).includes("tricky")).toBe(true)
    expect(readdirSync(root).includes("broken")).toBe(true)
  })
})
