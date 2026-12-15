// What another workspace's children get from the server's environment (SPEC-102, AC-10): only the shared names and the
// workspace's own settings. The default's children get the server's environment as before.
import { describe, expect, it } from "vitest"
import { stepEnvironment } from "./PipelineEnvironment.ts"
import { sharedNames, workspaceEnvironment } from "./WorkspaceEnvironment.ts"

// A server started with a Harness profile, a pilot cap, the switch that restricts models, a page model, a test fault, and
// some of the shared runtime paths.
const server: NodeJS.ProcessEnv = {
  PATH: "/usr/bin:/bin",
  HOME: "/home/someone",
  MEMORY_OS_DSH_PROFILE: "server-profile",
  MEMORY_OS_DSH_PILOT_CAP_USD: "3",
  MEMORY_OS_RESTRICT_MODEL_ACCESS: "1",
  MEMORY_OS_PAGE_MODEL: "some/page-model",
  MEMORY_OS_FAULT: "converter_crash",
  MEMORY_OS_DOCLING_PYTHON: "/opt/docling/bin/python",
  MEMORY_OS_GRANITE_PYTHON: "/opt/granite/bin/python",
  MEMORY_OS_GRANITE_WEIGHTS: "/opt/granite/weights",
  MEMORY_OS_WHISPER_MODEL: "small"
}
const withheld = ["MEMORY_OS_DSH_PROFILE", "MEMORY_OS_DSH_PILOT_CAP_USD", "MEMORY_OS_RESTRICT_MODEL_ACCESS", "MEMORY_OS_PAGE_MODEL", "MEMORY_OS_FAULT"]

describe("a workspace's environment", () => {
  it("drops the server's model settings and keeps the shared names that are set", () => {
    const env = workspaceEnvironment(server, {})
    for (const name of withheld) expect(env, name).not.toHaveProperty(name)
    expect(env.MEMORY_OS_DOCLING_PYTHON).toBe("/opt/docling/bin/python")
    expect(env.MEMORY_OS_WHISPER_MODEL).toBe("small")
    expect(env.MEMORY_OS_GRANITE_PYTHON).toBe("/opt/granite/bin/python")
    expect(env.MEMORY_OS_GRANITE_WEIGHTS).toBe("/opt/granite/weights")
    expect(env.PATH).toBe("/usr/bin:/bin")
    expect(Object.keys(env).filter((name) => name.startsWith("MEMORY_OS_")).every((name) => sharedNames.includes(name))).toBe(true)
    // The server's environment itself is untouched.
    expect(server.MEMORY_OS_DSH_PROFILE).toBe("server-profile")
  })

  it("takes exactly the workspace's own profile and cap", () => {
    const env = workspaceEnvironment(server, { MEMORY_OS_DSH_PROFILE: "own-profile", MEMORY_OS_DSH_PILOT_CAP_USD: "0.25" })
    expect(env.MEMORY_OS_DSH_PROFILE).toBe("own-profile")
    expect(env.MEMORY_OS_DSH_PILOT_CAP_USD).toBe("0.25")
    expect(env).not.toHaveProperty("MEMORY_OS_RESTRICT_MODEL_ACCESS")
  })

  it("gives the serve step of another workspace none of the withheld names, and the default's the same names as before", () => {
    const other = stepEnvironment("serve", workspaceEnvironment(server, {}), { configPath: "/data/workspaces/b/models.toml" }).names
    for (const name of withheld) expect(other, name).not.toContain(name)
    expect(other).toContain("MEMORY_OS_DOCLING_PYTHON")
    expect(other).toContain("MEMORY_OS_GRANITE_PYTHON")
    expect(other).toContain("MEMORY_OS_GRANITE_WEIGHTS")
    expect(other).toContain("MEMORY_OS_WHISPER_MODEL")
    // The default workspace's `env` is the server's environment itself, so its names are what they were.
    const before = stepEnvironment("serve", server, { configPath: "/data/models.toml" }).names
    expect(before).toContain("MEMORY_OS_DSH_PROFILE")
    expect(before).toContain("MEMORY_OS_RESTRICT_MODEL_ACCESS")
    const owned = stepEnvironment("serve", workspaceEnvironment(server, { MEMORY_OS_DSH_PROFILE: "own", MEMORY_OS_DSH_PILOT_CAP_USD: "1" }), {}).env
    expect(owned.MEMORY_OS_DSH_PROFILE).toBe("own")
    expect(owned.MEMORY_OS_DSH_PILOT_CAP_USD).toBe("1")
  })
})
