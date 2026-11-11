// What the operations that make or change a text share: the rules for a text and its format, and
// the events that create a text (docs/model.md, "Text" and "Format").
import { Effect, Schema } from "effect"
import { ChangeRefused, InvalidValue } from "../../Errors.ts"
import { draft, type Draft } from "../../Lake.ts"
import { keyAfter } from "../../Order.ts"
import type { LakeObject, Read } from "../../Read.ts"
import { formatTypeIds, SystemTypeId } from "../../SystemObjects.ts"
import { Text } from "../../Text.ts"
import { label, require, tag } from "./checks.ts"
import { typeAdded } from "./types.ts"

// The text, checked against the rules for texts (Text.ts). The refusal never repeats the text.
export const decodeText = Effect.fnUntraced(function*(text: string) {
  return yield* Schema.decodeEffect(Text)(text).pipe(
    Effect.mapError((error) => new InvalidValue({ value: "", message: error.message }))
  )
})

const formatNames = [...formatTypeIds].map((id) => `#${id.replace(/^system:/, "")} (${id})`).join(", ")

// One of the formats. A document has no default format: whoever creates it names one.
export const requireFormat = Effect.fnUntraced(function*(read: Read, formatId: string, id: string) {
  const format = yield* require(read, formatId)
  if (!formatTypeIds.has(format.id)) {
    return yield* new ChangeRefused({
      id,
      message: `${label(read, format)} isn't a format. A text's format is one of ${formatNames}.`
    })
  }
  return format
})

// A text that isn't in the trash.
export const requireText = Effect.fnUntraced(function*(read: Read, id: string, change: string) {
  const object = yield* require(read, id)
  if (!read.isText(object)) {
    return yield* new ChangeRefused({ id, message: `${label(read, object)} isn't a text, so it can't ${change}.` })
  }
  if (object.trashed) {
    return yield* new ChangeRefused({
      id,
      message: `${label(read, object)} is in the trash, so it can't ${change}. Restore it first.`
    })
  }
  return object
})

// The order key of a text's format among its types: after `#text`'s, which Schema.ts gives every
// new object.
export const formatOrder = keyAfter("a0")

// The events that create a text with its format, its words and its name, which the caller has
// checked. A text's name is empty unless given.
export const textCreated = (id: string, formatId: string, text: string, name = ""): Array<Draft> => [
  draft("v1.ObjectCreated", { id, typeId: SystemTypeId.text, name }),
  draft("v1.ObjectTypeAdded", { id, typeId: formatId, order: formatOrder }),
  draft("v1.TextSet", { id, text })
]

// The events that create an individual object of a type the caller has checked
// (checks.ts, `requireOpenType`), with its name. With `#text` or a type under it the object is a
// text: it gets `#text`, the format named and the type, and its words start empty (docs/model.md,
// "Text"). Any other type takes no format. Objects.create and a new object made as a value
// (values.ts) both make an object this way, so a note is the same however it is made.
export const individualCreated = Effect.fnUntraced(function*(
  read: Read,
  id: string,
  type: LakeObject,
  name: string,
  formatId: string | undefined
) {
  if (!read.isTextType(type.id)) return [draft("v1.ObjectCreated", { id, typeId: type.id, name })]
  if (formatId === undefined) {
    return yield* new ChangeRefused({
      id: type.id,
      message: `${tag(type)} makes the new object a text, and a text needs a format: name one.`
    })
  }
  yield* requireFormat(read, formatId, type.id)
  return [
    ...textCreated(id, formatId, "", name),
    // `#text` itself is on every text already.
    ...(type.id === SystemTypeId.text
      ? []
      : [draft("v1.ObjectTypeAdded", { id, typeId: type.id, order: keyAfter(formatOrder) })])
  ]
})

// A new text's ID and the events that create it, without a name, after checking the text and its
// format.
export const newText = Effect.fnUntraced(function*(
  read: Read,
  newId: Effect.Effect<string>,
  input: { readonly text: string; readonly formatId: string },
  id: string
) {
  yield* requireFormat(read, input.formatId, id)
  const text = yield* decodeText(input.text)
  const created = yield* newId
  return { id: created, events: textCreated(created, input.formatId, text) }
})

// The events that give a text another format in place of the one it has.
// It goes at the end of the text's types. A text that a merge left with two formats ends up with
// the one given.
export const formatChanged = (read: Read, object: LakeObject, formatId: string): Array<Draft> => {
  const current = object.typeIds.filter((typeId) => formatTypeIds.has(typeId))
  if (current.length === 1 && current[0] === formatId) return []
  // Adding first means the text never passes through having no format.
  return [
    ...(current.includes(formatId) ? [] : [typeAdded(read, object, formatId)]),
    ...current.filter((typeId) => typeId !== formatId)
      .map((typeId) => draft("v1.ObjectTypeRemoved", { id: object.id, typeId }))
  ]
}
