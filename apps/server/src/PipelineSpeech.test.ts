import { createHash } from "node:crypto"
import { readFileSync } from "node:fs"
import { expect, it } from "vitest"
import { verifyNote } from "./PipelineResult.ts"

const hash = (text: string) => createHash("sha256").update(text).digest("hex")
const digest = hash("fictional recording")
const transcription = "Café\nGo."
const timeline = "s1 2100 2700 0 5\ns2 6100 6800 6 9\n"

function note(body: string, enrichment = "", transcript = transcription, index = timeline) {
  const header = "kind: media\nmedia_type: audio/ogg\nsha256: " + digest + "\nsize_bytes: 100\nconverter: whisper\n" +
    "media_kind: audio\ncontainer: ogg\naudio_stream: 1\nduration_ms: 9000\nspeech_timeline_version: 1\n" +
    "transcript_sha256: " + hash(transcript) + "\ntimeline_sha256: " + hash(index + "9000 1\n") + "\n"
  const markdown = "---\n" + header + enrichment + "---\n\n" + body
  return {markdown, sha256: hash(markdown)}
}

const base = "## Time Contents\n\n- [0:00:00.000](#speech-s1)\n\n## Transcript\n\n" +
  '- <a id="speech-s1"></a>[0:00:02.100](#speech-s1) Café\n' +
  '- <a id="speech-s2"></a>[0:00:06.100](#speech-s2) Go&#46;\n\n' +
  "<!-- mdfy-speech-timeline-v1\n" + timeline + "-->\n"
const skipped = {state: "skipped", reason: "speech_text_not_authorized"} as const
const described = {state: "done", model: "fictional-text-model"} as const
const catalog = "speech_guide_version: 1\nenriched_by: fictional-text-model\n"
const guide = "<!--mdfy-speech-guide-->\n\n## Brief\n\n- A fictional greeting [§1](#speech-s1) <!--mdfy-speech-b1-->\n\n" +
  "<!--mdfy-speech-guide-end-->\n\n"
const evidence = '["span",1,1,3,5]\n["guide","b1",null,{"statement":[1]}]\n'

it("checks timed Markdown after the complete response digest", () => {
  expect(verifyNote(note(base), digest, "media", skipped).bodySha256).toEqual(hash(base))
  for (const [original, changed] of [
    ["2100 2700", "2100 2100"],
    ["0:00:02.100", "0:00:02.101"],
    ['id="speech-s2"', 'id="speech-s1"'],
    ["Café", "Cafè"],
    ["6100 6800 6 9", "6100 6800 6 10"],
    ["Go&#46;", "Go&#046;"]
  ]) {
    expect(() => verifyNote(note(base.replace(original!, changed!)), digest, "media", skipped)).toThrow(expect.objectContaining({reason: "invalid_speech_timeline"}))
  }
})

it("verifies guide state, field support and aligned local UTF-8 references", () => {
  const enriched = guide + base.replace(timeline, timeline + evidence)
  expect(verifyNote(note(enriched, catalog), digest, "media", described).bodySha256).toEqual(hash(enriched))
  expect(() => verifyNote(note(enriched, catalog), digest, "media", skipped)).toThrow(expect.objectContaining({reason: "invalid_note_header"}))
  expect(() => verifyNote(note(enriched.replace("1,3,5]", "1,4,5]"), catalog), digest, "media", described)).toThrow(expect.objectContaining({reason: "invalid_speech_timeline"}))
  expect(() => verifyNote(note(enriched.replace("[§1](#speech-s1)", "[§2](#speech-s2)"), catalog),
    digest, "media", described)).toThrow(expect.objectContaining({reason: "invalid_speech_timeline"}))
  expect(() => verifyNote(note(enriched.replace('"statement":[1]', '"statement":[2]'), catalog),
    digest, "media", described)).toThrow(expect.objectContaining({reason: "invalid_speech_timeline"}))
})

it("accepts canonical overflow guide records with a JSON-escaped record type", () => {
  const refs = Array.from({length: 650}, (_, index) => index + 1)
  const transcript = "a".repeat(refs.length)
  const index = "s1 2100 2700 0 " + transcript.length + "\n"
  const spans = refs.map((id) => JSON.stringify(["span", id, 1, id - 1, id])).join("\n")
  const continued = (ids: number[]) => '["guide\\u002dmore","b1","statement",null,' + JSON.stringify(ids) + "]"
  const cut = refs.findIndex((_, i) => Buffer.byteLength(continued(refs.slice(0, i + 1))) > 2048)
  expect(cut).toBeGreaterThan(0)
  const body = (firstCount: number, escape = true) => {
    const records = [continued(refs.slice(0, firstCount)), continued(refs.slice(firstCount))]
    const binding = '["guide","b1",null,{}]\n' + records.join("\n")
    return guide + base.slice(0, base.indexOf("Café")) + transcript + "\n\n" +
      "<!-- mdfy-speech-timeline-v1\n" + index + spans + "\n" +
      (escape ? binding : binding.replaceAll("\\u002d", "-")) + "\n-->\n"
  }
  const enriched = body(cut)
  expect(verifyNote(note(enriched, catalog, transcript, index), digest, "media", described).bodySha256)
    .toEqual(hash(enriched))
  for (const invalid of [body(cut - 1), body(cut, false)]) {
    expect(() => verifyNote(note(invalid, catalog, transcript, index), digest, "media", described))
      .toThrow(expect.objectContaining({reason: "invalid_speech_timeline"}))
  }
})

// Guide version 2 notes, built by hand from SPEC-011: visible timecodes must equal the selection recomputed from the index.
const duration = 7_200_000
const canonical = (value: unknown) =>
  JSON.stringify(value).replace(/[-<>&]/g, (char) => "\\u" + char.charCodeAt(0).toString(16).padStart(4, "0"))
const clockAt = (ms: number) => {
  const h = Math.floor(ms / 3_600_000)
  const m = Math.floor(ms / 60_000) % 60
  const s = Math.floor(ms / 1000) % 60
  return h + ":" + String(m).padStart(2, "0") + ":" + String(s).padStart(2, "0") + "." + String(ms % 1000).padStart(3, "0")
}

type Seg = {lo: number; hi: number; text?: string}
type Span = [ordinal: number, start: number, end: number]
type Row = {
  id: string; kind?: string | null; line: string; fields: Record<string, unknown>; shown: string; records?: string[]
  section?: "b" | "t" | "o"; indent?: boolean
}
const lit = (text: string) => text.replace(/[\x21-\x2f\x3a-\x40\x5b-\x60\x7b-\x7e\u00b7]/g, (char) => "&#" + char.charCodeAt(0) + ";")
const row = (id: string, line: string, fields: Record<string, unknown>, shown: string, kind: string | null = null): Row =>
  ({id, kind, line, fields, shown})

