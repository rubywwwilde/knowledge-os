import { NodeHttpServer, NodeRuntime, NodeServices } from "@effect/platform-node"
import { Config, Layer } from "effect"
import { createServer } from "node:http"
import * as Workspaces from "./Workspaces.ts"

// The server: every workspace of the registry built as its own stack (Workspaces.ts, SPEC-102), the default one on the
// data directory and at the addresses the server always had, the others under `/w/<id>/`, behind one listener.
//
// The listener is built only once every workspace's Lake has booted. The other way round, a request that came in while a
// Lake booted was accepted and never answered.
const ServerLive = Workspaces.serve(
  Workspaces.app,
  NodeHttpServer.layerConfig(createServer, {
    // Only this machine can connect: there is no authentication yet.
    host: Config.succeed("127.0.0.1"),
    // Vite's proxy for `/sync`, `/mcp`, `/content`, `/folders`, `/files`, `/processing` (where the
    // pipeline stands with a file), `/notes` (the note it made, and `POST /notes/search`, the search of SPEC-066), `/graph`
    // (the button that runs the graph, SPEC-069), `/workspaces` and the same under `/w/<id>/` reads the same PORT
    // (apps/web/vite.config.ts).
    port: Config.Port("PORT").pipe(Config.withDefault(8100))
  })
).pipe(Layer.provide(NodeServices.layer))

Layer.launch(ServerLive).pipe(NodeRuntime.runMain)
