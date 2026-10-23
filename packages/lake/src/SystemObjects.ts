// The built-in objects (docs/model.md, "System objects"). They exist on every
// device with the same fixed IDs, so every device's history can refer to them
// before it has synced. They can't be renamed, moved or trashed.
import { relationId } from "./RelationId.ts"

export const SystemTypeId = {
  object: "system:object",
  thing: "system:thing",
  type: "system:type",
  relationClass: "system:relation-class",
  relation: "system:relation",
  property: "system:property",
  text: "system:text",
  number: "system:number",
  date: "system:date"
} as const

export interface SystemType {
  readonly id: string
  readonly name: string
  readonly supertypeId: string | null
}

// In creation order: a direct supertype comes before its subtypes. `#object` is
// the root and holds every object. `#thing` holds individual objects such as
// books and people, and the types people create go under it. The other system
// types hold objects that only their own operations make.
export const systemTypes: ReadonlyArray<SystemType> = [
  { id: SystemTypeId.object, name: "object", supertypeId: null },
  { id: SystemTypeId.thing, name: "thing", supertypeId: SystemTypeId.object },
  { id: SystemTypeId.type, name: "type", supertypeId: SystemTypeId.object },
  { id: SystemTypeId.relationClass, name: "relation-class", supertypeId: SystemTypeId.type },
  { id: SystemTypeId.relation, name: "relation", supertypeId: SystemTypeId.object },
  { id: SystemTypeId.property, name: "property", supertypeId: SystemTypeId.object },
  { id: SystemTypeId.text, name: "text", supertypeId: SystemTypeId.object },
  { id: SystemTypeId.number, name: "number", supertypeId: SystemTypeId.object },
  { id: SystemTypeId.date, name: "date", supertypeId: SystemTypeId.object }
]

// A type's fields are relations of *fields*: ⟨property, type⟩. A property's
// expected types are relations of *expected types*: ⟨type, property⟩.
export const SystemRelationClassId = {
  fields: "system:fields",
  expectedTypes: "system:expected-types"
} as const

export const SystemPropertyId = {
  fields: "system:property:fields",
  fieldOf: "system:property:field-of",
  expectedTypes: "system:property:expected-types",
  expectedIn: "system:property:expected-in"
} as const

export interface SystemRelationClass {
  readonly id: string
  readonly name: string
  readonly places: readonly [
    { readonly propertyId: string; readonly name: string },
    { readonly propertyId: string; readonly name: string }
  ]
}

export const systemRelationClasses: ReadonlyArray<SystemRelationClass> = [
  {
    id: SystemRelationClassId.fields,
    name: "fields",
    places: [{ propertyId: SystemPropertyId.fields, name: "Fields" }, { propertyId: SystemPropertyId.fieldOf, name: "Field of" }]
  },
  {
    id: SystemRelationClassId.expectedTypes,
    name: "expected types",
    places: [
      { propertyId: SystemPropertyId.expectedTypes, name: "Expected types" },
      { propertyId: SystemPropertyId.expectedIn, name: "Expected in" }
    ]
  }
]

export interface SystemRelation {
  readonly id: string
  readonly typeId: string
  readonly objects: readonly [string, string]
  // order[i] is the order key of objects[i] among the values on objects[1 - i].
  readonly order: readonly [string, string]
}

const systemRelation = (
  typeId: string,
  objects: readonly [string, string],
  order: readonly [string, string]
): SystemRelation => ({ id: relationId(typeId, objects[0], objects[1]), typeId, objects, order })

const { fields, expectedTypes } = SystemRelationClassId
const P = SystemPropertyId
const T = SystemTypeId

export const systemRelations: ReadonlyArray<SystemRelation> = [
  // `#type` shows Fields, then Expected in. `#property` shows Field of, then
  // Expected types.
  systemRelation(fields, [P.fields, T.type], ["a0", "a0"]),
  systemRelation(fields, [P.expectedIn, T.type], ["a1", "a0"]),
  systemRelation(fields, [P.fieldOf, T.property], ["a0", "a0"]),
  systemRelation(fields, [P.expectedTypes, T.property], ["a1", "a0"]),
  // Each built-in property expects one type.
  systemRelation(expectedTypes, [T.property, P.fields], ["a0", "a0"]),
  systemRelation(expectedTypes, [T.type, P.fieldOf], ["a0", "a0"]),
  systemRelation(expectedTypes, [T.type, P.expectedTypes], ["a0", "a1"]),
  systemRelation(expectedTypes, [T.property, P.expectedIn], ["a0", "a1"])
]

export const systemObjectIds: ReadonlySet<string> = new Set([
  ...systemTypes.map((type) => type.id),
  ...systemRelationClasses.flatMap((relationClass) => [relationClass.id, ...relationClass.places.map((place) => place.propertyId)]),
  ...systemRelations.map((relation) => relation.id)
])

export const isSystemObject = (id: string): boolean => systemObjectIds.has(id)
