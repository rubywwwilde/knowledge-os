// SPEC-128. Resolve positions from the exact note and the rendered prefix the writer received.
// Nothing here edits the search index or asks the writer to choose a time.
import { Schema } from "effect"
import { createHash } from "node:crypto"
import type { AnswerPassage, AnswerStatement, GraphFact } from "./McpAnswer.ts"
import { describesRecording } from "@knowledge-os/lake/Speakers"
import { contentIdForm } from "./FileTrash.ts"
import { type Heard, innerNames, wordsOf } from "./RecordingLines.ts"
import type { NoteRead } from "./PipelineView.ts"

const NoteRange = Schema.Struct({ offset: Schema.Int, bytes: Schema.Int })
export const Row = Schema.Struct({ startMs: Schema.Int, endMs: Schema.Int, segment: Schema.Int, noteRange: NoteRange })
export const Box = Schema.Struct({
  origin: Schema.Literal("top_left"), unit: Schema.Literal("pt"),
  left: Schema.Finite, top: Schema.Finite, right: Schema.Finite, bottom: Schema.Finite,
  pageWidth: Schema.Finite, pageHeight: Schema.Finite
})
const Identity = {
  fileId: Schema.optionalKey(Schema.String), contentId: Schema.optionalKey(Schema.String),
  noteContentId: Schema.optionalKey(Schema.String), epoch: Schema.optionalKey(Schema.Int)
}
export const Destination = Schema.Union([
  Schema.Struct({ ...Identity, passage: Schema.Int, reference: Schema.optionalKey(Schema.String), kind: Schema.Literal("time"), ...Row.fields }),
  Schema.Struct({ ...Identity, passage: Schema.Int, reference: Schema.optionalKey(Schema.String), kind: Schema.Literal("page"), number: Schema.Int, bbox: Schema.optionalKey(Box) }),
  Schema.Struct({ ...Identity, passage: Schema.Int, reference: Schema.optionalKey(Schema.String), kind: Schema.Literal("text"), noteRange: NoteRange }),
  Schema.Struct({
    ...Identity, passage: Schema.Int, reference: Schema.optionalKey(Schema.String), kind: Schema.Literal("passage"),
    reason: Schema.Literals(["ambiguous", "no_location", "invalid_location", "limit"]),
    choices: Schema.optionalKey(Schema.Array(Row))
  }),
  Schema.Struct({
    ...Identity, passage: Schema.Int, reference: Schema.optionalKey(Schema.String), kind: Schema.Literal("unavailable"),
    reason: Schema.Literals(["changed", "no_current_file", "unreadable"])
  })
])
export type Destination = typeof Destination.Type

type Passage = typeof AnswerPassage.Type
type Statement = typeof AnswerStatement.Type
export type Position = typeof Row.Type
export type Spoken = { readonly position: Position; readonly text: string }
type Note = Extract<NoteRead, { found: true }>
type Span = typeof NoteRange.Type

const hash = (text: string) => createHash("sha256").update(text).digest("hex")
const endOf = (range: Span) => range.offset + range.bytes
const slice = (buffer: Buffer, range: Span) => {
  const end = endOf(range)
  if (range.offset < 0 || range.bytes <= 0 || end > buffer.length ||
    (buffer[range.offset]! & 192) === 128 || (end < buffer.length && (buffer[end]! & 192) === 128)) return undefined
  return buffer.toString("utf8", range.offset, end)
}

// Harness exports contain the original speech body in numbered fragments. Each fragment
// starts on a line boundary. Keep both byte coordinates while removing the wrappers.
function unframe(markdown: string, at: number, version: number, size: number, expected: string) {
  const lead = version === 2 ? /^<!--(mdfy-v3-(?:0|[1-9]\d*)-)open-f1-->/
    : /^<!--(mdfy-v3-(?:0|[1-9]\d*)-)guide-->\n## Contents\n/
  const prefix = lead.exec(markdown.slice(at))?.[1]
  if (!prefix || !(size > 0)) return undefined
  if (version === 1) {
    const close = `<!--${prefix}guide-end-->\n`
    const end = markdown.indexOf(close, at)
    if (end < 0) return undefined
    at = end + close.length
  }
  let noteOffset = Buffer.byteLength(markdown.slice(0, at))
  let offset = 0
  const chunks: Array<string> = []
  const positions: Array<{ offset: number; noteOffset: number }> = []
  while (at < markdown.length) {
    const n = chunks.length + 1
    const anchor = `${prefix}f${n}`
    const open = `<!--${prefix}open-f${n}--><a id="${anchor}"></a>\n` + (version === 2 ? `^${anchor}\n\n` : "")
    const close = `<!--${prefix}close-f${n}-->\n`
    if (!markdown.startsWith(open, at)) return undefined
    const start = at + open.length
    const end = markdown.indexOf(close, start)
    if (end <= start || markdown[end - 1] !== "\n") return undefined
    let text = markdown.slice(start, end)
    if (text.includes(prefix)) return undefined
    at = end + close.length
    let bytes = Buffer.byteLength(text)
    if (at === markdown.length && offset + bytes === size + 1) {
      if (bytes === 1 || text.endsWith("\n\n")) return undefined
      text = text.slice(0, -1)
      bytes--
    }
    positions.push({ offset, noteOffset: noteOffset + open.length })
    chunks.push(text)
    noteOffset += open.length + bytes + close.length
    offset += bytes
  }
  const body = chunks.join("")
  if (offset !== size || expected !== `sha256:${hash(body)}`) return undefined
  return { body, positions }
}

