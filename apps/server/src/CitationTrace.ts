// Observation only. A citation ID is independent of its bearer handle, and
// a returned fragment is not evidence of a client opening that fragment.
import { createHash } from "node:crypto"
import type { Preview } from "./CitationPreview.ts"
import { pipelineTrace, type TraceFields } from "./PipelineProcess.ts"

export const sha256 = (value: string | Buffer) => createHash("sha256").update(value).digest("hex")

export function citationTrace(block: string, fields: TraceFields) {
  pipelineTrace(block === "CITATION_RESOLVED" ? "McpAnswer" : "Citation", block, fields)
}

export const statementId = (id?: string) => id && /^s[1-9]\d{0,5}$/.test(id) ? id : undefined

// The tab may leave before it learns the read ID. This optional correlation
// hint has no bearing on binding, access, or the server's operation ID.
export const clientAttempt = (value?: string) =>
  value && /^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/.test(value)
    ? value : undefined

type Option = NonNullable<Extract<Preview, { kind: "passage" }>["choices"]>[number]
function coordinates(item: Option): TraceFields {
  switch (item.kind) {
    case "time": return { segment: item.segment, start_ms: item.startMs, end_ms: item.endMs }
    case "paragraph": return { paragraph: item.paragraph }
    case "frame": return { picture: item.number }
    case "page": return { page: item.number, left: item.bbox.left, top: item.bbox.top,
      right: item.bbox.right, bottom: item.bbox.bottom, page_width: item.bbox.pageWidth, page_height: item.bbox.pageHeight }
  }
}

export function traceChoices(fields: TraceFields, choices: ReadonlyArray<Option>) {
  // Never amplify an unexpected worker array into an unbounded log.
  if (choices.length > 32) {
    citationTrace("CITATION_GAP", { ...fields, reason: "choice_limit" })
    return
  }
  for (const [index, option] of choices.entries()) {
    citationTrace("CITATION_CHOICE", { ...fields, choice_index: index + 1, kind: option.kind, ...coordinates(option) })
  }
}

// Only a unique match within the verified source span identifies a byte
// position. The offset in the Markdown note is a different coordinate.
export function originalOffset(bytes: Buffer, source: string, text: string) {
  const at = source.indexOf(text)
  if (!text || at < 0 || source.indexOf(text, at + 1) !== -1) return undefined
  const start = bytes.indexOf(source)
  return start < 0 ? undefined : start + Buffer.byteLength(source.slice(0, at))
}

export function fragmentFields(preview: Preview, offset?: number): TraceFields {
  if (preview.kind === "passage") return {}
  const data = "data" in preview ? Buffer.from(preview.data, "base64") : Buffer.from(preview.text)
  return {
    fragment_bytes: data.byteLength, fragment_sha256: sha256(data),
    ...(preview.kind === "text" ? { original_offset: offset } : coordinates(preview)),
    ...(preview.kind === "time" ? {
      samples: preview.sampleCount, requested_start_ms: preview.transcriptStartMs, requested_end_ms: preview.transcriptEndMs,
      audio_stream: preview.audioStream, context_unavailable: preview.contextUnavailable === undefined ? undefined :
        preview.contextUnavailable === "unknown_track" || preview.contextUnavailable === "limit" ? preview.contextUnavailable : "unknown"
    } : {})
  }
}
