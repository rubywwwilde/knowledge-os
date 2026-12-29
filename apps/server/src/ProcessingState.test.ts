// The mapping from the pipeline view of a version to what a person is told (SPEC-050, the table):
// every line gives its state, reason, whether it is final, whether a note exists and whether it runs.
import { assert, describe, it } from "@effect/vitest"
import type { Availability, ServiceView, VersionView } from "./PipelineView.ts"
import { processingOf, processingOfNote } from "./ProcessingState.ts"

const id = `sha256:${"a".repeat(64)}`
const ready: Availability = { state: "ready" }
type Stage = Extract<ServiceView, { known: true }>["describe"]

const known = (
  over: Partial<Omit<Extract<ServiceView, { known: true }>, "known">> = {}
): ServiceView => ({
  known: true,
  itemId: "item",
  epoch: 1,
  kind: "text",
  final: false,
  state: "waiting",
  stage: "convert",
  reason: "",
  convert: { state: "waiting" },
  describe: { state: "waiting" },
  note: null,
  running: null,
  ...over
})
const note = { sha256: "b".repeat(64), bytes: 12 }
const given = (service?: ServiceView, failure?: VersionView["failure"]): VersionView => ({
  contentId: id,
  handOff: { kind: "given" },
  ...(service === undefined ? {} : { service }),
  ...(failure === undefined ? {} : { failure })
})
const done = (describe: Stage, over: Parameters<typeof known>[0] = {}) =>
  known({ convert: { state: "done" }, describe, note, ...over })

