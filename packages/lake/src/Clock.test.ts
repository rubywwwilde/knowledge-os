import { NodeFileSystem, NodePath } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { type LiveStoreEvent, StoreInternalsSymbol } from "@livestore/livestore"
import { Duration, Effect, FileSystem, Layer, Path, Schedule } from "effect"
import { DatabaseSync } from "node:sqlite"
import { Caller, owner } from "./Caller.ts"
import { fromKey, isLater, key, tick, type Timestamp, zero } from "./Hlc.ts"
import { Store } from "./Store.ts"
import { relationId } from "./RelationId.ts"
import { clock, events, type Meta, relationEnds, type schema } from "./Schema.ts"
import { SystemTypeId } from "./SystemObjects.ts"
import { allRows, commit, inMemory, madeAt, onDisk, reading, remote } from "./testing.ts"
import { Objects, RelationClasses, Relations, Types } from "./operations/index.ts"
import { Reads } from "./queries/index.ts"

type EventInput = LiveStoreEvent.Input.ForSchema<typeof schema>

const at = (time: number, device: string, counter = 0): Timestamp => ({ time, counter, device })
const by = (time: number, device: string) => madeAt(at(time, device))

// The latest timestamp this device has applied, as its tables keep it (Schema.ts, `clock`).
const latest = Store.use((store) => Effect.sync(() => store.query(clock.where({ id: 0 }).first())?.latest))

const orderKey = (id: string, place: 0 | 1) =>
  Store.use((store) => Effect.sync(() => store.query(relationEnds.where({ relationId: id, place }).first())?.order))

describe("Hybrid logical clock", () => {
  it("moves forward with the device's clock, and raises the counter when the clock stands still or goes back", () => {
    const first = tick(zero, 1000, "d")
    assert.deepStrictEqual(first, at(1000, "d"))
    assert.deepStrictEqual(tick(first, 1000, "d"), at(1000, "d", 1))
    assert.deepStrictEqual(tick(at(1000, "d", 1), 400, "d"), at(1000, "d", 2))
    assert.deepStrictEqual(tick(at(1000, "d", 2), 1001, "d"), at(1001, "d"))
    // Timestamps received from another device count too.
    assert.deepStrictEqual(tick(at(5000, "other", 3), 1001, "d"), at(5000, "d", 4))
  })

  it("orders timestamps by time, then counter, then device, and never calls two different ones equal", () => {
    const ordered = [at(1, "b"), at(2, "a"), at(2, "a", 1), at(2, "b", 1), at(10, "a"), at(9_000_000_000_000, "a")]
    for (const [i, a] of ordered.entries()) {
      for (const [j, b] of ordered.entries()) {
        assert.strictEqual(isLater(key(a), key(b)), i > j, `${JSON.stringify(a)} vs ${JSON.stringify(b)}`)
      }
    }
    // A number from another device outside the usual range still has a key of
    // the same width, so it still compares.
    assert.isTrue(isLater(key(at(1, "a")), key(at(-5, "a"))))
    assert.strictEqual(key(at(-5, "a")).length, key(at(5, "a")).length)
  })
})

