import { mkdtempSync, rmSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { afterEach, describe, expect, it } from "vitest"
import { pausedIn } from "./UpdatePause.ts"

describe("the update pause marker", () => {
  const dir = mkdtempSync(join(tmpdir(), "pause-"))
  afterEach(() => {
    rmSync(join(dir, "intake-paused"), { force: true })
  })
  it("is off without a state directory and without the marker", () => {
    expect(pausedIn(undefined)).toBe(false)
    expect(pausedIn(dir)).toBe(false)
  })
  it("is on while the marker stands and off when it is removed", () => {
    writeFileSync(join(dir, "intake-paused"), "")
    expect(pausedIn(dir)).toBe(true)
    rmSync(join(dir, "intake-paused"))
    expect(pausedIn(dir)).toBe(false)
  })
})
