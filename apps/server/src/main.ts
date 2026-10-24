import { NodeHttpServer, NodeRuntime, NodeServices } from "@effect/platform-node"
import { Config, Layer } from "effect"
import { HttpRouter } from "effect/http"
import { createServer } from "node:http"
import * as Database from "./Database.ts"
import { ApiRoutes } from "./Http.ts"
import { Lake } from "./Lake.ts"
import { McpRoutes } from "./Mcp.ts"
import { SyncHistory } from "./SyncHistory.ts"
import { SyncRoutes } from "./SyncServer.ts"

const LakeLive = Lake.layerNoDeps.pipe(
  Layer.provide(Database.layerConfig),
  Layer.provide(NodeServices.layer)
)

const SyncHistoryLive = SyncHistory.layerConfig.pipe(Layer.provide(NodeServices.layer))

const ServerLive = HttpRouter.serve(Layer.mergeAll(ApiRoutes, McpRoutes, SyncRoutes)).pipe(
  Layer.provide([LakeLive, SyncHistoryLive]),
  Layer.provide(NodeHttpServer.layerConfig(createServer, {
    // Only this machine can connect: there is no authentication yet.
    host: Config.succeed("127.0.0.1"),
    // Vite's `/sync` proxy reads the same PORT (apps/web/vite.config.ts).
    port: Config.Port("PORT").pipe(Config.withDefault(8100))
  }))
)

Layer.launch(ServerLive).pipe(NodeRuntime.runMain)
