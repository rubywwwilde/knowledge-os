import { NodeCrypto, NodeHttpServer, NodeRuntime, NodeServices } from "@effect/platform-node"
import { Config, Layer } from "effect"
import { HttpRouter } from "effect/http"
import { createServer } from "node:http"
import { BlobStore } from "./BlobStore.ts"
import { ContentRoutes } from "./Content.ts"
import { FolderRoutes } from "./FolderRoutes.ts"
import { FolderWatches } from "./FolderWatches.ts"
import { McpRoutes } from "./Mcp.ts"
import * as Pipeline from "./Pipeline.ts"
import { ProcessingRoutes } from "./ProcessingRoutes.ts"
import { SearchRoutes } from "./SearchRoutes.ts"
import * as Search from "./Search.ts"
import * as ServerLake from "./ServerLake.ts"
import { SyncHistory } from "./SyncHistory.ts"
import { SyncRoutes } from "./SyncServer.ts"
import { UploadRoutes, Uploads } from "./Upload.ts"
import { WatchedFiles } from "./WatchedFiles.ts"
import { WatchedFolders } from "./WatchedFolders.ts"
import * as WebApp from "./WebApp.ts"

// The sync history, and the server's copy of the Lake that syncs through it.
// The copy has caught up with the history before the server takes requests.
const LakeLive = ServerLake.layerConfig.pipe(
  Layer.provideMerge(SyncHistory.layerConfig),
  Layer.provide(NodeServices.layer)
)

// MCP, sync, the bytes of files for download (Content.ts), the server's folders for the web app
// (FolderRoutes.ts), a file uploaded there (Upload.ts), where the pipeline stands with a file and
// the note it made (ProcessingRoutes.ts), and the built web app when WEB_DIR names one (WebApp.ts).
//
// The HTTP server is provided inside the Lake, so it starts listening only once the Lake has
// booted. The other way round, a request that came in while the Lake booted was accepted and
// never answered, because the routes are attached only after every layer is built.
const HttpLive = HttpRouter.serve(
  Layer.mergeAll(McpRoutes, SyncRoutes, ContentRoutes, FolderRoutes, UploadRoutes, ProcessingRoutes, SearchRoutes, WebApp.layerConfig)
).pipe(
  Layer.provide(NodeHttpServer.layerConfig(createServer, {
    // Only this machine can connect: there is no authentication yet.
    host: Config.succeed("127.0.0.1"),
    // Vite's proxy for `/sync`, `/mcp`, `/content`, `/folders`, `/files`, `/processing` (where the
    // pipeline stands with a file) and `/notes` (the note it made, and `POST /notes/search`, the search of SPEC-066) reads the same PORT
    // (apps/web/vite.config.ts).
    port: Config.Port("PORT").pipe(Config.withDefault(8100))
  }))
)

// The watches on the folders added in the web app (FolderWatches.ts), with the server's list of
// the folders it has watched and what it remembers of their files (WatchedFiles.ts). They work
// in the background: the server takes requests while the first passes run.
const WatchLive = FolderWatches.layer().pipe(
  Layer.provide(WatchedFolders.layerConfig),
  Layer.provide(WatchedFiles.layerConfig),
  Layer.provide([NodeServices.layer, NodeCrypto.layer])
)

// One blob store for all: the folder watch and an upload put the bytes of files in, and a file's
// page reads them.
const BlobsLive = BlobStore.layerConfig.pipe(Layer.provide(NodeServices.layer))

// Where an upload's bytes are written as they arrive, ready before the server listens.
const UploadsLive = Uploads.layerConfig.pipe(Layer.provide(NodeServices.layer))

// The pipeline reads the list of the watched folders for its reconciliation (Pipeline.ts).
const PipelineLive = Pipeline.layer.pipe(Layer.provide(WatchedFolders.layerConfig), Layer.provide(NodeServices.layer))

// The search module, a second child beside the pipeline's, fed from the pipeline's view and the Lake (Search.ts).
// It is built on the same pipeline layer, so the two share one queue and one supervisor of the worker.
const SearchLive = Search.layer.pipe(Layer.provideMerge(PipelineLive), Layer.provide(NodeServices.layer))

const ServerLive = HttpLive.pipe(
  Layer.provide(WatchLive),
  Layer.provide(SearchLive),
  Layer.provide([BlobsLive, UploadsLive]),
  Layer.provide(LakeLive)
)

Layer.launch(ServerLive).pipe(NodeRuntime.runMain)
