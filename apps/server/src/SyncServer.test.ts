// The sync server on a real port, with devices that run packages/lake and
// connect through LiveStore's own WebSocket client, as the browser does.
// Effect marks its RPC modules unstable; the client below speaks the endpoint's own protocol.
// @effect-diagnostics unstableApiUsage:off
import { NodeCrypto, NodeFileSystem, NodeHttpServer, NodePath, NodeServices, NodeSocket } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import * as LakeStore from "@knowledge-os/lake/LakeStore"
import { events } from "@knowledge-os/lake/Schema"
import {
  allRows,
  has,
  lakeOn,
  type Provided,
  sayingOfBackendHead,
  settled,
  stopPullHalfway,
  timesCreated
} from "@knowledge-os/lake/testing"
import { makeAdapter } from "@livestore/adapter-node"
import { makeWsSync } from "@livestore/sync-cf/client"
import { EventSequenceNumber, type LiveStoreEvent } from "@livestore/common/schema"
import { Clock, Context, Duration, Effect, Exit, Fiber, FileSystem, Layer, Option, Schedule, Scope, Stream } from "effect"
import { HttpRouter, HttpServer } from "effect/http"
import { RpcClient, RpcSerialization } from "effect/rpc"
import { Socket as EffectSocket } from "effect/socket"
import { afterEach, beforeEach, vi } from "vitest"
import { execFileSync } from "node:child_process"
import { randomUUID } from "node:crypto"
import { EventEmitter } from "node:events"
import { createServer as createHttpServer } from "node:http"
import { createConnection, createServer as createTcpServer, type Socket } from "node:net"
import { join } from "node:path"
import { fileURLToPath } from "node:url"
import { resumingBackend } from "../../web/src/lake/resume.ts"
import { attachShutdown } from "./Shutdown.ts"
import { SyncHistory } from "./SyncHistory.ts"
import { SyncRoutes, SyncRpcs } from "./SyncServer.ts"
import { freshHistory, serverCopy, updater } from "./testing.ts"
import { Objects } from "@knowledge-os/lake/operations"
import { Reads } from "@knowledge-os/lake/queries"

// The sync server on a free port of this machine, with a fresh history, which
// the test can read.
const server = Effect.gen(function*() {
  const context = yield* Layer.build(
    HttpRouter.serve(SyncRoutes, { disableLogger: true }).pipe(
      Layer.provideMerge(SyncHistory.layer(":memory:")),
      Layer.provide(NodeCrypto.layer),
      Layer.provideMerge(NodeHttpServer.layer(createHttpServer, { host: "127.0.0.1", port: 0 }))
    )
  )
  const { address } = Context.get(context, HttpServer.HttpServer)
  return { port: Number(new URL(HttpServer.formatAddress(address)).port), history: Context.get(context, SyncHistory) }
})

// A device's network: a TCP relay to the server that can be cut and restored,
// on a port of its own, so one device can go offline alone.
const network = Effect.fnUntraced(function*(serverPort: number) {
  const sockets = new Set<Socket>()
  const relay = createTcpServer((socket) => {
    const upstream = createConnection({ host: "127.0.0.1", port: serverPort })
    sockets.add(socket).add(upstream)
    socket.pipe(upstream).pipe(socket)
    const drop = () => {
      socket.destroy()
      upstream.destroy()
      sockets.delete(socket)
      sockets.delete(upstream)
    }
    socket.on("error", drop).on("close", drop)
    upstream.on("error", drop).on("close", drop)
  })
  const listen = (port: number) =>
    Effect.callback<number>((resume) => {
      relay.listen(port, "127.0.0.1", () => {
        const address = relay.address()
        resume(Effect.succeed(typeof address === "object" && address !== null ? address.port : port))
      })
    })
  const port = yield* listen(0)
  yield* Effect.addFinalizer(() => Effect.sync(() => {
    for (const socket of sockets) socket.destroy()
    relay.close()
  }))
  return {
    port,
    cut: Effect.callback<void>((resume) => {
      for (const socket of sockets) socket.destroy()
      relay.close(() => resume(Effect.void))
    }),
    restore: Effect.asVoid(listen(port))
  }
})

