// The web app's door to the owner's inbox of proposed types (SPEC-101): the inbox's view with the quotes of its entries, the count of pending
// entries for the sidebar, one entry, a decision, the price of applying the open release, and the apply itself. The inbox is the graph module's;
// `GraphInbox` asks it, and the apply runs through `GraphRun`'s one slot beside the "Update graph" press.
//
// - Every route is under `LocalOnly.layer` like every other: the server listens on 127.0.0.1 and has no accounts. A `POST` needs
//   `Content-Type: application/json` (else `415`; a JSON content type makes a browser ask first, which this server never grants, so a page
//   from another origin on this machine cannot send it) and a body of at most 4 KiB (else `400`). A body that does not fit its shape exactly
//   (an unknown field, a field of another action, a wrong type, a text too long) is `400 { message, field }`. `by`, who decides, is the
//   server's: a request that carries it is refused.
// - Only `POST /graph/types/apply` can spend money, and only for the way `backfill`. No `GET` starts a run.
// - Every answer says `Cache-Control: no-store` and carries `X-Operation-Id`. Names, definitions and quotes are in the answers (the owner's own
//   page) and in no log line.
import { Effect, Layer, Schema, Stream } from "effect"
import { HttpRouter, HttpServerRequest, HttpServerResponse } from "effect/http"
import { randomUUID } from "node:crypto"
import { type Action, type ApplyInput, entryIdPattern, GraphInbox, GraphInboxFailed, GraphInboxRefused, pageBy } from "./GraphInbox.ts"
import * as LocalOnly from "./LocalOnly.ts"
import { pipelineTrace } from "./PipelineProcess.ts"

/** The most a request body may hold: 4 KiB. */
export const maxBody = 4096

class BadRequest extends Schema.TaggedError<BadRequest>()("GraphInboxBadRequest", {
  status: Schema.Literals([400, 415]),
  message: Schema.String,
  field: Schema.optionalKey(Schema.String)
}) {}

const isJson = (contentType: string | undefined) =>
  contentType !== undefined && contentType.split(";")[0]!.trim().toLowerCase() === "application/json"

const decodeJson = Schema.decodeUnknownEffect(Schema.fromJsonString(Schema.Unknown))

// ---- The bodies, judged by hand: a refusal names the field --------------------------------------------------------------

const entryId = entryIdPattern
const target = /^(?:P-\d{4,}|[a-z][a-z0-9_.]{0,63})$/
const digest = /^[0-9a-f]{64}$/

const actions = ["accept", "merge", "defer", "reject", "reopen"] as const
const fieldsOf: Record<Action, ReadonlyArray<string>> = {
  accept: ["entry", "action", "basis", "name", "definition"],
  merge: ["entry", "action", "basis", "into"],
  defer: ["entry", "action", "basis"],
  reject: ["entry", "action", "basis"],
  reopen: ["entry", "action", "basis"]
}

const refuse = (field: string, message: string) => new BadRequest({ status: 400, message, field })

const isPlain = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value)

const text = (value: unknown, field: string, min: number, max: number) =>
  typeof value === "string" && [...value].length >= min && [...value].length <= max
    ? Effect.succeed(value)
    : Effect.fail(refuse(field, `${field} must be a text of ${min} to ${max} characters.`))

