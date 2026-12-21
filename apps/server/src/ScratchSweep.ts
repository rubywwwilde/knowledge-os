// Own temporary resources (SPEC-324, B4). A scratch directory the app makes carries an ownership mark: the instance digest,
// the start that made it and its process. At start the server removes only marked directories of the same instance made by
// an earlier start whose process is gone. It never touches an unmarked directory, a `.kwiz-restoring` guard, a snapshot, a
// receipt, evidence or user data: the mark is the only test, and a directory is judged by its own mark file alone.
import { createHash } from "node:crypto"
import { lstatSync, readdirSync, readFileSync, rmSync, writeFileSync } from "node:fs"
import { join } from "node:path"
import { recordCleanup } from "./OperationsState.ts"
import { pipelineTrace } from "./PipelineProcess.ts"

export const markName = ".kwiz-scratch"

export const instanceDigest = (dataDir: string) => createHash("sha256").update(dataDir).digest("hex").slice(0, 32)

export interface Mark {
  readonly instance: string
  readonly start: string
  readonly pid: number
}

export function markScratch(directory: string, mark: Mark) {
  writeFileSync(join(directory, markName), JSON.stringify({ kwiz: 1, ...mark }), { mode: 0o600 })
}

const alive = (pid: number) => {
  try {
    process.kill(pid, 0)
    return true
  } catch (error) {
    return (error as NodeJS.ErrnoException).code === "EPERM"
  }
}

const readMark = (directory: string): Mark | null => {
  try {
    const file = join(directory, markName)
    if (!lstatSync(file).isFile()) return null
    const parsed = JSON.parse(readFileSync(file, "utf8")) as Partial<Mark> & { kwiz?: number }
    return parsed.kwiz === 1 && typeof parsed.instance === "string" && typeof parsed.start === "string" && Number.isInteger(parsed.pid)
      ? { instance: parsed.instance, start: parsed.start, pid: parsed.pid as number } : null
  } catch {
    return null
  }
}

export interface SweepResult {
  readonly removed: number
  readonly kept: number
  readonly failed: number
}

/** Removes the marked directories of earlier starts of this instance under each root; counts what it removed, kept and failed. */
export function sweepScratch(roots: ReadonlyArray<string>, instance: string, start: string, operationId: string,
  isAlive: (pid: number) => boolean = alive, workspace?: string): SweepResult {
  let removed = 0
  let kept = 0
  let failed = 0
  for (const root of roots) {
    let names: Array<string> = []
    try {
      names = readdirSync(root)
    } catch {
      continue
    }
    for (const name of names) {
      const path = join(root, name)
      let directory = false
      try {
        const stat = lstatSync(path)
        directory = stat.isDirectory() && !stat.isSymbolicLink()
      } catch {
        continue
      }
      if (!directory) { kept += 1; continue }
      const mark = readMark(path)
      if (mark === null || mark.instance !== instance || mark.start === start || isAlive(mark.pid)) { kept += 1; continue }
      try {
        rmSync(path, { recursive: true, force: true })
        removed += 1
      } catch {
        failed += 1
      }
    }
  }
  recordCleanup({ at: new Date().toISOString(), removed, kept, failed })
  pipelineTrace("ScratchSweep", "CLEANUP_FINISHED", { operation_id: operationId, removed, kept, failed, ...(workspace ? { workspace } : {}) }, failed > 0 ? 10 : 9)
  return { removed, kept, failed }
}