function speechNote(version: number | undefined, segs: Seg[], spans: Span[], rows: Row[], extraRecords: string[] = []) {
  const texts = segs.map((seg, index) => seg.text ?? "Part " + (index + 1))
  const timelineRows = [] as string[]
  const transcriptRows = [] as string[]
  const buckets = [] as string[]
  let offset = 0
  let bucket = -1
  for (const [index, seg] of segs.entries()) {
    const n = index + 1
    const size = Buffer.byteLength(texts[index]!)
    timelineRows.push("s" + n + " " + seg.lo + " " + seg.hi + " " + offset + " " + (offset + size))
    transcriptRows.push('- <a id="speech-s' + n + '"></a>[' + clockAt(seg.lo) + "](#speech-s" + n + ") " + lit(texts[index]!))
    offset += size + 1
    if (Math.floor(seg.lo / 300_000) !== bucket) {
      bucket = Math.floor(seg.lo / 300_000)
      buckets.push("- [" + clockAt(bucket * 300_000) + "](#speech-s" + n + ")")
    }
  }
  const index = timelineRows.join("\n") + "\n"
  const header = "kind: media\nmedia_type: audio/ogg\nsha256: " + digest + "\nsize_bytes: 100\nconverter: whisper\n" +
    "media_kind: audio\ncontainer: ogg\naudio_stream: 1\nduration_ms: " + duration + "\nspeech_timeline_version: 1\n" +
    "transcript_sha256: " + hash(texts.join("\n")) + "\ntimeline_sha256: " + hash(index + duration + " 1\n") + "\n" +
    (version === undefined ? "" : "speech_guide_version: " + version + "\nenriched_by: fictional-text-model\n")
  const sections = [["b", "Brief"], ["t", "Contents"], ["o", "Outcomes"]] as const
  const visible = sections.filter(([id]) => rows.some((r) => (r.section ?? (r.id[0] === "k" ? "t" : r.id[0])) === id)).map(([id, title]) =>
    "## " + title + "\n\n" + rows.filter((r) => (r.section ?? (r.id[0] === "k" ? "t" : r.id[0])) === id).map((r) =>
      (r.indent ? "  - " : "- ") + r.line + (r.shown ? " " + r.shown : "") + " <!--mdfy-speech-" + r.id + "-->").join("\n") + "\n\n").join("")
  const guideText = version === undefined ? "" : "<!--mdfy-speech-guide-->\n\n" + visible + "<!--mdfy-speech-guide-end-->\n\n"
  const records = [
    ...timelineRows, ...spans.map(([ordinal, start, end], n) => canonical(["span", n + 1, ordinal, start, end])),
    ...rows.flatMap((r) => r.records ?? [canonical(["guide", r.id, r.kind ?? null, r.fields])]), ...extraRecords
  ]
  const body = guideText + "## Time Contents\n\n" + buckets.join("\n") + "\n\n## Transcript\n\n" + transcriptRows.join("\n") +
    "\n\n<!-- mdfy-speech-timeline-v1\n" + records.join("\n") + "\n-->\n"
  const markdown = "---\n" + header + "---\n\n" + body
  return {markdown, sha256: hash(markdown)}
}

const read = (made: ReturnType<typeof speechNote>) => verifyNote(made, digest, "media", described)
const refused = (made: ReturnType<typeof speechNote>, reason = "invalid_speech_timeline") =>
  expect(() => read(made)).toThrow(expect.objectContaining({reason}))
const whole = (n: number): Span => [n, 0, ("Part " + n).length]
const tc = (from: string, to: string, n: number) => "[" + from + "–" + to + "](#speech-s" + n + ")"
const brief = (shown: string, ids: number[], kind: string | null = null) =>
  row("b1", (kind ? "**" + kind + "** " : "") + "Statement", {statement: ids}, shown, kind)
const accepts = (segs: Seg[], spans: Span[], shown: string, ids: number[]) =>
  read(speechNote(2, segs, spans, [brief(shown, ids)]))

it("accepts a version-2 row with one passage and refuses a timecode that is off", () => {
  const segs = [{lo: 1000, hi: 2500}, {lo: 3000, hi: 4200}]
  const shown = tc("0:00:01", "0:00:05", 1)
  expect(accepts(segs, [whole(1), whole(2)], shown, [1, 2]).markdownSha256)
    .toEqual(speechNote(2, segs, [whole(1), whole(2)], [brief(shown, [1, 2])]).sha256)
  for (const wrong of [
    tc("0:00:02", "0:00:05", 1), tc("0:00:01", "0:00:04", 1), tc("0:00:01", "0:00:05", 2),
    tc("0:00:01", "0:00:05", 1) + " " + tc("0:00:01", "0:00:05", 1), "", "[§1](#speech-s1) [§2](#speech-s2)",
    tc("0:00:01", "0:00:05", 1).replace("–", "-"), tc("0:00:01", "0:00:05", 1).replace("0:00:01", "00:00:01")
  ]) {
    refused(speechNote(2, segs, [whole(1), whole(2)], [brief(wrong, [1, 2])]))
  }
})

it("shows a later return as a second timecode, in ascending order, and refuses missing, extra or swapped ones", () => {
  const segs = [{lo: 10_000, hi: 12_000}, {lo: 200_000, hi: 202_500}, {lo: 300_000, hi: 301_000}]
  const spans = [whole(1), whole(2)]
  const first = tc("0:00:10", "0:00:12", 1)
  const second = tc("0:03:20", "0:03:23", 2)
  const third = tc("0:05:00", "0:05:01", 3)
  // Equal weight: the earlier passage first (i), the latest one second (ii).
  expect(read(speechNote(2, segs, spans, [brief(first + " " + second, [1, 2])]))).toBeDefined()
  for (const wrong of [first, second, first + " " + third, second + " " + first, first + " " + second + " " + third]) {
    refused(speechNote(2, segs, spans, [brief(wrong, [1, 2])]))
  }
  // With three equal passages the middle one is not shown: (i) the earliest, (ii) the latest.
  const three = [whole(1), whole(2), whole(3)]
  expect(read(speechNote(2, segs, three, [brief(first + " " + third, [1, 2, 3])]))).toBeDefined()
  refused(speechNote(2, segs, three, [brief(first + " " + second + " " + third, [1, 2, 3])]))
})

