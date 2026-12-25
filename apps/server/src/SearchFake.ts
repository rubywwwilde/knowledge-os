// A stand-in for the search child, for tests (kos-search/1, apps/search/docs/child-interface.md): an HTTP server in the
// test's own process that keeps what it is sent, and a tiny program the supervisor starts in its place, which only
// reports the server's address as its own and stays. A test reads what the child "has" from the server's maps and
// ends the program, as a crash would, to see the supervisor start another.
import { Effect } from "effect"
import { createHash } from "node:crypto"
import { createServer, type IncomingMessage, type ServerResponse } from "node:http"
import { mkdirSync, writeFileSync } from "node:fs"
import { join } from "node:path"
import type { AddressInfo } from "node:net"
import type { SearchApi } from "./Search.ts"

export interface FakeNote {
  noteContentId: string
  epoch: number
  markdown: string
  publication?: { publisher_id: string; seq: number }
  metadataSha256?: string
  metadataRefusal?: { offered_sha256: string; reader_version: number; reason: string }
}

export interface FakeRequest {
  readonly method: string
  readonly path: string
  readonly operationId: string | undefined
  readonly authorization: string | undefined
  readonly body: any
}

export interface FakeChild {
  readonly origin: string
  /** The notes the child "indexes", by content ID. */
  readonly notes: Map<string, FakeNote>
  /** The holders it has, by content ID. */
  readonly holders: Map<string, Array<string>>
  /** The contents the child holds marked in the trash (`in_trash: true` of `PUT /v1/holders`), kept beside the holders. */
  readonly trashMarks: Set<string>
  readonly requests: Array<FakeRequest>
  /** What the stand-in program said of itself when it started: its process ID and the names of its environment. */
  readonly hellos: Array<{ pid: number; environment: Array<string>; values: Record<string, string> }>
  /** A status to answer instead of success for the next requests of that path (a test sets and clears it). */
  readonly fail: Map<string, number>
  /** How many passages of a content have no vector, and the vector job's state: what `GET /v1/notes?content_id=` adds. */
  readonly without: Map<string, number>
  vectorState: string
  /** Milliseconds the child waits before it answers `GET /v1/notes?content_id=`; a test sets and clears it. */
  oneDelay: number
  refuseFullMetadata: boolean
  /** What `POST /v1/search` answers; the default has no notes. */
  search: (body: any) => { status: number; json: unknown }
  /** What `POST /v1/answer` answers (SPEC-105); the default is the route this fake never had: 404. */
  answer: (body: any) => { status: number; json: unknown }
  readonly close: () => Promise<void>
}

const sha = (text: string) => createHash("sha256").update(text, "utf8").digest("hex")

const bodyOf = (request: IncomingMessage) =>
  new Promise<string>((resolve) => {
    const chunks: Array<Buffer> = []
    request.on("data", (chunk: Buffer) => chunks.push(chunk))
    request.on("end", () => resolve(Buffer.concat(chunks).toString("utf8")))
  })

const send = (response: ServerResponse, status: number, json: unknown) => {
  response.statusCode = status
  response.setHeader("content-type", "application/json")
  response.end(JSON.stringify(json))
}

