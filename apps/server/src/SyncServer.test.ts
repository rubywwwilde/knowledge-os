// The sync server on a real port, with devices that run packages/lake and
// connect through LiveStore's own WebSocket client, as the browser does.
import { NodeCrypto, NodeHttpServer } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import * as LakeStore from "@knowledge-os/lake/LakeStore"
import { allRows, lakeOn, type Provided } from "@knowledge-os/lake/testing"
import { makeAdapter } from "@livestore/adapter-node"
import { makeWsSync } from "@livestore/sync-cf/client"
import { Context, Duration, Effect, Layer, Schedule } from "effect"
import { HttpRouter, HttpServer } from "effect/http"
import { createServer as createHttpServer } from "node:http"
import { createConnection, createServer as createTcpServer, type Socket } from "node:net"
import { SyncHistory } from "./SyncHistory.ts"
import { SyncRoutes } from "./SyncServer.ts"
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

const device = Effect.fnUntraced(function*(clientId: string, port: number) {
  const adapter = makeAdapter({
    storage: { type: "in-memory" },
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
})