it("selects up to three passages: heaviest, latest, then the qualifiers, then the earliest", () => {
  const segs = [
    {lo: 1000, hi: 2000}, {lo: 100_000, hi: 101_000}, {lo: 101_500, hi: 103_000}, {lo: 300_000, hi: 301_000},
    {lo: 500_000, hi: 501_500}
  ]
  const spans = [whole(1), whole(2), whole(3), whole(4), whole(5)]
  const p1 = tc("0:00:01", "0:00:02", 1)
  const p2 = tc("0:01:40", "0:01:43", 2)
  const p3 = tc("0:05:00", "0:05:01", 4)
  const p4 = tc("0:08:20", "0:08:22", 5)
  const outcome = (shown: string, fields: Record<string, number[]>, line: string) =>
    row("o1", "**action** Send the table" + line, {statement: [1, 2, 3], ...fields}, shown, "action")
  // (i) the passage of s2 and s3, (ii) the same one is skipped, (iii) the due passage, (iv) the earliest.
  const due = outcome(p1 + " " + p2 + " " + p3, {due: [4]}, " · Due=Tuesday")
  expect(read(speechNote(2, segs, spans.slice(0, 4), [due]))).toBeDefined()
  refused(speechNote(2, segs, spans.slice(0, 4), [outcome(p2 + " " + p3, {due: [4]}, " · Due=Tuesday")]))
  refused(speechNote(2, segs, spans.slice(0, 4), [outcome(p1 + " " + p2, {due: [4]}, " · Due=Tuesday")]))
  // Four passages: the cap is three, (iii) takes due and scope, and the earliest passage is not shown.
  const capped = outcome(p2 + " " + p3 + " " + p4, {due: [4], scope: [5]}, " · Due=Tuesday · Scope=Harbor")
  expect(read(speechNote(2, segs, spans, [capped]))).toBeDefined()
  refused(speechNote(2, segs, spans, [outcome(p1 + " " + p2 + " " + p3 + " " + p4, {due: [4], scope: [5]},
    " · Due=Tuesday · Scope=Harbor")]))
  // A Contents row takes its primary field from the description: the title's passage is reached but not shown.
  const contents = row("t1", "Title · Description", {title: [1], description: [2, 3]}, p2)
  expect(read(speechNote(2, segs, spans.slice(0, 3), [contents]))).toBeDefined()
  refused(speechNote(2, segs, spans.slice(0, 3), [{...contents, shown: p1 + " " + p2}]))
  refused(speechNote(2, segs, spans.slice(0, 3), [{...contents, shown: p1}]))
})

it("joins passages at a gap of 20,000 ms and splits them one millisecond later", () => {
  const joined = [{lo: 1000, hi: 2000}, {lo: 22_000, hi: 23_000}]
  expect(accepts(joined, [whole(1), whole(2)], tc("0:00:01", "0:00:23", 1), [1, 2])).toBeDefined()
  refused(speechNote(2, joined, [whole(1), whole(2)], [brief(tc("0:00:01", "0:00:02", 1) + " " + tc("0:00:22", "0:00:23", 2), [1, 2])]))
  const split = [{lo: 1000, hi: 2000}, {lo: 22_001, hi: 23_000}]
  expect(accepts(split, [whole(1), whole(2)], tc("0:00:01", "0:00:02", 1) + " " + tc("0:00:22", "0:00:23", 2), [1, 2])).toBeDefined()
  refused(speechNote(2, split, [whole(1), whole(2)], [brief(tc("0:00:01", "0:00:23", 1), [1, 2])]))
})

it("bounds a passage at 120,000 ms from its first start, with unreached segments inside it", () => {
  const fits = [{lo: 0, hi: 1000}, {lo: 2000, hi: 10_000}, {lo: 11_000, hi: 120_000}]
  const spans = [whole(1), whole(3)]
  expect(accepts(fits, spans, tc("0:00:00", "0:02:00", 1), [1, 2])).toBeDefined()
  const over = [{lo: 0, hi: 1000}, {lo: 2000, hi: 10_000}, {lo: 11_000, hi: 120_001}]
  expect(accepts(over, spans, tc("0:00:00", "0:00:01", 1) + " " + tc("0:00:11", "0:02:01", 3), [1, 2])).toBeDefined()
  refused(speechNote(2, over, spans, [brief(tc("0:00:00", "0:02:01", 1), [1, 2])]))
})

it("floors the start, ceils the end and keeps hours unpadded across an hour", () => {
  const across = [{lo: 3_599_000, hi: 3_601_200}]
  expect(accepts(across, [whole(1)], tc("0:59:59", "1:00:02", 1), [1])).toBeDefined()
  refused(speechNote(2, across, [whole(1)], [brief(tc("0:59:59", "1:00:01", 1), [1])]))
  refused(speechNote(2, across, [whole(1)], [brief(tc("0:59:59", "01:00:02", 1), [1])]))
  const last = [{lo: 7_199_000, hi: 7_200_000}]
  expect(accepts(last, [whole(1)], tc("1:59:59", "2:00:00", 1), [1])).toBeDefined()
})

it("types a Brief row only when an outcome of that kind overlaps its statement in the same segment", () => {
  const segs = [{lo: 1000, hi: 2000}, {lo: 3000, hi: 4000}]
  const shown = tc("0:00:01", "0:00:02", 1)
  const outcome = (kind: string) => row("o1", "**" + kind + "** Outcome", {statement: [2]}, shown, kind)
  const typed = (spans: Span[], kind = "action", outcomeKind = "action") =>
    speechNote(2, segs, spans, [brief(shown, [1], kind), outcome(outcomeKind)])
  expect(read(typed([[1, 0, 5], [1, 3, 6]]))).toBeDefined()
  refused(typed([[1, 0, 5], [1, 5, 6]]))
  // Same byte range but another segment does not intersect.
  refused(speechNote(2, segs, [[1, 0, 5], [2, 3, 6]], [
    brief(shown, [1], "action"), row("o1", "**action** Outcome", {statement: [2]}, tc("0:00:03", "0:00:04", 2), "action")
  ]))
  refused(typed([[1, 0, 5], [1, 3, 6]], "agreement"))
  refused(speechNote(2, segs, [[1, 0, 5]], [brief(shown, [1], "action")]))
  refused(speechNote(2, segs, [[1, 0, 5]], [brief(shown, [1], "decision")]))
  // The guide record must carry the kind written on the row, and an untyped record cannot hold a typed row.
  const mismatched = {...brief(shown, [1], "action"), kind: null}
  refused(speechNote(2, segs, [[1, 0, 5], [1, 3, 6]], [mismatched, outcome("action")]))
  const unmarked = {...brief(shown, [1]), kind: "action"}
  refused(speechNote(2, segs, [[1, 0, 5], [1, 3, 6]], [unmarked, outcome("action")]))
  // An untyped Brief row needs no outcome, and an outcome needs no Brief row.
  expect(read(speechNote(2, segs, [[1, 0, 5]], [brief(shown, [1])]))).toBeDefined()
  // Version 1 has no typed Brief row.
  refused(speechNote(1, segs, [[1, 0, 5], [1, 3, 6]], [
    row("b1", "**action** Statement", {statement: [1]}, "[§1](#speech-s1)", "action"),
    row("o1", "**action** Outcome", {statement: [2]}, "[§1](#speech-s1)", "action")
  ]))
})

