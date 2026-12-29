import { browserFetch } from "./replica.ts"
import { Option, Schema } from "effect"
import type { Citation } from "./citation.ts"
import { Box } from "./search.ts"
import { api } from "./workspace.ts"

const Landing = {
  precision: Schema.optionalKey(Schema.Literals(["line", "passage", "page"])),
  lineChoice: Schema.optionalKey(Schema.Literals(["single", "unique", "tie", "short_line", "no_overlap"])),
  contentLines: Schema.optionalKey(Schema.Int)
}
const Page = Schema.Struct({ kind: Schema.Literal("page"), number: Schema.Int, bbox: Box })
const Frame = Schema.Struct({ kind: Schema.Literal("frame"), number: Schema.Int })
const Paragraph = Schema.Struct({ kind: Schema.Literal("paragraph"), paragraph: Schema.Int })
const Time = Schema.Struct({ kind: Schema.Literal("time"), segment: Schema.Int, startMs: Schema.Int, endMs: Schema.Int })
const Preview = Schema.Union([
  Schema.Struct({ ...Frame.fields, ...Landing, data: Schema.String }),
  Schema.Struct({ ...Page.fields, ...Landing, data: Schema.String }),
  Schema.Struct({ ...Paragraph.fields, ...Landing, last: Schema.optionalKey(Schema.Int), text: Schema.String, before: Schema.String, after: Schema.String }),
  Schema.Struct({ ...Time.fields, data: Schema.String,
    transcriptStartMs: Schema.Int, transcriptEndMs: Schema.Int, sampleCount: Schema.Int,
    mode: Schema.Literals(["exact", "context"]), audioStream: Schema.optionalKey(Schema.Int),
    contextReference: Schema.optionalKey(Schema.String), contextUnavailable: Schema.optionalKey(Schema.String) }),
  Schema.Struct({ kind: Schema.Literal("text"), ...Landing, text: Schema.String }),
  Schema.Struct({
    kind: Schema.Literal("passage"),
    reason: Schema.Literals(["no_witness", "no_original_match", "missing_geometry", "render_failed", "invalid_location", "invalid_choice",
      "no_location", "ambiguous", "limit"]),
    ...Landing,
    choices: Schema.optionalKey(Schema.Array(Schema.Union([Page, Frame, Paragraph, Time])))
  })
])
export type Preview = typeof Preview.Type
const decode = Schema.decodeUnknownOption(Schema.Struct({
  operationId: Schema.String, answerOperationId: Schema.String, statement: Schema.optionalKey(Schema.String),
  purpose: Schema.Literals(["citation", "passage"]), passage: Schema.Int,
  fileId: Schema.String, contentId: Schema.String, noteContentId: Schema.String, epoch: Schema.Int, preview: Preview
}))

// The closed codes the server gives for a refusal (SPEC-328, B5). Any other word, and no answer, is the page's general sentence.
const refusals = new Set(["reference_unavailable", "in_trash", "changed", "note_unavailable", "missing_original", "original_unreadable",
  "original_timeout", "invalid_choice", "invalid_location"])

export async function readPreview(c: Citation, signal: AbortSignal, choice?: number) {
  const headers: Record<string, string> = { "content-type": "application/json" }
  if (c.attemptId && /^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/.test(c.attemptId)) {
    headers["x-citation-attempt"] = c.attemptId
  }
  const response = await browserFetch(api("/notes/citation"), {
    method: "POST", headers, signal, cache: "no-store", redirect: "error",
    body: JSON.stringify({ reference: c.target.reference, choice })
  })
  const readId = response.headers.get("x-operation-id") ?? undefined
  if (!response.ok) {
    const said = await response.json().then((body: unknown) => (body as { reason?: unknown } | null)?.reason, () => undefined)
    return { readId, reason: typeof said === "string" && refusals.has(said) ? said : "unavailable" } as const
  }
  const result = decode(await response.json())
  if (Option.isNone(result)) return { readId, reason: "invalid_preview" } as const
  const v = result.value
  if (v.operationId !== readId || v.answerOperationId !== c.operationId || v.statement !== c.statement ||
    v.purpose !== (c.statement ? "citation" : "passage") ||
    (v.preview.kind === "time" && v.preview.mode !== (c.context ? "context" : "exact")) ||
    v.passage !== c.passage.n || v.fileId !== c.fileId || v.contentId !== c.passage.contentId ||
    v.noteContentId !== c.passage.note.contentId || v.epoch !== c.passage.note.epoch) {
    return { readId, reason: "changed" } as const
  }
  return { readId, preview: v.preview } as const
}
