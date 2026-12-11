// Writes an invented world (inventedWorld.ts) into the in-memory Lake, through the Lake's own
// operations. The only test helper of the graph view: only `*.test.ts` files import it, and no page
// does (SPEC-098, AC-13).
import { Objects, Properties, Types, Values } from "@knowledge-os/lake/operations"
import { SystemTypeId } from "@knowledge-os/lake/SystemObjects"
import { Effect } from "effect"
import type { World, WorldOp } from "./inventedWorld.ts"

export type Ids = Map<string, string>

const applyOp = (ids: Ids, op: WorldOp) =>
  Effect.gen(function*() {
    const id = (key: string) => {
      const found = ids.get(key)
      if (found === undefined) throw new Error(`The world has no ${key} yet`)
      return found
    }
    switch (op.op) {
      case "type": {
        const type = yield* Types.create({ name: op.name, ...(op.parent === null ? {} : { supertypeId: id(op.parent) }) })
        ids.set(op.key, type.id)
        return
      }
      case "property": {
        const expectedTypeIds = op.kind === "numbers"
          ? [SystemTypeId.number]
          : op.kind === "dates"
          ? [SystemTypeId.date]
          : op.kind === "texts"
          ? [SystemTypeId.text]
          : op.expected === null
          ? []
          : [id(op.expected)]
        const made = yield* Properties.create({ id: id(op.holder), name: op.name, expectedTypeIds })
        ids.set(op.key, made.property.id)
        ids.set(`${op.key}~`, made.partner.id)
        return
      }
      case "object": {
        const object = yield* Objects.create({ name: op.name, typeId: id(op.type) })
        ids.set(op.key, object.id)
        return
      }
      case "value": {
        const value = op.value
        yield* Values.add({
          id: id(op.holder),
          propertyId: id(op.property),
          value: "ref" in value
            ? { objectId: id(value.ref) }
            : "date" in value
            ? { date: value.date }
            : "number" in value
            ? { number: value.number }
            : { text: value.text, formatId: SystemTypeId.plaintext }
        })
      }
    }
  })

// Writes the whole world; returns the IDs by key.
export const writeWorld = (world: World) =>
  Effect.gen(function*() {
    const ids: Ids = new Map()
    for (const stage of world.stages) for (const op of stage) yield* applyOp(ids, op)
    return ids
  })
