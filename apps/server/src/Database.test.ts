import { NodeServices } from "@effect/platform-node"
import { SqliteClient } from "@effect/sql-sqlite-node"
import { assert, it } from "@effect/vitest"
import { Cause, Effect, Exit, FileSystem, Path } from "effect"
import { SqlClient } from "effect/sql"
import * as Database from "./Database.ts"
import { Lake } from "./Lake.ts"
import { asWebApp, lakeAt } from "./testing.ts"

// Historical schemas, independent of the production migration loader.
const legacy = Effect.fnUntraced(function*(file: string, version: number, conflict: "type" | "option" | "missing" | null = null) {
  yield* Effect.gen(function*() {
    const sql = yield* SqlClient.SqlClient
    yield* sql`CREATE TABLE effect_sql_migrations (
      migration_id integer PRIMARY KEY NOT NULL,
      created_at datetime NOT NULL DEFAULT current_timestamp, name VARCHAR(255) NOT NULL)`
    yield* sql`INSERT INTO effect_sql_migrations (migration_id, name) VALUES (1, 'types_and_change_log')`
    yield* sql`CREATE TABLE types (id TEXT PRIMARY KEY, name TEXT NOT NULL,
      name_key TEXT NOT NULL UNIQUE, parent_id TEXT REFERENCES types (id))`
    yield* sql`CREATE TABLE change_log (seq INTEGER PRIMARY KEY AUTOINCREMENT,
      operation TEXT NOT NULL, input TEXT NOT NULL, before TEXT, after TEXT,
      affected_ids TEXT NOT NULL, channel TEXT NOT NULL CHECK (channel IN ('ui', 'mcp')),
      client_name TEXT, at TEXT NOT NULL)`
    yield* sql`INSERT INTO types VALUES ('type-z', 'STRAẞE', 'straße', NULL)`
    if (conflict === "type") yield* sql`INSERT INTO types VALUES ('type-a', 'STRASSE', 'strasse', NULL)`
    if (version === 1) return
    yield* sql`INSERT INTO effect_sql_migrations (migration_id, name) VALUES (2, 'properties')`
    yield* sql`CREATE TABLE properties (
      id TEXT PRIMARY KEY, name TEXT NOT NULL CHECK (length(trim(name)) > 0),
      name_key TEXT NOT NULL, value_kind TEXT NOT NULL CHECK (value_kind IN ('text', 'number', 'date', 'select', 'reference')),
      cardinality TEXT NOT NULL CHECK (cardinality IN ('one', 'many')),
      target_type_id TEXT REFERENCES types (id),
      CHECK (value_kind = 'reference' OR target_type_id IS NULL), UNIQUE (id, value_kind))`
    yield* sql`CREATE INDEX properties_name_key ON properties (name_key)`
    yield* sql`CREATE TABLE property_options (
      id TEXT PRIMARY KEY, property_id TEXT NOT NULL,
      property_kind TEXT NOT NULL DEFAULT 'select' CHECK (property_kind = 'select'),
      name TEXT NOT NULL CHECK (length(trim(name)) > 0), name_key TEXT NOT NULL,
      position INTEGER NOT NULL CHECK (position >= 0),
      FOREIGN KEY (property_id, property_kind) REFERENCES properties (id, value_kind),
      UNIQUE (property_id, name_key), UNIQUE (property_id, position))`
    yield* sql`CREATE TABLE type_properties (
      type_id TEXT NOT NULL REFERENCES types (id), property_id TEXT NOT NULL REFERENCES properties (id),
      position INTEGER NOT NULL CHECK (position >= 0), PRIMARY KEY (type_id, property_id), UNIQUE (type_id, position))`
    yield* sql`CREATE TRIGGER property_kind_immutable BEFORE UPDATE OF value_kind ON properties
      WHEN NEW.value_kind <> OLD.value_kind BEGIN SELECT RAISE(ABORT, 'Property value kind is immutable'); END`
    yield* sql`CREATE TRIGGER option_owner_immutable BEFORE UPDATE OF property_id ON property_options
      WHEN NEW.property_id <> OLD.property_id BEGIN SELECT RAISE(ABORT, 'Option ownership is immutable'); END`
    // Row order and lexical IDs deliberately disagree with creation history.
    yield* sql`INSERT INTO properties VALUES ('a', 'same', 'same', 'text', 'one', NULL),
      ('z', 'same', 'same', 'select', 'one', NULL), ('key', 'STRAẞE', 'straße', 'text', 'one', NULL)`
    for (const [seq, id] of [[7, "z"], [12, "a"], [20, "key"]] as const) {
      if (conflict === "missing" && id === "z") continue
      yield* sql`INSERT INTO change_log (seq, operation, input, after, affected_ids, channel, at)
        VALUES (${seq}, 'create_property', '{}', ${JSON.stringify({ id })}, '[]', 'ui', '2026-01-01')`
    }
    yield* sql`INSERT INTO property_options (id, property_id, name, name_key, position)
      VALUES ('option-z', 'z', 'STRAẞE', 'straße', 0)`
    if (conflict === "option") yield* sql`INSERT INTO property_options (id, property_id, name, name_key, position)
      VALUES ('option-a', 'z', 'STRASSE', 'strasse', 1)`
  }).pipe(Effect.provide(SqliteClient.layer({ filename: file })))
})

const tempFile = Effect.gen(function*() {
  const fs = yield* FileSystem.FileSystem
  const path = yield* Path.Path
  return path.join(yield* fs.makeTempDirectoryScoped(), "legacy.sqlite")
})

