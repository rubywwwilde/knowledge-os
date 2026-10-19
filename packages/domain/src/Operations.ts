// The operations on the Knowledge Lake (see "Operation" in docs/glossary.md).
//
// Each operation is defined once here: its name, description, input, output and
// errors. The HTTP API (Api.ts) and the MCP tools (apps/server/src/Mcp.ts) are both
// built from these definitions, and apps/server/src/Operations.test.ts checks that each
// of them offers exactly the operations listed in `operations`.
//
// `errors` is a list rather than one union schema: HttpApi takes each error's HTTP
// status from its own class, and a union would hide it (every error became a 500).
import { Schema } from "effect"
import {
  InvalidPropertyOrder,
  InvalidPropertySetting,
  OptionNameTaken,
  OptionNotFound,
  PropertyNotFound,
  TypeNameTaken,
  TypeNotFound
} from "./Errors.ts"
import {
  AttachmentResult,
  Cardinality,
  DuplicatePropertyName,
  EffectiveProperty,
  OptionId,
  OptionName,
  Property,
  PropertyAttachment,
  PropertyId,
  PropertyName,
  PropertyResult,
  ReorderResult,
  SelectOption,
  ValueKind
} from "./Property.ts"
import { Type, TypeId, TypeName } from "./Type.ts"

export const CreateType = {
  name: "create_type",
  description: "Create a type, optionally as a subtype of an existing type. " +
    "Type names are unique ignoring case. A type's parent is set here and never changes.",
  input: Schema.Struct({
    name: TypeName,
    parentId: Schema.optionalKey(TypeId.annotate({
      description: "The ID of the parent type. Omit it for a top-level type."
    }))
  }),
  success: Type,
  errors: [TypeNameTaken, TypeNotFound]
} as const
export type CreateTypeInput = typeof CreateType.input.Type

export const RenameType = {
  name: "rename_type",
  description: "Rename a type. Its ID, parent and subtypes stay the same.",
  input: Schema.Struct({
    id: TypeId,
    name: TypeName
  }),
  success: Type,
  errors: [TypeNameTaken, TypeNotFound]
} as const
export type RenameTypeInput = typeof RenameType.input.Type

export const CreateProperty = {
  name: "create_property",
  description: "Define a global property. Names may repeat; duplicates return warnings, not errors. " +
    "The value kind is immutable. Only reference properties accept a non-null targetTypeId. " +
    "Create select options separately with add_option, and attach with attach_property.",
  input: Schema.Struct({
    name: PropertyName,
    valueKind: ValueKind,
    cardinality: Cardinality,
    targetTypeId: Schema.optionalKey(Schema.NullOr(TypeId))
  }),
  success: PropertyResult,
  errors: [TypeNotFound, InvalidPropertySetting]
} as const
export type CreatePropertyInput = typeof CreateProperty.input.Type

export const RenameProperty = {
  name: "rename_property",
  description: "Rename one property by ID without changing its identity, options or attachments. " +
    "Duplicate names return warnings and do not refuse the rename.",
  input: Schema.Struct({ id: PropertyId, name: PropertyName }),
  success: PropertyResult,
  errors: [PropertyNotFound]
} as const
export type RenamePropertyInput = typeof RenameProperty.input.Type

export const SetPropertyCardinality = {
  name: "set_property_cardinality",
  description: "Set whether a property holds one value or many. Setting the current cardinality is a no-op. " +
    "Both directions are currently allowed; property values are not yet supported.",
  input: Schema.Struct({ id: PropertyId, cardinality: Cardinality }),
  success: PropertyResult,
  errors: [PropertyNotFound]
} as const
export type SetPropertyCardinalityInput = typeof SetPropertyCardinality.input.Type