/** The decision the body asks for, or the field that is wrong. */
export const decisionOf = Effect.fnUntraced(function*(body: unknown) {
  if (!isPlain(body)) return yield* refuse("body", "The request body must be a JSON object.")
  const action = body["action"]
  if (!(actions as ReadonlyArray<unknown>).includes(action)) {
    return yield* refuse("action", "action must be accept, merge, defer, reject or reopen.")
  }
  const allowed = fieldsOf[action as Action]
  for (const key of Object.keys(body)) {
    if (!allowed.includes(key)) return yield* refuse(key, key === "by" ? "who decides is the server's, not the request's." : `${key} is not a field of ${action as string}.`)
  }
  if (typeof body["entry"] !== "string" || !entryId.test(body["entry"])) return yield* refuse("entry", "entry must be an entry ID such as P-0001.")
  const basis = body["basis"]
  if (basis !== undefined && (typeof basis !== "string" || [...basis].length > 200)) return yield* refuse("basis", "basis must be a text of at most 200 characters.")
  const name = body["name"] === undefined ? undefined : yield* text(body["name"], "name", 1, 200)
  const definition = body["definition"] === undefined ? undefined : yield* text(body["definition"], "definition", 1, 400)
  let into: string | undefined
  if (action === "merge") {
    if (typeof body["into"] !== "string" || !target.test(body["into"])) return yield* refuse("into", "into must be a registry key or an entry ID.")
    into = body["into"]
  }
  return {
    entry: body["entry"], action: action as Action,
    ...(basis === undefined ? {} : { basis: basis as string }),
    ...(name === undefined ? {} : { name }), ...(definition === undefined ? {} : { definition }), ...(into === undefined ? {} : { into })
  }
})

const applyFields = ["preview", "way", "maxCalls", "basis"]

/** The apply the body asks for, or the field that is wrong. */
export const applyOf = Effect.fnUntraced(function*(body: unknown) {
  if (!isPlain(body)) return yield* refuse("body", "The request body must be a JSON object.")
  for (const key of Object.keys(body)) {
    if (!applyFields.includes(key)) return yield* refuse(key, key === "by" ? "who decides is the server's, not the request's." : `${key} is not a field of the apply.`)
  }
  if (typeof body["preview"] !== "string" || !digest.test(body["preview"])) return yield* refuse("preview", "preview must be the 64-digit digest the price view gave.")
  const way = body["way"]
  if (way !== "no_backfill" && way !== "backfill") return yield* refuse("way", "way must be no_backfill or backfill.")
  const maxCalls = body["maxCalls"]
  if (way === "no_backfill" && maxCalls !== undefined) return yield* refuse("maxCalls", "maxCalls goes with the way backfill only.")
  if (way === "backfill" && (typeof maxCalls !== "number" || !Number.isInteger(maxCalls) || maxCalls < 1 || maxCalls > 1_000_000)) {
    return yield* refuse("maxCalls", "The way backfill needs maxCalls, a whole number from 1.")
  }
  const basis = body["basis"]
  if (basis !== undefined && (typeof basis !== "string" || [...basis].length > 200)) return yield* refuse("basis", "basis must be a text of at most 200 characters.")
  return {
    preview: body["preview"], way,
    ...(maxCalls === undefined ? {} : { maxCalls: maxCalls as number }),
    ...(basis === undefined ? {} : { basis: basis as string })
  } satisfies ApplyInput
})

// ---- The routes ----------------------------------------------------------------------------------------------------------

