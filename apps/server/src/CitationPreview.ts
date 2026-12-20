// A citation is a temporary capability for one statement, passage and holder. Its
// opaque handle crosses the wire only in a response or POST body, never in a URL.
import { LakeStore } from "@knowledge-os/lake/LakeStore"
import * as Queries from "@knowledge-os/lake/queries"
import { Clock, Effect, Option, Schema, Semaphore } from "effect"
import { createHash, randomBytes } from "node:crypto"
import { BlobStore } from "./BlobStore.ts"
import { Box, type Destination } from "./Citation.ts"
import { contentIdForm } from "./FileTrash.ts"
import type { AnswerPassage, AnswerStatement } from "./McpAnswer.ts"
import type { Channel } from "./McpSearch.ts"
import { beginRead } from "./OriginalRead.ts"
import { pipelineTrace, runCitationPreview } from "./PipelineProcess.ts"
import { PipelineView } from "./PipelineView.ts"
import { largest } from "./ReadFile.ts"
import { CurrentWorkspace } from "./Workspace.ts"

const token = Schema.String.check(Schema.isPattern(/^[a-f0-9]{64}$/u))
export const CitationInput = Schema.Struct({
  reference: token,
  choice: Schema.optionalKey(Schema.Int.check(Schema.isBetween({ minimum: 1, maximum: 32 })))
})
const Page = Schema.Struct({ kind: Schema.Literal("page"), number: Schema.Int, bbox: Box })
const Frame = Schema.Struct({ kind: Schema.Literal("frame"), number: Schema.Int })
const Paragraph = Schema.Struct({ kind: Schema.Literal("paragraph"), paragraph: Schema.Int })
const Time = Schema.Struct({ kind: Schema.Literal("time"), segment: Schema.Int, startMs: Schema.Int, endMs: Schema.Int })
const Preview = Schema.Union([
  Schema.Struct({ ...Frame.fields, data: Schema.String }),
  Schema.Struct({ ...Page.fields, data: Schema.String }),
  Schema.Struct({ ...Paragraph.fields, text: Schema.String, before: Schema.String, after: Schema.String }),
  Schema.Struct({ ...Time.fields, data: Schema.String,
    transcriptStartMs: Schema.Int, transcriptEndMs: Schema.Int, sampleCount: Schema.Int,
    mode: Schema.Literals(["exact", "context"]), audioStream: Schema.optionalKey(Schema.Int),
    contextReference: Schema.optionalKey(Schema.String), contextUnavailable: Schema.optionalKey(Schema.String) }),
  Schema.Struct({ kind: Schema.Literal("text"), text: Schema.String }),
  Schema.Struct({
    kind: Schema.Literal("passage"),
    reason: Schema.Literals(["no_witness", "no_original_match", "missing_geometry", "render_failed", "invalid_location", "invalid_choice",
      "no_location", "ambiguous", "limit"]),
    choices: Schema.optionalKey(Schema.Array(Schema.Union([Page, Frame, Paragraph, Time])))
  })
])
type Preview = typeof Preview.Type
const decode = Schema.decodeUnknownOption(Schema.fromJsonString(Preview))
type Passage = typeof AnswerPassage.Type
type Binding = {
  readonly channel: Channel
  readonly workspaceId: string
  readonly operationId: string
  readonly fileId: string
  readonly versionAt: string
  readonly statement: string | undefined
  readonly context?: boolean
  readonly role: boolean
  readonly claim: string
  readonly passage: Passage
  readonly target: Destination
  readonly quotes: ReadonlyArray<string>
  offered: number
}

