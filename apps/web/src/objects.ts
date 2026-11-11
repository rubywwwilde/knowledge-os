// Objects, properties and values as the pages read them: the Lake's queries (src/lake/live.ts),
// and what the web app makes of them. The pages change them by dispatching screen commands
// (src/commands/), which run the Lake's operations.
import * as Queries from "@knowledge-os/lake/queries"
import type { LakeObject } from "@knowledge-os/lake/queries"
import { SystemTypeId } from "@knowledge-os/lake/SystemObjects"
import { live } from "./lake/live.ts"
import { typeById } from "./schema.ts"

// A new object starts unnamed (docs/model.md, "Name"). A text without a name shows its words.
// With neither a name nor words, it is "Untitled" too.
export const nameOf = (object: LakeObject): string => object.name || object.text || "Untitled"

export const isText = (object: LakeObject): boolean => object.typeIds.includes(SystemTypeId.text)

export const isFile = (object: LakeObject): boolean => object.typeIds.includes(SystemTypeId.file)

// Whether the object shows its words where a name would show: a text without a name.
const showsWords = (object: LakeObject): boolean => object.text !== null && object.name === ""

// Whether a one-line field can edit what the object shows as its name: its name, or a text's
// words when they have no line break, which a one-line field would drop.
export const editsInLine = (object: LakeObject): boolean => !showsWords(object) || !/[\r\n]/.test(object.text ?? "")

// What a one-line field showing an object's name changes: what it shows, its name or, for a text
// without one, its words (docs/model.md, "Text"). Read when the field saves, since a text that
// gets a name then shows the name.
export const nameEdit = (id: string, object: () => LakeObject | undefined) => ({
  get target() {
    const current = object()
    return current !== undefined && showsWords(current) ? { setText: id } : { rename: id }
  },
  saved: () => {
    const current = object()
    return current === undefined ? "" : showsWords(current) ? current.text ?? "" : current.name
  }
})

// The type an object shows as its type, which gives its tile its colour: the first type people
// made that it has; for a text or a file with none, `#text` or `#file`; undefined for any other
// object with none, which has only `#thing`.
export const shownTypeOf = (typeIds: ReadonlyArray<string>): string | undefined =>
  typeIds.find((typeId) => typeById(typeId)?.builtIn === false) ??
    typeIds.find((typeId) => typeById(typeId) !== undefined)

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
  expectedTypesOf(propertyId).find((typeId) => typeById(typeId)?.builtIn === false)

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
