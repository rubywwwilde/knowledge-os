import { assert, describe, it } from "@effect/vitest"
import { createHash } from "node:crypto"
import { resolver } from "./Citation.ts"
import type { AnswerPassage, GraphFact } from "./McpAnswer.ts"

const hash = (s: string) => createHash("sha256").update(s).digest("hex")
const digest = hash("original bytes")
const contentId = `sha256:${digest}`
const words = ["Hello again", "Привет, Луна!", "Hello 🌙"]
const literals = ["Hello again", "Привет&#44; Луна&#33;", "Hello 🌙"]
const transcript = words.join("\n")
const text = words.join(" ")
const rows = literals.map((literal, index) => {
  const anchor = `speech-s${index + 1}`
  return `- <a id="${anchor}"></a>[0:00:0${index}.${index * 100 || "000"}](#${anchor}) ${literal}\n`
})
const records = words.map((word, i) => {
  const offset = Buffer.byteLength(words.slice(0, i).join("\n")) + (i ? 1 : 0)
  return `s${i + 1} ${i * 1100} ${i * 1100 + 600} ${offset} ${offset + Buffer.byteLength(word)}\n`
}).join("")
const before = "## Time Contents\n\n- [0:00:00.000](#speech-s1)\n\n## Transcript\n\n"
const after = `\n<!-- mdfy-speech-timeline-v1\n${records}-->\n`
const body = before + rows.join("") + after
const header = `---\nkind: media\nsha256: ${digest}\nduration_ms: 3000\naudio_stream: 0\n`
const base = header + `speech_timeline_version: 1\ntranscript_sha256: ${hash(transcript)}\ntimeline_sha256: ${hash(records + "3000 0\n")}\n---\n\n${body}`

function harness(version: number, payload = body) {
  const guide = version === 1 ? "<!--mdfy-v3-0-guide-->\n## Contents\n\n<!--mdfy-v3-0-guide-end-->\n" : ""
  const wrap = (n: number, part: string) => {
    const anchor = `mdfy-v3-0-f${n}`
    return `<!--mdfy-v3-0-open-f${n}--><a id="${anchor}"></a>\n` +
      (version === 2 ? `^${anchor}\n\n` : "") + part + `<!--mdfy-v3-0-close-f${n}-->\n`
  }
  const split = payload.indexOf("s2 1100")
  return header + `enrich_format_version: ${version}\nsource_sha256: sha256:${hash(payload)}\nsource_bytes: ${Buffer.byteLength(payload)}\n---\n\n` +
    guide + wrap(1, before) + wrap(2, payload.slice(before.length, split)) + wrap(3, payload.slice(split))
}

const fixture = (markdown: string, changes: Partial<typeof AnswerPassage.Type> = {}) => {
  const sha256 = hash(markdown)
  const locate = resolver(contentId, { found: true, markdown, sha256, epoch: 2, final: true, describe: { state: "done" } })
  const bytes = Buffer.from(markdown)
  const offset = bytes.indexOf(literals[0]!)
  const range = { offset, bytes: bytes.indexOf(literals[2]!) + Buffer.byteLength(literals[2]!) - offset }
  const passage: typeof AnswerPassage.Type = {
    n: 1, cited: true, contentId, note: { contentId: `sha256:${sha256}`, epoch: 2 },
    unitId: "f2", anchor: null, range, fileIds: ["selected"], kind: "media", topic: null,
    context: "", text, truncated: false, sentBytes: Buffer.byteLength(text), sentWhole: true, origin: "search",
    objects: [], author: null, ...changes
  }
  return (claim: string, facts: Array<typeof GraphFact.Type> = []) => locate(passage, {
    id: "s1", text: claim, cites: [1], facts: [1], kinds: [], marks: [], overflow: false, check: "supported", links: null
  }, facts)
}