type Row = [string, VersionView, Availability, Record<string, unknown>]
const rows: Array<Row> = [
  ["1 not_a_candidate", { contentId: id, handOff: { kind: "not_handed_over", reason: "not_a_candidate" } }, ready,
    { state: "not_supported", why: "not_a_candidate", final: true, note: false }],
  ["1 not_watched, whatever the availability", { contentId: id, handOff: { kind: "not_handed_over", reason: "not_watched" } },
    { state: "stopping" }, { state: "not_watched", why: "not_watched", final: false, note: false }],
  ["1 blob_unreadable", { contentId: id, handOff: { kind: "not_handed_over", reason: "blob_unreadable" } }, ready,
    { state: "unavailable", why: "blob_unreadable", final: false, note: false }],
  ["2 unknown_version", { contentId: id, handOff: { kind: "unknown_version" } }, ready,
    { state: "unavailable", why: "server_behind", final: false, note: false }],
  ["3 dropped keeps its reason while the pipeline is ready", { contentId: id, handOff: { kind: "dropped", reason: "overflow" } }, ready,
    { state: "not_handed_over", why: "overflow", final: false, note: false }],
  ["3 dropped keeps its reason while the pipeline is down", { contentId: id, handOff: { kind: "dropped", reason: "not_offered" } },
    { state: "down", reason: "startup_timeout" }, { state: "not_handed_over", why: "not_offered", final: false, note: false }],
  ["3 dropped while the pipeline is switched off, whatever the reason", { contentId: id, handOff: { kind: "dropped", reason: "overflow" } },
    { state: "down", reason: "disabled" }, { state: "unavailable", why: "pipeline_down", final: false, note: false }],
  ["3 dropped with no further automatic starts", { contentId: id, handOff: { kind: "dropped", reason: "overflow" } },
    { state: "down", reason: "conversion_restart_required_child_exited" }, { state: "unavailable", why: "pipeline_down", final: false, note: false }],
  ["4 starting", given(known()), { state: "starting" }, { state: "unavailable", why: "pipeline_starting", final: false, note: false }],
  ["4 down", given(known()), { state: "down", reason: "x" }, { state: "unavailable", why: "pipeline_down", final: false, note: false }],
  ["4 stopping", given(known()), { state: "stopping" }, { state: "unavailable", why: "pipeline_stopping", final: false, note: false }],
  ["4 a held version shows the pipeline's state", { contentId: id, handOff: { kind: "held", where: "intake" } },
    { state: "starting" }, { state: "unavailable", why: "pipeline_starting", final: false, note: false }],
  ["5 held intake", { contentId: id, handOff: { kind: "held", where: "intake" } }, ready,
    { state: "queued", why: "host_queue", final: false, note: false }],
  ["5 submitting, the service still answering with the old skipped item",
    { contentId: id, handOff: { kind: "held", where: "submitting" }, service: known({ convert: { state: "skipped", reason: "unsupported_source" }, final: true }) },
    ready, { state: "queued", why: "host_queue", final: false, note: false }],
  ["5 submitting, the service still answering with the previous take-in refusal",
    { contentId: id, handOff: { kind: "held", where: "submitting" }, failure: { reason: "changed_since_submitted", retryable: false } },
    ready, { state: "queued", why: "host_queue", final: false, note: false }],
  ["5 the restarted worker still answers for the old name during reconciliation",
    { contentId: id, handOff: { kind: "given" }, awaitingHandoff: true, service: known({ kind: "unknown", convert: { state: "skipped", reason: "unsupported_source" }, final: true }) },
    ready, { state: "queued", why: "host_queue", final: false, note: false }],
  ["5 submitting, the service already running the new conversion",
    { contentId: id, handOff: { kind: "held", where: "submitting" },
      service: known({ convert: { state: "waiting" }, running: "convert", final: false }) },
    ready, { state: "converting", final: false, running: true, note: false }],
  ["5 held retry_wait", { contentId: id, handOff: { kind: "held", where: "retry_wait", refusal: "door_busy" } }, ready,
    { state: "queued", why: "host_queue", final: false, note: false }],
  ["6 retryable failure", given(undefined, { reason: "request_timeout", retryable: true }), ready,
    { state: "unavailable", why: "request_timeout", final: false, note: false }],
  ["7 final failure", given(undefined, { reason: "invalid_response", retryable: false }), ready,
    { state: "not_read", why: "invalid_response", final: true, note: false }],
  ["10 the service has it queued", given(known({ itemId: null, kind: null, epoch: 0, reason: "queued" })), ready,
    { state: "queued", why: "pipeline_intake", final: false, note: false }],
  ["11 skipped, unsupported_source", given(known({ convert: { state: "skipped", reason: "unsupported_source" }, final: true })), ready,
    { state: "not_supported", why: "unsupported_source", final: true, note: false }],
  ["11 skipped, a repeat submission of the same bytes pending", given(known({ convert: { state: "skipped", reason: "unsupported_source" }, final: false })), ready,
    { state: "not_supported", why: "unsupported_source", final: false, note: false }],
  ["12 a failed conversion, a restart pending", given(known({ convert: { state: "failed", reason: "model_error" }, final: false })), ready,
    { state: "not_read", why: "model_error", final: false, note: false }],
  ["11 unsupported_format", given(known({ convert: { state: "unsupported", reason: "unsupported_format" }, final: true })), ready,
    { state: "not_supported", why: "unsupported_format", final: true, note: false }],
  ["12 failed conversion", given(known({ convert: { state: "failed", reason: "malformed_pdf" }, final: true })), ready,
    { state: "not_read", why: "malformed_pdf", final: true, note: false }],
  ["12 unsupported for another reason", given(known({ convert: { state: "unsupported", reason: "empty_source" }, final: true })), ready,
    { state: "not_read", why: "empty_source", final: true, note: false }],
  ["13 converting", given(known({ running: "convert" })), ready, { state: "converting", final: false, note: false, running: true }],
  ["14 waiting its turn", given(known({ running: "describe" })), ready,
    { state: "queued", why: "pipeline_queue", final: false, note: false }],
  ["13 a file that is read again keeps the note from before", given(known({ running: "convert", previousNote: { epoch: 1, sha256: note.sha256 } })), ready,
    { state: "converting", final: false, note: true, noteSha256: note.sha256, running: true }],
  ["14 and while it waits its turn", given(known({ previousNote: { epoch: 1, sha256: note.sha256 } })), ready,
    { state: "queued", why: "pipeline_queue", final: false, note: true, noteSha256: note.sha256 }],
  ["12 one whose conversion failed has no note to show", given(known({ convert: { state: "failed", reason: "model_error" }, final: true, previousNote: { epoch: 1, sha256: note.sha256 } })), ready,
    { state: "not_read", why: "model_error", final: true, note: false }],
  ["15 described, a restart pending", given(done({ state: "done" })), ready,
    { state: "ready", final: false, note: true }],
  ["15 described with the reviews cut short by the spend cap", given(done({ state: "done", reason: "described_capped" }, { final: true })), ready,
    { state: "ready", why: "described_capped", final: true, note: true, noteSha256: note.sha256, enrichAgain: true }],
  ["15 described, and the description may not be in the file's language", given(done({ state: "done", reason: "described_language_remark" }, { final: true })), ready,
    { state: "ready", why: "described_language_remark", final: true, note: true, noteSha256: note.sha256 }],
  ["15 described from a draft the time stopped, which no review followed", given(done({ state: "done", reason: "described_unreviewed" }, { final: true })), ready,
    { state: "ready", why: "described_unreviewed", final: true, note: true, noteSha256: note.sha256 }],
  ["17 enrichment failed at the description's spend cap", given(done({ state: "failed", reason: "description_cap" }, { final: true })), ready,
    { state: "ready_base", why: "description_cap", final: true, note: true, enrichAgain: true }],
  ["16 enrichment skipped, a restart pending", given(done({ state: "skipped", reason: "model_not_configured" })), ready,
    { state: "ready_base", why: "model_not_configured", final: false, note: true }],
  ["15 enriched", given(done({ state: "done" }, { final: true })), ready,
    { state: "ready", final: true, note: true, noteSha256: note.sha256 }],
  ["16 enrichment skipped", given(done({ state: "skipped", reason: "model_not_configured" }, { final: true })), ready,
    { state: "ready_base", why: "model_not_configured", final: true, note: true, enrichAgain: true }],
  ["17 enrichment failed", given(done({ state: "failed", reason: "model_refused" }, { final: true })), ready,
    { state: "ready_base", why: "model_refused", final: true, note: true, enrichAgain: true }],
  ["18 waiting for a model that never comes", given(done({ state: "waiting", reason: "not_described" }, { final: true })), ready,
    { state: "ready_base", why: "not_described", final: true, note: true }],
  ["19 waiting to enrich", given(done({ state: "waiting" })), ready, { state: "enriching", final: false, note: true }],
  ["19 enriching now", given(done({ state: "waiting" }, { running: "describe" })), ready,
    { state: "enriching", final: false, note: true, running: true }],
  ["19 the convert step running is not enriching", given(done({ state: "waiting" }, { running: "convert" })), ready,
    { state: "enriching", final: false, note: true }],
  ["20 an enrichment state nobody knows", given(done({ state: "unsupported" })), ready,
    { state: "unavailable", why: "unexpected_state", final: false, note: false }],
  ["20 a conversion state nobody knows", given(known({ convert: { state: "skipped", reason: "other" } })), ready,
    { state: "unavailable", why: "unexpected_state", final: false, note: false }],
  ["20 given with nothing from the service", given(), ready,
    { state: "unavailable", why: "unexpected_state", final: false, note: false }]
]