it("reads a version-2 field whose spans continue on guide-more lines", () => {
  const refs = Array.from({length: 650}, (_, i) => i + 1)
  const continued = (ids: number[]) => '["guide\\u002dmore","b1","statement",null,' + JSON.stringify(ids) + "]"
  const cut = refs.findIndex((_, i) => Buffer.byteLength(continued(refs.slice(0, i + 1))) > 2048)
  expect(cut).toBeGreaterThan(0)
  const segs = [{lo: 1000, hi: 2000, text: "a".repeat(cut)}, {lo: 100_000, hi: 101_000, text: "b".repeat(650 - cut)}]
  const spans: Span[] = refs.map((id): Span => id <= cut ? [1, id - 1, id] : [2, id - cut - 1, id - cut])
  const make = (shown: string) => speechNote(2, segs, spans, [{
    ...brief(shown, []),
    records: ['["guide","b1",null,{}]', continued(refs.slice(0, cut)), continued(refs.slice(cut))]
  }])
  // The second line alone reaches the second passage, so the row needs both lines joined to be right.
  expect(read(make(tc("0:00:01", "0:00:02", 1) + " " + tc("0:01:40", "0:01:41", 2)))).toBeDefined()
  refused(make(tc("0:00:01", "0:00:02", 1)))
  refused(make(tc("0:01:40", "0:01:41", 2)))
})

it("keeps every version-1 check for a version-1 note and refuses links of the other version", () => {
  const segs = [{lo: 1000, hi: 2000}, {lo: 100_000, hi: 101_000}]
  const spans = [whole(1), whole(2)]
  const link = "[§1](#speech-s1) [§2](#speech-s2)"
  const timecodes = tc("0:00:01", "0:00:02", 1) + " " + tc("0:01:40", "0:01:41", 2)
  expect(read(speechNote(1, segs, spans, [brief(link, [1, 2])]))).toBeDefined()
  expect(read(speechNote(2, segs, spans, [brief(timecodes, [1, 2])]))).toBeDefined()
  refused(speechNote(2, segs, spans, [brief(link, [1, 2])]))
  refused(speechNote(1, segs, spans, [brief(timecodes, [1, 2])]))
})

it("refuses an unused span, an unknown guide version and a version on a base note", () => {
  const segs = [{lo: 1000, hi: 2000}]
  const shown = tc("0:00:01", "0:00:02", 1)
  refused(speechNote(2, segs, [[1, 0, 2], [1, 3, 5]], [brief(shown, [1])]))
  for (const version of [0, 4, 12]) {
    refused(speechNote(version, segs, [whole(1)], [brief(shown, [1])]), "invalid_note_header")
  }
  expect(() => verifyNote(speechNote(2, segs, [whole(1)], [brief(shown, [1])]), digest, "media", skipped))
    .toThrow(expect.objectContaining({reason: "invalid_note_header"}))
  expect(() => verifyNote(speechNote(undefined, segs, [], []), digest, "media", described))
    .toThrow(expect.objectContaining({reason: "invalid_note_header"}))
  expect(verifyNote(speechNote(undefined, segs, [], []), digest, "media", skipped)).toBeDefined()
})

// Two notes saved from an invented recording before guide version 2 (SPEC-011 AC-5) must be read unchanged.
const saved = (name: string) => readFileSync(new URL("./fixtures/" + name, import.meta.url), "utf8")
const savedSource = "ae349ed76c07b65385d3ae1336db7628ae4c1affacb650bacc71853762f053b5"

it("reads the notes saved before version 2 byte for byte", () => {
  const base = saved("speech-meeting-base.md")
  const v1 = saved("speech-meeting-v1.md")
  expect(hash(base)).toEqual("38629d1a1aea9b4678fac19109d73ff3def99b1d2b292e5f6233d22b94720f71")
  expect(hash(v1)).toEqual("ba624048aabac23a3bb30122cb83c21312189ff399c6ef4032e8365820ecd425")
  const readBase = verifyNote({markdown: base, sha256: hash(base)}, savedSource, "media", skipped)
  const readV1 = verifyNote({markdown: v1, sha256: hash(v1)}, savedSource, "media",
    {state: "done", model: "gpt-6.1-terra"})
  expect(readBase.markdown).toBe(base)
  expect(readV1.markdown).toBe(v1)
  // The same note is not a version-2 note, and a version-2 header does not read its links.
  expect(() => verifyNote({markdown: v1.replace("speech_guide_version: 1", "speech_guide_version: 2"),
    sha256: hash(v1.replace("speech_guide_version: 1", "speech_guide_version: 2"))}, savedSource, "media",
    {state: "done", model: "gpt-6.1-terra"})).toThrow(expect.objectContaining({reason: "invalid_speech_timeline"}))
})

it("decides selection step (i) alone: the heaviest passage, the earlier on a tie", () => {
  const segs = [
    {lo: 1000, hi: 2000}, {lo: 100_000, hi: 101_000}, {lo: 101_500, hi: 102_500}, {lo: 200_000, hi: 201_000},
    {lo: 201_500, hi: 202_500}, {lo: 300_000, hi: 301_000}
  ]
  const spans = [1, 2, 3, 4, 5, 6].map(whole)
  const a = tc("0:00:01", "0:00:02", 1)
  const b = tc("0:01:40", "0:01:43", 2)
  const c = tc("0:03:20", "0:03:23", 4)
  const d = tc("0:05:00", "0:05:01", 6)
  // Weights 1, 2, 2, 1: (i) B, (ii) D, (iv) A. C would be shown only by taking the later passage on the tie.
  expect(read(speechNote(2, segs, spans, [brief(a + " " + b + " " + d, [1, 2, 3, 4, 5, 6])]))).toBeDefined()
  refused(speechNote(2, segs, spans, [brief(a + " " + c + " " + d, [1, 2, 3, 4, 5, 6])]))
})

it("measures a passage gap from the previous reached segment, not from the previous timeline segment", () => {
  // s2 is not reached; it ends 10,000 ms before s3 but s3 starts 69,000 ms after the reached s1.
  const segs = [{lo: 0, hi: 1000}, {lo: 2000, hi: 60_000}, {lo: 70_000, hi: 71_000}]
  const spans = [whole(1), whole(3)]
  expect(accepts(segs, spans, tc("0:00:00", "0:00:01", 1) + " " + tc("0:01:10", "0:01:11", 3), [1, 2])).toBeDefined()
  refused(speechNote(2, segs, spans, [brief(tc("0:00:00", "0:01:11", 1), [1, 2])]))
})

