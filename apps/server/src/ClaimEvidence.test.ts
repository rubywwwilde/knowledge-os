import { assert, it } from "@effect/vitest"
import { Schema } from "effect"
import { AnswerGraph, AnswerStatement } from "./McpAnswer.ts"

it("decodes a published span separately from a review candidate and keeps earlier answers readable", () => {
  const proof = {
    fileId: "f", contentId: "c", noteContentId: "note", epoch: 2, unit: "segment:3",
    location: { anchor: "speech-s3", start: 18, end: 36, startMs: 100, endMs: 200 },
    byteSpace: "transcript", start: 18, end: 26, quote: "I agree.", wording: "I agree.",
    speaker: "Sam", actor: "Sam", basis: "explicit", kind: "decision", dates: [], negated: false
  }
  const fact = {
    n: 1, subject: { objectId: "t", name: "Proposal", type: "task" }, relation: "assigned_to",
    object: { objectId: "p", name: "Sam", type: "person" }, value: null, valueKind: "object", passage: 1,
    quote: proof.quote, validFrom: null, validTo: null, timeKind: "none", current: true, assertion: "a-2",
    origin: "model", cited: true, author: null
  }
  const graph = { state: "used", seeds: { named: 1, owner: false, passages: 0 }, objectsVisited: 2, facts: [fact] }
  const exact = (input: unknown): unknown => Schema.decodeUnknownSync(AnswerGraph)(input)
  assert.deepStrictEqual(exact(graph), graph)
  const reply = {
    ...graph, facts: [{ ...fact, verified: true, evidence: proof }],
    review: [{ passage: 1, alternatives: ["same_person", "different_people"], reason: "identity_uncertain", evidence: proof }]
  }
  assert.deepStrictEqual(exact(reply), reply)
  assert.throws(() => exact({ ...reply, facts: [{ ...fact, evidence: { ...proof, byteSpace: "note" } }] }))
})

it("preserves an unresolved date and its alternatives beside the cited action", () => {
  const statement = { id: "s1", text: "Send it by 15 May.", cites: [1], facts: [1], kinds: ["date"], marks: [], overflow: false,
    check: "unresolved", qualifier: { reason: "date_conflict", alternatives: ["15 May", "17 May"], passages: [1] }, links: null } as const
  assert.deepStrictEqual(Schema.decodeUnknownSync(AnswerStatement)(statement), statement)
})
