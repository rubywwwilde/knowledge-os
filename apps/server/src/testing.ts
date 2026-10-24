// Layers and helpers shared by the server tests.
import { NodeCrypto, NodeHttpServer } from "@effect/platform-node"
import { Caller as LakeCaller, owner } from "@knowledge-os/lake/Caller"
import { lakeOn, type Provided } from "@knowledge-os/lake/testing"
import { makeAdapter } from "@livestore/adapter-node"
import { makeWsSync } from "@livestore/sync-cf/client"
import { Context, Duration, Effect, Layer, Schedule, type Scope } from "effect"
import { HttpRouter, HttpServer } from "effect/http"
import { SqlClient } from "effect/sql"
import { createServer } from "node:http"
import { Caller } from "./Caller.ts"
import * as Database from "./Database.ts"
import { Lake } from "./Lake.ts"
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
  const caller = Context.make(LakeCaller, { channel: "ui", client: null, person: owner })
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

// The Lake on a database in `filename` (":memory:" for a fresh one). The SQL client
// stays visible, so tests can read the change log.
export const lakeAt = (filename: string) =>
  Lake.layerNoDeps.pipe(
    Layer.provideMerge(Database.layer(filename)),
    Layer.provide(NodeCrypto.layer)
  )

export const asWebApp = Effect.provideService(Caller, { channel: "ui", client: null })

export interface ChangeLogRow {
  readonly operation: string
  readonly channel: string
  readonly clientName: string | null
  readonly affectedIds: string
}

export const changeLog = Effect.gen(function*() {
  const sql = yield* SqlClient.SqlClient
  return yield* sql<ChangeLogRow>`
    SELECT operation, channel, client_name AS clientName, affected_ids AS affectedIds
    FROM change_log ORDER BY seq
  `
}).pipe(Effect.orDie)
