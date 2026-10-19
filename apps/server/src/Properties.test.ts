import { NodeServices } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import * as Operations from "@knowledge-os/domain/Operations"
import { OptionId, PropertyId } from "@knowledge-os/domain/Property"
import { TypeId } from "@knowledge-os/domain/Type"
import { Effect, Exit, FileSystem, Path, Schema } from "effect"
import { SqlClient } from "effect/sql"
import { Caller } from "./Caller.ts"
import { Lake } from "./Lake.ts"
import { asWebApp, changeLog, lakeAt } from "./testing.ts"

const fresh = lakeAt(":memory:")

describe("global properties", () => {
  it.effect("trims schema names, allows # and long names, and rejects blanks", () =>
    Effect.gen(function*() {
      for (const operation of [Operations.CreateProperty.input, Operations.AddOption.input]) {
        const input = { name: `  #${"x".repeat(101)}  `, valueKind: "text", cardinality: "one", propertyId: "p" }
        const decoded = yield* Schema.decodeUnknownEffect(operation)(input)
        assert.strictEqual(decoded.name, input.name.trim())
        assert.isTrue(Exit.isFailure(yield* Schema.decodeUnknownEffect(operation)({ ...input, name: " \t " }).pipe(Effect.exit)))
      }
    }))

  it.effect("creates every kind, warns on Unicode duplicate names, and preserves identity through settings", () =>
    Effect.gen(function*() {
      const lake = yield* Lake
      const target = yield* lake.createType({ name: "Target" })
      const first = (yield* lake.createProperty({ name: "ς", valueKind: "text", cardinality: "one" })).property
      const duplicate = yield* lake.createProperty({ name: "σ", valueKind: "number", cardinality: "many" })
      assert.deepStrictEqual(duplicate.warnings[0]?.duplicates, [first.id])
      assert.strictEqual(duplicate.warnings[0]?.code, "DuplicatePropertyName")
      yield* lake.createProperty({ name: "date", valueKind: "date", cardinality: "one" })
      yield* lake.createProperty({ name: "select", valueKind: "select", cardinality: "one" })
      const reference = (yield* lake.createProperty({ name: "link", valueKind: "reference", cardinality: "one" })).property
      assert.strictEqual(reference.targetTypeId, null)
      const renamed = yield* lake.renameProperty({ id: reference.id, name: "ς" })
      assert.strictEqual(renamed.property.id, reference.id)
      assert.lengthOf(renamed.warnings, 1)
      yield* lake.setReferenceTargetType({ id: reference.id, targetTypeId: target.id })
      yield* lake.setPropertyCardinality({ id: reference.id, cardinality: "many" })
      yield* lake.setPropertyCardinality({ id: reference.id, cardinality: "one" })
      const cleared = yield* lake.setReferenceTargetType({ id: reference.id, targetTypeId: null })
      assert.deepStrictEqual(cleared.property, { ...reference, name: "ς" })
      const before = yield* changeLog
      yield* lake.renameProperty({ id: reference.id, name: "ς" })
      yield* lake.setPropertyCardinality({ id: reference.id, cardinality: "one" })
      yield* lake.setReferenceTargetType({ id: reference.id, targetTypeId: null })
      yield* lake.getSchema
      assert.deepStrictEqual(yield* changeLog, before)
      assert.strictEqual((yield* lake.setReferenceTargetType({ id: first.id, targetTypeId: null }).pipe(Effect.flip))._tag, "InvalidPropertySetting")
      assert.strictEqual((yield* lake.createProperty({ name: "bad", valueKind: "text", cardinality: "one", targetTypeId: target.id }).pipe(Effect.flip))._tag, "InvalidPropertySetting")
      assert.deepStrictEqual(yield* changeLog, before)
      const snapshot = yield* lake.getSchema
      assert.lengthOf(snapshot.properties, 5)
      assert.lengthOf(snapshot.warnings, 3)
      assert.deepStrictEqual(snapshot.properties, (yield* lake.getSchema).properties)
      assert.deepStrictEqual(before.map((row) => row.operation), [
        "create_type", "create_property", "create_property", "create_property", "create_property",
        "create_property", "rename_property", "set_reference_target_type", "set_property_cardinality",
        "set_property_cardinality", "set_reference_target_type"
      ])
    }).pipe(asWebApp, Effect.provide(fresh)))

  it.effect("keeps option IDs and creation order, scopes Unicode uniqueness to a select, and logs no-ops nowhere", () =>
    Effect.gen(function*() {
      const lake = yield* Lake
      const a = (yield* lake.createProperty({ name: "a", valueKind: "select", cardinality: "one" })).property
      const b = (yield* lake.createProperty({ name: "b", valueKind: "select", cardinality: "many" })).property
      const text = (yield* lake.createProperty({ name: "t", valueKind: "text", cardinality: "one" })).property
      const one = yield* lake.addOption({ propertyId: a.id, name: "ς" })
      const two = yield* lake.addOption({ propertyId: a.id, name: "second" })
      assert.match(one.id, /^[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/)
      yield* lake.addOption({ propertyId: b.id, name: "σ" })
      const before = yield* changeLog
      const collision = yield* lake.addOption({ propertyId: a.id, name: "σ" }).pipe(Effect.flip)
      assert.strictEqual(collision._tag, "OptionNameTaken")
      assert.strictEqual((yield* lake.renameOption({ id: two.id, name: "σ" }).pipe(Effect.flip))._tag, "OptionNameTaken")
      assert.strictEqual((yield* lake.addOption({ propertyId: text.id, name: "bad" }).pipe(Effect.flip))._tag, "InvalidPropertySetting")
      yield* lake.renameOption({ id: one.id, name: one.name })
      assert.deepStrictEqual(yield* changeLog, before)
      const renamed = yield* lake.renameOption({ id: one.id, name: "renamed" })
      assert.deepStrictEqual(renamed, { ...one, name: "renamed" })
      const options = (yield* lake.getSchema).options.filter((option) => option.propertyId === a.id)
      assert.deepStrictEqual(options, [renamed, two])
      const renamedProperty = yield* lake.renameProperty({ id: a.id, name: "changed property" })
      assert.strictEqual(renamedProperty.property.id, a.id)
      assert.deepStrictEqual((yield* lake.getSchema).options.filter((option) => option.propertyId === a.id), [renamed, two])
    }).pipe(asWebApp, Effect.provide(fresh)))

  for (const descendantFirst of [false, true]) {
    it.effect(`resolves three levels with all redundant sources, descendant first=${descendantFirst}`, () =>
      Effect.gen(function*() {
        const lake = yield* Lake
        const root = yield* lake.createType({ name: "root" })
        const middle = yield* lake.createType({ name: "middle", parentId: root.id })
        const leaf = yield* lake.createType({ name: "leaf", parentId: middle.id })
        const p = (yield* lake.createProperty({ name: "same", valueKind: "text", cardinality: "one" })).property
        const q = (yield* lake.createProperty({ name: "same", valueKind: "text", cardinality: "one" })).property
        for (const type of descendantFirst ? [leaf, middle, root] : [root, middle, leaf]) {
          assert.isTrue((yield* lake.attachProperty({ typeId: type.id, propertyId: p.id })).changed)
        }
        yield* lake.attachProperty({ typeId: middle.id, propertyId: q.id })
        const fields = (yield* lake.getSchema).effectiveProperties.filter((field) => field.typeId === leaf.id)
        assert.deepStrictEqual(fields, [
          { typeId: leaf.id, propertyId: p.id, sources: [root.id, middle.id, leaf.id] },
          { typeId: leaf.id, propertyId: q.id, sources: [middle.id] }
        ])
        const before = yield* changeLog
        assert.isFalse((yield* lake.attachProperty({ typeId: leaf.id, propertyId: p.id })).changed)
        assert.isFalse((yield* lake.detachProperty({ typeId: root.id, propertyId: q.id })).changed)
        assert.deepStrictEqual(yield* changeLog, before)
        assert.deepStrictEqual(yield* lake.detachProperty({ typeId: leaf.id, propertyId: p.id }),
          { typeId: leaf.id, propertyId: p.id, changed: true, direct: false, sources: [root.id, middle.id] })
        yield* lake.detachProperty({ typeId: middle.id, propertyId: p.id })
        assert.deepStrictEqual((yield* lake.detachProperty({ typeId: leaf.id, propertyId: p.id })).sources, [root.id])
        yield* lake.detachProperty({ typeId: root.id, propertyId: p.id })
        assert.deepStrictEqual((yield* lake.getSchema).effectiveProperties.filter((field) => field.propertyId === p.id), [])
      }).pipe(asWebApp, Effect.provide(fresh)))
  }

  it.effect("validates exact permutations atomically, restores order, and appends after detach", () =>
    Effect.gen(function*() {
      const lake = yield* Lake
      const sql = yield* SqlClient.SqlClient
      const type = yield* lake.createType({ name: "type" })
      const ids: Array<PropertyId> = []
      for (const name of ["z", "a", "m"]) {
        const { property } = yield* lake.createProperty({ name, valueKind: "text", cardinality: "one" })
        ids.push(property.id)
        yield* lake.attachProperty({ typeId: type.id, propertyId: property.id })
      }
      const before = yield* lake.getSchema
      const logs = yield* changeLog
      const [a, b, c] = ids
      if (a === undefined || b === undefined || c === undefined) return yield* Effect.die("Expected three test properties")
      for (const propertyIds of [ids.slice(1), [...ids, PropertyId.make("extra")], [a, b, b], [a, b, PropertyId.make("extra")]]) {
        assert.strictEqual((yield* lake.reorderTypeProperties({ typeId: type.id, propertyIds }).pipe(Effect.flip))._tag, "InvalidPropertyOrder")
        assert.deepStrictEqual(yield* lake.getSchema, before)
        assert.deepStrictEqual(yield* changeLog, logs)
      }
      assert.isFalse((yield* lake.reorderTypeProperties({ typeId: type.id, propertyIds: ids })).changed)
      const reversed = [...ids].reverse()
      assert.isTrue((yield* lake.reorderTypeProperties({ typeId: type.id, propertyIds: reversed })).changed)
      const rows = yield* sql<{ before: string; after: string }>`SELECT before, after FROM change_log WHERE operation = 'reorder_type_properties'`
      assert.deepStrictEqual(rows.map((row) => [JSON.parse(row.before), JSON.parse(row.after)]), [[ids, reversed]])
      yield* lake.reorderTypeProperties({ typeId: type.id, propertyIds: ids })
      assert.deepStrictEqual((yield* lake.getSchema).attachments.map((item) => item.propertyId), ids)
      yield* lake.detachProperty({ typeId: type.id, propertyId: a })
      yield* lake.attachProperty({ typeId: type.id, propertyId: a })
      assert.deepStrictEqual((yield* lake.getSchema).attachments.map((item) => item.propertyId), [b, c, a])
      yield* lake.reorderTypeProperties({ typeId: type.id, propertyIds: ids })
      assert.deepStrictEqual((yield* lake.getSchema).attachments.map((item) => item.propertyId), ids)
    }).pipe(asWebApp, Effect.provide(fresh)))

  it.effect("missing-ID failures list existing records and preserve state and logs", () =>
    Effect.gen(function*() {
      const lake = yield* Lake
      const t = yield* lake.createType({ name: "type" })
      const { property } = yield* lake.createProperty({ name: "select", valueKind: "select", cardinality: "one" })
      const option = yield* lake.addOption({ propertyId: property.id, name: "option" })
      const snapshot = yield* lake.getSchema
      const logs = yield* changeLog
      const pError = yield* lake.renameProperty({ id: PropertyId.make("missing"), name: "x" }).pipe(Effect.flip)
      assert.deepStrictEqual(pError.existing, [property])
      assert.include(pError.message, property.id)
      const oError = yield* lake.renameOption({ id: OptionId.make("missing"), name: "x" }).pipe(Effect.flip)
      if (oError._tag === "OptionNotFound") {
        assert.deepStrictEqual(oError.existing, [option])
        assert.include(oError.message, option.id)
      }
      const tError = yield* lake.createProperty({ name: "bad", valueKind: "reference", cardinality: "one", targetTypeId: TypeId.make("missing") }).pipe(Effect.flip)
      if (tError._tag === "TypeNotFound") {
        assert.deepStrictEqual(tError.existing, [t])
        assert.include(tError.message, t.id)
      }
      assert.deepStrictEqual(yield* lake.getSchema, snapshot)
      assert.deepStrictEqual(yield* changeLog, logs)
    }).pipe(asWebApp, Effect.provide(fresh)))

  it.effect("enforces storage ownership, kind, foreign-key and position constraints", () =>
    Effect.gen(function*() {
      const lake = yield* Lake
      const sql = yield* SqlClient.SqlClient
      const type = yield* lake.createType({ name: "type" })
      const select = (yield* lake.createProperty({ name: "select", valueKind: "select", cardinality: "one" })).property
      const text = (yield* lake.createProperty({ name: "text", valueKind: "text", cardinality: "one" })).property
      const option = yield* lake.addOption({ propertyId: select.id, name: "option" })
      yield* lake.attachProperty({ typeId: type.id, propertyId: select.id })
      const snapshot = yield* lake.getSchema
      for (const write of [
        sql`UPDATE properties SET value_kind = 'number' WHERE id = ${text.id}`,
        sql`UPDATE properties SET target_type_id = ${type.id} WHERE id = ${text.id}`,
        sql`UPDATE properties SET cardinality = 'invalid' WHERE id = ${text.id}`,
        sql`UPDATE property_options SET property_id = ${text.id} WHERE id = ${option.id}`,
        sql`UPDATE property_options SET position = -1 WHERE id = ${option.id}`,
        sql`INSERT INTO property_options (id, property_id, name, name_key, position) VALUES ('bad', ${text.id}, 'x', 'x', 0)`,
        sql`INSERT INTO property_options (id, property_id, name, name_key, position) VALUES ('bad', ${select.id}, 'OPTION', 'option', 1)`,
        sql`INSERT INTO type_properties (type_id, property_id, position) VALUES (${type.id}, ${text.id}, 0)`,
        sql`INSERT INTO type_properties (type_id, property_id, position) VALUES (${type.id}, 'missing', 1)`
      ]) {
        assert.isTrue(Exit.isFailure(yield* write.pipe(Effect.exit)))
        assert.deepStrictEqual(yield* lake.getSchema, snapshot)
      }
    }).pipe(asWebApp, Effect.provide(fresh)))

  it.effect("rolls back every write when inserting its log fails, preserving caller metadata on successful writes", () =>
    Effect.gen(function*() {
      const lake = yield* Lake
      const sql = yield* SqlClient.SqlClient
      const type = yield* lake.createType({ name: "type" })
      const { property } = yield* lake.createProperty({ name: "select", valueKind: "select", cardinality: "one" })
      const ref = (yield* lake.createProperty({ name: "ref", valueKind: "reference", cardinality: "one" })).property
      const option = yield* lake.addOption({ propertyId: property.id, name: "option" })
      yield* lake.attachProperty({ typeId: type.id, propertyId: property.id })
      yield* lake.attachProperty({ typeId: type.id, propertyId: ref.id })
      const snapshot = yield* lake.getSchema
      const logs = yield* changeLog
      assert.isTrue(logs.every((row) => row.channel === "mcp" && row.clientName === "test-client"))
      yield* sql`CREATE TRIGGER refuse_log BEFORE INSERT ON change_log BEGIN SELECT RAISE(ABORT, 'test log failure'); END`
      const writes: ReadonlyArray<Effect.Effect<unknown, Error, Caller>> = [
        lake.createProperty({ name: "new", valueKind: "text", cardinality: "one" }),
        lake.renameProperty({ id: property.id, name: "renamed" }),
        lake.setPropertyCardinality({ id: property.id, cardinality: "many" }),
        lake.setReferenceTargetType({ id: ref.id, targetTypeId: type.id }),
        lake.addOption({ propertyId: property.id, name: "new" }),
        lake.renameOption({ id: option.id, name: "renamed" }),
        lake.detachProperty({ typeId: type.id, propertyId: property.id }),
        lake.reorderTypeProperties({ typeId: type.id, propertyIds: [ref.id, property.id] })
      ]
      for (const write of writes) {
        assert.isTrue(Exit.isFailure(yield* write.pipe(Effect.exit)))
        assert.deepStrictEqual(yield* lake.getSchema, snapshot)
        assert.deepStrictEqual(yield* changeLog, logs)
      }
      yield* sql`DROP TRIGGER refuse_log`
      yield* lake.detachProperty({ typeId: type.id, propertyId: ref.id })
      const detached = yield* lake.getSchema
      yield* sql`CREATE TRIGGER refuse_log BEFORE INSERT ON change_log BEGIN SELECT RAISE(ABORT, 'test log failure'); END`
      assert.isTrue(Exit.isFailure(yield* lake.attachProperty({ typeId: type.id, propertyId: ref.id }).pipe(Effect.exit)))
      assert.deepStrictEqual(yield* lake.getSchema, detached)
    }).pipe(Effect.provideService(Caller, { channel: "mcp", client: "test-client" }), Effect.provide(fresh)))

  it.effect("persists the complete schema and log through file close and reopen", () =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const path = yield* Path.Path
      const file = path.join(yield* fs.makeTempDirectoryScoped(), "properties.sqlite")
      const created = yield* Effect.gen(function*() {
        const lake = yield* Lake
        const t = yield* lake.createType({ name: "type" })
        const p = (yield* lake.createProperty({ name: "p", valueKind: "select", cardinality: "many" })).property
        yield* lake.addOption({ propertyId: p.id, name: "one" })
        yield* lake.attachProperty({ typeId: t.id, propertyId: p.id })
        yield* lake.createProperty({ name: "P", valueKind: "reference", cardinality: "one", targetTypeId: t.id })
        return { snapshot: yield* lake.getSchema, logs: yield* changeLog }
      }).pipe(asWebApp, Effect.provide(lakeAt(file)))
      const reopened = yield* Effect.gen(function*() {
        const lake = yield* Lake
        return { snapshot: yield* lake.getSchema, logs: yield* changeLog }
      }).pipe(Effect.provide(lakeAt(file)))
      assert.deepStrictEqual(reopened, created)
    }).pipe(Effect.scoped, Effect.provide(NodeServices.layer)))
})
