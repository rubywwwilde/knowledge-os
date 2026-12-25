// What every operation (operations/) shares: this device's reads (Read.ts), the clock, the
// one-write-at-a-time permit, and `commit`, which stamps an operation's events and commits them
// together. Internal to the package: outside it, the Lake changes only through an operation.
import { EventSequenceNumber, type LiveStoreEvent } from "@livestore/livestore"
import { Clock, Context, Crypto, Duration, Effect, Layer, Ref, Schedule, Schema, Semaphore } from "effect"
import { Caller } from "./Caller.ts"
import { later, tick, type Timestamp, zero } from "./Hlc.ts"
import { makeRead, type Read } from "./Read.ts"
import type { Meta, schema } from "./Schema.ts"
import { Store, StoreStopped } from "./Store.ts"

// When an operation returns. "disk": once the leader has the events on disk, so a process that
// exits right after an operation keeps them; the server and the tests. "local": once the events
// are in this device's tables, without waiting for the disk; the browser, where waiting cost a
// frame per change and LiveStore warns before a page with unsaved events is left
// (docs/architecture.md).
export type Durability = "local" | "disk"

type EventInput = LiveStoreEvent.Input.ForSchema<typeof schema>

// An event before `commit` stamps it with its timestamp, channel, client,
// person, operation and run.
// The operations build drafts, so no event can leave without them.
type Unstamped<A> = A extends unknown ? Omit<A, keyof Meta> : never
export type Draft = EventInput extends infer E ? E extends { readonly name: infer N; readonly args: infer A }
  ? { readonly name: N; readonly args: Unstamped<A> }
  : never : never

export const draft = <N extends Draft["name"]>(name: N, args: Extract<Draft, { readonly name: N }>["args"]): Draft =>
  ({ name, args }) as Draft

// What an operation's body works with (operations/internal/operation.ts): a Read of its own for
// the checks before its commit, `commit`, and new IDs.
export interface LakeService {
  readonly read: Read
  // Stamps the drafts and commits them as one commit (see `Lake.layer`).
  readonly commit: (...drafts: ReadonlyArray<Draft>) => Effect.Effect<void, never, Caller>
  readonly newId: Effect.Effect<string>
}