describe("What a version's processing is told as", () => {
  for (const [name, view, availability, expected] of rows) {
    it(name, () => {
      const got = processingOf(view, availability, undefined, 0)
      assert.deepStrictEqual<unknown>(got, { contentId: id, ...(expected.note === true ? { noteSha256: note.sha256 } : {}), ...expected })
    })
  }

  it("lets the line order decide: a dropped version beats a down pipeline, a held one does not", () => {
    const down: Availability = { state: "down", reason: "x" }
    assert.strictEqual(processingOf({ contentId: id, handOff: { kind: "dropped", reason: "overflow" } }, down, undefined, 0).state, "not_handed_over")
    assert.strictEqual(processingOf({ contentId: id, handOff: { kind: "held", where: "intake" } }, down, undefined, 0).state, "unavailable")
  })

  it("lets an unknown version with a failed read go on to the failure lines", () => {
    const view = (retryable: boolean): VersionView => ({
      contentId: id, handOff: { kind: "unknown_version" }, failure: { reason: "unexpected", retryable }
    })
    const got = (retryable: boolean, availability: Availability) => processingOf(view(retryable), availability, undefined, 0)
    assert.deepStrictEqual(got(true, ready), { contentId: id, state: "unavailable", why: "unexpected", final: false, note: false })
    assert.deepStrictEqual(got(false, ready), { contentId: id, state: "not_read", why: "unexpected", final: true, note: false })
    for (const retryable of [true, false]) {
      assert.deepStrictEqual(got(retryable, { state: "starting" }), {
        contentId: id, state: "unavailable", why: "pipeline_starting", final: false, note: false
      })
      assert.deepStrictEqual(got(retryable, { state: "down", reason: "x" }), {
        contentId: id, state: "unavailable", why: "pipeline_down", final: false, note: false
      })
    }
  })

  it("takes a given version the service doesn't know as queued for 60 seconds, then as not handed over", () => {
    const view = given({ known: false })
    const first = 1_000
    assert.deepStrictEqual(processingOf(view, ready, undefined, first), {
      contentId: id, state: "queued", why: "not_handed_yet", final: false, note: false
    })
    assert.strictEqual(processingOf(view, ready, first, first + 59_999).state, "queued")
    assert.deepStrictEqual(processingOf(view, ready, first, first + 60_000), {
      contentId: id, state: "not_handed_over", why: "not_handed_yet", final: false, note: false
    })
  })

  it("tells a note's state from the note's own enrichment", () => {
    const read = (describe: Stage, final: boolean) =>
      processingOfNote(id, { found: true, epoch: 1, final, sha256: "c".repeat(64), markdown: "é", describe }, 2)
    assert.deepStrictEqual(read({ state: "done" }, true), {
      contentId: id, state: "ready", final: true, note: true, noteSha256: "c".repeat(64)
    })
    assert.strictEqual(read({ state: "waiting" }, false).state, "enriching")
    assert.strictEqual(read({ state: "waiting" }, false).running, undefined)
    assert.strictEqual(read({ state: "failed", reason: "model_refused" }, true).state, "ready_base")
  })
})

