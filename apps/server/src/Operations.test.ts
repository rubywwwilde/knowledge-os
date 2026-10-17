import { assert, describe, it } from "@effect/vitest"
import { SchemaApi } from "@knowledge-os/domain/Api"
import { operations } from "@knowledge-os/domain/Operations"
import { LakeTools } from "./Mcp.ts"

describe("operations", () => {
  // The HTTP API and the MCP tools are separate lists built from the same
  // definitions. This keeps either from gaining or losing an operation alone.
  it("are offered exactly once each over HTTP and over MCP", () => {
    const names = operations.map((operation) => operation.name).sort()
    assert.deepStrictEqual(Object.keys(SchemaApi.endpoints).sort(), names)
    assert.deepStrictEqual(Object.keys(LakeTools.tools).sort(), names)
  })
})