// A device on the server at `port`. Its Lake is in memory, or in `dir` when given, where a device
// started later with the same client ID finds it. `resuming`: as the web app's worker connects (apps/web/src/lake/worker.ts).
const device = Effect.fnUntraced(function*(clientId: string, port: number, dir?: string, resuming = false) {
  const sync = makeWsSync({ url: `ws://127.0.0.1:${port}/sync` })
  const adapter = makeAdapter({
    storage: dir === undefined ? { type: "in-memory" } : { type: "fs", baseDirectory: dir },
    clientId,
    sync: { backend: resuming ? (args) => Effect.map(sync(args), resumingBackend) : sync, onBackendIdMismatch: "shutdown" }
  })
  const context = yield* Layer.build(lakeOn(adapter))
  return <A, E>(effect: Effect.Effect<A, E, Provided>) => Effect.provideContext(effect, context)
})

// Waits until `check` holds, for at most twenty seconds: a client that lost
// its connection retries after one second, then two, then four.
const eventually = <E, R>(check: Effect.Effect<boolean, E, R>) =>
  check.pipe(
    Effect.repeat({ until: (holds) => holds, schedule: Schedule.spaced(Duration.millis(20)) }),
    Effect.timeout(Duration.seconds(20))
  )

describe("Sync server", () => {
  it.live("syncs two devices through the server, with an offline rename on one", () =>
    Effect.gen(function*() {
      const { history, port } = yield* server
      const storeId = LakeStore.firstSpaceId
      const renames = history.read(storeId, 0, 1000).pipe(
        Effect.map(({ events }) =>
          events.filter(({ event }) => event.name === "v1.ObjectRenamed").map(({ event }) => event.clientId)
        )
      )
      const laptopNet = yield* network(port)
      const laptop = yield* device("laptop", laptopNet.port)
      const phone = yield* device("phone", port)
      const nameOn = (on: typeof laptop, id: string) =>
        on(Reads.get(id)).pipe(Effect.map((object) => object.name), Effect.orElseSucceed(() => ""))
      const same = Effect.gen(function*() {
        return JSON.stringify(yield* laptop(allRows)) === JSON.stringify(yield* phone(allRows))
      })

      const dune = yield* laptop(Objects.create({ name: "Dune" }))
      yield* eventually(Effect.map(nameOn(phone, dune.id), (name) => name === "Dune"))

      yield* laptopNet.cut
      yield* laptop(Objects.rename({ id: dune.id, name: "Dune (laptop)" }))
      yield* Effect.sleep(Duration.millis(5))
      yield* phone(Objects.rename({ id: dune.id, name: "Dune (phone)" }))
      yield* Effect.sleep(Duration.millis(300))
      assert.strictEqual(yield* nameOn(laptop, dune.id), "Dune (laptop)")
      assert.deepStrictEqual(yield* renames, ["phone"])

      yield* laptopNet.restore
      yield* eventually(Effect.gen(function*() {
        return (yield* same) && (yield* nameOn(laptop, dune.id)) === "Dune (phone)"
      }))
      assert.strictEqual(yield* nameOn(phone, dune.id), "Dune (phone)")
      // The laptop's rename reaches the server last, and lost. The laptop can show the phone's
      // name before its own rename has reached the server, so this waits too.
      yield* eventually(Effect.map(renames, (clients) => JSON.stringify(clients) === JSON.stringify(["phone", "laptop"])))
      assert.deepStrictEqual(yield* renames, ["phone", "laptop"])
    }).pipe(Effect.scoped), 60_000)

  // A pull stopped after saving the backend head and before its events, as when a page is
  // reloaded then (patches/@livestore__common@0.5.0.patch). The laptop's last events are its own,
  // and the server has them, but LiveStore 0.5 kept no sync metadata on them, having rebased the
  // first of them on the laptop's first pull. So the laptop sends them again, the server refuses
  // them, and they come back from the pull as equal: each is in the history once. packages/lake's Restart.test.ts
  // covers the other cases on LiveStore's mock backend.
  it.live("a device whose pull was stopped halfway starts, and its own events end in the history once", () =>
    Effect.gen(function*() {
      const { history, port } = yield* server
      // How many times the server's history creates an object named `name`.
      const timesInHistory = (name: string) =>
        history.read(LakeStore.firstSpaceId, 0, 100_000).pipe(
          Effect.map(({ events }) =>
            events.filter(({ event }) =>
              event.name === "v1.ObjectCreated" && (event.args as { readonly name?: unknown }).name === name
            ).length
          )
        )
      const fs = yield* FileSystem.FileSystem
      const dir = yield* fs.makeTempDirectoryScoped({ prefix: "knowledge-os-restart-" })
      const phone = yield* device("phone", port)
      const dune = yield* phone(Objects.create({ name: "Dune" }))
      const lastFromPhone = (yield* settled(phone)).upstreamHead.global
      yield* Effect.scoped(Effect.gen(function*() {
        const laptop = yield* device("laptop", port, dir)
        yield* eventually(has(laptop, dune.id))
        yield* laptop(Objects.create({ name: "Notes on Dune" }))
        yield* settled(laptop)
      }))

      const messiah = yield* phone(Objects.create({ name: "Dune Messiah" }))
      yield* stopPullHalfway(dir, (yield* settled(phone)).upstreamHead.global)

      const { said } = yield* sayingOfBackendHead(Effect.scoped(Effect.gen(function*() {
        const laptop = yield* device("laptop", port, dir)
        yield* eventually(has(laptop, messiah.id))
        yield* settled(laptop)
      })))
      assert.strictEqual(said.length, 1)
      assert.include(said[0], `moved it back to ${lastFromPhone}, the last event known to be on the backend`)
      assert.include(said[0], "rebuilding the state")
      assert.strictEqual(yield* timesInHistory("Notes on Dune"), 1)
      assert.strictEqual(yield* timesInHistory("Dune Messiah"), 1)
      // And the laptop, which pulled the whole history again, has each once too.
      assert.strictEqual(yield* timesCreated(dir, "Notes on Dune"), 1)
    }).pipe(Effect.scoped, Effect.provide(Layer.merge(NodeFileSystem.layer, NodePath.layer))), 60_000)

  // SPEC-116, AC-3. A LiveStore device cannot send an arbitrary cursor, so these calls come from an RPC client of the
  // endpoint's own group over the same WebSocket protocol.
  describe("a request the server refuses or holds", () => {
    let records: Array<Record<string, unknown>> = []
    let spy: ReturnType<typeof vi.spyOn>
    beforeEach(() => {
      records = []
      spy = vi.spyOn(process.stderr, "write").mockImplementation((chunk: string | Uint8Array) => {
        for (const line of String(chunk).split("\n")) {
          if (line.startsWith("{")) records.push(JSON.parse(line) as Record<string, unknown>)
        }
        return true
      })
    })
    afterEach(() => spy.mockRestore())

    // What every event carries (docs/events.md, "Rules for every event"), as an event made before `operation` and `run` existed.
    const made = { at: { time: 1, counter: 0, device: "laptop" }, channel: "ui", client: null, person: "person:owner" }
    const event = (seqNum: number): LiveStoreEvent.Global.Encoded => ({
      name: "v1.ObjectRenamed",
      args: { id: "dune", name: `name ${seqNum}`, ...made },
      seqNum: EventSequenceNumber.Global.make(seqNum),
      parentSeqNum: EventSequenceNumber.Global.make(seqNum - 1),
      clientId: "laptop",
      sessionId: "tab"
    })
    const eventsAfter = (parent: number, count: number) =>
      Array.from({ length: count }, (_, i) => ({ ...event(parent + 1 + i), parentSeqNum: EventSequenceNumber.Global.make(parent + i) }))

    it.live("refuses a pull and a push past the last event as another history, and serves the controls as before", () =>
      Effect.gen(function*() {
        const { history, port } = yield* server
        const storeId = LakeStore.firstSpaceId
        yield* history.append(storeId, eventsAfter(0, 3))
        const backendId = yield* history.backendId(storeId)
        const protocol = yield* Layer.build(
          RpcClient.layerProtocolSocket().pipe(
            Layer.provide(EffectSocket.layerWebSocket(`ws://127.0.0.1:${port}/sync`)),
            Layer.provide(NodeSocket.layerWebSocketConstructor),
            Layer.provide(RpcSerialization.layerJson)
          )
        )
        const client = yield* RpcClient.make(SyncRpcs).pipe(Effect.provideContext(protocol))
        const pull = (at: number) =>
          client["SyncWsRpc.Pull"]({
            storeId, live: false, cursor: Option.some({ backendId, eventSequenceNumber: EventSequenceNumber.Global.make(at) })
          }).pipe(Stream.runCollect)
        const push = (batch: ReadonlyArray<LiveStoreEvent.Global.Encoded>) =>
          client["SyncWsRpc.Push"]({ storeId, batch, backendId: Option.some(backendId) })
        const count = history.read(storeId, 0, 100).pipe(Effect.map(({ events }) => events.length))

        const pulled = yield* Effect.flip(pull(5))
        if (pulled._tag !== "BackendIdMismatchError") return assert.fail(`the pull was refused as ${pulled._tag}`)
        assert.deepStrictEqual([pulled.expected, pulled.received], [backendId, backendId])
        const pushed = yield* Effect.flip(push(eventsAfter(5, 1)))
        assert.strictEqual(pushed._tag, "BackendIdMismatchError")
        assert.strictEqual(yield* count, 3)
        assert.deepStrictEqual(
          records.filter((record) => record.block === "SYNC_REFUSED").map(({ rpc, reason, at, head }) => ({ rpc, reason, at, head })),
          [{ rpc: "pull", reason: "beyond_head", at: 5, head: 3 }, { rpc: "push", reason: "beyond_head", at: 5, head: 3 }]
        )

        // The controls.
        const page = yield* pull(3)
        assert.deepStrictEqual([page.length, page[0]?.batch.length], [1, 0])
        yield* push(eventsAfter(3, 1))
        assert.strictEqual(yield* count, 4)
        const ahead = yield* Effect.flip(push(eventsAfter(1, 1)))
        assert.strictEqual(ahead._tag, "ServerAheadError")
        yield* push([])
        assert.strictEqual(yield* count, 4)
        assert.strictEqual(records.filter((record) => record.block === "SYNC_REFUSED").length, 2)
      }).pipe(Effect.scoped), 60_000)

    // SPEC-116, part D: a stopped browser leaves a trace on the server too.
    it.live("traces a pull and a push that carry another backend ID", () =>
      Effect.gen(function*() {
        const { history, port } = yield* server
        const storeId = LakeStore.firstSpaceId
        yield* history.append(storeId, eventsAfter(0, 1))
        const protocol = yield* Layer.build(
          RpcClient.layerProtocolSocket().pipe(
            Layer.provide(EffectSocket.layerWebSocket(`ws://127.0.0.1:${port}/sync`)),
            Layer.provide(NodeSocket.layerWebSocketConstructor),
            Layer.provide(RpcSerialization.layerJson)
          )
        )
        const client = yield* RpcClient.make(SyncRpcs).pipe(Effect.provideContext(protocol))
        const pulled = yield* Effect.flip(
          client["SyncWsRpc.Pull"]({
            storeId, live: false,
            cursor: Option.some({ backendId: "another", eventSequenceNumber: EventSequenceNumber.Global.make(1) })
          }).pipe(Stream.runCollect)
        )
        assert.strictEqual(pulled._tag, "BackendIdMismatchError")
        const pushed = yield* Effect.flip(
          client["SyncWsRpc.Push"]({ storeId, batch: eventsAfter(1, 1), backendId: Option.some("another") })
        )
        assert.strictEqual(pushed._tag, "BackendIdMismatchError")
        assert.deepStrictEqual(
          records.filter((record) => record.block === "SYNC_REFUSED").map(({ rpc, reason }) => ({ rpc, reason })),
          [{ rpc: "pull", reason: "backend_id" }, { rpc: "push", reason: "backend_id" }]
        )
      }).pipe(Effect.scoped), 60_000)

    // SPEC-348, AC-1: while the copy made before an update can still be returned, nothing pushed is acknowledged.
    it.live("holds a push while an update can still be undone, serves pulls, and takes it once afterwards", () =>
      Effect.gen(function*() {
        const update = yield* updater
        const { history, port } = yield* server
        const storeId = LakeStore.firstSpaceId
        yield* history.append(storeId, eventsAfter(0, 3))
        const backendId = yield* history.backendId(storeId)
        const protocol = yield* Layer.build(
          RpcClient.layerProtocolSocket().pipe(
            Layer.provide(EffectSocket.layerWebSocket(`ws://127.0.0.1:${port}/sync`)),
            Layer.provide(NodeSocket.layerWebSocketConstructor),
            Layer.provide(RpcSerialization.layerJson)
          )
        )
        const client = yield* RpcClient.make(SyncRpcs).pipe(Effect.provideContext(protocol))
        const push = (batch: ReadonlyArray<LiveStoreEvent.Global.Encoded>, id = backendId) =>
          client["SyncWsRpc.Push"]({ storeId, batch, backendId: Option.some(id) })

        yield* Effect.sync(update.pause)
        const held = yield* Effect.forkChild(push(eventsAfter(3, 1)))
        // Not refused either: a refusal would stop that browser for good, whichever history stays in the end.
        const foreign = yield* Effect.forkChild(Effect.flip(push(eventsAfter(3, 1), "another")))
        yield* Effect.sleep(Duration.millis(700))
        assert.deepStrictEqual([held.pollUnsafe(), foreign.pollUnsafe()], [undefined, undefined])
        assert.strictEqual(yield* history.head(storeId), 3)
        assert.deepStrictEqual(
          records.filter((record) => record.block === "SYNC_PUSH_HELD").map(({ store, events }) => ({ store, events })),
          [{ store: storeId, events: 1 }, { store: storeId, events: 1 }]
        )
        // The same connection still pulls, and the history takes the server's own changes: the wait holds no lock.
        const pages = yield* client["SyncWsRpc.Pull"]({ storeId, live: false, cursor: Option.none() }).pipe(Stream.runCollect)
        assert.strictEqual(pages.flatMap((page) => page.batch).length, 3)
        yield* history.append(storeId, []).pipe(Effect.timeout(Duration.seconds(1)))

        yield* Effect.sync(update.resume)
        yield* Fiber.join(held).pipe(Effect.timeout(Duration.seconds(5)))
        assert.strictEqual((yield* Fiber.join(foreign))._tag, "BackendIdMismatchError")
        const { events } = yield* history.read(storeId, 0, 100)
        assert.deepStrictEqual(events.map(({ event }) => event.seqNum), [1, 2, 3, 4])
      }).pipe(Effect.scoped), 60_000)

    // After an undone update a page of the later version can still be open, on the same history (apps/updater/ops.py, `keep_identity`).
    // What it sends must not stop the server's own copy of the Lake, which reads the whole history at a start.
    describe("an event this version may not know", () => {
      const type = "system:thing"
      const places = [{ propertyId: "p1", name: "Of" }, { propertyId: "p2", name: "In" }]
      // Every event there is, in each of its shapes: what a page of this version or an earlier one can send.
      const known: ReadonlyArray<readonly [name: string, args: Record<string, unknown>]> = [
        ["v1.ObjectCreated", { id: "t", typeId: "system:type", name: "book", supertypeId: type, ...made }],
        ["v1.ObjectCreated", { id: "c", typeId: "system:relation-class", name: "", places, ...made }],
        ["v1.ObjectCreated", { id: "o", typeId: type, name: "Dune", ...made }],
        ["v1.ObjectCreated", { id: "n", typeId: "system:number", value: "42", ...made }],
        ["v1.ObjectCreated", { id: "r", typeId: "c", objects: ["o", "n"], order: ["a0", "a0"], ...made }],
        ["v1.ObjectRenamed", { id: "o", name: "Dune Messiah", ...made }],
        ["v1.ObjectTypeAdded", { id: "o", typeId: "t", order: "a1", ...made }],
        ["v1.ObjectTypeRemoved", { id: "o", typeId: "t", ...made }],
        ["v1.TypeSupertypeChanged", { id: "t", supertypeId: "system:object", ...made }],
        ["v1.ObjectTrashed", { id: "o", ...made }],
        ["v1.ObjectRestored", { id: "o", ...made }],
        ["v1.RelationMoved", { id: "r", place: 1, order: "a2", ...made }],
        ["v1.TextSet", { id: "o", text: "Arrakis", ...made }],
        ["v1.FileVersionStarted", { id: "o", contentId: "sha256:0", size: 3, modifiedAt: "2026-01-02T03:04:05Z", ...made }],
        ["v1.FilePlacementStarted", { id: "o", folderId: "f", path: "notes/a.md", ...made }],
        ["v1.FileGone", { id: "o", ...made }],
        // As a built-in object is made, by an agent, by a folder pass, and with an optional field of a later version.
        ["v1.ObjectCreated", { id: "b", typeId: type, name: "", ...made, at: { time: 0, counter: 0, device: "" }, channel: "system", person: null }],
        ["v1.ObjectRenamed", { id: "o", name: "x", ...made, channel: "mcp", client: "an agent", operation: "op" }],
        ["v1.FileGone", { id: "o", ...made, channel: "folder", operation: "op", run: "pass" }],
        ["v1.ObjectRenamed", { id: "o", name: "y", ...made, later: { anything: true } }]
      ]
      const batchOf = (events: typeof known, after = 0) =>
        eventsAfter(after, events.length).map((at, i) => ({ ...at, name: events[i]![0], args: events[i]![1] }))
      // The server's own copy, built from the whole history as a start of the server builds a new one.
      const loads = (events: ReadonlyArray<LiveStoreEvent.Global.Encoded>) =>
        Effect.scoped(Effect.gen(function*() {
          const history = yield* freshHistory
          yield* history.append(LakeStore.firstSpaceId, events)
          yield* serverCopy(history, yield* FileSystem.FileSystem.use((fs) => fs.makeTempDirectoryScoped()), yield* Effect.scope)
        })).pipe(Effect.exit, Effect.map(Exit.isSuccess))

      const pusher = Effect.gen(function*() {
        const { history, port } = yield* server
        const backendId = yield* history.backendId(LakeStore.firstSpaceId)
        const protocol = yield* Layer.build(
          RpcClient.layerProtocolSocket().pipe(
            Layer.provide(EffectSocket.layerWebSocket(`ws://127.0.0.1:${port}/sync`)),
            Layer.provide(NodeSocket.layerWebSocketConstructor),
            Layer.provide(RpcSerialization.layerJson)
          )
        )
        const client = yield* RpcClient.make(SyncRpcs).pipe(Effect.provideContext(protocol))
        return {
          backendId, history,
          push: (batch: ReadonlyArray<LiveStoreEvent.Global.Encoded>) =>
            client["SyncWsRpc.Push"]({ storeId: LakeStore.firstSpaceId, batch, backendId: Option.some(backendId) })
        }
      })

      it.live("takes every event of this version and of earlier ones, and the server's own copy loads them", () =>
        Effect.gen(function*() {
          assert.sameMembers([...new Set(known.map(([name]) => name))], Object.values(events).map(({ name }) => name))
          const { history, push } = yield* pusher
          const batch = batchOf(known)
          yield* push(batch)
          const stored = (yield* history.read(LakeStore.firstSpaceId, 0, 100)).events.map(({ event }) => event)
          assert.deepStrictEqual(stored, batch)
          assert.isTrue(yield* loads(stored))
        }).pipe(Effect.scoped, Effect.provide(NodeServices.layer)), 60_000)

      it.live("refuses a batch with an event it can't read, stores none of it, and says so without the event's content", () =>
        Effect.gen(function*() {
          const { backendId, history, push } = yield* pusher
          const secret = "invented words"
          const refusedOnes: ReadonlyArray<readonly [name: string, args: Record<string, unknown>, logged: string]> = [
            ["v1.ObjectCreated", { id: "d", typeId: type, name: secret, value: "2026-01-02", ...made }, "v1.ObjectCreated"],
            ["v1.ObjectRenamed", { id: "o", text: secret, ...made }, "v1.ObjectRenamed"],
            ["v2.ObjectRenamed", { id: "o", name: secret, ...made }, "unknown"]
          ]
          for (const [name, args, logged] of refusedOnes) {
            records = []
            const batch = batchOf([known[2]!, [name, args]])
            const answer = yield* Effect.flip(push(batch))
            if (answer._tag !== "BackendIdMismatchError") return assert.fail(`refused as ${answer._tag}`)
            assert.deepStrictEqual([answer.expected, answer.received], [backendId, "event_unreadable"])
            assert.strictEqual(yield* history.head(LakeStore.firstSpaceId), 0)
            const lines = records.filter((record) => record.block === "SYNC_REFUSED")
            assert.deepStrictEqual(lines.map(({ rpc, reason, event }) => ({ rpc, reason, event })), [
              { rpc: "push", reason: "event_unreadable", event: logged }
            ])
            assert.notInclude(JSON.stringify(records), secret)
            // Stored, it would have ended the server's own copy. LiveStore passes over a name it doesn't know, so that one is
            // refused for the person's sake alone: this version would show nothing of a change it had acknowledged.
            assert.strictEqual(yield* loads(batch), logged === "unknown")
          }
        }).pipe(Effect.scoped, Effect.provide(NodeServices.layer)), 60_000)
    })

    // The server as main.ts runs it: on the history in `directory`, whose file is checked, with its own end on SIGTERM.
    const start = Effect.fnUntraced(function*(directory: string, port = 0) {
      const scope = yield* Scope.make()
      yield* Effect.addFinalizer(() => Scope.close(scope, Exit.void))
      const signals = new EventEmitter()
      const http = () => {
        const made = createHttpServer()
        attachShutdown(made, { graceMs: 10_000, exit: () => {}, processLike: signals as never })
        return made
      }
      const context = yield* Layer.buildWithScope(
        HttpRouter.serve(SyncRoutes, { disableLogger: true }).pipe(
          Layer.provideMerge(SyncHistory.layerChecked(join(directory, "sync.sqlite"))),
          Layer.provide(NodeCrypto.layer),
          Layer.provideMerge(NodeHttpServer.layer(http, { host: "127.0.0.1", port }))
        ),
        scope
      )
      const { address } = Context.get(context, HttpServer.HttpServer)
      const history = Context.get(context, SyncHistory)
      return {
        history,
        port: Number(new URL(HttpServer.formatAddress(address)).port),
        stop: Effect.sync(() => signals.emit("SIGTERM")).pipe(Effect.andThen(Scope.close(scope, Exit.void))),
        created: history.read(LakeStore.firstSpaceId, 0, 100_000).pipe(
          Effect.map(({ events }) => events.map(({ event }) => event).filter((event) => event.name === "v1.ObjectCreated")
            .map((event) => (event.args as { readonly name?: unknown }).name))
        )
      }
    })
    const said = (block: string) => records.filter((record) => record.block === block)
    // LiveStore's client sends a change again after 1 s, then 2, and so on up to 30.
    const isHeld = (times: number) =>
      Effect.sync(() => said("SYNC_PUSH_HELD").length === times).pipe(
        Effect.repeat({ until: (holds) => holds, schedule: Schedule.spaced(Duration.millis(20)) }),
        Effect.timeout(Duration.seconds(45))
      )
    const identities = () => said("SYNC_HISTORY_OPENED").map(({ identity }) => identity)
    const folders = (count: number) =>
      FileSystem.FileSystem.use((fs) => Effect.all(Array.from({ length: count }, () => fs.makeTempDirectoryScoped())))
    // By the updater's own code: the copy it makes of a history, and what it decides about the returned one's identity.
    const updaterRuns = (code: string, ...args: ReadonlyArray<string>) =>
      Effect.sync(() => {
        execFileSync("python3", [
          "-B", "-c", `import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); import ops, store_copy; at = [Path(p) for p in sys.argv[2:]]; ${code}`,
          fileURLToPath(new URL("../../updater", import.meta.url)), ...args
        ])
      })
    const copyOf = (from: string, to: string) => updaterRuns("store_copy.copy_one(at[0] / 'sync.sqlite', at[1] / 'sync.sqlite')", from, to)
    const files = Effect.provide(Layer.merge(NodeFileSystem.layer, NodePath.layer))

    // An update whose check failed: the new version ran on the store, and the copy made before it comes back into new folders.
    const undone = Effect.fnUntraced(function*(added: boolean) {
      const update = yield* updater
      const [store, backup, returned] = yield* folders(3)
      const before = yield* start(store!)
      const tab = yield* device("tab", before.port, undefined, true)
      yield* tab(Objects.create({ name: "Dune" }))
      yield* settled(tab)
      yield* Effect.sync(update.pause)
      yield* before.stop
      yield* copyOf(store!, backup!)

      const failed = yield* start(store!, before.port)
      yield* tab(Objects.create({ name: "Dune Messiah" }))
      yield* isHeld(1)
      if (added) {
        // A built-in object the new version brings. The browser receives it.
        const { events } = yield* failed.history.read(LakeStore.firstSpaceId, 0, 100_000)
        const last = events.at(-1)!.event
        const id = randomUUID()
        yield* failed.history.append(LakeStore.firstSpaceId, [{
          ...last,
          args: { ...(last.args as object), id, name: "A new type" },
          seqNum: EventSequenceNumber.Global.make(last.seqNum + 1),
          parentSeqNum: last.seqNum,
          clientId: "server"
        }])
        yield* eventually(has(tab, id))
      }
      yield* failed.stop

      yield* copyOf(backup!, returned!)
      yield* updaterRuns("ops.keep_identity(at[0], at[1], [None])", store!, returned!)
      const after = yield* start(returned!, before.port)
      // Until the decision the browser is told nothing final, whichever history it is.
      yield* isHeld(2)
      yield* Effect.sleep(Duration.seconds(3))
      assert.lengthOf(said("SYNC_REFUSED"), 0)
      yield* Effect.sync(update.resume)
      return { after, tab, stopped: (yield* tab(LakeStore.LakeStore)).stopped }
    })

    it.live("takes the held change once on the returned copy when the failed version had added nothing", () =>
      Effect.gen(function*() {
        const { after, tab } = yield* undone(false)
        yield* settled(tab)
        assert.deepStrictEqual((yield* after.created).slice(-2), ["Dune", "Dune Messiah"])
        assert.deepStrictEqual(identities(), ["recorded", "unchanged", "unchanged"])
        assert.lengthOf(said("SYNC_REFUSED"), 0)
      }).pipe(Effect.scoped, files), 120_000)

    it.live("stops the browser on the returned copy when the failed version had added something, and its change stays in the browser", () =>
      Effect.gen(function*() {
        const { after, stopped, tab } = yield* undone(true)
        const why = yield* stopped.pipe(Effect.timeout(Duration.seconds(20)))
        assert.include(JSON.stringify(why), "BackendIdMismatch")
        assert.strictEqual((yield* after.created).at(-1), "Dune")
        assert.include((yield* tab(allRows)).objects.map(({ name }) => name), "Dune Messiah")
        assert.deepStrictEqual(identities(), ["recorded", "unchanged", "copied"])
      }).pipe(Effect.scoped, files), 120_000)

    // `store restore`, `store back` and `store new-store` check the app on another store, and return to the former folders when that fails.
    it.live("stops at once with a push held and stores nothing, and the former store takes the change once when a switch is undone", () =>
      Effect.gen(function*() {
        const update = yield* updater
        const [store, other] = yield* folders(2)
        const former = yield* start(store!)
        const tab = yield* device("tab", former.port, undefined, true)
        yield* tab(Objects.create({ name: "Dune" }))
        yield* settled(tab)
        const before = yield* former.created
        yield* Effect.sync(update.pause)
        yield* former.stop
        yield* copyOf(store!, other!)

        const tried = yield* start(other!, former.port)
        yield* tab(Objects.create({ name: "Dune Messiah" }))
        yield* isHeld(1)
        yield* Effect.sleep(Duration.seconds(3))
        assert.lengthOf(said("SYNC_REFUSED"), 0)
        assert.deepStrictEqual(yield* tried.created, before)
        const began = yield* Clock.currentTimeMillis
        yield* tried.stop
        assert.isBelow((yield* Clock.currentTimeMillis) - began, 2_000)

        const again = yield* start(store!, former.port)
        yield* isHeld(2)
        assert.deepStrictEqual(yield* again.created, before)
        yield* Effect.sync(update.resume)
        yield* settled(tab)
        assert.deepStrictEqual(yield* again.created, [...before, "Dune Messiah"])
        assert.deepStrictEqual(identities(), ["recorded", "copied", "unchanged"])
        assert.lengthOf(said("SYNC_REFUSED"), 0)
      }).pipe(Effect.scoped, files), 120_000)
  })
})
