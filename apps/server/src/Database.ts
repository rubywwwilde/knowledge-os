// The SQLite file that is the source of truth, and its migrations.
import { SqliteClient, SqliteMigrator } from "@effect/sql-sqlite-node"
import { nameKey } from "@knowledge-os/domain/Type"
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
  }),
  "0002_properties": Effect.gen(function*() {
    const sql = yield* SqlClient.SqlClient
    yield* sql`
      CREATE TABLE properties (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL CHECK (length(trim(name)) > 0),
        name_key TEXT NOT NULL,
        value_kind TEXT NOT NULL CHECK (value_kind IN ('text', 'number', 'date', 'select', 'reference')),
        cardinality TEXT NOT NULL CHECK (cardinality IN ('one', 'many')),
        target_type_id TEXT REFERENCES types (id),
        CHECK (value_kind = 'reference' OR target_type_id IS NULL),
        UNIQUE (id, value_kind)
      )
    `
    yield* sql`CREATE INDEX properties_name_key ON properties (name_key)`
    yield* sql`
      CREATE TABLE property_options (
        id TEXT PRIMARY KEY,
        property_id TEXT NOT NULL,
        property_kind TEXT NOT NULL DEFAULT 'select' CHECK (property_kind = 'select'),
        name TEXT NOT NULL CHECK (length(trim(name)) > 0),
        name_key TEXT NOT NULL,
        position INTEGER NOT NULL CHECK (position >= 0),
        FOREIGN KEY (property_id, property_kind) REFERENCES properties (id, value_kind),
        UNIQUE (property_id, name_key),
        UNIQUE (property_id, position)
      )
    `
    yield* sql`
      CREATE TABLE type_properties (
        type_id TEXT NOT NULL REFERENCES types (id),
        property_id TEXT NOT NULL REFERENCES properties (id),
        position INTEGER NOT NULL CHECK (position >= 0),
        PRIMARY KEY (type_id, property_id),
        UNIQUE (type_id, position)
      )
    `
    yield* sql`
      CREATE TRIGGER property_kind_immutable BEFORE UPDATE OF value_kind ON properties
      WHEN NEW.value_kind <> OLD.value_kind
      BEGIN SELECT RAISE(ABORT, 'Property value kind is immutable'); END
    `
    yield* sql`
      CREATE TRIGGER option_owner_immutable BEFORE UPDATE OF property_id ON property_options
      WHEN NEW.property_id <> OLD.property_id
      BEGIN SELECT RAISE(ABORT, 'Option ownership is immutable'); END
    `
  }),
  "0003_name_keys_and_catalogue_order": Effect.gen(function*() {
    const sql = yield* SqlClient.SqlClient
    const types = yield* sql<{ id: string; name: string; name_key: string }>`SELECT id, name, name_key FROM types`
    const options = yield* sql<{ id: string; name: string; name_key: string; property_id: string }>`SELECT id, name, name_key, property_id FROM property_options`
    const properties = yield* sql<{ id: string; name: string }>`SELECT id, name FROM properties`
    // Check every target before changing any keys. User concepts cannot be
    // automatically renamed or merged to satisfy the new equivalence rule.
    const conflicts: Array<string> = []
    for (const rows of [types, options]) {
      const groups = new Map<string, Array<{ id: string; name: string }>>()
      for (const row of rows) {
        const owner = "property_id" in row ? row.property_id : null
        const key = JSON.stringify([owner, nameKey(row.name)])
        const group = groups.get(key) ?? []
        group.push(row)
        groups.set(key, group)
      }
      for (const group of groups.values()) {
        if (group.length > 1) conflicts.push(group.map((row) => `${JSON.stringify(row.name)} (${row.id})`).join(", "))
      }
    }
    if (conflicts.length > 0) {
      return yield* Effect.die(new Error(`Name-key migration conflicts: ${conflicts.join("; ")}. Open the database with the previous working app and rename the conflicting types or same-property options, then retry. No names or IDs have been changed.`))
    }
    const history = yield* sql<{ id: string; seq: number }>`
      SELECT json_extract(after, '$.id') AS id, min(seq) AS seq
      FROM change_log WHERE operation = 'create_property'
      GROUP BY json_extract(after, '$.id')
    `
    const sequence = new Map(history.map((row) => [row.id, row.seq]))
    const missing = properties.filter((row) => !sequence.has(row.id))
    if (missing.length > 0) {
      return yield* Effect.die(new Error(`Missing create_property history for ${missing.map((row) => `${JSON.stringify(row.name)} (${row.id})`).join(", ")}. Restore a complete database backup with its creation history before retrying; catalogue order cannot be inferred from IDs or row order.`))
    }
    // Choose a namespace disjoint from both current and target keys.
    const used = new Set([...types, ...options].flatMap((row) => [row.name_key, nameKey(row.name)]))
    let prefix = "__knowledge_os_migration_"
    while ([...used].some((key) => key.startsWith(prefix))) prefix += "_"
    for (const [table, rows] of [["types", types], ["property_options", options]] as const) {
      for (const [index, row] of rows.entries()) {
        yield* sql`UPDATE ${sql(table)} SET name_key = ${`${prefix}${index}`} WHERE id = ${row.id}`
      }
      for (const row of rows) {
        yield* sql`UPDATE ${sql(table)} SET name_key = ${nameKey(row.name)} WHERE id = ${row.id}`
      }
    }
    yield* sql`ALTER TABLE properties ADD COLUMN catalog_order INTEGER NOT NULL DEFAULT 0 CHECK (catalog_order >= 0)`
    for (const row of properties) {
      yield* sql`UPDATE properties SET name_key = ${nameKey(row.name)}, catalog_order = ${sequence.get(row.id)} WHERE id = ${row.id}`
    }
    yield* sql`CREATE UNIQUE INDEX properties_catalog_order ON properties (catalog_order)`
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
  Layer.effectDiscard(Effect.gen(function*() {
    const sql = yield* SqlClient.SqlClient
    for (const table of ["types", "properties", "property_options"]) {
      const rows = yield* sql<{ id: string; name: string; name_key: string }>`SELECT id, name, name_key FROM ${sql(table)}`
      const mismatches = rows.filter((row) => row.name_key !== nameKey(row.name))
      if (mismatches.length > 0) {
        return yield* Effect.die(new Error(`Persisted name-key drift in ${table}: ${mismatches.map((row) => `${JSON.stringify(row.name)} (${row.id})`).join(", ")}. Use the previously working Node runtime or an explicit migration before serving this database.`))
      }
    }
  })).pipe(
    Layer.provideMerge(SqliteMigrator.layer({ loader: migrations })),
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
