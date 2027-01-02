import { NodeHttpServer, NodeRuntime, NodeServices } from "@effect/platform-node"
import { Config, Effect, Layer } from "effect"
import { createServer } from "node:http"
import { Cause, Exit } from "effect"
import { defaultTeardown } from "effect/Runtime"
import { UpdateSchedule } from "./AppUpdate.ts"
import { retrySettingsFrom } from "./FailureClasses.ts"
import { killEveryChild } from "./PipelineProcess.ts"
import { attachShutdown, gracefulCode, limitExit, shutdownFinished } from "./Shutdown.ts"
import { setup } from "./KwizSetup.ts"
import * as Workspaces from "./Workspaces.ts"

// The server: every workspace of the registry built as its own stack (Workspaces.ts, SPEC-102), the default one on the
// data directory and at the addresses the server always had, the others under `/w/<id>/`, behind one listener.
//
// The listener is built only once every workspace's Lake has booted. The other way round, a request that came in while a
// Lake booted was accepted and never answered.
const ServerLive = Layer.unwrap(Effect.map(setup(process.env), (checkInput) => Workspaces.serve(
  Workspaces.app,
  NodeHttpServer.layerConfig(() => {
    const server = createServer()
    // The server's own end: SIGTERM stops it within the grace and exits 0 (SPEC-324, B6).
    attachShutdown(server, { graceMs: retrySettingsFrom(process.env).shutdownGraceMs, beforeForcedExit: killEveryChild })
    return server
  }, {
    // Only this machine can connect. Once the owner has turned access keys on, each request shows one too (Access.ts).
    host: Config.succeed("127.0.0.1"),
    // Vite's proxy for `/sync`, `/mcp`, `/content`, `/folders`, `/files`, `/processing` (where the
    // pipeline stands with a file), `/notes` (the note it made, and `POST /notes/search`, the search of SPEC-066), `/graph`
    // (the button that runs the graph, SPEC-069), `/access`, `/workspaces` and the same under `/w/<id>/` reads the same PORT
    // (apps/web/vite.config.ts).
    port: Config.Port("PORT").pipe(Config.withDefault(8100))
  }),
  checkInput
))).pipe(
  // One look a day for a newer version, for the whole server and not for each workspace (SPEC-360).
  Layer.merge(UpdateSchedule),
  Layer.provide(NodeServices.layer)
)

// Before the start, during which a file call can hang too.
limitExit()

Layer.launch(ServerLive).pipe(
  // The default reporter would include the source path in the error stack.
  Effect.mapError((error) => error instanceof Workspaces.WorkspacesInvalid && error.reason === "profile_required"
    ? "Profile setup refused"
    : error),
  (effect) => NodeRuntime.runMain(effect, {
    // A stop by signal is a normal end: launchd, with `KeepAlive` on a failed exit only, then does not restart it.
    teardown: (exit, onExit) => {
      if (Exit.isSuccess(exit) || Cause.hasInterruptsOnly(exit.cause)) {
        shutdownFinished(gracefulCode())
        onExit(gracefulCode())
      } else defaultTeardown(exit, onExit)
    }
  })
)
