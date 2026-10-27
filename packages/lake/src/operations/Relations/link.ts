// Links two objects by a relation class. Restores the relation if it's in the trash, creates it
// if it doesn't exist, and changes nothing if it exists. Returns the relation.
import { Effect } from "effect"
import type { LakeService } from "../../Lake.ts"
import { require } from "../internal/checks.ts"
import { checkLink, linkEvents } from "../internal/links.ts"
import { operation } from "../internal/operation.ts"

export interface LinkInput {
  readonly relationClassId: string
  // The objects in place 0 and place 1.
  readonly objectIds: readonly [string, string]
}

export const link = operation("Relations.link", Effect.fnUntraced(function*(lake: LakeService, input: LinkInput) {
  const relationClass = yield* checkLink(lake.read, input.relationClassId, input.objectIds)
  const linked = linkEvents(lake.read, relationClass.id, input.objectIds, new Map())
  yield* lake.commit(...linked.events)
  return yield* require(lake.read, linked.id).pipe(Effect.orDie)
}))
