// The demo export: the Knowledge Lake as text, so that two runs can be compared
// with `diff` (see the milestone "Knowledge Lake core").
//
// IDs and timestamps differ between runs. Types use name keys (`type:books`);
// properties are complete records, including duplicates, without identity keys.
// It leaves the change log out too: one demo run writes it
// through the web app and the other over MCP, so it differs by design.
import { Type } from "@knowledge-os/domain/Type"
import { Property, PropertyAttachment, SelectOption } from "@knowledge-os/domain/Property"
import { Effect, Schema } from "effect"
import { SqlClient } from "effect/sql"

export class ExportKeyCollision extends Schema.TaggedError<ExportKeyCollision>()("ExportKeyCollision", {
  message: Schema.String,
  key: Schema.String,
  ids: Schema.Array(Schema.String)
}) {}

export interface Keyed {
  readonly id: string
  readonly kind: string
  readonly name: string
}

// Maps each ID to its key. Two items with the same key would make the export
// ambiguous, so the export fails instead.
export const assignKeys = Effect.fnUntraced(function*(items: ReadonlyArray<Keyed>) {
  const keys = new Map<string, string>()
  const owners = new Map<string, string>()
  for (const item of items) {
    const key = `${item.kind}:${item.name}`
    const owner = owners.get(key)
    if (owner !== undefined) {
      return yield* new ExportKeyCollision({
        message: `Two items would get the export key "${key}": ${owner} and ${item.id}. Rename one and export again.`,
        key,
        ids: [owner, item.id]
      })
    }
    owners.set(key, item.id)
    keys.set(item.id, key)
  }
  return keys
})

// Code-point order, so the result doesn't depend on the machine's locale.
const compareText = (left: string, right: string) => {
  const a = Array.from(left, (character) => character.codePointAt(0) ?? 0)
  const b = Array.from(right, (character) => character.codePointAt(0) ?? 0)
  for (let index = 0; index < Math.min(a.length, b.length); index++) {
    const difference = (a[index] ?? 0) - (b[index] ?? 0)
    if (difference !== 0) return difference
  }
  return a.length - b.length
}
const byKey = (a: { readonly key: string }, b: { readonly key: string }) => compareText(a.key, b.key)

const decodeTypes = Schema.decodeUnknownEffect(Schema.Array(Type))
const decodeProperties = Schema.decodeUnknownEffect(Schema.Array(Property))
const decodeOptions = Schema.decodeUnknownEffect(Schema.Array(SelectOption))
const decodeAttachments = Schema.decodeUnknownEffect(Schema.Array(PropertyAttachment))

// Sort complete records, not names: duplicate names and duplicate records are valid.
const byRecord = (a: unknown, b: unknown) => {
  const left = JSON.stringify(a)
  const right = JSON.stringify(b)
  return compareText(left, right)
}

export const exportLake = Effect.gen(function*() {
  const sql = yield* SqlClient.SqlClient
  const { types, properties, options, attachments } = yield* sql.withTransaction(Effect.gen(function*() {
    const types = yield* sql`SELECT id, name, parent_id AS parentId FROM types`.pipe(Effect.flatMap(decodeTypes))
    const properties = yield* sql`
      SELECT id, name, value_kind AS valueKind, cardinality, target_type_id AS targetTypeId FROM properties
    `.pipe(Effect.flatMap(decodeProperties))
    const options = yield* sql`
      SELECT id, property_id AS propertyId, name, position FROM property_options ORDER BY position
    `.pipe(Effect.flatMap(decodeOptions))
    const attachments = yield* sql`
      SELECT type_id AS typeId, property_id AS propertyId, position FROM type_properties ORDER BY position
    `.pipe(Effect.flatMap(decodeAttachments))
    return { types, properties, options, attachments }
  }))
  const keys = yield* assignKeys(types.map((type) => ({ id: type.id, kind: "type", name: type.name })))
  // Foreign keys guarantee that every referenced ID exists. If one ever doesn't,
  // the marker shows up in the diff instead of passing silently.
  const key = (id: string) => keys.get(id) ?? `unknown:${id}`
  // Compact ranks count every live direct property of a type, not just properties
  // with a particular name. Persisted position gaps carry no schema meaning.
  const counts = new Map<string, number>()
  const ranked = attachments.map((attachment) => {
    const rank = counts.get(attachment.typeId) ?? 0
    counts.set(attachment.typeId, rank + 1)
    return { ...attachment, rank }
  })
  const document = {
    types: types
      .map((type) => ({ key: key(type.id), name: type.name, parent: type.parentId === null ? null : key(type.parentId) }))
      .sort(byKey),
    properties: properties.map((property) => ({
      name: property.name,
      valueKind: property.valueKind,
      cardinality: property.cardinality,
      ...(property.targetTypeId === null ? {} : { targetType: key(property.targetTypeId) }),
      options: options.filter((option) => option.propertyId === property.id).map((option) => option.name),
      attachments: ranked.filter((attachment) => attachment.propertyId === property.id)
        .map((attachment) => ({ type: key(attachment.typeId), rank: attachment.rank }))
        .sort(byRecord)
    })).sort(byRecord)
  }
  return `${JSON.stringify(document, null, 2)}\n`
}).pipe(Effect.withSpan("exportLake"))
