// The SQLite file that is the source of truth, and its migrations.
import { SqliteClient, SqliteMigrator } from "@effect/sql-sqlite-node"
import { Config, Effect, FileSystem, Layer, Path } from "effect"
import { SqlClient } from "effect/sql"
import { fileURLToPath } from "node:url"

// Each migration runs once, in order. A committed migration is never edited:
// changing the tables means adding a new migration.
const migrations = SqliteMigrator.fromRecord({
  "0001_types_and_change_log": Effect.gen(function*() {
    const sql = yield* SqlClient.SqlClient
    // `name_key` is the name folded for the uniqueness rule (see `nameKey` in
    // packages/domain/src/Type.ts). SQLite's NOCASE folds ASCII only.
    yield* sql`
      CREATE TABLE types (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        name_key TEXT NOT NULL UNIQUE,
        parent_id TEXT REFERENCES types (id)
      )
    `
    // One row per operation that changes data, written in the same transaction.
    // JSON columns hold the encoded input and the before and after values.
    yield* sql`
      CREATE TABLE change_log (
        seq INTEGER PRIMARY KEY AUTOINCREMENT,
        operation TEXT NOT NULL,
        input TEXT NOT NULL,
        before TEXT,
        after TEXT,
        affected_ids TEXT NOT NULL,
        channel TEXT NOT NULL CHECK (channel IN ('ui', 'mcp')),
        client_name TEXT,
        at TEXT NOT NULL
      )
    `
  })
})

// SQLite checks foreign keys only when asked, per connection. The client uses a
// single connection, so turning them on once is enough.
const ForeignKeys = Layer.effectDiscard(Effect.gen(function*() {
  const sql = yield* SqlClient.SqlClient
  yield* sql`PRAGMA foreign_keys = ON`
}))

// A migrated database in `filename`. Tests pass ":memory:".
export const layer = (filename: string) =>
  SqliteMigrator.layer({ loader: migrations }).pipe(
    Layer.provideMerge(ForeignKeys),
    Layer.provideMerge(SqliteClient.layer({ filename }))
  )

// The data directory holds the database. It defaults to `data/` at the repository
// root, which is gitignored, and is set with the DATA_DIR environment variable.
const defaultDataDir = fileURLToPath(new URL("../../../data", import.meta.url))
export const dataDir = Config.String("DATA_DIR").pipe(Config.withDefault(defaultDataDir))

export const databaseFile = Effect.gen(function*() {
  const path = yield* Path.Path
  return path.join(yield* dataDir, "knowledge-os.sqlite")
})

// The database in the configured data directory, created on first start.
export const layerConfig = Layer.unwrap(Effect.gen(function*() {
  const fs = yield* FileSystem.FileSystem
  yield* fs.makeDirectory(yield* dataDir, { recursive: true })
  return layer(yield* databaseFile)
}))
