// The leader keeps a window of the newest payloads it offers to sessions, and reads what an older
// cursor needs from its eventlog (patches/@livestore__common@0.5.0.patch, `makePullQueueSet`;
// SPEC-119 of apps/mdfy-pipeline). The tests pull from the leader of a node adapter's store, as a
// session does, and learn the window's floor from the line the patch writes. Without the patch the
// first two tests fail: the leader keeps every payload it ever offered, and never reads its eventlog.
import { NodeFileSystem, NodePath } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { SystemTables } from "@livestore/common/schema"
import { Cause, Duration, Effect, Exit, Fiber, FileSystem, Layer, Option, Stream } from "effect"
import { setFlagsFromString } from "node:v8"
import { runInNewContext } from "node:vm"
import {
  checkPull,
  type Databases,
  fromEventlogLine,
  inMemoryWithDatabases,
  isAfter,
  leaderHead,
  leaderThread,
  learnFloor,
  receivedUp,
  refusedLine,
  root,
  rowsAfter,
  sayingOfPulls,
  type Seq,
  show,
  startPull,
  writeEvents
} from "./LeaderPulls.ts"
import { onDisk, storeFile } from "./testing.ts"

// `gc` for this test only: the flag adds it to contexts made from now on, not to the worker's own.
setFlagsFromString("--expose-gc")
const collect = runInNewContext("gc") as () => void

const services = Layer.merge(NodeFileSystem.layer, NodePath.layer)

// The cursor of a global event.
const global = (n: number): Seq => ({ ...root, global: n as Seq["global"] })

// What AC-2 says of the lines the patch wrote for one pull: one PULL_FROM_EVENTLOG when the cursor is
// below the floor, with the cursor, the floor and the number of rows read, and none otherwise.
const assertTrace = (
  name: string,
  { fromEventlog, refused }: { readonly fromEventlog: ReadonlyArray<string>; readonly refused: ReadonlyArray<string> },
  cursor: Seq,
  floor: Seq,
  below: boolean,
  rowsRead: number
) => {
  assert.deepStrictEqual(refused, [], `${name}: no pull is refused`)
  assert.strictEqual(fromEventlog.length, below ? 1 : 0, `${name}: the lines of the patch ${JSON.stringify(fromEventlog)}`)
  if (below) {
    assert.deepStrictEqual(
      fromEventlogLine(fromEventlog[0]!),
      { cursor: show(cursor), floor: show(floor), events: rowsRead },
      name
    )
  }
}

