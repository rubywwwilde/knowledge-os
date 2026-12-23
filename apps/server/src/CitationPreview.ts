// A citation is a temporary capability for one statement, passage and holder. Its
// opaque handle crosses the wire only in a response or POST body, never in a URL.
import { LakeStore } from "@knowledge-os/lake/LakeStore"
import * as Queries from "@knowledge-os/lake/queries"
import { Cause, Clock, Effect, Exit, Option, Schema, Semaphore } from "effect"
import type { Unreadable } from "./Unreadable.ts"
import { randomBytes, randomUUID } from "node:crypto"
import { BlobStore } from "./BlobStore.ts"
import { Box, type Destination } from "./Citation.ts"
import { citationTrace, fragmentFields, originalOffset, sha256, statementId, traceChoices } from "./CitationTrace.ts"
import { contentIdForm } from "./FileTrash.ts"
import type { AnswerPassage, AnswerStatement } from "./McpAnswer.ts"
import type { Channel } from "./McpSearch.ts"
import { beginRead } from "./OriginalRead.ts"
import { runCitationPreview } from "./PipelineProcess.ts"
import { PipelineView } from "./PipelineView.ts"
import { CurrentWorkspace } from "./Workspace.ts"

const token = Schema.String.check(Schema.isPattern(/^[a-f0-9]{64}$/u))
export const CitationInput = Schema.Struct({
  reference: token,
  choice: Schema.optionalKey(Schema.Int.check(Schema.isBetween({ minimum: 1, maximum: 32 })))
})
// Where the marking lands: the cited line, the passage's own lines together, or the page only (SPEC-325, B5).
export const Precision = Schema.Literals(["line", "passage", "page"])
const Landing = {
  precision: Schema.optionalKey(Precision),
  lineChoice: Schema.optionalKey(Schema.Literals(["single", "unique", "tie", "short_line", "no_overlap"])),
  contentLines: Schema.optionalKey(Schema.Int)
}
const Page = Schema.Struct({ kind: Schema.Literal("page"), number: Schema.Int, bbox: Box })
const Frame = Schema.Struct({ kind: Schema.Literal("frame"), number: Schema.Int })
const Paragraph = Schema.Struct({ kind: Schema.Literal("paragraph"), paragraph: Schema.Int })
const Time = Schema.Struct({ kind: Schema.Literal("time"), segment: Schema.Int, startMs: Schema.Int, endMs: Schema.Int })
export const Preview = Schema.Union([
  Schema.Struct({ ...Frame.fields, ...Landing, data: Schema.String }),
  Schema.Struct({ ...Page.fields, ...Landing, data: Schema.String }),
  Schema.Struct({ ...Paragraph.fields, ...Landing, last: Schema.optionalKey(Schema.Int), text: Schema.String, before: Schema.String, after: Schema.String }),
  Schema.Struct({ ...Time.fields, data: Schema.String,
    transcriptStartMs: Schema.Int, transcriptEndMs: Schema.Int, sampleCount: Schema.Int,
    mode: Schema.Literals(["exact", "context"]), audioStream: Schema.optionalKey(Schema.Int),
    contextReference: Schema.optionalKey(Schema.String), contextUnavailable: Schema.optionalKey(Schema.String),
    clipMethod: Schema.optionalKey(Schema.Literals(["seek", "start"])) }),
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
const decode = Schema.decodeUnknownOption(Schema.fromJsonString(Preview))

// SPEC-328, B4: one clock for the whole request, from its arrival. A text is held in memory, so it has a size of its own.
export const previewMs = 90_000
export const textLimit = 50 * 1024 * 1024

// SPEC-328, B5: why a place could not be opened, as a closed code, and the one sentence both interfaces give for it.
export const refusalSentences = {
  reference_unavailable: "This link no longer works. Ask the question again.",
  in_trash: "The file is in the trash or was removed, so its place cannot be opened.",
  changed: "The file or its note has changed since the answer. Ask the question again.",
  note_unavailable: "The note could not be read just now. Try again in a minute.",
  missing_original: "The stored original is missing or damaged, so its place cannot be shown. The note is still there.",
  original_unreadable: "The original could not be read just now. Try again.",
  original_timeout: "The place could not be opened in time. Try again.",
  invalid_choice: "This place cannot be opened in the original. The note is still there.",
  invalid_location: "This place cannot be opened in the original. The note is still there."
} as const
export type RefusalReason = keyof typeof refusalSentences
// Opening the stored original: these codes say it is missing or damaged; every other failure is a passing one.
const damaged = new Set(["BLOB_MISSING", "INVALID_BLOB", "DIGEST_MISMATCH"])
const failedOpen = (error: Unreadable): RefusalReason => damaged.has(error.code ?? "") ? "missing_original" : "original_unreadable"
type Passage = typeof AnswerPassage.Type
type Binding = {
  readonly citationId: string
  readonly channel: Channel
  readonly workspaceId: string
  readonly operationId: string
  readonly fileId: string
  readonly versionAt: string
  readonly statement: string | undefined
  readonly context?: boolean
  readonly claim: string
  readonly passage: Passage
  readonly target: Destination
  readonly quotes: ReadonlyArray<string>
  offered: number
  offeredBy: string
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

function identity(binding: Binding) {
  const { passage: p, statement, fileId } = binding
  return {
    citation_id: binding.citationId, purpose: statement ? "citation" as const : "passage" as const,
    statement: statementId(statement), passage: p.n, sent_bytes: p.sentBytes, epoch: p.note.epoch,
    digest: contentIdForm.test(p.contentId) ? p.contentId.slice(7) : undefined, note_sha256: p.note.contentId.slice(7),
    file_id: /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$|^[a-f0-9]{32}$/.test(fileId) ? fileId : undefined,
    file_sha256: sha256(fileId), version_sha256: sha256(binding.versionAt)
  }
}

export function issueCitation(store: LakeStore["Service"], clock: Clock.Clock, channel: Channel, operationId: string,
  statement: typeof AnswerStatement.Type | undefined, p: Passage, target: Destination, workspaceId: string, fileId: string): Destination {
  if (!fileId || target.kind === "unavailable" || !contentIdForm.test(p.note.contentId)) return target
  if (target.kind === "passage" && (target.reason === "invalid_location" || target.reason === "limit" ||
    !["pdf", "image", "docx"].includes(p.kind) && !target.choices?.length)) return target
  const versionAt = store.run(Queries.fileVersionAt, fileId, p.contentId)
  if (versionAt === undefined) return target
  const claim = statement?.text ?? ""
  const quotes = [...claim.matchAll(/"([^"]+)"|“([^”]+)”|«([^»]+)»|„([^“”]+)[“”]|‘([^’]+)’/gu)]
    .map((match) => match.slice(1).find(Boolean)!)
  const offered = statement && target.kind === "passage" ? target.choices?.length ?? 0 : 0
  const binding: Binding = {
    citationId: randomUUID(), operationId, channel, workspaceId, fileId, versionAt, statement: statement?.id,
    claim, passage: p, target, quotes, offered, offeredBy: operationId
  }
  const reference = registry(store, clock).issue(binding)
  const fields = { operation_id: operationId, attempt: 1, channel, ...identity(binding) }
  citationTrace("CITATION_ISSUED", { ...fields, kind: target.kind, choices: offered })
  if (offered && target.kind === "passage" && target.choices) {
    traceChoices(fields, target.choices.map(row => ({ ...row, kind: "time" })))
  }
  return { ...target, reference, fileId, contentId: p.contentId, noteContentId: p.note.contentId, epoch: p.note.epoch }
}

const workers = Semaphore.makeUnsafe(2)
const failed = { kind: "passage", reason: "render_failed" } as const
function render<R extends { readonly kind: string }>(request: R, descriptor: number | undefined, path: string | undefined) {
  return Effect.promise(async (signal): Promise<Preview> => {
    const output = await runCitationPreview(request, descriptor, path, signal)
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

// What is read of the original: its verified descriptor (never a path), and its bytes only for a text, which is searched in memory.
type Original = { readonly descriptor: number; readonly bytes: Buffer | undefined }

function project(binding: Binding, note: Buffer, source: string, audioStream: number | undefined, original: Original, choice: number | undefined, path: string | undefined) {
  const { target, passage: p, claim } = binding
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
    return render({ kind: "media", audioStream, context: binding.context, segment: time.segment, startMs: time.startMs, endMs: time.endMs }, original.descriptor, path)
  }
  const sent = p.sentText ?? p.text
  if (!sent.trim() || !sent.startsWith(p.text) || Buffer.byteLength(sent) !== p.sentBytes ||
    p.sentBytes > 128_000 || source.length > 256_000 || claim.length > 4_000) return fallback("invalid_location")
  if (target.kind === "text") {
    const whole = original.bytes!.toString("utf8")
    const at = whole.indexOf(source)
    if (at < 0 || whole.includes("\ufffd")) return fallback("no_original_match")
    if (whole.indexOf(source, at + 1) >= 0) return fallback("ambiguous")
    if (!source.includes(sent)) return fallback("no_witness")
    // A rejected answer grants a passage inspection only, without a
    // guessed association or extrapolation beyond the displayed excerpt.
    if (!binding.statement) return Effect.succeed<Preview>({ kind: "text", text: p.text })
    if (source === sent && claim === source) return Effect.succeed<Preview>({ kind: "text", text: source })
    return render({ kind: "text", source, claim }, undefined, path)
  }
  if (p.kind !== "docx" && p.kind !== "pdf" && p.kind !== "image") return fallback("no_location")
  const frames = p.kind === "image" ? imageFrames(note, p) : undefined
  // Only what the worker reads: the claim (empty for an inspection), the passage's own source span and where it sits.
  return render({ kind: p.kind, claim, source, choice, page: p.page, frames, sourceRange: p.sourceRange, locations: p.locations }, original.descriptor, path)
}

function readFields(operationId: string, choice: number | undefined, channel: Channel, binding?: Binding) {
  return {
    operation_id: operationId, channel, attempt: 1, choice,
    ...(binding && identity(binding)), answer_operation_id: binding?.operationId,
    mode: !binding ? undefined : binding.context ? "context" : "exact",
    offered_by: choice && binding?.offered ? binding.offeredBy : undefined
  }
}

function refuse(operationId: string, binding: Binding | undefined, fields: ReturnType<typeof readFields>, reason: RefusalReason) {
  citationTrace("CITATION_REJECTED", { ...fields, reason, fallback: true })
  return { operationId, answerOperationId: binding?.operationId, reason, message: refusalSentences[reason] } as const
}

export const makeCitationWith = (limitMs: number) => Effect.gen(function*() {
  const store = yield* LakeStore
  const bindings = registry(store, yield* Clock.Clock)
  const view = yield* PipelineView
  const blobs = yield* BlobStore
  const workspace = yield* CurrentWorkspace
  const read = Effect.fnUntraced(function*(operationId: string, input: typeof CitationInput.Type, channel: Channel,
    binding: Binding | undefined, fields: ReturnType<typeof readFields>) {
    const denied = (reason: RefusalReason) => refuse(operationId, binding, fields, reason)
    citationTrace("CITATION_DECODED", { ...fields, kind: binding?.target.kind,
      choices: binding?.offered, requested_page: binding?.target.kind === "page" ? binding.target.number : undefined,
      requested_start_ms: binding?.target.kind === "time" ? binding.target.startMs : undefined,
      requested_end_ms: binding?.target.kind === "time" ? binding.target.endMs : undefined })
    if (!binding) return denied("reference_unavailable")
    const { passage: p, fileId, statement } = binding
    if (input.choice !== undefined && input.choice > binding.offered) return denied("invalid_choice")
    // The three conditions are asked one by one, so that each refusal says what happened (B5).
    const why = (): RefusalReason | undefined => {
      if (bindings.read(input.reference) !== binding) return "reference_unavailable"
      if (store.run(Queries.object, fileId)?.trashed !== false) return "in_trash"
      if (store.run(Queries.fileVersionAt, fileId, p.contentId) !== binding.versionAt) return "changed"
      return undefined
    }
    const readNote = () => view.note(p.contentId).pipe(Effect.timeout(2500), Effect.orElseSucceed(() => undefined))
    const check = Effect.fnUntraced(function*(): Effect.fn.Return<Buffer | RefusalReason> {
      const first = why()
      if (first) return first
      const note = yield* readNote()
      if (!note) return "note_unavailable"
      const second = why()
      if (second) return second
      if (!note.found || note.epoch !== p.note.epoch || "sha256:" + note.sha256 !== p.note.contentId ||
        sha256(note.markdown) !== note.sha256) return "changed"
      return Buffer.from(note.markdown)
    })
    const note = yield* check()
    if (typeof note === "string") return denied(note)
    const end = p.range.offset + p.range.bytes
    if (p.range.offset < 0 || p.range.bytes <= 0 || end > note.length ||
      (note[p.range.offset]! & 192) === 128 || (end < note.length && (note[end]! & 192) === 128)) return denied("invalid_location")
    citationTrace("CITATION_VALIDATED", { ...fields, offset: p.range.offset, bytes: p.range.bytes })
    const version = store.run(Queries.file, fileId)?.version
    const stale = why()
    if (stale) return denied(stale)
    if (!version) return denied("changed")
    const headerEnd = p.kind === "media" ? note.indexOf("\n---\n\n") : -1
    const stream = headerEnd > 0 ? /^audio_stream: (\d{1,10})$/m.exec(note.toString("utf8", 0, headerEnd))?.[1] : undefined
    const words = (text: string) => text.normalize("NFC").toLowerCase().trim().replace(/\s+/gu, " ")
    const sent = words(p.sentText ?? p.text)
    if (binding.quotes.length > 256) citationTrace("CITATION_GAP", { ...fields, reason: "quotation_limit" })
    for (const [i, q] of binding.quotes.slice(0, 256).entries()) {
      const quote = words(q)
      const hits = quote ? sent.split(quote).length - 1 : 0
      citationTrace("CITATION_QUOTATION", { ...fields, quotation: i + 1, matches: hits,
        context_only: !hits && !!quote && words(Array.from(p.context).slice(0, 200).join("")).includes(quote) })
    }
    // A text is searched in memory, up to 50 MiB; any other kind is read from the descriptor and has no bound of its own on its size.
    const inMemory = p.kind !== "media" && binding.target.kind === "text"
    let offset: number | undefined
    const outcome = yield* workers.withPermit(Effect.scoped(Effect.gen(function*() {
      const waiting = why()
      if (waiting) return { refused: waiting } as const
      if (inMemory && version.size > textLimit) return { kind: "passage", reason: "limit" } as const
      const op = yield* beginRead(channel, p.contentId.slice(7), {
        answer_operation_id: binding.operationId, preview_operation_id: operationId, citation_id: binding.citationId
      })
      const opened = yield* blobs.open(p.contentId, op, inMemory ? textLimit : undefined).pipe(Effect.result)
      if (opened._tag === "Failure") {
        op.state.result = "error"
        return { refused: failedOpen(opened.failure) } as const
      }
      const original = opened.success
      if (original.size !== version.size) {
        op.state.result = "error"
        return { refused: "missing_original" } as const
      }
      const reading = why()
      if (reading) return { refused: reading } as const
      const source = note.toString("utf8", p.range.offset, end)
      const result = yield* project(binding, note, source, stream === undefined ? undefined : Number(stream),
        { descriptor: original.handle.fd, bytes: original.bytes }, input.choice, workspace.env.PATH)
      // A renderer can outlive a replacement or a write in place: the entry, its inode, its size and both its times are compared
      // with what they were before the hash. Nothing is sent if they differ, and the original is not hashed again.
      // Asked for every result, a passage included: a write during the rendering is refused whatever the renderer made of it.
      const same = yield* original.unchanged.pipe(Effect.result)
      if (same._tag === "Failure") {
        op.state.result = "error"
        return { refused: "original_unreadable" } as const
      }
      yield* blobs.guard
      if (result.kind === "text" && binding.target.kind === "text" && original.bytes) offset = originalOffset(original.bytes, source, result.text)
      return result
    }))).pipe(Effect.orElseSucceed(() => ({ refused: "original_unreadable" }) as const))
    if ("refused" in outcome) return denied(outcome.refused)
    let preview: Preview = outcome
    if (preview.kind === "passage" && preview.reason === "invalid_choice") return denied("invalid_choice")
    const after = yield* check()
    if (typeof after === "string") return denied(after)
    if (preview.kind === "passage" && preview.choices) {
      binding.offered = preview.choices.length
      binding.offeredBy = operationId
      traceChoices(fields, preview.choices)
    }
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
        const contextId = randomUUID()
        const contextReference = preview.contextUnavailable ? undefined : bindings.derive(input.reference, {
          ...binding, citationId: contextId, context: true, target: { ...row, passage: p.n, kind: "time" }, offered: 0
        })
        if (contextReference) {
          citationTrace("CITATION_CONTEXT_ISSUED", { ...fields, context_id: contextId, segment: row.segment })
          preview = { ...preview, contextReference }
        }
      }
    }
    if (preview.kind === "text" && offset === undefined) {
      citationTrace("CITATION_GAP", { ...fields, reason: "text_range" })
    }
    citationTrace("CITATION_RETURNED", {
      ...fields, kind: preview.kind, matches: preview.kind === "passage" ? preview.choices?.length : 1, fallback: preview.kind === "passage",
      reason: preview.kind === "passage" ? preview.reason : "ready",
      ...(preview.kind === "time" ? { clip_method: preview.clipMethod } : { precision: preview.precision, line_choice: preview.lineChoice, content_lines: preview.contentLines }),
      choices: preview.kind === "passage" ? preview.choices?.length : undefined,
      ...fragmentFields(preview, offset)
    })
    // How the clip was reached is for the log; the person and the agent are given the clip.
    const { clipMethod: _method, ...clip } = preview.kind === "time" ? preview : { ...preview, clipMethod: undefined }
    if (preview.kind === "time") preview = clip as Preview
    return { operationId, answerOperationId: binding.operationId, workspace: workspace.id, purpose: fields.purpose, ...(statement ? { statement } : {}), passage: p.n,
      fileId, contentId: p.contentId, noteContentId: p.note.contentId, epoch: p.note.epoch, preview } as const
  })
  return Effect.fnUntraced(function*(operationId: string, input: typeof CitationInput.Type, channel: Channel) {
    const entry = bindings.read(input.reference)
    const binding = entry?.channel === channel && entry.workspaceId === workspace.id ? entry : undefined
    const fields = readFields(operationId, input.choice, channel, binding)
    // One clock for the whole request (B4): the wait for a place, both readings of the note, the hash and the rendering. When it is over the
    // reading stops, the descriptor closes and the place is free.
    const timed = yield* read(operationId, input, channel, binding, fields).pipe(Effect.timeoutOption(limitMs), Effect.onExit(exit => Effect.sync(() => {
      if (Exit.isFailure(exit)) {
        if (Cause.hasInterrupts(exit.cause)) citationTrace("CITATION_CANCELLED", { ...fields, reason: "cancelled" })
        else citationTrace("CITATION_FAILED", { ...fields, reason: "unexpected" })
      }
    })))
    return Option.isSome(timed) ? timed.value : refuse(operationId, binding, fields, "original_timeout")
  })
})

export const makeCitation = makeCitationWith(previewMs)
