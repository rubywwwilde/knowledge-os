// A pull gets each payload exactly once, whenever it starts, even when Effect's scheduler gives way to another
// fiber as often as it can (patches/@livestore__common@0.5.0.patch, `makePullQueueSet`; SPEC-119 of
// apps/mdfy-pipeline, AC-8). The seeding and registering of a queue, and `offer`'s caching and sending, are each
// one synchronous step. Before that, a payload offered while a queue was between its seeding and its registration
// reached it never (a gap), and one offered while `offer` was between its cache write and its last queue reached a
// queue registered meanwhile twice (a duplicate, which stops a session: "Incoming events must be greater than
// upstream head").
//
// The whole effect, the store's layer included, runs with the scheduler giving way every 3 operations. One fiber
// writes while pulls start, with cursors at the head, inside the window and below the floor in turn.
//
// To see the race: run this test against the patch with the two `yield*` forms back, `yield* Queue.offerAll(queue,
// [...eventlogSeed, ...payloadsSinceCursor])` in `makeQueue` and `yield* Queue.offer(queue, item)` in `offer`, in
// the installed `dist/leader-thread/LeaderSyncProcessor.js` of @livestore/common (a copy that replaces the file).
import { assert, describe, it } from "@effect/vitest"
import { EventSequenceNumber, SystemTables } from "@livestore/common/schema"
import { makeMockSyncBackend } from "@livestore/common/sync"
import { Cause, Duration, Effect, Fiber, Ref, Scheduler } from "effect"
import { mkdtempSync, rmSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { DatabaseSync } from "node:sqlite"
import {
  fromEventlogLine,
  inMemoryWithDatabases,
  leaderHead,
  mergeAll,
  receivedUp,
  root,
  rowsAfter,
  sayingOfPulls,
  type Pull,
  type Seq,
  show,
  startPull,
  syncedDeviceWithDatabases,
  writeEvents
} from "./LeaderPulls.ts"
import { Objects } from "./operations/index.ts"
import { settled, syncedDevice } from "./testing.ts"

const WRITES = 1_600

describe("A pull that joins while payloads are being offered", () => {
  it.live("misses none and gets none twice, with the scheduler yielding every 3 operations", () =>
    inMemoryWithDatabases((databases) =>
      sayingOfPulls(Effect.gen(function*() {
        // A cursor is the last event a witness pull, which started first, has received: every payload up to it was
        // offered before, as a session's snapshot is never ahead of the payloads the leader has offered.
        const witness = yield* startPull(root)
        const done = yield* Ref.make(false)
        const writer = yield* Effect.forkChild(
          writeEvents(WRITES).pipe(Effect.ensuring(Ref.set(done, true)))
        )
        const pulls: Array<{ readonly cursor: Seq; readonly below: boolean; readonly pull: Effect.Success<ReturnType<typeof startPull>> }> = []
        let lastStart = -1
        while (!(yield* Ref.get(done))) {
          const head = witness.received().at(-1)?.seqNum ?? root
          // A pull for about every 12 events written.
          if (head.global - lastStart < 12) {
            yield* Effect.sleep(Duration.millis(5))
            continue
          }
          lastStart = head.global
          const turn = pulls.length % 3
          // 1,200 below the head is below the floor (the window holds 1,000 events and its payloads are small).
          const below = turn === 2 && head.global >= 1_300
          const cursor: Seq = turn === 0 || head.global < 300
            ? head
            : turn === 1 || !below
            ? { ...root, global: (head.global - 300) as Seq["global"] }
            : { ...root, global: (head.global - 1_200) as Seq["global"] }
          pulls.push({ cursor, below, pull: yield* startPull(cursor) })
        }
        yield* Fiber.join(writer)
        const head = yield* leaderHead
        yield* receivedUp(witness, root, head)
        const problems: Array<string> = []
        for (const { cursor, pull } of pulls) {
          yield* receivedUp(pull, cursor, head)
          const got = pull.received().map((event) => show(event.seqNum))
          const expected = rowsAfter(databases, cursor).map(show)
          if (JSON.stringify(got) !== JSON.stringify(expected)) {
            const seen = new Set<string>()
            const duplicates = got.filter((seq) => seen.has(seq) || !seen.add(seq))
            const missing = expected.filter((seq) => !got.includes(seq))
            problems.push(
              `cursor ${show(cursor)}: ${got.length} events, expected ${expected.length}; duplicated ${duplicates.slice(0, 3).join(",")}; missing ${missing.slice(0, 3).join(",")}`
            )
          }
          yield* mergeAll(cursor, pull.payloads)
        }
        return { problems, pulls, head }
      }))
    ).pipe(
      Effect.map(({ result: { problems, pulls, head }, fromEventlog, refused }) => {
        assert.isAtLeast(pulls.length, 100, "pulls started during the writes")
        assert.isAtLeast(head.global, WRITES)
        assert.deepStrictEqual(problems, [], "every pull got exactly the eventlog's rows after its cursor")
        assert.deepStrictEqual(refused, [], "no pull is refused")
        // One line for each pull below the floor, matched by cursor.
        const lines = fromEventlog.map(fromEventlogLine)
        const below = pulls.filter(({ below }) => below).map(({ cursor }) => show(cursor))
        assert.deepStrictEqual(lines.map((line) => line.cursor).sort(), below.sort(), "the pulls served from the eventlog")
      }),
      Effect.provideService(Scheduler.MaxOpsBeforeYield, 3)
    ), 180_000)

  // A tab that opens takes a copy of the tables, with the head in them, and pulls from that head on (adapter-web,
  // `GetRecreateSnapshot`). The leader gives way while it saves events, and between the save and the offer: a tab whose copy
  // had a part of a payload already was sent the whole payload, and stopped. So the copy is taken through the leader's
  // `snapshot`, which waits until the sessions are told (the same patch, `savedAndToldSemaphore`).
  it.live("is sent nothing that the opening tab's copy of the tables already has", () =>
    Effect.gen(function*() {
      const files = yield* Effect.acquireRelease(
        Effect.sync(() => mkdtempSync(join(tmpdir(), "knowledge-os-copy-"))),
        (dir) => Effect.sync(() => rmSync(dir, { recursive: true }))
      )
      const headOf = (copy: Uint8Array): Seq => {
        const file = join(files, "copy.db")
        writeFileSync(file, copy)
        const db = new DatabaseSync(file)
        const row = db.prepare(`SELECT seqNumGlobal AS global, seqNumClient AS client, seqNumRebaseGeneration AS rebaseGeneration FROM ${SystemTables.STATE_HEAD_META_TABLE}`).get()
        db.close()
        return EventSequenceNumber.Client.Composite.make({ ...row } as never)
      }
      const backend = yield* makeMockSyncBackend({ startConnected: true })
      const phone = yield* syncedDevice(backend, "phone")
      const laptop = yield* syncedDeviceWithDatabases(backend, "laptop")
      // LiveStore leaves the leader it started last here.
      const { syncProcessor } = (globalThis as unknown as { __leaderThreadCtx: { syncProcessor: { snapshot: Effect.Effect<Uint8Array> } } }).__leaderThreadCtx
      yield* settled(laptop.run)
      const done = yield* Ref.make(false)
      const tabs: Array<{ readonly cursor: Seq; readonly pull: Pull }> = []
      const opening = yield* Effect.forkChild(Effect.gen(function*() {
        while (!(yield* Ref.get(done))) {
          const cursor = headOf(yield* syncProcessor.snapshot)
          tabs.push({ cursor, pull: yield* laptop.run(startPull(cursor)) })
          yield* Effect.sleep(Duration.millis(2))
        }
      }))
      // Another device's changes, alone and under the laptop's own unsent ones, and the laptop's own.
      for (let round = 0; round < 4; round++) {
        yield* phone.online(false)
        if (round % 2 === 1) yield* laptop.online(false)
        for (let i = 0; i < 12; i++) yield* phone.run(Objects.create({ name: `phone ${round}.${i}` }))
        for (let i = 0; i < 6; i++) yield* laptop.run(Objects.create({ name: `laptop ${round}.${i}` }))
        yield* phone.online(true)
        yield* settled(phone.run)
        yield* laptop.online(true)
        yield* settled(laptop.run)
      }
      yield* Ref.set(done, true)
      yield* Fiber.join(opening)
      const head = yield* laptop.run(leaderHead)
      const problems: Array<string> = []
      for (const { cursor, pull } of tabs) {
        yield* laptop.run(receivedUp(pull, cursor, head))
        const merged = yield* Effect.exit(mergeAll(cursor, pull.payloads))
        if (merged._tag === "Failure") problems.push(`a tab whose copy ends at ${show(cursor)}: ${String(Cause.squash(merged.cause)).split("\n")[0]}`)
      }
      assert.isAtLeast(tabs.length, 20, "tabs opened during the saves")
      assert.deepStrictEqual(problems, [])
    }).pipe(Effect.scoped, Effect.provideService(Scheduler.MaxOpsBeforeYield, 3)), 120_000)
})
