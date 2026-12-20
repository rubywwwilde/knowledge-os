import { describe, expect, it } from "vitest"
import { checkOutputLimit, decodeModelConfigCheck } from "./ModelConfigCheck.ts"

const answer = (over: Record<string, unknown> = {}) => JSON.stringify({
  version: 1, valid: true, origin: "file", config_sha256: "0".repeat(64), layer: "synthetic",
  jobs: [{ job: "enrich_text", state: "configured" }], leaves: [], consents: [], nothing_leaves: false, env_overrides: [],
  errors: [], models_configured: true, models: ["gpt-test-1", "gpt-test-1"], env_names: ["KEY_ONE", "KEY_ONE", "KEY_TWO"], ...over
})

describe("decodeModelConfigCheck", () => {
  it("reads the models, the names and whether a model job is configured, and ignores the rest", () => {
    const check = decodeModelConfigCheck(answer())!
    expect(check.modelsConfigured).toBe(true)
    expect([...check.models]).toEqual(["gpt-test-1"])
    expect(check.envNames).toEqual(["KEY_ONE", "KEY_TWO"])
  })

  it("accepts an explicit locality only on an unambiguous graph job without changing manual admission", () => {
    const direct = { job: "extract_graph", state: "configured", locality: "local" }
    const read = (...jobs: Array<unknown>) => decodeModelConfigCheck(answer({ jobs }))!.extractGraph!
    expect(read(direct).locality).toBe("local")
    for (const locality of [null, undefined, "localhost", "LOCAL", true, ["local"], { value: "local" }]) {
      const job = read({ ...direct, locality })
      expect(job.locality).toBeUndefined()
      expect(job.state).toBe("configured")
    }
    expect(read(direct, { ...direct, locality: "cloud" }).locality).toBeUndefined()
  })

  it("reads an empty configuration", () => {
    const check = decodeModelConfigCheck(answer({ models_configured: false, models: [], env_names: [] }))!
    expect(check.modelsConfigured).toBe(false)
    expect(check.models.size).toBe(0)
    expect(check.envNames).toEqual([])
  })

  it("refuses an answer that is not valid, of another version, or with a field outside its form", () => {
    for (const over of [
      { valid: false }, { version: 2 }, { models_configured: "true" }, { models: "gpt" }, { models: [1] }, { models: ["a b"] },
      { models: ["-start"] }, { models: Array.from({ length: 33 }, (_, index) => `m${index}`) },
      { env_names: ["has-dash"] }, { env_names: ["1X"] }, { env_names: [null] }, { env_names: ["A".repeat(65)] }
    ]) {
      expect(decodeModelConfigCheck(answer(over)), JSON.stringify(over)).toBeUndefined()
    }
    for (const missing of ["version", "valid", "models_configured", "models", "env_names"]) {
      const body = JSON.parse(answer()) as Record<string, unknown>
      delete body[missing]
      expect(decodeModelConfigCheck(JSON.stringify(body)), missing).toBeUndefined()
    }
  })

  it("refuses a list that names a variable the host owns, whatever the check says", () => {
    for (const name of ["PATH", "HOME", "USER", "LANG", "LC_ALL", "MEMORY_OS_DOOR_TOKEN", "MEMORY_OS_TEXT_MODEL", "KOS_MODELS_CONFIG", "UV_CACHE_DIR", "HF_TOKEN", "PYTHONPATH", "SEARCH_EMBEDDING_MODEL", "SEARCH_RERANKER_MODEL", "SEARCH_KEY_FILE", "SEARCH_ANYTHING"]) {
      expect(decodeModelConfigCheck(answer({ env_names: ["KEY_ONE", name] })), name).toBeUndefined()
    }
    expect(decodeModelConfigCheck(answer({ env_names: ["OPENAI_API_KEY", "PATHOGEN_KEY"] }))).toBeDefined()
  })

  it("refuses malformed, empty and non-object output", () => {
    for (const text of ["", "{", "not json", "null", "[]", "12", answer() + "\nextra", "\"text\""]) {
      expect(decodeModelConfigCheck(text), text).toBeUndefined()
    }
  })

  it("refuses output over the limit, even when it would decode", () => {
    expect(decodeModelConfigCheck(answer({ padding: "x".repeat(checkOutputLimit) }))).toBeUndefined()
  })

  it("takes the extract_graph row of the jobs, each field a code, and ignores any other field of it", () => {
    const row = { job: "extract_graph", state: "configured", reason: null, key_source: "file", key: "found", egress: "listed", provider: "p", model: "m" }
    const check = decodeModelConfigCheck(answer({ jobs: [{ job: "enrich_text", state: "configured" }, row] }))!
    expect(check.extractGraph).toEqual({
      state: "configured", reason: undefined, keySource: "file", key: "found", egress: "listed", layer: "synthetic", harness: undefined
    })
    const off = decodeModelConfigCheck(answer({ jobs: [{ job: "extract_graph", state: "off", reason: "off" }] }))!
    expect(off.extractGraph).toMatchObject({ state: "off", reason: "off" })
  })

  it("has no row when the check has none, or the row does not fit, and still decodes everything it decoded before", () => {
    expect(decodeModelConfigCheck(answer())!.extractGraph).toBeUndefined()
    expect(decodeModelConfigCheck(answer({ jobs: [] }))!.extractGraph).toBeUndefined()
    for (const jobs of [
      [{ job: "extract_graph", state: "Not A Code" }], [{ job: "extract_graph", key: 3 }], ["extract_graph"], [null], "not a list", 5, null,
      [{ job: "extract_graph", reason: "a".repeat(41) }]
    ]) {
      const check = decodeModelConfigCheck(answer({ jobs }))
      expect(check, JSON.stringify(jobs)).toBeDefined()
      expect(check!.extractGraph, JSON.stringify(jobs)).toBeUndefined()
    }
    const without = JSON.parse(answer()) as Record<string, unknown>
    delete without["jobs"]
    expect(decodeModelConfigCheck(JSON.stringify(without))).toBeDefined()
  })

  describe("the Harness row and the layer (SPEC-089, Amendment 1)", () => {
    const direct = { job: "extract_graph", state: "configured", key_source: "file", key: "found", egress: "all" }
    const harness = (over: Record<string, unknown> = {}) =>
      ({ job: "extract_graph_harness", state: "configured", reason: null, key_source: "file", key: "found", egress: "all", app_spend_cap: null, ...over })
    const read = (jobs: ReadonlyArray<unknown>, over: Record<string, unknown> = {}) =>
      decodeModelConfigCheck(answer({ jobs, ...over }))!.extractGraph!

    it("carries the layer and the Harness row's codes and cap beside the direct row", () => {
      const row = read([direct, harness({ app_spend_cap: 0.08 })])
      expect(row.layer).toBe("synthetic")
      expect(row.harness).toEqual({
        chosen: true, appSpendCap: 0.08, decoded: true, state: "configured", reason: undefined, keySource: "file", key: "found", egress: "all"
      })
    })

    it("reads a null or absent cap as not chosen, and the cap of a job that is off, whatever its state", () => {
      expect(read([direct, harness()]).harness).toMatchObject({ chosen: false, appSpendCap: undefined, decoded: true })
      const { app_spend_cap: _cap, ...without } = harness()
      expect(read([direct, without]).harness).toMatchObject({ chosen: false })
      expect(read([direct, harness({ state: "off", reason: "off", app_spend_cap: 1 })]).harness)
        .toMatchObject({ chosen: true, appSpendCap: 1, state: "off", reason: "off" })
    })

    it("reads the cap apart from the codes: an undecodable row with a cap is chosen, and a cap that is not a number is chosen without a number", () => {
      expect(read([direct, harness({ app_spend_cap: 0.08, state: "Not A Code" })]).harness)
        .toEqual({ chosen: true, appSpendCap: 0.08, decoded: false })
      for (const cap of ["0.08", true, [0.08], { a: 1 }]) {
        expect(read([direct, harness({ app_spend_cap: cap })]).harness, JSON.stringify(cap)).toMatchObject({ chosen: true, appSpendCap: undefined })
      }
    })

    it("has no Harness row when the check has none, and no layer that is not a code", () => {
      expect(read([direct]).harness).toBeUndefined()
      expect(read([direct], { layer: "Not A Code" }).layer).toBeUndefined()
      expect(read([direct], { layer: 3 }).layer).toBeUndefined()
      expect(read([direct], { layer: undefined }).layer).toBeUndefined()
    })
  })
})

