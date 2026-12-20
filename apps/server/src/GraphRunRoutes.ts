// The web app's door to the graph run (SPEC-069, amendment 32): `GET /graph/run` says whether the button is offered, the run in hand
// and the last finished run; `POST /graph/run` starts one run of the graph module for this instance.
//
// - Both are under `LocalOnly.layer` like every other route: the server listens on 127.0.0.1 and has no authentication to add. Where
//   `ALLOWED_HOST` names the owner's other devices, they reach this `POST` as they reach uploads and folder adds: the same trust, no wider.
// - `POST` needs `Content-Type: application/json`, else `415` and the body is not read. A JSON content type makes a browser ask first
//   (a CORS preflight, which this server never grants) before a page from another origin on this machine can send it: a simple
//   `text/plain` POST would not ask, and LocalOnly compares host names, not ports (SearchRoutes.ts says the same).
// - The body is `{}` and at most 1 KiB; any field, any other JSON, is `400`. The run's arguments come only from the server's own
//   configuration, never from the request.
// - `202 { operationId }` when started; `409 { reason }` when not (`already_running` with `operationId`, `host_shutdown`, or the
//   availability's reason).
//
// Every answer says `Cache-Control: no-store` and carries `X-Operation-Id` (the holder when busy) and `X-Request-Id` (this request). No answer holds a path, a key, a URL, a key reference, a
// note's text, a name, an alias, a quote or a proposal's name: only codes, counts, times and identifiers.
import { Effect, Layer, Schema, Stream } from "effect"
import { HttpRouter, HttpServerRequest, HttpServerResponse } from "effect/http"
import { randomUUID } from "node:crypto"
import { GraphRun, GraphRunRefused } from "./GraphRun.ts"
import * as LocalOnly from "./LocalOnly.ts"
import { pipelineTrace } from "./PipelineProcess.ts"

/** The most a request body may hold: 1 KiB. */
export const maxBody = 1024

class BadRequest extends Schema.TaggedError<BadRequest>()("GraphRunBadRequest", {
  status: Schema.Literals([400, 415]),
  message: Schema.String
}) {}

const isJson = (contentType: string | undefined) =>
  contentType !== undefined && contentType.split(";")[0]!.trim().toLowerCase() === "application/json"

// The body must be exactly an empty object: a field of any name, an array, a number or null is refused.
const decodeBody = Schema.decodeUnknownEffect(Schema.Record(Schema.String, Schema.Never))
const decodeJson = Schema.decodeUnknownEffect(Schema.fromJsonString(Schema.Unknown))

export const GraphRunRoutes = HttpRouter.use(Effect.fnUntraced(function*(router) {
  const graph = yield* GraphRun

  const reply = (operationId: string, body: unknown, status = 200, requestId = operationId) =>
    HttpServerResponse.jsonUnsafe(body, { status, headers: { "cache-control": "no-store", "x-operation-id": operationId, "x-request-id": requestId } })

  // The request's body, at most `maxBody` bytes: a longer one is read to its end and thrown away, as SearchRoutes.ts does, because
  // stopping early destroys the connection and the caller would get no answer.
  const bodyOf = Effect.fnUntraced(function*() {
    const request = yield* HttpServerRequest.HttpServerRequest
    const chunks: Array<Uint8Array> = []
    let size = 0
    yield* Stream.runForEachWhile(request.stream, (chunk) =>
      Effect.sync(() => {
        size += chunk.length
        if (size <= maxBody) chunks.push(chunk)
        return true
      })).pipe(Effect.mapError(() => new BadRequest({ status: 400, message: "The request body couldn't be read." })))
    if (size > maxBody) return yield* new BadRequest({ status: 400, message: "The request is too large: at most 1 KiB." })
    return new TextDecoder().decode(Buffer.concat(chunks))
  })

  yield* router.add("GET", "/graph/run", Effect.gen(function*() {
    const operationId = randomUUID()
    return reply(operationId, yield* graph.readStatus("http", operationId))
  }))

  yield* router.add("POST", "/graph/run", Effect.suspend(() => {
    const operationId = randomUUID()
    return Effect.gen(function*() {
      const request = yield* HttpServerRequest.HttpServerRequest
      if (!isJson(request.headers["content-type"])) {
        return yield* new BadRequest({ status: 415, message: "Send the request as JSON, with the content type application/json." })
      }
      const text = yield* bodyOf()
      const json = yield* decodeJson(text).pipe(Effect.mapError(() => new BadRequest({ status: 400, message: "The request body is not JSON." })))
      // Strict: the body is `{}`, and a field of any kind is a refusal.
      yield* decodeBody(json).pipe(
        Effect.mapError(() => new BadRequest({ status: 400, message: "The request body must be {}." }))
      )
      yield* graph.start(operationId)
      return reply(operationId, { operationId }, 202)
    }).pipe(
      Effect.catchTag("GraphRunBadRequest", (error) =>
        Effect.sync(() => {
          pipelineTrace("GraphRunRoutes", "GRAPH_RUN_REQUEST_REFUSED", { operation_id: operationId, trigger: "manual", status: error.status }, 9)
          return reply(operationId, { message: error.message, operationId }, error.status)
        })),
      Effect.catchTag("GraphRunRefused", (error: GraphRunRefused) =>
        Effect.succeed(reply(error.running ?? operationId, {
          reason: error.reason, ...(error.running === undefined ? {} : { operationId: error.running })
        }, 409, operationId)))
    )
  }))
})).pipe(Layer.provide(LocalOnly.layer))