// Every block commits and waits for the leader to write to disk, which runs on
// the real clock.
describe("What every event records", () => {
  it.live("stamps every event with its own timestamp, the device, the caller and its operation", () =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const path = yield* Path.Path
      const dir = yield* fs.makeTempDirectoryScoped({ prefix: "knowledge-os-lake-" })
      const device = yield* onDisk(dir)(Effect.gen(function*() {
        const books = yield* Types.create({ name: "books" })
        const films = yield* Types.create({ name: "films" })
        const dune = yield* Objects.create({ name: "Dune", typeId: books.id })
        // Two events in one operation.
        yield* Objects.setType({ id: dune.id, typeId: films.id }).pipe(
          Effect.provideService(Caller, { channel: "mcp", client: "Claude Code", person: "person:someone", run: null })
        )
        // Two operations in one run of the folder watch.
        const folder = { channel: "folder", client: null, person: owner, run: "run-1" } as const
        yield* Objects.create({ name: "Dune.epub" }).pipe(Effect.provideService(Caller, folder))
        yield* Objects.create({ name: "Dune.pdf" }).pipe(Effect.provideService(Caller, folder))
        return yield* Store.use((store) => Effect.sync(() => `${store.clientId}/${store.sessionId}`))
      }))

      const store = path.join(dir, (yield* fs.readDirectory(dir))[0]!)
      const file = (yield* fs.readDirectory(store)).find((name) => name.startsWith("eventlog") && name.endsWith(".db"))!
      const db = new DatabaseSync(path.join(store, file))
      const rows = db.prepare("SELECT name, argsJson FROM eventlog ORDER BY seqNumGlobal").all()
        .map((row) => ({ name: String(row["name"]), args: JSON.parse(String(row["argsJson"])) }))
      db.close()

      // The built-in objects come first, all stamped alike, by no person, in no operation or run.
      // The move of a system type that moved is stamped one counter later (LakeStore.ts).
      const system = rows.filter((row) => row.args.channel === "system")
      assert.isNotEmpty(system)
      assert.isTrue(
        system.every((row) =>
          key(row.args.at) === key(row.name === "v1.TypeSupertypeChanged" ? { ...zero, counter: 1 } : zero) &&
          row.args.client === null && row.args.person === null &&
          !("operation" in row.args) && !("run" in row.args)
        )
      )
      const made = rows.filter((row) => row.args.channel !== "system")
      assert.deepStrictEqual(made.map((row) => row.name), [
        "v1.ObjectCreated", "v1.ObjectCreated", "v1.ObjectCreated", "v1.ObjectTypeAdded", "v1.ObjectTypeRemoved",
        "v1.ObjectCreated", "v1.ObjectCreated"
      ])
      assert.deepStrictEqual(made.map((row) => [row.args.channel, row.args.client, row.args.person]), [
        ["ui", null, owner], ["ui", null, owner], ["ui", null, owner],
        ["mcp", "Claude Code", "person:someone"], ["mcp", "Claude Code", "person:someone"],
        ["folder", null, owner], ["folder", null, owner]
      ])
      assert.isTrue(made.every((row) => row.args.at.device === device))

      // One operation per commit: setType's two events share one, every other event has its own.
      const operations = made.map((row) => row.args.operation)
      assert.isTrue(operations.every((operation) => typeof operation === "string"))
      assert.strictEqual(operations[3], operations[4])
      assert.strictEqual(new Set(operations).size, made.length - 1)
      // Only the folder watch's events carry a run, the same for both of its operations.
      assert.deepStrictEqual(made.map((row) => row.args.run), [
        undefined, undefined, undefined, undefined, undefined, "run-1", "run-1"
      ])
      assert.isTrue(made.slice(0, 5).every((row) => !("run" in row.args)))
      // Every timestamp is later than the one before, also within one commit.
      for (let i = 1; i < made.length; i++) {
        assert.isTrue(isLater(key(made[i]!.args.at), key(made[i - 1]!.args.at)))
      }
    }).pipe(Effect.scoped, Effect.provide(Layer.merge(NodeFileSystem.layer, NodePath.layer))))
})

