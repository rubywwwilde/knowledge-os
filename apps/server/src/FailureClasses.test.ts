import { execFileSync } from "node:child_process"
import { describe, expect, it } from "vitest"
import { classOf, classOfSandboxCheck, groupClass, failureClasses, retrySettingsFrom } from "./FailureClasses.ts"

describe("the failure class table (SPEC-324)", () => {
  it("is the same table as the pipeline module's, class by class", () => {
    const path = new URL("../../mdfy-pipeline/src/memory_os/failure_classes.py", import.meta.url).pathname
    const script = "import importlib.util,json,sys\nspec=importlib.util.spec_from_file_location('fc',sys.argv[1])\nm=importlib.util.module_from_spec(spec)\nspec.loader.exec_module(m)\nprint(json.dumps({k:sorted(v) for k,v in m.TABLE.items()}))"
    const python = JSON.parse(execFileSync("python3", ["-I", "-c", script, path], { encoding: "utf8" })) as Record<string, Array<string>>
    for (const [name, codes] of Object.entries(failureClasses)) expect([...codes].sort(), name).toEqual(python[name])
  })

  it("puts every code in one class, and an unknown code is permanent", () => {
    const seen = new Map<string, string>()
    for (const [name, codes] of Object.entries(failureClasses)) {
      for (const code of codes) {
        expect(seen.get(code), code).toBeUndefined()
        seen.set(code, name)
      }
    }
    expect(classOf("something_new")).toBe("permanent")
    expect(classOf("model_timeout")).toBe("reversible")
    expect(classOf("host_shutdown")).toBe("not_a_failure")
    expect(classOf("model_not_configured")).toBe("owner")
    expect(classOf("model_not_configured", "docker_timeout")).toBe("dependency")
    expect(groupClass("retry")).toBe("in_progress")
    expect(groupClass("queued")).toBe("in_progress")
    expect(groupClass("working")).toBe("in_progress")
    expect(classOfSandboxCheck("docker_unavailable")).toBe("dependency")
    expect(classOfSandboxCheck("image_missing")).toBe("owner")
  })

  it("takes its limits from settings and keeps the defaults of the specification", () => {
    expect(retrySettingsFrom({})).toMatchObject({
      retryDelaysMs: [60_000, 300_000], dependencyRecheckMs: 60_000, supervisorFailedStarts: 5, supervisorWindowMs: 1_800_000,
      graphConsecutiveFailures: 3, diagnosticsMaxRecords: 200, diagnosticsMaxBytes: 1_048_576, shutdownGraceMs: 10_000
    })
    expect(retrySettingsFrom({ KWIZ_RETRY_FIRST_MS: "5", KWIZ_SUPERVISOR_FAILED_STARTS: "x" })).toMatchObject({
      retryDelaysMs: [5, 300_000], supervisorFailedStarts: 5
    })
  })
})