it("refuses a duplicated version-2 row and accepts rows that differ by kind or by one span", () => {
  const segs = [{lo: 1000, hi: 2000}]
  const shown = tc("0:00:01", "0:00:02", 1)
  const two = [[1, 0, 2], [1, 3, 5]] as Span[]
  const outcome = (id: string) => row(id, "**action** Outcome", {statement: [1]}, shown, "action")
  const contents = (id: string) => row(id, "Title · Description", {title: [1], description: [1]}, shown)
  const other = row("b2", "Statement", {statement: [2]}, shown)
  const untyped = (id: string) => row(id, "Statement", {statement: [1]}, shown)
  expect(read(speechNote(2, segs, two, [untyped("b1"), other]))).toBeDefined()
  // The same text and spans, once untyped and once typed by an overlapping outcome: different kinds.
  const overlapping = [[1, 0, 5], [1, 3, 6]] as Span[]
  const typedOutcome = row("o1", "**action** Outcome", {statement: [2]}, shown, "action")
  expect(read(speechNote(2, segs, overlapping, [untyped("b1"),
    row("b2", "**action** Statement", {statement: [1]}, shown, "action"), typedOutcome]))).toBeDefined()
  expect(read(speechNote(2, segs, two, [row("t1", "Title · Description", {title: [1], description: [1]}, shown),
    row("t2", "Title · Description", {title: [1], description: [2]}, shown)]))).toBeDefined()
  refused(speechNote(2, segs, two, [untyped("b1"), untyped("b2"), other]))
  refused(speechNote(2, segs, [whole(1)], [untyped("b1"), untyped("b2")]))
  refused(speechNote(2, segs, [whole(1)], [contents("t1"), contents("t2")]))
  refused(speechNote(2, segs, [whole(1)], [outcome("o1"), outcome("o2")]))
})

// Golden version-2 notes shared with the Python writer: one set of bytes pins both languages.
const golden = (name: string) =>
  readFileSync(new URL("../../mdfy-pipeline/tests/fixtures/speech_v2/" + name + ".md", import.meta.url), "utf8")
const goldenDigest = "b".repeat(64)
const goldenModel = {state: "done", model: "speech-fixture"} as const
const readGolden = (name: string) => {
  const markdown = golden(name)
  const read = verifyNote({markdown, sha256: hash(markdown)}, goldenDigest, "media", goldenModel)
  expect(read.markdown).toBe(markdown)
  return markdown
}
const shownBy = (markdown: string, id: string) =>
  new RegExp("^- .*?((?:\\[[^\\]]*\\]\\(#speech-s[0-9]+\\) ?)+) <!--mdfy-speech-" + id + "-->$", "m").exec(markdown)?.[1]
const dash = "–"

it("accepts every golden version-2 note the Python writer keeps", () => {
  for (const name of ["brief_untyped", "brief_typed", "contents_later_return", "outcome_qualifiers", "three_timecodes",
    "guide_more"]) {
    readGolden(name)
  }
})

it("shows the hand-written timecodes of named rows in the golden notes", () => {
  expect(shownBy(readGolden("outcome_qualifiers"), "o1")).toBe(
    "[0:00:00" + dash + "0:00:04](#speech-s1) [0:01:40" + dash + "0:01:44](#speech-s2) [0:03:20" + dash + "0:03:24](#speech-s3)")
  expect(shownBy(readGolden("contents_later_return"), "t1")).toBe(
    "[0:00:00" + dash + "0:00:04](#speech-s1) [0:10:00" + dash + "0:10:14](#speech-s2) [0:30:00" + dash + "0:30:04](#speech-s4)")
  const long = readGolden("guide_more")
  expect(shownBy(long, "b1")).toBe("[0:14:40" + dash + "0:16:34](#speech-s89) [1:38:40" + dash + "1:39:54](#speech-s593)")
  expect(shownBy(long, "t1")).toBe("[0:00:00" + dash + "0:01:54](#speech-s1) [0:14:00" + dash + "0:14:34](#speech-s85)")
  // One shifted second in a golden note is refused.
  const shifted = long.replace("0:16:34", "0:16:35")
  expect(() => verifyNote({markdown: shifted, sha256: hash(shifted)}, goldenDigest, "media", goldenModel))
    .toThrow(expect.objectContaining({reason: "invalid_speech_timeline"}))
})

// Guide version 3 (SPEC-020): identity rows open the Contents list, the other fact rows nest under a topic row.
const bytesBefore = (text: string, part: string) => Buffer.byteLength(text.slice(0, text.indexOf(part)))
const place = (segs: Seg[], n: number, part: string): Span => {
  const text = segs[n - 1]!.text!
  expect(text.indexOf(part)).toBeGreaterThanOrEqual(0)
  const start = bytesBefore(text, part)
  return [n, start, start + Buffer.byteLength(part)]
}
const bySpan = (a: Span, b: Span) => a[0] - b[0] || a[1] - b[1] || a[2] - b[2]

/** A version-3 note: `places` are the spans (each used), `rows` get a function from a place's name to its span ID. */
function factNote(segs: Seg[], places: Record<string, Span>, rows: (id: (name: string) => number) => Row[], version = 3, keepAll = false) {
  // Only the spans the final rows use are indexed, so a refusal is never the effect of an unused span.
  const full = Object.entries(places).sort(([, a], [, b]) => bySpan(a, b))
  const usedIds = new Set(rows((name) => full.findIndex(([other]) => other === name) + 1)
    .flatMap((r) => Object.values(r.fields).flat(2) as number[]))
  const order = full.filter((_, n) => keepAll || usedIds.has(n + 1)).map(([, span]) => span)
  return speechNote(version, segs, order, rows((name) => order.indexOf(places[name]!) + 1))
}
const nested = (id: string, kind: string, statement: string, labels: string[], fields: Record<string, unknown>, shown: string): Row =>
  ({...row(id, "**" + kind + "** " + lit(statement) + labels.map((label) => " · " + label).join(""), fields, shown, kind), indent: true})
const topLevel = (id: string, label: string, fields: Record<string, unknown>, shown: string): Row =>
  row(id, "**identity** " + label, fields, shown, "identity")
const topic = (id: string, id1: number, shown: string): Row => row(id, lit("Harbor topic") + " · " + lit("A chapter"), {title: [id1], description: [id1]}, shown)

