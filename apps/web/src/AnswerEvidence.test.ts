import { assert, it } from "@effect/vitest"
import { createComponent } from "solid-js"
import { renderToString } from "solid-js/web"
import { AnswerEvidence } from "./AnswerEvidence.tsx"

const evidence = {
  fileId: "f", contentId: "c1", noteContentId: "note", epoch: 0, unit: "fragment:1", byteSpace: "body" as const,
  location: { anchor: "f1", start: 0, end: 54 }, start: 0, end: 54,
  quote: "Iris Fenn will print the badges by Friday, 4 December.", wording: "Iris Fenn will print the badges by Friday, 4 December."
}
const day = { written: "20 May 2031", kind: "starts", reference: null, rule: "none", resolved: "2031-05-20", through: "2031-05-20",
  inferred: false, uncertain: false }
const alternatives = [{ value: "Friday", asWritten: "Friday", contentId: "c1" }, { value: "2026-12-04", asWritten: "4 December", contentId: "c1" }]

// The text a person reads under the answer for one fact.
const shown = (marks: ReadonlyArray<string>, fact: { readonly alternatives?: ReadonlyArray<unknown> }, more = {}) =>
  renderToString(() => createComponent(AnswerEvidence, {
    graph: { state: "used", facts: [{ n: 1, passage: 1, relation: "due_date", current: true, verified: true, marks, ...fact,
      evidence: { ...evidence, marks, ...more } }] }
  })).replace(/<[^>]*>/g, "").replaceAll("&quot;", "\"")

it("calls the writings of a date a conflict only when the fact is marked so, and shows them as the note writes them", () => {
  const beside = shown(["date_unresolved"], { alternatives })
  assert.include(beside, "Also written · Friday / 4 December")
  assert.notInclude(beside, "Date conflict")
  assert.include(shown(["date_conflict"], { alternatives }), "Date conflict · Friday / 4 December")
})

it("shows an alternative without its words by its value, a plain one as it is, and never as JSON", () => {
  const text = shown(["date_conflict"], { alternatives: ["15 May", { value: "2026-05-17", contentId: "c1" }, { contentId: "c1" }] })
  assert.include(text, "Date conflict · 15 May / 2026-05-17")
  assert.notInclude(text, "{")
})

it("shows the words of a date left out also beside a date the fact keeps", () => {
  const asWritten = "20 May 2031 | 15 April"
  assert.include(shown(["date_unresolved"], {}, { asWritten, dates: [day] }), "As written · 20 May 2031 | 15 April")
  assert.notInclude(shown([], {}, { asWritten: "20 May 2031", dates: [day] }), "As written · 20 May 2031 ·")
})
