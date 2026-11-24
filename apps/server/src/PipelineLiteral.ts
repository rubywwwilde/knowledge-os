// The one rule for a literal value (SPEC-020): a shown value is a copy of its source, so a match of it in the
// field's source text must not be cut at a word, a joined token, a digit group or a sign.

const whitespace = (code: number) =>
  (code >= 0x09 && code <= 0x0d) || (code >= 0x1c && code <= 0x20) || code === 0x85 || code === 0xa0 ||
  code === 0x1680 || (code >= 0x2000 && code <= 0x200a) || code === 0x2028 || code === 0x2029 || code === 0x202f ||
  code === 0x205f || code === 0x3000
const wordCharacter = /^[\p{L}\p{N}_]$/u
const decimalDigit = /^\p{Nd}$/u
const control = /\p{Cc}/u
const separators = new Set([",", ".", "'", "’", " ", " ", " ", " "])
const joiners = new Set([".", ":", "/", "\\", "@", "#", "%", "&", "=", "?", "~", "+", "-"])
const signs = new Set(["+", "-", "−", "±", "∓"])

/** Characters as code points, so positions and neighbours are those of the specification. */
const characters = (text: string) => Array.from(text)
const isSpace = (char: string | undefined) => char !== undefined && whitespace(char.codePointAt(0)!)
const isWord = (char: string | undefined) => char !== undefined && wordCharacter.test(char)
const isDigit = (char: string | undefined) => char !== undefined && decimalDigit.test(char)

/** Each maximal run of whitespace becomes one U+0020, and the ends are trimmed. */
export function collapse(text: string) {
  const out: string[] = []
  let pending = false
  for (const char of characters(text)) {
    if (isSpace(char)) {
      pending = out.length > 0
    } else {
      if (pending) out.push(" ")
      pending = false
      out.push(char)
    }
  }
  return out.join("")
}

/** Whether the value is a whole, uncut copy of some range of the field's source text. */
export function holdsLiteral(value: string, text: string) {
  if (value === "" || control.test(value) || collapse(value) !== value) return false
  const words = value.split(" ").map(characters)
  const last = characters(value).at(-1)
  const first = characters(value)[0]
  const source = characters(text)
  for (let a = 0; a < source.length; a++) {
    if (isSpace(source[a])) continue
    let at = a
    let matched = true
    for (const [index, word] of words.entries()) {
      if (!word.every((char, offset) => source[at + offset] === char)) {
        matched = false
        break
      }
      at += word.length
      if (index < words.length - 1) {
        if (!isSpace(source[at])) {
          matched = false
          break
        }
        while (isSpace(source[at])) at++
      }
    }
    if (!matched) continue
    const [p1, p2, n1, n2] = [source[a - 1], source[a - 2], source[at], source[at + 1]]
    const cut = isWord(p1) || isWord(n1) ||
      (p1 !== undefined && joiners.has(p1) && isWord(p2)) || (n1 !== undefined && joiners.has(n1) && isWord(n2)) ||
      (isDigit(first) && p1 !== undefined && (signs.has(p1) || (separators.has(p1) && isDigit(p2)))) ||
      (isDigit(last) && n1 !== undefined && separators.has(n1) && isDigit(n2))
    if (!cut) return true
  }
  return false
}
