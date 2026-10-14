import { NodeHttpServer, NodeRuntime } from "@effect/platform-node"
import { Config, Layer } from "effect"
import { HttpRouter } from "effect/http"
import { createServer } from "node:http"
import { ApiRoutes } from "./Http.ts"

const ServerLive = HttpRouter.serve(ApiRoutes).pipe(
  Layer.provide(NodeHttpServer.layerConfig(createServer, {
    // Default port; must match the `/api` proxy target in apps/web/vite.config.ts.
    port: Config.Port("PORT").pipe(Config.withDefault(8100))
  }))
)

Layer.launch(ServerLive).pipe(NodeRuntime.runMain)
