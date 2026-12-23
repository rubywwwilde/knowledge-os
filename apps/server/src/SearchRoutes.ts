// The web app's door to search (SPEC-066, DEC-066): `POST /notes/search` takes the request of the MCP tool `search` and
// answers what the tool answers, so the one contract (docs/mcp-schema.md, "Searching the notes") has two callers. The
// route holds no search logic: it checks the call, decodes the body with the tool's own input schema and calls the one
// search function of McpSearch.ts, which the tool calls too.
//
// - `Content-Type` must be `application/json` (parameters such as `charset` are fine), else `415` and the body is not
//   read. A JSON content type makes a browser ask first (a CORS preflight, which this server never grants) before a page
//   from another origin on this machine can send it: a simple `text/plain` POST would not ask, and LocalOnly, which
//   compares host names and not ports, lets it through. A program on this machine is inside the trust.
// - The body is at most 1 MiB of JSON and the tool's input exactly: an unknown field is refused, as the tool refuses it.
//   A refusal is `400` `{ message, operationId }`; the message names the field and never echoes the query.
// - An answer, the module ready or not, is `200` with the JSON of the tool's `structuredContent`. A file ID that names no
//   file is `400`, a module that could not answer `502`, each with the tool's message.
//
// `POST /notes/answer` (SPEC-091) is the same door for the MCP tool `answer`: the tool's input and, when the page shows a search, its
// `searchOperationId`, so the answer reuses that search's passages. Every state of an answer is `200` (the page reads `answer.state`);
// `400` and `502` are as for search. `GET /notes/answer` says whether an answer can be asked on this instance
// (`configured`, `not_configured`, `refused`, `starting`), which is what decides whether the page shows its answer block.
//
// Every answer says `Cache-Control: no-store` and carries `X-Operation-Id`. The route writes one event of its own,
// `SEARCH_REQUEST_REFUSED`, for a call it refuses before the search function; the search function writes the rest.
import { citationTrace, clientAttempt } from "./CitationTrace.ts"
import { CitationInput, makeCitation } from "./CitationPreview.ts"
import { Effect, Layer, Schema, SchemaAST, SchemaIssue, Stream } from "effect"
import { HttpRouter, HttpServerRequest, HttpServerResponse } from "effect/http"
import { randomUUID } from "node:crypto"
import * as LocalOnly from "./LocalOnly.ts"
import { Readback, refusedVersion, VersionInput } from "./KwizReadback.ts"
import { AnswerRequestBody, makeAnswer } from "./McpAnswer.ts"
import { makeSearch, SearchParameters } from "./McpSearch.ts"
import { Search } from "./Search.ts"
import { pipelineTrace, type TraceFields } from "./PipelineProcess.ts"

/** The most a request body may hold: 1 MiB. */
export const maxBody = 1024 * 1024

const Reason = Schema.Literals(["wrong_content_type", "body_too_large", "malformed_json", "invalid_request"])

// A request the route refuses before the search function: in the error channel, turned into the answer in one place.
class Refusal extends Schema.TaggedError<Refusal>()("Refusal", {
  reason: Reason,
  message: Schema.String,
  status: Schema.Literals([400, 415]),
  field: Schema.optionalKey(Schema.String),
  bytes: Schema.optionalKey(Schema.Int)
}) {}

const trace = (block: string, fields: TraceFields, importance: number) =>
  Effect.sync(() => pipelineTrace("SearchRoutes", block, fields, importance))

const isJson = (contentType: string | undefined) =>
  contentType !== undefined && contentType.split(";")[0]!.trim().toLowerCase() === "application/json"

const decodeJson = Schema.decodeUnknownEffect(Schema.fromJsonString(Schema.Unknown))
const decodeParameters = Schema.decodeUnknownEffect(SearchParameters)
const decodeAnswerBody = Schema.decodeUnknownEffect(AnswerRequestBody)

// What a refused body says, in words and without its values: only the fields and what was wrong with each.
const wrong = (leaf: SchemaIssue.Leaf) => {
  switch (leaf._tag) {
    case "MissingKey": return "is missing"
    case "UnexpectedKey": return "is not a field of the request"
    case "InvalidType": return "has the wrong type"
    default: return "is out of range or not allowed"
  }
}
const formatIssues = SchemaIssue.makeFormatterStandardSchemaV1({
  leafHook: wrong,
  checkHook: () => "is out of range or not allowed"
})
const place = (path: ReadonlyArray<PropertyKey | { readonly key: PropertyKey }> | undefined) =>
  (path ?? []).map((segment) => typeof segment === "object" ? segment.key : segment).reduce<string>((text, key) => typeof key === "number" ? `${text}[${key}]` : text === "" ? String(key) : `${text}.${String(key)}`, "")

