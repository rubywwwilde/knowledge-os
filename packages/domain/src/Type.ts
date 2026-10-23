// A type is a class of objects, shown as a tag such as `#books` (see docs/model.md).
import { Schema } from "effect"

// The format is not checked here: an unknown ID, well-formed or not, gets the same
// "no such type" error, which lists the types that exist.
export const TypeId = Schema.String.pipe(Schema.brand("TypeId")).annotate({
  description: "The ID of a type, as returned by get_schema or create_type"
})
export type TypeId = typeof TypeId.Type

// Characters are Unicode code points. `Schema.isMaxLength` counts UTF-16 units, which would
// make an emoji two characters.
const typeNameMaxCharacters = 100

// Surrounding whitespace is dropped. An empty name, a name that starts with the tag's `#`
// and a name longer than 100 characters are refused. The messages are written for people:
// the web app shows them as they are, and MCP clients see them in the tool error.
export const TypeName = Schema.Trim.check(
  Schema.isNonEmpty({ message: "Enter a name." }),
  Schema.isPattern(/^[^#]/, { message: "Leave out the leading \"#\": the name of #books is \"books\"." }),
  Schema.makeFilter((name: string) => Array.from(name).length <= typeNameMaxCharacters, {
    message: `A type name has at most ${typeNameMaxCharacters} characters.`,
    expected: `a name of at most ${typeNameMaxCharacters} characters`
  })
).annotate({
  description: "The type's name, without the leading #, e.g. \"books\""
})

export const Type = Schema.Struct({
  id: TypeId,
  name: Schema.String,
  parentId: Schema.NullOr(TypeId)
})
export type Type = typeof Type.Type

// Names of types are unique ignoring case. SQLite's NOCASE folds ASCII only, so the
// key is computed here and stored next to the name: "Книги" and "книги" collide too.
// JavaScript case-equivalence, not Unicode default full case folding. Lower-casing
// first also brings capital sharp S into the same class as "Straße" and "STRASSE".
export const nameKey = (name: string): string =>
  name.normalize("NFC").toLowerCase().toUpperCase().toLowerCase().normalize("NFC")
