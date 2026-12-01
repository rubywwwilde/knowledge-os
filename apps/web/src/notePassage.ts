// Where a passage a search found lies in the note the Note panel shows (SPEC-066, section 5).
//
// A search names a passage by UTF-8 bytes of the note's Markdown; the panel's text is a JavaScript
// string. `unitsOf` turns the one into the other by walking the code points, and `judge` decides
// what the panel does with the passage, given the part of the note it shows. `domRange` finds the
// passage's characters in the drawn note. Only the last touches the page.

export interface Units {
  readonly start: number
  readonly end: number
}

const bytesOf = (code: number): number => code < 0x80 ? 1 : code < 0x800 ? 2 : code < 0x10000 ? 3 : 4

// `[at, at + bytes)` of the note's UTF-8 as `[start, end)` in UTF-16 units of `markdown`, or
// undefined when `at` or `at + bytes` lies past the note's end or inside a character. The note is
// walked once and never copied. A lone surrogate counts 3 bytes, as the UTF-8 encoder writes it
// (U+FFFD).
export const unitsOf = (markdown: string, at: number, bytes: number): Units | undefined => {
  if (!Number.isSafeInteger(at) || !Number.isSafeInteger(bytes) || at < 0 || bytes < 0) return undefined
  const stop = at + bytes
  let offset = 0
  let start: number | undefined = at === 0 ? 0 : undefined
  if (stop === 0) return { start: 0, end: 0 }
  for (let index = 0; index < markdown.length;) {
    const code = markdown.codePointAt(index)!
    offset += bytesOf(code)
    index += code > 0xffff ? 2 : 1
    if (start === undefined) {
      if (offset > at) return undefined
      if (offset === at) start = index
    }
    if (offset >= stop) return offset === stop && start !== undefined ? { start, end: index } : undefined
  }
  return undefined
}

export type Verdict =
  | { readonly kind: "marked"; readonly start: number; readonly end: number }
  // The passage can't be placed in the note: past its end or inside a character.
  | { readonly kind: "unplaced" }
  // The passage starts at or after the cut of the part shown.
  | { readonly kind: "past_cut" }

// What the panel does with a passage. `shownLength` is the length in UTF-16 units of the part of
// `markdown` the panel shows (`cutNote`'s text). The cut is a boundary: a passage that reaches
// past it is marked up to it, and when the cut falls between the two halves of a surrogate pair,
// up to the start of that pair, so the mark never ends on a lone surrogate.
export const judge = (markdown: string, shownLength: number, at: number, bytes: number): Verdict => {
  const units = unitsOf(markdown, at, bytes)
  if (units === undefined) return { kind: "unplaced" }
  let limit = Math.min(shownLength, markdown.length)
  if (limit < markdown.length && limit > 0) {
    const last = markdown.charCodeAt(limit - 1)
    const next = markdown.charCodeAt(limit)
    if (last >= 0xd800 && last <= 0xdbff && next >= 0xdc00 && next <= 0xdfff) limit -= 1
  }
  if (units.start >= limit && units.start < markdown.length) return { kind: "past_cut" }
  const end = Math.min(units.end, limit)
  return { kind: "marked", start: units.start, end }
}

// A row of the generated Contents, which the panel draws as other text than its Markdown.
export interface Span {
  readonly start: number
  readonly end: number
}

// A boundary inside such a row moves to the row's start, for the passage's start, or its end, for
// the passage's end; a boundary in any other text stays where it is.
export const moveToRows = (units: Units, rows: ReadonlyArray<Span>): Units => {
  let { start, end } = units
  for (const row of rows) {
    if (row.start < units.start && units.start < row.end) start = row.start
    if (row.start < units.end && units.end < row.end) end = row.end
  }
  return { start, end }
}

// The place, in the drawn note, of the characters `[start, end)` of its Markdown. The drawn note
// is `root`: its direct children that carry `data-md-start` and `data-md-end` are the parts that
// stand for a slice of the Markdown (a plain slice, or a Contents row drawn as other text, which
// carries `data-md-row`); a root with no such part is one slice from 0. Nothing is rewritten.
export const domRange = (root: HTMLElement, start: number, end: number): Range | undefined => {
  if (!(start < end)) return undefined
  const parts = Array.from(root.querySelectorAll<HTMLElement>(":scope > [data-md-start]"))
    .map((element) => ({
      element,
      start: Number(element.dataset["mdStart"]),
      end: Number(element.dataset["mdEnd"]),
      row: element.dataset["mdRow"] !== undefined
    }))
  const range = root.ownerDocument.createRange()
  const point = (node: HTMLElement, from: number, offset: number): [Node, number] | undefined => {
    const walker = root.ownerDocument.createTreeWalker(node, NodeFilter.SHOW_TEXT)
    let left = offset - from
    let text = walker.nextNode()
    let last: Node | undefined
    while (text !== null) {
      const length = text.nodeValue?.length ?? 0
      if (left <= length) return [text, left]
      left -= length
      last = text
      text = walker.nextNode()
    }
    return last === undefined ? undefined : [last, last.nodeValue?.length ?? 0]
  }
  if (parts.length === 0) {
    const from = point(root, 0, start)
    const to = point(root, 0, end)
    if (from === undefined || to === undefined) return undefined
    range.setStart(...from)
    range.setEnd(...to)
    return range
  }
  const first = parts.find((part) => part.start <= start && start < part.end)
  const last = parts.find((part) => part.start < end && end <= part.end)
  if (first === undefined || last === undefined) return undefined
  if (first.row) range.setStartBefore(first.element)
  else {
    const from = point(first.element, first.start, start)
    if (from === undefined) return undefined
    range.setStart(...from)
  }
  if (last.row) range.setEndAfter(last.element)
  else {
    const to = point(last.element, last.start, end)
    if (to === undefined) return undefined
    range.setEnd(...to)
  }
  return range
}
