// Objects, properties and values as the pages read them: the Lake's queries (src/lake/live.ts),
// and what the web app makes of them. The pages change them by dispatching screen commands
// (src/commands/), which run the Lake's operations.
import * as Queries from "@knowledge-os/lake/queries"
import type { LakeObject } from "@knowledge-os/lake/queries"
import { SystemTypeId } from "@knowledge-os/lake/SystemObjects"
import { live } from "./lake/live.ts"
import { typeById } from "./schema.ts"

// A new object starts unnamed (docs/model.md, "Name"). A text has no name and shows its text.
export const nameOf = (object: LakeObject): string =>
  object.text !== null ? object.text : object.name === "" ? "Untitled" : object.name

export const isText = (object: LakeObject): boolean => object.typeIds.includes(SystemTypeId.text)

// Numbers and dates show their value and have no page of their own.
export const isLiteral = (object: LakeObject): boolean =>
  object.typeIds.some((typeId) => typeId === SystemTypeId.number || typeId === SystemTypeId.date)

export const objectById = (id: string): LakeObject | undefined => live(Queries.object, id)

// Every individual object, trash left out, in creation order.
export const individuals = (): ReadonlyArray<LakeObject> => live(Queries.elementsOf, SystemTypeId.thing)

// The properties people made, trash left out. The built-in ones belong to the schema's own
// fields and aren't offered.
export const properties = (): ReadonlyArray<Queries.Named> => live(Queries.properties)

// What a property's values are, from its expected types: numbers, dates or texts when it expects
// `#number`, `#date` or `#text`, otherwise objects. The web app makes each property expect at most
// one type (src/typePicker.tsx).
export type ValueKind = "objects" | "numbers" | "dates" | "texts"

const expectedTypesOf = (propertyId: string): ReadonlyArray<string> => live(Queries.expectedTypesOf, propertyId)

export const valueKindOf = (propertyId: string): ValueKind => {
  const expected = expectedTypesOf(propertyId)
  return expected.includes(SystemTypeId.number)
    ? "numbers"
    : expected.includes(SystemTypeId.date)
    ? "dates"
    : expected.includes(SystemTypeId.text)
    ? "texts"
    : "objects"
}

// The type people made that a property's values are expected to have, such as `#people` for
// Author, or undefined when any object will do. The web app gives a property at most one.
export const expectedTypeOf = (propertyId: string): string | undefined =>
  expectedTypesOf(propertyId).find((typeId) => typeById(typeId) !== undefined)

// The objects the value picker offers first for a property: the elements of its expected type
// and of that type's subtypes (docs/model.md, "Picker").
export const preferredValueIds = (propertyId: string): ReadonlySet<string> => {
  const typeId = expectedTypeOf(propertyId)
  if (typeId === undefined) return new Set()
  return new Set(live(Queries.elementsOf, typeId).map((object) => object.id))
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