describe("The later change wins", () => {
  // The laptop renames Dune offline in the morning, the phone in the evening.
  // The laptop's event reaches this device last but loses.
  it.live("keeps the later name, supertype and trash mark, whatever arrives last", () =>
    inMemory(Effect.gen(function*() {
      const books = yield* Types.create({ name: "books" })
      const media = yield* Types.create({ name: "media" })
      const resources = yield* Types.create({ name: "resources" })
      const dune = yield* Objects.create({ name: "Dune", typeId: books.id })
      const morning = 4_000_000_000_000
      const evening = morning + 10 * 3600_000
      yield* commit(events.objectRenamed({ id: dune.id, name: "Dune (phone)", ...by(evening, "phone") }))
      yield* commit(events.objectRenamed({ id: dune.id, name: "Dune (laptop)", ...by(morning, "laptop") }))
      assert.strictEqual((yield* Reads.get(dune.id)).name, "Dune (phone)")

      yield* commit(events.typeSupertypeChanged({ id: books.id, supertypeId: media.id, ...by(evening, "phone") }))
      yield* commit(events.typeSupertypeChanged({ id: books.id, supertypeId: resources.id, ...by(morning, "laptop") }))
      assert.strictEqual((yield* Reads.get(books.id)).supertypeId, media.id)

      yield* commit(events.objectTrashed({ id: dune.id, ...by(evening, "phone") }))
      yield* commit(events.objectRestored({ id: dune.id, ...by(morning, "laptop") }))
      assert.isTrue((yield* Reads.get(dune.id)).trashed)

      // Same time on two devices: the device ID decides.
      yield* commit(events.objectRenamed({ id: dune.id, name: "from b", ...by(evening + 1, "b") }))
      yield* commit(events.objectRenamed({ id: dune.id, name: "from a", ...by(evening + 1, "a") }))
      assert.strictEqual((yield* Reads.get(dune.id)).name, "from b")
    })))

  it.live("keeps the later order key on each side", () =>
    inMemory(Effect.gen(function*() {
      const { properties: [author], relationClass } = yield* RelationClasses.create({
        name: "authorship",
        places: [{ name: "Author" }, { name: "Books" }]
      })
      const dune = yield* Objects.create({ name: "Dune" })
      const herbert = yield* Objects.create({ name: "Frank Herbert" })
      const relation = yield* Relations.link({ relationClassId: relationClass.id, objectIds: [herbert.id, dune.id] })
      yield* commit(events.relationMoved({ id: relation.id, place: 0, order: "a7", ...by(4_000_000_000_002, "phone") }))
      yield* commit(events.relationMoved({ id: relation.id, place: 0, order: "a5", ...by(4_000_000_000_001, "laptop") }))
      assert.strictEqual(yield* orderKey(relation.id, 0), "a7")
      // The other side keeps its own key and its own timestamp.
      yield* commit(events.relationMoved({ id: relation.id, place: 1, order: "a3", ...by(4_000_000_000_000, "laptop") }))
      assert.strictEqual(yield* orderKey(relation.id, 1), "a3")
      assert.isDefined(author)
    })))

  it.live("keeps a removed type removed when an older add arrives later", () =>
    inMemory(Effect.gen(function*() {
      const books = yield* Types.create({ name: "books" })
      const films = yield* Types.create({ name: "films" })
      const dune = yield* Objects.create({ name: "Dune", typeId: books.id })
      yield* Objects.addType({ id: dune.id, typeId: films.id })
      yield* commit(events.objectTypeRemoved({ id: dune.id, typeId: films.id, ...by(4_000_000_000_002, "phone") }))
      yield* commit(events.objectTypeAdded({ id: dune.id, typeId: films.id, order: "a9", ...by(4_000_000_000_001, "laptop") }))
      assert.deepStrictEqual((yield* Reads.get(dune.id)).typeIds, [books.id])
      // A later add brings it back.
      yield* commit(events.objectTypeAdded({ id: dune.id, typeId: films.id, order: "a9", ...by(4_000_000_000_003, "laptop") }))
      assert.deepStrictEqual((yield* Reads.get(dune.id)).typeIds, [books.id, films.id])
    })))

  // A device whose clock runs ahead stamps its changes far in the future. This
  // device's next change still wins, because its clock never goes behind a
  // timestamp it has seen.
  it.live("lets a change made here win over a stored change from a clock that runs ahead", () =>
    inMemory(Effect.gen(function*() {
      const dune = yield* Objects.create({ name: "Dune" })
      yield* commit(events.objectRenamed({ id: dune.id, name: "from the future", ...remote(1) }))
      assert.strictEqual((yield* Objects.rename({ id: dune.id, name: "Dune" })).name, "Dune")
      yield* Objects.trash({ id: dune.id })
      assert.isTrue((yield* Reads.get(dune.id)).trashed)
    })))
})