// The fields a request has. Only these are written to the log: a key a caller made up may hold anything.
const knownFields = new Set([
  "query", "limit", "unitsPerNote", "versions", "filters", "searchOperationId",
  ...["kinds", "docTypes", "people", "organizations", "places", "tags", "fileIds", "contentIds"].map((name) => `filters.${name}`)
])
const loggedField = (field: string) => knownFields.has(field.replace(/\[\d+\]/gu, "")) ? field : "unknown"

const invalidRequest = (error: Schema.SchemaError, bytes: number) => {
  const issues = formatIssues(error.issue).issues
  const named = issues.map((issue) => ({ field: place(issue.path), what: issue.message }))
  const first = named.find((entry) => entry.field !== "")
  const sentence = named.length === 0
    ? "The request is not valid."
    : `The request is not valid: ${named.map((entry) => entry.field === "" ? `the request ${entry.what}` : `${entry.field} ${entry.what}`).join("; ")}.`
  return new Refusal({
    reason: "invalid_request",
    message: sentence,
    status: 400,
    bytes,
    ...(first === undefined ? {} : { field: loggedField(first.field) })
  })
}

// The route without the Lake copy and the search module, so tests and main.ts can provide them.
export const SearchRoutes = HttpRouter.use(Effect.fnUntraced(function*(router) {
  const searchFor = yield* makeSearch
  const readCitation = yield* makeCitation
  const answerFor = yield* makeAnswer
  const searchModule = yield* Search

  const reply = (operationId: string, body: unknown, status = 200) =>
    HttpServerResponse.jsonUnsafe(body, {
      status,
      headers: { "cache-control": "no-store", "x-operation-id": operationId }
    })

  const refused = (operationId: string, block = "SEARCH_REQUEST_REFUSED") => (error: Refusal) =>
    trace(block, {
      ...(block === "CITATION_REJECTED" ? { channel: "http" } : {}),
      operation_id: operationId,
      reason: error.reason,
      field: error.field,
      bytes: error.bytes
    }, 9).pipe(Effect.as(reply(operationId, { message: error.message, operationId }, error.status)))

  // The request's body, at most `maxBody` bytes: a longer one is read to its end and thrown away, as ProcessingRoutes.ts
  // does, because stopping early destroys the connection and the caller would get no answer.
  const bodyOf = Effect.fnUntraced(function*(): Effect.fn.Return<string, Refusal, HttpServerRequest.HttpServerRequest> {
    const request = yield* HttpServerRequest.HttpServerRequest
    const tooLarge = (bytes: number) => new Refusal({
      reason: "body_too_large", message: "The request is too large: at most 1 MiB.", status: 400, bytes
    })
    const declared = Number(request.headers["content-length"] ?? 0)
    if (declared > maxBody) return yield* tooLarge(declared)
    const chunks: Array<Uint8Array> = []
    let size = 0
    yield* Stream.runForEachWhile(request.stream, (chunk) =>
      Effect.sync(() => {
        size += chunk.length
        if (size <= maxBody) chunks.push(chunk)
        return true
      })).pipe(Effect.mapError(() => new Refusal({
        reason: "malformed_json", message: "The request body couldn't be read.", status: 400, bytes: size
      })))
    if (size > maxBody) return yield* tooLarge(size)
    return new TextDecoder().decode(Buffer.concat(chunks))
  })

  // One door for both: the body is checked as JSON of the right type and size, decoded strictly, and handed to `run`.
  const post = Effect.fnUntraced(function*<A>(
    operationId: string,
    decode: (json: unknown, bytes: number) => Effect.Effect<A, Refusal>,
    run: (input: A) => Effect.Effect<{ readonly _tag: "Success"; readonly success: unknown } | { readonly _tag: "Failure"; readonly failure: { readonly message: string; readonly kind: "request" | "module" | "missing"; readonly reason?: string } }>
  ) {
    const request = yield* HttpServerRequest.HttpServerRequest
    if (!isJson(request.headers["content-type"])) {
      return yield* new Refusal({
        reason: "wrong_content_type",
        message: "Send the request as JSON, with the content type application/json.",
        status: 415
      })
    }
    const text = yield* bodyOf()
    const bytes = Buffer.byteLength(text)
    const json = yield* decodeJson(text).pipe(Effect.mapError(() => new Refusal({
      reason: "malformed_json", message: "The request body is not JSON.", status: 400, bytes
    })))
    const input = yield* decode(json, bytes)
    const answered = yield* run(input)
    if (answered._tag === "Success") return reply(operationId, answered.success)
    const failure = answered.failure
    return reply(operationId, { message: failure.message, operationId, ...(failure.reason === undefined ? {} : { reason: failure.reason }) }, failure.kind === "request" ? 400 : failure.kind === "missing" ? 404 : 502)
  })

  // Strict, as the tool decodes its arguments: an unknown field, at any level, is a refusal.
  const strictly = { onExcessProperty: "error", errors: "all" } satisfies SchemaAST.ParseOptions
  const readback = yield* Readback
  if (readback) {
    const decode = Schema.decodeUnknownEffect(VersionInput)
    yield* router.add("POST", "/files/versions", Effect.suspend(() => {
      const operationId = randomUUID()
      return post(operationId,
        (json, bytes) => decode(json, strictly).pipe(Effect.mapError(error => invalidRequest(error, bytes))),
        input => readback.versions(input, operationId, "http").pipe(Effect.mapError(error => ({
          kind: "missing" as const, message: error.message
        })), Effect.result)
      ).pipe(Effect.catchTag("Refusal", () => Effect.sync(() => {
        refusedVersion(operationId, "http", "invalid_request")
        return reply(operationId, { operationId, message: "Invalid file version request." }, 400)
      })))
    }))
  }
  const search = (operationId: string) =>
    post(operationId,
      (json, bytes) => decodeParameters(json, strictly).pipe(Effect.mapError((error) => invalidRequest(error, bytes))),
      (input) => searchFor(operationId, input, "http").pipe(Effect.result))
  const answer = (operationId: string) =>
    post(operationId,
      (json, bytes) => decodeAnswerBody(json, strictly).pipe(Effect.mapError((error) => invalidRequest(error, bytes))),
      ({ searchOperationId, ...input }) => answerFor(operationId, input, "http", searchOperationId).pipe(Effect.result))

  yield* router.add(
    "POST",
    "/notes/search",
    Effect.suspend(() => {
      // The search function takes this ID as the call's own, so the answer's `operationId` and `X-Operation-Id` are one.
      const operationId = randomUUID()
      return search(operationId).pipe(Effect.catchTag("Refusal", refused(operationId)))
    })
  )

  yield* router.add(
    "POST",
    "/notes/answer",
    Effect.suspend(() => {
      const operationId = randomUUID()
      return answer(operationId).pipe(Effect.catchTag("Refusal", refused(operationId, "ANSWER_REQUEST_REFUSED")))
    })
  )

  yield* router.add("POST", "/notes/citation", Effect.gen(function*() {
    const operationId = randomUUID()
    const request = yield* HttpServerRequest.HttpServerRequest
    const fields = { operation_id: operationId, channel: "http", attempt: 1,
      client_attempt_id: clientAttempt(request.headers["x-citation-attempt"]) }
    citationTrace("CITATION_REQUESTED", fields)
    // Once decoded, the bound reader owns cancellation and can include its provenance.
    let reading = false
    return yield* post(operationId,
      (json, bytes) => Schema.decodeUnknownEffect(CitationInput)(json, strictly).pipe(Effect.mapError(() =>
        new Refusal({ reason: "invalid_request", message: "Invalid citation request.", status: 400, bytes }))),
      (input) => {
        reading = true
        return readCitation(operationId, input, "http").pipe(Effect.map((result) =>
          "preview" in result ? { _tag: "Success" as const, success: result } :
            { _tag: "Failure" as const, failure: { kind: "request" as const, message: result.message, reason: result.reason } }))
      }
    ).pipe(
      Effect.onInterrupt(() => Effect.sync(() => {
        if (!reading) citationTrace("CITATION_CANCELLED", { ...fields, reason: "cancelled" })
      })),
      Effect.catchTag("Refusal", refused(operationId, "CITATION_REJECTED"))
    )
  }))

  // Whether an answer can be asked here: the page shows its block only when this says `configured`.
  yield* router.add(
    "GET",
    "/notes/answer",
    Effect.gen(function*() {
      const operationId = randomUUID()
      const state = searchModule.answerStatus === undefined ? { state: "not_configured" } : yield* searchModule.answerStatus
      return reply(operationId, state)
    })
  )
})).pipe(Layer.provide(LocalOnly.layer))