export function references<A>(now: () => bigint) {
  const entries = new Map<string, { expires: bigint; value: A }>()
  const purge = () => {
    const point = now()
    for (const [key, binding] of entries) {
      if (binding.expires > point) continue
      entries.delete(key)
    }
    return point
  }
  return {
    derive(parent: string, value: A) {
      purge()
      const source = entries.get(parent)
      if (!source) return undefined
      if (entries.size >= 1024) entries.delete(entries.keys().next().value!)
      const key = randomBytes(32).toString("hex")
      entries.set(key, { expires: source.expires, value })
      return key
    },
    issue(value: A) {
      const point = purge()
      if (entries.size >= 1024) entries.delete(entries.keys().next().value!)
      const key = randomBytes(32).toString("hex")
      entries.set(key, { expires: point + 900_000_000_000n, value })
      return key
    },
    read(key: string) {
      purge()
      return entries.get(key)?.value
    }
  }
}

const stores = new WeakMap<LakeStore["Service"], ReturnType<typeof references<Binding>>>()
function registry(store: LakeStore["Service"], clock: Clock.Clock) {
  let current = stores.get(store)
  if (!current) {
    current = references<Binding>(() => clock.monotonicTimeNanosUnsafe())
    stores.set(store, current)
  }
  return current
}

export function citationTrace(block: string,
  fields: Parameters<typeof pipelineTrace>[2]) {
  pipelineTrace(block === "CITATION_RESOLVED" ? "McpAnswer" : "Citation", block, fields)
}

export function issueCitation(store: LakeStore["Service"], clock: Clock.Clock, channel: Channel, operationId: string,
  statement: typeof AnswerStatement.Type | undefined, p: Passage, target: Destination, workspaceId: string, fileId: string): Destination {
  if (!fileId || target.kind === "unavailable" || !contentIdForm.test(p.note.contentId)) return target
  if (target.kind === "passage" && (target.reason === "invalid_location" || target.reason === "limit" ||
    !["pdf", "image", "docx"].includes(p.kind) && !target.choices?.length)) return target
  const versionAt = store.run(Queries.fileVersionAt, fileId, p.contentId)
  if (versionAt === undefined) return target
  const claim = statement?.text ?? ""
  const role = statement?.kinds.some(k => ["assignee", "attribution", "commitment"].includes(k)) ?? false
  const quotes = [...claim.matchAll(/"([^"]+)"|“([^”]+)”|«([^»]+)»|„([^“”]+)[“”]|‘([^’]+)’/gu)]
    .map((match) => match.slice(1).find(Boolean)!)
  const offered = statement && target.kind === "passage" ? target.choices?.length ?? 0 : 0
  const reference = registry(store, clock).issue({
    operationId, channel, workspaceId, fileId, versionAt, statement: statement?.id, claim, role, passage: p, target, quotes, offered
  })
  citationTrace("CITATION_ISSUED", {
    operation_id: operationId, attempt: 1, channel, purpose: statement ? "citation" : "passage", statement: statement && /^s\d+$/.test(statement.id) ? statement.id : undefined,
    passage: p.n, kind: target.kind, file_id: /^[a-f0-9-]{32,36}$/.test(fileId) ? fileId : undefined,
    digest: p.contentId.slice(7), note_sha256: p.note.contentId.slice(7),
    epoch: p.note.epoch, sent_bytes: p.sentBytes, choices: offered
  })
  return { ...target, reference, fileId, contentId: p.contentId, noteContentId: p.note.contentId, epoch: p.note.epoch }
}

const workers = Semaphore.makeUnsafe(2)
const failed = { kind: "passage", reason: "render_failed" } as const
function render(request: object, bytes: Buffer, path: string | undefined) {
  return Effect.promise(async (signal): Promise<Preview> => {
    const output = await runCitationPreview(request, bytes, path, signal)
    return output === undefined ? failed : Option.getOrElse(decode(output), () => failed)
  })
}

