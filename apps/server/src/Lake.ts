// The operations on the Knowledge Lake. The HTTP API and the MCP tools both call
// this service, so an operation has the same effect whichever channel calls it.
import { TypeNameTaken, TypeNotFound } from "@knowledge-os/domain/Errors"
import {
  CreateType,
  type CreateTypeInput,
  RenameType,
  type RenameTypeInput,
  type SchemaSnapshot
} from "@knowledge-os/domain/Operations"
import { nameKey, Type, TypeId } from "@knowledge-os/domain/Type"
import { Context, Crypto, DateTime, Effect, Layer, Schema } from "effect"
import { SqlClient } from "effect/sql"
import { Caller } from "./Caller.ts"
import * as Operations from "@knowledge-os/domain/Operations"
import {
  AttachmentResult, duplicateNameWarnings, OptionId, Property, PropertyAttachment,
  PropertyId, PropertyResult, ReorderResult, resolveTypeProperties, SelectOption
} from "@knowledge-os/domain/Property"
import {
  InvalidPropertyOrder, InvalidPropertySetting, OptionNameTaken, OptionNotFound, PropertyNotFound
} from "@knowledge-os/domain/Errors"

const decodeTypes = Schema.decodeUnknownEffect(Schema.Array(Type))

const tag = (type: Type) => `#${type.name} (${type.id})`
const listTypes = (types: ReadonlyArray<Type>) =>
  types.length === 0 ? "There are no types yet." : `Existing types: ${types.map(tag).join(", ")}.`

