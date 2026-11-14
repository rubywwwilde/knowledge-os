import { assert, describe, it } from "@effect/vitest"
import { matchesWords, sameName, startsWithTyped } from "./names.ts"

// The name as Finder writes it: "Ё" and "й" as a letter and a combining mark (NFD).
const typed = "Ёжик в тумане, йога.md"
const finder = typed.normalize("NFD")

describe("comparing a name with what was typed", () => {
  it("takes a letter written as one code point and as a letter with a mark for the same letter", () => {
    assert.notStrictEqual(finder, typed)
    assert.isTrue(matchesWords(finder, "ёжик"))
    assert.isTrue(matchesWords(finder, "йога тум"))
    assert.isTrue(matchesWords(typed, "ёжик".normalize("NFD")))
    assert.isTrue(startsWithTyped(finder, "Ёж"))
    assert.isTrue(sameName(finder, ` ${typed.toLocaleUpperCase()} `))
  })

  it("keeps different letters different: a mark is not dropped", () => {
    assert.isFalse(matchesWords(finder, "ежик"))
    assert.isFalse(sameName("Ежик", "Ёжик".normalize("NFD")))
  })

  it("finds a name when every word typed starts one of its words, in any order and case", () => {
    assert.isTrue(matchesWords("Frank Herbert", "her fr"))
    assert.isTrue(matchesWords("Frank Herbert", "  "))
    assert.isFalse(matchesWords("Frank Herbert", "erb"))
    assert.isFalse(matchesWords("Frank Herbert", "frank herbert jr"))
  })
})