const factSegs: Seg[] = [
  {lo: 0, hi: 4000, text: "Ilse Brandt from the Harbor Office opens the call on 3 March"},
  {lo: 60_000, hi: 64_000, text: "The pier crew needs thirty seconds of lead time, so make it 45"},
  {lo: 64_000, hi: 68_000, text: "seconds, not thirty."},
  {lo: 120_000, hi: 124_000, text: "The fee is EUR 14,200 and the crew must not leave the quay before 18:00."},
  {lo: 180_000, hi: 184_000, text: "See clause 4 for the notes."}
]
const at = (n: number, part: string) => place(factSegs, n, part)
const places = {
  ilse: at(1, "Ilse Brandt"), harbor: at(1, "Harbor Office"), chapter: at(1, "opens the call"),
  opens: at(1, "opens the call on 3 March"), march: at(1, "3 March"),
  make: at(2, "make it 45"), forty: at(2, "45"), seconds: at(3, "seconds"),
  crew: at(4, "the crew must not leave the quay before 18:00"), must: at(4, "must not"), before: at(4, "before 18:00"),
  see: at(5, "See clause 4"), clause: at(5, "clause 4")
}
const t1 = tc("0:00:00", "0:00:04", 1)
const goodRows = (id: (name: string) => number): Row[] => [
  topLevel("k1", "Party=" + lit("Ilse Brandt") + " · Role=" + lit("Harbor Office"), {party: [id("ilse")], role: [id("harbor")]}, t1),
  topic("t1", id("chapter"), t1),
  nested("k2", "event", "The call opens on 3 March", ["Date=" + lit("3 March")], {statement: [id("opens")], date: [id("march")]}, t1),
  nested("k3", "quantity", "The lead time is 45 seconds", ["Amount=45 seconds"],
    {statement: [id("make"), id("seconds")], amount: [id("forty"), id("seconds")]}, tc("0:01:00", "0:01:08", 2)),
  nested("k4", "requirement", "The crew must not leave before 18:00",
    ["Force=must not", "Date=" + lit("before 18:00")],
    {statement: [id("crew")], force: [id("must")], date: [id("before")]}, tc("0:02:00", "0:02:04", 4)),
  nested("k5", "target", "The notes are under clause 4", ["Target=clause 4"],
    {statement: [id("see")], target: [id("clause")]}, tc("0:03:00", "0:03:04", 5))
]
const good = () => factNote(factSegs, places, goodRows)
const goodWith = (change: (rows: Row[]) => Row[], version = 3) => factNote(factSegs, places, (id) => change(goodRows(id)), version)

it("accepts a version-3 note with an identity row and one fact of each kind nested under its topic", () => {
  expect(read(good()).markdown).toBe(good().markdown)
})

it("refuses a version-3 note whose fact rows are in the wrong place or of the wrong shape", () => {
  const party = (rows: Row[]) => rows[0]!
  const chapter = (rows: Row[]) => rows[1]!
  const event = (rows: Row[]) => rows[2]!
  refused(goodWith((rows) => [{...event(rows), id: "b1", section: "b", indent: false}]))
  // Identity after a topic row, a fact row before one, and a fact row at the wrong indent.
  refused(goodWith((rows) => [chapter(rows), {...party(rows), id: "k1"}, event(rows)].map((r, i) => i === 2 ? {...r, id: "k2"} : r)))
  refused(goodWith((rows) => [{...event(rows), id: "k1"}, {...chapter(rows)}]))
  refused(goodWith((rows) => [party(rows), chapter(rows), {...event(rows), indent: false}]))
  // Kinds and fields.
  refused(goodWith((rows) => rows.map((r) => r.id === "k2" ? {...r, line: r.line.replace("**event**", "**decision**"), kind: "decision"} : r)))
  refused(goodWith((rows) => rows.map((r) => r.id === "k2" ? {...r, line: r.line.replace(" · Date=3 March", ""), fields: {statement: r.fields.statement}} : r)))
  refused(goodWith((rows) => rows.map((r) => r.id === "k2" ? {...r, line: r.line + " · Amount=3 March"} : r)))
  refused(goodWith((rows) => rows.map((r) => r.id === "k2" ? {...r, line: r.line + " · Due=3 March"} : r)))
  refused(goodWith((rows) => rows.map((r) => r.id === "k4" ? {...r, line: r.line.replace("Force=must not · ", "")} : r)))
  // The statement of a fact row is not optional, and an identity row has none.
  refused(goodWith((rows) => rows.map((r) => r.id === "k2" ? {...r, line: "**event** · Date=3 March"} : r)))
  refused(goodWith((rows) => rows.map((r) => r.id === "k1" ? {...r, line: "**identity** Role=Harbor Office", fields: {role: r.fields.role}} : r)))
  refused(goodWith((rows) => rows.map((r) => r.id === "k1" ? {...r, line: r.line.replace("Party=", "Title="), fields: {title: r.fields.party, role: r.fields.role}} : r)))
})

it("refuses an identity row after a topic row and a fact row before one, with nothing else wrong", () => {
  const identity = (rows: Row[]) => rows[0]!
  const topicRow = (rows: Row[]) => rows[1]!
  const event = (rows: Row[]) => ({...rows[2]!, id: "k1"})
  expect(read(goodWith((rows) => [identity(rows), topicRow(rows), {...event(rows), id: "k2"}]))).toBeDefined()
  refused(goodWith((rows) => [topicRow(rows), {...identity(rows), id: "k1"}]))
  refused(goodWith((rows) => [{...event(rows), id: "k1"}, topicRow(rows)]))
})

it("refuses version-3 rows in a version-1 or version-2 note", () => {
  refused(goodWith((rows) => rows, 2))
  refused(goodWith((rows) => rows, 1))
})

it("refuses a fact value that fails the literal rule and one that is not in its own spans", () => {
  refused(goodWith((rows) => rows.map((r) => r.id === "k4" ? {...r, line: r.line.replace("Date=before 18&#58;00", "Date=before 18")} : r)))
  refused(goodWith((rows) => rows.map((r) => r.id === "k3" ? {...r, line: r.line.replace("Amount=45 seconds", "Amount=5 seconds")} : r)))
  refused(goodWith((rows) => rows.map((r) => r.id === "k5" ? {...r, line: r.line.replace("Target=clause 4", "Target=clause 5")} : r)))
  // A value spread over two segments holds as one text.
  expect(read(good())).toBeDefined()
  refused(goodWith((rows) => rows.map((r) => r.id === "k3" ? {...r, fields: {...r.fields, amount: [r.fields.amount && (r.fields.amount as number[])[0]]}} : r)))
})

it("refuses a version-3 timecode, row number, duplicate or order that is wrong", () => {
  refused(goodWith((rows) => rows.map((r) => r.id === "k3" ? {...r, shown: tc("0:01:00", "0:01:07", 2)} : r)))
  refused(goodWith((rows) => rows.map((r) => r.id === "k2" ? {...r, shown: ""} : r)))
  // Numbers: k ids follow the visible order, apart from the topic rows.
  refused(goodWith((rows) => rows.map((r) => r.id === "k3" ? {...r, id: "k4"} : r.id === "k4" ? {...r, id: "k3"} : r)))
  // Nested facts go by their lowest span ID.
  refused(goodWith((rows) => [rows[0]!, rows[1]!, rows[2]!, {...rows[4]!, id: "k3"}, {...rows[3]!, id: "k4"}, rows[5]!]))
  // The same row twice.
  refused(goodWith((rows) => [rows[0]!, rows[1]!, rows[2]!, {...rows[2]!, id: "k3"}, rows[3]!, rows[4]!, rows[5]!]
    .map((r, i) => i > 3 ? {...r, id: "k" + (i)} : r)))
  // A span no row uses.
  refused(factNote(factSegs, {...places, extra: at(5, "for the notes")}, goodRows, 3, true))
})

