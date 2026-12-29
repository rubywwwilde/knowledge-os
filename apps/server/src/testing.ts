// Layers and helpers shared by the server tests.
import { NodeCrypto, NodeHttpServer } from "@effect/platform-node"
import { Caller, owner } from "@knowledge-os/lake/Caller"
import { lakeOn, type Provided } from "@knowledge-os/lake/testing"
import { makeAdapter } from "@livestore/adapter-node"
import { makeWsSync } from "@livestore/sync-cf/client"
import { Context, Duration, Effect, Layer, Schedule, type Scope } from "effect"
import { HttpRouter, HttpServer } from "effect/http"
import { mkdtempSync, rmSync, writeFileSync } from "node:fs"
import { createServer } from "node:http"
import { tmpdir } from "node:os"
import { join } from "node:path"
import * as ServerLake from "./ServerLake.ts"
import { SyncHistory } from "./SyncHistory.ts"
import { SyncRoutes } from "./SyncServer.ts"

// A fresh sync history in memory, for the test's scope.
export const freshHistory = Layer.build(SyncHistory.layer(":memory:").pipe(Layer.provide(NodeCrypto.layer))).pipe(
  Effect.map((context) => Context.get(context, SyncHistory))
)

// The sync endpoint on `history`, on a free port of this machine. Returns the
// port.
export const syncEndpoint = Effect.fnUntraced(function*(history: SyncHistory["Service"]) {
  const context = yield* Layer.build(
    HttpRouter.serve(SyncRoutes, { disableLogger: true }).pipe(
      Layer.provide(Layer.succeed(SyncHistory, history)),
      Layer.provideMerge(NodeHttpServer.layer(createServer, { host: "127.0.0.1", port: 0 }))
    )
  )
  const { address } = Context.get(context, HttpServer.HttpServer)
  return Number(new URL(HttpServer.formatAddress(address)).port)
})

// Runs effects on one device's Lake.
export type Device = <A, E>(effect: Effect.Effect<A, E, Provided>) => Effect.Effect<A, E>

// A browser: a device in memory that syncs through the endpoint on `port`, with
// LiveStore's own WebSocket client, as the web app does.
export const browser = Effect.fnUntraced(function*(port: number, clientId = "browser") {
  const adapter = makeAdapter({
    storage: { type: "in-memory" },
    clientId,
    sync: { backend: makeWsSync({ url: `ws://127.0.0.1:${port}/sync` }), onBackendIdMismatch: "shutdown" }
  })
  const context = yield* Layer.build(lakeOn(adapter))
  const run: Device = (effect) => Effect.provideContext(effect, context)
  return run
})

// The server's copy of the Lake in `directory`, on `history`, open until
// `scope` closes. Returns its services, so MCP can run on them, and a device
// that runs effects on it, calling as the web app does.
export const serverCopy = Effect.fnUntraced(function*(
  history: SyncHistory["Service"],
  directory: string,
  scope: Scope.Scope
) {
  const context = yield* Layer.buildWithScope(
    ServerLake.layer(directory).pipe(Layer.provide(Layer.succeed(SyncHistory, history))),
    scope
  )
  const caller = Context.make(Caller, { channel: "ui", client: null, person: owner, run: null })
  const run: Device = (effect) => Effect.provideContext(effect, Context.merge(context, caller))
  return { context, run }
})

// Waits until `check` holds, for at most twenty seconds: a WebSocket client
// that lost its connection retries after one second, then two, then four.
export const eventually = <E, R>(check: Effect.Effect<boolean, E, R>) =>
  check.pipe(
    Effect.repeat({ until: (holds) => holds, schedule: Schedule.spaced(Duration.millis(20)) }),
    Effect.timeout(Duration.seconds(20))
  )

// The updater's state directory as the server knows it (`KWIZ_UPDATER_STATE`), until `remove`: `pause` puts the marker
// that stands while an update can still be undone (UpdatePause.ts), `resume` takes it away.
export const updaterState = () => {
  const state = mkdtempSync(join(tmpdir(), "updater-state-"))
  const marker = join(state, "intake-paused")
  // @effect-diagnostics-next-line processEnv:off
  process.env.KWIZ_UPDATER_STATE = state
  return {
    pause: () => writeFileSync(marker, ""),
    resume: () => rmSync(marker, { force: true }),
    remove: () => {
      // @effect-diagnostics-next-line processEnv:off
      delete process.env.KWIZ_UPDATER_STATE
      rmSync(state, { recursive: true, force: true })
    }
  }
}
export const updater = Effect.acquireRelease(Effect.sync(updaterState), ({ remove }) => Effect.sync(remove))
