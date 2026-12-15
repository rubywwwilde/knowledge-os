// The sync server on a real port, with devices that run packages/lake and
// connect through LiveStore's own WebSocket client, as the browser does.
// Effect marks its RPC modules unstable; the client below speaks the endpoint's own protocol.
// @effect-diagnostics unstableApiUsage:off
import { NodeCrypto, NodeFileSystem, NodeHttpServer, NodePath, NodeSocket } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import * as LakeStore from "@knowledge-os/lake/LakeStore"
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
import { Context, Duration, Effect, FileSystem, Layer, Option, Schedule, Stream } from "effect"
import { HttpRouter, HttpServer } from "effect/http"
import { RpcClient, RpcSerialization } from "effect/rpc"
import { Socket as EffectSocket } from "effect/socket"
import { afterEach, beforeEach, vi } from "vitest"
import { createServer as createHttpServer } from "node:http"
import { createConnection, createServer as createTcpServer, type Socket } from "node:net"
import { SyncHistory } from "./SyncHistory.ts"
import { SyncRoutes, SyncRpcs } from "./SyncServer.ts"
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
// started later with the same client ID finds it.
const device = Effect.fnUntraced(function*(clientId: string, port: number, dir?: string) {
  const adapter = makeAdapter({
    storage: dir === undefined ? { type: "in-memory" } : { type: "fs", baseDirectory: dir },
    clientId,
    sync: { backend: makeWsSync({ url: `ws://127.0.0.1:${port}/sync` }), onBackendIdMismatch: "shutdown" }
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
  describe("a device ahead of the history", () => {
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

    const event = (seqNum: number): LiveStoreEvent.Global.Encoded => ({
      name: "v1.ObjectRenamed",
      args: { id: "dune", name: `name ${seqNum}` },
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
  })
})
