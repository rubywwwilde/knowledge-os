// The two routes the web app asks about the pipeline's work, on a fake pipeline view: the answers
// and their statuses, the asked order, the 60-second rule on a test clock, and the log events.
// The routes are built with the view and nothing else (no Lake, no store, no data directory), so
// they have nothing to write to; the last test shows the view is all they read.
import { NodeHttpServer, NodeServices } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { Files, Folders, Objects } from "@knowledge-os/lake/operations"
import { Clock, ConfigProvider, Context, Effect, FileSystem, Layer, type Scope } from "effect"
import { HttpRouter, HttpServer } from "effect/http"
import { createServer } from "node:http"
import { TestClock } from "effect/testing"
import { vi } from "vitest"
import {
  type Availability,
  InvalidRequest,
  NoteUnavailable,
  type NoteRead,
  PipelineView,
  type VersionView
} from "./PipelineView.ts"
import { memory, ProcessingRoutes } from "./ProcessingRoutes.ts"
import { freshHistory, serverCopy } from "./testing.ts"

const digest = (letter: string) => letter.repeat(64)
const idOf = (letter: string) => `sha256:${digest(letter)}`

// What the fake pipeline says; a test changes it between requests.
type Fake = {
  availability: Availability
  views: Record<string, VersionView["handOff"] | VersionView>
  note: (contentId: string) => Effect.Effect<NoteRead, NoteUnavailable>
  asked: Array<unknown>
}

const given: VersionView["handOff"] = { kind: "given" }
const unknown = { known: false } as const

const fake = (): Fake => ({
  availability: { state: "ready" },
  views: {},
  note: () => Effect.succeed({ found: false }),
  asked: []
})

// The server's copy of the Lake the route reads for the trash (`GET /notes` only), empty unless a test fills it.
const lakeCopy = Effect.gen(function*() {
  const fs = yield* FileSystem.FileSystem
  return yield* serverCopy(yield* freshHistory, yield* fs.makeTempDirectoryScoped(), yield* Effect.scope)
})

// The route on the fake, with a test clock; asks as the web app does. The log lines the route
// wrote during a call are returned with its answer.
// `env` is the configuration the server reads, given explicitly so the shell's own ALLOWED_HOST can't change a test.
const served = Effect.fnUntraced(function*(pipeline: Fake, env: Record<string, string> = {}) {
  const clock = yield* TestClock.make()
  const copy = yield* lakeCopy
  // The status reads of the view (SPEC-031) are not this route's: `Layer.mock` leaves them unimplemented.
  const view = Layer.mock(PipelineView)({
    availability: Effect.sync(() => pipeline.availability),
    states: (versions) =>
      Effect.sync(() => {
        pipeline.asked.push(versions)
        return {
          availability: pipeline.availability,
          versions: versions.map((version): VersionView => {
            const set = pipeline.views[version.contentId]
            return set === undefined
              ? { contentId: version.contentId, handOff: { kind: "unknown_version" } }
              : "handOff" in set ? set : { contentId: version.contentId, handOff: set }
          })
        }
      }),
    note: (contentId) => pipeline.note(contentId)
  })
  const { handler } = yield* Effect.acquireRelease(
    Effect.sync(() =>
      HttpRouter.toWebHandler(
        ProcessingRoutes.pipe(Layer.provide([
          Layer.succeedContext(copy.context),
          view,
          Layer.succeed(Clock.Clock, clock),
          ConfigProvider.layer(ConfigProvider.fromUnknown(env)),
          NodeHttpServer.layerHttpServices
        ])),
        { disableLogger: true }
      )
    ),
    (web) => Effect.promise(() => web.dispose())
  )
  const call = (
    address: string,
    init: { body?: unknown; raw?: string; headers?: Record<string, string> } = {}
  ) =>
    Effect.promise(async () => {
      const lines: Array<Record<string, any>> = []
      const spy = vi.spyOn(process.stderr, "write").mockImplementation((chunk: string | Uint8Array) => {
        for (const line of String(chunk).split("\n")) {
          if (line === "") continue
          try {
            const record = JSON.parse(line)
            if (record.function === "ProcessingRoutes") lines.push(record)
          } catch {
            // Not one of ours.
          }
        }
        return true
      })
      try {
        const post = init.body !== undefined || init.raw !== undefined
        const response = await handler(
          new Request(`http://127.0.0.1${address}`, {
            method: post ? "POST" : "GET",
            headers: { host: "127.0.0.1:8100", "content-type": "application/json", ...init.headers },
            ...(post ? { body: init.raw ?? JSON.stringify(init.body) } : {})
          })
        )
        const json: any = await response.json().catch(() => undefined)
        return { status: response.status, json, headers: response.headers, lines }
      } finally {
        spy.mockRestore()
      }
    })
  const states = (...letters: Array<string>) => call("/processing", {
    body: { versions: letters.map((letter) => ({ fileId: `file-${letter}`, contentId: idOf(letter) })) }
  })
  return { call, states, clock, copy }
})