describe("the page's reading of the check (SPEC-092)", () => {
  it("keeps the fields that fit and drops the rest, and moves the rules' positions with the leaves that stay", () => {
    const check = decodeModelConfigCheck(answer({
      routes: { text: "harness", media: "none" },
      jobs: [
        { job: "enrich_text", state: "configured", model: "m-1", provider: "p", locality: "cloud", key_source: "file", key: "found", egress: "all",
          material: ["text"], rules: [0, 1, 2], request: { provider: { order: ["A", "B"] }, reasoning: { enabled: true } }, key_path: "/x" },
        { job: "Bad Job" }, "junk"
      ],
      leaves: [{ to: "p", layers: ["owner"], material: ["text"], models: null, sources: "all", listed: null, recorded: "2026-12-01" },
        { to: "Bad", layers: [], material: [], sources: "all" },
        { to: "p", layers: ["owner"], material: ["text"], models: ["m-1"], sources: "listed", listed: 2, recorded: "invented note" }]
    }))!.page
    expect(check.routes).toEqual({ text: "harness", media: "none" })
    expect(check.jobs).toHaveLength(1)
    expect(check.jobs[0]).toEqual({
      job: "enrich_text", state: "configured", reason: null, provider: "p", model: "m-1", locality: "cloud", protocol: null, order: ["A", "B"],
      key: { source: "file", state: "found" }, egress: "all", listed: null, material: ["text"], rules: [0, 1]
    })
    expect(check.leaves.map((rule) => rule.recorded)).toEqual(["2026-12-01", null])
    expect(JSON.stringify(check)).not.toContain("/x")
  })
})


