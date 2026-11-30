import { createHash } from "node:crypto"
import { Predicate, Schema } from "effect"
import { holdsLiteral } from "./PipelineLiteral.ts"

const maxNoteBytes = 16 * 1024 * 1024
const maxSegments = 10_000
const maxRecordBytes = 2048
const appendix = "<!-- mdfy-speech-timeline-v1\n"
const guideStart = "<!--mdfy-speech-guide-->\n\n"
const guideEnd = "<!--mdfy-speech-guide-end-->\n\n"
const digest = Schema.String.check(Schema.isPattern(/^[0-9a-f]{64}$/))

function intBetween(min: number, max: number) {
  return Schema.Int.check(Schema.isGreaterThanOrEqualTo(min), Schema.isLessThanOrEqualTo(max))
}

export const SpeechHeaderFields = {
  media_kind: Schema.Literals(["audio", "video"]),
  container: Schema.Literals(["ogg", "wav", "mp3", "mov", "aac", "flac", "matroska"]),
  media_type: Schema.String,
  size_bytes: intBetween(1, 2 * 1024 ** 3),
  converter: Schema.Literal("whisper"),
  audio_stream: intBetween(0, 2 ** 31 - 1),
  duration_ms: intBetween(1, 7_200_000),
  speech_timeline_version: Schema.Literal(1),
  transcript_sha256: digest,
  timeline_sha256: digest,
  speech_guide_version: Schema.optionalKey(Schema.Literals([1, 2, 3]))
}
const SpeechHeader = Schema.Struct(SpeechHeaderFields)
type SpeechHeader = typeof SpeechHeader.Type

function need(value: unknown): asserts value {
  if (!value) throw new Error("invalid_speech_timeline")
}

function hash(value: string) {
  return createHash("sha256").update(value).digest("hex")
}

function clock(ms: number) {
  const h = Math.floor(ms / 3_600_000)
  const m = Math.floor(ms / 60_000) % 60
  const s = Math.floor(ms / 1000) % 60
  return h + ":" + String(m).padStart(2, "0") + ":" + String(s).padStart(2, "0") + "." + String(ms % 1000).padStart(3, "0")
}

const punctuation = /[\x21-\x2f\x3a-\x40\x5b-\x60\x7b-\x7e·]/g
const whitespace = /\p{White_Space}+/gu
function literal(value: string) {
  return value.replace(punctuation, (char) => "&#" + char.charCodeAt(0) + ";")
}

