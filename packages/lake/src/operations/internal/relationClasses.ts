// The events that create a relation class with both its properties, and link each place's
// expected types: one `v1.ObjectCreated` makes the three objects, so a relation class never
// exists with only one property (Schema.ts).
import { Effect } from "effect"
import { draft, type Draft, type LakeService } from "../../Lake.ts"
import { RequiredName, TypeName } from "../../Name.ts"
import { SystemRelationClassId, SystemTypeId } from "../../SystemObjects.ts"
import { decodeName, requireExpectedType } from "./checks.ts"
import { linkEvents, type Pending } from "./links.ts"

export interface PlaceInput {
  // The name of the property that names this place.
  readonly name: string
  readonly expectedTypeIds?: ReadonlyArray<string> | undefined
}

export interface RelationClassInput {
  readonly name: string
  readonly places: readonly [PlaceInput, PlaceInput]
}

export const relationClassEvents = Effect.fnUntraced(
  function*(lake: LakeService, input: RelationClassInput, pending: Pending) {
    // A relation class is a type, so its name follows the type rules.
    const name = yield* decodeName(input.name, TypeName)
    const names = [yield* decodeName(input.places[0].name, RequiredName), yield* decodeName(input.places[1].name, RequiredName)]
    const expected = input.places.map((place) => [...new Set(place.expectedTypeIds ?? [])])
    for (const typeId of expected.flat()) yield* requireExpectedType(lake.read, typeId)
    const id = yield* lake.newId
    const propertyIds = [yield* lake.newId, yield* lake.newId] as const
    // ⟨type, property⟩ in *expected types*, for each place's property.
    const links = expected.flatMap((typeIds, place) =>
      typeIds.flatMap((typeId) =>
        linkEvents(lake.read, SystemRelationClassId.expectedTypes, [typeId, propertyIds[place === 0 ? 0 : 1]], pending).events
      )
    )
    const events: Array<Draft> = [
      draft("v1.ObjectCreated", {
        id,
        typeId: SystemTypeId.relationClass,
        name,
        places: [{ propertyId: propertyIds[0], name: names[0]! }, { propertyId: propertyIds[1], name: names[1]! }]
      }),
      ...links
    ]
    return { id, propertyIds, events }
  }
)