describe("SPEC-111 AC-2 notRead follows the convert stage's list, on ready and ready_base only", () => {
  const lost = [{ job: "read_pages", reason: "text_incomplete", units: 1 }]
  const withList = (describe: Stage, final = true) =>
    given(known({ convert: { state: "done", jobsNotRun: lost }, describe, note, final }))
  const cases: Array<[string, Stage, string]> = [
    ["15 ready", { state: "done" }, "ready"],
    ["15 ready, capped", { state: "done", reason: "described_capped" }, "ready"],
    ["16 ready_base, skipped", { state: "skipped", reason: "model_not_configured" }, "ready_base"],
    ["17 ready_base, failed", { state: "failed", reason: "model_key_refused" }, "ready_base"],
    ["18 ready_base, waiting for good", { state: "waiting", reason: "not_described" }, "ready_base"]
  ]
  for (const [name, describe, state] of cases) {
    it(`${name}: present with the list, absent without it`, () => {
      const got = processingOf(withList(describe), ready, undefined, 0)
      assert.strictEqual(got.state, state)
      assert.deepStrictEqual(got.notRead, lost)
      const without = processingOf(given(known({ convert: { state: "done" }, describe, note, final: true })), ready, undefined, 0)
      assert.strictEqual(without.state, state)
      assert.isFalse("notRead" in without)
    })
  }

  it("says the pictures will be read by themselves only when the service says a reading is due (SPEC-327 B2.6)", () => {
    const later = (unreadPages?: "due" | "person") => processingOf(given(known({
      convert: { state: "done", jobsNotRun: lost }, describe: { state: "done" }, note, final: true, ...(unreadPages === undefined ? {} : { unreadPages })
    })), ready, undefined, 0)
    assert.strictEqual(later("due").readLater, true)
    assert.isFalse("readLater" in later("person"))
    assert.isFalse("readLater" in later())
  })

  it("says so of a file whose description waits for its pictures, and not while the description runs (SPEC-327 B2.6)", () => {
    const waiting = (more: object) => processingOf(given(known({
      convert: { state: "done", jobsNotRun: lost }, describe: { state: "waiting" }, note, final: false, ...more
    })), ready, undefined, 0)
    const got = waiting({ unreadPages: "first" })
    assert.deepStrictEqual([got.state, got.final, got.note, got.readLater, got.notRead], ["enriching", false, true, true, lost])
    assert.strictEqual(waiting({ unreadPages: "first", running: "convert" }).readLater, true)
    for (const other of [waiting({}), waiting({ unreadPages: "first", running: "describe" })]) {
      assert.isFalse("readLater" in other || "notRead" in other)
    }
  })

  it("says of a file whose last whole start failed and whose note stands that it did, with the reason, and of no other", () => {
    const of = (rereadFailed: string | undefined, describe: Stage, over: object = {}) => processingOf(given(known({
      convert: { state: "done", ...(rereadFailed === undefined ? {} : { rereadFailed }) }, describe, note, final: true, ...over
    })), ready, undefined, 0)
    const got = of("docling_timeout", { state: "done", reason: "described" })
    assert.deepStrictEqual([got.state, got.final, got.note, got.rereadFailed], ["ready", true, true, "docling_timeout"])
    const base = of("docling_timeout", { state: "skipped", reason: "model_not_configured" })
    assert.deepStrictEqual([base.state, base.rereadFailed], ["ready_base", "docling_timeout"])
    assert.isFalse("rereadFailed" in of(undefined, { state: "done" }))
    assert.isFalse("rereadFailed" in of("docling_timeout", { state: "waiting" }, { final: false, running: "describe" }))
    const kept = of(undefined, { state: "done", rereadFailed: "model_timeout" })
    assert.deepStrictEqual([kept.state, kept.newDescriptionFailed, "rereadFailed" in kept], ["ready", "model_timeout", false])
    const renewal = of(undefined, { state: "done", renewalFailed: "model_answer_invalid" })
    assert.deepStrictEqual([renewal.state, renewal.renewalFailed, "newDescriptionFailed" in renewal], ["ready", "model_answer_invalid", false])
    assert.isFalse("newDescriptionFailed" in got)
  })

  it("19 enriching: absent even with the list", () => {
    const got = processingOf(withList({ state: "waiting" }, false), ready, undefined, 0)
    assert.strictEqual(got.state, "enriching")
    assert.isFalse("notRead" in got)
  })

  it("is absent on a state that is not ready", () => {
    const got = processingOf(given(known({ convert: { state: "waiting", jobsNotRun: lost }, running: "convert" })), ready, undefined, 0)
    assert.strictEqual(got.state, "converting")
    assert.isFalse("notRead" in got)
  })
})

