import { assert, describe, it } from "@effect/vitest"
import { Effect } from "effect"
import { SqlClient } from "effect/sql"
import { randomUUID } from "node:crypto"
import { assignKeys, exportLake } from "./Export.ts"
import { Lake } from "./Lake.ts"
import { asWebApp, lakeAt } from "./testing.ts"

const propertyFixture = Effect.fnUntraced(function*(reverse: boolean) {
  const sql = yield* SqlClient.SqlClient
  const lake = yield* Lake
  const parent = yield* lake.createType({ name: "Parent" })
  const child = yield* lake.createType({ name: "Child", parentId: parent.id })
  const ids = Array.from({ length: 5 }, () => randomUUID())
  const definitions = [
    { id: ids[0], name: "same", value_kind: "text", cardinality: "one", target_type_id: null },
    { id: ids[1], name: "same", value_kind: "text", cardinality: "one", target_type_id: null },
    { id: ids[2], name: "choice", value_kind: "select", cardinality: "many", target_type_id: null },
    { id: ids[3], name: "link", value_kind: "reference", cardinality: "one", target_type_id: parent.id },
    { id: ids[4], name: "other", value_kind: "number", cardinality: "one", target_type_id: null }
  ]
  for (const definition of reverse ? definitions.toReversed() : definitions) {
    yield* sql`INSERT INTO properties ${sql.insert({ ...definition, name_key: definition.name, catalog_order: definitions.indexOf(definition) })}`
  }
  for (const option of reverse ? [1, 0] : [0, 1]) {
    yield* sql`INSERT INTO property_options ${sql.insert({
      id: randomUUID(), property_id: ids[2], name: ["Z", "a"][option],
      name_key: ["z", "a"][option], position: option * (reverse ? 7 : 1) + (reverse ? 10 : 0)
    })}`
  }
  const attachments = [
    { type_id: parent.id, property_id: ids[4], position: reverse ? 10 : 0 },
    { type_id: parent.id, property_id: ids[2], position: reverse ? 50 : 1 },
    { type_id: child.id, property_id: ids[2], position: reverse ? 90 : 0 }
  ]
  for (const attachment of reverse ? attachments.toReversed() : attachments) {
    yield* sql`INSERT INTO type_properties ${sql.insert(attachment)}`
  }
  return { choice: ids[2], link: ids[3], duplicate: ids[0], parent: parent.id, child: child.id }
})

describe("demo export", () => {
  it.effect("exports complete property multisets independently of IDs, insertion order and sequence gaps", () =>
    Effect.gen(function*() {
      const render = (reverse: boolean) => Effect.gen(function*() {
        yield* propertyFixture(reverse)
        return yield* exportLake
      }).pipe(asWebApp, Effect.provide(lakeAt(":memory:")))
      const first = yield* render(false)
      assert.strictEqual(first, yield* render(true))
      assert.deepStrictEqual(JSON.parse(first).properties, [
        {
          name: "choice", valueKind: "select", cardinality: "many", options: ["Z", "a"],
          attachments: [{ type: "type:Child", rank: 0 }, { type: "type:Parent", rank: 1 }]
        },
        {
          name: "link", valueKind: "reference", cardinality: "one", targetType: "type:Parent",
          options: [], attachments: []
        },
        {
          name: "other", valueKind: "number", cardinality: "one", options: [],
          attachments: [{ type: "type:Parent", rank: 0 }]
        },
        { name: "same", valueKind: "text", cardinality: "one", options: [], attachments: [] },
        { name: "same", valueKind: "text", cardinality: "one", options: [], attachments: [] }
      ])
    }))

  it.effect("detects direct ranks, option order and names, targets, cardinality and duplicate multiplicity", () =>
    Effect.gen(function*() {
      const sql = yield* SqlClient.SqlClient
      const fixture = yield* propertyFixture(false)
      const original = yield* exportLake
      yield* sql`UPDATE type_properties SET position = 2 WHERE type_id = ${fixture.parent}
        AND property_id = ${fixture.choice}`
      assert.strictEqual(original, yield* exportLake)
      yield* sql`UPDATE type_properties SET position = 3 WHERE type_id = ${fixture.parent}
        AND property_id != ${fixture.choice}`
      assert.notStrictEqual(original, yield* exportLake)
      yield* sql`UPDATE type_properties SET position = 0 WHERE type_id = ${fixture.parent}
        AND property_id != ${fixture.choice}`
      assert.strictEqual(original, yield* exportLake)
      yield* sql`UPDATE property_options SET position = 4 WHERE property_id = ${fixture.choice} AND name = 'Z'`
      assert.notStrictEqual(original, yield* exportLake)
      yield* sql`UPDATE property_options SET position = 0 WHERE property_id = ${fixture.choice} AND name = 'Z'`
      yield* sql`UPDATE property_options SET name = 'renamed' WHERE property_id = ${fixture.choice} AND name = 'Z'`
      assert.notStrictEqual(original, yield* exportLake)
      yield* sql`UPDATE property_options SET name = 'Z' WHERE property_id = ${fixture.choice} AND name = 'renamed'`
      yield* sql`UPDATE properties SET target_type_id = ${fixture.child} WHERE id = ${fixture.link}`
      assert.notStrictEqual(original, yield* exportLake)
      yield* sql`UPDATE properties SET target_type_id = NULL WHERE id = ${fixture.link}`
      assert.notStrictEqual(original, yield* exportLake)
      yield* sql`UPDATE properties SET target_type_id = ${fixture.parent} WHERE id = ${fixture.link}`
      yield* sql`UPDATE properties SET cardinality = 'many' WHERE id = ${fixture.link}`
      assert.notStrictEqual(original, yield* exportLake)
      yield* sql`UPDATE properties SET cardinality = 'one' WHERE id = ${fixture.link}`
      assert.strictEqual(original, yield* exportLake)
      yield* sql`DELETE FROM properties WHERE id = ${fixture.duplicate}`
      assert.notStrictEqual(original, yield* exportLake)
    }).pipe(asWebApp, Effect.provide(lakeAt(":memory:"))))

  it.effect("gives the same text for the same schema built in another order", () =>
    Effect.gen(function*() {
      const first = yield* Effect.gen(function*() {
        const lake = yield* Lake
        const resources = yield* lake.createType({ name: "resources" })
        yield* lake.createType({ name: "books", parentId: resources.id })
        yield* lake.createType({ name: "genres" })
        return yield* exportLake
      }).pipe(asWebApp, Effect.provide(lakeAt(":memory:")))

      const second = yield* Effect.gen(function*() {
        const lake = yield* Lake
        yield* lake.createType({ name: "genres" })
        const resources = yield* lake.createType({ name: "Resources" })
        yield* lake.createType({ name: "books", parentId: resources.id })
        yield* lake.renameType({ id: resources.id, name: "resources" })
        return yield* exportLake
      }).pipe(asWebApp, Effect.provide(lakeAt(":memory:")))

      assert.strictEqual(first, second)
      assert.deepStrictEqual(JSON.parse(first), {
        types: [
          { key: "type:books", name: "books", parent: "type:resources" },
          { key: "type:genres", name: "genres", parent: null },
          { key: "type:resources", name: "resources", parent: null }
        ],
        properties: []
      })
    }))

  it.effect("fails when two items would get the same key", () =>
    Effect.gen(function*() {
      const error = yield* assignKeys([
        { id: "a", kind: "type", name: "books" },
        { id: "b", kind: "type", name: "books" }
      ]).pipe(Effect.flip)
      assert.strictEqual(error._tag, "ExportKeyCollision")
      assert.deepStrictEqual(error.ids, ["a", "b"])
    }))
})