it("orders identity rows by group, accepts a note over a cap, and orders nested facts per topic and by their canonical record", () => {
  const segs: Seg[] = [{lo: 0, hi: 4000, text: "Nora Vale wrote Kestrel Report for Brightwater"}, {lo: 100_000, hi: 104_000, text: "Q1 2027 events"}]
  const p = {
    nora: place(segs, 1, "Nora Vale"), report: place(segs, 1, "Kestrel Report"), party: place(segs, 1, "Brightwater"),
    period: place(segs, 2, "Q1 2027"), events: place(segs, 2, "events")
  }
  const s1 = tc("0:00:00", "0:00:04", 1)
  const s2 = tc("0:01:40", "0:01:44", 2)
  const rows = (order: string[]) => (id: (name: string) => number): Row[] => {
    const all: Record<string, Row> = {
      title: topLevel("", "Title=" + lit("Kestrel Report"), {title: [id("report")]}, s1),
      author: topLevel("", "Author=" + lit("Nora Vale"), {author: [id("nora")]}, s1),
      party: topLevel("", "Party=Brightwater", {party: [id("party")]}, s1),
      period: topLevel("", "Period=Q1 2027", {period: [id("period")]}, s2)
    }
    return [...order.map((name, n) => ({...all[name]!, id: "k" + (n + 1)})),
      row("t1", lit("Harbor topic") + " · " + lit("A chapter"), {title: [id("events")], description: [id("events")]}, s2)]
  }
  // Group order: title, author, date, period, party.
  expect(read(factNote(segs, p, rows(["title", "author", "period", "party"])))).toBeDefined()
  refused(factNote(segs, p, rows(["author", "title", "period", "party"])))
  refused(factNote(segs, p, rows(["title", "author", "party", "period"])))
  // Caps bind the writer only: a note with two titles is accepted.
  const twoTitles = (id: (name: string) => number): Row[] => [
    topLevel("k1", "Title=" + lit("Nora Vale"), {title: [id("nora")]}, s1),
    topLevel("k2", "Title=" + lit("Kestrel Report"), {title: [id("report")]}, s1),
    topic("t1", id("events"), s2),
    nested("k3", "event", "Events", ["Date=Q1 2027"], {statement: [id("events")], date: [id("period")]}, s2)
  ]
  expect(read(factNote(segs, {nora: p.nora, report: p.report, events: p.events, period: p.period}, twoTitles))).toBeDefined()
})

it("breaks a tie between identity rows that share their lowest span ID by the bytes of the canonical record", () => {
  const shown = tc("0:00:00", "0:00:04", 1)
  const both = (segs: Seg[], first: string, second: string) => {
    const p = {quote: place(segs, 1, segs[0]!.text!)}
    const party = (id: string, name: string, ids: (name: string) => number) => topLevel(id, "Party=" + lit(name), {party: [ids("quote")]}, shown)
    return {
      right: factNote(segs, p, (ids) => [party("k1", first, ids), party("k2", second, ids)]),
      swapped: factNote(segs, p, (ids) => [party("k1", second, ids), party("k2", first, ids)])
    }
  }
  // Two parties named in one quote: the values decide, "Ilse Brandt" before "Joel Vee".
  const named = both([{lo: 0, hi: 4000, text: "Ilse Brandt and Joel Vee"}], "Ilse Brandt", "Joel Vee")
  expect(read(named.right)).toBeDefined()
  refused(named.swapped)
  // U+FF01 is EF BC 81 in UTF-8 and U+1F600 is F0 9F 98 80, but D83D DE00 sorts before FF01 in UTF-16: bytes decide.
  const wide = both([{lo: 0, hi: 4000, text: "Ilse \uff01 and \ud83d\ude00 end"}], "\uff01", "\ud83d\ude00")
  expect(read(wide.right)).toBeDefined()
  refused(wide.swapped)
})

it("breaks a tie of the lowest span ID by the canonical record, and orders the facts of each topic on their own", () => {
  const x = places.opens
  const base = {opens: x, march: places.march, chapter: places.chapter, make: places.make, seconds: places.seconds, forty: places.forty}
  const event = (id: string, ids: (name: string) => number) =>
    nested(id, "event", "The call opens on 3 March", ["Date=" + lit("3 March")], {statement: [ids("opens")], date: [ids("march")]}, t1)
  const quantity = (id: string, ids: (name: string) => number) =>
    nested(id, "quantity", "The call opens on 3 March", ["Amount=" + lit("3 March")], {statement: [ids("opens")], amount: [ids("march")]}, t1)
  const body = (first: "event" | "quantity") => (ids: (name: string) => number) => [
    topic("t1", ids("chapter"), t1),
    ...(first === "event" ? [event("k1", ids), quantity("k2", ids)] : [quantity("k1", ids), event("k2", ids)])
  ]
  const own = {opens: x, march: places.march, chapter: places.chapter}
  expect(read(factNote(factSegs, own, body("event")))).toBeDefined()
  refused(factNote(factSegs, own, body("quantity")))
  // Each topic orders its own facts: the second topic may start below the first topic's last fact.
  const two = (ids: (name: string) => number): Row[] => [
    topic("t1", ids("chapter"), t1),
    nested("k1", "event", "A later event", ["Date=" + lit("before 18:00")], {statement: [ids("crew")], date: [ids("before")]}, tc("0:02:00", "0:02:04", 4)),
    row("t2", lit("Second topic") + " · " + lit("Another chapter"), {title: [ids("make")], description: [ids("make")]}, tc("0:01:00", "0:01:04", 2)),
    nested("k2", "event", "An earlier event", ["Date=" + lit("3 March")], {statement: [ids("opens")], date: [ids("march")]}, t1)
  ]
  void base
  expect(read(factNote(factSegs, {chapter: places.chapter, crew: places.crew, before: places.before, make: places.make,
    opens: places.opens, march: places.march}, two))).toBeDefined()
})

