// The files an older method made are renewed one at a time, after everything else, when a person asks, and what is left is always known.
// The pipeline is a stand-in with the rules the worker has: a renewed file is no longer older, a failed one stands under a new epoch.
import { assert, describe, it } from "@effect/vitest"
import { Effect, Result, type Scope } from "effect"
import { existsSync, mkdtempSync, rmSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import type { OlderReply } from "./PipelineResult.ts"
import { makeRenewal, type RenewalDeps, renewalGroupOf, RenewalRefused } from "./Renewal.ts"

type Older = OlderReply["files"][number]
const sha = (number: number) => String(number).padStart(64, "0")
const id = (number: number) => `sha256:${sha(number)}`
const older = (number: number, over: Partial<Older> = {}): Older => ({ sha256: sha(number), epoch: number, older: "convert", step: "full", ...over })

const until = (check: () => boolean) => Effect.gen(function*() {
  for (let i = 0; !check(); i += 1) {
    if (i > 1000) return assert.fail("not reached")
    yield* Effect.sleep(5)
  }
})

/** A worker with these older files. `fails` ends the renewal of a file with a code; `refuses` does not take the start at all. */
const makeWorld = (files: ReadonlyArray<Older>) => {
  const directory = mkdtempSync(join(tmpdir(), "renewal-"))
  const state = {
    files: [...files], head: 100, idle: true, ready: true, held: false, paused: false, readable: true, asked: 0,
    gone: new Set<string>(), started: [] as Array<readonly [string, "full" | "describe"]>,
    fails: new Map<string, string>(), refuses: new Map<string, { reason: string; retryable: boolean }>(), hold: false
  }
  const deps: RenewalDeps = {
    older: (whenIdle) => Effect.gen(function*() {
      state.asked += 1
      if (!state.readable) return yield* new RenewalRefused({ reason: "not_available" })
      return { files: whenIdle && !state.idle ? [] : [...state.files], head: state.head, idle: state.idle }
    }),
    here: (contentId) => !state.gone.has(contentId),
    ready: () => state.ready,
    held: () => state.held,
    paused: () => state.paused,
    notDescribed: () => Effect.succeed(undefined),
    reprocess: (contentId, step) => Effect.suspend(() => {
      const refusal = state.refuses.get(contentId)
      if (refusal !== undefined) return Effect.fail(refusal)
      state.started.push([contentId, step])
      state.head += 1
      const digest = contentId.slice(7)
      const before = state.files.find((file) => file.sha256 === digest)
      state.files = state.files.filter((file) => file.sha256 !== digest)
      const failed = state.fails.get(contentId)
      if (failed !== undefined && before !== undefined) state.files.push({ ...before, epoch: state.head, failed })
      if (state.hold) state.idle = false
      return Effect.void
    }),
    marker: join(directory, "renewal.json"), pollMs: 5, trace: () => {}
  }
  return { state, deps, directory }
}
type World = ReturnType<typeof makeWorld>
const inWorld = (files: ReadonlyArray<Older>, body: (world: World) => Effect.Effect<void, RenewalRefused, Scope.Scope>) => {
  const made = makeWorld(files)
  return Effect.scoped(body(made)).pipe(Effect.ensuring(Effect.sync(() => rmSync(made.directory, { recursive: true, force: true }))))
}

describe("The renewal of what an older method made", () => {
  it.live("counts the files that are here and by what is older, and starts nothing by itself", () =>
    inWorld([older(1), older(2, { recording: true }), older(3, { older: "describe", recording: true, step: "describe" }), older(4, { older: "describe", pages: true }),
      older(5), older(6, { recording: true, refused: "weights_missing", refused_part: "speech" }), older(7, { refused: "model_not_configured", refused_part: "pages" }),
      older(8, { refused: "model_not_configured", refused_part: "description" }), older(9, { refused: "model_not_configured", refused_part: "pages" })], ({ state, deps }) => Effect.gen(function*() {
      state.gone.add(id(5))
      const renewal = yield* makeRenewal(deps)
      yield* Effect.sleep(50)
      assert.deepStrictEqual(yield* renewal.state, { running: false, files: 4, read: 2, described: 2, describedOnly: 1, recordings: 1, pages: 1,
        notNow: [{ part: "speech", reason: "weights_missing", count: 1 }, { part: "pages", reason: "model_not_configured", count: 2 },
          { part: "description", reason: "model_not_configured", count: 1 }], notRenewed: {}, waiting: null, ended: null })
      assert.deepStrictEqual([state.started, existsSync(deps.marker)], [[], false])
    })))

  it.live("one press renews each file once by its own step, one at a time, and a second press is refused", () =>
    inWorld([older(1), older(2, { older: "describe", step: "describe", recording: true }), older(3)], ({ state, deps }) => Effect.gen(function*() {
      const renewal = yield* makeRenewal(deps)
      state.hold = true
      assert.strictEqual(yield* renewal.start("op"), 3)
      assert.strictEqual((yield* Effect.result(renewal.start("op")))._tag, "Failure")
      yield* until(() => state.started.length === 1)
      yield* Effect.sleep(50)
      assert.deepStrictEqual([state.started.length, (yield* renewal.state)!.files, (yield* renewal.state)!.running], [1, 2, true])
      state.idle = true
      yield* until(() => state.started.length === 2)
      state.hold = false
      state.idle = true
      yield* until(() => !existsSync(deps.marker))
      assert.deepStrictEqual(state.started, [[id(1), "full"], [id(2), "describe"], [id(3), "full"]])
      assert.deepStrictEqual(yield* renewal.start("op"), 0)
      assert.strictEqual((yield* renewal.state)!.running, false)
    })))

  it.live("two presses at the same moment start one renewal", () => inWorld([older(1), older(2)], ({ state, deps }) => Effect.gen(function*() {
    const renewal = yield* makeRenewal(deps)
    const both = yield* Effect.all([Effect.result(renewal.start("a")), Effect.result(renewal.start("b"))], { concurrency: 2 })
    assert.deepStrictEqual(both.filter(Result.isSuccess).length, 1)
    yield* until(() => !existsSync(deps.marker))
    assert.strictEqual(state.started.length, 2)
  })))

  for (const [name, block, free] of [
    ["the worker has other work", (s: World["state"]) => { s.idle = false }, (s: World["state"]) => { s.idle = true }],
    ["the host still holds new files", (s: World["state"]) => { s.held = true }, (s: World["state"]) => { s.held = false }],
    ["the app is being updated", (s: World["state"]) => { s.paused = true }, (s: World["state"]) => { s.paused = false }],
    ["the pipeline is away", (s: World["state"]) => { s.ready = false }, (s: World["state"]) => { s.ready = true }]
  ] as const) {
    it.live(`waits while ${name}`, () => inWorld([older(1), older(2)], ({ state, deps }) => Effect.gen(function*() {
      const renewal = yield* makeRenewal(deps)
      state.hold = true
      yield* renewal.start("op")
      yield* until(() => state.started.length === 1)
      block(state)
      if (name !== "the worker has other work") state.idle = true
      yield* Effect.sleep(60)
      assert.strictEqual(state.started.length, 1)
      free(state)
      yield* until(() => state.started.length === 2)
    })))
  }

  it.live("a new server goes on with what is left, and a file that was tried already is not tried again", () =>
    inWorld([older(1), older(2), older(3)], ({ state, deps }) => Effect.gen(function*() {
      state.fails.set(id(1), "docling_failed")
      state.hold = true
      yield* Effect.scoped(Effect.gen(function*() {
        const first = yield* makeRenewal(deps)
        yield* first.start("op")
        yield* until(() => state.started.length === 1)
      }))
      assert.isTrue(existsSync(deps.marker))
      state.idle = true
      state.hold = false
      const second = yield* makeRenewal(deps)
      yield* until(() => !existsSync(deps.marker))
      assert.deepStrictEqual(state.started.map(([contentId]) => contentId), [id(1), id(2), id(3)])
      // It is older still, so it is offered again, with why it was not renewed.
      const left = (yield* second.state)!
      assert.deepStrictEqual([left.files, left.notRenewed], [1, { docling_failed: 1 }])
    })))

  it.live("three failures in a row that are not the files' own end it, and the next press begins with the files not tried yet", () =>
    inWorld([1, 2, 3, 4, 5].map((number) => older(number)), ({ state, deps }) => Effect.gen(function*() {
      const renewal = yield* makeRenewal(deps)
      for (const number of [1, 2, 3]) state.fails.set(id(number), "model_timeout")
      yield* renewal.start("op")
      yield* until(() => !existsSync(deps.marker))
      assert.strictEqual(state.started.length, 3)
      const left = (yield* renewal.state)!
      assert.deepStrictEqual([left.running, left.files, left.ended, left.notRenewed], [false, 5, "model_timeout", { model_timeout: 3 }])
    })))

  it.live("a new description that fails counts too, though the file itself is no longer in the list", () =>
    inWorld([1, 2, 3, 4, 5].map((number) => older(number, { older: "describe", step: "describe", recording: true })), ({ state, deps }) => Effect.gen(function*() {
      const renewal = yield* makeRenewal({ ...deps, notDescribed: () => Effect.succeed("attempts_exhausted") })
      assert.strictEqual(yield* renewal.start("op"), 5)
      yield* until(() => !existsSync(deps.marker))
      const after = (yield* renewal.state)!
      assert.deepStrictEqual([state.started.length, after.running, after.ended, after.files], [3, false, "attempts_exhausted", 2])
    })))

  it.live("failures that are the files' own do not end it", () => inWorld([1, 2, 3, 4, 5].map((number) => older(number)), ({ state, deps }) => Effect.gen(function*() {
    const renewal = yield* makeRenewal(deps)
    for (const number of [1, 2, 3, 4]) state.fails.set(id(number), "docling_failed")
    yield* renewal.start("op")
    yield* until(() => !existsSync(deps.marker))
    assert.deepStrictEqual([state.started.length, (yield* renewal.state)!.ended], [5, null])
  })))

  it.live("files that keep their text for a reason of their own do not end it, and the run comes to those behind them", () =>
    inWorld([1, 2, 3, 4, 5].map((number) => older(number)), ({ state, deps }) => Effect.gen(function*() {
      const renewal = yield* makeRenewal(deps)
      for (const [number, reason] of [[1, "model_answer_invalid"], [2, "model_abstained"], [3, "egress_not_allowed"], [4, "text_incomplete"]] as const) {
        state.fails.set(id(number), reason)
      }
      yield* renewal.start("op")
      yield* until(() => !existsSync(deps.marker))
      const after = (yield* renewal.state)!
      assert.deepStrictEqual([state.started.length, after.ended, after.notRenewed],
        [5, null, { model_answer_invalid: 1, model_abstained: 1, egress_not_allowed: 1, text_incomplete: 1 }])
    })))

  for (const reason of ["model_unreachable", "model_key_refused", "model_allowance", "docling_unavailable", "attempts_exhausted", "unexpected"]) {
    it.live(`what would meet every file ends it after three: ${reason}`, () => inWorld([1, 2, 3, 4, 5].map((number) => older(number)), ({ state, deps }) =>
      Effect.gen(function*() {
        const renewal = yield* makeRenewal(deps)
        for (const number of [1, 2, 3, 4, 5]) state.fails.set(id(number), reason)
        yield* renewal.start("op")
        yield* until(() => !existsSync(deps.marker))
        assert.deepStrictEqual([state.started.length, (yield* renewal.state)!.ended], [3, reason])
      })))
  }

  it.live("a file whose original has other bytes is named so, and the next ones are renewed", () =>
    inWorld([1, 2, 3, 4, 5].map((number) => older(number)), ({ state, deps }) => Effect.gen(function*() {
      // The worker reads the original when it takes the request, starts nothing, and lists the file with the reason under the same epoch.
      const renewal = yield* makeRenewal({ ...deps, reprocess: (contentId, step) => deps.reprocess(contentId, step).pipe(Effect.tap(() => Effect.sync(() => {
        if (contentId !== id(5)) state.files.push(older(Number(contentId.slice(7)), { refused: "source_changed", refused_part: "original" }))
      }))) })
      yield* renewal.start("op")
      yield* until(() => !existsSync(deps.marker))
      const after = (yield* renewal.state)!
      assert.deepStrictEqual([state.started.length, after.ended, after.files, after.notNow, after.notRenewed],
        [5, null, 0, [{ part: "original", reason: "source_changed", count: 4 }], {}])
    })))

  it.live("a file the pipeline refuses is passed over and named; one it cannot take now is asked again", () =>
    inWorld([older(1), older(2)], ({ state, deps }) => Effect.gen(function*() {
      const renewal = yield* makeRenewal(deps)
      state.refuses.set(id(1), { reason: "key_missing", retryable: false })
      state.refuses.set(id(2), { reason: "pipeline_unavailable", retryable: true })
      yield* renewal.start("op")
      yield* until(() => state.asked > 5)
      assert.deepStrictEqual([state.started, (yield* renewal.state)!.files, (yield* renewal.state)!.notRenewed], [[], 1, { key_missing: 1 }])
      state.refuses.delete(id(2))
      yield* until(() => !existsSync(deps.marker))
      assert.deepStrictEqual(state.started, [[id(2), "full"]])
      assert.deepStrictEqual((yield* renewal.state)!.notRenewed, { key_missing: 1 })
    })))

  it.live("a person stops it: the file that runs ends, and no other starts", () => inWorld([older(1), older(2)], ({ state, deps }) => Effect.gen(function*() {
    const renewal = yield* makeRenewal(deps)
    state.hold = true
    yield* renewal.start("op")
    yield* until(() => state.started.length === 1)
    assert.isTrue(yield* renewal.stop("op"))
    assert.isFalse(yield* renewal.stop("op"))
    state.idle = true
    yield* Effect.sleep(60)
    assert.deepStrictEqual([state.started.length, existsSync(deps.marker), (yield* renewal.state)!.running], [1, false, false])
  })))

  it.live("a marker that cannot be understood is no renewal, and a list that cannot be read is said", () => inWorld([older(1)], ({ state, deps }) => Effect.gen(function*() {
    writeFileSync(deps.marker, "{ cut")
    const renewal = yield* makeRenewal(deps)
    yield* Effect.sleep(50)
    assert.deepStrictEqual(state.started, [])
    state.readable = false
    assert.strictEqual((yield* Effect.result(renewal.state))._tag, "Failure")
    state.ready = false
    assert.isUndefined(yield* renewal.state)      // the pipeline is away: its own part of the page says so
  })))

  it("is one group, and none when nothing is older", () => {
    const nothing = { running: false, files: 0, read: 0, described: 0, describedOnly: 0, recordings: 0, pages: 0, notNow: [], notRenewed: {}, waiting: null, ended: null }
    assert.deepStrictEqual([renewalGroupOf(undefined), renewalGroupOf(nothing)], [[], []])
    const [group] = renewalGroupOf({ ...nothing, files: 3, read: 3 })
    assert.deepStrictEqual([group!.stage, group!.state, group!.reason, group!.class, group!.count, group!.renewal.read],
      ["convert", "older", "older_method", "not_a_failure", 3, 3])
    assert.strictEqual(renewalGroupOf({ ...nothing, running: true })[0]!.state, "renewing")
    assert.strictEqual(renewalGroupOf({ ...nothing, notNow: [{ part: "speech", reason: "weights_missing", count: 2 }] })[0]!.count, 0)
  })
})