describe("the agents' Enrich-again setting in the check (SPEC-114, S3 and AC-11)", () => {
  const setting = (jobs: ReadonlyArray<Record<string, unknown>>) => decodeModelConfigCheck(answer({ jobs }))!.page.mcpEnrichAgain

  it("is off, with no limit, when the row has neither key, when it says false, and when the check has no such row", () => {
    expect(setting([{ job: "harness_generate", state: "configured", mcp_enrich_again: false, mcp_spend_per_day: null }])).toEqual({ enabled: false, limitUsd: null })
    expect(setting([{ job: "harness_generate", state: "configured" }])).toEqual({ enabled: false, limitUsd: null })
    expect(setting([{ job: "extract_graph", state: "configured" }])).toEqual({ enabled: false, limitUsd: null })
    expect(setting([])).toEqual({ enabled: false, limitUsd: null })
    expect(decodeModelConfigCheck(answer({ jobs: "not a list" }))!.page.mcpEnrichAgain).toEqual({ enabled: false, limitUsd: null })
  })

  it("is on with the day's limit the row gives, or 2.00 when it gives none", () => {
    expect(setting([{ job: "harness_generate", mcp_enrich_again: true, mcp_spend_per_day: 2 }])).toEqual({ enabled: true, limitUsd: 2 })
    expect(setting([{ job: "harness_generate", mcp_enrich_again: true, mcp_spend_per_day: 1.5 }])).toEqual({ enabled: true, limitUsd: 1.5 })
    expect(setting([{ job: "harness_generate", mcp_enrich_again: true }])).toEqual({ enabled: true, limitUsd: 2 })
  })

  it("is read whatever state the job is in, as app_spend_cap is", () => {
    for (const state of ["off", "not_configured", "configured"]) {
      expect(setting([{ job: "harness_generate", state, reason: state === "configured" ? null : "off", mcp_enrich_again: true, mcp_spend_per_day: 0.5 }]), state)
        .toEqual({ enabled: true, limitUsd: 0.5 })
    }
  })

  it("takes only a boolean true for on, and a limit outside 0.50 to 10 or not a number as the default", () => {
    for (const value of ["true", 1, null, "yes"]) {
      expect(setting([{ job: "harness_generate", mcp_enrich_again: value, mcp_spend_per_day: 1 }]), String(value)).toEqual({ enabled: false, limitUsd: null })
    }
    for (const limit of [0.4, 11, "1", null, true]) {
      expect(setting([{ job: "harness_generate", mcp_enrich_again: true, mcp_spend_per_day: limit }]), String(limit)).toEqual({ enabled: true, limitUsd: 2 })
    }
  })

  it("does not leak into the Models page rows", () => {
    const check = decodeModelConfigCheck(answer({
      jobs: [
        { job: "harness_generate", mcp_enrich_again: true, mcp_spend_per_day: 1 },
        { job: "extract_graph_harness", state: "configured", app_spend_cap: 0.5 }
      ]
    }))!
    expect(check.page.mcpEnrichAgain).toEqual({ enabled: true, limitUsd: 1 })
    // The Models page's rows carry neither key.
    expect(JSON.stringify(check.page.jobs)).not.toContain("mcp_")
  })
})