const punctuation = /[!-/:-@[-`{-~·]/gu
const escape = (text: string) => text.replace(punctuation, (char) => `&#${char.charCodeAt(0)};`)
const decode = (literal: string) => literal.replace(/&#(\d{1,3});/gu, (_, digits: string) => String.fromCharCode(Number(digits)))
export const clock = (ms: number) => {
  const seconds = Math.floor(ms / 1000)
  const pair = (n: number) => String(n % 60).padStart(2, "0")
  return `${Math.floor(seconds / 3600)}:${pair(Math.floor(seconds / 60))}:${pair(seconds)}.${String(ms % 1000).padStart(3, "0")}`
}

function timeline(markdown: string, contentId: string): Array<Spoken> | undefined {
  const headerEnd = markdown.indexOf("\n---\n\n")
  if (!markdown.startsWith("---\n") || headerEnd < 0) return undefined
  // Only canonical, top-level scalar fields written by timeline.py and the Harness.
  const fields = new Map<string, string>()
  for (const field of markdown.slice(4, headerEnd).matchAll(/^(\w+): (.*)$/gm)) {
    if (fields.has(field[1]!)) return undefined
    fields.set(field[1]!, field[2]!)
  }
  const integer = (key: string) => /^(0|[1-9]\d*)$/.test(fields.get(key) ?? "") ? Number(fields.get(key)) : NaN
  const digest = (key: string) => fields.get(key)?.replace(/^'([0-9a-f]{64})'$/, "$1")
  if (fields.get("kind") !== "media" || `sha256:${digest("sha256")}` !== contentId) return undefined
  const version = fields.has("enrich_format_version") ? integer("enrich_format_version") : 0
  if (fields.has("enrich_format_version") && version !== 1 && version !== 2) return undefined
  const start = headerEnd + "\n---\n\n".length
  const source = version === 0
    ? { body: markdown.slice(start), positions: [{ offset: 0, noteOffset: Buffer.byteLength(markdown.slice(0, start)) }] }
    : unframe(markdown, start, version, integer("source_bytes"), fields.get("source_sha256") ?? "")
  if (!source) return undefined
  const duration = fields.has("duration_ms") ? integer("duration_ms") : version === 0 ? NaN : 7_200_000
  if (!(duration > 0 && duration <= 7_200_000)) return undefined
  const { body, positions } = source
  const divider = "\n\n<!-- mdfy-speech-timeline-v1\n"
  const heading = "\n\n## Transcript\n\n"
  const at = body.indexOf(heading) + heading.length
  const end = body.indexOf(divider)
  if (!body.startsWith("## Time Contents\n\n") || at < heading.length || end <= at || !body.endsWith("\n-->\n")) return undefined
  const rows = body.slice(at, end).split("\n", 10_001)
  const records = body.slice(end + divider.length, -4)
  const lines = records.slice(0, -1).split("\n", 10_001)
  if (rows.length > 10_000 || rows.length !== lines.length) return undefined

  const result: Array<Spoken> = []
  const buckets: Array<string> = []
  let bucket = -1
  let offset = Buffer.byteLength(body.slice(0, at))
  let fragment = 0
  let cursor = 0
  let previous = 0
  for (const [index, row] of rows.entries()) {
    const segment = index + 1
    const line = lines[index]!
    if (line.length > 96) return undefined
    const [, startMs, endMs] = line.split(" ").map(Number)
    if (startMs === undefined || endMs === undefined ||
      !(previous <= startMs && startMs < endMs && endMs <= duration)) return undefined
    const anchor = `speech-s${segment}`
    const prefix = `- <a id="${anchor}"></a>[${clock(startMs)}](#${anchor}) `
    if (!row.startsWith(prefix)) return undefined
    const literal = row.slice(prefix.length)
    const text = decode(literal)
    if (!text || text !== text.trim().replace(/\s+/gu, " ") || /[\x00-\x1f\x7f]/u.test(text) || escape(text) !== literal) return undefined
    const stop = cursor + Buffer.byteLength(text)
    if (line !== `s${segment} ${startMs} ${endMs} ${cursor} ${stop}`) return undefined
    if (Math.floor(startMs / 300_000) !== bucket) {
      bucket = Math.floor(startMs / 300_000)
      buckets.push(`- [${clock(bucket * 300_000)}](#${anchor})`)
    }
    while (positions[fragment + 1] && positions[fragment + 1]!.offset <= offset) fragment++
    const mark = positions[fragment]!
    const noteRange = { offset: mark.noteOffset + offset - mark.offset + prefix.length, bytes: Buffer.byteLength(literal) }
    result.push({ text, position: { segment, startMs, endMs, noteRange } })
    offset += prefix.length + noteRange.bytes + 1
    cursor = stop + 1
    previous = endMs
  }
  if (body.slice(0, at - heading.length) !== `## Time Contents\n\n${buckets.join("\n")}`) return undefined
  if (version === 0 || fields.has("speech_timeline_version") || fields.has("timeline_sha256") || fields.has("transcript_sha256")) {
    const stream = integer("audio_stream")
    if (integer("speech_timeline_version") !== 1 || !(stream >= 0 && stream <= 2 ** 31 - 1) ||
      hash(result.map((row) => row.text).join("\n")) !== digest("transcript_sha256") ||
      hash(`${records}${duration} ${stream}\n`) !== digest("timeline_sha256")) return undefined
  }
  return result
}

// An offset into rendered UTF-8 is not an offset into the note. Map a partial last
// row back through the punctuation escape and never offer a row outside the prefix.
function sentRows(buffer: Buffer, rows: Array<Spoken>, passage: Passage) {
  const spoken: Array<Spoken> = []
  const range = passage.range
  for (const row of rows) {
    const source = row.position.noteRange
    const offset = Math.max(source.offset, range.offset)
    const bytes = Math.min(endOf(source), endOf(range)) - offset
    if (bytes <= 0) continue
    const literal = slice(buffer, { offset, bytes })
    if (!literal) return undefined
    const text = decode(literal)
    if (escape(text) !== literal) return undefined
    const trimmed = text.trim()
    if (trimmed) spoken.push({
      text: trimmed,
      position: { ...row.position, noteRange: {
        offset: offset + Buffer.byteLength(text.slice(0, text.indexOf(trimmed))), bytes: Buffer.byteLength(escape(trimmed))
      } }
    })
  }
  const full = spoken.map((row) => row.text).join(" ")
  const rendered = Buffer.from(full)
  const sent = slice(rendered, { offset: 0, bytes: passage.sentBytes })
  if (!sent || !passage.text || !full.startsWith(passage.text) || (!passage.truncated && full !== passage.text) ||
    passage.sentWhole !== (rendered.length === passage.sentBytes)) return undefined
  let left = sent.length
  const eligible: Array<Spoken> = []
  for (const { text, position } of spoken) {
    if (left <= 0) break
    const part = text.slice(0, left).trimEnd()
    if (part) eligible.push({
      text: part,
      position: { ...position, noteRange: { offset: position.noteRange.offset, bytes: Buffer.byteLength(escape(part)) } }
    })
    left -= text.length + 1
  }
  return eligible
}

const normalized = (text: string) => text.normalize("NFC").toLowerCase().trim().replace(/\s+/gu, " ")
function witnessed(rows: Array<Spoken>, statement: Statement, facts: ReadonlyArray<typeof GraphFact.Type>, passage: number) {
  const quotes = [...statement.text.matchAll(/"([^"]+)"|“([^”]+)”|«([^»]+)»|„([^“]+)“|‘([^’]+)’|(?:^|\s)'([^']+)'/gu)]
    .map((match) => match.slice(1).find(Boolean)!)
  const witnesses = [statement.text, ...quotes, ...facts.filter((fact) =>
    fact.passage === passage && statement.facts.includes(fact.n)).map((fact) => fact.quote)]
  const texts = rows.map((row) => normalized(row.text))
  const full = texts.join(" ")
  let chosen: Position | undefined
  for (const witness of witnesses) {
    const match = normalized(witness)
    if (!match) continue
    let start = 0
    let index = 0
    for (let at = full.indexOf(match); at !== -1; at = full.indexOf(match, at + 1)) {
      while (index < texts.length && start + texts[index]!.length < at) start += texts[index++]!.length + 1
      const position = rows[index]?.position
      if (!position || at + match.length > start + texts[index]!.length || (chosen && chosen !== position)) return undefined
      chosen = position
    }
  }
  if (chosen || quotes.length || witnesses.length > 1) return chosen
  // A change in punctuation or phrasing can leave the utterance's key phrase intact.
  // Require adjacent words and every number in the claim. A tie remains a choice.
  const words = (value: string) => normalized(value).match(/[\p{L}\p{N}]+/gu) ?? []
  const claim = words(statement.text)
  const numbers = claim.filter((word) => /\p{N}/u.test(word))
  const lines = texts.map((text) => " " + words(text).join(" ") + " ")
  const matches = new Set<Position>()
  for (let i = 1; i < claim.length; i++) {
    const phrase = claim[i - 1] + " " + claim[i]
    if (phrase.length < 7) continue
    for (const [j, line] of lines.entries()) {
      if (line.includes(" " + phrase + " ") && numbers.every((value) => line.includes(" " + value + " "))) {
        matches.add(rows[j]!.position)
        if (matches.size > 1) return undefined
      }
    }
  }
  return matches.values().next().value
}

export function resolver(contentId: string, note: Note) {
  const buffer = Buffer.from(note.markdown)
  const valid = contentIdForm.test(contentId) && hash(note.markdown) === note.sha256
  let rows: Array<Spoken> | undefined
  let parsed = false
  const projections = new Map<Passage, Array<Spoken> | undefined>()
  const matches = (p: Passage) => valid && p.contentId === contentId && p.note.epoch === note.epoch &&
    p.note.contentId === `sha256:${note.sha256}`
  const locate = (p: Passage, statement: Statement | undefined, facts: ReadonlyArray<typeof GraphFact.Type>): Destination => {
    const passage = p.n
    if (!matches(p)) {
      return { passage, kind: "unavailable", reason: "changed" }
    }
    const invalid = { passage, kind: "passage", reason: "invalid_location" } as const
    const text = slice(buffer, p.range)
    if (!text?.trim()) return invalid
    if (p.kind === "media") {
      if (!parsed) {
        parsed = true
        rows = timeline(note.markdown, contentId)
      }
      if (!projections.has(p)) projections.set(p, rows && sentRows(buffer, rows, p))
      const spoken = projections.get(p)
      if (!spoken?.length) return invalid
      const row = statement ? witnessed(spoken, statement, facts, passage) : spoken.length === 1 ? spoken[0]?.position : undefined
      if (row) return { passage, kind: "time", ...row }
      if (spoken.length === 1) return { passage, kind: "passage", reason: "no_location" }
      return { passage, kind: "passage", reason: "ambiguous",
        ...(spoken.length <= 32 ? { choices: spoken.map((each) => each.position) } : {}) }
    }
    if (p.kind === "pdf" && p.page) {
      const { first, last } = p.page
      if (first <= 0 || last < first) return invalid
      if (first === last) return { passage, kind: "page", number: first }
      return { passage, kind: "passage", reason: "ambiguous" }
    }
    if (p.kind === "text") return { passage, kind: "text", noteRange: p.range }
    return { passage, kind: "passage", reason: "no_location" }
  }
  /** The rows and the names of a recording; undefined when the passage cannot be read. */
  const heard = (p: Passage): Heard | undefined => {
    locate(p, undefined, [])
    const sent = projections.get(p)?.map((row) => row.position.segment - 1)
    if (!rows || !sent?.length) return undefined
    const block = /^mentions:\n((?:[- ].*\n)+)/m.exec(note.markdown.slice(0, note.markdown.indexOf("\n---\n") + 1))?.[1] ?? ""
    const mentions = [...block.matchAll(/^[- ] name: (.*)$/gm)].flatMap((match) => wordsOf(decode(match[1]!))).filter((word) => word.length > 1)
    return { rows, sent, mentions, names: describesRecording(note.markdown) ? [...mentions, ...rows.flatMap((row) => innerNames(row.text))] : undefined }
  }
  return Object.assign(locate, { matches, heard })
}
