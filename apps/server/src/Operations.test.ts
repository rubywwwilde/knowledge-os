import { assert, describe, it } from "@effect/vitest"
import { SchemaApi } from "@knowledge-os/domain/Api"
import { operations } from "@knowledge-os/domain/Operations"
import { Context } from "effect"
import { Tool } from "effect/ai"
import { LakeTools } from "./Mcp.ts"

describe("operations", () => {
  // The HTTP API and the MCP tools are separate lists built from the same
  // definitions. This keeps either from gaining or losing an operation alone.
  it("are offered exactly once each over HTTP and over MCP", () => {
    const names = operations.map((operation) => operation.name).sort()
    assert.deepStrictEqual(Object.keys(SchemaApi.endpoints).sort(), names)
    assert.deepStrictEqual(Object.keys(LakeTools.tools).sort(), names)
  })

  it("describes strict inputs, local-only effects and truthful retry hints", () => {
    for (const tool of Object.values(LakeTools.tools)) {
      assert.strictEqual(Context.get(tool.annotations, Tool.Strict), true, tool.name)
      assert.strictEqual(Context.get(tool.annotations, Tool.OpenWorld), false, tool.name)
    }
    assert.strictEqual(Context.get(LakeTools.tools.get_schema.annotations, Tool.Readonly), true)
    assert.strictEqual(Context.get(LakeTools.tools.create_property.annotations, Tool.Idempotent), false)
    assert.strictEqual(Context.get(LakeTools.tools.add_option.annotations, Tool.Idempotent), false)
    for (const name of [
      "rename_property", "set_property_cardinality", "set_reference_target_type",
      "rename_option", "attach_property", "detach_property", "reorder_type_properties"
    ] as const) {
      assert.strictEqual(Context.get(LakeTools.tools[name].annotations, Tool.Idempotent), true, name)
    }
  })
})