// A new timestamp is later than every one the device has made or received (docs/events.md, "The
// clock"). The device learns the latest from one row that every event raises, so these check
// that the row is right wherever the events came from.
describe("A device's timestamps never go backwards", () => {
  // One event of each kind, from another device, about objects this device doesn't have.
  const samples: { readonly [Name in keyof typeof events]: (meta: Meta) => EventInput } = {
    objectCreated: (meta) => events.objectCreated({ id: "not-here", typeId: "no-type", name: "Dune", ...meta }),
    objectRenamed: (meta) => events.objectRenamed({ id: "nowhere", name: "Dune", ...meta }),
    objectTypeAdded: (meta) => events.objectTypeAdded({ id: "nowhere", typeId: "no-type", order: "a1", ...meta }),
    objectTypeRemoved: (meta) => events.objectTypeRemoved({ id: "nowhere", typeId: "no-type", ...meta }),
    typeSupertypeChanged: (meta) => events.typeSupertypeChanged({ id: "nowhere", supertypeId: "no-type", ...meta }),
    objectTrashed: (meta) => events.objectTrashed({ id: "nowhere", ...meta }),
    objectRestored: (meta) => events.objectRestored({ id: "nowhere", ...meta }),
    relationMoved: (meta) => events.relationMoved({ id: "nowhere", place: 0, order: "a1", ...meta }),
    textSet: (meta) => events.textSet({ id: "nowhere", text: "words", ...meta }),
    fileVersionStarted: (meta) =>
      events.fileVersionStarted({ id: "nowhere", contentId: "sha256:0", size: 1, modifiedAt: "2026-11-08T14:03:12Z", ...meta }),
    filePlacementStarted: (meta) => events.filePlacementStarted({ id: "nowhere", folderId: "no-folder", path: "a.md", ...meta }),
    fileGone: (meta) => events.fileGone({ id: "nowhere", ...meta })
  }

  it.live("counts every kind of event it applies, also one that changes nothing else", () =>
    inMemory(Effect.gen(function*() {
      for (const [n, sample] of Object.values(samples).entries()) {
        const meta = remote(n + 1)
        yield* commit(sample(meta))
        assert.strictEqual(yield* latest, key(meta.at))
      }
      // An earlier event doesn't take it back.
      yield* commit(samples.objectRenamed(by(1, "other")))
      assert.strictEqual(yield* latest, key(remote(Object.keys(samples).length).at))
    })))

  it.live("stamps a change later than an event from another device that changed nothing here", () =>
    inMemory(Effect.gen(function*() {
      const dune = yield* Objects.create({ name: "Dune" })
      yield* commit(samples.objectRenamed(remote(1)))
      const renamed = yield* Objects.rename({ id: dune.id, name: "Dune (here)" })
      assert.isTrue(isLater(renamed.nameAt, key(remote(1).at)))
    })))

  it.live("keeps the time and raises the counter when the device's clock is set back", () =>
    inMemory(Effect.gen(function*() {
      const noon = 5_000_000_000_000
      const device = yield* Store.use((store) => Effect.sync(() => `${store.clientId}/${store.sessionId}`))
      const dune = yield* Objects.create({ name: "Dune" }).pipe(reading(noon))
      assert.deepStrictEqual(fromKey(dune.nameAt), at(noon, device))
      // An hour back.
      const renamed = yield* Objects.rename({ id: dune.id, name: "Dune (earlier)" }).pipe(reading(noon - 3600_000))
      assert.deepStrictEqual(fromKey(renamed.nameAt), at(noon, device, 1))
      assert.strictEqual(renamed.name, "Dune (earlier)")
    })))

  // The laptop renames Dune while it is applying a batch of events it pulled, and the server has
  // the rest of the batch before that rename. LiveStore then undoes the rename and applies it
  // again after the batch: it puts back what every row the rename changed held before, also
  // where a later event has written since. The clock's row must stay out of that, or the undo
  // would take it back behind events the laptop has applied and keeps (Schema.ts, `clock`).
  //
  // The race itself depends on timing, so this undoes the rename by hand, with the two calls
  // LiveStore applies and undoes every event with. The undo here takes back a little more than
  // LiveStore's own, the store's place in the history too, which the test doesn't read.
  it.live("keeps the latest timestamp when LiveStore undoes an event applied before it", () =>
    inMemory(Effect.gen(function*() {
      const dune = yield* Objects.create({ name: "Dune" })
      const store = yield* Store
      const tables = store[StoreInternalsSymbol].sqliteDbWrapper
      const nameOfDune = () =>
        tables.cachedSelect<{ name: string }>(`SELECT name FROM objects WHERE id = '${dune.id}'`, undefined, { skipCache: true })[0]?.name
      const latestNow = () =>
        tables.cachedSelect<{ latest: string }>("SELECT latest FROM clock", undefined, { skipCache: true })[0]?.latest

      // The laptop's rename, applied with its changes noted, as LiveStore notes them.
      const own = by(3_000_000_000_000, "laptop")
      const noted = tables.withChangeset(() => store.commit(events.objectRenamed({ id: dune.id, name: "Dune (laptop)", ...own }) as never))
      assert.strictEqual(latestNow(), key(own.at))
      // An event from the batch, later by the clock.
      yield* commit(samples.objectRenamed(remote(1)))
      assert.strictEqual(latestNow(), key(remote(1).at))

      assert(noted.changeset._tag === "sessionChangeset")
      tables.rollback(noted.changeset.data)
      assert.strictEqual(nameOfDune(), "Dune", "the rename is undone")
      assert.strictEqual(latestNow(), key(remote(1).at))
    })))

  // What the device made is kept in memory too (Lake.ts, `lastMade`), so its own timestamps go
  // forward even where the clock's row doesn't hold them.
  it.live("stamps a change later than its own last one, whatever the tables hold", () =>
    inMemory(Effect.gen(function*() {
      const store = yield* Store
      const dune = yield* Objects.create({ name: "Dune" }).pipe(reading(3_000_000_000_000))
      store[StoreInternalsSymbol].sqliteDbWrapper.execute("DELETE FROM clock")
      assert.isUndefined(yield* latest)
      const renamed = yield* Objects.rename({ id: dune.id, name: "Dune (later)" })
      assert.isTrue(isLater(renamed.nameAt, dune.nameAt))
    })))

  // After a restart the device remembers nothing but its tables, and after its tables are
  // deleted, nothing but the history they are rebuilt from.
  it.live("stamps a change later than every event it applied before a restart, and before its tables were rebuilt", () =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const path = yield* Path.Path
      const dir = yield* fs.makeTempDirectoryScoped({ prefix: "knowledge-os-lake-" })

      // The device's own change, made while its clock ran ahead.
      const ahead = 3_000_000_000_000
      const dune = yield* onDisk(dir)(Objects.create({ name: "Dune" }).pipe(reading(ahead)))
      assert.strictEqual(fromKey(dune.nameAt).time, ahead)

      const restarted = yield* onDisk(dir)(Effect.gen(function*() {
        const renamed = yield* Objects.rename({ id: dune.id, name: "Dune (restarted)" })
        // An event from another device, later still, that changes nothing here: after the next
        // restart only the clock's row knows of it. No operation follows it, so the test waits
        // for the disk itself.
        yield* commit(samples.objectRenamed(remote(1)))
        yield* Store.use((store) =>
          Effect.sync(() => store.syncStatus().isSynced).pipe(
            Effect.repeat({ until: (saved) => saved, schedule: Schedule.spaced(Duration.millis(1)) })
          )
        )
        return renamed
      }))
      assert.isTrue(isLater(restarted.nameAt, dune.nameAt))

      const received = key(remote(1).at)
      const again = yield* onDisk(dir)(Objects.rename({ id: dune.id, name: "Dune (restarted twice)" }))
      assert.isTrue(isLater(again.nameAt, received))

      const store = path.join(dir, (yield* fs.readDirectory(dir))[0]!)
      const state = (yield* fs.readDirectory(store)).filter((file) => file.startsWith("state"))
      assert.isNotEmpty(state)
      for (const file of state) yield* fs.remove(path.join(store, file))
      const rebuilt = yield* onDisk(dir)(Effect.gen(function*() {
        assert.strictEqual(yield* latest, again.nameAt)
        return yield* Objects.rename({ id: dune.id, name: "Dune (rebuilt)" })
      }))
      assert.isTrue(isLater(rebuilt.nameAt, again.nameAt))
    }).pipe(Effect.scoped, Effect.provide(Layer.merge(NodeFileSystem.layer, NodePath.layer))))
})

