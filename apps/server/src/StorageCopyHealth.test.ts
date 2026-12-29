import { assert, describe, it } from "@effect/vitest"
import { mkdirSync, mkdtempSync, rmSync, utimesSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { vi } from "vitest"
import { Schema } from "effect"
import { WorkspaceHealth } from "../../web/src/healthSchema.ts"
import { wholeStoreCopyEvidence } from "./StorageHealth.ts"

// Every path the reader touches, so that a test can say that the disk of the copies is not among them.
const touched = vi.hoisted(() => [] as Array<string>)
vi.mock("node:fs/promises", async (original) => {
  const real = await original<typeof import("node:fs/promises")>()
  const watched = Object.fromEntries((["access", "lstat", "open", "opendir", "readdir", "readFile", "realpath", "stat", "statfs"] as const).map((name) =>
    [name, (path: unknown, ...rest: Array<unknown>) => {
      touched.push(String(path))
      return (real[name] as (...args: Array<unknown>) => unknown)(path, ...rest)
    }]))
  return { ...real, ...watched }
})

// SPEC-329, B2: the page's backup line for an install without a protected profile, read from the updater's `last-copy.json`.
describe("The whole-store copy in the health of a workspace", () => {
  const stamp = (offsetMs: number) => new Date(Date.now() - offsetMs).toISOString()
  const world = () => {
    const root = mkdtempSync(join(tmpdir(), "kos-copy-health-"))
    const copies = join(root, "copies")
    mkdirSync(copies)
    return { root, copies, write: (name: string, value: unknown) => writeFileSync(join(root, name), JSON.stringify(value)) }
  }

  it("says why there is no copy to show, in the codes of the specification", async () => {
    const { root, copies, write } = world()
    try {
      assert.equal((await wholeStoreCopyEvidence(undefined)).reason, "not_set_up")
      assert.equal((await wholeStoreCopyEvidence(root)).reason, "not_set_up")
      write("setup.json", { backups: copies })
      assert.equal((await wholeStoreCopyEvidence(root)).reason, "no_copy")
      write("last-copy.json", { format: 1, id: "c1", finished: stamp(1000), complete: true, originals_missing: 0, originals_damaged: 0 })
      assert.equal((await wholeStoreCopyEvidence(root)).reason, "copy_missing")   // the folder the record names is not there
    } finally {
      rmSync(root, { recursive: true, force: true })
    }
  })

  it("reports only proven inventory problems, even when a success flag contradicts the counts", async () => {
    const { root, copies, write } = world()
    try {
      write("setup.json", { backups: copies })
      mkdirSync(join(copies, "c1"))
      writeFileSync(join(copies, "c1", "copy.json"), "{}")
      const record = { format: 1, id: "c1", finished: stamp(1000), originals_missing: 0, originals_damaged: 0 }
      for (const [originals_missing, originals_damaged, restoreReason] of [
        [1, 0, "originals_missing"], [0, 2, "originals_damaged"], [1, 2, "originals_missing_and_damaged"]
      ] as const) {
        for (const complete of [false, true]) {
          write("last-copy.json", { ...record, complete, originals_missing, originals_damaged })
          assert.deepInclude(await wholeStoreCopyEvidence(root), { restorability: "incomplete", restoreReason, reason: null })
        }
      }
      write("last-copy.json", { ...record, complete: false })
      assert.deepInclude(await wholeStoreCopyEvidence(root), { restorability: "incomplete", restoreReason: "inventory_incomplete" })
      for (const invalid of [record, { ...record, complete: "true" },
        ...[undefined, null, -1, 0.5, "0", false, Number.MAX_SAFE_INTEGER + 1].flatMap((value) => [
          { ...record, complete: true, originals_missing: value }, { ...record, complete: true, originals_damaged: value }
        ])]) {
        write("last-copy.json", invalid)
        assert.deepInclude(await wholeStoreCopyEvidence(root), { restorability: "unknown", restoreReason: "not_checked", verifiedAt: null })
      }
    } finally {
      rmSync(root, { recursive: true, force: true })
    }
  })

  it("reads a current whole copy, an old one and one with originals missing, and hashes nothing", async () => {
    const { root, copies, write } = world()
    try {
      write("setup.json", { backups: copies })
      mkdirSync(join(copies, "c1"))
      writeFileSync(join(copies, "c1", "copy.json"), "not even json: only its presence is read")
      write("last-copy.json", { format: 1, id: "c1", finished: stamp(1000), complete: true, originals_missing: 0, originals_damaged: 0 })
      const current = await wholeStoreCopyEvidence(root)
      assert.deepInclude(current, { source: "whole_store_copy", freshness: "current", restorability: "checksums_verified",
        restoreReason: "verified_at_capture", reason: null, freshnessReason: null })
      write("last-copy.json", { format: 1, id: "c1", finished: stamp(8 * 86_400_000), complete: true, originals_missing: 0, originals_damaged: 0 })
      assert.deepInclude(await wholeStoreCopyEvidence(root), { freshness: "old", freshnessReason: "older_than_limit" })
      write("ops.json", { notice_after_days: 30 })
      assert.equal((await wholeStoreCopyEvidence(root)).freshness, "current")
      write("last-copy.json", { format: 1, id: "c1", finished: stamp(1000), complete: false, originals_missing: 2, originals_damaged: 0 })
      assert.deepInclude(await wholeStoreCopyEvidence(root), { restorability: "incomplete", restoreReason: "originals_missing" })
    } finally {
      rmSync(root, { recursive: true, force: true })
    }
  })
})

// SPEC-357, AC-3: with a disk chosen for the daily copy the page keeps the date and says the true cause, from the state folder alone.
describe("The age of the last copy and why there is no newer one", () => {
  const hour = 3_600_000
  const day = 24 * hour
  const ago = (ms: number) => new Date(Date.now() - ms).toISOString()
  const copy = (age: number, over: object = {}) =>
    ({ format: 1, id: "c1", finished: ago(age), complete: true, originals_missing: 0, originals_damaged: 0, ...over })
  const look = (cause: string | null, over: object = {}) =>
    ({ format: 1, lookedAt: ago(hour / 2), closedAt: null, cause, causeSince: cause === null ? null : ago(3 * day), kit: null, ...over })
  // `files` are written as they are when they are text, and `written` says how long ago. The folder of the copies is on a disk that is not there.
  const read = async (files: Record<string, unknown>, written: Record<string, number> = {}) => {
    const root = mkdtempSync(join(tmpdir(), "kos-daily-copy-"))
    try {
      for (const [name, value] of Object.entries({ "setup.json": { backups: join(root, "away", "copies") }, ...files })) {
        if (value !== undefined) writeFileSync(join(root, name), typeof value === "string" ? value : JSON.stringify(value))
      }
      for (const [name, ms] of Object.entries(written)) utimesSync(join(root, name), new Date(), new Date(Date.now() - ms))
      touched.length = 0
      const sent = JSON.stringify(await wholeStoreCopyEvidence(root))
      assert.notInclude(sent, root)
      return {
        evidence: Schema.decodeUnknownSync(WorkspaceHealth.fields.backup, { onExcessProperty: "error" })(JSON.parse(sent)),   // as the page reads it
        outside: touched.filter((path) => path.startsWith(join(root, "away")))
      }
    } finally {
      rmSync(root, { recursive: true, force: true })
    }
  }
  const chosen = { "ops.json": { notice_after_days: 2 } }

  it("keeps the date and names each cause as the look recorded it, without touching the disk", async () => {
    for (const cause of ["disk_away", "disk_refused", "disk_rights", "disk_readonly", "no_room", "disk_silent", "tab_open", "graph_running",
      "app_not_running", "copy_failed"]) {
      const last = copy(3 * day)
      const care = look(cause)
      const { evidence, outside } = await read({ ...chosen, "last-copy.json": last, "care.json": care })
      assert.deepInclude(evidence, { verifiedAt: last.finished, freshness: "old", freshnessReason: cause, cause, causeSince: care.causeSince, noticeDue: true,
        restorability: "checksums_verified", restoreReason: "verified_at_capture", reason: null }, cause)
      assert.deepEqual(outside, [])
    }
  })

  it("is quiet until the days of ops.json have passed, whatever holds the next copy, and invents no cause when nothing does", async () => {
    const young = await read({ ...chosen, "last-copy.json": copy(2 * day - hour), "care.json": look("disk_away") })
    assert.deepInclude(young.evidence, { freshness: "current", freshnessReason: null, cause: "disk_away", noticeDue: false })
    assert.deepEqual(young.outside, [])
    const free = await read({ ...chosen, "last-copy.json": copy(2 * day + hour), "care.json": look(null) })
    assert.deepInclude(free.evidence, { freshness: "old", freshnessReason: "older_than_limit", cause: null, causeSince: null, noticeDue: true })
    const longer = await read({ "ops.json": { notice_after_days: 5 }, "last-copy.json": copy(3 * day), "care.json": look("disk_away") })
    assert.deepInclude(longer.evidence, { freshness: "current", noticeDue: false })
  })

  it("says that the schedule is silent, and since when, once the last look is older than three hours", async () => {
    const care = look("disk_away", { lookedAt: ago(3 * hour + 60_000) })
    const { evidence } = await read({ ...chosen, "last-copy.json": copy(3 * day), "care.json": care })
    assert.deepInclude(evidence, { freshnessReason: "schedule_silent", cause: "schedule_silent", causeSince: care.lookedAt, noticeDue: true })
    const recent = await read({ ...chosen, "last-copy.json": copy(3 * day), "care.json": look("disk_away", { lookedAt: ago(3 * hour - 60_000) }) })
    assert.deepInclude(recent.evidence, { cause: "disk_away" })
  })

  // What «Копия на диск» and the first look leave before there is a `care.json`: the wish, then the lock and the setting.
  it("says that nothing holds the first copy while it is prepared, and that the schedule is silent when no look came in three hours", async () => {
    const wish = (ms: number) => ({ id: "x", at: ago(ms) })
    for (const [what, files, written] of [
      ["the wish alone", { "care-request.json": wish(1000) }, {}],
      ["the look has taken the wish", { ...chosen, "care.lock": "" }, {}],
      ["a wish of today beside a lock of last week", { "care-request.json": wish(hour), "care.lock": "" }, { "care.lock": 7 * day }],
      ["a wish that can't be read", { "care-request.json": "{", "care.lock": "" }, { "care.lock": hour }],
      ["a look has ended, and only its answer is gone", { "care.lock": "", "care-own.json": {} }, { "care.lock": 7 * day, "care-own.json": hour }]
    ] as ReadonlyArray<[string, Record<string, unknown>, Record<string, number>]>) {
      const first = await read(files, written)
      assert.deepInclude(first.evidence, { reason: "no_copy", cause: null, causeSince: null, noticeDue: true }, what)
      const last = await read({ ...files, "last-copy.json": copy(6 * day) }, written)
      assert.deepInclude(last.evidence, { freshness: "old", freshnessReason: "older_than_limit", cause: null, noticeDue: true, reason: null }, what)
      assert.deepEqual(last.outside, [], what)
    }
    const asked = wish(3 * hour + 60_000)
    const unheard = await read({ ...chosen, "care-request.json": asked, "care.lock": "" })
    assert.deepInclude(unheard.evidence, { cause: "schedule_silent", causeSince: asked.at, noticeDue: true })
    const { evidence } = await read({ ...chosen, "care.lock": "" }, { "care.lock": 5 * hour })
    assert.strictEqual(evidence.cause, "schedule_silent")
    assert.closeTo(Date.parse(evidence.causeSince ?? ""), Date.now() - 5 * hour, 60_000)
  })

  it("counts two days with a schedule when ops.json names none, as the schedule itself does", async () => {
    for (const ops of [undefined, { clone: "x" }, "{", { notice_after_days: 0 }]) {
      const { evidence } = await read({ "ops.json": ops, "last-copy.json": copy(3 * day), "care.json": look("disk_away") })
      assert.deepInclude(evidence, { freshness: "old", freshnessReason: "disk_away", noticeDue: true }, String(ops))
    }
  })

  it("gives the reason of a failed copy as its code, and nothing that is no code", async () => {
    const evidenceOf = async (cause: string, reason: unknown) =>
      (await read({ ...chosen, "last-copy.json": copy(3 * day), "care.json": look(cause, { reason }) })).evidence
    for (const reason of ["backup_folder_missing", "unexpected"]) {
      assert.deepInclude(await evidenceOf("copy_failed", reason), { cause: "copy_failed", causeReason: reason, noticeDue: true })
    }
    // The page refuses a whole answer that holds a code of another form or length, so such a reason is left out and the cause stands.
    for (const reason of [undefined, null, 7, "", "EIO", "/a/private path", "ends_", "a__b", "x\n", "a".repeat(49)]) {
      const evidence = await evidenceOf("copy_failed", reason)
      assert.strictEqual(evidence.cause, "copy_failed", String(reason))
      assert.notProperty(evidence, "causeReason", String(reason))
    }
    // A failed copy whose disk is away now: the disk is the cause and has the step, so the reason of the failure is not sent.
    const away = await evidenceOf("disk_away", "io_error")
    assert.strictEqual(away.cause, "disk_away")
    assert.notProperty(away, "causeReason")
    // This one tells of the disk itself: it is plugged in, but macOS hasn't opened it.
    assert.deepInclude(await evidenceOf("disk_away", "disk_not_mounted"), { cause: "disk_away", causeReason: "disk_not_mounted" })
    assert.notProperty(await evidenceOf("tab_open", "disk_not_mounted"), "causeReason")
  })

  it("says that the next copy waits after a failed one that had closed the app, for the hours the schedule keeps", async () => {
    const waits = async (closedAt: unknown, ops: object = {}, cause: string | null = "disk_away") =>
      (await read({ "ops.json": { notice_after_days: 2, ...ops }, "last-copy.json": copy(3 * day), "care.json": look(cause, { closedAt }) })).evidence.nextWaits
    assert.isTrue(await waits(ago(5 * hour)))
    assert.isTrue(await waits(ago(25 * hour), { copy_after_hours: 30 }))
    assert.isUndefined(await waits(ago(21 * hour)))
    assert.isUndefined(await waits(ago(5 * hour), { copy_after_hours: 4 }))
    assert.isUndefined(await waits(ago(5 * hour), {}, null))
    for (const never of [null, undefined, "yesterday", ago(-hour)]) assert.isUndefined(await waits(never), String(never))
  })

  it("calls the schedule silent when a care.json that says nothing is itself older than three hours", async () => {
    for (const care of ["{", look("disk_away", { lookedAt: ago(-300 * day) })]) {
      const { evidence } = await read({ ...chosen, "last-copy.json": copy(10 * day), "care.json": care }, { "care.json": 10 * day })
      assert.deepInclude(evidence, { cause: "schedule_silent", noticeDue: true })
      assert.closeTo(Date.parse(evidence.causeSince ?? ""), Date.now() - 10 * day, 60_000)
    }
  })

  it("keeps the date and says that the cause isn't known when care.json is cut, damaged, of another form or from the future", async () => {
    const whole = JSON.stringify(look("disk_away"))
    for (const [what, care] of Object.entries({
      empty: "", cut: whole.slice(0, whole.length / 2), "not an object": "[]", null: "null", "another format": look("disk_away", { format: 2 }),
      "an unknown cause": look("moon_phase"), "a cause that is no word": look("/a/private path"), "no cause": { format: 1, lookedAt: ago(0) },
      "no look": { format: 1, cause: "disk_away" }, "no date": look("disk_away", { lookedAt: "yesterday" }),
      "an impossible date": look("disk_away", { lookedAt: "2026-13-45T10:00:00.000Z" }), "a number": look("disk_away", { lookedAt: Date.now() }),
      "a look from the future": look("disk_away", { lookedAt: ago(-4 * hour) })
    })) {
      const last = copy(3 * day)
      const { evidence, outside } = await read({ ...chosen, "last-copy.json": last, "care.json": care })
      assert.deepInclude(evidence, { verifiedAt: last.finished, freshness: "old", freshnessReason: "cause_unknown", cause: "cause_unknown", causeSince: null, noticeDue: true }, what)
      assert.deepEqual(outside, [], what)
    }
    // Only the beginning of the cause is unreadable, or later than now: the cause itself stands.
    for (const causeSince of [undefined, "long ago", ago(-hour), 7]) {
      const { evidence } = await read({ ...chosen, "last-copy.json": copy(3 * day), "care.json": look("graph_running", { causeSince }) })
      assert.deepInclude(evidence, { cause: "graph_running", causeSince: null }, String(causeSince))
    }
  })

  it("names lost originals apart from the age, and they alone call for no notice", async () => {
    const lost = { complete: false, originals_missing: 2, originals_damaged: 1 }
    const fresh = await read({ ...chosen, "last-copy.json": copy(hour, lost), "care.json": look(null) })
    assert.deepInclude(fresh.evidence, { freshness: "current", freshnessReason: null, noticeDue: false, restorability: "incomplete",
      restoreReason: "originals_missing_and_damaged", originalsMissing: 2, originalsDamaged: 1 })
    const old = await read({ ...chosen, "last-copy.json": copy(3 * day, lost), "care.json": look("disk_away") })
    assert.deepInclude(old.evidence, { freshnessReason: "disk_away", restoreReason: "originals_missing_and_damaged", noticeDue: true })
  })

  it("calls for the notice when the chosen disk has no copy yet, and tells that from a record it cannot read", async () => {
    const none = await read({ ...chosen, "care.json": look("disk_refused") })
    assert.deepInclude(none.evidence, { reason: "no_copy", verifiedAt: null, ageMs: null, cause: "disk_refused", noticeDue: true })
    for (const record of ["{", { ...copy(hour), finished: "2026-13-45T10:00:00.000Z" }]) {
      const unread = await read({ ...chosen, "last-copy.json": record, "care.json": look(null) })
      assert.deepInclude(unread.evidence, { reason: "copy_record_unreadable", verifiedAt: null, cause: null, noticeDue: true })
    }
  })

  it("gives no age to a copy dated later than the clock, and calls for the notice when it is further ahead than the limit", async () => {
    const near = await read({ ...chosen, "last-copy.json": copy(-hour), "care.json": look("disk_away") })
    assert.deepInclude(near.evidence, { ageMs: null, freshness: "current", freshnessReason: null, noticeDue: false })
    const far = await read({ ...chosen, "last-copy.json": copy(-9 * day), "care.json": look("disk_away") })
    assert.deepInclude(far.evidence, { ageMs: null, freshness: "unknown", freshnessReason: "date_in_future", cause: "disk_away", noticeDue: true })
  })

  it("stays as it was without a schedule: seven days, the missing copy, and no notice", async () => {
    const root = mkdtempSync(join(tmpdir(), "kos-no-schedule-"))
    try {
      const write = (name: string, value: unknown) => writeFileSync(join(root, name), JSON.stringify(value))
      write("setup.json", { backups: join(root, "copies") })
      const before = { source: "whole_store_copy", verifiedAt: null, capturedAt: null, ageMs: null, freshness: "unknown", freshnessReason: "no_policy",
        restorability: "unknown", restoreReason: "not_checked" }
      const added = { cause: "no_schedule", causeSince: null, noticeDue: false }
      assert.deepEqual(await wholeStoreCopyEvidence(root), { ...before, reason: "no_copy", ...added })
      write("last-copy.json", copy(9 * day))
      assert.deepEqual(await wholeStoreCopyEvidence(root), { ...before, reason: "copy_missing", ...added })
      mkdirSync(join(root, "copies", "c1"), { recursive: true })
      writeFileSync(join(root, "copies", "c1", "copy.json"), "{}")
      assert.deepInclude(await wholeStoreCopyEvidence(root), { freshness: "old", freshnessReason: "older_than_limit", reason: null, ...added })
      write("last-copy.json", copy(3 * day))
      assert.deepInclude(await wholeStoreCopyEvidence(root), { freshness: "current", freshnessReason: null, ...added })
      // A limit set by hand is a number of days and no schedule.
      write("ops.json", { notice_after_days: 10 })
      write("last-copy.json", copy(11 * day))
      assert.deepInclude(await wholeStoreCopyEvidence(root), { freshness: "old", freshnessReason: "older_than_limit", restorability: "checksums_verified", ...added })
      rmSync(join(root, "copies", "c1"), { recursive: true })
      write("ops.json", { notice_after_days: 30 })
      write("last-copy.json", copy(3 * day))
      assert.deepEqual(await wholeStoreCopyEvidence(root), { ...before, reason: "copy_missing", ...added })
      assert.deepEqual(await wholeStoreCopyEvidence(undefined), { ...before, reason: "not_set_up" })
    } finally {
      rmSync(root, { recursive: true, force: true })
    }
  })
})
