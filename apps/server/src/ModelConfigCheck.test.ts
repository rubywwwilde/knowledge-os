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
})
