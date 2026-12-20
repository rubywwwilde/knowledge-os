import { assert, it } from "@effect/vitest"
import { Option } from "effect"
import { marksOf, readWritten } from "./search.ts"

it("keeps the literal quotation, deadline basis and review when decoding the Web answer", () => {
  const evidence = {
    fileId: "f", contentId: "c", noteContentId: "note", epoch: 2, unit: "fragment:3",
    location: { anchor: "a-f3", start: 8, end: 14 },
    byteSpace: "body" as const, start: 8, end: 14, quote: "15 May", wording: "15 May",
    basis: "derived" as const, dates: [{ written: "15 May", kind: "value", reference: "2030-02-21", rule: "modified_time_weak",
      resolved: "2030-05-15", through: "2030-05-15", inferred: true, uncertain: true }]
  }
  const graph = {
    state: "used", facts: [{ n: 1, relation: "due_date", passage: 1, current: true, verified: true, evidence }],
    review: [{ passage: 1, alternatives: ["same_person", "different_people"], reason: "identity_uncertain", evidence }]
  }
  const read = readWritten({
    operationId: "test", searchOperationId: "search", searchReused: false,
    answer: { state: "answered", statements: [], missing: null, removed: 0, removedMeaning: 0,
      meaningCheck: { state: "not_run" }, graph, passages: [] }
  })
  assert.deepStrictEqual(Option.getOrThrow(read).answer.graph, graph)
})

it("keeps unresolved date alternatives beside the statement", () => {
  const statement = { id: "s1", text: "Send it by 15 May.", cites: [1], facts: [1], kinds: ["date"],
    check: "unresolved", qualifier: { reason: "date_conflict", alternatives: ["15 May", "17 May"], passages: [1] }, links: null } as const
  const read = readWritten({
    operationId: "test", searchOperationId: "search", searchReused: false,
    answer: { state: "answered", statements: [statement], missing: null, removed: 0, removedMeaning: 0,
      meaningCheck: { state: "done" }, graph: { state: "used", facts: [] }, passages: [] }
  })
  const first = Option.getOrThrow(read).answer.statements[0]!
  assert.deepStrictEqual(first, statement)
  assert.deepStrictEqual(marksOf(first), ["joined through the graph", "Unresolved date · 15 May / 17 May"])
})

for (const evidenceStatus of ["changed", "unavailable"] as const) {
  it("displays the proof warning on the affected statement when the source is " + evidenceStatus, () => {
    const evidence = {
      fileId: "f", contentId: "c", noteContentId: "note", epoch: 2, unit: "fragment:3",
      location: { anchor: "a-f3", start: 8, end: 14 },
      byteSpace: "body" as const, start: 8, end: 14, quote: "15 May", wording: "15 May"
    }
    const graph = {
      state: "used", facts: [{ n: 1, passage: 1, verified: false, current: false, evidenceStatus, evidence }],
      review: [{ reason: "date_conflict", passage: 1, alternatives: ["15 May", "19 May"], evidence, evidenceStatus }]
    }
    const statement = { id: "s1", text: "Deliver by 15 May.", cites: [1], facts: [1], kinds: ["date"],
      check: "unavailable", evidenceStatus, links: null }
    const answer = Option.getOrThrow(readWritten({
      operationId: "test", searchOperationId: "search", searchReused: false,
      answer: { state: "answered", statements: [statement], missing: null, removed: 0, removedMeaning: 0,
        meaningCheck: { state: "done" }, graph, passages: [] }
    })).answer
    assert.deepStrictEqual(answer.graph, graph)
    assert.deepStrictEqual(marksOf(answer.statements[0]!), ["joined through the graph", evidenceStatus === "changed"
      ? "Source changed · request a fresh answer" : "Source could not be verified"])
  })
}