export class Lake extends Context.Service<Lake, {
  createType(input: CreateTypeInput): Effect.Effect<Type, TypeNameTaken | TypeNotFound, Caller>
  renameType(input: RenameTypeInput): Effect.Effect<Type, TypeNameTaken | TypeNotFound, Caller>
  createProperty(input: Operations.CreatePropertyInput): Effect.Effect<PropertyResult, TypeNotFound | InvalidPropertySetting, Caller>
  renameProperty(input: Operations.RenamePropertyInput): Effect.Effect<PropertyResult, PropertyNotFound, Caller>
  setPropertyCardinality(input: Operations.SetPropertyCardinalityInput): Effect.Effect<PropertyResult, PropertyNotFound, Caller>
  setReferenceTargetType(input: Operations.SetReferenceTargetTypeInput): Effect.Effect<PropertyResult, PropertyNotFound | TypeNotFound | InvalidPropertySetting, Caller>
  addOption(input: Operations.AddOptionInput): Effect.Effect<SelectOption, PropertyNotFound | InvalidPropertySetting | OptionNameTaken, Caller>
  renameOption(input: Operations.RenameOptionInput): Effect.Effect<SelectOption, OptionNotFound | OptionNameTaken, Caller>
  attachProperty(input: Operations.AttachPropertyInput): Effect.Effect<AttachmentResult, TypeNotFound | PropertyNotFound, Caller>
  detachProperty(input: Operations.DetachPropertyInput): Effect.Effect<AttachmentResult, TypeNotFound | PropertyNotFound, Caller>
  reorderTypeProperties(input: Operations.ReorderTypePropertiesInput): Effect.Effect<ReorderResult, TypeNotFound | InvalidPropertyOrder, Caller>
  readonly getSchema: Effect.Effect<SchemaSnapshot>
}>()("knowledge-os/server/Lake") {
  static readonly layerNoDeps = Layer.effect(
    Lake,
    Effect.gen(function*() {
      const sql = yield* SqlClient.SqlClient
      const crypto = yield* Crypto.Crypto

      const selectTypes = sql`SELECT id, name, parent_id AS parentId FROM types ORDER BY name_key`.pipe(
        Effect.flatMap(decodeTypes)
      )

      const requireType = Effect.fnUntraced(function*(id: string) {
        const types = yield* selectTypes
        const found = types.find((type) => type.id === id)
        if (found === undefined) {
          return yield* new TypeNotFound({
            message: `No type has the ID ${id}. ${listTypes(types)}`,
            id,
            existing: types
          })
        }
        return found
      })

      const requireNameFree = Effect.fnUntraced(function*(name: string, self: TypeId | null) {
        const key = nameKey(name)
        const types = yield* selectTypes
        const existing = types.find((type) => nameKey(type.name) === key && type.id !== self)
        if (existing !== undefined) {
          return yield* new TypeNameTaken({
            message: `The name "${name}" is taken, ignoring case, by ${tag(existing)}.`,
            name,
            existing
          })
        }
      })

      // Writes one change-log row. Call it inside the operation's transaction.
      const logChange = Effect.fnUntraced(function*(change: {
        readonly operation: string
        readonly input: unknown
        readonly before: unknown
        readonly after: unknown
        readonly affectedIds: ReadonlyArray<string>
      }) {
        const caller = yield* Caller
        const at = DateTime.formatIso(yield* DateTime.now)
        const json = (value: unknown) => value === null ? null : JSON.stringify(value)
        yield* sql`
          INSERT INTO change_log (operation, input, before, after, affected_ids, channel, client_name, at)
          VALUES (${change.operation}, ${JSON.stringify(change.input)}, ${json(change.before)},
            ${json(change.after)}, ${JSON.stringify(change.affectedIds)}, ${caller.channel}, ${caller.client}, ${at})
        `
      })

      const createType = Effect.fn("Lake.createType")(
        function*(input: CreateTypeInput) {
          yield* requireNameFree(input.name, null)
          const parentId = input.parentId ?? null
          if (parentId !== null) {
            yield* requireType(parentId)
          }
          const id = TypeId.make(yield* crypto.randomUUIDv7())
          const type: Type = { id, name: input.name, parentId }
          yield* sql`
            INSERT INTO types (id, name, name_key, parent_id)
            VALUES (${id}, ${type.name}, ${nameKey(type.name)}, ${parentId})
          `
          yield* logChange({ operation: CreateType.name, input, before: null, after: type, affectedIds: [id] })
          return type
        },
        sql.withTransaction,
        Effect.catchTags({ SqlError: Effect.die, SchemaError: Effect.die, PlatformError: Effect.die })
      )

      const renameType = Effect.fn("Lake.renameType")(
        function*(input: RenameTypeInput) {
          const before = yield* requireType(input.id)
          // The same name changes nothing, so there is nothing to log.
          if (input.name === before.name) {
            return before
          }
          yield* requireNameFree(input.name, input.id)
          const after: Type = { ...before, name: input.name }
          yield* sql`UPDATE types SET name = ${after.name}, name_key = ${nameKey(after.name)} WHERE id = ${after.id}`
          yield* logChange({ operation: RenameType.name, input, before, after, affectedIds: [after.id] })
          return after
        },
        sql.withTransaction,
        Effect.catchTags({ SqlError: Effect.die, SchemaError: Effect.die })
      )

      const selectProperties = sql`
        SELECT id, name, value_kind AS valueKind, cardinality, target_type_id AS targetTypeId
        FROM properties ORDER BY name_key, name, catalog_order
      `.pipe(Effect.flatMap(Schema.decodeUnknownEffect(Schema.Array(Property))))
      const selectOptions = sql`
        SELECT o.id, o.property_id AS propertyId, o.name, o.position
        FROM property_options o JOIN properties p ON p.id = o.property_id
        ORDER BY p.name_key, p.name, p.catalog_order, o.position
      `.pipe(Effect.flatMap(Schema.decodeUnknownEffect(Schema.Array(SelectOption))))
      const selectAttachments = sql`
        SELECT a.type_id AS typeId, a.property_id AS propertyId, a.position
        FROM type_properties a JOIN types t ON t.id = a.type_id
        ORDER BY t.name_key, t.name, a.position
      `.pipe(Effect.flatMap(Schema.decodeUnknownEffect(Schema.Array(PropertyAttachment))))

      const requireProperty = Effect.fnUntraced(function*(id: string) {
        const existing = yield* selectProperties
        const found = existing.find((property) => property.id === id)
        if (found === undefined) {
          return yield* new PropertyNotFound({
            id, existing,
            message: `No property has the ID ${id}. Existing properties: ${
              existing.map((property) => `${JSON.stringify(property.name)} (${property.id})`).join(", ") || "none"
            }.`
          })
        }
        return found
      })
      const propertyResult = Effect.fnUntraced(function*(property: Property): Effect.fn.Return<PropertyResult, Schema.SchemaError | import("effect/sql/SqlError").SqlError> {
        return { property, warnings: duplicateNameWarnings(yield* selectProperties, property) }
      })
      const requireOptionNameFree = Effect.fnUntraced(function*(propertyId: PropertyId, name: string, self: OptionId | null) {
        const options = yield* selectOptions
        const existing = options.find((option) =>
          option.propertyId === propertyId && option.id !== self && nameKey(option.name) === nameKey(name))
        if (existing !== undefined) {
          return yield* new OptionNameTaken({
            name, existing,
            message: `The option name ${JSON.stringify(name)} is taken, ignoring case, by ${JSON.stringify(existing.name)} (${existing.id}) in property ${propertyId}.`
          })
        }
      })

      const createProperty = Effect.fn("Lake.createProperty")(
        function*(input: Operations.CreatePropertyInput) {
          const targetTypeId = input.targetTypeId ?? null
          if (input.valueKind !== "reference" && targetTypeId !== null) {
            return yield* new InvalidPropertySetting({ message: "Only reference properties accept a target type." })
          }
          if (targetTypeId !== null) yield* requireType(targetTypeId)
          const property: Property = { id: PropertyId.make(yield* crypto.randomUUIDv7()),
            name: input.name, valueKind: input.valueKind, cardinality: input.cardinality, targetTypeId }
          yield* sql`
            INSERT INTO properties (id, name, name_key, value_kind, cardinality, target_type_id, catalog_order)
            SELECT ${property.id}, ${property.name}, ${nameKey(property.name)}, ${property.valueKind},
              ${property.cardinality}, ${property.targetTypeId}, coalesce(max(catalog_order) + 1, 0) FROM properties
          `
          yield* logChange({ operation: Operations.CreateProperty.name, input, before: null, after: property, affectedIds: [property.id] })
          return yield* propertyResult(property)
        },
        sql.withTransaction,
        Effect.catchTags({ SqlError: Effect.die, SchemaError: Effect.die, PlatformError: Effect.die })
      )
      const renameProperty = Effect.fn("Lake.renameProperty")(
        function*(input: Operations.RenamePropertyInput) {
          const before = yield* requireProperty(input.id)
          const after: Property = { ...before, name: input.name }
          if (before.name !== after.name) {
            yield* sql`UPDATE properties SET name = ${after.name}, name_key = ${nameKey(after.name)} WHERE id = ${after.id}`
            yield* logChange({ operation: Operations.RenameProperty.name, input, before, after, affectedIds: [after.id] })
          }
          return yield* propertyResult(after)
        },
        sql.withTransaction,
        Effect.catchTags({ SqlError: Effect.die, SchemaError: Effect.die })
      )
      const setPropertyCardinality = Effect.fn("Lake.setPropertyCardinality")(
        function*(input: Operations.SetPropertyCardinalityInput) {
          const before = yield* requireProperty(input.id)
          const after: Property = { ...before, cardinality: input.cardinality }
          if (before.cardinality !== after.cardinality) {
            yield* sql`UPDATE properties SET cardinality = ${after.cardinality} WHERE id = ${after.id}`
            yield* logChange({ operation: Operations.SetPropertyCardinality.name, input, before, after, affectedIds: [after.id] })
          }
          return yield* propertyResult(after)
        },
        sql.withTransaction,
        Effect.catchTags({ SqlError: Effect.die, SchemaError: Effect.die })
      )
      const setReferenceTargetType = Effect.fn("Lake.setReferenceTargetType")(
        function*(input: Operations.SetReferenceTargetTypeInput) {
          const before = yield* requireProperty(input.id)
          if (before.valueKind !== "reference") {
            return yield* new InvalidPropertySetting({ message: `Property ${before.id} has kind ${before.valueKind}; only reference properties accept a target type.` })
          }
          if (input.targetTypeId !== null) yield* requireType(input.targetTypeId)
          const after: Property = { ...before, targetTypeId: input.targetTypeId }
          if (before.targetTypeId !== after.targetTypeId) {
            yield* sql`UPDATE properties SET target_type_id = ${after.targetTypeId} WHERE id = ${after.id}`
            yield* logChange({ operation: Operations.SetReferenceTargetType.name, input, before, after, affectedIds: [after.id] })
          }
          return yield* propertyResult(after)
        },
        sql.withTransaction,
        Effect.catchTags({ SqlError: Effect.die, SchemaError: Effect.die })
      )
      const addOption = Effect.fn("Lake.addOption")(
        function*(input: Operations.AddOptionInput) {
          const property = yield* requireProperty(input.propertyId)
          if (property.valueKind !== "select") {
            return yield* new InvalidPropertySetting({ message: `Property ${property.id} has kind ${property.valueKind}; only select properties have options.` })
          }
          yield* requireOptionNameFree(input.propertyId, input.name, null)
          const siblings = (yield* selectOptions).filter((option) => option.propertyId === input.propertyId)
          const option: SelectOption = { id: OptionId.make(yield* crypto.randomUUIDv7()), propertyId: input.propertyId,
            name: input.name, position: siblings.reduce((next, item) => Math.max(next, item.position + 1), 0) }
          yield* sql`
            INSERT INTO property_options (id, property_id, name, name_key, position)
            VALUES (${option.id}, ${option.propertyId}, ${option.name}, ${nameKey(option.name)}, ${option.position})
          `
          yield* logChange({ operation: Operations.AddOption.name, input, before: null, after: option, affectedIds: [option.propertyId, option.id] })
          return option
        },
        sql.withTransaction,
        Effect.catchTags({ SqlError: Effect.die, SchemaError: Effect.die, PlatformError: Effect.die })
      )
      const renameOption = Effect.fn("Lake.renameOption")(
        function*(input: Operations.RenameOptionInput) {
          const existing = yield* selectOptions
          const before = existing.find((option) => option.id === input.id)
          if (before === undefined) {
            return yield* new OptionNotFound({ id: input.id, existing,
              message: `No option has the ID ${input.id}. Existing options: ${
                existing.map((option) => `${JSON.stringify(option.name)} (${option.id}, property ${option.propertyId})`).join(", ") || "none"
              }.` })
          }
          if (before.name === input.name) return before
          yield* requireOptionNameFree(before.propertyId, input.name, before.id)
          const after: SelectOption = { ...before, name: input.name }
          yield* sql`UPDATE property_options SET name = ${after.name}, name_key = ${nameKey(after.name)} WHERE id = ${after.id}`
          yield* logChange({ operation: Operations.RenameOption.name, input, before, after, affectedIds: [after.propertyId, after.id] })
          return after
        },
        sql.withTransaction,
        Effect.catchTags({ SqlError: Effect.die, SchemaError: Effect.die })
      )
      const attachmentResult = Effect.fnUntraced(function*(input: Operations.AttachPropertyInput, changed: boolean): Effect.fn.Return<AttachmentResult, Schema.SchemaError | import("effect/sql/SqlError").SqlError> {
        const attachments = yield* selectAttachments
        const effective = resolveTypeProperties(yield* selectTypes, attachments)
        return { ...input, changed,
          direct: attachments.some((item) => item.typeId === input.typeId && item.propertyId === input.propertyId),
          sources: effective.find((item) => item.typeId === input.typeId && item.propertyId === input.propertyId)?.sources ?? [] }
      })
      const attachProperty = Effect.fn("Lake.attachProperty")(
        function*(input: Operations.AttachPropertyInput) {
          yield* requireType(input.typeId)
          yield* requireProperty(input.propertyId)
          const direct = (yield* selectAttachments).filter((item) => item.typeId === input.typeId)
          const changed = !direct.some((item) => item.propertyId === input.propertyId)
          if (changed) {
            const after: PropertyAttachment = { ...input, position: direct.reduce((next, item) => Math.max(next, item.position + 1), 0) }
            yield* sql`INSERT INTO type_properties (type_id, property_id, position) VALUES (${after.typeId}, ${after.propertyId}, ${after.position})`
            yield* logChange({ operation: Operations.AttachProperty.name, input, before: null, after, affectedIds: [input.typeId, input.propertyId] })
          }
          return yield* attachmentResult(input, changed)
        },
        sql.withTransaction,
        Effect.catchTags({ SqlError: Effect.die, SchemaError: Effect.die })
      )
      const detachProperty = Effect.fn("Lake.detachProperty")(
        function*(input: Operations.DetachPropertyInput) {
          yield* requireType(input.typeId)
          yield* requireProperty(input.propertyId)
          const before = (yield* selectAttachments).find((item) => item.typeId === input.typeId && item.propertyId === input.propertyId)
          if (before !== undefined) {
            yield* sql`DELETE FROM type_properties WHERE type_id = ${input.typeId} AND property_id = ${input.propertyId}`
            yield* logChange({ operation: Operations.DetachProperty.name, input, before, after: null, affectedIds: [input.typeId, input.propertyId] })
          }
          return yield* attachmentResult(input, before !== undefined)
        },
        sql.withTransaction,
        Effect.catchTags({ SqlError: Effect.die, SchemaError: Effect.die })
      )
      const reorderTypeProperties = Effect.fn("Lake.reorderTypeProperties")(
        function*(input: Operations.ReorderTypePropertiesInput): Effect.fn.Return<ReorderResult, TypeNotFound | InvalidPropertyOrder | Schema.SchemaError | import("effect/sql/SqlError").SqlError, Caller> {
          yield* requireType(input.typeId)
          const direct = (yield* selectAttachments).filter((item) => item.typeId === input.typeId)
          const existing = direct.map((item) => item.propertyId)
          const requested = new Set(input.propertyIds)
          if (input.propertyIds.length !== existing.length || requested.size !== existing.length ||
            existing.some((id) => !requested.has(id))) {
            return yield* new InvalidPropertyOrder({ existing,
              message: `Supply every directly attached property ID exactly once. Existing order: ${existing.join(", ") || "none"}.` })
          }
          const changed = existing.some((id, index) => id !== input.propertyIds[index])
          if (changed) {
            // Move the current positions above the entire live range first, so
            // swaps respect uniqueness without deleting attachment rows.
            const offset = direct.reduce((next, item) => Math.max(next, item.position + 1), 0)
            yield* sql`UPDATE type_properties SET position = position + ${offset} WHERE type_id = ${input.typeId}`
            for (const [position, propertyId] of input.propertyIds.entries()) {
              yield* sql`UPDATE type_properties SET position = ${position} WHERE type_id = ${input.typeId} AND property_id = ${propertyId}`
            }
            yield* logChange({ operation: Operations.ReorderTypeProperties.name, input,
              before: existing, after: input.propertyIds, affectedIds: [input.typeId, ...input.propertyIds] })
          }
          return { ...input, changed }
        },
        sql.withTransaction,
        Effect.catchTags({ SqlError: Effect.die, SchemaError: Effect.die })
      )

      const getSchema = Effect.gen(function*() {
        const types = yield* selectTypes
        const properties = yield* selectProperties
        const options = yield* selectOptions
        const attachments = yield* selectAttachments
        return { types, properties, options, attachments,
          effectiveProperties: resolveTypeProperties(types, attachments),
          warnings: properties.flatMap((property) => duplicateNameWarnings(properties, property)) }
      }).pipe(
        sql.withTransaction,
        Effect.orDie,
        Effect.withSpan("Lake.getSchema")
      )

      return Lake.of({ createType, renameType, createProperty, renameProperty, setPropertyCardinality,
        setReferenceTargetType, addOption, renameOption, attachProperty, detachProperty, reorderTypeProperties, getSchema })
    })
  )
}
