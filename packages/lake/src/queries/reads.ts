// Reads that refuse what isn't there, with a message that names it, for callers that answer an
// agent or a test rather than draw a page: MCP's read tools. The pages subscribe to the queries
// instead, which read what isn't there as undefined or empty.
import { Effect } from "effect"
import { ChangeRefused, ObjectNotFound } from "../Errors.ts"
import { LakeStore } from "../LakeStore.ts"
import { label } from "../operations/internal/checks.ts"
import * as Objects from "./objects.ts"
import { query } from "./query.ts"
import * as Types from "./types.ts"

// The object, the message that refuses it as a type, or undefined when there is none.
const typeCheck = query("typeCheck", (read, id: string) => {
  const found = read.find(id)
  if (found === undefined) return { found: false as const }
  return { found: true as const, object: found, notType: read.isType(found) ? undefined : label(read, found) }
})

const typeOrRefuse = Effect.fnUntraced(function*(typeId: string, what: string) {
  const store = yield* LakeStore
  const checked = store.run(typeCheck, typeId)
  if (!checked.found) return yield* ObjectNotFound.of(typeId)
  if (checked.notType !== undefined) {
    return yield* new ChangeRefused({ id: typeId, message: `${checked.notType} isn't a type, so it has no ${what}.` })
  }
  return checked.object
})

export const get = Effect.fn("Reads.get")(function*(id: string) {
  const store = yield* LakeStore
  const found = store.run(typeCheck, id)
  if (!found.found) return yield* ObjectNotFound.of(id)
  return found.object
})

export const elementsOf = Effect.fn("Reads.elementsOf")(function*(typeId: string) {
  yield* typeOrRefuse(typeId, "elements")
  const store = yield* LakeStore
  return store.run(Objects.elementsOf, typeId)
})

export const fieldsOf = Effect.fn("Reads.fieldsOf")(function*(typeId: string) {
  yield* typeOrRefuse(typeId, "fields")
  const store = yield* LakeStore
  return store.run(Types.fieldsOf, typeId)
})

export const valuesOf = Effect.fn("Reads.valuesOf")(function*(id: string) {
  const store = yield* LakeStore
  const values = store.run(Objects.valuesOf, id)
  if (values === undefined) return yield* ObjectNotFound.of(id)
  return values
})

// The object that is the file, and what the Lake has about the file now. A file whose first
// version hasn't arrived, which only a merge can leave so, is refused as having no bytes yet.
const fileCheck = query("fileCheck", (read, id: string) => {
  const object = read.find(id)
  if (object === undefined) return { found: false as const }
  return { found: true as const, object, facts: read.fileOf(id), label: label(read, object) }
})

export const file = Effect.fn("Reads.file")(function*(id: string) {
  const store = yield* LakeStore
  const checked = store.run(fileCheck, id)
  if (!checked.found) return yield* ObjectNotFound.of(id)
  if (checked.facts === undefined) {
    return yield* new ChangeRefused({ id, message: `${checked.label} isn't a file, so it has no bytes to read.` })
  }
  const version = checked.facts.version
  if (version === null) {
    return yield* new ChangeRefused({ id, message: `${checked.label} has no version yet, so it has no bytes to read.` })
  }
  return { object: checked.object, facts: checked.facts, version }
})
