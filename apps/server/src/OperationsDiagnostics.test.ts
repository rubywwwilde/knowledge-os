/* @effect-diagnostics processEnv:off */
import { existsSync, mkdirSync, mkdtempSync, readFileSync, symlinkSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { dirname, join } from "node:path"
import { afterEach, describe, expect, it } from "vitest"
import { diagnosticsPath, exportDiagnostics, readDiagnostics, recordDiagnostic } from "./OperationsDiagnostics.ts"

const launcherLine = (at: string, extra: object = {}) =>
  JSON.stringify({ at, release: "/Users/x/y", stage: "launcher", code: "exit_3", class: "permanent", errorClass: "launcher_exit", counts: { failed_starts: 5 }, attempts: 0, dependencies: {}, ...extra })

describe("diagnostics", () => {
  afterEach(() => { delete process.env.KWIZ_UPDATER_STATE; delete process.env.KWIZ_CONVERSION })

  it("merges the launcher's records on read, validated, each once, and never copies them into the server's file", () => {
    const state = mkdtempSync(join(tmpdir(), "kwiz-state-"))
    const data = mkdtempSync(join(tmpdir(), "kwiz-data-"))
    writeFileSync(join(state, "launcher-diagnostics.jsonl"), launcherLine("2026-01-01T00:00:00.000Z") + "\nnot json\n")
    process.env.KWIZ_UPDATER_STATE = state
    const bounds = { maxRecords: 2, maxBytes: 1_000_000 }
    for (let i = 0; i < 4; i++) recordDiagnostic(data, { stage: "pipeline", code: "child_exited" }, bounds)
    const own = readFileSync(diagnosticsPath(data), "utf8").trim().split("\n")
    expect(own).toHaveLength(2)                                    // trimmed to its own bound
    expect(own.every((line) => !line.includes("launcher"))).toBe(true)
    const records = readDiagnostics(data)
    expect(records.filter((record) => record.stage === "launcher")).toHaveLength(1)   // once, however often it is read
    expect(records[0]!.release).toBeNull()                         // a path in the release field is redacted
    expect(JSON.parse(exportDiagnostics(data, {}, { maxRecords: 10, maxBytes: 100_000 })).records).toHaveLength(3)
  })

  it("keeps the server's file out of a protected workspace folder: the state folder, else a per-install folder under the user's support folder", () => {
    const data = mkdtempSync(join(tmpdir(), "kwiz-data-"))
    const state = mkdtempSync(join(tmpdir(), "kwiz-state-"))
    const home = mkdtempSync(join(tmpdir(), "kwiz-home-"))
    const savedHome = process.env.HOME
    process.env.HOME = home
    process.env.KWIZ_CONVERSION = "text"
    try {
      const bounds = { maxRecords: 5, maxBytes: 10_000 }
      process.env.KWIZ_UPDATER_STATE = state
      recordDiagnostic(data, { stage: "pipeline", code: "child_exited" }, bounds)
      expect(existsSync(diagnosticsPath(data))).toBe(true)
      delete process.env.KWIZ_UPDATER_STATE
      recordDiagnostic(data, { stage: "pipeline", code: "child_exited" }, bounds)
      expect(diagnosticsPath(data).startsWith(join(home, "Library", "Application Support"))).toBe(true)
      expect(readDiagnostics(data)).toHaveLength(1)                // written, and read back from the same home
      expect(existsSync(join(data, "operations"))).toBe(false)     // never inside the protected root
      delete process.env.KWIZ_CONVERSION
      expect(diagnosticsPath(data)).toBe(join(data, "operations", "diagnostics.jsonl"))
    } finally {
      if (savedHome === undefined) delete process.env.HOME; else process.env.HOME = savedHome
    }
  })

  it("sorts a record that has no time without throwing", () => {
    const state = mkdtempSync(join(tmpdir(), "kwiz-state-"))
    mkdirSync(dirname(diagnosticsPath(state)), { recursive: true })
    writeFileSync(diagnosticsPath(state), JSON.stringify({ stage: "pipeline", code: "child_exited" }) + "\n" + launcherLine("2026-01-01T00:00:00.000Z") + "\n")
    process.env.KWIZ_UPDATER_STATE = state
    expect(() => readDiagnostics(state)).not.toThrow()
  })

  it("keeps each workspace's records apart in one state folder, and gives both the launcher's", () => {
    const state = mkdtempSync(join(tmpdir(), "kwiz-state-"))
    const one = mkdtempSync(join(tmpdir(), "kwiz-data-"))
    const two = mkdtempSync(join(tmpdir(), "kwiz-data-"))
    writeFileSync(join(state, "launcher-diagnostics.jsonl"), launcherLine("2026-01-01T00:00:00.000Z") + "\n")
    process.env.KWIZ_UPDATER_STATE = state
    const bounds = { maxRecords: 10, maxBytes: 100_000 }
    recordDiagnostic(one, { stage: "pipeline", code: "only_in_one" }, bounds)
    recordDiagnostic(two, { stage: "search", code: "only_in_two" }, bounds)
    const codes = (dir: string) => (JSON.parse(exportDiagnostics(dir, {}, bounds)).records as Array<{ code: string }>).map((record) => record.code).sort()
    expect(codes(one)).toEqual(["exit_3", "only_in_one"])
    expect(codes(two)).toEqual(["exit_3", "only_in_two"])
  })

  it("names one file for a data folder and a symlink to it", () => {
    const real = mkdtempSync(join(tmpdir(), "kwiz-data-"))
    const link = real + "-link"
    symlinkSync(real, link)
    process.env.KWIZ_UPDATER_STATE = mkdtempSync(join(tmpdir(), "kwiz-state-"))
    expect(diagnosticsPath(link)).toBe(diagnosticsPath(real))
    expect(diagnosticsPath(join(real, "not-yet"))).not.toBe(diagnosticsPath(real))   // a missing folder still gets a path
  })
})