export const startFakeChild = async (maxNoteRequestBytes?: number): Promise<FakeChild> => {
  const notes = new Map<string, FakeNote>()
  const holders = new Map<string, Array<string>>()
  const trashMarks = new Set<string>()
  const requests: Array<FakeRequest> = []
  const hellos: FakeChild["hellos"] = []
  const fail = new Map<string, number>()
  const without = new Map<string, number>()
  const fake: FakeChild = {
    origin: "",
    notes, holders, trashMarks, requests, hellos, fail, without, vectorState: "ready", oneDelay: 0, refuseFullMetadata: false,
    search: () => ({
      status: 200,
      json: {
        engines: { words: "used", exact: "no_terms", vectors: "not_configured", reranker: "not_configured" },
        index: { notes: notes.size, units: notes.size, pendingVectors: 0 },
        notes: []
      }
    }),
    answer: () => ({ status: 404, json: { error: "not_found" } }),
    close: () => new Promise<void>((resolve) => server.close(() => resolve()))
  }
  const server = createServer(async (request, response) => {
    const url = new URL(request.url ?? "/", "http://127.0.0.1")
    const text = await bodyOf(request)
    const body = text === "" ? undefined : JSON.parse(text)
    if (url.pathname === "/__hello") {
      hellos.push(body)
      return send(response, 200, {})
    }
    const authorization = request.headers.authorization
    const operationId = request.headers["x-operation-id"]
    requests.push({
      method: request.method ?? "", path: url.pathname + url.search,
      operationId: typeof operationId === "string" ? operationId : undefined, authorization, body
    })
    if (authorization === undefined || !/^Bearer .{16,}$/.test(authorization)) return send(response, 401, { error: "unauthorized" })
    const failure = fail.get(url.pathname)
    if (failure !== undefined) return send(response, failure, { error: failure === 503 ? "stopping" : "unexpected" })

    if (request.method === "GET" && url.pathname === "/v1/status") {
      return send(response, 200, {
        contract: "kos-search/1", started_at: "2026-11-30T10:00:00.000Z", index_version: 1, cut_version: 1,
        ...(maxNoteRequestBytes === undefined ? {} : { capabilities: {
          ordered_publication: true, fragment_metadata_versions: [1], max_note_request_bytes: maxNoteRequestBytes, reader_version: 1
        } }),
        index: { notes: notes.size, units: notes.size, cards: 0, pending_vectors: 0 },
        vectors: { state: "not_configured" }, reranker: { state: "not_configured" }
      })
    }
    if (request.method === "GET" && url.pathname === "/v1/notes") {
      const after = url.searchParams.get("after")
      const limit = Number(url.searchParams.get("limit") ?? 500)
      const one = url.searchParams.get("content_id")
      const ids = [...notes.keys()].sort().filter((id) => one === null ? after === null || id > after : id === one)
      const page = ids.slice(0, limit)
      if (one !== null && fake.oneDelay > 0) await new Promise((done) => setTimeout(done, fake.oneDelay))
      return send(response, 200, {
        ...(one === null ? {} : { vectors: { state: fake.vectorState } }),
        notes: page.map((id) => {
          const note = notes.get(id)!
          return { content_id: id, note_content_id: note.noteContentId, epoch: note.epoch,
            ...(one === null ? {} : { without_vector: without.get(id) ?? 0 }),
            publication: note.publication, fragment_metadata_sha256: note.metadataSha256, fragment_metadata_refusal: note.metadataRefusal }
        }),
        next: ids.length > limit ? page.at(-1)! : null
      })
    }
    const noteRoute = /^\/v1\/notes\/(.+)$/.exec(url.pathname)
    if (noteRoute !== null) {
      const contentId = decodeURIComponent(noteRoute[1]!)
      if (request.method === "PUT") {
        if (maxNoteRequestBytes !== undefined && (Buffer.byteLength(text) > maxNoteRequestBytes ||
            fake.refuseFullMetadata && body.fragment_metadata?.json !== undefined)) {
          return send(response, 413, { error: "request_too_large" })
        }
        if (`sha256:${sha(body.markdown)}` !== body.note_content_id) return send(response, 409, { error: "note_digest_mismatch" })
        const before = notes.get(contentId)
        // As the real module: a lower number is `stale` and changes nothing; an equal number with another text is a conflict.
        const oldSeq = before?.publication?.seq
        if (body.publication !== undefined && oldSeq !== undefined && body.publication.publisher_id === before!.publication!.publisher_id) {
          if (body.publication.seq === oldSeq && before!.noteContentId !== body.note_content_id) return send(response, 409, { error: "publication_conflict" })
          if (body.publication.seq < oldSeq) {
            return send(response, 200, { outcome: "unchanged", replaced: false, reader: "fallback", reader_refusal: null, units: 1, cards: 0, publication_outcome: "stale" })
          }
        }
        const outcome = before === undefined || before.noteContentId !== body.note_content_id
          ? "indexed"
          : before.epoch === body.epoch ? "unchanged" : "epoch_updated"
        const offer = body.fragment_metadata
        const metadata = offer === undefined ? undefined : offer.omitted === "too_large"
          ? { outcome: "refused", reason: "metadata_request_too_large", offered_sha256: offer.sha256 }
          : { outcome: "accepted", offered_sha256: offer.sha256, accepted_sha256: offer.sha256 }
        const beforeSame = before?.noteContentId === body.note_content_id ? before : undefined
        notes.set(contentId, { noteContentId: body.note_content_id, epoch: body.epoch, markdown: body.markdown,
          ...(body.publication === undefined ? {} : { publication: body.publication }),
          ...(metadata?.outcome === "accepted" ? { metadataSha256: offer.sha256 }
            : beforeSame?.metadataSha256 === undefined ? {} : { metadataSha256: beforeSame.metadataSha256 }),
          ...(metadata?.outcome === "refused" ? { metadataRefusal: { offered_sha256: offer.sha256,
            reason: "metadata_request_too_large", reader_version: 1 } } : {})
        })
        return send(response, 200, {
          outcome, replaced: before !== undefined && outcome === "indexed", reader: "fallback", reader_refusal: null, units: 1, cards: 0,
          ...(body.publication === undefined ? {} : { publication_outcome: "applied", metadata })
        })
      }
      if (request.method === "DELETE") {
        const had = notes.delete(contentId)
        return send(response, 200, { outcome: had ? "removed" : "absent", units: had ? 1 : 0 })
      }
    }
    if (request.method === "PUT" && url.pathname === "/v1/holders") {
      for (const entry of body.contents) {
        if (entry.in_trash === true) trashMarks.add(entry.content_id)
        else trashMarks.delete(entry.content_id)
        if (entry.file_ids.length === 0) holders.delete(entry.content_id)
        else holders.set(entry.content_id, entry.file_ids)
      }
      return send(response, 200, { updated: body.contents.length })
    }
    if (request.method === "POST" && url.pathname === "/v1/search") {
      const answer = fake.search(body)
      return send(response, answer.status, answer.json)
    }
    if (request.method === "POST" && url.pathname === "/v1/answer") {
      const answer = fake.answer(body)
      return send(response, answer.status, answer.json)
    }
    return send(response, 404, { error: "not_found" })
  })
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve))
  ;(fake as { origin: string }).origin = `http://127.0.0.1:${(server.address() as AddressInfo).port}`
  return fake
}