// Two devices make changes offline, each in its own order, and their events
// can reach a third device interleaved in any way that keeps each device's own
// order. Every interleaving must build the same tables, every column included.
describe("Order of arrival", () => {
  const T = 4_000_000_000_000
  const ids = {
    books: "type-books", films: "type-films", authorship: "rc-authorship", author: "p-author", writings: "p-books",
    dune: "obj-dune", herbert: "obj-herbert", anderson: "obj-anderson"
  }
  const r1 = relationId(ids.authorship, ids.herbert, ids.dune)
  const r2 = relationId(ids.authorship, ids.anderson, ids.dune)
  const r3 = relationId(ids.authorship, ids.herbert, ids.herbert)

  const shared: Array<EventInput> = [
    events.objectCreated({ id: ids.books, typeId: SystemTypeId.type, name: "books", supertypeId: SystemTypeId.thing, ...by(T, "s") }),
    events.objectCreated({ id: ids.films, typeId: SystemTypeId.type, name: "films", supertypeId: SystemTypeId.thing, ...by(T + 1, "s") }),
    events.objectCreated({
      id: ids.authorship, typeId: SystemTypeId.relationClass, name: "authorship",
      places: [{ propertyId: ids.author, name: "Author" }, { propertyId: ids.writings, name: "Books" }], ...by(T + 2, "s")
    }),
    events.objectCreated({ id: ids.dune, typeId: ids.books, name: "Dune", ...by(T + 3, "s") }),
    events.objectTypeAdded({ id: ids.dune, typeId: ids.films, order: "a1", ...by(T + 4, "s") }),
    events.objectCreated({ id: ids.herbert, typeId: SystemTypeId.thing, name: "Frank Herbert", ...by(T + 5, "s") }),
    events.objectCreated({ id: ids.anderson, typeId: SystemTypeId.thing, name: "Kevin J. Anderson", ...by(T + 6, "s") }),
    events.objectCreated({ id: r1, typeId: ids.authorship, objects: [ids.herbert, ids.dune], order: ["a0", "a0"], ...by(T + 7, "s") }),
    events.objectCreated({ id: r2, typeId: ids.authorship, objects: [ids.anderson, ids.dune], order: ["a1", "a0"], ...by(T + 8, "s") })
  ]
  const laptop: Array<EventInput> = [
    events.objectRenamed({ id: ids.dune, name: "Dune (laptop)", ...by(T + 100, "laptop") }),
    events.objectTypeRemoved({ id: ids.dune, typeId: ids.books, ...by(T + 101, "laptop") }),
    events.objectCreated({ id: r3, typeId: ids.authorship, objects: [ids.herbert, ids.herbert], order: ["a5", "a5"], ...by(T + 102, "laptop") }),
    events.relationMoved({ id: r2, place: 0, order: "Zz", ...by(T + 105, "laptop") })
  ]
  const phone: Array<EventInput> = [
    events.objectTrashed({ id: r1, ...by(T + 99, "phone") }),
    events.objectRenamed({ id: ids.dune, name: "Dune (phone)", ...by(T + 103, "phone") }),
    events.objectTypeRemoved({ id: ids.dune, typeId: ids.films, ...by(T + 104, "phone") }),
    events.objectCreated({ id: r3, typeId: ids.authorship, objects: [ids.herbert, ids.herbert], order: ["a8", "a9"], ...by(T + 106, "phone") })
  ]

  // Every merge of `a` and `b` that keeps the order within each.
  const interleavings = <A>(a: ReadonlyArray<A>, b: ReadonlyArray<A>): Array<Array<A>> =>
    a.length === 0 ? [[...b]] : b.length === 0 ? [[...a]] : [
      ...interleavings(a.slice(1), b).map((rest) => [a[0]!, ...rest]),
      ...interleavings(a, b.slice(1)).map((rest) => [b[0]!, ...rest])
    ]

  it.live("builds the same tables from every interleaving of two devices' events", () =>
    Effect.gen(function*() {
      const orders = interleavings(laptop, phone)
      assert.lengthOf(orders, 70)
      // Each interleaving gets its own store; eight run at a time.
      const results = yield* Effect.forEach(orders, (order) =>
        inMemory(Effect.gen(function*() {
          yield* commit(...shared)
          for (const event of order) yield* commit(event)
          return { rows: yield* allRows, dune: yield* Reads.get(ids.dune), r1: yield* Reads.get(r1) }
        })), { concurrency: 8 })
      for (const result of results.slice(1)) assert.deepStrictEqual(result.rows, results[0]!.rows)
      const { dune, r1: first } = results[0]!
      assert.strictEqual(dune.name, "Dune (phone)")
      // Both of Dune's types were removed; films was removed last, so it stays.
      assert.deepStrictEqual(dune.typeIds, [ids.films])
      assert.isTrue(first.trashed)
      const ends = results[0]!.rows.relationEnds
      assert.deepStrictEqual(ends.filter((end) => end.relationId === r3).map((end) => end.order).sort(), ["a8", "a9"])
      assert.strictEqual(ends.find((end) => end.relationId === r2 && end.place === 0)?.order, "Zz")
    }), 60_000)
})
