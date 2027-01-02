import { assert, describe, it } from "@effect/vitest"
import { afterEach, beforeEach, vi } from "vitest"
import { readdirSync, readFileSync } from "node:fs"
import { closeOthers, forgetKey, keepKey, keyedFetch, keyWasLost, otherPages, readKey } from "./accessKey.ts"
import { browserFetch, pinRegistry } from "./replica.ts"

describe("the browser's access key", () => {
  const sent: Array<Headers> = []
  const replica = "a".repeat(64)
  beforeEach(() => {
    sent.length = 0
    const kept = new Map<string, Response>()
    const named = (name: string) => ({ put: async (at: string, response: Response) => void kept.set(name + at, response) })
    vi.stubGlobal("caches", {
      open: async (name: string) => named(name),
      match: async (at: string, { cacheName }: { cacheName: string }) => kept.get(cacheName + at)?.clone(),
      delete: async (name: string) => { for (const at of kept.keys()) if (at.startsWith(name)) kept.delete(at) }
    })
    const marks = new Map<string, string>()
    vi.stubGlobal("sessionStorage", {
      getItem: (name: string) => marks.get(name) ?? null, setItem: (name: string, value: string) => void marks.set(name, value), removeItem: (name: string) => void marks.delete(name)
    })
    vi.stubGlobal("fetch", async (_url: string, init: RequestInit) => {
      sent.push(new Headers(init.headers))
      return new Response(null, { headers: { "x-kwiz-replica": replica } })
    })
  })
  afterEach(() => vi.unstubAllGlobals())

  it("goes with every request once the browser has one, beside what the request has, and with none before and after", async () => {
    await keyedFetch("/folders")
    await keepKey("kos_owner_invented")
    await pinRegistry("/workspaces")
    await browserFetch("/folders", { headers: { range: "bytes=0-9" } })
    await browserFetch("/folders", { method: "POST" })
    await forgetKey()
    await browserFetch("/folders")
    const key = "Bearer kos_owner_invented"
    assert.deepStrictEqual(sent.map((headers) => headers.get("authorization")), [null, key, key, key, null])
    assert.strictEqual(sent[2]?.get("range"), "bytes=0-9")
    assert.strictEqual(sent[3]?.get("x-kwiz-replica"), replica)
  })

  it("is not used by a page in a frame, and is missed when it is gone without a turning off", async () => {
    assert.isFalse(keyWasLost())
    await keepKey("kos_owner_invented")
    vi.stubGlobal("window", { top: {} })
    assert.isUndefined(await readKey())
    await keyedFetch("/folders")
    assert.isNull(sent[0]?.get("authorization"))
    vi.stubGlobal("window", undefined)
    await caches.delete("knowledge-os-access")
    assert.isUndefined(await readKey())
    assert.isTrue(keyWasLost())
    await forgetKey()
    assert.isFalse(keyWasLost())
    // A key that the page has read was kept: when it goes later, another tab has turned the keys off.
    await keepKey("kos_owner_invented")
    assert.strictEqual(await readKey(), "kos_owner_invented")
    await caches.delete("knowledge-os-access")
    assert.isFalse(keyWasLost())
  })

  it("is asked for in one place: nothing else of the page reaches the server by itself", () => {
    const root = new URL(".", import.meta.url)
    const own = readdirSync(root, { recursive: true, encoding: "utf8" })
      .filter((file) => /\.tsx?$/.test(file) && !/\.test\.tsx?$/.test(file) && file !== "accessKey.ts")
      .filter((file) => /(?<![\w.])fetch\(|\b(EventSource|WebSocket|XMLHttpRequest|sendBeacon)\(/.test(readFileSync(new URL(file, root), "utf8")))
    assert.deepStrictEqual(own, [])
  })
})

describe("the other pages of this browser", () => {
  afterEach(() => vi.unstubAllGlobals())
  it("are counted by their locks, without this page and without other locks", async () => {
    vi.stubGlobal("navigator", { locks: {
      request: async (name: string, ask: (lock: { name: string }) => Promise<number>) => ask({ name }),
      query: async () => ({ held: [
        { name: "knowledge-os-access", clientId: "this" },
        { name: "knowledge-os-session/1", clientId: "this" },
        { name: "knowledge-os-session/2", clientId: "that" },
        { name: "livestore-tab-lock", clientId: "that" }
      ] })
    } })
    assert.strictEqual(await otherPages(), 1)
    assert.include(closeOthers(1), "Close the other page of Knowledge OS in this browser first.")
    assert.include(closeOthers(3), "Close the other 3 pages of Knowledge OS in this browser first.")
  })
})