// The program the supervisor starts as `kos-search serve`: it tells the fake who it is and what it was given, says it is
// ready at the fake's address, and stays until it is killed.
const stub = `
const origin = process.argv[2]
const names = Object.keys(process.env).sort()
await fetch(origin + "/__hello", {
  method: "POST", headers: { "content-type": "application/json" },
  body: JSON.stringify({ pid: process.pid, environment: names, values: Object.fromEntries(names.map((name) => [name, process.env[name]])) })
})
process.stdout.write(JSON.stringify({ ready: true, url: origin, pid: process.pid, contract: "kos-search/1" }) + "\\n")
setInterval(() => {}, 1 << 30)
`

/** Writes the stand-in program into `directory`; its path. */
export const writeStub = (directory: string) => {
  mkdirSync(directory, { recursive: true })
  const path = join(directory, "serve.mjs")
  writeFileSync(path, stub)
  return path
}

/** A search module that is ready and holds nothing: what the MCP endpoint's tests give where search is not their subject. */
export const idleSearch: SearchApi = {
  state: Effect.succeed({ state: "ready" }),
  progress: Effect.succeed({ notes: 0, units: 0, pendingVectors: 0, pendingNotes: 0, complete: true }),
  query: () => Effect.succeed({
    engines: { words: "used", exact: "no_terms", vectors: "not_configured", reranker: "not_configured" },
    index: { notes: 0, units: 0, pendingVectors: 0 },
    notes: []
  }),
  // The answer job is not configured: what a test that does not ask for an answer gets.
  answer: (operationId) => Effect.succeed({
    operationId, searchOperationId: operationId, searchReused: false,
    answer: {
      state: "not_configured", reason: "answer_not_configured", statements: [], missing: null, removed: 0, removedMeaning: 0,
      meaningCheck: {
        state: "not_run", version: "c6", checkable: 0, supported: 0, overstated: 0, contradicted: 0, unsupported: 0, unchecked: 0,
        missingVerdict: null, recited: 0, citesDropped: 0
      },
      missingOutcome: "none", missingScope: false,
      graph: { state: "not_read", seeds: { named: 0, owner: false, passages: 0 }, objectsVisited: 0, facts: [] },
      passages: [], passagesWithheld: 0, model: null
    }
  }),
  answerStatus: Effect.succeed({ state: "not_configured" })
}
