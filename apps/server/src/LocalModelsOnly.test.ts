import { describe, expect, it } from "vitest"
import { graphEnvironment, stepEnvironment } from "./PipelineEnvironment.ts"
import { searchChild, searchEnvironment } from "./Search.ts"
import { settingNames, workspaceEnvironment } from "./WorkspaceEnvironment.ts"

// SPEC-327 B1: the one setting that forbids every cloud recipient lives in the server's environment and must reach every child
// that loads the models file, whatever its value: a wrong value is refused by the loader, so it must arrive to be refused.
const name = "KOS_LOCAL_MODELS_ONLY"
const host: NodeJS.ProcessEnv = { PATH: "/usr/bin", HOME: "/home/example", USER: "example", [name]: "1" }
const graph = { pythonPath: "/graph/src", configPath: "/data/models.toml" }

describe("KOS_LOCAL_MODELS_ONLY reaches every child that reads the models file", () => {
  it("is passed to the check and the service, and not to the install steps", () => {
    for (const step of ["config_check", "serve"] as const) {
      expect(stepEnvironment(step, host, { configPath: "/c.toml" }).env[name], step).toBe("1")
    }
    for (const step of ["sync", "migrate"] as const) expect(stepEnvironment(step, host).env[name], step).toBeUndefined()
  })

  it("is passed as typed, an empty or wrong value included, so that the loader can refuse it", () => {
    for (const value of ["0", "true", "", "yes"]) {
      const source = { ...host, [name]: value }
      expect(stepEnvironment("serve", source, { configPath: "/c.toml" }).env[name]).toBe(value)
      expect(stepEnvironment("config_check", source, { configPath: "/c.toml" }).env[name]).toBe(value)
      expect(graphEnvironment(source, graph).env[name]).toBe(value)
      expect(searchEnvironment(source)[name]).toBe(value)
    }
  })

  it("is passed to the graph run on both routes and to the search child's service", () => {
    expect(graphEnvironment(host, graph).env[name]).toBe("1")
    expect(graphEnvironment(host, { ...graph, harness: true }).env[name]).toBe("1")
    expect(searchEnvironment(host)[name]).toBe("1")
    expect(searchChild.environment("serve", host, { configPath: "/c.toml", doorToken: "t" }).env[name]).toBe("1")
    expect(searchChild.environment("migrate", host, {}).env[name]).toBeUndefined()
  })

  it("is absent when the server's environment does not have it", () => {
    const { [name]: _, ...without } = host
    expect(stepEnvironment("serve", without, { configPath: "/c.toml" }).env[name]).toBeUndefined()
    expect(graphEnvironment(without, graph).env[name]).toBeUndefined()
    expect(searchEnvironment(without)[name]).toBeUndefined()
  })

  it("reaches the children of another workspace, which cannot name or change it in its own settings", () => {
    const other = workspaceEnvironment({ ...host, MEMORY_OS_DSH_PROFILE: "x" }, { MEMORY_OS_GRAPH_INTERVAL_MINUTES: "5" })
    expect(other[name]).toBe("1")
    expect(stepEnvironment("serve", other, { configPath: "/c.toml" }).env[name]).toBe("1")
    expect(settingNames).not.toContain(name)
  })

  it("is set to 1 by the server itself for an installed profile, whatever the environment says, unless it says something", () => {
    const profile: NodeJS.ProcessEnv = { PATH: "/usr/bin", HOME: "/home/example", KWIZ_PROFILE: "/srv/p.json" }
    expect(stepEnvironment("serve", profile, { configPath: "/c.toml" }).env[name]).toBe("1")
    expect(graphEnvironment(profile, graph).env[name]).toBe("1")
    expect(searchEnvironment(profile)[name]).toBe("1")
    // a value typed beside the profile is still passed as typed, so that the loader refuses a wrong one
    expect(stepEnvironment("serve", { ...profile, [name]: "0" }, { configPath: "/c.toml" }).env[name]).toBe("0")
    // no profile and no setting: nothing is passed
    expect(stepEnvironment("serve", { PATH: "/usr/bin" }, { configPath: "/c.toml" }).env[name]).toBeUndefined()
    expect(searchEnvironment({ PATH: "/usr/bin", KWIZ_PROFILE: "" })[name]).toBeUndefined()
  })
})
