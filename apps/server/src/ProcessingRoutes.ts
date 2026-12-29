// What the web app asks the server about the pipeline's work (SPEC-050):
//
// - `POST /processing` with `{ "versions": [{ "fileId": …, "contentId": … }, …] }` (1 to 200): where
//   each version stands, as `{ "pipeline": <availability>, "versions": [<processing>, …] }` in the
//   asked order. A pipeline that is down is an answer, never a 5xx.
// - `GET /notes/<content ID>`, such as `/notes/sha256:9f86…`: the note of that content, whatever file
//   it belongs to, with the state it belongs to. While a file is read again it is the note from before, marked
//   `previous`. A content whose every holding file is in the trash gives
//   `404` instead (SPEC-094).
//
// Both read only the pipeline view (PipelineView.ts) and write nothing: not to the Lake, not to the
// data directory. The one thing the route remembers, in memory, is per version (the file and the
// content together) the last state it answered, when, and when it first answered "not handed yet"
// (ProcessingState.ts, lines 8 and 9).
//
// A refusal is `{ "message": … }`, in words for the person. Every answer says `Cache-Control:
// no-store` and carries `X-Operation-Id`, the operation of the request in the server's log.
//
// Only the owner's devices reach these, as with the pages, sync and MCP (LocalOnly.ts); a note is as
// readable from them as the file's bytes are from `/content`.
import { LakeStore } from "@knowledge-os/lake/LakeStore"
import { Clock, Effect, Layer, Schema, Stream } from "effect"
import { HttpRouter, HttpServerRequest, HttpServerResponse } from "effect/http"
import { randomUUID } from "node:crypto"
import { contentInTrash, fileTrashed, holdersByContent } from "./FileTrash.ts"
import * as LocalOnly from "./LocalOnly.ts"
import { type Availability, ContentId, needsConversionRestart, NoteUnavailable, PipelineView } from "./PipelineView.ts"
import { pipelineTrace, type TraceFields } from "./PipelineProcess.ts"
import { type Processing, processingOf, processingOfNote, states } from "./ProcessingState.ts"

const maxVersions = 200
const maxBody = 64 * 1024
const maxFileId = 64
// How many versions the route remembers; the oldest are forgotten first.
export const remembered = 50_000
// A mark of "first seen not handed yet" older than this since the last answer says nothing about now.
export const staleAfter = 30_000

type Memory = {
  readonly state: Processing["state"]
  // The time of the last answer.
  readonly at: number
  // The time of the first answer `not_handed_yet`, kept while the answers stay so.
  readonly firstUnhandedAt: number | undefined
}

// The last answers, bounded: setting an entry makes it the newest.
export const memory = (limit = remembered) => {
  const entries = new Map<string, Memory>()
  return {
    get: (key: string) => entries.get(key),
    set: (key: string, entry: Memory) => {
      entries.delete(key)
      entries.set(key, entry)
      if (entries.size > limit) entries.delete(entries.keys().next().value!)
    },
    size: () => entries.size
  }
}

const Body = Schema.Struct({
  versions: Schema.Array(Schema.Struct({
    fileId: Schema.String.check(Schema.isMaxLength(maxFileId)),
    contentId: Schema.String
  }))
})
const BodyFromJson = Schema.fromJsonString(Body)
const isContentId = Schema.is(ContentId)

const digestOf = (contentId: string) => contentId.slice("sha256:".length)

// What a request is refused for: in the error channel, and turned into the answer in one place,
// as FolderRoutes.ts does with its refusals.
export class Refusal extends Schema.TaggedError<Refusal>()("Refusal", {
  reason: Schema.Literals(["body_too_large", "malformed_body", "too_many_versions", "invalid_content_id", "invalid_file_id", "view_mismatch"]),
  message: Schema.String,
  status: Schema.Literals([400, 502])
}) {}

const invalidContentId = new Refusal({
  reason: "invalid_content_id",
  message: "A content ID is sha256: and 64 lowercase hexadecimal digits.",
  status: 400
})

const trace = (block: string, fields: TraceFields, importance: number) =>
  Effect.sync(() => pipelineTrace("ProcessingRoutes", block, fields, importance))

const availabilityKey = (availability: Availability) =>
  availability.state === "down" ? `down:${availability.reason}` : availability.state

