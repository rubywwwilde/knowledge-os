// A passage URL is shareable, a verified destination lives only in the tab that asked.
import { Option, Schema } from "effect"
import { readPreview, type Preview } from "./citationPreview.ts"
import { unitsOf } from "./notePassage.ts"
import { passagePath } from "./paths.ts"
import { browserFetch } from "./replica.ts"
import type { Answer, Destination, WrittenPassageType } from "./search.ts"
import { api, workspace } from "./workspace.ts"

export type Available = Exclude<Destination, { kind: "unavailable" }>
export interface Citation {
  readonly attemptId?: string
  readonly operationId: string
  readonly statement: string | undefined
  readonly context?: boolean
  readonly fileId: string
  readonly passage: WrittenPassageType
  readonly choice?: number
  readonly target: Available
}

let pending: { key: string; path: string; citation: Citation } | undefined
let next = 0

export function original(citation: Citation) {
  const { fileId, passage } = citation
  const path = passagePath(fileId, {
    content: passage.contentId, note: passage.note.contentId, at: passage.range.offset, bytes: passage.range.bytes
  })
  const key = `citation-${++next}`
  if (pending && pending.citation !== citation && pending.citation.attemptId) report(pending.citation, "FALLBACK", "interrupted")
  pending = { key, path: api(path), citation }
  return { path, key }
}

export function selectedCitation(fileId: string, path: string, state: unknown) {
  if (pending && !finished.has(pending.citation) && pending.key === state && pending.path === path && pending.citation.fileId === fileId) {
    return pending.citation
  }
  return undefined
}

// Answer passages don't carry the fragment metadata. A matching search result can
// narrow a single physical page to one verified region without a new search.
export function located(target: Available, p: WrittenPassageType, search: Answer): Available {
  if (target.kind !== "page" || !p.unitId) return target
  const hit = search.notes.find((note) => note.contentId === p.contentId &&
    note.note.contentId === p.note.contentId && note.note.epoch === p.note.epoch)
  const unit = hit?.units.find((each) => each.unitId === p.unitId && each.range.offset === p.range.offset &&
    each.range.bytes === p.range.bytes && each.page?.first === target.number && each.page.last === target.number)
  const source = unit?.sourceRange
  if (!source || source.offset < 0 || source.bytes <= 0) return target
  const matches = unit.locations?.filter((location) => location.kind === "page" && location.number === target.number &&
    location.sourceRange.offset >= 0 && location.sourceRange.offset <= source.offset &&
    location.sourceRange.offset + location.sourceRange.bytes >= source.offset + source.bytes)
  const match = matches?.length === 1 ? matches[0] : undefined
  const box = match?.kind === "page" ? match.bbox : undefined
  if (!box || !(0 <= box.left && box.left < box.right && box.right <= box.pageWidth &&
    0 <= box.top && box.top < box.bottom && box.bottom <= box.pageHeight)) return target
  return { ...target, bbox: box }
}

// What the person is told when a place cannot be opened (SPEC-328, B5): the server's sentences, which the page repeats for its own cases.
export const sentences: Readonly<Record<string, string>> = {
  reference_unavailable: "This link no longer works. Ask the question again.",
  in_trash: "The file is in the trash or was removed, so its place cannot be opened.",
  changed: "The file or its note has changed since the answer. Ask the question again.",
  note_unavailable: "The note could not be read just now. Try again in a minute.",
  missing_original: "The stored original is missing or damaged, so its place cannot be shown. The note is still there.",
  original_unreadable: "The original could not be read just now. Try again.",
  original_timeout: "The place could not be opened in time. Try again.",
  invalid_choice: "This place cannot be opened in the original. The note is still there.",
  invalid_location: "This place cannot be opened in the original. The note is still there."
}
export const generalSentence = "This place could not be opened. Try again."
export const sentenceOf = (reason: string | undefined) =>
  reason !== undefined && Object.hasOwn(sentences, reason) ? sentences[reason]! : generalSentence
// The object page's words when it has nothing to show: a trashed object is in the trash (the table's sentence when a place was being opened),
// "no such object" is only for an ID the store does not know.
export const missingObjectWords = (state: { readonly trashed: boolean; readonly citing: boolean }): string =>
  !state.trashed ? "There is no such object." : state.citing ? sentences["in_trash"]! : "This object is in the trash or was removed."
// The page waits longer than the server's 90 seconds, so that the server's answer comes first.
export const pageWaitMs = 100_000

export function clock(ms: number): string {
  const seconds = Math.floor(ms / 1000)
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}.${String(ms % 1000).padStart(3, "0")}`
}

export const targetLabel = (target: Available) => target.kind === "time" ? ` · ${clock(target.startMs)}` :
  target.kind === "page" ? ` · page ${target.number}` : ""

const finished = new WeakSet<Citation>()
const dispatched = new WeakSet<Citation>()
export function activate(selected: Citation): Citation {
  const citation = { ...selected, attemptId: crypto.randomUUID() }
  report(citation, "INTENT", "activated")
  return citation
}

const reportReasons = new Set(`
  activated requested interrupted cancelled storage_unavailable no_current_file navigation unavailable
  reference_unavailable invalid_preview changed note_unavailable note_unreadable range time page unverified
  in_trash missing_original original_unreadable original_timeout
  no_witness no_original_match missing_geometry render_failed invalid_location invalid_choice no_location
  ambiguous limit text_marked preview_error region_rendered playing clip_loaded