// A POST to the route on a real server, its body sent in chunks, so without a Content-Length. Returns the
// answer and the log lines written meanwhile.
const postInChunks = async (port: number, chunks: Array<string>) => {
  const lines: Array<Record<string, any>> = []
  const spy = vi.spyOn(process.stderr, "write").mockImplementation((chunk: string | Uint8Array) => {
    for (const line of String(chunk).split("\n")) {
      try {
        const record = JSON.parse(line)
        if (record.function === "ProcessingRoutes") lines.push(record)
      } catch {
        // Not one of ours.
      }
    }
    return true
  })
  try {
    const encoder = new TextEncoder()
    const response = await fetch(`http://127.0.0.1:${port}/processing`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: new ReadableStream({
        start(controller) {
          for (const chunk of chunks) controller.enqueue(encoder.encode(chunk))
          controller.close()
        }
      }),
      duplex: "half"
    } as RequestInit)
    return { status: response.status, json: await response.json().catch(() => undefined) as any, lines }
  } finally {
    spy.mockRestore()
  }
}

const live = <A, E>(effect: Effect.Effect<A, E, FileSystem.FileSystem | Scope.Scope>) =>
  effect.pipe(Effect.scoped, Effect.provide(NodeServices.layer))

describe("POST /processing", () => {
  it.live("answers each asked version in the asked order, and says it keeps nothing", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      pipeline.views[idOf("a")] = { kind: "not_handed_over", reason: "not_a_candidate" }
      pipeline.views[idOf("b")] = { kind: "held", where: "intake" }
      pipeline.views[idOf("c")] = { kind: "dropped", reason: "overflow" }
      const { states } = yield* served(pipeline)
      const answer = yield* states("c", "a", "b", "e")
      assert.strictEqual(answer.status, 200)
      assert.strictEqual(answer.headers.get("cache-control"), "no-store")
      assert.match(answer.headers.get("x-operation-id") ?? "", /^[0-9a-f-]{36}$/)
      assert.deepStrictEqual(answer.json.pipeline, { state: "ready" })
      assert.deepStrictEqual(
        answer.json.versions.map((v: any) => [v.contentId, v.state, v.why]),
        [
          [idOf("c"), "not_handed_over", "overflow"],
          [idOf("a"), "not_supported", "not_a_candidate"],
          [idOf("b"), "queued", "host_queue"],
          [idOf("e"), "unavailable", "server_behind"]
        ]
      )
    })))

  it.live("gives a file that isn't in a watched folder its own state, not final, apart from a kind not read", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      pipeline.views[idOf("a")] = { kind: "not_handed_over", reason: "not_watched" }
      pipeline.views[idOf("b")] = { kind: "not_handed_over", reason: "not_a_candidate" }
      const { states } = yield* served(pipeline)
      const answer = yield* states("a", "b")
      assert.deepStrictEqual(
        answer.json.versions.map((v: any) => [v.state, v.why, v.final]),
        [["not_watched", "not_watched", false], ["not_supported", "not_a_candidate", true]]
      )
      const read = answer.lines.find((line) => line.block === "PROCESSING_READ")
      assert.deepStrictEqual([read?.not_watched, read?.not_supported], [1, 1])
      assert.deepStrictEqual(
        answer.lines.filter((line) => line.block === "PROCESSING_CHANGED").map((line) => line.to),
        ["not_watched", "not_supported"]
      )
    })))

  it.live("answers 200 for a pipeline that is down, with its state, not a 5xx", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      pipeline.availability = { state: "down", reason: "startup_timeout" }
      pipeline.views[idOf("a")] = given
      const { states } = yield* served(pipeline)
      const answer = yield* states("a")
      assert.strictEqual(answer.status, 200)
      assert.deepStrictEqual(answer.json.pipeline, { state: "down", reason: "startup_timeout" })
      assert.strictEqual(answer.json.versions[0].why, "pipeline_down")
    })))

  it.live("refuses what isn't a list of 1 to 200 versions with sha256 content IDs, in words, and logs why", () =>
    live(Effect.gen(function*() {
      const { call } = yield* served(fake())
      const version = (contentId: string) => ({ fileId: "f", contentId })
      const cases: Array<[unknown, string]> = [
        [{ versions: [] }, "malformed_body"],
        [{ versions: "x" }, "malformed_body"],
        [{ nothing: true }, "malformed_body"],
        [{ versions: Array.from({ length: 201 }, () => version(idOf("a"))) }, "too_many_versions"],
        [{ versions: [version(idOf("a")), version("sha256:abc")] }, "invalid_content_id"],
        [{ versions: [version(`sha256:${"A".repeat(64)}`)] }, "invalid_content_id"],
        [{ versions: [{ fileId: "f".repeat(65), contentId: idOf("a") }] }, "malformed_body"],
        [{ versions: [{ fileId: "f".repeat(64), contentId: idOf("a") }, { fileId: "f".repeat(300_000), contentId: idOf("a") }] }, "body_too_large"]
      ]
      for (const [body, reason] of cases) {
        const answer = yield* call("/processing", { body })
        assert.strictEqual(answer.status, 400)
        assert.strictEqual(typeof answer.json.message, "string")
        assert.deepStrictEqual(Object.keys(answer.json), ["message"])
        assert.strictEqual(answer.headers.get("cache-control"), "no-store")
        assert.deepStrictEqual(answer.lines.map((line) => [line.block, line.reason, line.route]), [
          ["REQUEST_REFUSED", reason, "POST /processing"]
        ])
      }
      const notJson = yield* call("/processing", { raw: "{nope" })
      assert.strictEqual(notJson.status, 400)
      assert.strictEqual(notJson.lines[0]?.reason, "malformed_body")
      // 200 versions are fine.
      const most = yield* call("/processing", {
        body: { versions: Array.from({ length: 200 }, () => version(idOf("a"))) }
      })
      assert.strictEqual(most.status, 200)
    })))

  it.live("refuses a chunked body over the limit, sent without Content-Length, on a real server", () =>
    live(Effect.gen(function*() {
      const view = Layer.mock(PipelineView)({
        availability: Effect.succeed({ state: "ready" }),
        states: (versions) => Effect.succeed({
          availability: { state: "ready" },
          versions: versions.map((version): VersionView => ({ contentId: version.contentId, handOff: given }))
        }),
        note: () => Effect.succeed({ found: false })
      })
      const copy = yield* lakeCopy
      const context = yield* Layer.build(
        HttpRouter.serve(ProcessingRoutes, { disableLogger: true }).pipe(
          Layer.provide([
            Layer.succeedContext(copy.context),
            view,
            ConfigProvider.layer(ConfigProvider.fromUnknown({}))
          ]),
          Layer.provideMerge(NodeHttpServer.layer(createServer, { host: "127.0.0.1", port: 0 }))
        )
      )
      const { address } = Context.get(context, HttpServer.HttpServer)
      const port = Number(new URL(HttpServer.formatAddress(address)).port)
      const send = (chunks: Array<string>) => Effect.promise(() => postInChunks(port, chunks))
      const big = yield* send(["{\"versions\":[", ...Array.from({ length: 40 }, () => " ".repeat(2_000)), "]}"])
      assert.strictEqual(big.status, 400)
      assert.deepStrictEqual(Object.keys(big.json), ["message"])
      assert.deepStrictEqual(big.lines.map((line) => [line.block, line.reason]), [["REQUEST_REFUSED", "body_too_large"]])
      // A small chunked body is served.
      const small = yield* send([`{"versions":[{"fileId":"f","contentId":"${idOf("a")}"}`, "]}"])
      assert.strictEqual(small.status, 200)
      assert.strictEqual(small.json.versions.length, 1)
    })))

  it.live("refuses a request from another site or host, as the other routes do", () =>
    live(Effect.gen(function*() {
      const { call } = yield* served(fake())
      const body = { versions: [{ fileId: "f", contentId: idOf("a") }] }
      assert.strictEqual((yield* call("/processing", { body, headers: { origin: "https://example.com" } })).status, 403)
      assert.strictEqual((yield* call("/processing", { body, headers: { host: "example.com" } })).status, 403)
      assert.strictEqual((yield* call(`/notes/${idOf("a")}`, { headers: { origin: "https://example.com" } })).status, 403)
      assert.strictEqual((yield* call(`/notes/${idOf("a")}`, { headers: { host: "example.com" } })).status, 403)
      assert.strictEqual((yield* call("/processing", { body })).status, 200)
    })))

  it.live("serves a request addressed to ALLOWED_HOST, and refuses another foreign host", () =>
    live(Effect.gen(function*() {
      const host = "knowledge.example"
      const pipeline = fake()
      pipeline.note = () => Effect.succeed({
        found: true, epoch: 1, final: true, sha256: "c".repeat(64), markdown: "n", describe: { state: "done" }
      })
      const { call } = yield* served(pipeline, { ALLOWED_HOST: host })
      const body = { versions: [{ fileId: "f", contentId: idOf("a") }] }
      const remote = { host, origin: `https://${host}` }
      assert.strictEqual((yield* call("/processing", { body, headers: remote })).status, 200)
      assert.strictEqual((yield* call(`/notes/${idOf("a")}`, { headers: remote })).status, 200)
      const other = { host: "other.example", origin: "https://other.example" }
      assert.strictEqual((yield* call("/processing", { body, headers: other })).status, 403)
      assert.strictEqual((yield* call(`/notes/${idOf("a")}`, { headers: other })).status, 403)
      assert.strictEqual((yield* call("/processing", { body, headers: { host, origin: "https://other.example" } })).status, 403)
      // Still served on this machine.
      assert.strictEqual((yield* call("/processing", { body })).status, 200)
      // Without ALLOWED_HOST the name is foreign.
      const { call: plain } = yield* served(pipeline)
      assert.strictEqual((yield* plain("/processing", { body, headers: remote })).status, 403)
    })))

  it.live("keeps a given version the service doesn't know as queued for 60 seconds from the first answer, then not handed over", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      pipeline.views[idOf("a")] = { contentId: idOf("a"), handOff: given, service: unknown }
      const { states, clock } = yield* served(pipeline)
      const first = yield* states("a")
      assert.deepStrictEqual([first.json.versions[0].state, first.json.versions[0].why], ["queued", "not_handed_yet"])
      // The page asks every 10 s or so: its asks keep the mark alive (it ends after 30 s without one).
      for (const gap of ["25 seconds", "25 seconds", "9 seconds"] as const) {
        yield* clock.adjust(gap)
        assert.strictEqual((yield* states("a")).json.versions[0].state, "queued")
      }
      yield* clock.adjust("1 second")
      const late = yield* states("a")
      assert.deepStrictEqual([late.json.versions[0].state, late.json.versions[0].why], ["not_handed_over", "not_handed_yet"])
      const changed = late.lines.find((line) => line.block === "PROCESSING_CHANGED")
      assert.deepStrictEqual(
        [changed?.from, changed?.to, changed?.why],
        ["queued", "not_handed_over", "not_handed_yet"]
      )
      // The service takes it in: the clock of the first answer is forgotten.
      pipeline.views[idOf("a")] = {
        contentId: idOf("a"),
        handOff: given,
        service: {
          known: true, itemId: "i", epoch: 1, kind: "text", final: false, state: "waiting", stage: "convert",
          reason: "", convert: { state: "waiting" }, describe: { state: "waiting" }, note: null, running: "convert"
        }
      }
      const running = (yield* states("a")).json.versions[0]
      assert.deepStrictEqual([running.state, running.running], ["converting", true])
      pipeline.views[idOf("a")] = { contentId: idOf("a"), handOff: given, service: unknown }
      assert.strictEqual((yield* states("a")).json.versions[0].state, "queued")
    })))

  it.live("logs a change of state once, the availability when it changes, and every read with its counts", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      pipeline.views[idOf("a")] = { kind: "held", where: "intake" }
      pipeline.views[idOf("b")] = { kind: "not_handed_over", reason: "not_a_candidate" }
      const { states } = yield* served(pipeline)
      const one = yield* states("a", "b")
      const blocks = one.lines.map((line) => line.block)
      assert.deepStrictEqual(blocks, ["PIPELINE_SEEN", "PROCESSING_CHANGED", "PROCESSING_CHANGED", "PROCESSING_READ"])
      const operation = one.headers.get("x-operation-id")
      assert.isTrue(one.lines.every((line) => line.operation_id === operation))
      assert.deepStrictEqual(
        [one.lines[0]!.from, one.lines[0]!.to, one.lines[0]!.importance],
        ["none", "ready", 9]
      )
      assert.deepStrictEqual(
        [one.lines[1]!.digest, one.lines[1]!.from, one.lines[1]!.to, one.lines[1]!.why, one.lines[1]!.running, one.lines[1]!.importance],
        [digest("a"), "none", "queued", "host_queue", false, 8]
      )
      const read = one.lines[3]!
      assert.deepStrictEqual(
        [read.versions, read.pipeline, read.queued, read.not_supported, read.ready, read.importance],
        [2, "ready", 1, 1, 0, 6]
      )
      assert.isNumber(read.elapsed_ms)

      // The same again: only the read is logged.
      const two = yield* states("a", "b")
      assert.deepStrictEqual(two.lines.map((line) => line.block), ["PROCESSING_READ"])

      // The pipeline goes down: its change is logged once, and the held version's state follows.
      pipeline.availability = { state: "down", reason: "startup_timeout" }
      const three = yield* states("a", "b")
      assert.deepStrictEqual(three.lines.map((line) => line.block), ["PIPELINE_SEEN", "PROCESSING_CHANGED", "PROCESSING_READ"])
      assert.deepStrictEqual(
        [three.lines[0]!.from, three.lines[0]!.to, three.lines[0]!.reason],
        ["ready", "down", "startup_timeout"]
      )
      assert.deepStrictEqual(
        [three.lines[1]!.from, three.lines[1]!.to, three.lines[1]!.why],
        ["queued", "unavailable", "pipeline_down"]
      )
    })))

  it.live("keeps two files with the same bytes apart: separate states, separate 60-second marks, no change logged on an unchanged poll", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      // The same bytes in two files.
      pipeline.views[idOf("a")] = { contentId: idOf("a"), handOff: given, service: unknown }
      const { call, clock } = yield* served(pipeline)
      const ask = (...files: Array<[string, string]>) =>
        call("/processing", { body: { versions: files.map(([fileId, letter]) => ({ fileId, contentId: idOf(letter) })) } })
      const first = yield* ask(["one", "a"], ["two", "a"])
      const changes = first.lines.filter((line) => line.block === "PROCESSING_CHANGED")
      assert.deepStrictEqual(changes.map((line) => [line.file_id, line.digest, line.from, line.to]), [
        ["one", digest("a"), "none", "queued"],
        ["two", digest("a"), "none", "queued"]
      ])
      yield* clock.adjust("20 seconds")
      // Only file one is asked meanwhile.
      yield* ask(["one", "a"])
      yield* clock.adjust("20 seconds")
      yield* ask(["one", "a"])
      yield* clock.adjust("21 seconds")
      const late = yield* ask(["one", "a"], ["two", "a"])
      // One's mark began at 0 s and was kept by polls inside 30 s of each other; two was last asked at 0 s: its mark is stale.
      assert.deepStrictEqual(late.json.versions.map((v: any) => v.state), ["not_handed_over", "queued"])
      // Unchanged polls log no change, though both files are asked together.
      const again = yield* ask(["one", "a"], ["two", "a"])
      assert.deepStrictEqual(again.lines.map((line) => line.block), ["PROCESSING_READ"])
    })))

  it.live("starts afresh a version asked again after the mark has gone stale", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      pipeline.views[idOf("a")] = { contentId: idOf("a"), handOff: given, service: unknown }
      const { states, clock } = yield* served(pipeline)
      assert.strictEqual((yield* states("a")).json.versions[0].state, "queued")
      yield* clock.adjust("1 hour")
      // Asked again an hour later: the first answer starts its 60 seconds again.
      assert.strictEqual((yield* states("a")).json.versions[0].state, "queued")
      yield* clock.adjust("29 seconds")
      assert.strictEqual((yield* states("a")).json.versions[0].state, "queued")
      yield* clock.adjust("29 seconds")
      assert.strictEqual((yield* states("a")).json.versions[0].state, "queued")
      yield* clock.adjust("29 seconds")
      assert.strictEqual((yield* states("a")).json.versions[0].state, "not_handed_over")
    })))

  it.live("logs a state it doesn't know at importance 10, with the states it saw", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      pipeline.views[idOf("a")] = {
        contentId: idOf("a"),
        handOff: given,
        service: {
          known: true, itemId: "i", epoch: 1, kind: "text", final: true, state: "done", stage: "describe", reason: "",
          convert: { state: "done" }, describe: { state: "unsupported" }, note: null, running: null
        }
      }
      const { states } = yield* served(pipeline)
      const answer = yield* states("a")
      assert.deepStrictEqual([answer.json.versions[0].state, answer.json.versions[0].why], ["unavailable", "unexpected_state"])
      const unexpected = answer.lines.find((line) => line.block === "STATE_UNEXPECTED")
      assert.deepStrictEqual(
        [unexpected?.digest, unexpected?.convert_state, unexpected?.describe_state, unexpected?.final, unexpected?.importance],
        [digest("a"), "done", "unsupported", true, 10]
      )
    })))

  it.live("logs a given version with no answer from the service at importance 10, once", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      pipeline.views[idOf("a")] = given
      const { states } = yield* served(pipeline)
      const first = yield* states("a")
      assert.deepStrictEqual([first.json.versions[0].state, first.json.versions[0].why], ["unavailable", "unexpected_state"])
      const unexpected = first.lines.filter((line) => line.block === "STATE_UNEXPECTED")
      assert.strictEqual(unexpected.length, 1)
      assert.deepStrictEqual(
        [unexpected[0]!.digest, unexpected[0]!.hand_off, unexpected[0]!.importance, unexpected[0]!.operation_id],
        [digest("a"), "given", 10, first.headers.get("x-operation-id")]
      )
      for (const key of ["convert_state", "describe_state", "final"]) assert.notProperty(unexpected[0]!, key)
      const second = yield* states("a")
      assert.deepStrictEqual(second.lines.map((line) => line.block), ["PROCESSING_READ"])
    })))

  it.live("answers 400 when the pipeline view itself refuses the list", () =>
    live(Effect.gen(function*() {
      const copy = yield* lakeCopy
      const refusing = yield* Effect.acquireRelease(
        Effect.sync(() =>
          HttpRouter.toWebHandler(
            ProcessingRoutes.pipe(Layer.provide([
              Layer.succeedContext(copy.context),
              Layer.mock(PipelineView)({
                availability: Effect.succeed({ state: "ready" }),
                states: () => Effect.fail(new InvalidRequest({ reason: "invalid_content_id", index: 0 })),
                note: () => Effect.succeed({ found: false })
              }),
              NodeHttpServer.layerHttpServices
            ])),
            { disableLogger: true }
          )
        ),
        (web) => Effect.promise(() => web.dispose())
      )
      const quiet = vi.spyOn(process.stderr, "write").mockImplementation(() => true)
      const response = yield* Effect.promise(() =>
        refusing.handler(new Request("http://127.0.0.1/processing", {
          method: "POST",
          headers: { host: "127.0.0.1:8100", "content-type": "application/json" },
          body: JSON.stringify({ versions: [{ fileId: "f", contentId: idOf("a") }] })
        }))
      )
      quiet.mockRestore()
      assert.strictEqual(response.status, 400)
      const refused: any = yield* Effect.promise(() => response.json())
      assert.strictEqual(typeof refused.message, "string")
    })))
})

