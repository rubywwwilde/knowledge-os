import { readFileSync } from "node:fs"
import { expect, it } from "vitest"
import { collapse, holdsLiteral } from "./PipelineLiteral.ts"

// One case file shared with the module's tests: the field text, the value, the expected verdict and a name.
type Case = {name: string; value: string; text: string; holds: boolean}
const cases = JSON.parse(readFileSync(new URL("../../mdfy-pipeline/tests/fixtures/literal_rule_cases.json", import.meta.url), "utf8")) as Case[]

it("gives every case of the shared file its verdict", () => {
  expect(cases.length).toBeGreaterThan(40)
  expect(cases.filter((c) => holdsLiteral(c.value, c.text) !== c.holds).map((c) => c.name)).toEqual([])
  expect(new Set(cases.map((c) => c.name)).size).toBe(cases.length)
})

it("collapses exactly the characters Python calls whitespace and nothing else", () => {
  expect(collapse(" a \u3000\n b ")).toBe("a b")
  expect(collapse("a\u001cb\u200ac\u2028d\u0085e")).toBe("a b c d e")
  // Not whitespace: a zero-width space, a word joiner, a mongolian vowel separator.
  expect(collapse("a\u200bb\u2060c\u180ed")).toBe("a\u200bb\u2060c\u180ed")
})
