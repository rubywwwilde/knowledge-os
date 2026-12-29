// A device whose pull was stopped halfway, as when a page is reloaded while its pull saves the
// events it brought. LiveStore 0.5 saves how far the backend's history goes (the backend head)
// before those events, so the device's backend head is then ahead of its eventlog, and LiveStore
// refused to start the device again, on every start (livestorejs/livestore#1532). Patched
// (patches/@livestore__common@0.5.0.patch), it moves the backend head back to the last event the
// backend is known to have, and starts: it pulls what it missed and sends what it never sent.
//
// The tests make that state on disk, as the stopped pull leaves it, and start the device on it.
// The last event another device made is known to be on the backend, since the device got it by a
// pull. The device's own events after that one are pending again, and those the backend has come
// back as equal. These tests run on LiveStore's mock backend; apps/server's SyncServer.test.ts runs
// one against the Knowledge OS server.
import { NodeFileSystem, NodePath } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { makeMockSyncBackend } from "@livestore/common/sync"
import { State } from "@livestore/livestore"
import { Effect, FileSystem, Layer, Schema } from "effect"
import { LakeStore } from "./LakeStore.ts"
import { makeLakeSchema } from "./Schema.ts"
import { Objects } from "./operations/index.ts"
import {
  allRows,
  eventually,
  has,
  type OnDevice,
  sayingOfBackendHead,
  settled,
  stopPullHalfway,
  storeFile,
  syncedDevice,
  timesCreated
} from "./testing.ts"

type Device = Effect.Success<ReturnType<typeof syncedDevice>>
type Backend = Effect.Success<ReturnType<typeof makeMockSyncBackend>>

const hasAll = (on: OnDevice, ...ids: ReadonlyArray<string>) =>
  Effect.map(Effect.forEach(ids, (id) => has(on, id)), (found) => found.every(Boolean))

// How many times the backend's history creates an object named `name`, as a new device that
// pulls the whole history has it (`timesCreated`), once that device has the objects `ids`.
const timesInHistory = (backend: Backend, name: string, ...ids: ReadonlyArray<string>) =>
  Effect.gen(function*() {
    const dir = yield* tempDir
    yield* Effect.scoped(Effect.gen(function*() {
      const tablet = yield* syncedDevice(backend, "tablet", { dir })
      yield* eventually(hasAll(tablet.run, ...ids))
      yield* settled(tablet.run)
    }))
    return yield* timesCreated(dir, name)
  })

// The laptop's schema has a client document, as the web app's has its tabs' state
// (apps/web/src/screen/tables.ts). Its events stay on the laptop: client-only events, among the
// laptop's own pending ones.
const note = State.SQLite.clientDocument({
  name: "note",
  schema: Schema.Struct({ text: Schema.String }),
  default: { value: { text: "" } }
})
const withDocuments = makeLakeSchema({ note })

const writeNote = (on: OnDevice, text: string) =>
  on(LakeStore.use((store) => Effect.sync(() => store.setDocument(note.set({ text }, "laptop")))))

// The laptop's Lake is on disk in `dir`; each phase starts it and stops it again.
const onLaptop = <A, E, R>(backend: Backend, dir: string, phase: (laptop: Device) => Effect.Effect<A, E, R>) =>
  sayingOfBackendHead(Effect.scoped(Effect.flatMap(syncedDevice(backend, "laptop", { dir, schema: withDocuments }), phase)))

const tempDir = Effect.gen(function*() {
  const fs = yield* FileSystem.FileSystem
  return yield* fs.makeTempDirectoryScoped({ prefix: "knowledge-os-restart-" })
})

const services = Layer.merge(NodeFileSystem.layer, NodePath.layer)

