// Creates a property and records it on a type, so every object of the type shows it, or on one
// object, in one commit. It comes with its relation class and a partner property for the other
// side, named "<name> of": on a book, Author lists people; on a person, "Author of" lists their
// books. The partner can be renamed later.
import { Effect } from "effect"
import type { LakeService } from "../../Lake.ts"
import { ChangeRefused } from "../../Errors.ts"
import type { LakeObject } from "../../Read.ts"
import { SystemRelationClassId } from "../../SystemObjects.ts"
import { label, require } from "../internal/checks.ts"
import { linkEvents, type Pending } from "../internal/links.ts"
import { operation } from "../internal/operation.ts"
import { relationClassEvents } from "../internal/relationClasses.ts"

export interface CreateInput {
  // The type, or the single object, that shows the property.
  readonly id: string
  readonly name: string
  // The types the property's values are expected to have: `#number`, `#date`, or types of
  // objects. None means any object (docs/model.md, "Expected type").
  readonly expectedTypeIds?: ReadonlyArray<string> | undefined
}

export interface Created {
  readonly property: LakeObject
  // The property on the other side, which shows on the values.
  readonly partner: LakeObject
  readonly relationClass: LakeObject
}

export const create = operation("Properties.create", Effect.fnUntraced(function*(lake: LakeService, input: CreateInput) {
  const read = lake.read
  const target = yield* require(read, input.id)
  if (target.trashed) {
    return yield* new ChangeRefused({
      id: target.id,
      message: `${label(read, target)} is in the trash, so no property can be recorded on it. Restore it first.`
    })
  }
  const pending: Pending = new Map()
  const made = yield* relationClassEvents(lake, {
    name: input.name,
    places: [{ name: input.name, expectedTypeIds: input.expectedTypeIds }, { name: `${input.name.trim()} of` }]
  }, pending)
  // The record ⟨property, target⟩ in *fields*. The property is new, so only the target's side
  // has keys to follow.
  const record = linkEvents(read, SystemRelationClassId.fields, [made.propertyIds[0], target.id], pending)
  yield* lake.commit(...made.events, ...record.events)
  const reread = (id: string) => require(read, id).pipe(Effect.orDie)
  const created: Created = {
    property: yield* reread(made.propertyIds[0]),
    partner: yield* reread(made.propertyIds[1]),
    relationClass: yield* reread(made.id)
  }
  return created
}))