// Split at "; " except where the ";" closes a decimal entity such as "&#44;".
function readKeywords(value: string) {
  const fields: Array<string> = []
  let start = 0
  for (const token of value.matchAll(/&#[0-9]+;|; /g)) {
    if (token[0] !== "; ") continue
    fields.push(value.slice(start, token.index))
    start = token.index + 2
  }
  fields.push(value.slice(start))
  return fields.map(readLiteral)
}

function readLiteral(value: string) {
  const text = value.replace(/&#[0-9]{1,4};/g, (entity) => String.fromCharCode(Number(entity.slice(2, -1))))
  need(text && !/[\x00-\x1f\x7f]/.test(text) && text.replace(whitespace, " ").replace(/^ | $/g, "") === text &&
    literal(text) === value)
  return text
}

const recordPattern = /^s[1-9][0-9]* (0|[1-9][0-9]*) (0|[1-9][0-9]*) (0|[1-9][0-9]*) (0|[1-9][0-9]*)$/
const headings = ["Brief", "Contents", "Outcomes"] as const
const prefixes = ["b", "t", "o"] as const
const qualifiers = ["attribution", "actor", "due", "condition", "scope", "modality", "certainty"] as const
const outcomeKinds = new Set(["agreement", "proposal", "goal", "action", "open_question"])
const link = /^\[§([1-9][0-9]*)\]\(#speech-s\1\)$/
// Version 3 (SPEC-020): identity rows open the Contents list and the other fact rows nest under a topic row.
const factKinds = new Set(["event", "quantity", "requirement", "target"])
const factFieldOrder = ["title", "force", "target", "value", "amount", "date", "author", "period", "party", "role"] as const
const identityFields = ["title", "author", "date", "period", "party"] as const
const requiredFacts: Record<string, readonly string[]> = {
  event: ["date"], quantity: ["amount"], requirement: ["force"], target: ["target"]
}
const optionalFacts: Record<string, readonly string[]> = {requirement: ["date"], target: ["value"]}

/** Exactly the fields a fact kind allows: its statement and required fields, then its optional ones. */
function factFieldsAllowed(kind: string, names: string[]) {
  if (kind === "identity") {
    const main = names.filter((name) => (identityFields as readonly string[]).includes(name))
    return main.length === 1 && names.every((name) => name === main[0] || (name === "role" && main[0] === "party"))
  }
  const required = ["statement", ...requiredFacts[kind]!]
  return required.every((name) => names.includes(name)) &&
    names.every((name) => required.includes(name) || optionalFacts[kind]?.includes(name))
}

type GuideRow = {
  id: string
  /** The heading it sits under: 0 Brief, 1 Contents, 2 Outcomes. */
  section: number
  /** For a nested fact row: how many topic rows precede it. */
  under: number
  kind: string | null
  values: Record<string, string | string[]>
  /** Version 1: the visible segment links. Version 2: empty, the visible timecodes are in `timecodes`. */
  links: number[]
  timecodes: string
}
type Times = ReadonlyArray<readonly [number, number]>
type Span = {ordinal: number; start: number; end: number; text: string}

const maxPassageGapMs = 20_000
const maxPassageLengthMs = 120_000
const maxShown = 3
const outcomeLocators = ["actor", "due", "condition", "scope", "attribution"] as const

function timecode(seconds: number) {
  const h = Math.floor(seconds / 3600)
  const m = Math.floor(seconds / 60) % 60
  const s = seconds % 60
  return h + ":" + String(m).padStart(2, "0") + ":" + String(s).padStart(2, "0")
}

/**
 * The one selection of visible timecodes of a version-2 row (SPEC-011, "Visible timecodes"), from the span IDs of
 * its fields, the ordinal of every span and the timeline rows.
 */
function selectTimecodes(row: GuideRow, fields: Record<string, number[]>, spans: Span[], times: Times) {
  const primaryKey = row.id[0] === "t" ? "description" : fields.statement
    ? "statement" : identityFields.find((name) => fields[name])!
  const primary = new Set(fields[primaryKey]!)
  const reached = [...new Set(Object.values(fields).flat().map((id) => spans[id - 1]!.ordinal))].sort((a, b) => a - b)
  const passages: Array<{first: number; last: number}> = []
  for (const ordinal of reached) {
    const current = passages.at(-1)
    if (current && times[ordinal - 1]![0] - times[current.last - 1]![1] <= maxPassageGapMs &&
        times[ordinal - 1]![1] - times[current.first - 1]![0] <= maxPassageLengthMs) {
      current.last = ordinal
    } else {
      passages.push({first: ordinal, last: ordinal})
    }
  }
  const passageOf = (id: number) => passages.findLastIndex((passage) => passage.first <= spans[id - 1]!.ordinal)
  const weight = new Map<number, number>()
  for (const id of primary) weight.set(passageOf(id), (weight.get(passageOf(id)) ?? 0) + 1)
  const withPrimary = [...weight.keys()].sort((a, b) => a - b)
  let heaviest = withPrimary[0]!
  for (const index of withPrimary) if (weight.get(index)! > weight.get(heaviest)!) heaviest = index
  const candidates = [heaviest, withPrimary.at(-1)!]
  // Step (iii): an outcome ranks its qualifiers, a fact row its other fields in index field order.
  const ranked = row.id[0] === "o" ? outcomeLocators : row.id[0] === "k" ? factFieldOrder : []
  for (const key of ranked) if (key !== primaryKey && fields[key]) candidates.push(passageOf(fields[key][0]!))
  candidates.push(withPrimary[0]!)
  const chosen: number[] = []
  for (const index of candidates) if (chosen.length < maxShown && !chosen.includes(index)) chosen.push(index)
  return chosen.sort((a, b) => a - b).map((index) => {
    const {first, last} = passages[index]!
    return "[" + timecode(Math.floor(times[first - 1]![0] / 1000)) + "\u2013" +
      timecode(Math.ceil(times[last - 1]![1] / 1000)) + "](#speech-s" + first + ")"
  }).join(" ")
}

function readGuide(visible: string, version: 1 | 2 | 3): GuideRow[] {
  const rows: GuideRow[] = []
  const counts: Record<string, number> = {b: 0, t: 0, k: 0, o: 0}
  let past = -1
  let topics = 0
  need(visible.endsWith("\n\n"))
  for (const group of visible.slice(0, -2).split("\n\n")) {
    const heading = /^## ([A-Z][a-z]+)$/.exec(group)?.[1]
    if (heading) {
      const index = headings.findIndex((value) => value === heading)
      need(index > past && (past === -1 || rows.at(-1)?.section === past))
      past = index
      continue
    }
    need(past >= 0 && rows.at(-1)?.section !== past)
    for (const line of group.split("\n")) {
      // Version 3: an identity row is a top-level `k` row and any other fact row a nested one; both are numbered
      // `k` in visible order, apart from the topic rows, which keep their own numbers.
      const nested = version === 3 && past === 1 && line.startsWith("  - ")
      const identity = version === 3 && past === 1 && line.startsWith("- **identity** ")
      const prefix = nested || identity ? "k" : prefixes[past]!
      const id = prefix + String(++counts[prefix]!)
      const marker = "<!--mdfy-speech-" + id + "-->"
      need(line.startsWith(nested ? "  - " : "- ") && line.endsWith(marker))
      if (prefix === "t") topics++
      if (identity) need(topics === 0)
      if (nested) need(topics > 0)
      const content = line.slice(nested ? 4 : 2, -marker.length)
      const start = content.indexOf(version === 1 ? " [§" : " [")
      need(start > 0 && content.endsWith(" "))
      const shown = content.slice(start + 1, -1)
      const links = version !== 1 ? [] : shown.split(" ").map((candidate) => Number(link.exec(candidate)?.[1]))
      need(links.every((value, n) => Number.isSafeInteger(value) && (n === 0 || value > links[n - 1]!)))
      const parts = content.slice(0, start).split(" · ")
      const first = parts.shift()!
      const values: GuideRow["values"] = {}
      let kind: string | null = null
      if (past === 0) {
        need(parts.length === 0)
        const typed = version >= 2 ? /^\*\*([a-z_]+)\*\* (.+)$/.exec(first) : null
        if (typed) {
          need(outcomeKinds.has(typed[1]!))
          kind = typed[1]!
        }
        values.statement = readLiteral(typed ? typed[2]! : first)
      } else if (prefix === "k") {
        // A fact row: `**K** statement · Label=Value…`, or an identity row `**identity** Label=Value…`.
        const head = identity ? /^\*\*identity\*\* ([A-Z][a-z]+=.+)$/.exec(first) : /^\*\*([a-z_]+)\*\* (.+)$/.exec(first)
        need(head)
        let labelled = parts
        if (identity) {
          kind = "identity"
          labelled = [head[1]!, ...parts]
        } else {
          need(factKinds.has(head[1]!))
          kind = head[1]!
          values.statement = readLiteral(head[2]!)
        }
        let lastOrder = -1
        for (const part of labelled) {
          const equals = part.indexOf("=")
          need(equals > 0)
          const label = part.slice(0, equals)
          const name = label.toLowerCase()
          const order = (factFieldOrder as readonly string[]).indexOf(name)
          need(order > lastOrder && label === name[0]!.toUpperCase() + name.slice(1))
          lastOrder = order
          values[name] = readLiteral(part.slice(equals + 1))
        }
        need(factFieldsAllowed(kind, Object.keys(values)))
      } else if (past === 1) {
        need(parts.length === 1 || parts.length === 2)
        values.title = readLiteral(first)
        values.description = readLiteral(parts[0]!)
        if (parts[1] !== undefined) values.keywords = readKeywords(parts[1])
      } else {
        const outcome = /^\*\*([a-z_]+)\*\* (.+)$/.exec(first)
        need(outcome && outcomeKinds.has(outcome[1]!))
        kind = outcome[1]!
        values.statement = readLiteral(outcome[2]!)
        let last = -1
        for (const part of parts) {
          const fieldIndex = qualifiers.findIndex((key) => part.startsWith(key[0]!.toUpperCase() + key.slice(1) + "="))
          need(fieldIndex > last)
          last = fieldIndex
          const field = qualifiers[fieldIndex]!
          values[field] = readLiteral(part.slice(field.length + 1))
        }
      }
      rows.push({id, section: past, under: topics, kind, values, links, timecodes: version === 1 ? "" : shown})
    }
  }
  need(rows.length !== 0 && rows.at(-1)?.section === past)
  return rows
}

function canonicalRecord(value: unknown) {
  return JSON.stringify(value).replace(/[-<>&]/g, (char) => "\\u" + char.charCodeAt(0).toString(16).padStart(4, "0"))
}

const guideContinuationPrefix = canonicalRecord(["guide-more"]).slice(0, -1) + ","

function parseRecord(line: string) {
  need(Buffer.byteLength(line) <= maxRecordBytes)
  const value: unknown = JSON.parse(line)
  need(Array.isArray(value) && canonicalRecord(value) === line)
  return value as unknown[]
}

function ascendingRefs(value: unknown, spanCount: number): number[] {
  need(Array.isArray(value) && value.length > 0 && value.every((id, index) =>
    Number.isSafeInteger(id) && id >= 1 && id <= spanCount && (index === 0 || id > value[index - 1])))
  return value as number[]
}

function readGuideRecords(rows: GuideRow[], records: string[], segments: Buffer[], times: Times, version: 1 | 2 | 3) {
  const used = new Set<number>()
  const spans: Span[] = []
  const seenRows = new Set<string>()
  const statements: Array<{row: GuideRow; ids: number[]}> = []
  const identityKeys: Array<[number, number, Buffer]> = []
  const nestedKeys = new Map<number, Array<[number, Buffer]>>()
  let previous = [0, 0, 0]
  let index = 0
  while (records[index]?.startsWith('["span",')) {
    const record = parseRecord(records[index++]!)
    need(record.length === 5 && record[1] === spans.length + 1)
    const [ordinal, start, end] = record.slice(2)
    need(typeof ordinal === "number" && Number.isSafeInteger(ordinal) && ordinal > 0 && ordinal <= segments.length &&
      typeof start === "number" && Number.isSafeInteger(start) && start >= 0 &&
      typeof end === "number" && Number.isSafeInteger(end) && start < end && end <= segments[ordinal - 1]!.length)
    need(ordinal > previous[0]! || ordinal === previous[0] &&
      (start > previous[1]! || start === previous[1] && end > previous[2]!))
    const text = new TextDecoder("utf-8", {fatal: true}).decode(segments[ordinal - 1]!.subarray(start, end))
    spans.push({ordinal, start, end, text})
    previous = [ordinal, start, end]
  }

  for (const row of rows) {
    const binding = parseRecord(records[index++]!)
    need(binding.length === 4 && binding[0] === "guide" && binding[1] === row.id && binding[2] === row.kind &&
      Predicate.isObject(binding[3]) && !Array.isArray(binding[3]))
    const keys = Object.keys(row.values)
    const fields = binding[3] as Record<string, unknown>
    if (Object.keys(fields).length === 0) {
      for (const key of keys) {
        const visible = row.values[key]!
        const groups = Array.isArray(visible) ? visible.map((_, n) => n + 1) : [null]
        const values: number[][] = []
        for (const ordinal of groups) {
          const all: number[] = []
          let past: number[] | undefined
          while (records[index]?.startsWith(guideContinuationPrefix)) {
            const next = parseRecord(records[index]!)
            if (next[1] !== row.id || next[2] !== key || next[3] !== ordinal) break
            need(next.length === 5)
            const ids = ascendingRefs(next[4], spans.length)
            if (past) need(past.at(-1)! < ids[0]! &&
              Buffer.byteLength(canonicalRecord([...next.slice(0, 4), [...past, ids[0]]])) > maxRecordBytes)
            for (const id of ids) all.push(id)
            past = ids
            index++
          }
          need(all.length > 0)
          values.push(all)
        }
        fields[key] = Array.isArray(visible) ? values : values[0]!
      }
      need(Buffer.byteLength(canonicalRecord(binding)) > maxRecordBytes)
    }
    need(JSON.stringify(Object.keys(fields)) === JSON.stringify(keys))
    const links = new Set<number>()
    const ids: Record<string, number[]> = {}
    for (const [key, field] of Object.entries(fields)) {
      const visible = row.values[key]!
      const groups = Array.isArray(visible) ? field : [field]
      need(Array.isArray(groups) && groups.length === (Array.isArray(visible) ? visible.length : 1))
      for (const refs of groups) {
        for (const id of ascendingRefs(refs, spans.length)) {
          used.add(id)
          links.add(spans[id - 1]!.ordinal)
          ;(ids[key] ??= []).push(id)
        }
      }
    }
    if (version === 1) {
      need(JSON.stringify([...links].sort((a, b) => a - b)) === JSON.stringify(row.links))
    } else {
      need(selectTimecodes(row, ids, spans, times) === row.timecodes)
      if (row.id[0] === "b" || row.id[0] === "o") statements.push({row, ids: ids.statement!})
      if (row.id[0] === "k") {
        need(version === 3 && row.kind !== null)
        // The literal rule, per value field: its spans' text, joined by one space, holds the visible value.
        for (const [key, value] of Object.entries(row.values)) {
          if (key !== "statement") need(holdsLiteral(value as string, ids[key]!.map((id) => spans[id - 1]!.text).join(" ")))
        }
        const lowest = Math.min(...Object.values(ids).flat())
        // A tie is broken by the bytes of the canonical record of the kind, the visible values and the bindings.
        const tie = Buffer.from(canonicalRecord([row.kind, row.values, fields]))
        if (row.kind === "identity") {
          const main = identityFields.find((name) => ids[name])!
          identityKeys.push([identityFields.indexOf(main), lowest, tie])
        } else {
          const list = nestedKeys.get(row.under) ?? []
          list.push([lowest, tie])
          nestedKeys.set(row.under, list)
        }
      }
    }
    const identity = canonicalRecord([row.id[0], row.kind, row.values, fields])
    need(!seenRows.has(identity))
    seenRows.add(identity)
  }
  need(index === records.length && used.size === spans.length)
  // Identity rows go by group, nested facts per topic; each by the smallest span ID of its evidence, then by the bytes
  // (not the UTF-16 code units) of its canonical record. Caps bind the writer only, as the Brief caps do.
  const inOrder = <T extends readonly [number, ...unknown[]]>(keys: T[], compare: (a: T, b: T) => number) =>
    keys.every((key, n) => n === 0 || compare(keys[n - 1]!, key) <= 0)
  need(inOrder(identityKeys, (a, b) => a[0] - b[0] || a[1] - b[1] || Buffer.compare(a[2], b[2])))
  for (const keys of nestedKeys.values()) {
    need(inOrder(keys, (a, b) => a[0] - b[0] || Buffer.compare(a[1], b[1])))
  }
  const intersects = (a: number, b: number) => spans[a - 1]!.ordinal === spans[b - 1]!.ordinal &&
    spans[a - 1]!.start < spans[b - 1]!.end && spans[b - 1]!.start < spans[a - 1]!.end
  for (const brief of statements) {
    if (brief.row.id[0] !== "b" || brief.row.kind === null) continue
    need(statements.some((outcome) => outcome.row.id[0] === "o" && outcome.row.kind === brief.row.kind &&
      outcome.ids.some((id) => brief.ids.some((other) => intersects(id, other)))))
  }
}

/** Verify visible timestamps, UTF-8 ranges and the evidence links without the source or SQLite. */
export function validateSpeechBody(body: string, header: SpeechHeader, wholeNoteBytes: number) {
  need(wholeNoteBytes <= maxNoteBytes && !body.includes("\r") && body.endsWith("\n-->\n"))
  const defaultType = {
    ogg: header.media_kind + "/ogg", wav: "audio/wav", mp3: "audio/mpeg",
    mov: header.media_kind + "/mp4", aac: "audio/aac", flac: "audio/flac", matroska: header.media_kind + "/matroska"
  }
  need(header.media_type === defaultType[header.container])
  const appendixOffset = body.indexOf(appendix)
  need(appendixOffset > 0 && body.indexOf(appendix, appendixOffset + appendix.length) === -1)
  let visible = body.slice(0, appendixOffset)
  const records = body.slice(appendixOffset + appendix.length, -5).split("\n")
  let guide: GuideRow[] = []
  if (header.speech_guide_version !== undefined) {
    const end = visible.indexOf(guideEnd)
    need(visible.startsWith(guideStart) && end > guideStart.length)
    guide = readGuide(visible.slice(guideStart.length, end), header.speech_guide_version)
    visible = visible.slice(end + guideEnd.length)
  }

  const timeContents = "## Time Contents\n\n"
  const transcript = "\n\n## Transcript\n\n"
  const divider = visible.indexOf(transcript)
  need(visible.startsWith(timeContents) && divider >= timeContents.length && visible.endsWith("\n\n"))
  const contents = visible.slice(timeContents.length, divider)
  const transcriptRows = visible.slice(divider + transcript.length, -2).split("\n")
  need(transcriptRows.length <= maxSegments && transcriptRows.length <= records.length)
  const segments: Buffer[] = []
  const times: Array<readonly [number, number]> = []
  const textRows: string[] = []
  const buckets: string[] = []
  let byteStart = 0
  let previousEnd = 0
  let previousBucket = -1
  for (const [index, row] of transcriptRows.entries()) {
    const record = records[index]!
    const n = index + 1
    const anchor = "speech-s" + n
    const match = recordPattern.exec(record)
    need(match && record.startsWith("s" + n + " ") && record.length <= 96)
    const [lo, hi, start, end] = match.slice(1).map(Number) as [number, number, number, number]
    need(Number.isSafeInteger(lo) && Number.isSafeInteger(hi) && lo >= previousEnd && lo < hi && hi <= header.duration_ms)
    const rowPrefix = '- <a id="' + anchor + '"></a>[' + clock(lo) + '](#' + anchor + ') '
    need(row.startsWith(rowPrefix))
    const text = readLiteral(row.slice(rowPrefix.length))
    const bytes = Buffer.from(text)
    need(start === byteStart && end === byteStart + bytes.length)
    byteStart = end + 1
    previousEnd = hi
    segments.push(bytes)
    times.push([lo, hi])
    textRows.push(text)
    const bucket = Math.floor(lo / 300_000)
    if (bucket !== previousBucket) {
      buckets.push("- [" + clock(bucket * 300_000) + "](#" + anchor + ")")
      previousBucket = bucket
    }
  }

  need(buckets.join("\n") === contents && hash(textRows.join("\n")) === header.transcript_sha256 &&
    hash(records.slice(0, segments.length).join("\n") + "\n" + header.duration_ms + " " +
      header.audio_stream + "\n") === header.timeline_sha256)
  readGuideRecords(guide, records.slice(segments.length), segments, times, header.speech_guide_version ?? 1)
}