it("ranks the other fields of a fact row for the third timecode, in index field order", () => {
  const segs: Seg[] = [
    {lo: 0, hi: 4000, text: "The crew must act"}, {lo: 100_000, hi: 104_000, text: "must"},
    {lo: 200_000, hi: 204_000, text: "by Friday"}, {lo: 300_000, hi: 304_000, text: "and report it"}
  ]
  const p = {
    head: place(segs, 1, "The crew must act"), force: place(segs, 2, "must"), date: place(segs, 3, "by Friday"),
    tail: place(segs, 4, "and report it")
  }
  const a = tc("0:00:00", "0:00:04", 1)
  const b = tc("0:01:40", "0:01:44", 2)
  const c = tc("0:03:20", "0:03:24", 3)
  const d = tc("0:05:00", "0:05:04", 4)
  const make = (shown: string) => (id: (name: string) => number): Row[] => [
    topic("t1", id("head"), a),
    nested("k1", "requirement", "The crew must act and report it", ["Force=must", "Date=by Friday"],
      {statement: [id("head"), id("tail")], force: [id("force")], date: [id("date")]}, shown)
  ]
  // (i) the earlier of two equal passages, (ii) the latest, (iii) the force before the date; the date is cut by the cap.
  expect(read(factNote(segs, p, make(a + " " + b + " " + d)))).toBeDefined()
  refused(factNote(segs, p, make(a + " " + c + " " + d)))
  refused(factNote(segs, p, make(a + " " + b + " " + c + " " + d)))
  // An identity row ranks its role, and its primary field is its value field.
  const people: Seg[] = [{lo: 0, hi: 4000, text: "Ilse Brandt"}, {lo: 100_000, hi: 104_000, text: "Harbor Office"}]
  const q = {ilse: place(people, 1, "Ilse Brandt"), harbor: place(people, 2, "Harbor Office")}
  const identity = (shown: string) => (id: (name: string) => number): Row[] => [
    topLevel("k1", "Party=" + lit("Ilse Brandt") + " · Role=" + lit("Harbor Office"), {party: [id("ilse")], role: [id("harbor")]}, shown),
    topic("t1", id("ilse"), tc("0:00:00", "0:00:04", 1))
  ]
  expect(read(factNote(people, q, identity(tc("0:00:00", "0:00:04", 1) + " " + tc("0:01:40", "0:01:44", 2))))).toBeDefined()
  refused(factNote(people, q, identity(tc("0:00:00", "0:00:04", 1))))
})

// The golden version-3 notes of the module: one set of bytes pins both languages.
const goldenV3 = (name: string) =>
  readFileSync(new URL("../../mdfy-pipeline/tests/fixtures/speech_v3/" + name + ".md", import.meta.url), "utf8")
const v3Names = ["brief_typed", "brief_untyped", "contents_later_return", "facts_all", "guide_more", "keywords_escaped",
  "meeting_editorial", "outcome_qualifiers", "three_timecodes"]
const header = (markdown: string, key: string) => new RegExp("^" + key + ": (.+)$", "m").exec(markdown)![1]!
const acceptV3 = (markdown: string) =>
  verifyNote({markdown, sha256: hash(markdown)}, header(markdown, "sha256"), "media",
    {state: "done", reason: "described", model: header(markdown, "enriched_by")})

it("accepts every golden version-3 note the module keeps, as it stands", () => {
  for (const name of v3Names) {
    const markdown = goldenV3(name)
    expect(header(markdown, "speech_guide_version")).toBe("3")
    expect(acceptV3(markdown).markdown).toBe(markdown)
  }
})

// SPEC-062 AC-5: keywords with escaped punctuation. The note holds every character the writer escapes, each before
// a space and at a keyword's end; `;` closes an entity ("&#44;") and must not split the keyword.
it("reads the keywords of the escaped-punctuation note as the writer wrote them, and refuses non-canonical writing", () => {
  const markdown = goldenV3("keywords_escaped")
  const line = markdown.split("\n").find((text) => text.startsWith("- Escaped words"))!
  expect(line).toContain("observations&#44; not procedures; ")
  for (const char of "!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~·") {
    expect(line).toContain(`p&#${char.charCodeAt(0)}; q&#${char.charCodeAt(0)};`)
  }
  const accepted = acceptV3(markdown)
  expect(accepted.markdown).toBe(markdown)
  const change = (to: string) => {
    const changed = markdown.replace(line, to)
    expect(changed).not.toBe(markdown)
    expect(() => acceptV3(changed)).toThrow(expect.objectContaining({reason: "invalid_speech_timeline"}))
  }
  change(line.replace("&#44;", "&#044;"))
  change(line.replace("&#44;", "&#x2c;"))
  change(line.replace("procedures; ", "procedures; ; "))
  change(line.replace("procedures; ", "procedures;"))
})

it("refuses the golden fact note when it is changed the ways a version-3 reader must refuse", () => {
  const markdown = goldenV3("facts_all")
  const change = (from: string, to: string) => {
    expect(markdown).toContain(from)
    const changed = markdown.replace(from, to)
    expect(() => acceptV3(changed)).toThrow(expect.objectContaining({reason: "invalid_speech_timeline"}))
  }
  change("[0:01:00–0:01:08]", "[0:01:00–0:01:07]")
  change("Amount=45 seconds", "Amount=5 seconds")
  change("  - **event**", "- **event**")
  change("  - **event**", "    - **event**")
  change("Role=Harbor Office", "Role=Harbor Offic")
  change('["guide","k2","event",{"statement":[3],"date":[3]}]', '["guide","k2","decision",{"statement":[3],"date":[3]}]')
  change("<!--mdfy-speech-k3-->", "<!--mdfy-speech-k4-->")
  const old = markdown.replace("speech_guide_version: 3", "speech_guide_version: 2")
  expect(() => acceptV3(old)).toThrow(expect.objectContaining({reason: "invalid_speech_timeline"}))
  const unknown = markdown.replace("speech_guide_version: 3", "speech_guide_version: 4")
  expect(() => acceptV3(unknown)).toThrow(expect.objectContaining({reason: "invalid_note_header"}))
})

it("reads the earlier golden notes as before, and the version-2 files differ from the version-3 ones only in the version", () => {
  for (const name of ["brief_typed", "brief_untyped", "contents_later_return", "outcome_qualifiers", "three_timecodes", "guide_more"]) {
    expect(goldenV3(name).replace("speech_guide_version: 3", "speech_guide_version: 2")).toBe(golden(name))
  }
})

// SPEC-010 amendment 1 (AC-11): the writer's note of a recording with cut seams carries `speech_seam_cuts`; the host's
// header schema ignores the key, and `verifyNote` accepts the note, as it accepts the same note without the key.
it("accepts a base note that marks its cut seams in the header, and one without the key alike", () => {
  const markdown = readFileSync(new URL("./fixtures/speech-seam-cut-base.md", import.meta.url), "utf8")
  const source = /^sha256: ([0-9a-f]{64})$/m.exec(markdown)![1]!
  expect(markdown).toContain("speech_seam_cuts:\n- '0:00:03.000'\n- '0:00:07.500'\n")
  const verified = verifyNote({markdown, sha256: hash(markdown)}, source, "media", skipped)
  const without = markdown.replace(/speech_seam_cuts:\n(- '[0-9:.]+'\n)+/, "")
  expect(without).not.toContain("speech_seam_cuts")
  const plain = verifyNote({markdown: without, sha256: hash(without)}, source, "media", skipped)
  expect(verified.bodySha256).toEqual(plain.bodySha256)
})