export const SetReferenceTargetType = {
  name: "set_reference_target_type",
  description: "Set a reference property's target type by ID, or pass null to allow any type. " +
    "The target includes its subtypes. Refused for other value kinds. An unchanged setting is a no-op.",
  input: Schema.Struct({ id: PropertyId, targetTypeId: Schema.NullOr(TypeId) }),
  success: PropertyResult,
  errors: [PropertyNotFound, TypeNotFound, InvalidPropertySetting]
} as const
export type SetReferenceTargetTypeInput = typeof SetReferenceTargetType.input.Type

export const AddOption = {
  name: "add_option",
  description: "Add an option to an existing select property. Its name must be unique within that property, " +
    "ignoring Unicode case. Options keep creation order. The option gets its own permanent ID.",
  input: Schema.Struct({ propertyId: PropertyId, name: OptionName }),
  success: SelectOption,
  errors: [PropertyNotFound, InvalidPropertySetting, OptionNameTaken]
} as const
export type AddOptionInput = typeof AddOption.input.Type

export const RenameOption = {
  name: "rename_option",
  description: "Rename an option by its ID, preserving its property and creation order. " +
    "A name taken within that property is refused; renaming to the current name changes nothing.",
  input: Schema.Struct({ id: OptionId, name: OptionName }),
  success: SelectOption,
  errors: [OptionNotFound, OptionNameTaken]
} as const
export type RenameOptionInput = typeof RenameOption.input.Type

export const AttachProperty = {
  name: "attach_property",
  description: "Attach an existing property to a type, at the end of its direct order. " +
    "Direct attachments at ancestors and descendants stay independent; the effective field appears once per property ID. " +
    "Repeating the same pair is a no-op. The result shows whether it changed and every source of the effective field.",
  input: Schema.Struct({ typeId: TypeId, propertyId: PropertyId }),
  success: AttachmentResult,
  errors: [TypeNotFound, PropertyNotFound]
} as const
export type AttachPropertyInput = typeof AttachProperty.input.Type

export const DetachProperty = {
  name: "detach_property",
  description: "Remove only this type's direct attachment, never an ancestor's attachment or object values. " +
    "A field still inherited stays visible; sources explains why. An absent direct attachment is a no-op.",
  input: AttachProperty.input,
  success: AttachmentResult,
  errors: [TypeNotFound, PropertyNotFound]
} as const
export type DetachPropertyInput = typeof DetachProperty.input.Type

export const ReorderTypeProperties = {
  name: "reorder_type_properties",
  description: "Reorder a type's direct attachments by supplying every directly attached property ID exactly once. " +
    "Omissions, additions and duplicates are refused. Ancestor order is edited at the ancestor. " +
    "An unchanged order is a no-op.",
  input: Schema.Struct({ typeId: TypeId, propertyIds: Schema.Array(PropertyId) }),
  success: ReorderResult,
  errors: [TypeNotFound, InvalidPropertyOrder]
} as const
export type ReorderTypePropertiesInput = typeof ReorderTypeProperties.input.Type

export const GetSchema = {
  name: "get_schema",
  description: "Get all types, global properties, select options, direct attachments in position order, " +
    "effective properties in inherited-first order with every attachment source, and duplicate-name warnings. " +
    "Use the returned IDs for writes, never names. Reads write no change-log rows.",
  // No input. The MCP tool then gets Effect's empty parameter object, which MCP
  // accepts; an empty Schema.Struct does not encode to an object JSON Schema.
  success: Schema.Struct({
    types: Schema.Array(Type),
    properties: Schema.Array(Property),
    options: Schema.Array(SelectOption),
    attachments: Schema.Array(PropertyAttachment),
    effectiveProperties: Schema.Array(EffectiveProperty),
    warnings: Schema.Array(DuplicatePropertyName)
  }),
  errors: []
} as const
export type SchemaSnapshot = typeof GetSchema.success.Type

export const operations = [
  CreateType, RenameType, CreateProperty, RenameProperty, SetPropertyCardinality, SetReferenceTargetType,
  AddOption, RenameOption, AttachProperty, DetachProperty, ReorderTypeProperties, GetSchema
] as const