describe("enrichAgain eligibility on a stored note", () => {
  const offeredFailures = [
    "model_refused", "model_key_refused", "model_allowance", "description_cap", "model_answer_invalid", "model_answer_truncated",
    "model_timeout", "model_unreachable", "model_budget", "attempts_exhausted", "unexpected"
  ]
  const notOffered = [
    // The stored base or the file itself failed: a repeat ends the same way.
    "section_map_invalid", "local_document_note_invalid", "source_changed", "source_missing", "source_unreadable", "some_unlisted_reason"
  ]
  const skips = [
    "not_described", "egress_not_allowed", "no_eligible_text", "section_map_unavailable",
    "speech_text_not_authorized", "description_not_built"
  ]
  const of = (describe: Stage, over: Parameters<typeof known>[0] = {}) => processingOf(given(done(describe, { final: true, ...over })), ready, undefined, 0)

  it("offers only final, idle text bases skipped because no model was configured", () => {
    const skipped = { state: "skipped", reason: "model_not_configured" } as const
    for (const kind of ["text", "docx", "pdf", "csv", "xlsx", "pptx", "epub", "html"]) {
      assert.strictEqual(of(skipped, { kind }).enrichAgain, true, kind)
    }
    for (const kind of [null, "unknown", "future", "media", "image"]) {
      assert.isUndefined(of(skipped, { kind }).enrichAgain)
    }
    assert.isUndefined(of(skipped, { note: null }).enrichAgain)
    assert.isUndefined(of(skipped, { final: false }).enrichAgain)
    assert.isUndefined(of(skipped, { running: "describe" }).enrichAgain)
    assert.isUndefined(of({ ...skipped, state: "failed" }).enrichAgain)
    assert.isUndefined(of({ state: "skipped", reason: "model_timeout" }).enrichAgain)
  })

  it("offers local rereading only for final idle DOCX, PDF and CSV notes skipped for missing sections", () => {
    const skipped = { state: "skipped", reason: "section_map_unavailable" } as const
    for (const kind of ["docx", "pdf", "csv"]) {
      assert.strictEqual(of(skipped, { kind }).enrichAgain, true, kind)
      assert.isUndefined(of(skipped, { kind, note: null }).enrichAgain)
      assert.isUndefined(of(skipped, { kind, final: false }).enrichAgain)
      assert.isUndefined(of(skipped, { kind, running: "describe" }).enrichAgain)
      assert.isUndefined(of({ ...skipped, state: "failed" }, { kind }).enrichAgain)
      assert.isUndefined(of({ state: "skipped", reason: "egress_not_allowed" }, { kind }).enrichAgain)
    }
    for (const kind of [null, "unknown", "future", "media", "image", "text", "xlsx", "pptx", "epub", "html"]) {
      assert.isUndefined(of(skipped, { kind }).enrichAgain)
    }
  })

  for (const reason of offeredFailures) {
    it(`is true on a final failed description (${reason})`, () => {
      const got = of({ state: "failed", reason })
      assert.strictEqual(got.state, "ready_base")
      assert.strictEqual(got.enrichAgain, true)
    })
    it(`is absent on the same failure while it is not final or is running (${reason})`, () => {
      assert.isFalse("enrichAgain" in of({ state: "failed", reason }, { final: false }))
      assert.isFalse("enrichAgain" in of({ state: "failed", reason }, { final: false, running: "describe" }))
    })
  }
  for (const reason of notOffered) {
    it(`is absent on a failure a repeat cannot cure (${reason})`, () => {
      assert.isFalse("enrichAgain" in of({ state: "failed", reason }))
    })
  }
  for (const reason of skips) {
    it(`is absent on a skip, which is not a failure (${reason})`, () => {
      assert.isFalse("enrichAgain" in of({ state: "skipped", reason }))
    })
  }

  it("is queued, with the note kept, only for a version this host asked again that the service has not started on", () => {
    const asked = (describe: Stage, over: Parameters<typeof known>[0] = {}) =>
      processingOf({ ...given(done(describe, { final: false, ...over })), askedAgain: "describe" }, ready, undefined, 0)
    for (const describe of [{ state: "done", reason: "described_capped" }, { state: "failed", reason: "model_timeout" }, { state: "skipped", reason: "model_not_configured" }] as const) {
      const got = asked(describe)
      assert.deepStrictEqual([got.state, got.why, got.final, got.note], ["queued", "enrich_again_waiting", false, true])
      assert.isFalse("enrichAgain" in got)
      // The same shape with no ask (a pending submission of the same bytes) keeps its old row.
      const plain = of(describe, { final: false })
      assert.notStrictEqual(plain.why, "enrich_again_waiting")
      assert.strictEqual(plain.state, describe.state === "done" ? "ready" : "ready_base")
    }
    // Once the epoch is open the ask is over: at work it is what it was, and final it is ready.
    assert.strictEqual(asked({ state: "waiting" }).state, "enriching")
    assert.strictEqual(asked({ state: "done", reason: "described" }, { running: "describe" }).state, "ready")
    assert.strictEqual(asked({ state: "done", reason: "described" }, { final: true }).state, "ready")
  })

  it("says media on the capped note of a recording only, so the page does not promise a plain base for it", () => {
    assert.strictEqual(of({ state: "done", reason: "described_capped" }, { kind: "media" }).media, true)
    assert.isFalse("media" in of({ state: "done", reason: "described_capped" }, { kind: "pdf" }))
    assert.isFalse("media" in of({ state: "failed", reason: "model_timeout" }, { kind: "media" }))
  })

  it("is true on a final ready note whose reviews the spend cap cut short, and only then among ready notes", () => {
    assert.strictEqual(of({ state: "done", reason: "described_capped" }).enrichAgain, true)
    assert.isFalse("enrichAgain" in of({ state: "done", reason: "described" }))
    assert.isFalse("enrichAgain" in of({ state: "done", reason: "described_language_remark" }))
    assert.isFalse("enrichAgain" in of({ state: "done", reason: "described_capped" }, { final: false }))
  })

  it("is absent on every other state", () => {
    for (const view of [
      given(known({ convert: { state: "failed", reason: "model_unreachable" }, final: true })),
      given(done({ state: "waiting" })),
      given(done({ state: "waiting", reason: "not_described" }, { final: true })),
      { contentId: id, handOff: { kind: "not_handed_over", reason: "not_watched" } } as VersionView,
      given(undefined, { reason: "invalid_response", retryable: false })
    ]) assert.isFalse("enrichAgain" in processingOf(view, ready, undefined, 0))
  })

  it("is not given to a version the host is handing over, whose answer is the old one", () => {
    const old = done({ state: "failed", reason: "model_unreachable" }, { final: true })
    const got = processingOf({ contentId: id, handOff: { kind: "held", where: "submitting" }, service: old }, ready, undefined, 0)
    assert.strictEqual(got.state, "queued")
    assert.isFalse("enrichAgain" in got)
  })
})

