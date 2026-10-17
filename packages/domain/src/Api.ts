// The HTTP API of Knowledge OS. The server implements it and the web app derives
// its typed client from it, so this file must not import server or browser code.
import { HttpApi, HttpApiEndpoint, HttpApiGroup, HttpApiSchema } from "effect/http-api"
import { CreateType, GetSchema, RenameType } from "./Operations.ts"

export class SystemApi extends HttpApiGroup.make("system", { topLevel: true }).add(
  HttpApiEndpoint.get("health", "/health", {
    success: HttpApiSchema.NoContent
  })
) {}

// One endpoint per operation, named and shaped like the operation and its MCP tool.
// Writes are POST with the input as the body; reads without input are GET.
export class SchemaApi extends HttpApiGroup.make("schema").add(
  HttpApiEndpoint.post("create_type", "/create_type", {
    payload: CreateType.input,
    success: CreateType.success,
    error: CreateType.errors
  }),
  HttpApiEndpoint.post("rename_type", "/rename_type", {
    payload: RenameType.input,
    success: RenameType.success,
    error: RenameType.errors
  }),
  HttpApiEndpoint.get("get_schema", "/get_schema", {
    success: GetSchema.success
  })
) {}

export class Api extends HttpApi.make("knowledge-os").add(SystemApi).add(SchemaApi).prefix("/api") {}
