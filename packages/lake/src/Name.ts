// The naming rules (docs/model.md, "Object" and "Type"). Only the operations
// in Lake.ts apply them, before commit. Event schemas don't, so these rules can
// change without a new event version (see Schema.ts). Operations trim their
// input first, so these schemas check and never transform.
import { Schema } from "effect"

// The name of an ordinary object. It can be empty: a new object starts
// unnamed and shows "Untitled".
export const ObjectName = Schema.String.check(Schema.isTrimmed())

// The name of a relation class or a property, which can't be empty.
export const RequiredName = Schema.String.check(Schema.isTrimmed(), Schema.isNonEmpty({ message: "Enter a name." }))

// Characters are Unicode code points. `Schema.isMaxLength` counts UTF-16 units,
// which would make an emoji two characters. Texts count the same way (Text.ts).
export const characters = (text: string): number => Array.from(text).length

const typeNameMaxCharacters = 100

// The messages are written for people: the web app shows them as they are, and
// MCP clients see them in the tool error.
export const TypeName = Schema.String.check(
  Schema.isTrimmed(),
  Schema.isNonEmpty({ message: "Enter a name." }),
  Schema.isPattern(/^[^#]/, { message: "Leave out the leading \"#\": the name of #books is \"books\"." }),
  Schema.makeFilter((name: string) => characters(name) <= typeNameMaxCharacters, {
    message: `A type name has at most ${typeNameMaxCharacters} characters.`,
    expected: `a name of at most ${typeNameMaxCharacters} characters`
  })
)