`.trim().split(/\s+/))

export function report(citation: Citation, event: "INTENT" | "REQUESTED" | "OPENED" | "FALLBACK" | "SEEKED" | "PLAYING", reason: string, readId?: string, preview?: Preview, actualMs?: number) {
  if (finished.has(citation) && event !== "PLAYING") return
  if (event === "REQUESTED") dispatched.add(citation)
  else if (event !== "INTENT") finished.add(citation)
  const { operationId, statement, passage, target } = citation
  const id = (value: string | undefined) => value && /^(?:[a-f0-9]{32}|[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12})$/.test(value) ? value : undefined
  console.info(`CITATION_${event}`, {
    workspace: workspace.id, channel: "http", read_kind: readId ? target.reference ? "preview" : "note" : undefined,
    purpose: statement ? "citation" : "passage", mode: citation.context ? "context" : "exact",
    attempt_id: id(citation.attemptId), choice: citation.choice, operation_id: id(operationId), read_operation_id: id(readId), statement: statement && /^s[1-9]\d{0,5}$/.test(statement) ? statement : undefined,
    passage: passage.n, kind: preview?.kind ?? target.kind, segment: target.kind === "time" ? target.segment : undefined,
    reason: reportReasons.has(reason) ? reason : "unknown",
    ...(preview?.kind === "frame" ? { picture: preview.number } : preview?.kind === "page" ? { page: preview.number, left: preview.bbox.left, top: preview.bbox.top,
      right: preview.bbox.right, bottom: preview.bbox.bottom } : preview?.kind === "paragraph" ?
      { paragraph: preview.paragraph } : preview?.kind === "time" ?
      { segment: preview.segment, requested_start_ms: preview.transcriptStartMs,
        requested_end_ms: preview.transcriptEndMs, samples: preview.sampleCount, start_ms: preview.startMs, end_ms: preview.endMs, actual_ms: actualMs } : {})
  })
}

const readNote = Schema.decodeUnknownOption(Schema.Struct({
  contentId: Schema.String, sha256: Schema.String, markdown: Schema.String, epoch: Schema.Int, gone: Schema.Boolean
}))
export interface Verified {
  readonly note: { readonly markdown: string; readonly sha256: string; readonly gone: boolean }
  readonly citation: Citation
  readonly preview: Preview
  readonly readId: string | undefined
}
export type Verification = Verified | { readonly reason: string; readonly readId?: string | undefined }

export async function verify(citation: Citation, leaving: AbortSignal, choice = citation.choice): Promise<Verification> {
  const { passage: p, target } = citation
  const limit = new AbortController()
  const timer = limit.signal
  const pageClock = setTimeout(() => limit.abort(), pageWaitMs)
  const signal = AbortSignal.any([leaving, timer])
  let readId: string | undefined
  try {
    if (leaving.aborted) return { reason: "cancelled" }
    if (dispatched.has(citation)) return { reason: "interrupted" }
    report(citation, "REQUESTED", "requested")
    const opened = target.reference ? await readPreview(citation, signal, choice) : undefined
    if (opened?.reason) return { reason: opened.reason, readId: opened.readId }
    const preview = opened?.preview
    readId = opened?.readId
    const path = `/notes/${encodeURIComponent(p.contentId)}?fileId=${encodeURIComponent(citation.fileId)}`
    const response = await browserFetch(api(path), { signal, cache: "no-store", redirect: "error" })
    readId = readId ?? response.headers.get("x-operation-id") ?? undefined
    if (!response.ok) return { reason: "note_unavailable", readId }
    const result = readNote(await response.json())
    if (Option.isNone(result)) return { reason: "note_unreadable", readId }
    const note = result.value
    if (p.contentId !== note.contentId || p.note.contentId !== `sha256:${note.sha256}` || p.note.epoch !== note.epoch) {
      return { reason: "changed", readId }
    }
    const whole = unitsOf(note.markdown, p.range.offset, p.range.bytes)
    if (!whole || p.range.bytes <= 0 || target.passage !== p.n) return { reason: "range", readId }
    if (target.kind === "text" || target.kind === "time") {
      const part = unitsOf(note.markdown, target.noteRange.offset, target.noteRange.bytes)
      if (!part || part.start < whole.start || part.end > whole.end || part.start >= part.end) return { reason: "range", readId }
      if (target.kind === "time" && (target.segment < 1 || target.startMs < 0 || target.endMs <= target.startMs)) {
        return { reason: "time", readId }
      }
    }
    if (target.kind === "page" && (target.number < 1 || p.page?.first !== target.number || p.page.last !== target.number)) {
      return { reason: "page", readId }
    }
    if (signal.aborted || !preview) return { reason: "unavailable", readId }
    return { citation, note, readId, preview }
  } catch {
    return { reason: timer.aborted && !leaving.aborted ? "original_timeout" : "unavailable", readId }
  } finally {
    clearTimeout(pageClock)
  }
}