for (const version of [1, 2]) {
  it.effect(`migrates genuine v${version} without changing identities, names or logs`, () =>
    Effect.gen(function*() {
      const file = yield* tempFile
      yield* legacy(file, version)
      yield* Effect.gen(function*() {
        const sql = yield* SqlClient.SqlClient
        assert.deepStrictEqual(yield* sql`SELECT id, name, name_key FROM types`, [
          { id: "type-z", name: "STRAẞE", name_key: "strasse" }
        ])
        const rows = yield* sql<{ id: string; name_key: string; catalog_order: number }>`SELECT id, name_key, catalog_order FROM properties ORDER BY catalog_order`
        assert.deepStrictEqual(rows, version === 1 ? [] : [
          { id: "z", name_key: "same", catalog_order: 7 },
          { id: "a", name_key: "same", catalog_order: 12 },
          { id: "key", name_key: "strasse", catalog_order: 20 }
        ])
        assert.deepStrictEqual(yield* sql`SELECT count(*) AS count FROM change_log`, [{ count: version === 1 ? 0 : 3 }])
        if (version === 2) {
          assert.deepStrictEqual(yield* sql`SELECT id, name, name_key FROM property_options`, [
            { id: "option-z", name: "STRAẞE", name_key: "strasse" }
          ])
          const lake = yield* Lake
          assert.deepStrictEqual((yield* lake.getSchema).properties.filter((p) => p.name === "same").map((p) => p.id), ["z", "a"])
          yield* lake.createProperty({ name: "same", valueKind: "text", cardinality: "one" })
          assert.deepStrictEqual(yield* sql`SELECT max(catalog_order) AS last FROM properties`, [{ last: 21 }])
        }
      }).pipe(asWebApp, Effect.provide(lakeAt(file)))
    }).pipe(Effect.scoped, Effect.provide(NodeServices.layer)))
}

const snapshot = Effect.gen(function*() {
  const sql = yield* SqlClient.SqlClient
  return {
    schema: yield* sql`SELECT type, name, sql FROM sqlite_master ORDER BY type, name`,
    versions: yield* sql`SELECT * FROM effect_sql_migrations ORDER BY migration_id`,
    types: yield* sql`SELECT * FROM types ORDER BY id`,
    properties: yield* sql`SELECT * FROM properties ORDER BY id`,
    options: yield* sql`SELECT * FROM property_options ORDER BY id`,
    logs: yield* sql`SELECT * FROM change_log ORDER BY seq`
  }
})

for (const conflict of ["type", "option", "missing"] as const) {
  it.effect(`rolls back schema, ledger and data for ${conflict} migration failure`, () =>
    Effect.gen(function*() {
      const file = yield* tempFile
      yield* legacy(file, 2, conflict)
      const raw = SqliteClient.layer({ filename: file })
      const before = yield* snapshot.pipe(Effect.provide(raw))
      const result = yield* Effect.void.pipe(Effect.provide(Database.layer(file)), Effect.exit)
      assert.isTrue(Exit.isFailure(result))
      if (Exit.isFailure(result)) {
        const message = Cause.pretty(result.cause)
        assert.include(message, conflict === "missing" ? "Missing create_property history" : "previous working app")
        assert.include(message, conflict === "type" ? "type-z" : conflict === "option" ? "option-z" : "z")
      }
      assert.deepStrictEqual(yield* snapshot.pipe(Effect.provide(raw)), before)
    }).pipe(Effect.scoped, Effect.provide(NodeServices.layer)))
}

for (const table of ["types", "properties", "property_options"]) {
  it.effect(`detects persisted ${table} key drift on every open`, () =>
    Effect.gen(function*() {
      const file = yield* tempFile
      yield* legacy(file, 2)
      yield* Effect.void.pipe(Effect.provide(Database.layer(file)))
      yield* Effect.gen(function*() {
        const sql = yield* SqlClient.SqlClient
        yield* sql`UPDATE ${sql(table)} SET name_key = 'runtime-drift'`
      }).pipe(Effect.provide(SqliteClient.layer({ filename: file })))
      const result = yield* Effect.void.pipe(Effect.provide(Database.layer(file)), Effect.exit)
      assert.isTrue(Exit.isFailure(result))
      if (Exit.isFailure(result)) {
        assert.include(Cause.pretty(result.cause), "previously working Node runtime or an explicit migration")
      }
    }).pipe(Effect.scoped, Effect.provide(NodeServices.layer)))
}

it.effect("uses explicit catalogue order rather than lexical IDs on a new database", () =>
  Effect.gen(function*() {
    const sql = yield* SqlClient.SqlClient
    const lake = yield* Lake
    yield* sql`INSERT INTO properties (id, name, name_key, value_kind, cardinality, catalog_order)
      VALUES ('z', 'same', 'same', 'text', 'one', 0), ('a', 'same', 'same', 'text', 'one', 1)`
    assert.deepStrictEqual((yield* lake.getSchema).properties.map((p) => p.id), ["z", "a"])
    for (const order of [-1, 0]) {
      assert.isTrue(Exit.isFailure(yield* sql`INSERT INTO properties (id, name, name_key, value_kind, cardinality, catalog_order)
        VALUES ('bad', 'same', 'same', 'text', 'one', ${order})`.pipe(Effect.exit)))
    }
  }).pipe(Effect.provide(lakeAt(":memory:"))))
