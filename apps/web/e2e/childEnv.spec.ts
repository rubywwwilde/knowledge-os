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
