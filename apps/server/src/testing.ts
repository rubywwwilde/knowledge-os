// Layers and helpers shared by the server tests.
import { NodeCrypto } from "@effect/platform-node"
import { Effect, Layer } from "effect"
import { SqlClient } from "effect/sql"
import { Caller } from "./Caller.ts"
import * as Database from "./Database.ts"
import { Lake } from "./Lake.ts"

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
