// The MCP tools, served at /mcp. Each tool is built from an operation definition in
// packages/domain/src/Operations.ts and calls the same Lake method as the HTTP API.
import { CreateType, GetSchema, RenameType } from "@knowledge-os/domain/Operations"
import { Effect, Layer, Schema } from "effect"
import { McpProtocol, McpSchema, McpServer, Tool, Toolkit } from "effect/ai"
import { Caller } from "./Caller.ts"
import { Lake } from "./Lake.ts"
import * as LocalOnly from "./LocalOnly.ts"

// The write tools read the MCP request context, because the change log records the
// client's name. get_schema writes nothing and doesn't need it.
const dependencies = [McpSchema.McpRequestContext]

// MCP hints. Effect's defaults are "destructive" and "open world". Every tool here
// works only on the Lake (closed world). create_type only adds; rename_type
// overwrites a name, so it keeps the destructive hint; get_schema only reads.
const CreateTypeTool = Tool.make(CreateType.name, {
  description: CreateType.description,
  parameters: CreateType.input,
  success: CreateType.success,
  failure: Schema.Union(CreateType.errors),
  dependencies
})
  .annotate(Tool.Destructive, false)
  .annotate(Tool.OpenWorld, false)

const RenameTypeTool = Tool.make(RenameType.name, {
  description: RenameType.description,
  parameters: RenameType.input,
  success: RenameType.success,
  failure: Schema.Union(RenameType.errors),
  dependencies
})
  .annotate(Tool.Idempotent, true)
  .annotate(Tool.OpenWorld, false)

const GetSchemaTool = Tool.make(GetSchema.name, {
  description: GetSchema.description,
  success: GetSchema.success
})
  .annotate(Tool.Readonly, true)
  .annotate(Tool.Destructive, false)
  .annotate(Tool.Idempotent, true)
  .annotate(Tool.OpenWorld, false)

export const LakeTools = Toolkit.make(CreateTypeTool, RenameTypeTool, GetSchemaTool)

// Runs an operation as the MCP client that sent the request.
const asMcpClient = <A, E, R>(effect: Effect.Effect<A, E, R>) =>
  Effect.gen(function*() {
    const request = yield* McpSchema.McpRequestContext
    return yield* effect.pipe(
      Effect.provideService(Caller, { channel: "mcp", client: request.clientInfo?.name ?? null })
    )
  })

export const LakeToolHandlers = LakeTools.toLayer(Effect.gen(function*() {
  const lake = yield* Lake
  return LakeTools.of({
    create_type: (input) => asMcpClient(lake.createType(input)),
    rename_type: (input) => asMcpClient(lake.renameType(input)),
    get_schema: () => lake.getSchema
  })
}))

// The MCP endpoint without the Lake, so tests and main.ts can provide it. Only requests
// from this machine reach it (see LocalOnly.ts). On top of that, `allowedOrigins: []`
// rejects every request that carries an Origin header, so no web page can call the
// tools, not even one on this machine; CLI clients such as Claude Code send none.
export const McpRoutes = Layer.mergeAll(
  McpServer.toolkit(LakeTools),
  McpServer.layerHttp({
    name: "knowledge-os",
    version: "0.0.0",
    path: "/mcp",
    protocols: [McpProtocol.v2025_11_25, McpProtocol.v2025_06_18, McpProtocol.v2025_03_26],
    allowedOrigins: []
  })
).pipe(Layer.provide([LakeToolHandlers, LocalOnly.layer]))
