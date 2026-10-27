// Objects, properties and values as the pages draw and change them. The reads are the Lake's
// queries (src/lake/live.ts) and the rules are the Lake's operations; this file only decides what
// the web app offers.
import { Objects, Properties, Types, Values } from "@knowledge-os/lake/operations"
import * as Queries from "@knowledge-os/lake/queries"
import type { LakeObject } from "@knowledge-os/lake/queries"
import { SystemTypeId } from "@knowledge-os/lake/SystemObjects"
import { Cause, type Effect, Exit, Result } from "effect"
import { live } from "./lake/live.ts"
import { runNow, type Services } from "./lake/runtime.ts"
import { typeById } from "./schema.ts"

// A new object starts unnamed (docs/model.md, "Name").
export const nameOf = (object: LakeObject): string => object.name === "" ? "Untitled" : object.name

// Numbers and dates show their value and have no page of their own.
export const isLiteral = (object: LakeObject): boolean =>
  object.typeIds.some((typeId) => typeId === SystemTypeId.number || typeId === SystemTypeId.date)

export const objectById = (id: string): LakeObject | undefined => live(Queries.object, id)

// Every individual object, trash left out, in creation order.
export const individuals = (): ReadonlyArray<LakeObject> => live(Queries.elementsOf, SystemTypeId.thing)

// The properties people made, trash left out. The built-in ones belong to the schema's own
// fields and aren't offered.
export const properties = (): ReadonlyArray<Queries.Named> => live(Queries.properties)

// What a property's values are, from its expected types: numbers or dates when it expects
// `#number` or `#date`, otherwise objects. The web app makes each property expect at most one
// type (setExpectedType, below).
export type ValueKind = "objects" | "numbers" | "dates"

const expectedTypesOf = (propertyId: string): ReadonlyArray<string> => live(Queries.expectedTypesOf, propertyId)

export const valueKindOf = (propertyId: string): ValueKind => {
  const expected = expectedTypesOf(propertyId)
  return expected.includes(SystemTypeId.number) ? "numbers" : expected.includes(SystemTypeId.date) ? "dates" : "objects"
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

// Runs an operation now and returns the refusal's message, or undefined once done, as the inline
// fields and the picker expect. Every error the Lake refuses with writes its message for people;
// anything else is a bug, logged with its details.
const change = <A, E extends { readonly message: string }>(operation: Effect.Effect<A, E, Services>) => {
  const exit = runNow(operation)
  if (Exit.isSuccess(exit)) return { ok: true as const, value: exit.value }
  const refusal = Cause.findError(exit.cause)
  if (Result.isSuccess(refusal)) return { ok: false as const, message: refusal.success.message }
  console.error(Cause.squash(exit.cause))
  return { ok: false as const, message: "Something went wrong. The details are in the browser's console." }
}

const message = (outcome: { readonly ok: boolean; readonly message?: string }) =>
  outcome.ok ? undefined : outcome.message

export const createObject = async (name: string, typeId: string) => message(change(Objects.create({ name, typeId })))

export const renameObject = (id: string) => async (name: string) => message(change(Objects.rename({ id, name })))

export const replaceType = async (id: string, typeId: string) => message(change(Objects.setType({ id, typeId })))

export const addValue = async (id: string, propertyId: string, valueId: string) =>
  message(change(Values.add({ id, propertyId, value: { objectId: valueId } })))

// A number or a date in the form the Lake accepts, created if it doesn't exist yet.
export const addLiteral = async (id: string, propertyId: string, kind: "numbers" | "dates", text: string) =>
  message(change(Values.add({ id, propertyId, value: kind === "numbers" ? { number: text } : { date: text } })))

// Inline creation (docs/model.md): typing a new name in a field creates the object on the spot,
// with the property's expected type.
export const addNewObject = async (id: string, propertyId: string, name: string) =>
  message(change(Values.add({ id, propertyId, value: { newObject: name } })))

export const removeValue = async (id: string, relationId: string) => message(change(Values.remove({ id, relationId })))

// Gives an object or a type the field: a record ⟨property, object⟩ in *fields*. On a type, every
// element shows the field; on an individual object, the field shows even while empty.
export const addField = async (id: string, propertyId: string) => message(change(Properties.record({ id, propertyId })))

// A new property and its record on the object or type, with its partner "<name> of" for the other
// side. It starts with no expected type, so it holds any object until one is chosen.
export const createField = async (id: string, name: string) => {
  const made = change(Properties.create({ id, name }))
  return made.ok ? { ok: true as const, value: made.value.property.id } : made
}

// What a property's values are expected to be: a type people made, `#date`, `#number`, a new type
// at the top level, or undefined for any object (docs/model.md, "Expected type"). Values it
// already has stay.
export const setExpectedType = async (propertyId: string, type: Properties.ExpectedType | undefined) =>
  message(change(Properties.setExpectedType({ propertyId, type: type ?? null })))

export const createType = (name: string, supertypeId: string) => message(change(Types.create({ name, supertypeId })))