// Image conversion emits these numbered headings before each frame. A
// passage can start inside a frame or cover several. Ignore note metadata.
function imageFrames(note: Buffer, p: Passage) {
  const header = note.indexOf("\n---\n\n")
  const body = note.toString("utf8", header < 0 ? 0 : header + 6)
  const headings = [...body.matchAll(/^## Picture ([1-9]\d*)$/gm)]
  if (headings.length > 128 || headings.some((m, i) => Number(m[1]) !== i + 1)) return []
  const start = header < 0 ? 0 : header + 6
  const offsets = headings.map(m => start + Buffer.byteLength(body.slice(0, m.index)))
  return offsets.flatMap((at, index) => {
    const first = Math.max(at, p.range.offset)
    const last = Math.min(offsets[index + 1] ?? note.length, p.range.offset + p.range.bytes)
    return first < last ? [{ number: index + 1, text: note.toString("utf8", first, last) }] : []
  })
}

function project(binding: Binding, note: Buffer, source: string, audioStream: number | undefined, bytes: Buffer, choice: number | undefined, path: string | undefined) {
  const { target, passage: p, claim, quotes } = binding
  const fallback = (reason: Extract<Preview, { kind: "passage" }>["reason"]) =>
    Effect.succeed<Preview>({ kind: "passage", reason })
  if (p.kind === "media") {
    const time = target.kind === "time" ? target : target.kind === "passage" && choice ? target.choices?.[choice - 1] : undefined
    if (!time) {
      if (target.kind === "passage" && target.choices) return Effect.succeed<Preview>({
        kind: "passage", reason: "ambiguous", choices: target.choices.map(({ segment, startMs, endMs }) =>
          ({ kind: "time", segment, startMs, endMs }))
      })
      return fallback("invalid_location")
    }
    return render({ kind: "media", audioStream, context: binding.context, segment: time.segment, startMs: time.startMs, endMs: time.endMs }, bytes, path)
  }
  const sent = p.sentText ?? p.text
  if (!sent.trim() || !sent.startsWith(p.text) || Buffer.byteLength(sent) !== p.sentBytes ||
    p.sentBytes > 128_000 || source.length > 256_000 || claim.length > 4_000) return fallback("invalid_location")
  if (target.kind === "text") {
    const original = bytes.toString("utf8")
    const at = original.indexOf(source)
    if (at < 0 || original.includes("\ufffd")) return fallback("no_original_match")
    if (original.indexOf(source, at + 1) >= 0) return fallback("ambiguous")
    if (!source.includes(sent)) return fallback("no_witness")
    // A rejected answer grants a passage inspection only, without a
    // guessed association or extrapolation beyond the displayed excerpt.
    if (!binding.statement) return Effect.succeed<Preview>({ kind: "text", text: p.text })
    if (source === sent && claim === source) return Effect.succeed<Preview>({ kind: "text", text: source })
    return render({ kind: "text", sent, source, claim, quotes, role: binding.role, context: p.context }, bytes, path)
  }
  if (p.kind !== "docx" && p.kind !== "pdf" && p.kind !== "image") return fallback("no_location")
  const frames = p.kind === "image" ? imageFrames(note, p) : undefined
  return render({ kind: p.kind, claim, quotes, sent, source, choice, page: p.page, inspect: !binding.statement,
    role: binding.role, context: p.context, distinguishOriginal: true,
    frames, sourceRange: p.sourceRange, locations: p.locations }, bytes, path)
}

export const makeCitation = Effect.gen(function*() {
  const store = yield* LakeStore
  const bindings = registry(store, yield* Clock.Clock)
  const view = yield* PipelineView
  const blobs = yield* BlobStore
  const workspace = yield* CurrentWorkspace
  return Effect.fnUntraced(function*(operationId: string, input: typeof CitationInput.Type, channel: Channel) {
    const entry = bindings.read(input.reference)
    const binding = entry?.channel === channel && entry.workspaceId === workspace.id ? entry : undefined
    const fields = {
      operation_id: operationId, answer_operation_id: binding?.operationId, channel, attempt: 1,
      purpose: !binding ? undefined : binding.statement ? "citation" as const : "passage" as const,
      mode: binding?.context ? "context" : "exact", sent_bytes: binding?.passage.sentBytes,
      statement: binding?.statement && /^s\d+$/.test(binding.statement) ? binding.statement : undefined,
      passage: binding?.passage.n, choice: input.choice
    }
    const denied = (reason: string) => {
      citationTrace("CITATION_REJECTED", { ...fields, reason, fallback: true })
      return { operationId, answerOperationId: binding?.operationId, reason, message: reason + ". Request a fresh answer." } as const
    }
    citationTrace("CITATION_DECODED", { ...fields, kind: binding?.target.kind,
      choices: binding?.offered, requested_page: binding?.target.kind === "page" ? binding.target.number : undefined,
      requested_start_ms: binding?.target.kind === "time" ? binding.target.startMs : undefined,
      requested_end_ms: binding?.target.kind === "time" ? binding.target.endMs : undefined })
    if (!binding) return denied("reference_unavailable")
    const { passage: p, fileId, statement } = binding
    if (input.choice !== undefined && input.choice > binding.offered) return denied("invalid_choice")
    const valid = () => bindings.read(input.reference) === binding &&
      store.run(Queries.object, fileId)?.trashed === false &&
      store.run(Queries.fileVersionAt, fileId, p.contentId) === binding.versionAt
    const read = () => view.note(p.contentId).pipe(Effect.timeout(2500), Effect.orElseSucceed(() => undefined))
    const check = Effect.fnUntraced(function*() {
      if (!valid()) return undefined
      const note = yield* read()
      if (!note?.found || !valid() || note.epoch !== p.note.epoch || "sha256:" + note.sha256 !== p.note.contentId ||
        createHash("sha256").update(note.markdown).digest("hex") !== note.sha256) return undefined
      return Buffer.from(note.markdown)
    })
    const note = yield* check()
    if (!note) return denied("changed")
    const end = p.range.offset + p.range.bytes
    if (p.range.offset < 0 || p.range.bytes <= 0 || end > note.length ||
      (note[p.range.offset]! & 192) === 128 || (end < note.length && (note[end]! & 192) === 128)) return denied("invalid_location")
    citationTrace("CITATION_VALIDATED", { ...fields, digest: p.contentId.slice(7),
      note_sha256: p.note.contentId.slice(7), epoch: p.note.epoch, offset: p.range.offset, bytes: p.range.bytes })
    const version = store.run(Queries.file, fileId)?.version
    if (!version || !valid()) return denied("changed")
    if (version.size > largest) return denied("original_size_limit")
    const headerEnd = p.kind === "media" ? note.indexOf("\n---\n\n") : -1
    const stream = headerEnd > 0 ? /^audio_stream: (\d{1,10})$/m.exec(note.toString("utf8", 0, headerEnd))?.[1] : undefined
    const words = (text: string) => text.normalize("NFC").toLowerCase().trim().replace(/\s+/gu, " ")
    const sent = words(p.sentText ?? p.text)
    for (const [i, q] of binding.quotes.entries()) {
      const quote = words(q)
      const hits = quote ? sent.split(quote).length - 1 : 0
      citationTrace("CITATION_QUOTATION", { ...fields, quotation: i + 1, matches: hits,
        context_only: !hits && !!quote && words(Array.from(p.context).slice(0, 200).join("")).includes(quote) })
    }
    let preview = yield* workers.withPermit(Effect.scoped(Effect.gen(function*() {
      if (!valid()) return undefined
      const op = yield* beginRead(channel, p.contentId.slice(7))
      op.fields.answer_operation_id = binding.operationId
      op.fields.preview_operation_id = operationId
      const original = yield* blobs.open(p.contentId, op, largest).pipe(Effect.result)
      if (original._tag === "Failure" || !original.success.bytes || original.success.size !== version.size) {
        op.state.result = "error"
        return undefined
      }
      const bytes = original.success.bytes
      if (!valid()) return undefined
      const result = yield* project(binding, note, note.toString("utf8", p.range.offset, end),
        stream === undefined ? undefined : Number(stream), bytes, input.choice, workspace.env.PATH)
      // A renderer can outlive a replacement. Reopen and verify the named
      // blob before returning, under the same size and concurrency limits.
      if (result.kind !== "passage") {
        const verified = yield* blobs.open(p.contentId, op, largest).pipe(Effect.result)
        if (verified._tag === "Failure" || verified.success.size !== version.size) {
          op.state.result = "error"
          return undefined
        }
      }
      yield* blobs.guard
      return result
    }))).pipe(Effect.orElseSucceed(() => undefined))
    if (!preview) return denied("missing_original")
    if (preview.kind === "passage" && preview.reason === "invalid_choice") return denied("invalid_choice")
    if (!(yield* check())) return denied("changed")
    if (preview.kind === "passage" && preview.choices) binding.offered = preview.choices.length
    if (preview.kind === "time") {
      const target = binding.target
      const row = target.kind === "time" ? target : target.kind === "passage" && input.choice
        ? target.choices?.[input.choice - 1] : undefined
      if (!row || preview.audioStream !== (stream === undefined ? undefined : Number(stream)) || preview.segment !== row.segment || preview.transcriptStartMs !== row.startMs ||
        preview.transcriptEndMs !== row.endMs || preview.mode !== (binding.context ? "context" : "exact") ||
        preview.sampleCount !== (preview.endMs - preview.startMs) * 16 ||
        preview.startMs !== (binding.context ? Math.max(0, row.startMs - 1000) : row.startMs) ||
        preview.endMs < row.endMs || preview.endMs > row.endMs + (binding.context ? 1000 : 0) ||
        preview.endMs - preview.startMs > 120000) return denied("invalid_location")
      if (!binding.context) {
        const contextReference = preview.contextUnavailable ? undefined : bindings.derive(input.reference, {
          ...binding, context: true, target: { ...row, passage: p.n, kind: "time" }, offered: 0
        })
        if (contextReference) {
          citationTrace("CITATION_CONTEXT_ISSUED", { ...fields, segment: row.segment })
          preview = { ...preview, contextReference }
        }
      }
    }
    citationTrace("CITATION_RETURNED", {
      ...fields, kind: preview.kind, matches: preview.kind === "passage" ? preview.choices?.length : 1, fallback: preview.kind === "passage",
      reason: preview.kind === "passage" ? preview.reason : "ready",
      choices: preview.kind === "passage" ? preview.choices?.length : undefined,
      ...(preview.kind === "time" ? { segment: preview.segment, samples: preview.sampleCount,
        requested_start_ms: preview.transcriptStartMs, requested_end_ms: preview.transcriptEndMs,
        audio_stream: preview.audioStream, context_unavailable: preview.contextUnavailable, start_ms: preview.startMs, end_ms: preview.endMs } :
        preview.kind === "frame" ? { picture: preview.number } :
        preview.kind === "page" ? { page: preview.number, left: preview.bbox.left, top: preview.bbox.top,
          right: preview.bbox.right, bottom: preview.bbox.bottom,
          page_width: preview.bbox.pageWidth, page_height: preview.bbox.pageHeight } :
        preview.kind === "paragraph" ? { paragraph: preview.paragraph } : {})
    })
    return { operationId, answerOperationId: binding.operationId, workspace: workspace.id, purpose: fields.purpose, ...(statement ? { statement } : {}), passage: p.n,
      fileId, contentId: p.contentId, noteContentId: p.note.contentId, epoch: p.note.epoch, preview } as const
  }, (effect, operationId, _input, channel) => effect.pipe(
    Effect.onInterrupt(() => Effect.sync(() => citationTrace("CITATION_CANCELLED", {
      operation_id: operationId, channel, reason: "cancelled"
    })))
  ))
})
