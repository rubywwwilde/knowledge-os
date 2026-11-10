// The rules the operations check before they commit, each as a refusal whose message names the
// objects involved, for people and agents alike (Errors.ts). They read this device's tables, so
// they check only what exists; a compound operation checks the parts it creates itself.
import { Effect, Schema } from "effect"
import { ChangeRefused, InvalidName, ObjectNotFound } from "../../Errors.ts"
import { ObjectName, RequiredName, TypeName } from "../../Name.ts"
import type { LakeObject, Read } from "../../Read.ts"
import { isSystemObject } from "../../SystemObjects.ts"

export const tag = (object: LakeObject) => `#${object.name} (${object.id})`

// How a refusal names an object: a type as its tag, a relation or a text by its ID, anything else
// by its name. A text has no name, and a refusal never repeats its text, which can be long.
export const label = (read: Read, object: LakeObject) =>
  read.isType(object)
    ? tag(object)
    : read.isRelation(object)
    ? `the relation ${object.id}`
    : read.isText(object)
    ? `the text ${object.id}`
    : `${JSON.stringify(object.name || "Untitled")} (${object.id})`

export const require = Effect.fnUntraced(function*(read: Read, id: string) {
  const object = read.find(id)
  if (object === undefined) {
    return yield* ObjectNotFound.of(id)
  }
  return object
})

// An existing type, not in the trash, that is `#thing` or a type people made under it
// (Read.ts, `isThingType`). `role` says what the caller wants it for, for the refusal.
export const requireThingType = Effect.fnUntraced(function*(read: Read, typeId: string, role: string, id: string) {
  const type = yield* require(read, typeId)
  if (!read.isType(type)) {
    return yield* new ChangeRefused({ id, message: `${label(read, type)} isn't a type, so it can't be ${role}.` })
  }
  if (type.trashed) {
    return yield* new ChangeRefused({ id, message: `${tag(type)} is in the trash, so it can't be ${role}. Restore it first.` })
  }
  if (!read.isThingType(typeId)) {
    return yield* new ChangeRefused({
      id,
      message: `${tag(type)} isn't #thing or a type people made under it, so it can't be ${role}.`
    })
  }
  return type
})

export const requireNotTrashed = Effect.fnUntraced(function*(read: Read, object: LakeObject, action: string) {
  if (object.trashed) {
    return yield* new ChangeRefused({
      id: object.id,
      message: `${label(read, object)} is in the trash, so it can't be ${action}. Restore it first.`
    })
  }
})

export const requireThing = Effect.fnUntraced(function*(read: Read, object: LakeObject) {
  if (read.isText(object)) {
    return yield* new ChangeRefused({
      id: object.id,
      message: `${label(read, object)} is a text: its types are #text and its format, and only its format changes.`
    })
  }
  if (!read.isThing(object)) {
    return yield* new ChangeRefused({
      id: object.id,
      message: `${label(read, object)} isn't an element of #thing, so its types never change.`
    })
  }
})

export const requireNotSystem = Effect.fnUntraced(function*(read: Read, object: LakeObject, action: string) {
  if (isSystemObject(object.id)) {
    return yield* new ChangeRefused({ id: object.id, message: `${label(read, object)} is built in and can't be ${action}.` })
  }
})

// A property, with the place of its relation class it names. `so` ends the refusal: "it isn't
// a field to add a value to".
export const requireProperty = Effect.fnUntraced(function*(read: Read, propertyId: string, id: string, so: string) {
  const property = yield* require(read, propertyId)
  const place = read.isProperty(property) ? read.placeOf(property.id) : undefined
  if (place === undefined) {
    return yield* new ChangeRefused({ id, message: `${label(read, property)} isn't a property, so ${so}.` })
  }
  return { property, place }
})

// A type that may serve as an expected type: any type, not in the trash.
export const requireExpectedType = Effect.fnUntraced(function*(read: Read, typeId: string) {
  const type = yield* require(read, typeId)
  if (!read.isType(type)) {
    return yield* new ChangeRefused({ id: typeId, message: `Only a type can be an expected type: ${label(read, type)} isn't one.` })
  }
  yield* requireNotTrashed(read, type, "linked")
  return type
})

export const decodeName = Effect.fnUntraced(
  function*(name: string, rule: typeof ObjectName | typeof RequiredName | typeof TypeName) {
    return yield* Schema.decodeEffect(rule)(name.trim()).pipe(
      Effect.mapError((error) => new InvalidName({ name, message: error.message }))
    )
  }
)