const noteText = "---\nsha256: x\n---\nA note with <b>x</b> and é.\n"

describe("GET /notes/<content ID>", () => {
  it.live("serves the note with the state it belongs to, and logs what was served", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      pipeline.note = (contentId) =>
        Effect.succeed(contentId === idOf("a")
          ? { found: true, epoch: 2, final: true, sha256: "c".repeat(64), markdown: noteText, describe: { state: "done" } }
          : { found: true, epoch: 1, final: false, sha256: "d".repeat(64), markdown: "base", describe: { state: "waiting" } })
      const { call } = yield* served(pipeline)
      const answer = yield* call(`/notes/${idOf("a")}`)
      assert.strictEqual(answer.status, 200)
      assert.strictEqual(answer.headers.get("cache-control"), "no-store")
      assert.deepStrictEqual(answer.json, {
        contentId: idOf("a"),
        epoch: 2,
        final: true,
        sha256: "c".repeat(64),
        markdown: noteText,
        processing: {
          contentId: idOf("a"), state: "ready", final: true, note: true, noteSha256: "c".repeat(64)
        }
      })
      assert.deepStrictEqual(answer.lines.map((line) => line.block), ["NOTE_SERVED"])
      const served_ = answer.lines[0]!
      assert.deepStrictEqual(
        [served_.operation_id, served_.digest, served_.epoch, served_.note_sha256, served_.bytes, served_.state, served_.importance],
        [answer.headers.get("x-operation-id"), digest("a"), 2, "c".repeat(64), new TextEncoder().encode(noteText).length, "ready", 8]
      )
      // The log never carries the note's text.
      assert.notInclude(JSON.stringify(answer.lines), "A note with")
      const base = yield* call(`/notes/${idOf("b")}`)
      assert.deepStrictEqual([base.json.processing.state, base.json.processing.running], ["enriching", undefined])
    })))

  it.live("serves the note from before while the file is read again", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      pipeline.note = () => Effect.succeed({ found: false, previous: { epoch: 2, sha256: "c".repeat(64), markdown: noteText } })
      const { call } = yield* served(pipeline)
      const answer = yield* call(`/notes/${idOf("a")}`)
      assert.deepStrictEqual([answer.status, answer.json], [200,
        { contentId: idOf("a"), epoch: 2, final: false, sha256: "c".repeat(64), markdown: noteText, previous: true }])
      assert.deepStrictEqual(answer.lines.map((line) => [line.block, line.epoch, line.state]), [["NOTE_SERVED", 2, "converting"]])
    })))

  it.live("answers 404 for a content whose every holding file is in the trash, without reading the note, and serves it again after the restore (SPEC-094 AC-4)", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      const reads: Array<string> = []
      pipeline.note = (contentId) => {
        reads.push(contentId)
        return Effect.succeed({ found: true, epoch: 1, final: true, sha256: "c".repeat(64), markdown: "A note.", describe: { state: "done" } })
      }
      const { call, copy } = yield* served(pipeline)
      const folder = yield* copy.run(Folders.record({ name: "Library" }))
      const record = (contentId: string, path: string) =>
        copy.run(Files.record({
          placement: { folderId: folder.id, path },
          version: { contentId, size: 10, modifiedAt: "2026-11-30T09:00:00Z" }
        }))
      const a = yield* record(idOf("a"), "a.md")
      const b1 = yield* record(idOf("b"), "b1.md")
      yield* record(idOf("b"), "b2.md")
      yield* copy.run(Objects.trash({ id: a.id }))
      yield* copy.run(Objects.trash({ id: b1.id }))
      const trashed = yield* call(`/notes/${idOf("a")}`)
      assert.strictEqual(trashed.status, 404)
      assert.match(trashed.json.message, /trash/)
      assert.deepStrictEqual(Object.keys(trashed.json), ["message"])
      assert.strictEqual(trashed.headers.get("cache-control"), "no-store")
      assert.strictEqual(trashed.headers.get("x-operation-id"), trashed.lines[0]?.operation_id)
      assert.deepStrictEqual(
        trashed.lines.map((line) => [line.block, line.reason, line.status, line.importance]),
        [["NOTE_ABSENT", "file_trashed", 404, 9]]
      )
      assert.deepStrictEqual(reads, [])
      // A content a file outside the trash holds is served.
      const shared = yield* call(`/notes/${idOf("b")}`)
      assert.strictEqual(shared.status, 200)
      assert.deepStrictEqual(reads, [idOf("b")])
      // Restored, the same note.
      yield* copy.run(Objects.restore({ id: a.id }))
      const restored = yield* call(`/notes/${idOf("a")}`)
      assert.strictEqual(restored.status, 200)
      assert.strictEqual(restored.json.markdown, "A note.")
    })))

  it.live("answers 404 when there is no note yet", () =>
    live(Effect.gen(function*() {
      const { call } = yield* served(fake())
      const answer = yield* call(`/notes/${idOf("a")}`)
      assert.strictEqual(answer.status, 404)
      assert.deepStrictEqual(answer.json, { message: "The pipeline has no note for this version yet." })
      assert.deepStrictEqual(
        [answer.lines[0]?.block, answer.lines[0]?.reason, answer.lines[0]?.status, answer.lines[0]?.importance],
        ["NOTE_ABSENT", "no_note", 404, 9]
      )
    })))

  it.live("answers 400 for what isn't a content ID", () =>
    live(Effect.gen(function*() {
      const { call } = yield* served(fake())
      for (const address of ["/notes/abc", `/notes/sha256:${"A".repeat(64)}`, "/notes/sha256:12"]) {
        const answer = yield* call(address)
        assert.strictEqual(answer.status, 400)
        assert.deepStrictEqual(Object.keys(answer.json), ["message"])
        assert.deepStrictEqual(
          [answer.lines[0]?.block, answer.lines[0]?.reason, answer.lines[0]?.route],
          ["REQUEST_REFUSED", "invalid_content_id", "GET /notes"]
        )
      }
    })))

  it.live("answers 503 with the availability when the pipeline isn't ready or the read can be tried again", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      const { call } = yield* served(pipeline)
      pipeline.note = () => Effect.fail(new NoteUnavailable({
        reason: "pipeline_unavailable", retryable: true, availability: { state: "starting" }
      }))
      const starting = yield* call(`/notes/${idOf("a")}`)
      assert.strictEqual(starting.status, 503)
      assert.deepStrictEqual(starting.json.pipeline, { state: "starting" })
      assert.strictEqual(typeof starting.json.message, "string")
      assert.deepStrictEqual(
        starting.lines.filter((line) => line.block === "NOTE_ABSENT").map((line) => [line.reason, line.status]),
        [["pipeline_unavailable", 503]]
      )
      // A retryable failure without an availability: the route asks the view for it.
      pipeline.note = () => Effect.fail(new NoteUnavailable({ reason: "request_timeout", retryable: true }))
      const timeout = yield* call(`/notes/${idOf("a")}`)
      assert.strictEqual(timeout.status, 503)
      assert.deepStrictEqual(timeout.json.pipeline, { state: "ready" })
    })))

  it.live("asks for a corrected app restart after automatic conversion starts have stopped", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      const { call } = yield* served(pipeline)
      const reason = "conversion_restart_required_worker_binding"
      pipeline.note = () => Effect.fail(new NoteUnavailable({
        reason: "pipeline_unavailable", retryable: true, availability: { state: "down", reason }
      }))
      const stopped = yield* call(`/notes/${idOf("a")}`)
      assert.strictEqual(stopped.status, 503)
      assert.deepStrictEqual(stopped.json.pipeline, { state: "down", reason })
      assert.include(String(stopped.json.message), "Resume service")
      assert.notInclude(String(stopped.json.message), "restart the app")
      assert.notInclude(String(stopped.json.message), "again shortly")
    })))

  it.live("answers 502 without the code for a failure that won't pass, and logs the code", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      const { call } = yield* served(pipeline)
      for (const failure of [
        new NoteUnavailable({ reason: "invalid_response", retryable: false }),
        new NoteUnavailable({ reason: "note_digest_mismatch", retryable: false }),
        new NoteUnavailable({ reason: "note_digest_mismatch", retryable: true })
      ]) {
        pipeline.note = () => Effect.fail(failure)
        const answer = yield* call(`/notes/${idOf("a")}`)
        assert.strictEqual(answer.status, 502)
        assert.deepStrictEqual(Object.keys(answer.json), ["message"])
        assert.notInclude(answer.json.message, failure.reason)
        assert.deepStrictEqual(
          [answer.lines[0]?.block, answer.lines[0]?.reason, answer.lines[0]?.retryable, answer.lines[0]?.importance],
          ["NOTE_FAILED", failure.reason, failure.retryable, 10]
        )
      }
    })))
})

describe("What the route remembers", () => {
  it("keeps the newest contents up to its bound and forgets the oldest", () => {
    const remembers = memory(3)
    for (const letter of ["a", "b", "c"]) remembers.set(letter, { state: "queued", at: 0, firstUnhandedAt: undefined })
    remembers.set("a", { state: "ready", at: 0, firstUnhandedAt: undefined })
    remembers.set("d", { state: "queued", at: 0, firstUnhandedAt: undefined })
    assert.strictEqual(remembers.size(), 3)
    assert.isUndefined(remembers.get("b"))
    assert.strictEqual(remembers.get("a")?.state, "ready")
  })

  it.live("reads only the pipeline view: the routes build from it alone, so there is no Lake or store to write to", () =>
    live(Effect.gen(function*() {
      const pipeline = fake()
      pipeline.views[idOf("a")] = given
      const { states, call } = yield* served(pipeline)
      // Everything the route needs came from `Layer.mock(PipelineView)(…)`, the clock and the HTTP
      // services: a write to the Lake would have no service to run on.
      for (let count = 0; count < 20; count++) yield* states("a")
      yield* call(`/notes/${idOf("a")}`)
      assert.strictEqual(pipeline.asked.length, 20)
    })))
})
