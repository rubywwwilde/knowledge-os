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
  document: "system:document",
  text: "system:text",
  file: "system:file",
  plaintext: "system:plaintext",
  markdown: "system:markdown",
  commonmark: "system:commonmark",
  folder: "system:folder",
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
// books and people, and the types people create go under it, or under `#text`
// for types of texts. The other system types hold objects that only their own
// operations make.
//
// `#document` is under `#thing`: a document is an individual. Its elements are
// classified two independent ways (docs/model.md, "Document"): what kind of
// document it is, `#text` or `#file`, and its format, `#plaintext`, `#markdown` or
// a variant of Markdown such as `#commonmark`. Every text has exactly one format;
// a file has none, for now: its name gives it a media type instead (MediaType.ts).
//
// `#folder` is under `#thing` too: a folder the server watches is an individual, and not a
// document (docs/model.md, "Folder").
export const systemTypes: ReadonlyArray<SystemType> = [
  { id: SystemTypeId.object, name: "object", supertypeId: null },
  { id: SystemTypeId.thing, name: "thing", supertypeId: SystemTypeId.object },
  { id: SystemTypeId.type, name: "type", supertypeId: SystemTypeId.object },
  { id: SystemTypeId.relationClass, name: "relation-class", supertypeId: SystemTypeId.type },
  { id: SystemTypeId.relation, name: "relation", supertypeId: SystemTypeId.object },
  { id: SystemTypeId.property, name: "property", supertypeId: SystemTypeId.object },
  { id: SystemTypeId.document, name: "document", supertypeId: SystemTypeId.thing },
  { id: SystemTypeId.text, name: "text", supertypeId: SystemTypeId.document },
  { id: SystemTypeId.file, name: "file", supertypeId: SystemTypeId.document },
  { id: SystemTypeId.plaintext, name: "plaintext", supertypeId: SystemTypeId.document },
  { id: SystemTypeId.markdown, name: "markdown", supertypeId: SystemTypeId.document },
  { id: SystemTypeId.commonmark, name: "commonmark", supertypeId: SystemTypeId.markdown },
  { id: SystemTypeId.folder, name: "folder", supertypeId: SystemTypeId.thing },
  { id: SystemTypeId.number, name: "number", supertypeId: SystemTypeId.object },
  { id: SystemTypeId.date, name: "date", supertypeId: SystemTypeId.object }
]

// The types of the objects that only their own operations record: `#file` and `#folder`
// (operations/Files, operations/Folders). Such an object has the type from its creation and
// keeps it, takes the types people made under `#thing` beside it, and no other object gets it.
// A new type of this sort is one more entry here.
export const recordedTypeIds: ReadonlySet<string> = new Set([SystemTypeId.file, SystemTypeId.folder])

// The formats a document can have. Whoever creates a document names its format; there is no
// default (docs/model.md, "Format").
export const formatTypeIds: ReadonlySet<string> = new Set([
  SystemTypeId.plaintext,
  SystemTypeId.markdown,
  SystemTypeId.commonmark
])

// System types whose direct supertype changed after installations already had them. Each device
// that boots with the type elsewhere moves it (LakeStore.ts, `createSystemObjects`). `#text` was
// under `#object` until texts became documents (MAR-152); it had no elements then, so the move
// changes no object.
export const movedSystemTypes: ReadonlyArray<SystemType> = systemTypes.filter((type) => type.id === SystemTypeId.text)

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
