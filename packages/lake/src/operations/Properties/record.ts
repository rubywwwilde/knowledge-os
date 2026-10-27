// Records a property that exists on a type, so every object of the type shows it, even empty, or
// on one object: the relation ⟨property, target⟩ in *fields*. Recording it again changes nothing.
// Returns the record.
import { Effect } from "effect"
import type { LakeService } from "../../Lake.ts"
import { SystemRelationClassId } from "../../SystemObjects.ts"
import { require } from "../internal/checks.ts"
import { checkLink, linkEvents } from "../internal/links.ts"
import { operation } from "../internal/operation.ts"

export interface RecordInput {
  // The type, or the single object, that shows the property.
  readonly id: string
  readonly propertyId: string
}

export const record = operation("Properties.record", Effect.fnUntraced(function*(lake: LakeService, input: RecordInput) {
  const objectIds = [input.propertyId, input.id] as const
  yield* checkLink(lake.read, SystemRelationClassId.fields, objectIds)
  const linked = linkEvents(lake.read, SystemRelationClassId.fields, objectIds, new Map())
  yield* lake.commit(...linked.events)
  return yield* require(lake.read, linked.id).pipe(Effect.orDie)
}))