describe("counted description starts", () => {
  const failed = { state: "failed", reason: "attempts_exhausted" } as const
  const observed = { final: true, epoch: 0, attempts: { convert: 2, describe: 3 } }
  const view = given(done(failed, observed))
  it("reports only this step in the observed epoch including epoch zero", () => {
    const row = processingOf(view, ready, undefined, 0)
    assert.deepStrictEqual(row.descriptionAttempts, { epoch: 0, count: 3 })
    assert.strictEqual(row.enrichAgain, true)
    const waiting = given(done(failed, { ...observed, final: false }))
    const pending = processingOf({ ...waiting, askedAgain: "describe" }, ready, undefined, 0)
    assert.strictEqual(pending.why, "enrich_again_waiting")
    assert.deepStrictEqual(pending.descriptionAttempts, { epoch: 0, count: 3 })
    assert.isUndefined(pending.enrichAgain)
  })

  it("omits unknown, placeholder and stale counts, and never offers a missing note", () => {
    for (const v of [
      given(done(failed)), given(known({ ...observed, itemId: null })),
      { ...view, awaitingHandoff: true as const }, given(undefined)
    ]) assert.isFalse("descriptionAttempts" in processingOf(v, ready, undefined, 0))
    assert.isFalse("descriptionAttempts" in processingOf(view, { state: "starting" }, undefined, 0))
    for (const stage of [failed, { state: "done", reason: "described_capped" } as const]) {
      assert.isUndefined(processingOf(given(done(stage, { ...observed, note: null })), ready, undefined, 0).enrichAgain)
    }
  })
})
