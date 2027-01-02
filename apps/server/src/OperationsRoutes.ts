// The web app's door to operations (SPEC-324, B1): `GET /operations/status`, `GET /operations/diagnostics` (one JSON download),
// `POST /operations/retry` with `{stage, reason}` ("Retry now", and "Renew these files" for what an older method made), `POST /operations/resume`
// with `{service}` ("Resume service") and `POST /operations/renewal/stop` with `{}` ("Stop after this file").
// Under `LocalOnly.layer` like every other route. A POST needs `application/json` and a body of at most 1 KiB with exactly its
// fields; the person pressing the button is the confirmation. The answers hold codes, counts, times and identifiers only.
//
// While access keys are on, the status answers without one too, since the updater asks it after an update, and then gives only what our own
// programs read of it (Access.ts).
import { Effect, Layer, Schema, Stream } from "effect"
import { HttpRouter, HttpServerRequest, HttpServerResponse } from "effect/http"
import { randomUUID } from "node:crypto"
import { CurrentAsker, isOpen } from "./Access.ts"
import * as LocalOnly from "./LocalOnly.ts"
import { makeOperations, OperationsRefused } from "./Operations.ts"

const maxBody = 1024
const Retry = Schema.Struct({
  stage: Schema.Literals(["convert", "describe", "index", "graph"]),
  reason: Schema.String.check(Schema.isPattern(/^[a-z][a-z0-9_]{0,63}$/u))
})
const Resume = Schema.Struct({ service: Schema.Literals(["pipeline", "search", "graph"]) })
const Nothing = Schema.Record(Schema.String, Schema.Never)
const decodeJson = Schema.decodeUnknownEffect(Schema.fromJsonString(Schema.Unknown))

export const OperationsRoutes = HttpRouter.use(Effect.fnUntraced(function*(router) {
  const operations = yield* makeOperations
  const reply = (operationId: string, body: unknown, status = 200, headers: Record<string, string> = {}) =>
    HttpServerResponse.jsonUnsafe(body, { status, headers: { "cache-control": "no-store", "x-operation-id": operationId, ...headers } })

  const body = Effect.gen(function*() {
    const request = yield* HttpServerRequest.HttpServerRequest
    const type = request.headers["content-type"]
    if (type === undefined || type.split(";")[0]!.trim().toLowerCase() !== "application/json") return { status: 415 as const }
    const chunks: Array<Uint8Array> = []
    let size = 0
    yield* Stream.runForEachWhile(request.stream, (chunk) => Effect.sync(() => {
      size += chunk.length
      if (size <= maxBody) chunks.push(chunk)
      return true
    })).pipe(Effect.orElseSucceed(() => undefined))
    if (size > maxBody) return { status: 400 as const }
    const json = yield* decodeJson(new TextDecoder().decode(Buffer.concat(chunks))).pipe(Effect.option)
    return json._tag === "Some" ? { status: 200 as const, json: json.value } : { status: 400 as const }
  })

  const refusal = (operationId: string) => (error: OperationsRefused) =>
    Effect.succeed(reply(operationId, { reason: error.reason, operationId }, error.reason === "busy" ? 409 : 422))

  yield* router.add("GET", "/operations/status", Effect.suspend(() => {
    const operationId = randomUUID()
    return Effect.gen(function*() {
      const status = yield* operations.status(operationId, "http")
      if (isOpen(yield* CurrentAsker)) return reply(operationId, status)
      const { clients, release, services, workspace } = status
      return reply(operationId, { operationId, workspace, release, services, clients })
    })
  }))
  yield* router.add("GET", "/operations/diagnostics", Effect.suspend(() => {
    const operationId = randomUUID()
    return operations.diagnostics(operationId, "http").pipe(Effect.map(({ text }) => HttpServerResponse.text(text, {
      status: 200, contentType: "application/json",
      headers: { "cache-control": "no-store", "x-operation-id": operationId, "content-disposition": "attachment; filename=\"diagnostics.json\"" }
    })))
  }))
  yield* router.add("POST", "/operations/retry", Effect.suspend(() => {
    const operationId = randomUUID()
    return Effect.gen(function*() {
      const read = yield* body
      if (read.status !== 200) return reply(operationId, { reason: "invalid_input", operationId }, read.status)
      const input = yield* Schema.decodeUnknownEffect(Retry)(read.json, { onExcessProperty: "error" }).pipe(Effect.option)
      if (input._tag === "None") return reply(operationId, { reason: "invalid_input", operationId }, 400)
      const done = yield* operations.retry(input.value.stage, input.value.reason, operationId, "http", "pressed")
      return reply(operationId, done, 202)
    }).pipe(Effect.catchTag("OperationsRefused", refusal(operationId)))
  }))
  yield* router.add("POST", "/operations/resume", Effect.suspend(() => {
    const operationId = randomUUID()
    return Effect.gen(function*() {
      const read = yield* body
      if (read.status !== 200) return reply(operationId, { reason: "invalid_input", operationId }, read.status)
      const input = yield* Schema.decodeUnknownEffect(Resume)(read.json, { onExcessProperty: "error" }).pipe(Effect.option)
      if (input._tag === "None") return reply(operationId, { reason: "invalid_input", operationId }, 400)
      const done = yield* operations.resume(input.value.service, operationId, "http", "pressed")
      return reply(operationId, done, 202)
    }).pipe(Effect.catchTag("OperationsRefused", refusal(operationId)))
  }))
  yield* router.add("POST", "/operations/renewal/stop", Effect.suspend(() => {
    const operationId = randomUUID()
    return Effect.gen(function*() {
      const read = yield* body
      if (read.status !== 200) return reply(operationId, { reason: "invalid_input", operationId }, read.status)
      const input = yield* Schema.decodeUnknownEffect(Nothing)(read.json).pipe(Effect.option)
      if (input._tag === "None") return reply(operationId, { reason: "invalid_input", operationId }, 400)
      return reply(operationId, yield* operations.stopRenewal(operationId), 202)
    }).pipe(Effect.catchTag("OperationsRefused", refusal(operationId)))
  }))
})).pipe(Layer.provide(LocalOnly.layer))
