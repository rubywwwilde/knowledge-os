import { Schema } from "effect"
import { nameKey, Type, TypeId } from "./Type.ts"

export const PropertyId = Schema.String.pipe(Schema.brand("PropertyId")).annotate({
  description: "A property's permanent ID, returned by create_property or get_schema. Never use its name as an ID."
})
export type PropertyId = typeof PropertyId.Type

export const OptionId = Schema.String.pipe(Schema.brand("OptionId")).annotate({
  description: "An option's permanent ID, returned by add_option or get_schema."
})
export type OptionId = typeof OptionId.Type

// Unlike type names, these have no # restriction or agreed character limit.
export const PropertyName = Schema.Trim.check(Schema.isNonEmpty({ message: "Enter a name." }))
export const OptionName = Schema.Trim.check(Schema.isNonEmpty({ message: "Enter a name." }))
export const ValueKind = Schema.Literals(["text", "number", "date", "select", "reference"])
export const Cardinality = Schema.Literals(["one", "many"])

export const Property = Schema.Struct({
  id: PropertyId,
  name: Schema.String,
  valueKind: ValueKind,
  cardinality: Cardinality,
  targetTypeId: Schema.NullOr(TypeId)
})
export interface Property extends Schema.Schema.Type<typeof Property> {}

export const SelectOption = Schema.Struct({
  id: OptionId,
  propertyId: PropertyId,
  name: Schema.String,
  position: Schema.Natural
})
export interface SelectOption extends Schema.Schema.Type<typeof SelectOption> {}

export const PropertyAttachment = Schema.Struct({
  typeId: TypeId,
  propertyId: PropertyId,
  position: Schema.Natural
})
export interface PropertyAttachment extends Schema.Schema.Type<typeof PropertyAttachment> {}

// An effective field appears once per property ID. All direct attachment sources
// remain visible, even when a local attachment duplicates an inherited one.
export const EffectiveProperty = Schema.Struct({
  typeId: TypeId,
  propertyId: PropertyId,
  sources: Schema.Array(TypeId)
})
export interface EffectiveProperty extends Schema.Schema.Type<typeof EffectiveProperty> {}

export const DuplicatePropertyName = Schema.Struct({
  code: Schema.Literals(["DuplicatePropertyName"]),
  propertyId: PropertyId,
  duplicates: Schema.Array(PropertyId),
  message: Schema.String
})
export interface DuplicatePropertyName extends Schema.Schema.Type<typeof DuplicatePropertyName> {}

export const PropertyResult = Schema.Struct({
  property: Property,
  warnings: Schema.Array(DuplicatePropertyName)
})
export interface PropertyResult extends Schema.Schema.Type<typeof PropertyResult> {}

export const AttachmentResult = Schema.Struct({
  typeId: TypeId,
  propertyId: PropertyId,
  changed: Schema.Boolean,
  direct: Schema.Boolean,
  sources: Schema.Array(TypeId)
})
export interface AttachmentResult extends Schema.Schema.Type<typeof AttachmentResult> {}

export const ReorderResult = Schema.Struct({
  typeId: TypeId,
  propertyIds: Schema.Array(PropertyId),
  changed: Schema.Boolean
})
export interface ReorderResult extends Schema.Schema.Type<typeof ReorderResult> {}

export const duplicateNameWarnings = (
  properties: ReadonlyArray<Property>,
  property: Property
): ReadonlyArray<DuplicatePropertyName> => {
  const duplicates = properties.filter((other) => other.id !== property.id && nameKey(other.name) === nameKey(property.name))
  if (duplicates.length === 0) return []
  return [{
    code: "DuplicatePropertyName",
    propertyId: property.id,
    duplicates: duplicates.map((other) => other.id),
    message: `Other properties share the name ${JSON.stringify(property.name)}, ignoring case: ${
      duplicates.map((other) => `${JSON.stringify(other.name)} (${other.id})`).join(", ")
    }. Distinct names are recommended, not required.`
  }]
}

export const resolveTypeProperties = (
  types: ReadonlyArray<Type>,
  attachments: ReadonlyArray<PropertyAttachment>
): ReadonlyArray<EffectiveProperty> => {
  const byId = new Map(types.map((type) => [type.id, type]))
  const direct = new Map<TypeId, Array<PropertyAttachment>>()
  for (const attachment of attachments) {
    const list = direct.get(attachment.typeId) ?? []
    list.push(attachment)
    direct.set(attachment.typeId, list)
  }
  for (const list of direct.values()) list.sort((a, b) => a.position - b.position)
  return types.flatMap((type) => {
    const ancestors: Array<TypeId> = []
    for (let current: Type | undefined = type; current !== undefined;) {
      ancestors.unshift(current.id)
      current = current.parentId === null ? undefined : byId.get(current.parentId)
    }
    const fields = new Map<PropertyId, Array<TypeId>>()
    for (const source of ancestors) {
      for (const attachment of direct.get(source) ?? []) {
        const sources = fields.get(attachment.propertyId) ?? []
        sources.push(source)
        fields.set(attachment.propertyId, sources)
      }
    }
    return [...fields].map(([propertyId, sources]) => ({ typeId: type.id, propertyId, sources }))
  })
}
