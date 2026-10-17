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

const decodeTypes = Schema.decodeUnknownEffect(Schema.Array(Type))

const tag = (type: Type) => `#${type.name} (${type.id})`
const listTypes = (types: ReadonlyArray<Type>) =>
  types.length === 0 ? "There are no types yet." : `Existing types: ${types.map(tag).join(", ")}.`

export class Lake extends Context.Service<Lake, {
  createType(input: CreateTypeInput): Effect.Effect<Type, TypeNameTaken | TypeNotFound, Caller>
  renameType(input: RenameTypeInput): Effect.Effect<Type, TypeNameTaken | TypeNotFound, Caller>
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

      const getSchema = selectTypes.pipe(
        Effect.map((types) => ({ types })),
        Effect.orDie,
        Effect.withSpan("Lake.getSchema")
      )

      return Lake.of({ createType, renameType, getSchema })
    })
  )
}
