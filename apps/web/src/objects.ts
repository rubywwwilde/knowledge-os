// Objects, properties and values as the pages draw and change them, read from the Lake
// (src/lake.ts). The rules are the Lake's; this file only decides what the web app offers.
import type { LakeObject } from "@knowledge-os/lake/Lake"
import { isSystemObject, SystemPropertyId, SystemRelationClassId, SystemTypeId } from "@knowledge-os/lake/SystemObjects"
import { Effect } from "effect"
import { change, type Outcome, read } from "./lake.ts"
import { typeById } from "./schema.ts"

// A new object starts unnamed (docs/model.md, "Name").
export const nameOf = (object: LakeObject): string => object.name === "" ? "Untitled" : object.name

// Numbers and dates show their value and have no page of their own.
export const isLiteral = (object: LakeObject): boolean =>
  object.typeIds.some((typeId) => typeId === SystemTypeId.number || typeId === SystemTypeId.date)

export const objectById = (id: string): LakeObject | undefined => read((lake) => lake.get(id))

// An individual object, such as a book: its type is `#thing` or a type people made.
export const isIndividual = (object: LakeObject): boolean =>
  object.typeIds.some((typeId) => typeId === SystemTypeId.thing || typeById(typeId) !== undefined)

// Every individual object, trash left out, in creation order.
export const individuals = (): ReadonlyArray<LakeObject> => read((lake) => lake.elementsOf(SystemTypeId.thing)) ?? []

// The properties people made, trash left out. The built-in ones belong to the schema's own
// fields and aren't offered.
export const properties = (): ReadonlyArray<LakeObject> =>
  (read((lake) => lake.elementsOf(SystemTypeId.property)) ?? []).filter((property) => !isSystemObject(property.id))

// What a property's values are, from its expected types: numbers or dates when it expects
// `#number` or `#date`, otherwise objects. The web app makes each property expect at most one
// type (setExpectedType, below).
export type ValueKind = "objects" | "numbers" | "dates"

const expectedTypesOf = (propertyId: string): ReadonlyArray<string> => {
  const values = read((lake) => lake.valuesOf(propertyId))
  const field = values?.fields.find((entry) => entry.property.id === SystemPropertyId.expectedTypes)
  return field?.values.map((value) => value.object.id) ?? []
}

export const valueKindOf = (propertyId: string): ValueKind => {
  const expected = expectedTypesOf(propertyId)
  return expected.includes(SystemTypeId.number) ? "numbers" : expected.includes(SystemTypeId.date) ? "dates" : "objects"
}

// The type people made that a property's values are expected to have, such as `#people` for
// Author, or undefined when any object will do. The web app gives a property at most one.
export const expectedTypeOf = (propertyId: string): string | undefined =>
  expectedTypesOf(propertyId).find((typeId) => typeById(typeId) !== undefined)

// The type an object made while filling in a value gets: the property's expected type, otherwise
// `#thing`.
const typeForNewValue = (propertyId: string): string => expectedTypeOf(propertyId) ?? SystemTypeId.thing

// The objects the value picker offers first for a property: the elements of its expected type
// and of that type's subtypes (docs/model.md, "Picker").
export const preferredValueIds = (propertyId: string): ReadonlySet<string> => {
  const typeId = expectedTypeOf(propertyId)
  if (typeId === undefined) return new Set()
  return new Set((read((lake) => lake.elementsOf(typeId)) ?? []).map((object) => object.id))
}

// Whether every word typed starts a word of the name, ignoring case: "her fr" finds
// "Frank Herbert" (docs/model.md, "Picker").
export const matchesWords = (name: string, query: string): boolean => {
  const words = name.toLocaleLowerCase().split(/\s+/)
  return query.toLocaleLowerCase().split(/\s+/).filter((word) => word !== "")
    .every((typed) => words.some((word) => word.startsWith(typed)))
}

export const sameName = (a: string, b: string): boolean =>
  a.trim().toLocaleLowerCase() === b.trim().toLocaleLowerCase()

// Each change resolves to the refusal's message, or to undefined once saved, as the inline
// fields and the picker expect.
const message = (outcome: { readonly ok: boolean; readonly message?: string }) =>
  outcome.ok ? undefined : outcome.message

export const createObject = async (name: string, typeId: string) =>
  message(await change((lake) => lake.createObject({ name, typeId })))

export const renameObject = (id: string) => async (name: string) =>
  message(await change((lake) => lake.rename({ id, name })))

export const replaceType = async (id: string, typeId: string) =>
  message(await change((lake) => lake.replaceType({ id, typeId })))

export const addValue = async (id: string, propertyId: string, valueId: string) =>
  message(await change((lake) => lake.addValue({ id, propertyId, valueId })))

// A number or a date in the form the Lake accepts, created if it doesn't exist yet.
export const addLiteral = async (id: string, propertyId: string, kind: "numbers" | "dates", text: string) => {
  const made = await change((lake) => kind === "numbers" ? lake.number({ value: text }) : lake.date({ value: text }))
  if (!made.ok) return made.message
  return addValue(id, propertyId, made.value.id)
}

// Inline creation (docs/model.md): typing a new name in a field creates the object on the spot.
export const addNewObject = async (id: string, propertyId: string, name: string) => {
  const made = await change((lake) => lake.createObject({ name, typeId: typeForNewValue(propertyId) }))
  if (!made.ok) return made.message
  return addValue(id, propertyId, made.value.id)
}

export const removeValue = async (id: string, relationId: string) =>
  message(await change((lake) => lake.removeValue({ id, relationId })))

// Gives an object or a type the field: a record ⟨property, object⟩ in *fields*. On a type, every
// element shows the field; on an individual object, the field shows even while empty.
export const addField = async (id: string, propertyId: string) =>
  message(await change((lake) => lake.link({ relationClassId: SystemRelationClassId.fields, objectIds: [propertyId, id] })))

// A type at the top level, under `#thing`, made while creating a field that expects it.
export const createTopType = (name: string) =>
  change((lake) => lake.createType({ name, supertypeId: SystemTypeId.thing }))

// A new property comes with its relation class, which needs a second property for the other
// side: on Frank Herbert's page, the partner of Author lists his books. The web app names it
// "Author of"; it can be renamed later. The property starts with no expected type, so it holds
// any object until one is chosen (setExpectedType). Resolves to the new property's ID.
export const createField = async (id: string, name: string): Promise<Outcome<string>> => {
  const made = await change((lake) => lake.createRelationClass({ name, places: [{ name }, { name: `${name.trim()} of` }] }))
  if (!made.ok) return made
  const propertyId = made.value.properties[0].id
  const refusal = await addField(id, propertyId)
  return refusal === undefined ? { ok: true, value: propertyId } : { ok: false, message: refusal }
}

// What a property's values are expected to be: a type people made, `#date`, `#number`, or
// undefined for any object (docs/model.md, "Expected type"). The new type is linked before the
// others are removed, so a refusal leaves the property as it was. Values it already has stay.
export const setExpectedType = async (propertyId: string, typeId: string | undefined) =>
  message(
    await change((lake) =>
      Effect.gen(function*() {
        if (typeId !== undefined) {
          yield* lake.link({ relationClassId: SystemRelationClassId.expectedTypes, objectIds: [typeId, propertyId] })
        }
        const values = yield* lake.valuesOf(propertyId)
        const expected = values.fields.find((entry) => entry.property.id === SystemPropertyId.expectedTypes)?.values ?? []
        for (const value of expected) {
          if (value.object.id !== typeId) yield* lake.removeValue({ id: propertyId, relationId: value.relationId })
        }
      })
    )
  )
