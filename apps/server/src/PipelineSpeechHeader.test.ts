import { createHash } from "node:crypto"
import { readdirSync, readFileSync } from "node:fs"
import { expect, it } from "vitest"
import { stringify } from "yaml"
import { verifyNote } from "./PipelineResult.ts"

// Speech guide version 5 (SPEC-073): the header holds the summary points, topics, facts, outcomes and dates, each with the
// anchors of its evidence; Contents shows the topics only. Notes are built here from the grammar, on invented data.
const hash = (text: string) => createHash("sha256").update(text).digest("hex")
const digest = hash("fictional recording")
const described = {state: "done", model: "fictional-text-model"} as const
const duration = 600_000
const canonical = (value: unknown) =>
  JSON.stringify(value).replace(/[-<>&]/g, (char) => "\\u" + char.charCodeAt(0).toString(16).padStart(4, "0"))

const texts = ["Harbor budget is 5 million.", "We agree to ship in March.", "Dauren Alzhanov leads the trial."]
const times: Array<[number, number]> = [[1000, 3000], [4000, 6000], [400_000, 402_000]]
const clock = (ms: number) => {
  const m = Math.floor(ms / 60_000)
  const s = Math.floor(ms / 1000) % 60
  return "0:" + String(m).padStart(2, "0") + ":" + String(s).padStart(2, "0") + "." + String(ms % 1000).padStart(3, "0")
}
const lit = (text: string) => text.replace(/[\x21-\x2f\x3a-\x40\x5b-\x60\x7b-\x7e·]/g, (char) => "&#" + char.charCodeAt(0) + ";")

type Model = {
  header: Record<string, unknown>
  guide: string
  records: string[]
}

const goodHeader = () => ({
  speech_guide_version: 5,
  enriched_by: "fictional-text-model",
  summary_points: [{id: "b1", statement: "The harbor budget is five million", anchors: ["speech-s1..speech-s1"]}],
  topics: [{id: "t1", title: "Harbor topic", description: "The budget", keywords: ["harbor"], anchors: ["speech-s1..speech-s1"]}],
  facts: [{id: "k1", kind: "event", topic: "t1", statement: "Shipping is agreed", date: "March", anchors: ["speech-s2..speech-s2"]}],
  outcomes: [{id: "o1", kind: "agreement", statement: "Ship in March", due: "March", anchors: ["speech-s2..speech-s2"]}],
  dates: [{id: "d1", date: "March", items: ["k1", "o1"], anchors: ["speech-s2..speech-s2"]}]
})
const goodGuide = "<!--mdfy-speech-guide-->\n\n## Contents\n\n- Harbor topic [0:00:01–0:00:03](#speech-s1) <!--mdfy-speech-t1-->\n\n" +
  "<!--mdfy-speech-guide-end-->\n\n"
const goodRecords = () => [
  '["span",1,1,0,27]',
  '["span",2,2,0,26]',
  '["span",3,2,20,25]',
  canonical(["guide", "b1", null, {statement: [1]}]),
  canonical(["guide", "t1", null, {title: [1], description: [1], keywords: [[1]]}]),
  canonical(["guide", "k1", "event", {statement: [2], date: [3]}]),
  canonical(["guide", "o1", "agreement", {statement: [2], due: [3]}])
]

function note(model: Model, source = texts) {
  const timeline: string[] = []
  const rows: string[] = []
  const buckets: string[] = []
  let offset = 0
  let bucket = -1
  for (const [index, text] of source.entries()) {
    const n = index + 1
    const [lo, hi] = times[index]!
    const size = Buffer.byteLength(text)
    timeline.push("s" + n + " " + lo + " " + hi + " " + offset + " " + (offset + size))
    rows.push('- <a id="speech-s' + n + '"></a>[' + clock(lo) + "](#speech-s" + n + ") " + lit(text))
    offset += size + 1
    if (Math.floor(lo / 300_000) !== bucket) {
      bucket = Math.floor(lo / 300_000)
      buckets.push("- [" + clock(bucket * 300_000) + "](#speech-s" + n + ")")
    }
  }
  const index = timeline.join("\n") + "\n"
  const base = "kind: media\nmedia_type: audio/ogg\nsha256: " + digest + "\nsize_bytes: 100\nconverter: whisper\n" +
    "media_kind: audio\ncontainer: ogg\naudio_stream: 1\nduration_ms: " + duration + "\nspeech_timeline_version: 1\n" +
    "transcript_sha256: " + hash(source.join("\n")) + "\ntimeline_sha256: " + hash(index + duration + " 1\n") + "\n"
  const body = model.guide + "## Time Contents\n\n" + buckets.join("\n") + "\n\n## Transcript\n\n" + rows.join("\n") +
    "\n\n<!-- mdfy-speech-timeline-v1\n" + [...timeline, ...model.records].join("\n") + "\n-->\n"
  const markdown = "---\n" + base + stringify(model.header, {lineWidth: 0}) + "---\n\n" + body
  return {markdown, sha256: hash(markdown)}
}

const good = (): Model => ({header: goodHeader(), guide: goodGuide, records: goodRecords()})
const accepted = (model: Model) => verifyNote(note(model), digest, "media", described)
const refused = (model: Model, reason = "invalid_speech_timeline") =>
  expect(() => accepted(model)).toThrow(expect.objectContaining({reason}))