// The route without the pipeline view, so tests and main.ts can provide it.
export const ProcessingRoutes = HttpRouter.use(Effect.fnUntraced(function*(router) {
  const view = yield* PipelineView
  // The Lake's copy is read for `GET /notes` only: whether the content is in the trash (FileTrash.ts).
  const store = yield* LakeStore
  // The clock the route is built with, so a test can set the time the 60-second rule sees.
  const clock = yield* Clock.Clock
  const answered = memory()
  // The availability this route last answered, to log when it changes.
  let lastAvailability: string | undefined

  const reply = (operationId: string, body: unknown, status = 200) =>
    HttpServerResponse.jsonUnsafe(body, {
      status,
      headers: { "cache-control": "no-store", "x-operation-id": operationId }
    })

  // The one place a refusal becomes an answer and an event.
  const refused = (operationId: string, route: string) => (error: Refusal) =>
    trace("REQUEST_REFUSED", { operation_id: operationId, route, reason: error.reason }, error.status === 502 ? 10 : 9).pipe(
      Effect.as(reply(operationId, { message: error.message }, error.status))
    )

  const seen = Effect.fnUntraced(function*(operationId: string, availability: Availability) {
    const key = availabilityKey(availability)
    if (key === lastAvailability) return
    const from = lastAvailability === undefined ? "none" : lastAvailability.split(":")[0]
    lastAvailability = key
    yield* trace("PIPELINE_SEEN", {
      operation_id: operationId,
      from,
      to: availability.state,
      reason: availability.state === "down" ? availability.reason : undefined
    }, 9)
  })

  // The versions a request asks about, or why it is refused.
  const versionsAsked = Effect.fnUntraced(function*(): Effect.fn.Return<
    ReadonlyArray<{ readonly fileId: string; readonly contentId: string }>,
    Refusal,
    HttpServerRequest.HttpServerRequest
  > {
    const request = yield* HttpServerRequest.HttpServerRequest
    const malformed = new Refusal({
      reason: "malformed_body",
      message: "Send the versions to ask about: a list of 1 to 200, each with a fileId of up to 64 characters and a contentId.",
      status: 400
    })
    const tooLarge = new Refusal({
      reason: "body_too_large",
      message: "The request is too large. Ask about at most 200 versions at a time.",
      status: 400
    })
    const declared = Number(request.headers["content-length"] ?? 0)
    if (declared > maxBody) return yield* tooLarge
    // A body sent in chunks has no declared length, so it is read here and only the first 64 kB
    // are kept: the platform's own limit (MaxBodySize) and stopping early both destroy the connection,
    // and the client would get no answer. What passes the limit is counted and thrown away.
    const chunks: Array<Uint8Array> = []
    let size = 0
    let over = false
    yield* Stream.runForEachWhile(request.stream, (chunk) =>
      Effect.sync(() => {
        size += chunk.length
        if (size > maxBody) over = true
        else chunks.push(chunk)
        return true
      })).pipe(Effect.mapError(() => malformed))
    if (over) return yield* tooLarge
    const text = new TextDecoder().decode(Buffer.concat(chunks))
    const { versions } = yield* Schema.decodeEffect(BodyFromJson)(text).pipe(Effect.mapError(() => malformed))
    if (versions.length === 0) return yield* malformed
    if (versions.length > maxVersions) {
      return yield* new Refusal({
        reason: "too_many_versions",
        message: `Ask about at most ${maxVersions} versions at a time.`,
        status: 400
      })
    }
    if (!versions.every((version) => isContentId(version.contentId))) return yield* invalidContentId
    return versions
  })

  const processing = Effect.fnUntraced(function*(operationId: string) {
    const started = yield* clock.currentTimeMillis
    const asked = yield* versionsAsked()
    const answer = yield* view.states(asked).pipe(
      Effect.catchTag("PipelineView/InvalidRequest", (error) =>
        Effect.fail(error.reason === "invalid_content_id"
          ? invalidContentId
          : new Refusal({ reason: "malformed_body", message: "The pipeline view can't take this list of versions.", status: 400 }))
      )
    )
    if (answer.versions.length !== asked.length || answer.versions.some((row, i) => row.contentId !== asked[i]!.contentId)) {
      return yield* new Refusal({
        reason: "view_mismatch",
        message: "The server couldn't tell where these versions stand.",
        status: 502
      })
    }
    const now = yield* clock.currentTimeMillis
    yield* seen(operationId, answer.availability)
    const counts: Record<string, number> = Object.fromEntries(states.map((state) => [state, 0]))
    const versions: Array<Processing> = []
    for (const [index, version] of answer.versions.entries()) {
      const fileId = asked[index]!.fileId
      const digest = digestOf(version.contentId)
      const key = `${fileId}|${digest}`
      const before = answered.get(key)
      // No page asked about it for a while: its mark says nothing about now.
      const mark = before !== undefined && now - before.at <= staleAfter ? before.firstUnhandedAt : undefined
      const result = processingOf(version, answer.availability, mark, now)
      answered.set(key, {
        state: result.state,
        at: now,
        firstUnhandedAt: result.why === "not_handed_yet" ? (mark ?? now) : undefined
      })
      counts[result.state] = (counts[result.state] ?? 0) + 1
      versions.push(result)
      if (before?.state !== result.state) {
        yield* trace("PROCESSING_CHANGED", {
          operation_id: operationId,
          digest,
          file_id: fileId,
          from: before?.state ?? "none",
          to: result.state,
          description_epoch: result.descriptionAttempts?.epoch,
          description_attempts: result.descriptionAttempts?.count,
          why: result.why,
          running: result.running === true
        }, 8)
        // Every version that maps to the last line of the table is reported, once per change of state.
        if (result.why === "unexpected_state" && version.failure === undefined) {
          const service = version.service?.known === true ? version.service : undefined
          yield* trace("STATE_UNEXPECTED", {
            operation_id: operationId,
            digest,
            hand_off: version.handOff.kind,
            convert_state: service?.convert.state,
            describe_state: service?.describe.state,
            final: service?.final
          }, 10)
        }
      }
    }
    const finished = yield* clock.currentTimeMillis
    yield* trace("PROCESSING_READ", {
      operation_id: operationId,
      versions: versions.length,
      pipeline: answer.availability.state,
      ...counts,
      elapsed_ms: finished - started
    }, 6)
    return reply(operationId, { pipeline: answer.availability, versions })
  })

  yield* router.add(
    "POST",
    "/processing",
    Effect.suspend(() => {
      const operationId = randomUUID()
      return processing(operationId).pipe(Effect.catchTag("Refusal", refused(operationId, "POST /processing")))
    })
  )

  const noteOf = Effect.fnUntraced(function*(operationId: string) {
    const { contentId } = yield* HttpRouter.params
    if (contentId === undefined || !isContentId(contentId)) return yield* invalidContentId
    const digest = digestOf(contentId)
    const fileId = (yield* HttpServerRequest.ParsedSearchParams)["fileId"]
    if (fileId !== undefined && (typeof fileId !== "string" || !fileId.trim() ||
      fileId.length > maxFileId || /[\u0000-\u001f\u007f\ufffd]/u.test(fileId))) {
      return yield* new Refusal({ status: 400, reason: "invalid_file_id", message: "Supply one nonblank file ID of up to 64 characters." })
    }
    const holder = () => holdersByContent(store).get(contentId)?.open.find((entry) => entry.id === fileId)
    const absent = () => trace("NOTE_ABSENT", {
      operation_id: operationId, digest, reason: "no_current_file", status: 404
    }, 9).pipe(Effect.as(reply(operationId, { message: "This version isn't available for the chosen file." }, 404)))
    if (fileId !== undefined && !holder()) return yield* absent()
    if (fileId === undefined && contentInTrash(store, contentId)) {
      // No note is read from the pipeline for a content whose every holding file is in the trash.
      yield* trace("NOTE_ABSENT", { operation_id: operationId, digest, reason: fileTrashed, status: 404 }, 9)
      return reply(operationId, {
        message: "The file this note was made from is in the trash. Restore the file to read its note."
      }, 404)
    }
    const read = yield* view.note(contentId).pipe(Effect.result)
    const selected = fileId === undefined ? undefined : holder()
    if (fileId !== undefined && !selected) return yield* absent()
    if (read._tag === "Failure") {
      const error: NoteUnavailable = read.failure
      if (error.reason === "note_digest_mismatch" || (!error.retryable && error.reason !== "pipeline_unavailable")) {
        yield* trace("NOTE_FAILED", {
          operation_id: operationId, digest, reason: error.reason, retryable: error.retryable
        }, 10)
        return reply(operationId, { message: "The server couldn't read this note." }, 502)
      }
      const pipeline = error.availability ?? (yield* view.availability)
      yield* seen(operationId, pipeline)
      yield* trace("NOTE_ABSENT", { operation_id: operationId, digest, reason: error.reason, status: 503 }, 9)
      return reply(operationId, {
        message: needsConversionRestart(pipeline)
          ? "Conversion stopped. Restore the installed worker, matching policy and store, then press Resume service in Operations: it allows one start that checks them again."
          : "The pipeline can't give this note just now. It will be asked again shortly.",
        pipeline
      }, 503)
    }
    const note = read.success
    if (!note.found && note.previous !== undefined) {
      const { epoch, sha256, markdown } = note.previous
      yield* trace("NOTE_SERVED", {
        operation_id: operationId, digest, epoch, note_sha256: sha256, bytes: Buffer.byteLength(markdown), state: "converting"
      }, 8)
      return reply(operationId, { contentId, epoch, final: false, sha256, markdown, ...(selected ? { gone: selected.gone } : {}), previous: true })
    }
    if (!note.found) {
      yield* trace("NOTE_ABSENT", { operation_id: operationId, digest, reason: "no_note", status: 404 }, 9)
      return reply(operationId, { message: "The pipeline has no note for this version yet." }, 404)
    }
    // Counted once: a note may be up to 16 MiB.
    const bytes = Buffer.byteLength(note.markdown)
    const result = processingOfNote(contentId, note, bytes)
    yield* trace("NOTE_SERVED", {
      operation_id: operationId,
      digest,
      epoch: note.epoch,
      note_sha256: note.sha256,
      bytes,
      state: result.state
    }, 8)
    return reply(operationId, {
      contentId,
      epoch: note.epoch,
      final: note.final,
      sha256: note.sha256,
      markdown: note.markdown,
      ...(selected ? { gone: selected.gone } : {}),
      processing: result
    })
  })

  yield* router.add(
    "GET",
    "/notes/:contentId",
    Effect.suspend(() => {
      const operationId = randomUUID()
      return noteOf(operationId).pipe(Effect.catchTag("Refusal", refused(operationId, "GET /notes")))
    })
  )
})).pipe(Layer.provide(LocalOnly.layer))