describe("verified positions in a cited note", () => {
  for (const [name, markdown] of [["base", base], ["format 1", harness(1)], ["format 2", harness(2)]] as const) {
    it(`resolves individual statements and decoded UTF-8 ranges in ${name}`, () => {
      const locate = fixture(markdown)
      for (const [i, claim] of ["Hello again", "Quoted «привет,  Луна!»", "Quoted “Hello 🌙”"].entries()) {
        const result = locate(claim)
        assert.deepStrictEqual(result, {
          passage: 1, kind: "time", startMs: i * 1100, endMs: i * 1100 + 600, segment: i + 1,
          noteRange: { offset: Buffer.from(markdown).indexOf(literals[i]!), bytes: Buffer.byteLength(literals[i]!) }
        })
      }
      for (const claim of ["A greeting", "Hello", "“Hello again” and “Луна!”", "“again Привет”"]) {
        const result = locate(claim)
        assert.deepInclude(result, { kind: "passage", reason: "ambiguous" })
        if (result.kind === "passage") assert.deepStrictEqual(result.choices?.map((choice) => choice.startMs), [0, 1100, 2200])
      }
    })
  }

  it("uses only the quote of a listed fact on the cited passage", () => {
    const fact: typeof GraphFact.Type = {
      n: 1, passage: 1, quote: "Луна!", subject: { objectId: "o1", name: "X", type: "person" },
      relation: "called", object: null, valueKind: "text", value: "moon", validFrom: null, validTo: null,
      timeKind: "none", current: true, assertion: "a", origin: "model", cited: true, author: null
    }
    const locate = fixture(harness(2))
    assert.deepInclude(locate("A greeting", [fact]), { kind: "time", segment: 2 })
    assert.deepInclude(locate("Hello again", [fact]), { kind: "passage", reason: "ambiguous" })
    assert.deepInclude(locate("A greeting", [{ ...fact, passage: 2 }]), { kind: "passage", reason: "ambiguous" })
  })

  it("offers only rows inside the sent prefix, including escaped punctuation on a cut row", () => {
    const sent = "Hello again Привет,"
    const locate = fixture(harness(1), { text: "Hello", sentBytes: Buffer.byteLength(sent), sentWhole: false, truncated: true })
    const result = locate("Hello 🌙")
    assert.deepInclude(result, { kind: "passage", reason: "ambiguous" })
    if (result.kind === "passage") {
      assert.lengthOf(result.choices!, 2)
      assert.strictEqual(result.choices?.[1]?.noteRange.bytes, Buffer.byteLength("Привет&#44;"))
    }
    assert.deepInclude(locate("Привет,"), { kind: "time", segment: 2 })
  })

  it("does not select a single spoken row for a claim outside the sent prefix", () => {
    const locate = fixture(base, { text: "Hello", sentBytes: 11, sentWhole: false, truncated: true })
    assert.deepInclude(locate("Hello again."), { kind: "time", segment: 1 })
    assert.deepInclude(locate("Hello 🌙"), { kind: "passage", reason: "no_location" })
    assert.deepInclude(locate("Hello again 72"), { kind: "passage", reason: "no_location" })
  })

  it("refuses mismatched identities, geometry, clocks, framing and projection", () => {
    for (const invalid of [
      base.replace(digest, hash("another")), base.replace(hash(transcript), hash("wrong")),
      harness(2).replace("^mdfy-v3-0-f2", "^mdfy-v3-0-f3"), harness(1).replace(hash(body), hash("wrong")),
      harness(1, body.replace("s2 1100 1700", "s2 1100 2400")), harness(2, body.replace("s3 2200 2800", "s3 2200 3001")),
      harness(2, body.replace("s2 1100 1700 12", "s2 1100 1700 11")), harness(1, body.replace("0:00:02.200", "0:00:02.201"))
    ]) assert.deepInclude(fixture(invalid)("Hello again"), { kind: "passage", reason: "invalid_location" })
    for (const bad of [{ sentBytes: 10 }, { text: "Hello!" }, { range: { offset: 2, bytes: 0 } }]) {
      assert.deepInclude(fixture(base, bad)("Hello again"), { kind: "passage", reason: "invalid_location" })
    }
    assert.deepInclude(fixture(base, { note: { contentId: `sha256:${hash(base)}`, epoch: 3 } })("Hello again"),
      { kind: "unavailable", reason: "changed" })
  })

  it("keeps page and text precision distinct", () => {
    assert.deepStrictEqual(fixture(base, { kind: "pdf", page: { first: 3, last: 3 } })("claim"),
      { kind: "page", number: 3, passage: 1 })
    assert.deepInclude(fixture(base, { kind: "pdf", page: { first: 3, last: 4 } })("claim"), { kind: "passage" })
    assert.deepInclude(fixture(base, { kind: "text" })("claim"), { kind: "text" })
  })
})
