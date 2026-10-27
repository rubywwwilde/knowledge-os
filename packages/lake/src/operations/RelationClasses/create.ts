// Creates a relation class with both its properties, and links each place's expected types, in
// one commit. Properties.create also records the new property on a type or an object.
import { Effect } from "effect"
import type { LakeService } from "../../Lake.ts"
import type { LakeObject } from "../../Read.ts"
import { require } from "../internal/checks.ts"
import { operation } from "../internal/operation.ts"
import { type RelationClassInput, relationClassEvents } from "../internal/relationClasses.ts"

export type { PlaceInput, RelationClassInput as CreateInput } from "../internal/relationClasses.ts"

export interface Created {
  readonly relationClass: LakeObject
  // The properties of place 0 and place 1.
  readonly properties: readonly [LakeObject, LakeObject]
}

export const create = operation("RelationClasses.create", Effect.fnUntraced(function*(lake: LakeService, input: RelationClassInput) {
  const made = yield* relationClassEvents(lake, input, new Map())
  yield* lake.commit(...made.events)
  const reread = (id: string) => require(lake.read, id).pipe(Effect.orDie)
  const created: Created = {
    relationClass: yield* reread(made.id),
    properties: [yield* reread(made.propertyIds[0]), yield* reread(made.propertyIds[1])]
  }
  return created
}))
