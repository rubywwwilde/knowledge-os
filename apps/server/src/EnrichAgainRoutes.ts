// The web app's door to "Enrich again" (SPEC-114, S2): `POST /processing/enrich-again` with `{ "fileId", "contentId" }` asks the pipeline
// to describe the version again from its stored base. The checks and the request are `EnrichAgain.ts`'s, shared with the MCP tool.
//
// - Under `LocalOnly.layer` like every other route.
// - It needs `Content-Type: application/json`, else `415` and the body is not read. A JSON content type makes a browser ask first (a
//   CORS preflight, which this server never grants) before a page from another origin can send it (GraphRunRoutes.ts says the same).
// - The body is at most 1 KiB and exactly `{ "fileId", "contentId" }`: a `fileId` of at most 64 characters and a `contentId` of the form
//   `sha256:` and 64 lowercase hexadecimal digits. Anything else is `400`.
// - `202 { contentId, epoch, acknowledged }` when asked; `{ reason, message }` with the status of S2's table when not.
//
// Every answer says `Cache-Control: no-store` and carries `X-Operation-Id`. No answer or log line holds a path, a file name or note text.
// `ProcessingRoutes.ts` is not changed: this route is its own.
import { Cause, Effect, Layer, Schema, Stream } from "effect"
import { HttpRouter, HttpServerRequest, HttpServerResponse } from "effect/http"
import { randomUUID } from "node:crypto"
import { EnrichAgain, EnrichAgainRefused, traceRefused } from "./EnrichAgain.ts"
import * as LocalOnly from "./LocalOnly.ts"

/** The most a request body may hold: 1 KiB. */
export const maxBody = 1024
const maxFileId = 64

const isJson = (contentType: string | undefined) =>
  contentType !== undefined && contentType.split(";")[0]!.trim().toLowerCase() === "application/json"

class Bad extends Schema.TaggedError<Bad>()("EnrichAgainBadRequest", {
  status: Schema.Literals([400, 415]),
  reason: Schema.Literals(["malformed_body", "invalid_content_id", "unsupported_media_type"]),
  message: Schema.String
}) {}

const malformed = new Bad({
  status: 400,
  reason: "malformed_body",
  message: "Send the file and the version to enrich again: { fileId, contentId }, a fileId of up to 64 characters and nothing else, in at most 1 KiB."
})
const invalidContentId = new Bad({
  status: 400,
  reason: "invalid_content_id",
  message: "A content ID is sha256: and 64 lowercase hexadecimal digits."
})

const Body = Schema.Struct({
  fileId: Schema.String.check(Schema.isMaxLength(maxFileId)),
  contentId: Schema.String
})
// Strict: a field beyond the two is a malformed body.
const decodeBody = Schema.decodeUnknownEffect(Body)
const decodeJson = Schema.decodeUnknownEffect(Schema.fromJsonString(Schema.Unknown))
const isContentId = (value: string) => /^sha256:[0-9a-f]{64}$/.test(value)

export const EnrichAgainRoutes = HttpRouter.use(Effect.fnUntraced(function*(router) {
  const again = yield* EnrichAgain

  const reply = (operationId: string, body: unknown, status: number) =>
    HttpServerResponse.jsonUnsafe(body, { status, headers: { "cache-control": "no-store", "x-operation-id": operationId } })

  // The request's body, at most `maxBody` bytes: a longer one is read to its end and thrown away, because stopping early destroys the
  // connection and the caller would get no answer.
  const bodyOf = Effect.fnUntraced(function*() {
    const request = yield* HttpServerRequest.HttpServerRequest
    const chunks: Array<Uint8Array> = []
    let size = 0
    yield* Stream.runForEachWhile(request.stream, (chunk) =>
      Effect.sync(() => {
        size += chunk.length
        if (size <= maxBody) chunks.push(chunk)
        return true
      })).pipe(Effect.mapError(() => malformed))
    if (size > maxBody) return yield* malformed
    return new TextDecoder().decode(Buffer.concat(chunks))
  })

  yield* router.add("POST", "/processing/enrich-again", Effect.suspend(() => {
    const operationId = randomUUID()
    // What the refusal log may say of the body when it was read and fitted far enough.
    let fileId: string | undefined
    let contentId: string | undefined
    return Effect.gen(function*() {
      const request = yield* HttpServerRequest.HttpServerRequest
      if (!isJson(request.headers["content-type"])) {
        return yield* new Bad({
          status: 415,
          reason: "unsupported_media_type",
          message: "Send the request as JSON, with the content type application/json."
        })
      }
      const json = yield* decodeJson(yield* bodyOf()).pipe(Effect.mapError(() => malformed))
      // `onExcessProperty: "error"`: exactly the two fields.
      const body = yield* decodeBody(json, { onExcessProperty: "error" }).pipe(Effect.mapError(() => malformed))
      fileId = body.fileId
      if (!isContentId(body.contentId)) return yield* invalidContentId
      contentId = body.contentId
      const accepted = yield* again.ask("web", body.fileId, body.contentId)
      return reply(accepted.operationId, {
        contentId: accepted.contentId, epoch: accepted.epoch, acknowledged: accepted.acknowledged,
        ...(accepted.acknowledged ? {} : {
          message: "It was asked, and the service has not answered yet. The processing state will show it."
        })
      }, 202)
    }).pipe(
      Effect.catchTag("EnrichAgainBadRequest", (error: Bad) =>
        traceRefused(operationId, "web", fileId, contentId, error.reason, error.status).pipe(
          Effect.as(reply(operationId, { reason: error.reason, message: error.message }, error.status))
        )),
      // `ask` has logged its refusal; the answer carries its own operation.
      Effect.catchTag("EnrichAgainRefused", (error: EnrichAgainRefused) =>
        Effect.succeed(reply(error.operationId, { reason: error.reason, message: error.message, ...error.details }, error.status))),
      // A defect inside the server: 500, and nothing was started that this request did not already start.
      Effect.catchCauseIf(Cause.hasDies, (cause) =>
        traceRefused(operationId, "web", fileId, contentId, "internal_error", 500, {
          error_class: ((squashed) => squashed instanceof Error ? squashed.constructor.name : typeof squashed)(Cause.squash(cause))
        }).pipe(
          Effect.as(reply(operationId, { reason: "internal_error", message: "An error inside the server stopped the request." }, 500))
        ))
    )
  }))
})).pipe(Layer.provide(LocalOnly.layer))
