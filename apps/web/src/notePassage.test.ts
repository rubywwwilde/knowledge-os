import { assert, describe, it } from "@effect/vitest"
import { judge, moveToRows, unitsOf } from "./notePassage.ts"

const bytes = (text: string): number => new TextEncoder().encode(text).length

// The passage `part` of `whole` as the search names it: UTF-8 bytes of the note.
const named = (whole: string, part: string) => {
  const index = whole.indexOf(part)
  return { at: bytes(whole.slice(0, index)), bytes: bytes(part) }
}

describe("a passage's bytes as units of the note's text", () => {
  it("is the same range in ASCII", () => {
    assert.deepStrictEqual(unitsOf("hello world", 6, 5), { start: 6, end: 11 })
  })

  it("counts two bytes for each Cyrillic letter", () => {
    const note = "Договор поставки. Срок: 30 дней."
    const { at, bytes: length } = named(note, "Срок: 30 дней.")
    assert.deepStrictEqual(unitsOf(note, at, length), { start: note.indexOf("Срок"), end: note.length })
  })

  it("counts three bytes for a character such as the euro sign", () => {
    const note = "Price: €100, paid."
    const { at, bytes: length } = named(note, "paid.")
    assert.deepStrictEqual(unitsOf(note, at, length), { start: note.indexOf("paid."), end: note.length })
  })

  it("counts a surrogate pair as one character of four bytes and two units", () => {
    const note = "Note 😀 then Срок"
    const { at, bytes: length } = named(note, "then Срок")
    const units = unitsOf(note, at, length)
    assert.deepStrictEqual(units, { start: note.indexOf("then"), end: note.length })
    assert.strictEqual(bytes("😀"), 4)
    assert.strictEqual(unitsOf(note, bytes("Note "), 4)?.end, "Note 😀".length)
  })

  it("refuses a boundary inside a character", () => {
    const note = "a😀b"
    assert.strictEqual(unitsOf(note, 2, 1), undefined)
    assert.strictEqual(unitsOf(note, 1, 2), undefined)
    assert.strictEqual(unitsOf("aЖb", 2, 1), undefined)
  })

  it("refuses a range past the end", () => {
    assert.strictEqual(unitsOf("abc", 2, 5), undefined)
    assert.strictEqual(unitsOf("abc", 4, 0), undefined)
    assert.strictEqual(unitsOf("abc", -1, 1), undefined)
    assert.deepStrictEqual(unitsOf("abc", 0, 3), { start: 0, end: 3 })
  })
})

describe("what the panel does with a passage", () => {
  const note = "0123456789"

  it("marks a passage inside the part shown", () => {
    assert.deepStrictEqual(judge(note, 10, 2, 3), { kind: "marked", start: 2, end: 5 })
  })

  it("says a passage that starts at or after the cut is past it", () => {
    assert.deepStrictEqual(judge(note, 6, 6, 2), { kind: "past_cut" })
    assert.deepStrictEqual(judge(note, 6, 8, 1), { kind: "past_cut" })
  })

  it("marks a passage across the cut up to it", () => {
    assert.deepStrictEqual(judge(note, 6, 4, 4), { kind: "marked", start: 4, end: 6 })
  })

  it("marks up to the start of a surrogate pair that the cut splits", () => {
    const text = "abcd😀ef"
    // The cut falls between the two halves of the pair: the shown text ends with a lone high surrogate.
    const shown = "abcd😀".length - 1
    assert.deepStrictEqual(judge(text, shown, 1, bytes("bcd😀e")), { kind: "marked", start: 1, end: 4 })
    // A passage that starts at the pair is past the cut.
    assert.deepStrictEqual(judge(text, shown, 4, 4), { kind: "past_cut" })
  })

  it("can't place what lies outside the note or inside a character", () => {
    assert.deepStrictEqual(judge(note, 10, 8, 9), { kind: "unplaced" })
    assert.deepStrictEqual(judge("a😀", 3, 2, 1), { kind: "unplaced" })
  })
})

describe("a passage that meets rows drawn as other text", () => {
  const rows = [{ start: 10, end: 20 }, { start: 30, end: 40 }]

  it("moves a boundary inside a row to the row's start or end", () => {
    assert.deepStrictEqual(moveToRows({ start: 15, end: 35 }, rows), { start: 10, end: 40 })
  })

  it("keeps a boundary in other text, and one on a row's edge", () => {
    assert.deepStrictEqual(moveToRows({ start: 5, end: 25 }, rows), { start: 5, end: 25 })
    assert.deepStrictEqual(moveToRows({ start: 10, end: 20 }, rows), { start: 10, end: 20 })
  })

  it("moves both boundaries of a passage inside one row to the row's edges", () => {
    assert.deepStrictEqual(moveToRows({ start: 12, end: 18 }, rows), { start: 10, end: 20 })
  })
})
