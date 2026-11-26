// The navigation subset of the compact v4 note wire. Only generated PPTX Contents rows
// get controls. All source text is stored and displayed as literal string content.

interface Fragment {
  readonly at: number
  readonly textEnd: number
  readonly bytes: Uint8Array
  readonly start: number
  readonly end: number
}

export interface NoteSourceLine {
  readonly start: number
  readonly end: number
}

export interface NoteCitation {
  readonly line: NoteSourceLine
  readonly position: number
  readonly label: string
}

export interface NoteContentsRow {
  readonly start: number
  readonly end: number
  readonly text: string
  readonly references: ReadonlyArray<{ readonly literal: string; readonly citations: ReadonlyArray<NoteCitation> }>
}

interface Span {
  readonly fragment: number
  readonly start: number
  readonly end: number
}

const encoder = new TextEncoder()
const decoder = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true })
const compactPptx = /^---\n\{\n  kind: pptx, media_type: application\/vnd\.openxmlformats-officedocument\.presentationml\.presentation, converter: pptx-ooxml\/1,\n/
const compactDigest = /^  section_map_version: 4, evidence_version: 2, unmarked_body_sha256: ([a-f0-9]{64})$/gm
const blockDigest = /^unmarked_body_sha256: ([a-f0-9]{64})$/gm
const blockPptx = /^---\nkind: pptx\n/
const punct = new Set(`!"#$%&'()*+,-./:;<=>?@[\\]^_\`{|}~·`)
const topic = /^t[1-9][0-9]*$/
const fact = /^k[1-9][0-9]*$/
const factFields = ["title", "force", "target", "value", "amount", "date", "author", "period", "party", "role"]
const creditRoles = ["title", "author", "date"]
const creditKey = (role: string, value: string, ids: ReadonlyArray<number>) => JSON.stringify([role, value, ids])
const factShape: Readonly<Record<string, { required: ReadonlyArray<string>; optional: ReadonlyArray<string> }>> = {
  identity: { required: [], optional: ["title", "date", "author", "period", "party", "role"] },
  event: { required: ["date"], optional: [] },
  quantity: { required: ["amount"], optional: [] },
  requirement: { required: ["force"], optional: ["date"] },
  target: { required: ["target"], optional: ["value"] }
}

const record = (value: unknown): value is Record<string, unknown> =>
  value !== null && typeof value === "object" && !Array.isArray(value)
const position = (value: unknown): value is number => typeof value === "number" && Number.isSafeInteger(value) &&
  value >= 0
const positive = (value: unknown): value is number => position(value) && value > 0
const refs = (value: unknown): value is Array<number> =>
  Array.isArray(value) && value.length > 0 &&
  value.every((id: unknown, index) => positive(id) && (index === 0 || value[index - 1] < id))

const byteBoundary = (bytes: Uint8Array, offset: number): boolean =>
  offset === bytes.length || ((bytes[offset] ?? 128) & 0xc0) !== 0x80

function fragmentsOf(markdown: string, prefix: string, start: number, stop: number): Array<Fragment> | undefined {
  const fragments: Array<Fragment> = []
  let offset = 0
  while (start < stop) {
    const number = fragments.length + 1
    const open = `<!--${prefix}open-f${number}--><a id="${prefix}f${number}"></a>\n`
    const close = `\n\n<!--${prefix}close-f${number}-->\n`
    if (!markdown.startsWith(open, start)) return undefined
    const at = start + open.length
    const end = markdown.indexOf(close, at)
    if (end <= at || end + close.length > stop) return undefined
    const text = markdown.slice(at, end)
    if (text.includes(prefix) || !text.isWellFormed()) return undefined
    const bytes = encoder.encode(text)
    fragments.push({ at, textEnd: end, bytes, start: offset, end: offset + bytes.length })
    offset += bytes.length
    start = end + close.length
  }
  return start === stop && fragments.length ? fragments : undefined
}

async function matchesBodyDigest(fragments: ReadonlyArray<Fragment>, expected: string): Promise<boolean> {
  const subtle = globalThis.crypto?.subtle
  if (!subtle) return false
  const body = new Uint8Array(fragments.at(-1)!.end)
  for (const fragment of fragments) body.set(fragment.bytes, fragment.start)
  const hash = new Uint8Array(await subtle.digest("SHA-256", body))
  return Array.from(hash, (byte) => byte.toString(16).padStart(2, "0")).join("") === expected
}

function eligibleRuns(header: string, size: number, compact: boolean): Array<[number, number]> | undefined {
  const declarations = [...header.matchAll(compact ? /^  eligible_runs: (\[.*\]),$/gm : /^eligible_runs: (\[.*\])$/gm)]
  if (declarations.length !== 1) return undefined
  const runs: unknown = JSON.parse(declarations[0]![1]!)
  if (!Array.isArray(runs) || !runs.length) return undefined
  let previous = -1
  for (const run of runs) {
    if (!Array.isArray(run) || run.length !== 2) return undefined
    const [start, end] = run as Array<unknown>
    if (!position(start) || !positive(end) || start <= previous || end <= start || end > size) return undefined
    previous = end
  }
  return runs as Array<[number, number]>
}

interface Binding {
  readonly kind: unknown
  readonly fields: Record<string, unknown>
  readonly continued: boolean
}

interface NavigationIndex {
  readonly spans: ReadonlyMap<number, Span>
  readonly bindings: ReadonlyMap<string, Binding>
  readonly credits: ReadonlySet<string>
}

function navigationIndex(
  appendix: string,
  fragments: ReadonlyArray<Fragment>,
  runs: ReadonlyArray<[number, number]>
): NavigationIndex | undefined {
  const spans = new Map<number, Span>()
  const bindings = new Map<string, Binding>()
  const credits = new Set<string>()
  const singletonRoles = new Set<string>()
  const ambiguous = new Set<string>()
  let fragment: Fragment | undefined
  let number = 0
  let run = 0
  let lastStart = -1
  let lastEnd = -1
  let guideRecords = false
  let creditOrder = -1
  let firstCreditSpan = -1
  let active: string | undefined
  for (const line of appendix.split("\n")) {
    if (line.length > 2048 || encoder.encode(line).length > 2048) return undefined
    const row: unknown = JSON.parse(line)
    // A canonical compact-index JSON line also has no repeated object keys.
    if (!Array.isArray(row) || JSON.stringify(row).replace(/[-<>&]/g, (c) =>
      `\\u${c.charCodeAt(0).toString(16).padStart(4, "0")}`) !== line) return undefined
    const [tag, id, low, high, sections] = row as Array<unknown>
    if (tag === "fragment" || tag === "more") {
      if (guideRecords) return undefined
      if (tag === "fragment") {
        fragment = fragments[number++]
        if (!fragment || row.length !== 5 || id !== number || low !== fragment.start || high !== fragment.end) {
          return undefined
        }
        lastStart = lastEnd = -1
      } else if (!fragment || id !== number || row.length !== 3) return undefined
      const annotations = tag === "fragment" ? sections : low
      if (!record(annotations)) return undefined
      if (!Object.hasOwn(annotations, "spans")) continue
      if (!Array.isArray(annotations.spans) || !annotations.spans.length) return undefined
      for (const entry of annotations.spans) {
        if (!Array.isArray(entry) || entry.length !== 3 || !fragment) return undefined
        const [spanId, start, end] = entry as Array<unknown>
        if (spanId !== spans.size + 1 || !position(start) || !positive(end) || start >= end ||
          end > fragment.bytes.length || start < lastStart || (start === lastStart && end <= lastEnd) ||
          !byteBoundary(fragment.bytes, start) || !byteBoundary(fragment.bytes, end)) return undefined
        while (runs[run] && runs[run]![1] <= fragment.start + start) run++
        const eligible = runs[run]
        if (!eligible || fragment.start + start < eligible[0] || fragment.start + end > eligible[1]) return undefined
        spans.set(spanId, { fragment: number, start, end })
        lastStart = start
        lastEnd = end
      }
      continue
    }
    guideRecords = true
    if (tag === "credit") {
      if (active !== undefined || row.length !== 4 || typeof id !== "string" || typeof low !== "string" ||
        !low || collapse(literalSpaces, low) !== low || !refs(high) || high.some((span) => !spans.has(span))) {
        return undefined
      }
      const order = creditRoles.indexOf(id)
      if (order < 0 || order < creditOrder || (order === creditOrder && high[0]! < firstCreditSpan) ||
        singletonRoles.has(id)) return undefined
      if (id !== "author") singletonRoles.add(id)
      creditOrder = order
      firstCreditSpan = high[0]!
      credits.add(creditKey(id, low, high))
      continue
    }
    if (tag !== "guide" && tag !== "guide-more") return undefined
    if (typeof id !== "string") return undefined
    if (tag === "guide") {
      active = id
      if (!topic.test(id) && !fact.test(id)) continue
      if (bindings.has(id) || row.length !== 4 || !record(high)) {
        ambiguous.add(id)
        continue
      }
      bindings.set(id, { kind: low, fields: { ...high }, continued: Object.keys(high).length === 0 })
      continue
    }
    if (!topic.test(id) && !fact.test(id)) continue
    const binding = bindings.get(id)
    if (row.length !== 5 || active !== id || !binding?.continued || typeof low !== "string" || !refs(sections)) {
      ambiguous.add(id)
      continue
    }
    if (low === "keywords" && positive(high)) {
      // Ordinals beyond the visible row's word count cannot identify one of its fields.
      const groups: unknown = binding.fields.keywords ?? []
      if (!Array.isArray(groups) || high > groups.length + 1) {
        ambiguous.add(id)
        continue
      }
      groups[high - 1] = [...(groups[high - 1] ?? []), ...sections]
      binding.fields.keywords = groups
    } else if (high === null && (factFields.includes(low) || low === "statement" || low === "description")) {
      binding.fields[low] = [...(binding.fields[low] as Array<number> | undefined ?? []), ...sections]
    } else ambiguous.add(id)
  }
  for (const id of ambiguous) bindings.delete(id)
  return number === fragments.length ? { spans, bindings, credits } : undefined
}

function plain(value: string): string | undefined {
  if (!value || value.trim() !== value || /[^\S ]| {2}/u.test(value)) return undefined
  let valid = true
  const output = value.replace(/&#([0-9]+);|./gu, (match: string, numeric?: string) => {
    if (numeric === undefined) {
      if (punct.has(match) || /[\u0000-\u001f\u007f-\u009f]/u.test(match)) valid = false
      return match
    }
    const code = Number(numeric)
    const decoded = code < 256 ? String.fromCharCode(code) : ""
    if (!punct.has(decoded) || String(code) !== numeric) valid = false
    return decoded
  })
  return valid ? output : undefined
}

