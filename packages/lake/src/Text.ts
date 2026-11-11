// The rules for a text's text (docs/model.md, "Text"). Only the operations apply them, before
// commit; `v1.TextSet` checks only its shape, so these rules can change without a new event
// version (see Schema.ts).
import { Schema } from "effect"
import { characters } from "./Name.ts"

// *For now*: a text has at most this many characters, counted as Name.ts counts them.
export const textMaxCharacters = 4096

// A text is stored exactly as given: no trimming and no Unicode normalisation. It may be empty, as
// a new note is before anything is written in it. Line breaks, tabs,
// control and bidi characters are allowed. NUL and lone surrogates are refused: a lone surrogate
// can't be stored as it is, since its UTF-8 is that of U+FFFD. A refusal never repeats the text,
// which can be long.
export const Text = Schema.String.check(
  Schema.makeFilter((text: string) => !text.includes("\u0000"), {
    message: "A text can't contain the NUL character (U+0000).",
    expected: "a text without NUL"
  }),
  Schema.makeFilter((text: string) => text.isWellFormed(), {
    message: "A text can't contain a lone surrogate, half of a UTF-16 pair.",
    expected: "a well-formed text"
  }),
  Schema.makeFilter(
    (text: string) => {
      const count = characters(text)
      return count <= textMaxCharacters || `too long for a text: ${count} of ${textMaxCharacters} characters`
    },
    { expected: `a text of at most ${textMaxCharacters} characters` }
  )
)
