// Gives a property one expected type in place of the ones it has, in one commit: a type that
// exists, a new type made at the top level, under `#thing`, or none, for any object
// (docs/model.md, "Expected type"). Values it already has stay.
import { Effect } from "effect"
import { draft, type Draft, type LakeService } from "../../Lake.ts"
import { TypeName } from "../../Name.ts"
import { SystemPropertyId, SystemRelationClassId, SystemTypeId } from "../../SystemObjects.ts"
import { decodeName, requireNotSystem, requireNotTrashed, requireProperty } from "../internal/checks.ts"
import { checkLink, linkEvents, type Pending } from "../internal/links.ts"
import { operation } from "../internal/operation.ts"

export type ExpectedType =
  | { readonly id: string }
  // A new type of this name, at the top level.
  | { readonly name: string }

export interface SetExpectedTypeInput {
  readonly propertyId: string
  // Null for any object.
  readonly type: ExpectedType | null
}

export const setExpectedType = operation(
  "Properties.setExpectedType",
  Effect.fnUntraced(function*(lake: LakeService, input: SetExpectedTypeInput) {
    const read = lake.read
    const { property } = yield* requireProperty(read, input.propertyId, input.propertyId, "it has no expected types")
    yield* requireNotSystem(read, property, "given another expected type")
    const pending: Pending = new Map()
    const events: Array<Draft> = []
    let typeId: string | undefined
    if (input.type !== null && "id" in input.type) {
      typeId = input.type.id
      yield* checkLink(read, SystemRelationClassId.expectedTypes, [typeId, property.id])
    } else if (input.type !== null) {
      yield* requireNotTrashed(read, property, "linked")
      const name = yield* decodeName(input.type.name, TypeName)
      typeId = yield* lake.newId
      events.push(draft("v1.ObjectCreated", { id: typeId, typeId: SystemTypeId.type, name, supertypeId: SystemTypeId.thing }))
    }
    if (typeId !== undefined) {
      events.push(...linkEvents(read, SystemRelationClassId.expectedTypes, [typeId, property.id], pending).events)
    }
    // The others go in the same commit, so a refusal leaves the property as it was.
    const current = read.valuesOf(property).fields.find((entry) => entry.property.id === SystemPropertyId.expectedTypes)?.values ?? []
    for (const value of current) {
      if (value.object.id !== typeId) events.push(draft("v1.ObjectTrashed", { id: value.relationId }))
    }
    yield* lake.commit(...events)
  })
)
