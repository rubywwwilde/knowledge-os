// The HTTP API of Knowledge OS. The server implements it and the web app derives
// its typed client from it, so this file must not import server or browser code.
import { HttpApi, HttpApiEndpoint, HttpApiGroup, HttpApiSchema } from "effect/http-api"

export class SystemApi extends HttpApiGroup.make("system", { topLevel: true }).add(
  HttpApiEndpoint.get("health", "/health", {
    success: HttpApiSchema.NoContent
  })
) {}

export class Api extends HttpApi.make("knowledge-os").add(SystemApi).prefix("/api") {}