function visibleFields(indent: string, body: string, id: string): {
  kind: string | null
  fields: ReadonlyArray<readonly [string, string | Array<string>]>
  text: string
} | undefined {
  const [first, ...parts] = body.split(" · ")
  if (topic.test(id)) {
    if (indent || !first || parts.length < 1 || parts.length > 2) return undefined
    const title = plain(first)
    const description = plain(parts[0]!)
    if (!title || !description) return undefined
    const keywords = parts[1]?.split(/(?<!&#[0-9]+); /u).map(plain)
    if (keywords && !keywords.every((word): word is string => word !== undefined)) return undefined
    return { kind: null, fields: [["title", title], ["description", description],
      ...(keywords ? [["keywords", keywords] as const] : [])],
      text: [title, description, ...(keywords ? [keywords.join("; ")] : [])].join(" · ") }
  }
  const match = /^\*\*([a-z]+)\*\* (.+)$/.exec(first ?? "")
  if (!match || !Object.hasOwn(factShape, match[1]!) || Boolean(indent) !== (match[1] !== "identity")) return undefined
  const kind = match[1]!
  const shape = factShape[kind]!
  const fields: Array<[string, string]> = []
  const labels: Array<string> = []
  if (kind === "identity") parts.unshift(match[2]!)
  else {
    const statement = plain(match[2]!)
    if (!statement) return undefined
    fields.push(["statement", statement])
    labels.push(statement)
  }
  let previous = -1
  const shown = new Set<string>()
  for (const part of parts) {
    const hint = /^([A-Z][a-z]*)=(.*)$/.exec(part)
    if (!hint) return undefined
    const field = hint[1]!.toLowerCase()
    const order = factFields.indexOf(field)
    const value = plain(hint[2]!)
    if (order <= previous || !value || (!shape.required.includes(field) && !shape.optional.includes(field))) {
      return undefined
    }
    previous = order
    shown.add(field)
    fields.push([field, value])
    labels.push(`${hint[1]}=${value}`)
  }
  if (!shown.size || shape.required.some((field) => !shown.has(field))) return undefined
  if (kind === "identity" && (shown.size - Number(shown.has("role")) !== 1 ||
    (shown.has("role") && !shown.has("party")))) return undefined
  return { kind, fields, text: `${kind} ${labels.join(" · ")}` }
}

// SPEC-020's literal rule is also used by the standalone compact note reader. Whitespace may vary,
// but the match cannot split a word, joined token, signed quantity or digit group.
const literalSpaces = /[\p{White_Space}\u001c-\u001f]+/gu
const word = /[\p{L}\p{N}_]/u
const digit = /\p{Nd}/u
const joiners = new Set(".:/\\@#%&=?~+-")
const signs = new Set("+-−±∓")
const separators = new Set(",.'’\u00a0\u202f\u2009\u2007")
const collapse = (spaces: RegExp, text: string) => text.replace(spaces, " ").replace(/^ | $/g, "")

function holds(value: string, text: string): boolean {
  if (!value || collapse(literalSpaces, value) !== value || /\p{Cc}/u.test(value)) return false
  const atoms = value.split(" ").map((atom) => atom.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"))
  const match = new RegExp(`(?=(${atoms.join(literalSpaces.source)}))`, "gu")
  const chars = Array.from(value)
  for (const hit of text.matchAll(match)) {
    const start = hit.index
    const end = start + hit[1]!.length
    const before = Array.from(text.slice(Math.max(0, start - 4), start))
    const [after = "", next = ""] = Array.from(text.slice(end, end + 4))
    const previous = before.at(-1) ?? ""
    const earlier = before.at(-2) ?? ""
    if (word.test(previous) || word.test(after) || (joiners.has(previous) && word.test(earlier)) ||
      (joiners.has(after) && word.test(next))) continue
    if (digit.test(chars[0]!) && (signs.has(previous) || (separators.has(previous) && digit.test(earlier)))) continue
    if (digit.test(chars.at(-1)!) && separators.has(after) && digit.test(next)) continue
    return true
  }
  return false
}

function fieldSpans(
  visible: NonNullable<ReturnType<typeof visibleFields>>,
  binding: Binding,
  index: NavigationIndex,
  fragments: ReadonlyArray<Fragment>
): Array<number> | undefined {
  const keys = Object.keys(binding.fields)
  if (binding.kind !== visible.kind || keys.length !== visible.fields.length) return undefined
  const ids = new Set<number>()
  for (const [ordinal, [field, display]] of visible.fields.entries()) {
    if (keys[ordinal] !== field) return undefined
    const value = binding.fields[field]
    const groups: ReadonlyArray<unknown> = field === "keywords" && Array.isArray(value) ? value : [value]
    if (groups.length !== (Array.isArray(display) ? display.length : 1)) return undefined
    for (const group of groups) {
      if (!refs(group) || group.some((id) => !index.spans.has(id))) return undefined
      if (visible.kind !== null && field !== "statement" && typeof display === "string") {
        const matchedCredit = visible.kind === "identity" && visible.fields.length === 1 &&
          index.credits.has(creditKey(field, display, group))
        if (!matchedCredit) {
          const evidence = group.map((id) => {
            const span = index.spans.get(id)!
            return decoder.decode(fragments[span.fragment - 1]!.bytes.subarray(span.start, span.end))
          }).join(" ")
          if (!holds(display, evidence)) return undefined
        }
      }
      for (const id of group) ids.add(id)
    }
  }
  return [...ids].sort((a, b) => a - b)
}

function sourceCitations(
  markdown: string,
  limit: number,
  fragments: ReadonlyArray<Fragment>,
  spans: ReadonlyMap<number, Span>
): Map<number, NoteCitation> {
  const citations = new Map<number, NoteCitation>()
  let number = 0
  let bytes: Uint8Array<ArrayBufferLike> = new Uint8Array()
  let spanAt = 0
  let character = 0
  let start = 0
  let displayedBytes = 0
  // The display cap counts UTF-16 code units. A partial surrogate does not display a whole character.
  const cut = markdown.charCodeAt(limit) >= 0xdc00 && markdown.charCodeAt(limit) <= 0xdfff ? limit - 1 : limit
  for (const [id, span] of spans) {
    if (number !== span.fragment) {
      number = span.fragment
      const fragment = fragments[number - 1]!
      bytes = fragment.bytes
      character = start = fragment.at
      if (start >= cut) break
      displayedBytes = cut >= fragment.textEnd ? bytes.length : encoder.encode(markdown.slice(start, cut)).length
      spanAt = 0
    }
    const gap = decoder.decode(bytes.subarray(spanAt, span.start))
    character += gap.length
    const lastFeed = gap.lastIndexOf("\n")
    if (lastFeed >= 0) start = character - gap.length + lastFeed + 1
    spanAt = span.start

    if (span.end > displayedBytes) continue
    const end = markdown.indexOf("\n", character)
    if (end <= start || end > limit) continue
    let excerptEnd = Math.min(span.end, span.start + 512)
    while (!byteBoundary(bytes, excerptEnd)) excerptEnd--
    const evidence = decoder.decode(bytes.subarray(span.start, excerptEnd))
    const excerpt = Array.from(evidence.trim().replace(/\s+/gu, " "))
    const label = excerpt.length > 80 ? excerpt.slice(0, 79).join("") + "…" : excerpt.join("")
    if (label) citations.set(id, { line: { start, end }, position: character, label: `Source ${id} · ${label}` })
  }
  return citations
}

/** Resolve only canonical Contents rows and whole destinations in the displayed prefix. */
export async function pptxContents(markdown: string, limit: number): Promise<ReadonlyArray<NoteContentsRow>> {
  const compact = compactPptx.test(markdown)
  if (!compact && !blockPptx.test(markdown)) return []
  try {
    const headerEnd = markdown.indexOf("\n---\n\n")
    if (headerEnd < 0 || headerEnd >= limit) return []
    const header = markdown.slice(0, headerEnd)
    if (!compact && !(/^section_map_version: 4$/m.test(header) && /^evidence_version: 2$/m.test(header))) return []
    const declarations = [...header.matchAll(compact ? compactDigest : blockDigest)]
    if (declarations.length !== 1) return []
    const guideStart = headerEnd + "\n---\n\n".length
    const open = /^<!--(mdfy-v3-(?:0|[1-9][0-9]*)-)guide-->\n\n/.exec(markdown.slice(guideStart, guideStart + 100))
    if (!open) return []
    const prefix = open[1]!
    const close = `<!--${prefix}guide-end-->\n`
    const guideEnd = markdown.indexOf(close, guideStart + open[0].length)
    const indexOpen = `<!--${prefix}index\n`
    const indexStart = markdown.indexOf(indexOpen, guideEnd + close.length)
    const indexEnd = `\n${prefix}index-end-->\n`
    if (guideEnd < 0 || indexStart < 0 || !markdown.endsWith(indexEnd)) return []
    const fragments = fragmentsOf(markdown, prefix, guideEnd + close.length, indexStart)
    if (!fragments || !await matchesBodyDigest(fragments, declarations[0]![1]!)) return []
    const runs = eligibleRuns(header, fragments.at(-1)!.end, compact)
    if (!runs) return []
    const index = navigationIndex(markdown.slice(indexStart + indexOpen.length, -indexEnd.length), fragments, runs)
    if (!index) return []
    const guide = markdown.slice(guideStart + open[0].length, guideEnd)
    if (!guide.startsWith("## Brief\n\n")) return []
    const contentsAt = guide.indexOf("\n\n## Contents\n\n")
    if (contentsAt < 0) return []
    const firstRow = contentsAt + "\n\n## Contents\n\n".length
    const lastRow = guide.indexOf("\n\n", firstRow)
    if (lastRow < 0 || !["", "## Outcomes\n\n"].some((ending) =>
      ending ? guide.startsWith(ending, lastRow + 2) : lastRow + 2 === guide.length)) return []
    const rowPattern = new RegExp(`^(  )?- (.+?)((?: \\[§[1-9][0-9]*\\]\\(#${prefix}f[1-9][0-9]*\\))+)` +
      ` <!--${prefix}([tk][1-9][0-9]*)-->$`, "u")
    const linkPattern = new RegExp(`\\[§([1-9][0-9]*)\\]\\(#${prefix}f\\1\\)`, "gu")
    const rowMarker = new RegExp(` <!--${prefix}([tk][1-9][0-9]*)-->$`, "u")
    const citations = sourceCitations(markdown, limit, fragments, index.spans)
    const candidates = new Map<string, NoteContentsRow>()
    const seen = new Set<string>()
    const counts = { t: 0, k: 0 }
    let topicSeen = false
    let at = guideStart + open[0].length + firstRow
    for (const line of guide.slice(firstRow, lastRow).split("\n")) {
      const start = at
      const end = start + line.length
      at = end + 1
      const rowId = rowMarker.exec(line)?.[1]
      if (!rowId) continue
      if (seen.has(rowId)) {
        candidates.delete(rowId)
        continue
      }
      seen.add(rowId)
      const letter = rowId[0] as "t" | "k"
      if (rowId !== `${letter}${++counts[letter]}`) continue
      const match = rowPattern.exec(line)
      if (!match || end >= limit) continue
      const [, indent = "", display, links] = match
      const visible = visibleFields(indent, display!, rowId)
      const binding = index.bindings.get(rowId)
      if (!visible || !binding) continue
      if (visible.kind === null) topicSeen = true
      else if (topicSeen === (visible.kind === "identity")) continue
      const ids = fieldSpans(visible, binding, index, fragments)
      if (!ids) continue
      const byFragment = new Map<number, Array<number>>()
      for (const id of ids) {
        const number = index.spans.get(id)!.fragment
        const inFragment = byFragment.get(number) ?? []
        inFragment.push(id)
        byFragment.set(number, inFragment)
      }
      const linkMatches = [...links!.matchAll(linkPattern)]
      if (linkMatches.map((item) => " " + item[0]).join("") !== links ||
        linkMatches.map((item) => Number(item[1])).join() !== [...byFragment.keys()].join()) continue
      const references = linkMatches.map((item) => {
        const selected = byFragment.get(Number(item[1]))!
        return { literal: selected.every((id) => citations.has(id)) ? "" : item[0],
          citations: selected.flatMap((id) => citations.get(id) ?? []) }
      })
      if (references.some((ref) => ref.citations.length)) {
        candidates.set(rowId, { start, end, text: `${indent}- ${visible.text}`, references })
      }
    }
    return [...candidates.values()]
  } catch {
    return []
  }
}
