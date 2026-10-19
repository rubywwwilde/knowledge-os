// The HTTP API of Knowledge OS. The server implements it and the web app derives
// its typed client from it, so this file must not import server or browser code.
import { HttpApi, HttpApiEndpoint, HttpApiGroup, HttpApiSchema } from "effect/http-api"
import * as Operations from "./Operations.ts"

export class SystemApi extends HttpApiGroup.make("system", { topLevel: true }).add(
  HttpApiEndpoint.get("health", "/health", {
    success: HttpApiSchema.NoContent
  })
) {}

// One endpoint per operation, named and shaped like the operation and its MCP tool.
// Writes are POST with the input as the body; reads without input are GET.
export class SchemaApi extends HttpApiGroup.make("schema").add(
  HttpApiEndpoint.post("create_type", "/create_type", {
    payload: Operations.CreateType.input,
    success: Operations.CreateType.success,
    error: Operations.CreateType.errors
  }),
  HttpApiEndpoint.post("rename_type", "/rename_type", {
    payload: Operations.RenameType.input,
    success: Operations.RenameType.success,
    error: Operations.RenameType.errors
  }),
  HttpApiEndpoint.post("create_property", "/create_property", {
    payload: Operations.CreateProperty.input,
    success: Operations.CreateProperty.success,
    error: Operations.CreateProperty.errors
  }),
  HttpApiEndpoint.post("rename_property", "/rename_property", {
    payload: Operations.RenameProperty.input,
    success: Operations.RenameProperty.success,
    error: Operations.RenameProperty.errors
  }),
  HttpApiEndpoint.post("set_property_cardinality", "/set_property_cardinality", {
    payload: Operations.SetPropertyCardinality.input,
    success: Operations.SetPropertyCardinality.success,
    error: Operations.SetPropertyCardinality.errors
  }),
  HttpApiEndpoint.post("set_reference_target_type", "/set_reference_target_type", {
    payload: Operations.SetReferenceTargetType.input,
    success: Operations.SetReferenceTargetType.success,
    error: Operations.SetReferenceTargetType.errors
  }),
  HttpApiEndpoint.post("add_option", "/add_option", {
    payload: Operations.AddOption.input,
    success: Operations.AddOption.success,
    error: Operations.AddOption.errors
  }),
  HttpApiEndpoint.post("rename_option", "/rename_option", {
    payload: Operations.RenameOption.input,
    success: Operations.RenameOption.success,
    error: Operations.RenameOption.errors
  }),
  HttpApiEndpoint.post("attach_property", "/attach_property", {
    payload: Operations.AttachProperty.input,
    success: Operations.AttachProperty.success,
    error: Operations.AttachProperty.errors
  }),
  HttpApiEndpoint.post("detach_property", "/detach_property", {
    payload: Operations.DetachProperty.input,
    success: Operations.DetachProperty.success,
    error: Operations.DetachProperty.errors
  }),
  HttpApiEndpoint.post("reorder_type_properties", "/reorder_type_properties", {
    payload: Operations.ReorderTypeProperties.input,
    success: Operations.ReorderTypeProperties.success,
    error: Operations.ReorderTypeProperties.errors
  }),
  HttpApiEndpoint.get("get_schema", "/get_schema", {
    success: Operations.GetSchema.success
  })
).annotate(HttpApi.PayloadParseOptions, { onExcessProperty: "error" }) {}

export class Api extends HttpApi.make("knowledge-os").add(SystemApi).add(SchemaApi).prefix("/api") {}