export const GraphInboxRoutes = HttpRouter.use(Effect.fnUntraced(function*(router) {
  const inbox = yield* GraphInbox

  const reply = (operationId: string, body: unknown, status = 200) =>
    HttpServerResponse.jsonUnsafe(body, { status, headers: { "cache-control": "no-store", "x-operation-id": operationId } })

  // The body, at most `maxBody` bytes: a longer one is read to its end and thrown away, because stopping early destroys the connection and
  // the caller would get no answer (GraphRunRoutes.ts does the same).
  const bodyOf = Effect.fnUntraced(function*() {
    const request = yield* HttpServerRequest.HttpServerRequest
    if (!isJson(request.headers["content-type"])) {
      return yield* new BadRequest({ status: 415, message: "Send the request as JSON, with the content type application/json." })
    }
    const chunks: Array<Uint8Array> = []
    let size = 0
    yield* Stream.runForEachWhile(request.stream, (chunk) =>
      Effect.sync(() => {
        size += chunk.length
        if (size <= maxBody) chunks.push(chunk)
        return true
      })).pipe(Effect.mapError(() => refuse("body", "The request body couldn't be read.")))
    if (size > maxBody) return yield* refuse("body", "The request is too large: at most 4 KiB.")
    const decoded = yield* decodeJson(new TextDecoder().decode(Buffer.concat(chunks))).pipe(
      Effect.mapError(() => refuse("body", "The request body is not JSON."))
    )
    return decoded
  })

  // The same answers for every route: a refused request, the module's silence, a refusal of the call.
  const answered = <A, R>(operationId: string, effect: Effect.Effect<A, GraphInboxFailed | GraphInboxRefused | BadRequest, R>, ok: (value: A) => HttpServerResponse.HttpServerResponse) =>
    effect.pipe(
      Effect.map(ok),
      Effect.catchIf((error): error is BadRequest => error instanceof BadRequest, (error) =>
        Effect.sync(() => {
          pipelineTrace("GraphInboxRoutes", "GRAPH_INBOX_REQUEST_REFUSED", { operation_id: operationId, status: error.status, field: error.field ?? "-" }, 9)
          return reply(operationId, { message: error.message, ...(error.field === undefined ? {} : { field: error.field }) }, error.status)
        })),
      Effect.catchIf((error): error is GraphInboxFailed => error instanceof GraphInboxFailed, (error) =>
        Effect.succeed(reply(operationId, { reason: error.reason }, 502))),
      Effect.catchIf((error): error is GraphInboxRefused => error instanceof GraphInboxRefused, (error) =>
        // `X-Operation-Id` is this request's own (its events are logged under it); the body names the run in hand.
        Effect.succeed(reply(operationId, { reason: error.reason, ...(error.operationId === undefined ? {} : { operationId: error.operationId }) }, 409))),
    )

  yield* router.add("GET", "/graph/inbox", Effect.suspend(() => {
    const operationId = randomUUID()
    return answered(operationId, inbox.view(operationId), (view) => reply(operationId, view))
  }))

  yield* router.add("GET", "/graph/inbox/summary", Effect.suspend(() => {
    const operationId = randomUUID()
    return answered(operationId, inbox.summary(operationId), (summary) => reply(operationId, summary))
  }))

  yield* router.add("GET", "/graph/inbox/entries/:entry", Effect.suspend(() => {
    const operationId = randomUUID()
    return answered(operationId, Effect.gen(function*() {
      const { entry } = yield* HttpRouter.params
      // A name that is no entry ID is no entry: the child is not asked.
      if (entry === undefined || !entryId.test(entry)) return { missing: true as const, entry: entry ?? "" }
      const found = yield* inbox.entry(operationId, entry)
      return "missing" in found ? { missing: true as const, entry } : found
    }), (found) => "missing" in found ? reply(operationId, { reason: "entry_unknown", entry: found.entry }, 404) : reply(operationId, found))
  }))

  yield* router.add("POST", "/graph/inbox/decision", Effect.suspend(() => {
    const operationId = randomUUID()
    return answered(operationId, Effect.gen(function*() {
      const decision = yield* decisionOf(yield* bodyOf())
      return yield* inbox.decide(operationId, decision, pageBy, "web")
    }), (result) => result.ok
      ? reply(operationId, {
        entry: result.entry, status: result.status, openRelease: result.openRelease,
        ...(result.summaryStale === true ? { summaryStale: true } : {})
      })
      : reply(operationId, result.refusal, 409))
  }))

  yield* router.add("GET", "/graph/types/preview", Effect.suspend(() => {
    const operationId = randomUUID()
    return answered(operationId, inbox.preview(operationId, "web"), (view) => reply(operationId, view))
  }))

  yield* router.add("POST", "/graph/types/apply", Effect.suspend(() => {
    const operationId = randomUUID()
    return answered(operationId, Effect.gen(function*() {
      const input = yield* applyOf(yield* bodyOf())
      yield* inbox.apply(operationId, input, pageBy, "web")
    }), () => reply(operationId, { operationId }, 202))
  }))
})).pipe(Layer.provide(LocalOnly.layer))