describe("Starting after a pull was stopped halfway", () => {
  // The last event the laptop has is the phone's, so nothing of its own is pending.
  it.live("moves the backend head back to the last event another device made, and pulls what it missed", () =>
    Effect.gen(function*() {
      const backend = yield* makeMockSyncBackend({ startConnected: true })
      const dir = yield* tempDir
      const phone = yield* syncedDevice(backend, "phone")
      const { result: lastFromPhone } = yield* onLaptop(backend, dir, (laptop) =>
        Effect.gen(function*() {
          yield* laptop.run(Objects.create({ name: "Notes on Dune" }))
          yield* settled(laptop.run)
          const dune = yield* phone.run(Objects.create({ name: "Dune" }))
          const head = (yield* settled(phone.run)).upstreamHead.global
          yield* eventually(has(laptop.run, dune.id))
          yield* settled(laptop.run)
          return head
        }))

      const messiah = yield* phone.run(Objects.create({ name: "Dune Messiah" }))
      const children = yield* phone.run(Objects.create({ name: "Children of Dune" }))
      yield* stopPullHalfway(dir, (yield* settled(phone.run)).upstreamHead.global)

      const { said } = yield* onLaptop(backend, dir, (laptop) =>
        Effect.gen(function*() {
          yield* eventually(hasAll(laptop.run, messiah.id, children.id))
          // And it goes on syncing both ways.
          const god = yield* laptop.run(Objects.create({ name: "God Emperor of Dune" }))
          yield* eventually(has(phone.run, god.id))
        }))
      assert.strictEqual(said.length, 1)
      assert.include(said[0], `moved it back to ${lastFromPhone}, the last event known to be on the backend, with 0 pending after it.`)
    }).pipe(Effect.scoped, Effect.provide(services)), 30_000)

  // The phone's events take the numbers the laptop's offline event has, and go past them, so the
  // stopped pull would have rebased it.
  it.live("keeps a change made offline, and sends it", () =>
    Effect.gen(function*() {
      const backend = yield* makeMockSyncBackend({ startConnected: true })
      const dir = yield* tempDir
      const phone = yield* syncedDevice(backend, "phone")
      const dune = yield* phone.run(Objects.create({ name: "Dune" }))
      const { result: notes } = yield* onLaptop(backend, dir, (laptop) =>
        Effect.gen(function*() {
          yield* eventually(has(laptop.run, dune.id))
          yield* settled(laptop.run)
          yield* laptop.online(false)
          return yield* laptop.run(Objects.create({ name: "Notes on Dune" }))
        }))

      const messiah = yield* phone.run(Objects.create({ name: "Dune Messiah" }))
      const children = yield* phone.run(Objects.create({ name: "Children of Dune" }))
      yield* stopPullHalfway(dir, (yield* settled(phone.run)).upstreamHead.global)

      const { said } = yield* onLaptop(backend, dir, (laptop) =>
        Effect.gen(function*() {
          assert.isTrue(yield* has(laptop.run, notes.id), "the offline change is still on the laptop")
          yield* eventually(hasAll(laptop.run, messiah.id, children.id))
          yield* eventually(has(phone.run, notes.id))
          yield* eventually(Effect.gen(function*() {
            return JSON.stringify(yield* laptop.run(allRows)) === JSON.stringify(yield* phone.run(allRows))
          }))
          yield* settled(laptop.run)
        }))
      assert.strictEqual(said.length, 1)
      assert.include(said[0], "pending after it; rebuilding the state")
      assert.strictEqual(yield* timesInHistory(backend, "Notes on Dune", notes.id), 1, "the offline change is in the history once")
    }).pipe(Effect.scoped, Effect.provide(services)), 30_000)

  // The laptop's last events are its own: a client document's, one the backend already has, then
  // one made offline. The last two are sent again; the first comes back as equal, and only the
  // second is rebased, though the client document's event comes before both.
  it.live("sends its own events after the other device's again, and each ends in the history once", () =>
    Effect.gen(function*() {
      const backend = yield* makeMockSyncBackend({ startConnected: true })
      const dir = yield* tempDir
      const phone = yield* syncedDevice(backend, "phone")
      const dune = yield* phone.run(Objects.create({ name: "Dune" }))
      const { result: [sent, unsent] } = yield* onLaptop(backend, dir, (laptop) =>
        Effect.gen(function*() {
          yield* eventually(has(laptop.run, dune.id))
          yield* writeNote(laptop.run, "Reading Dune")
          const sent = yield* laptop.run(Objects.create({ name: "Notes on Dune" }))
          yield* settled(laptop.run)
          yield* eventually(has(phone.run, sent.id))
          yield* laptop.online(false)
          const unsent = yield* laptop.run(Objects.create({ name: "More notes on Dune" }))
          return [sent, unsent] as const
        }))

      const messiah = yield* phone.run(Objects.create({ name: "Dune Messiah" }))
      yield* phone.run(Objects.create({ name: "Children of Dune" }))
      yield* stopPullHalfway(dir, (yield* settled(phone.run)).upstreamHead.global)

      const { said } = yield* onLaptop(backend, dir, (laptop) =>
        Effect.gen(function*() {
          yield* eventually(has(laptop.run, messiah.id))
          yield* eventually(has(phone.run, unsent.id))
          yield* settled(laptop.run)
        }))
      // The event the backend already has is among the pending ones, as this test needs: were it
      // known to be on the backend, nothing here would line up pending events with pulled ones.
      assert.strictEqual(said.length, 1)
      assert.isAtLeast(Number(/with (\d+) pending/.exec(said[0] ?? "")?.[1]), 2)
      assert.strictEqual(yield* timesInHistory(backend, "Notes on Dune", sent.id, unsent.id), 1, `${sent.id} is in the history once`)
      assert.strictEqual(yield* timesInHistory(backend, "More notes on Dune", unsent.id), 1, `${unsent.id} is in the history once`)
      assert.strictEqual(yield* timesInHistory(backend, "Dune Messiah", messiah.id), 1)
    }).pipe(Effect.scoped, Effect.provide(services)), 30_000)

  // A tab can link its change to the one before under another rebase generation than the leader saved
  // that one with. The two are pending together when the head is moved back.
  it.live("starts with a change that was linked to the one before under another generation", () =>
    Effect.gen(function*() {
      const backend = yield* makeMockSyncBackend({ startConnected: true })
      const dir = yield* tempDir
      const phone = yield* syncedDevice(backend, "phone")
      const dune = yield* phone.run(Objects.create({ name: "Dune" }))
      const { result: notes } = yield* onLaptop(backend, dir, (laptop) =>
        Effect.gen(function*() {
          yield* eventually(has(laptop.run, dune.id))
          const notes = yield* laptop.run(Objects.create({ name: "Notes on Dune" }))
          yield* writeNote(laptop.run, "Reading Dune")
          yield* settled(laptop.run)
          yield* eventually(has(phone.run, notes.id))
          return notes
        }))
      yield* Effect.scoped(Effect.map(storeFile(dir, "eventlog"), (file) => {
        const { changes } = file.prepare("UPDATE eventlog SET parentSeqNumRebaseGeneration = parentSeqNumRebaseGeneration + 1 WHERE seqNumClient = 1 AND seqNumGlobal = (SELECT max(seqNumGlobal) FROM eventlog)").run()
        assert.strictEqual(Number(changes), 1, "the note's event is linked to the change before it")
      }))
      const messiah = yield* phone.run(Objects.create({ name: "Dune Messiah" }))
      yield* phone.run(Objects.create({ name: "Children of Dune" }))
      yield* stopPullHalfway(dir, (yield* settled(phone.run)).upstreamHead.global)

      yield* onLaptop(backend, dir, (laptop) =>
        Effect.gen(function*() {
          yield* eventually(has(laptop.run, messiah.id))
          const god = yield* laptop.run(Objects.create({ name: "God Emperor of Dune" }))
          yield* eventually(has(phone.run, god.id))
        }))
      assert.strictEqual(yield* timesInHistory(backend, "Notes on Dune", notes.id), 1, "the change is in the history once")
    }).pipe(Effect.scoped, Effect.provide(services)), 30_000)

  // A rebase first rolls the offline change back, by its changeset, and the stopped pull may have
  // been in the middle of that: here the change is gone from the tables and its changeset is
  // deleted, but it is still in the eventlog. The state is rebuilt from the eventlog, so the
  // change is back, and it is rebased and sent once.
  it.live("brings back a change the stopped pull was rolling back, and sends it once", () =>
    Effect.gen(function*() {
      const backend = yield* makeMockSyncBackend({ startConnected: true })
      const dir = yield* tempDir
      const phone = yield* syncedDevice(backend, "phone")
      const dune = yield* phone.run(Objects.create({ name: "Dune" }))
      const { result: notes } = yield* onLaptop(backend, dir, (laptop) =>
        Effect.gen(function*() {
          yield* eventually(has(laptop.run, dune.id))
          yield* settled(laptop.run)
          yield* laptop.online(false)
          return yield* laptop.run(Objects.create({ name: "Notes on Dune" }))
        }))
      const messiah = yield* phone.run(Objects.create({ name: "Dune Messiah" }))
      yield* phone.run(Objects.create({ name: "Children of Dune" }))
      yield* stopPullHalfway(dir, (yield* settled(phone.run)).upstreamHead.global)
      yield* Effect.scoped(Effect.gen(function*() {
        const state = yield* storeFile(dir, "state")
        state.prepare("DELETE FROM objects WHERE id = ?").run(notes.id)
        state.prepare("DELETE FROM __livestore_session_changeset").run()
      }))

      yield* onLaptop(backend, dir, (laptop) =>
        Effect.gen(function*() {
          assert.isTrue(yield* has(laptop.run, notes.id), "the change is back on the laptop")
          yield* eventually(has(laptop.run, messiah.id))
          yield* eventually(has(phone.run, notes.id))
          yield* eventually(Effect.gen(function*() {
            return JSON.stringify(yield* laptop.run(allRows)) === JSON.stringify(yield* phone.run(allRows))
          }))
          yield* settled(laptop.run)
        }))
      assert.strictEqual(yield* timesInHistory(backend, "Notes on Dune", notes.id), 1, "the change is in the history once")
    }).pipe(Effect.scoped, Effect.provide(services)), 30_000)

  // The laptop's last event is its own, and the backend gave it sync metadata when it confirmed it
  // (LiveStore records that on some of a device's own events, not all; the mock backend gives none,
  // so the test writes it as the Knowledge OS server would have). That event is known to be on the
  // backend, so nothing of the laptop's own is pending.
  it.live("moves the backend head back to its own last event the backend gave metadata", () =>
    Effect.gen(function*() {
      const backend = yield* makeMockSyncBackend({ startConnected: true })
      const dir = yield* tempDir
      const phone = yield* syncedDevice(backend, "phone")
      const dune = yield* phone.run(Objects.create({ name: "Dune" }))
      const { result: ownHead } = yield* onLaptop(backend, dir, (laptop) =>
        Effect.gen(function*() {
          yield* eventually(has(laptop.run, dune.id))
          yield* laptop.run(Objects.create({ name: "Notes on Dune" }))
          return (yield* settled(laptop.run)).localHead.global
        }))
      const messiah = yield* phone.run(Objects.create({ name: "Dune Messiah" }))
      yield* stopPullHalfway(dir, (yield* settled(phone.run)).upstreamHead.global)
      yield* Effect.scoped(Effect.gen(function*() {
        const eventlog = yield* storeFile(dir, "eventlog")
        eventlog.prepare("UPDATE eventlog SET syncMetadataJson = ? WHERE seqNumGlobal = ? AND seqNumClient = 0")
          .run(JSON.stringify({ _tag: "Some", value: { createdAt: "confirmed" } }), ownHead)
      }))

      const { said } = yield* onLaptop(backend, dir, (laptop) => eventually(has(laptop.run, messiah.id)))
      assert.strictEqual(said.length, 1)
      assert.include(said[0], `moved it back to ${ownHead}, the last event known to be on the backend, with 0 pending after it.`)
    }).pipe(Effect.scoped, Effect.provide(services)), 30_000)

  // A device's first pull, stopped after it saved the backend head and before any event: its
  // eventlog is empty, and its tables have what it had drawn. It pulls the whole history again.
  it.live("starts again after its first pull was stopped before it saved any event", () =>
    Effect.gen(function*() {
      const backend = yield* makeMockSyncBackend({ startConnected: true })
      const dir = yield* tempDir
      const phone = yield* syncedDevice(backend, "phone")
      const dune = yield* phone.run(Objects.create({ name: "Dune" }))
      yield* onLaptop(backend, dir, (laptop) =>
        Effect.gen(function*() {
          yield* eventually(has(laptop.run, dune.id))
          yield* settled(laptop.run)
        }))
      const head = (yield* settled(phone.run)).upstreamHead.global
      yield* Effect.scoped(Effect.gen(function*() {
        const eventlog = yield* storeFile(dir, "eventlog")
        eventlog.exec("DELETE FROM eventlog")
      }))
      yield* stopPullHalfway(dir, head)

      const { said } = yield* onLaptop(backend, dir, (laptop) =>
        Effect.gen(function*() {
          yield* eventually(has(laptop.run, dune.id))
          yield* settled(laptop.run)
        }))
      assert.strictEqual(said.length, 1)
      assert.include(said[0], "was ahead of the eventlog (0); moved it back to 0")
      assert.strictEqual(yield* timesCreated(dir, "Dune"), 1)
    }).pipe(Effect.scoped, Effect.provide(services)), 30_000)

  // A pull commits the tables before the eventlog, and here it stopped between the two: the tables
  // say they have the phone's new events, the eventlog doesn't. Nothing of the laptop's own is
  // pending, but the tables are rebuilt, so the pull doesn't apply those events to them twice. A
  // row no event makes stands for what the tables got ahead with: only a rebuild takes it away.
  it.live("rebuilds the tables when they are ahead of the eventlog", () =>
    Effect.gen(function*() {
      const backend = yield* makeMockSyncBackend({ startConnected: true })
      const dir = yield* tempDir
      const phone = yield* syncedDevice(backend, "phone")
      yield* onLaptop(backend, dir, (laptop) =>
        Effect.gen(function*() {
          // The laptop's own first events are on the backend before the phone's, so the last event it has is the phone's.
          yield* settled(laptop.run)
          const dune = yield* phone.run(Objects.create({ name: "Dune" }))
          yield* eventually(has(laptop.run, dune.id))
          yield* settled(laptop.run)
        }))
      const messiah = yield* phone.run(Objects.create({ name: "Dune Messiah" }))
      const head = (yield* settled(phone.run)).upstreamHead.global
      yield* stopPullHalfway(dir, head)
      const ghost = "object-no-event-made"
      yield* Effect.scoped(Effect.gen(function*() {
        const state = yield* storeFile(dir, "state")
        state.prepare("UPDATE __livestore_state_head SET seqNumGlobal = ?, seqNumClient = 0").run(head)
        state.exec("CREATE TEMP TABLE ghost AS SELECT * FROM objects LIMIT 1")
        state.prepare("UPDATE ghost SET id = ?").run(ghost)
        state.exec("INSERT INTO objects SELECT * FROM ghost")
      }))

      const { said } = yield* onLaptop(backend, dir, (laptop) =>
        Effect.gen(function*() {
          yield* eventually(has(laptop.run, messiah.id))
          yield* settled(laptop.run)
          assert.isFalse(yield* has(laptop.run, ghost), "the tables were rebuilt from the eventlog")
        }))
      assert.strictEqual(said.length, 1)
      assert.include(said[0], `with 0 pending after it; rebuilding the state (at ${head}) from the eventlog`)
      assert.strictEqual(yield* timesCreated(dir, "Dune Messiah"), 1)
    }).pipe(Effect.scoped, Effect.provide(services)), 30_000)

  // The laptop's own change: LiveStore commits it to the tables and then to the eventlog, and here the laptop was
  // stopped between the two, as the end of a killed server's process can be. The change was never confirmed, and no
  // other device can get it, so the tables go back to the eventlog. The other way round, tables older than the eventlog
  // (an earlier version's file, read again after going back to that version) are built again too.
  it.live("goes back to the eventlog when it was stopped between its own two saves", () =>
    Effect.gen(function*() {
      const backend = yield* makeMockSyncBackend({ startConnected: true })
      const dir = yield* tempDir
      const phone = yield* syncedDevice(backend, "phone")
      const { result: [kept, cut] } = yield* onLaptop(backend, dir, (laptop) =>
        Effect.gen(function*() {
          const kept = yield* laptop.run(Objects.create({ name: "Dune" }))
          yield* eventually(has(phone.run, kept.id))
          yield* settled(laptop.run)
          yield* laptop.online(false)
          return [kept, yield* laptop.run(Objects.create({ name: "Notes on Dune" }))] as const
        }))
      yield* Effect.scoped(Effect.gen(function*() {
        const eventlog = yield* storeFile(dir, "eventlog")
        eventlog.prepare("DELETE FROM eventlog WHERE json_extract(argsJson, '$.id') = ?").run(cut.id)
      }))

      const { result: again, rebuilt } = yield* onLaptop(backend, dir, (laptop) =>
        Effect.gen(function*() {
          assert.isTrue(yield* has(laptop.run, kept.id), "what the eventlog has is still there")
          assert.isFalse(yield* has(laptop.run, cut.id), "the change that reached only the tables is gone")
          const again = yield* laptop.run(Objects.create({ name: "Notes on Dune" }))
          yield* eventually(has(phone.run, again.id))
          yield* settled(laptop.run)
          assert.strictEqual(JSON.stringify(yield* laptop.run(allRows)), JSON.stringify(yield* phone.run(allRows)))
          return again
        }))
      assert.strictEqual(rebuilt, 1, "the start after the cut rebuilt the tables once")
      assert.strictEqual(yield* timesInHistory(backend, "Notes on Dune", again.id), 1)

      // A start where the two ends agree rebuilds nothing.
      const ordinary = yield* onLaptop(backend, dir, (laptop) => has(laptop.run, again.id))
      assert.isTrue(ordinary.result)
      assert.strictEqual(ordinary.rebuilt, 0, "a healthy start does not rebuild")

      yield* Effect.scoped(Effect.gen(function*() {
        const state = yield* storeFile(dir, "state")
        state.prepare("DELETE FROM objects WHERE id = ?").run(again.id)
        state.exec("UPDATE __livestore_state_head SET seqNumGlobal = seqNumGlobal - 1")
      }))
      yield* onLaptop(backend, dir, (laptop) =>
        Effect.map(has(laptop.run, again.id), (there) => assert.isTrue(there, "tables older than the eventlog are built again")))
    }).pipe(Effect.scoped, Effect.provide(services)), 30_000)
})