describe("The leader's window of payloads", () => {
  // AC-1. A session that pulls at the leader's head gets the next payload as it is offered: the very
  // object the leader caches, not a copy made for a late pull (LeaderSyncProcessor.js, `makeQueue`).
  it.live("doesn't keep a payload once more than 1,000 later events were offered", () =>
    inMemoryWithDatabases(() =>
      Effect.gen(function*() {
        const leader = yield* leaderThread
        let first: WeakRef<object> | undefined
        // The store's own first writes are still being offered when it is built, and a pull that starts then
        // is seeded with copies of them. A live item carries the leader head it was offered with; a seeded
        // one is a copy made for the pull. Only the first live payload is watched.
        const pull = yield* Effect.forkChild(Stream.runForEach(
          leader.events.pull({ cursor: yield* leaderHead }),
          (item) => Effect.sync(() => void (first ??= "leaderHead" in item ? new WeakRef(item.payload) : undefined))
        ))
        // The pull registers its queue in the leader's fiber, before a later write is offered. Write one event at a
        // time until the pull has received a live payload: a write offered before it registered only seeds it.
        for (let i = 0; i < 100 && first === undefined; i++) {
          yield* writeEvents(1)
          for (let j = 0; j < 20 && first === undefined; j++) yield* Effect.sleep(Duration.millis(5))
        }
        assert.isDefined(first, "the pull received a live payload")
        yield* Fiber.interrupt(pull)
        yield* writeEvents(1_100)
        for (let i = 0; i < 20 && first!.deref() !== undefined; i++) {
          yield* Effect.sleep(Duration.millis(10))
          collect()
        }
        assert.isUndefined(first!.deref(), "the leader dropped the payload")
      })
    ), 60_000)

  // AC-2, in memory. The leader started on an empty eventlog, so its `initialHead` is the root.
  it.live("gives a session whose cursor is older than the window every event after it, once, in order", () =>
    inMemoryWithDatabases((databases) =>
      Effect.gen(function*() {
        const before = yield* leaderHead
        yield* writeEvents(1_500)
        // Each cursor is chosen from the floor and the head as they are when its pull starts: the 10 events
        // that each pull has written move the window.
        const cases: ReadonlyArray<readonly [string, (floor: Seq, head: Seq) => Seq, boolean]> = [
          ["the root", () => root, true],
          ["a head taken before the writes", () => before, true],
          ["a head inside the window", (floor, head) => global(Math.floor((floor.global + head.global) / 2)), false],
          ["the floor", (floor) => floor, false],
          ["the current head", (_, head) => head, false]
        ]
        for (const [name, cursorOf, below] of cases) {
          const floor = (yield* learnFloor)!
          assert.isDefined(floor, "the leader has dropped payloads")
          const cursor = cursorOf(floor, yield* leaderHead)
          const lines = yield* checkPull(cursor, root, (lower) => rowsAfter(databases, lower))
          const rowsRead = rowsAfter(databases, cursor).filter((seq) => !isAfter(seq, floor)).length
          assertTrace(name, lines, cursor, floor, below, rowsRead)
        }
      })
    ), 120_000)

  // AC-2, on disk. The store is closed and opened again, so its leader starts at the head the first one
  // ended at: a cursor below it is served from there on, as the unbounded cache served it.
  it.live("gives a restarted leader's session no event from before the restart", () =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const dir = yield* fs.makeTempDirectoryScoped({ prefix: "knowledge-os-pull-window-" })
      const first = yield* Effect.gen(function*() {
        yield* writeEvents(250)
        const middle = yield* leaderHead
        yield* writeEvents(250)
        return { middle, initialHead: yield* leaderHead }
      }).pipe(onDisk(dir))
      assert.isTrue(isAfter(first.initialHead, first.middle))
      // The eventlog's rows, read from its file as the leader leaves them.
      const eventlog = yield* storeFile(dir, "eventlog")
      yield* Effect.gen(function*() {
        const rowsAfterOnDisk = (lower: Seq) =>
          eventlog
            .prepare(
              "SELECT seqNumGlobal, seqNumClient, seqNumRebaseGeneration FROM eventlog ORDER BY seqNumGlobal, seqNumClient"
            )
            .all()
            .map((row): Seq => ({
              global: Number(row["seqNumGlobal"]) as Seq["global"],
              client: Number(row["seqNumClient"]) as Seq["client"],
              rebaseGeneration: Number(row["seqNumRebaseGeneration"])
            }))
            .filter((seq) => isAfter(seq, lower))
        yield* writeEvents(1_500)
        for (const [name, cursor] of [["the root", root], ["a head before the restart", first.middle]] as const) {
          const floor = (yield* learnFloor)!
          assert.isDefined(floor, "the leader has dropped payloads")
          assert.isTrue(isAfter(floor, first.initialHead), "the window is above the restart")
          const lines = yield* checkPull(cursor, first.initialHead, rowsAfterOnDisk)
          const rowsRead = rowsAfterOnDisk(first.initialHead).filter((seq) => !isAfter(seq, floor)).length
          assertTrace(name, lines, cursor, floor, true, rowsRead)
        }
      }).pipe(onDisk(dir))
    }).pipe(Effect.provide(services), Effect.scoped), 120_000)

  // AC-7. A pull that runs after a rebase's rollback has deleted rows from the eventlog, and before the
  // rebase is offered, finds the eventlog changed under it: the leader refuses it instead of giving it a gap.
  // The tests delete rows the way `rollback` does (materialize-event.js), with no rebase offered.
  //
  // To see case 1 served with a gap without the two checks: in the installed
  // `dist/leader-thread/LeaderSyncProcessor.js` of @livestore/common, `if (endsAtFloor === false || consecutive === false)`
  // is changed to `if (false)`, in a copy that replaces the file (not in place, pnpm links it to its store),
  // and this test is run; it then fails, waiting for a refusal that doesn't come: the pull is served, with a
  // hole in what it received. The original file is put back afterwards.
  const damaged = (
    name: string,
    damage: (databases: Databases, floor: Seq) => { readonly lastRead: (rest: ReadonlyArray<Seq>) => Seq },
    served: boolean
  ) =>
    it.live(name, () =>
      inMemoryWithDatabases((databases) =>
        Effect.gen(function*() {
          yield* writeEvents(1_500)
          const floor = (yield* learnFloor)!
          assert.isDefined(floor, "the leader has dropped payloads")
          const head = yield* leaderHead
          const aboveFloor = rowsAfter(databases, floor)
          const { lastRead } = damage(databases, floor)
          const rest = rowsAfter(databases, root).filter((seq) => !isAfter(seq, floor))
          const { result, fromEventlog, refused } = yield* sayingOfPulls(Effect.gen(function*() {
            const pull = yield* startPull(root)
            if (served) {
              yield* receivedUp(pull, root, head)
              yield* Fiber.interrupt(pull.exit)
              return { exit: undefined, received: pull.received().map((event) => show(event.seqNum)) }
            }
            const exit = yield* Fiber.join(pull.exit).pipe(Effect.timeoutOption(Duration.seconds(5)))
            if (Option.isNone(exit)) {
              // Served, not refused. Say what it received, so that the hole is visible.
              yield* Effect.sleep(Duration.millis(300))
              const globals = pull.received().filter((event) => event.seqNum.client === 0).map((event) => event.seqNum.global)
              const holes = globals.flatMap((global, i) =>
                i > 0 && global !== globals[i - 1]! + 1 ? [`e${globals[i - 1]} then e${global}`] : []
              )
              return assert.fail(
                `the pull was served, not refused: ${globals.length} events from e${globals[0]} to e${globals.at(-1)} (the floor is ${show(floor)}); holes: ${holes.join("; ") || "none"}`
              )
            }
            return { exit: exit.value, received: pull.received().map((event) => show(event.seqNum)) }
          }))
          if (served) {
            assert.deepStrictEqual(refused, [])
            assert.strictEqual(fromEventlog.length, 1)
            assert.deepStrictEqual(result.received, [...rest, ...aboveFloor].map(show))
          } else {
            assert.isTrue(result.exit !== undefined && Exit.isFailure(result.exit) && Cause.hasDies(result.exit.cause), "fails with a defect")
            assert.deepStrictEqual(result.received, [], "no payload is received")
            assert.deepStrictEqual(fromEventlog, [])
            assert.strictEqual(refused.length, 1)
            assert.deepStrictEqual(refusedLine(refused[0]!), {
              reason: "eventlog_gap",
              cursor: show(root),
              floor: show(floor),
              rebase: "-",
              last: show(lastRead(rest))
            })
          }
        })
      ), 120_000)

  const eventlog = SystemTables.EVENTLOG_META_TABLE

  // 1. The rows from some point below the floor to the end are gone: the floor's own row is among them.
  damaged("refuses a pull when the rows from a point below the floor to the end are gone", ({ dbEventlog }, floor) => {
    dbEventlog.execute(`DELETE FROM ${eventlog} WHERE seqNumGlobal >= ${floor.global - 10}`)
    return { lastRead: (rest) => rest.at(-1)! }
  }, false)

  // 2. Only the rows above the floor are gone: the cached payloads above it still carry their events.
  damaged("serves a pull when only the rows above the floor are gone", ({ dbEventlog }, floor) => {
    dbEventlog.execute(`DELETE FROM ${eventlog} WHERE seqNumGlobal > ${floor.global}`)
    return { lastRead: (rest) => rest.at(-1)! }
  }, true)

  // 3. One row between the cursor and the floor is gone, the rows after it are kept: not a suffix.
  damaged("refuses a pull when one row below the floor is gone and the rows after it are kept", ({ dbEventlog }, floor) => {
    dbEventlog.execute(`DELETE FROM ${eventlog} WHERE seqNumGlobal = ${floor.global - 100} AND seqNumClient = 0`)
    return { lastRead: (rest) => rest.at(-1)! }
  }, false)
})
