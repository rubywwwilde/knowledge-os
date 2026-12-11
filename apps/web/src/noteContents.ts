// The navigation subset of the compact v4 and v6 note wire. Version 4: generated Contents rows and
// direct Terra Brief rows get controls. Version 6 (SPEC-073): the guide holds only Contents, one row per topic. The source is displayed as literal text.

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
  // A row of a Harness note (SPEC-097 part 10): it replaces no text. `start` and `end` are the fragment's opening in the
  // Markdown; the panel lists the row above the note and a click scrolls the text there.
  readonly navigation?: { readonly kind: "section" | "topic"; readonly level: number }
}

interface Span {
  readonly fragment: number
  readonly start: number
  readonly end: number
}

const encoder = new TextEncoder()
const decoder = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true })
const compactPptx = /^---\n\{\n  kind: pptx, media_type: application\/vnd\.openxmlformats-officedocument\.presentationml\.presentation, converter: pptx-ooxml\/1,\n/
const compactXlsx = /^---\n\{\n  kind: xlsx, media_type: application\/vnd\.(?:openxmlformats-officedocument\.spreadsheetml\.(?:sheet|template)|ms-excel\.(?:sheet|template)\.macroEnabled\.12), converter: xlsx-ooxml\/2,\n/
const compactCsv = /^---\n\{\n  kind: csv, media_type: text\/csv, converter: csv-rfc4180\/1,\n/
const compactText = /^---\n\{\n  kind: text, media_type: text\/plain, converter: utf8,\n/
const compactDigest = /^  section_map_version: (4|6), evidence_version: 2, unmarked_body_sha256: ([a-f0-9]{64})$/gm
const blockDigest = /^unmarked_body_sha256: ([a-f0-9]{64})$/gm
const blockPptx = /^---\nkind: pptx\n/
const punct = new Set(`!"#$%&'()*+,-./:;<=>?@[\\]^_\`{|}~·`)
const topic = /^t[1-9][0-9]*$/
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

async function verifiedBody(fragments: ReadonlyArray<Fragment>, expected: string): Promise<Uint8Array | undefined> {
  const subtle = globalThis.crypto?.subtle
  if (!subtle) return undefined
  const body = new Uint8Array(fragments.at(-1)!.end)
  for (const fragment of fragments) body.set(fragment.bytes, fragment.start)
  const hash = new Uint8Array(await subtle.digest("SHA-256", body))
  return Array.from(hash, (byte) => byte.toString(16).padStart(2, "0")).join("") === expected ? body : undefined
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
  runs: ReadonlyArray<[number, number]>,
  rowId: RegExp,
  allowIncomplete: boolean,
  strict = false
): NavigationIndex | undefined {
  const spans = new Map<number, Span>()
  const bindings = new Map<string, Binding>()
  const credits = new Set<string>()
  const singletonRoles = new Set<string>()
  const ambiguous = new Set<string>()
  const misnumberedSpans = new Set<number>()
  const duplicateSpans = new Set<number>()
  const unavailableSpans = new Set<number>()
  let fragment: Fragment | undefined
  let number = 0
  let spanNumber = 0
  let run = 0
  let lastStart = -1
  let lastEnd = -1
  let guideRecords = false
  let creditOrder = -1
  let firstCreditSpan = -1
  let active: string | undefined
  const ordinals: Record<string, number> = {}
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
        if (!positive(spanId) || !position(start) || !positive(end) || start >= end ||
          end > fragment.bytes.length || start < lastStart || (start === lastStart && end <= lastEnd) ||
          !byteBoundary(fragment.bytes, start) || !byteBoundary(fragment.bytes, end)) return undefined
        if (spanId !== ++spanNumber) {
          if (!allowIncomplete) return undefined
          misnumberedSpans.add(spanId)
          unavailableSpans.add(spanNumber)
        }
        while (runs[run] && runs[run]![1] <= fragment.start + start) run++
        const eligible = runs[run]
        if (!eligible || fragment.start + start < eligible[0] || fragment.start + end > eligible[1]) return undefined
        if (spans.has(spanId)) {
          duplicateSpans.add(spanId)
          unavailableSpans.add(spanId)
        }
        spans.set(spanId, { fragment: number, start, end })
        lastStart = start
        lastEnd = end
      }
      continue
    }
    if (!guideRecords) {
      // A collision leaves its ID and the displaced ordinal unresolved. Byte geometry is still
      // checked in physical order, including for the conflicting tuples.
      for (const id of misnumberedSpans) if (id > spanNumber || !duplicateSpans.has(id)) return undefined
      for (const id of unavailableSpans) spans.delete(id)
      guideRecords = true
    }
    if (tag === "credit") {
      if (active !== undefined || row.length !== 4 || typeof id !== "string" || typeof low !== "string" ||
        !low || collapse(literalSpaces, low) !== low || !refs(high) ||
        high.some((span) => !spans.has(span) && !unavailableSpans.has(span))) {
        return undefined
      }
      const order = creditRoles.indexOf(id)
      if (order < 0 || order < creditOrder || (order === creditOrder && high[0]! < firstCreditSpan) ||
        singletonRoles.has(id)) return undefined
      if (id !== "author") singletonRoles.add(id)
      creditOrder = order
      firstCreditSpan = high[0]!
      if (high.every((span) => spans.has(span))) credits.add(creditKey(id, low, high))
      continue
    }
    if (tag !== "guide" && tag !== "guide-more") return undefined
    if (typeof id !== "string") return undefined
    if (strict && tag === "guide") {
      // Version 6: the guide records of each row kind follow the header order (b1, b2, ... and t1, t2, ...).
      const ordered = /^([a-z])([1-9][0-9]*)$/.exec(id)
      if (ordered && Number(ordered[2]) !== (ordinals[ordered[1]!] = (ordinals[ordered[1]!] ?? 0) + 1)) return undefined
    }
    if (tag === "guide") {
      active = id
      if (!rowId.test(id)) continue
      if (bindings.has(id) || row.length !== 4 || !record(high)) {
        ambiguous.add(id)
        continue
      }
      bindings.set(id, { kind: low, fields: { ...high }, continued: Object.keys(high).length === 0 })
      continue
    }
    if (!rowId.test(id)) continue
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
  if (strict && ambiguous.size) return undefined
  for (const id of ambiguous) bindings.delete(id)
  return number === fragments.length ? { spans, bindings, credits } : undefined
}

function plain(value: string, directText = false): string | undefined {
  const canonical = directText ? collapse(literalSpaces, value) === value :
    value.trim() === value && !/[^\S ]| {2}/u.test(value)
  if (!value || !canonical) return undefined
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

function visibleFields(indent: string, body: string, id: string, directText: boolean): {
  kind: string | null
  fields: ReadonlyArray<readonly [string, string | Array<string>]>
  text: string
} | undefined {
  if (id.startsWith("b")) {
    const statement = plain(body, directText)
    return !indent && statement ? { kind: null, fields: [["statement", statement]], text: statement } : undefined
  }
  const [first, ...parts] = body.split(" · ")
  if (topic.test(id)) {
    if (indent || !first || parts.length < 1 || parts.length > 2) return undefined
    const title = plain(first, directText)
    const description = plain(parts[0]!, directText)
    if (!title || !description) return undefined
    const keywords = parts[1]?.split(/(?<!&#[0-9]+); /u).map((keyword) => plain(keyword, directText))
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
  fragments: ReadonlyArray<Fragment>,
  allowIncomplete: boolean
): { ids: Array<number>; usable: ReadonlySet<number>; missing: number } | undefined {
  const keys = Object.keys(binding.fields)
  if (binding.kind !== visible.kind || keys.length !== visible.fields.length) return undefined
  const ids = new Set<number>()
  const usable = new Set<number>()
  const missing = new Set<number>()
  for (const [ordinal, [field, display]] of visible.fields.entries()) {
    if (keys[ordinal] !== field) return undefined
    const value = binding.fields[field]
    const groups: ReadonlyArray<unknown> = field === "keywords" && Array.isArray(value) ? value : [value]
    if (groups.length !== (Array.isArray(display) ? display.length : 1)) return undefined
    for (const group of groups) {
      if (!refs(group)) return undefined
      const resolved: Array<number> = []
      for (const id of group) {
        if (index.spans.has(id)) {
          ids.add(id)
          resolved.push(id)
        } else {
          if (!allowIncomplete) return undefined
          missing.add(id)
        }
      }
      const incomplete = resolved.length !== group.length
      if (visible.kind !== null && field !== "statement" && typeof display === "string") {
        const matchedCredit = visible.kind === "identity" && visible.fields.length === 1 &&
          index.credits.has(creditKey(field, display, group))
        if (!matchedCredit) {
          const evidence = resolved.map((id) => {
            const span = index.spans.get(id)!
            return decoder.decode(fragments[span.fragment - 1]!.bytes.subarray(span.start, span.end))
          }).join(" ")
          if (!holds(display, evidence)) {
            if (incomplete) continue
            return undefined
          }
        }
      }
      for (const id of resolved) usable.add(id)
    }
  }
  return { ids: [...ids].sort((a, b) => a - b), usable, missing: missing.size }
}

/** Version 6: the spans of a topic row, from every field its index record binds (title, description, keywords). */
function topicSpans(
  binding: Binding,
  index: NavigationIndex,
  allowIncomplete: boolean
): { ids: Array<number>; usable: ReadonlySet<number>; missing: number } | undefined {
  const ids = new Set<number>()
  const missing = new Set<number>()
  for (const value of Object.values(binding.fields)) {
    const groups: ReadonlyArray<unknown> = Array.isArray(value) && Array.isArray(value[0]) ? value : [value]
    for (const group of groups) {
      if (!refs(group)) return undefined
      for (const id of group) {
        if (index.spans.has(id)) ids.add(id)
        else if (allowIncomplete) missing.add(id)
        else return undefined
      }
    }
  }
  if (!ids.size) return undefined
  const sorted = [...ids].sort((a, b) => a - b)
  return { ids: sorted, usable: new Set(sorted), missing: missing.size }
}

type SpreadsheetKind = "xlsx" | "csv"

interface AddressedRow {
  readonly start: number
  readonly end: number
  readonly length: number
  readonly label: string
}

const sheetHeading = /^## Sheet ([1-9][0-9]{0,3})(?: \((chart sheet(?:, (?:very )?hidden)?|(?:very )?hidden)\))? · ([^\n]*)$/u
const sheetAnchor = /^ <a id="(mdfy-xlsx-(?:0|[1-9][0-9]{0,5})-)s([1-9][0-9]{0,3})"><\/a>$/u
const sheetOpening = encoder.encode("## Sheet ")
const cellPipe = /\\[!-\/:-@\[-\x60{-~]|\|/gu
const inlineEscape = /\\([!-\/:-@\[-\x60{-~])/gu

function tableRows(text: string, offset: number, address: string): Array<AddressedRow> {
  const [header = "", delimiter, ...lines] = text.split("\n")
  if (!/^\| # \|(?: [A-Z]{1,3} \|){1,64}$/u.test(header) || !lines.length) return []
  const columns = header.slice(6, -2).split(" | ")
  if (delimiter !== "|" + " --- |".repeat(columns.length + 1)) return []
  let previous = ""
  for (const column of columns) {
    if (column.length < previous.length || (column.length === previous.length && column <= previous) ||
      (column.length === 3 && column > "XFD")) return []
    previous = column
  }

  const rows: Array<AddressedRow> = []
  let start = offset + header.length + delimiter.length + 2
  let last = 0
  for (const line of lines) {
    const row = Number(/^\| ([1-9][0-9]*) \| /u.exec(line)?.[1])
    if (!positive(row) || row <= last || !line.endsWith(" |")) return []
    let pipes = 0
    for (const pipe of line.matchAll(cellPipe)) {
      if (pipe[0] !== "|") continue
      const at = pipe.index
      if ((at > 0 && line[at - 1] !== " ") || (at + 1 < line.length && line[at + 1] !== " ")) return []
      pipes++
    }
    if (pipes !== columns.length + 2) return []
    const end = start + encoder.encode(line).length
    rows.push({ start, end, length: line.length, label: address + " " + row })
    start = end + 1
    last = row
  }
  return rows
}

const startsBlock = (body: Uint8Array, start: number) => start === 0 ||
  (body[start - 2] === 10 && body[start - 1] === 10)

function workbookHeadings(body: Uint8Array, runs: ReadonlyArray<[number, number]>) {
  const headings: Array<{ start: number; address: string | undefined }> = []
  const eligible = new Map(runs)
  let prefix: string | undefined
  let lastSheet = 0
  // The workbook begins with sheet 1. Its anchor prefix is absent from every source and
  // picture reading. Follow those anchors even where a sheet contributes no eligible text.
  for (let start = body.indexOf(35); start >= 0; start = body.indexOf(35, start + 1)) {
    if (!startsBlock(body, start) || !sheetOpening.every((byte, i) => body[start + i] === byte)) continue
    const end = body.indexOf(10, start)
    if (end < 0) break
    const line = decoder.decode(body.subarray(start, end))
    const at = line.lastIndexOf(' <a id="mdfy-xlsx-')
    if (at < 0) continue
    const anchor = sheetAnchor.exec(line.slice(at))
    if (!anchor || (prefix ? prefix !== anchor[1] : start !== 0 || anchor[2] !== "1")) continue
    prefix = anchor[1]
    const sheet = Number(anchor[2])
    const heading = sheetHeading.exec(line.slice(0, at))
    const headingEnd = end - (line.length - at) // The suffix is the ASCII anchor.
    let address: string | undefined
    if (heading && sheet === lastSheet + 1 && heading[1] === anchor[2] && eligible.get(start) === headingEnd &&
      !heading[2]?.startsWith("chart sheet")) {
      const name = heading[3]!.replace(inlineEscape, "$1")
      address = `Sheet ${sheet}${name ? " · " + name : ""} · Row`
    }
    headings.push({ start, address })
    lastSheet = sheet
  }
  return headings
}

function addressedRows(
  kind: SpreadsheetKind,
  body: Uint8Array,
  runs: ReadonlyArray<[number, number]>
): Array<AddressedRow> {
  // The sheet renderer emits a complete addressed table as one eligible run, between generated
  // blank separators. Escaped source pipes cannot supply its header, delimiter or cell boundaries.
  const rows: Array<AddressedRow> = []
  const headings = kind === "xlsx" ? workbookHeadings(body, runs) : []
  let next = 0
  let address = kind === "csv" ? "Record" : undefined
  for (const [start, end] of runs) {
    while (headings[next] && headings[next]!.start <= start) address = headings[next++]!.address
    if (!address || !startsBlock(body, start) || body[end] !== 10) continue
    const text = decoder.decode(body.subarray(start, end))
    if (text.startsWith("| # | ")) rows.push(...tableRows(text, start, address))
  }
  return rows
}

function outlineLineNumbers(
  body: Uint8Array,
  fragments: ReadonlyArray<Fragment>,
  spans: ReadonlyMap<number, Span>
): ReadonlyMap<number, number> {
  const numbers = new Map<number, number>()
  let line = 1
  let lineStart = 0
  let lineEnd = body.indexOf(10)
  let firstText: number | undefined
  // The index orders spans by source byte position. Count each original LF once,
  // without including the compact guide or fragment wrappers.
  for (const [id, span] of spans) {
    const offset = fragments[span.fragment - 1]!.start
    const start = offset + span.start
    while (lineEnd !== -1 && lineEnd < start) {
      line++
      lineStart = lineEnd + 1
      lineEnd = body.indexOf(10, lineStart)
      firstText = undefined
    }
    const end = lineEnd === -1 ? body.length : lineEnd
    if (offset + span.end !== end) continue
    if (firstText === undefined) {
      const text = decoder.decode(body.subarray(lineStart, end))
      const leading = /^[\p{White_Space}\u001c-\u001f]+/u.exec(text)?.[0] ?? ""
      firstText = lineStart + encoder.encode(leading).length
    }
    if (start === firstText) numbers.set(id, line)
  }
  return numbers
}

function sourceCitations(
  markdown: string,
  limit: number,
  fragments: ReadonlyArray<Fragment>,
  spans: ReadonlyMap<number, Span>,
  directText: boolean,
  rows?: ReadonlyArray<AddressedRow>
): Map<number, NoteCitation> {
  const citations = new Map<number, NoteCitation>()
  let number = 0
  let bytes: Uint8Array<ArrayBufferLike> = new Uint8Array()
  let spanAt = 0
  let character = 0
  let start = 0
  let displayedBytes = 0
  let rowIndex = 0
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
    const lineEnd = markdown.indexOf("\n", character)
    if (lineEnd > limit || (!directText && lineEnd <= start)) continue
    // A verbatim native excerpt can begin at the line feed, including on a blank line.
    const end = directText ? Math.min(lineEnd + 1, fragments[number - 1]!.textEnd, cut) : lineEnd
    if (directText && character >= end) continue
    let address = `Source ${id}`
    if (rows) {
      const fragment = fragments[number - 1]!
      const absolute = fragment.start + span.start
      while (rows[rowIndex] && rows[rowIndex]!.end <= absolute) rowIndex++
      const row = rows[rowIndex]
      // Check the whole destination in unmarked bytes before using its displayed character range.
      // A fragment cut through the row can leave an apparently complete line next to a wrapper.
      if (!row || absolute < row.start || fragment.start + span.end > row.end ||
        row.start < fragment.start || row.end > fragment.end || end - start !== row.length) continue
      address = row.label
    }
    let excerptEnd = Math.min(span.end, span.start + 512)
    while (!byteBoundary(bytes, excerptEnd)) excerptEnd--
    const evidence = decoder.decode(bytes.subarray(span.start, excerptEnd))
    const preview = directText && !evidence.trim() && excerptEnd < span.end
      ? decoder.decode(bytes.subarray(excerptEnd, span.end))
      : evidence
    const excerpt = Array.from(preview.trim().replace(/\s+/gu, " "))
    const label = excerpt.length > 80 ? excerpt.slice(0, 79).join("") + "…" : excerpt.join("")
    if (label) citations.set(id, { line: { start, end }, position: character, label: `${address} · ${label}` })
  }
  return citations
}

// --- The Harness notes (SPEC-097 part 10) --------------------------------------------------------------------------------
// A Harness note is a YAML header and the source in fragments, in format 1 after a generated Contents and in format 2 with a
// block mark on each fragment. The web has no YAML reader, so it reads only what the writer wrote: the scalar keys it needs, the
// `sections` rows (flow form in format 1, block form in format 2) and the `topics` rows. Any other shape shows no rows.

type Scalar = string | number
type Entry = { readonly id: string; readonly values: Map<string, Scalar | ReadonlyArray<Scalar>> }

const harnessVersion = /^enrich_format_version: ([12])$/m
const harnessDigest = /^source_sha256: sha256:([a-f0-9]{64})$/m
const harnessSize = /^source_bytes: ([0-9]{1,15})$/m

function yamlScalar(text: string): Scalar | undefined {
  if (/^-?[0-9]{1,15}$/.test(text)) return Number(text)
  if (text.startsWith('"')) {
    try {
      const value: unknown = JSON.parse(text)
      return typeof value === "string" ? value : undefined
    } catch {
      return undefined
    }
  }
  if (text.startsWith("'")) return text.endsWith("'") && text.length > 1 ? text.slice(1, -1).replaceAll("''", "'") : undefined
  return /^[^\s'"\[\]{}#&*!|>%@`,-]/u.test(text) || /^-[^\s]/u.test(text) ? text : undefined
}

// The rows of the block list under `key:` (`- id: x` then `  name: value`, a value that is a JSON list, or a nested `  - item` list).
function blockRows(lines: ReadonlyArray<string>, key: string): Array<Entry> | undefined {
  const at = lines.indexOf(`${key}:`)
  if (at < 0) return []
  const rows: Array<Entry> = []
  let row: Entry | undefined
  let open: string | undefined
  for (const line of lines.slice(at + 1)) {
    if (line === "" || !(line.startsWith("- ") || line.startsWith("  "))) break
    if (line.startsWith("  - ") && open !== undefined) {
      const item = yamlScalar(line.slice(4))
      const held = row?.values.get(open)
      if (item === undefined || !Array.isArray(held)) return undefined
      held.push(item)
      continue
    }
    const first = line.startsWith("- ")
    const match = /^([a-z_]+):(?: (.*))?$/u.exec(line.slice(2))
    if (!match) return undefined
    const [, name = "", value] = match
    if (first) {
      const id = name === "id" ? yamlScalar(value ?? "") : undefined
      if (typeof id !== "string") return undefined
      row = { id, values: new Map() }
      rows.push(row)
      open = undefined
      continue
    }
    if (!row) return undefined
    if (value === undefined || value === "") {
      row.values.set(name, [])
      open = name
    } else if (value.startsWith("[")) {
      try {
        const list: unknown = JSON.parse(value)
        // A list of lists (`at`) is not read.
        row.values.set(name, Array.isArray(list) && list.every((item) => typeof item === "string" || typeof item === "number")
          ? list
          : [])
      } catch {
        return undefined
      }
      open = undefined
    } else {
      const scalar = yamlScalar(value)
      if (scalar === undefined) return undefined
      row.values.set(name, scalar)
      open = undefined
    }
  }
  return rows
}

// Format 1 writes `sections` as one JSON line.
function flowSections(lines: ReadonlyArray<string>): Array<Entry> | undefined {
  const line = lines.find((item) => item.startsWith("sections: ["))
  if (line === undefined) return undefined
  try {
    const list: unknown = JSON.parse(line.slice("sections: ".length))
    if (!Array.isArray(list)) return undefined
    const rows: Array<Entry> = []
    for (const item of list) {
      if (!record(item) || typeof item["id"] !== "string") return undefined
      const values = new Map<string, Scalar>()
      for (const name of ["level", "title", "anchor"]) {
        const value = item[name]
        if (typeof value !== "string" && typeof value !== "number") return undefined
        values.set(name, value)
      }
      rows.push({ id: item["id"], values })
    }
    return rows
  } catch {
    return undefined
  }
}

const maxDepth = 6

async function harnessRows(markdown: string, limit: number): Promise<ReadonlyArray<NoteContentsRow> | undefined> {
  const headerEnd = markdown.indexOf("\n---\n\n")
  if (!markdown.startsWith("---\n") || headerEnd < 0) return undefined
  const header = markdown.slice(0, headerEnd)
  const version = harnessVersion.exec(header)?.[1]
  if (version === undefined) return undefined
  // From here the note is a Harness note: any failed check shows no rows.
  const digest = harnessDigest.exec(header)?.[1]
  const size = Number(harnessSize.exec(header)?.[1])
  if (digest === undefined || !Number.isSafeInteger(size) || headerEnd >= limit) return []
  const bodyAt = headerEnd + "\n---\n\n".length
  const second = version === "2"
  const lead = second
    ? /^<!--(mdfy-v3-(?:0|[1-9][0-9]*)-)open-f1-->/.exec(markdown.slice(bodyAt, bodyAt + 80))
    : /^<!--(mdfy-v3-(?:0|[1-9][0-9]*)-)guide-->\n/.exec(markdown.slice(bodyAt, bodyAt + 80))
  if (!lead) return []
  const prefix = lead[1]!
  let cursor = bodyAt
  if (!second) {
    const close = `<!--${prefix}guide-end-->\n`
    const end = markdown.indexOf(close, bodyAt)
    if (end < 0) return []
    cursor = end + close.length
  }
  const fragments: Array<Fragment> = []
  const openings: Array<number> = []
  let offset = 0
  while (cursor < markdown.length) {
    const number = fragments.length + 1
    const anchor = `${prefix}f${number}`
    const open = `<!--${prefix}open-f${number}--><a id="${anchor}"></a>\n${second ? `^${anchor}\n\n` : ""}`
    const close = `<!--${prefix}close-f${number}-->\n`
    if (!markdown.startsWith(open, cursor)) return []
    const at = cursor + open.length
    const end = markdown.indexOf(close, at)
    if (end < 0) return []
    let text = markdown.slice(at, end)
    const last = end + close.length === markdown.length
    let bytes = encoder.encode(text)
    if (last && offset + bytes.length === size + 1) {
      if (!text.endsWith("\n") || text.endsWith("\n\n")) return []
      text = text.slice(0, -1)
      bytes = encoder.encode(text)
    }
    if (!text || text.includes(prefix) || !text.isWellFormed()) return []
    fragments.push({ at, textEnd: at + text.length, bytes, start: offset, end: offset + bytes.length })
    openings.push(cursor)
    offset += bytes.length
    cursor = end + close.length
  }
  if (!fragments.length || offset !== size || !await verifiedBody(fragments, digest)) return []
  const lines = header.split("\n")
  const sections = second ? blockRows(lines, "sections") : flowSections(lines)
  const topics = blockRows(lines, "topics")
  if (!sections || !topics) return []
  const place = (anchor: unknown): number | undefined => {
    if (typeof anchor !== "string" || !anchor.startsWith(`${prefix}f`)) return undefined
    const number = Number(anchor.slice(prefix.length + 1))
    return Number.isSafeInteger(number) && number >= 1 && number <= fragments.length && anchor === `${prefix}f${number}`
      ? openings[number - 1]
      : undefined
  }
  const rows: Array<NoteContentsRow> = []
  for (const row of sections) {
    const level = row.values.get("level")
    const title = row.values.get("title")
    const where = place(row.values.get("anchor"))
    if (typeof level !== "number" || level < 1 || level > maxDepth || typeof title !== "string" || where === undefined) return []
    if (where < limit) {
      rows.push({
        start: where, end: where, text: `${"  ".repeat(level - 1)}- ${title}`, references: [],
        navigation: { kind: "section", level }
      })
    }
  }
  for (const row of topics) {
    const title = row.values.get("title")
    const anchors = row.values.get("anchors")
    const where = Array.isArray(anchors) ? place(anchors[0]) : undefined
    if (typeof title !== "string" || where === undefined) return []
    if (where < limit) {
      rows.push({ start: where, end: where, text: `- ${title}`, references: [], navigation: { kind: "topic", level: 1 } })
    }
  }
  return rows
}

/** Resolve canonical guide rows and whole destinations in the displayed prefix. */
export async function noteContents(markdown: string, limit: number): Promise<ReadonlyArray<NoteContentsRow>> {
  const kind = compactXlsx.test(markdown) ? "xlsx" : compactCsv.test(markdown) ? "csv" : undefined
  const directText = compactText.test(markdown)
  const compact = directText || Boolean(kind) || compactPptx.test(markdown)
  if (!compact) {
    try {
      const found = await harnessRows(markdown, limit)
      if (found !== undefined) return found
    } catch {
      return []
    }
  }
  if (!compact && !blockPptx.test(markdown)) return []
  try {
    const headerEnd = markdown.indexOf("\n---\n\n")
    if (headerEnd < 0 || headerEnd >= limit) return []
    const header = markdown.slice(0, headerEnd)
    if (directText) {
      const methods = [...header.matchAll(/^  summary_method: (.*),$/gm)]
      if (methods.length !== 1 || methods[0]![1] !== "direct_terra_v1" && methods[0]![1] !== "direct_v1") return []
    }
    if (!compact && !(/^section_map_version: 4$/m.test(header) && /^evidence_version: 2$/m.test(header))) return []
    const declarations = [...header.matchAll(compact ? compactDigest : blockDigest)]
    if (declarations.length !== 1) return []
    const digestOf = declarations[0]![compact ? 2 : 1]!
    // Version 6 holds only Contents in the guide; the facts, outcomes and Brief live in the header.
    const v6 = compact && declarations[0]![1] === "6"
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
    if (!fragments) return []
    const body = await verifiedBody(fragments, digestOf)
    if (!body) return []
    const runs = eligibleRuns(header, body.length, compact)
    if (!runs) return []
    // Version 6: topic rows `tN`, and with a Contents tree (SPEC-076) part rows `pN`.
    const rowLetters = v6 ? "[tp]" : directText ? "[bt]" : "[tk]"
    const rowIdPattern = `${rowLetters}[1-9][0-9]*`
    const index = navigationIndex(markdown.slice(indexStart + indexOpen.length, -indexEnd.length),
      fragments, runs, new RegExp(`^${v6 ? "t" : rowLetters}[1-9][0-9]*$`, "u"), Boolean(kind), v6)
    if (!index) return []
    const guideAt = guideStart + open[0].length
    const guide = markdown.slice(guideAt, guideEnd)
    const briefHeading = "## Brief\n\n"
    const contentsHeading = "## Contents\n\n"
    if (!guide.startsWith(v6 ? contentsHeading : briefHeading)) return []
    const contentsAt = v6 ? 0 : guide.indexOf("\n\n## Contents\n\n")
    if (contentsAt < 0) return []
    const contentsStart = v6 ? contentsHeading.length : contentsAt + "\n\n## Contents\n\n".length
    const lastRow = guide.indexOf("\n\n", contentsStart)
    if (lastRow < 0 || (v6 ? lastRow + 2 !== guide.length : !["", "## Outcomes\n\n"].some((ending) =>
      ending ? guide.startsWith(ending, lastRow + 2) : lastRow + 2 === guide.length))) return []
    const rowPattern = new RegExp(`^(  )?- (.+?)((?: \\[§[1-9][0-9]*\\]\\(#${prefix}f[1-9][0-9]*\\))+)` +
      ` <!--${prefix}(${rowIdPattern})-->$`, "u")
    const linkPattern = new RegExp(`\\[§([1-9][0-9]*)\\]\\(#${prefix}f\\1\\)`, "gu")
    const rowMarker = new RegExp(` <!--${prefix}(${rowIdPattern})-->$`, "u")
    const citations = sourceCitations(markdown, limit, fragments, index.spans, directText,
      kind ? addressedRows(kind, body, runs) : undefined)
    const outlineLines = directText ? outlineLineNumbers(body, fragments, index.spans) : undefined
    const candidates = new Map<string, NoteContentsRow>()
    const seen = new Set<string>()
    const counts = { b: 0, t: 0, k: 0, p: 0 }
    let topicSeen = false
    // The Contents tree: the part rows so far (`tree`) and the one whose topic rows are being read.
    let tree: boolean | undefined
    let currentPart: { first: number; last: number; topics: number } | undefined
    const firstRow = directText && !v6 ? briefHeading.length : contentsStart
    let at = guideAt + firstRow
    for (const line of guide.slice(firstRow, lastRow).split("\n")) {
      const start = at
      const end = start + line.length
      at = end + 1
      const rowId = rowMarker.exec(line)?.[1]
      // Version 6: a structural fault of the Contents shows no control at all; a row cut off by the display limit does not count.
      if (!rowId) {
        if (v6) return []
        continue
      }
      const letter = rowId[0] as "b" | "t" | "k" | "p"
      if (directText && !v6 && (start < guideAt + contentsAt) !== (letter === "b")) continue
      if (seen.has(rowId)) {
        if (v6) return []
        candidates.delete(rowId)
        continue
      }
      seen.add(rowId)
      if (rowId !== `${letter}${++counts[letter]}`) {
        if (v6) return []
        continue
      }
      const match = rowPattern.exec(line)
      if (!match && v6) return []
      if (!match || (end >= limit && !v6)) continue
      const [, indent = "", display, links] = match
      if (v6) {
        // The tree rules: with any part row the first row is a part row, part rows are not indented and topic rows are.
        if (tree === undefined) tree = letter === "p"
        if (Boolean(indent) !== (tree && letter === "t") || (letter === "p" && !tree)) return []
        const shown = [...links!.matchAll(linkPattern)].map((item) => Number(item[1]))
        if (!refs(shown) || shown.at(-1)! > fragments.length) return []
        if (letter === "p") {
          if (shown.length > 2 || !plain(display!, directText)) return []
          if (currentPart && (!currentPart.topics || currentPart.last >= shown[0]!)) return []
          currentPart = { first: shown[0]!, last: shown.at(-1)!, topics: 0 }
          continue
        }
        if (tree) {
          if (!currentPart || shown[0]! < currentPart.first || shown.at(-1)! > currentPart.last) return []
          currentPart.topics++
        }
      }
      // A row cut off by the display limit still counts in the tree, but has no control.
      if (end >= limit) continue
      const binding = index.bindings.get(rowId)
      let visible: ReturnType<typeof visibleFields>
      let evidence: ReturnType<typeof fieldSpans>
      if (v6) {
        // The row shows the title only; the description and keywords are header items, bound by the same index record.
        const title = plain(display!, directText)
        if (!title || !binding || binding.kind !== null) return []
        visible = { kind: null, fields: [["title", title]], text: title }
        evidence = topicSpans(binding, index, Boolean(kind))
        if (!evidence || (outlineLines && outlineLines.get(evidence.ids[0]!) === undefined)) return []
      } else {
        visible = visibleFields(indent, display!, rowId, directText)
        if (!visible || !binding) continue
        if (letter === "t") topicSeen = true
        else if (letter === "k" && topicSeen === (visible.kind === "identity")) continue
        evidence = fieldSpans(visible, binding, index, fragments, Boolean(kind))
        if (!evidence) continue
        if (outlineLines && letter === "t") {
          const sourceLine = outlineLines.get(evidence.ids[0]!)
          if (evidence.ids.length !== 1 || sourceLine === undefined || visible.fields[1]?.[1] !== `Строка ${sourceLine}`) {
            continue
          }
        }
      }
      const byFragment = new Map<number, Array<number>>()
      for (const id of evidence.ids) {
        const number = index.spans.get(id)!.fragment
        const inFragment = byFragment.get(number) ?? []
        inFragment.push(id)
        byFragment.set(number, inFragment)
      }
      const linkMatches = [...links!.matchAll(linkPattern)]
      const linked = linkMatches.map((item) => Number(item[1]))
      const linkedSet = new Set(linked)
      if (linkMatches.map((item) => " " + item[0]).join("") !== links ||
        !refs(linked) || linked.at(-1)! > fragments.length ||
        linked.length > byFragment.size + evidence.missing ||
        [...byFragment.keys()].some((number) => !linkedSet.has(number))) {
        if (v6) return []
        continue
      }
      const references = linkMatches.map((item, i) => {
        const selected = byFragment.get(linked[i]!) ?? []
        const resolved = selected.flatMap((id) => evidence.usable.has(id) ? citations.get(id) ?? [] : [])
        // Missing IDs cannot identify a fragment. Keep the original references while allowing
        // each independently resolved binding to open its own verified row.
        return { literal: evidence.missing || selected.length !== resolved.length ? item[0] : "", citations: resolved }
      })
      if (references.some((ref) => ref.citations.length)) {
        candidates.set(rowId, { start, end, text: `${indent}- ${visible.text}`, references })
      }
    }
    if (v6 && currentPart && !currentPart.topics) return []
    return [...candidates.values()]
  } catch {
    return []
  }
}