const items = (header: Record<string, unknown>, key: string) => header[key] as Array<Record<string, unknown>>

it("accepts a version-5 note: items, anchors, timecodes, literal values and dates", () => {
  expect(accepted(good()).markdown).toContain("speech_guide_version: 5")
})

it("accepts a typed summary point that an outcome of its kind overlaps, and refuses one that none overlaps", () => {
  const typed = good()
  items(typed.header, "summary_points")[0]!.kind = "agreement"
  typed.records[3] = canonical(["guide", "b1", "agreement", {statement: [2]}])
  items(typed.header, "summary_points")[0]!.anchors = ["speech-s2..speech-s2"]
  accepted(typed)
  const unmatched = good()
  items(unmatched.header, "summary_points")[0]!.kind = "agreement"
  unmatched.records[3] = canonical(["guide", "b1", "agreement", {statement: [1]}])
  refused(unmatched)
})

it("reads a string that YAML 1.1 would leave plain but YAML 1.2 reads as a number as the string", () => {
  const model = good()
  items(model.header, "summary_points")[0]!.statement = "1e3"
  items(model.header, "topics")[0]!.keywords = ["1e3"]
  expect(stringify(model.header)).toContain('"1e3"')
  accepted(model)
})

it("refuses each malformed version-5 note by a stable reason", () => {
  const mutate = (change: (model: Model) => void, reason = "invalid_speech_timeline") => {
    const model = good()
    change(model)
    refused(model, reason)
  }
  mutate((m) => { items(m.header, "facts")[0]!.anchors = ["speech-s9..speech-s9"] })
  mutate((m) => { items(m.header, "facts")[0]!.anchors = ["speech-s1..speech-s1"] })
  mutate((m) => { items(m.header, "facts")[0]!.anchors = ["speech-s2"] })
  mutate((m) => { items(m.header, "facts")[0]!.anchors = [] })
  mutate((m) => { items(m.header, "facts")[0]!.date = "April" })
  mutate((m) => { m.guide = m.guide.replace("## Contents", "## Brief\n\n- A point [0:00:01–0:00:03](#speech-s1) <!--mdfy-speech-b1-->\n\n## Contents") })
  mutate((m) => { m.guide = m.guide.replace(" [0:00:01", " · The budget [0:00:01") })
  mutate((m) => { m.guide = m.guide.replace("[0:00:01–0:00:03]", "[0:00:01–0:00:04]") })
  mutate((m) => { items(m.header, "outcomes")[0]!.id = "o2" })
  mutate((m) => { items(m.header, "facts")[0]!.id = "k2" })
  mutate((m) => { [m.records[5], m.records[6]] = [m.records[6]!, m.records[5]!] })
  mutate((m) => { items(m.header, "dates")[0]!.anchors = ["speech-s1..speech-s1"] })
  mutate((m) => { items(m.header, "dates")[0]!.items = ["k1"] })
  mutate((m) => { delete m.header.dates })
  mutate((m) => { items(m.header, "facts")[0]!.topic = "t9" })
  mutate((m) => { items(m.header, "outcomes")[0]!.kind = "decision" })
  mutate((m) => { m.header.speech_guide_version = 4 }, "invalid_note_header")
  mutate((m) => { m.header.speech_guide_version = 3 })
})

it("refuses header items in a note of an earlier guide version", () => {
  const withKeys = good()
  withKeys.header.speech_guide_version = 3
  refused(withKeys)
})

it("orders anchors numerically across passages and splits them at a gap of 20,000 ms", () => {
  const model = good()
  // Segments 1 and 3 are 400 s apart, so an item that cites both has two passages, in ordinal order.
  items(model.header, "summary_points")[0]!.anchors = ["speech-s1..speech-s1", "speech-s3..speech-s3"]
  model.records[0] = '["span",1,1,0,27]'
  model.records.splice(3, 0, '["span",4,3,0,6]')
  model.records[4] = canonical(["guide", "b1", null, {statement: [1, 4]}])
  accepted(model)
  items(model.header, "summary_points")[0]!.anchors = ["speech-s3..speech-s3", "speech-s1..speech-s1"]
  refused(model)
})

// The golden notes the Python writer keeps: one set of bytes pins both languages.
const fixtureDir = new URL("../../mdfy-pipeline/tests/fixtures/", import.meta.url)
const goldens = (folder: string) => readdirSync(new URL(folder + "/", fixtureDir)).filter((name) => name.endsWith(".md")).sort()
const goldenRead = (folder: string, name: string, model = "speech-fixture") => {
  const markdown = readFileSync(new URL(folder + "/" + name, fixtureDir), "utf8")
  const source = /^sha256: ([0-9a-f]{64})$/m.exec(markdown)![1]!
  const enriched = /^enriched_by: (.+)$/m.exec(markdown)?.[1] ?? model
  return verifyNote({markdown, sha256: hash(markdown)}, source, "media", {state: "done", model: enriched})
}

it("accepts every golden version-5 note, and every earlier speech golden as before", () => {
  const v5 = goldens("speech_v5")
  expect(v5.length).toBeGreaterThanOrEqual(9)
  for (const name of v5) expect(goldenRead("speech_v5", name).markdown, name).toContain("speech_guide_version: 5")
  for (const folder of ["speech_v2", "speech_v3"]) {
    expect(goldens(folder).length).toBeGreaterThan(0)
    for (const name of goldens(folder)) goldenRead(folder, name)
  }
})
