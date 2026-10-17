// The demo export: the Knowledge Lake as text, so that two runs can be compared
// with `diff` (see the milestone "Knowledge Lake core").
//
// IDs and timestamps differ between runs. The export replaces every ID with a key
// built from the item's kind and name (`type:books`), leaves timestamps out, and
// sorts everything. It leaves the change log out too: one demo run writes it
// through the web app and the other over MCP, so it differs by design.
import { Type } from "@knowledge-os/domain/Type"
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
const byKey = (a: { readonly key: string }, b: { readonly key: string }) => a.key < b.key ? -1 : a.key > b.key ? 1 : 0

const decodeTypes = Schema.decodeUnknownEffect(Schema.Array(Type))

export const exportLake = Effect.gen(function*() {
  const sql = yield* SqlClient.SqlClient
  const types = yield* sql`SELECT id, name, parent_id AS parentId FROM types`.pipe(Effect.flatMap(decodeTypes))
  const keys = yield* assignKeys(types.map((type) => ({ id: type.id, kind: "type", name: type.name })))
  // Foreign keys guarantee that every referenced ID exists. If one ever doesn't,
  // the marker shows up in the diff instead of passing silently.
  const key = (id: string) => keys.get(id) ?? `unknown:${id}`
  const document = {
    types: types
      .map((type) => ({ key: key(type.id), name: type.name, parent: type.parentId === null ? null : key(type.parentId) }))
      .sort(byKey)
  }
  return `${JSON.stringify(document, null, 2)}\n`
}).pipe(Effect.withSpan("exportLake"))