export class Lake extends Context.Service<Lake, {
  // A Read of this device's tables, read synchronously. A Read keeps what nearly every rule asks
  // for, so each operation takes a fresh one.
  readonly makeRead: () => Read
  readonly commit: LakeService["commit"]
  readonly newId: Effect.Effect<string>
  // Runs an operation alone: no other operation on this device can commit between its checks
  // and its own commit. Operations never call each other, so it is never taken twice.
  readonly exclusive: <A, E, R>(effect: Effect.Effect<A, E, R>) => Effect.Effect<A, E, R>
}>()("knowledge-os/lake/Lake") {
  static readonly layer = (durability: Durability) =>
    Layer.effect(
      Lake,
      Effect.gen(function*() {
        const store = yield* Store
        const stopped = yield* StoreStopped
        const crypto = yield* Crypto.Crypto
        const clockRead = makeRead(store)
        const writes = yield* Semaphore.make(1)
        const newId = crypto.randomUUIDv7().pipe(Effect.orDie)

        // The hybrid logical clock (docs/events.md, "The clock"). The device ID
        // is LiveStore's client ID with the session ID, because the browser tabs
        // of one client share a client ID and each runs its own clock.
        const device = `${store.clientId}/${store.sessionId}`
        const lastMade = yield* Ref.make<Timestamp>(zero)
        // A timestamp after every one this device has made or seen, so a change
        // made here wins over every stored value, even one from a device whose
        // clock runs ahead.
        //
        // What it has seen is one row, which every event this device applies raises (Schema.ts,
        // `clock`), so reading it takes the same time however many rows the Lake holds. What it
        // has made is kept here as well: the events of one commit are stamped before any of them
        // reaches the tables, and the device's own timestamps then go forward whatever the
        // tables hold.
        const nextAt = Effect.gen(function*() {
          const now = yield* Clock.currentTimeMillis
          const seen = clockRead.latestStamp() ?? zero
          return yield* Ref.modify(lastMade, (made) => {
            const at = tick(later(made, seen), now, device)
            return [at, at]
          })
        })

        // Commits the drafts as one commit. A commit whose materializer fails
        // returns normally and shuts the store down at once (LiveStore 0.5's
        // `commit`), so the head can't be read after it; a store that stopped,
        // or whose local head hasn't moved, didn't apply the commit, and that
        // is caught here, as a defect (CommitNotApplied).
        //
        // With "disk", it returns once the leader has them on disk, so a
        // process that stops right after an operation keeps what it committed.
        // A leader whose materializer fails stops the store instead of
        // confirming: the wait sees that within a millisecond and fails with
        // CommitNotApplied too, rather than at its timeout.
        // It waits until nothing of this session is pending. On the server that is the operation's
        // own events, since operations run one at a time and the server commits no client
        // documents. The leader tells the session of another device's events before it writes
        // them, so the head alone can pass this operation's number too early.
        //
        // LiveStore's types promise only that `upstreamHead` is what the leader has confirmed.
        // That this means "on disk" rests on 0.5.0's leader, which writes the event log before it
        // confirms its own events; for events pulled from another device it tells the session
        // first and writes after. The status is polled rather
        // than read from `syncStatusStream`, because that stream reads one shared
        // queue and concurrent subscribers split its updates (found in teloi).
        //
        // Each event gets its own timestamp from the clock, in commit order, and
        // the caller's channel, client and person. One commit is one operation
        // (docs/events.md), so all its events share a new operation ID, and the
        // caller's run when it has one.
        const commit = Effect.fnUntraced(function*(...drafts: ReadonlyArray<Draft>) {
          if (drafts.length === 0) return
          const caller = yield* Caller
          const operation = yield* newId
          const shared = {
            channel: caller.channel,
            client: caller.client,
            person: caller.person,
            operation,
            ...(caller.run === null ? {} : { run: caller.run })
          }
          const inputs: Array<EventInput> = []
          for (const { args, name } of drafts) {
            const at = yield* nextAt
            // Adding the fields a draft leaves out gives the event's args.
            inputs.push({ name, args: { ...args, at, ...shared } } as EventInput)
          }
          const committed = yield* Effect.sync(() => {
            const before = globalSeq(store.syncStatus().localHead)
            store.commit(...inputs)
            if (stopped.isStopped()) throw new CommitNotApplied({ message: "The store stopped during the commit." })
            const after = globalSeq(store.syncStatus().localHead)
            if (after <= before) throw new CommitNotApplied({ message: "The commit did not advance the local head." })
            return after
          })
          if (durability === "local") return
          yield* Effect.sync(() => {
            if (stopped.isStopped()) throw new CommitNotApplied({ message: "The store stopped before the commit was on disk." })
            // Nothing of this session may still be pending: the head alone can pass the number early.
            const status = store.syncStatus()
            return status.pendingCount === 0 && globalSeq(status.upstreamHead) >= committed
          }).pipe(
            Effect.repeat({ until: (persisted) => persisted, schedule: Schedule.spaced(Duration.millis(1)) }),
            Effect.timeout(Duration.seconds(10)),
            Effect.orDie
          )
        })

        return Lake.of({
          makeRead: () => makeRead(store),
          commit,
          newId,
          exclusive: writes.withPermit
        })
      })
    )
}

// A commit LiveStore didn't apply, or whose leader stopped before it had it on disk: a
// materializer failed, so the store is stopping, and why is the cause LakeStore's `stopped`
// completes with. Raised as a defect; the server looks for it to
// log that cause (apps/server/src/LakeStoreError.ts).
export class CommitNotApplied extends Schema.TaggedError<CommitNotApplied>()("CommitNotApplied", {
  message: Schema.String
}) {}

// Sync status heads are strings in LiveStore's notation. Only the global part
// orders events across the leader boundary.
const globalSeq = (head: string): number => EventSequenceNumber.Client.fromString(head).global
