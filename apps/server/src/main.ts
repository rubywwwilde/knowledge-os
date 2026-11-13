import { NodeCrypto, NodeHttpServer, NodeRuntime, NodeServices } from "@effect/platform-node"
import { Config, Layer } from "effect"
import { HttpRouter } from "effect/http"
import { createServer } from "node:http"
import { BlobStore } from "./BlobStore.ts"
import * as FolderWatch from "./FolderWatch.ts"
import { McpRoutes } from "./Mcp.ts"
import * as ServerLake from "./ServerLake.ts"
import { SyncHistory } from "./SyncHistory.ts"
import { SyncRoutes } from "./SyncServer.ts"
import { WatchedFolders } from "./WatchedFolders.ts"
import * as WebApp from "./WebApp.ts"

// The sync history, and the server's copy of the Lake that syncs through it.
// The copy has caught up with the history before the server takes requests.
const LakeLive = ServerLake.layerConfig.pipe(
  Layer.provideMerge(SyncHistory.layerConfig),
  Layer.provide(NodeServices.layer)
)

// MCP, sync, and the built web app when WEB_DIR names one (WebApp.ts).
//
// The HTTP server is provided inside the Lake, so it starts listening only once the Lake has
// booted. The other way round, a request that came in while the Lake booted was accepted and
// never answered, because the routes are attached only after every layer is built.
const HttpLive = HttpRouter.serve(Layer.mergeAll(McpRoutes, SyncRoutes, WebApp.layerConfig)).pipe(
  Layer.provide(NodeHttpServer.layerConfig(createServer, {
    // Only this machine can connect: there is no authentication yet.
    host: Config.succeed("127.0.0.1"),
    // Vite's proxy for `/sync` and `/mcp` reads the same PORT (apps/web/vite.config.ts).
    port: Config.Port("PORT").pipe(Config.withDefault(8100))
  }))
)

// The folder watch when WATCH_DIR names a folder (FolderWatch.ts), with the blob store its files'
// bytes go to and the server's list of the folders it has watched. It works in the background:
// the server takes requests while the first pass runs.
const WatchLive = FolderWatch.layerConfig.pipe(
  Layer.provide([BlobStore.layerConfig, WatchedFolders.layerConfig]),
  Layer.provide([NodeServices.layer, NodeCrypto.layer])
)

const ServerLive = Layer.mergeAll(HttpLive, WatchLive).pipe(Layer.provide(LakeLive))

Layer.launch(ServerLive).pipe(NodeRuntime.runMain)
