import { expect, test } from "@playwright/test"
import { childEnv, pipelineEnv } from "./childEnv.ts"

test("the servers a test starts get no key and no pipeline setting of the developer's", () => {
  const env = childEnv({ PORT: "1" }, {
    PATH: "/bin", NODE_OPTIONS: "--loader x", OPENAI_API_KEY: "sentinel", MEMORY_OS_TEXT_MODEL: "probe",
    MEMORY_OS_TEXT_ENDPOINT: "http://127.0.0.1:9/v1", MEMORY_OS_FAULT: "raise:x:convert"
  })
  expect(env).toEqual({ PATH: "/bin", PORT: "1" })
})

test("a test names what it wants the server to have", () => {
  expect(childEnv({ MEMORY_OS_TEXT_MODEL: "named" }, { MEMORY_OS_TEXT_MODEL: "own" })["MEMORY_OS_TEXT_MODEL"]).toBe("named")
})

test("the real environment is cleaned too", () => {
  const env = childEnv({})
  expect(Object.keys(env).filter((name) => name === "OPENAI_API_KEY" || name.startsWith("MEMORY_OS_"))).toEqual([])
})

test("a test server starts no pipeline unless the test asks, whatever the developer's own setting", () => {
  expect(childEnv({ ...pipelineEnv(false) }, { PIPELINE_DISABLED: "false" })["PIPELINE_DISABLED"]).toBe("true")
  expect(childEnv({ ...pipelineEnv(true) }, { PIPELINE_DISABLED: "true" })["PIPELINE_DISABLED"]).toBe("false")
})

test("a test server never starts the search module, with or without the pipeline, and gets no weights path", () => {
  expect(childEnv({ ...pipelineEnv(false) }, { SEARCH_DISABLED: "false" })["SEARCH_DISABLED"]).toBe("true")
  expect(childEnv({ ...pipelineEnv(true) }, { SEARCH_DISABLED: "false" })["SEARCH_DISABLED"]).toBe("true")
  expect(childEnv({}, { SEARCH_EMBEDDING_MODEL: "/weights" })).toEqual({})
})

test("a test server gets none of the search module's weights or the retired job and key variables", () => {
  const env = childEnv({ PORT: "1" }, {
    PATH: "/bin", SEARCH_EMBED_JOB: "{}", SEARCH_RERANK_JOB: "{}", SEARCH_KEY_FILE: "<key file>", SEARCH_KEY_NAME: "<KEY_NAME>",
    SEARCH_EMBEDDING_MODEL: "/weights", SEARCH_RERANKER_MODEL: "/old"
  })
  expect(env).toEqual({ PATH: "/bin", PORT: "1" })
})
