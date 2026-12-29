import { assert, describe, it } from "@effect/vitest"
import { afterEach, vi } from "vitest"
import { makeWorkspace } from "../workspace.ts"
import { browserStore, replicaOf } from "../replica.ts"
import { close, isClosed, wording } from "./oldCopy.ts"
import { isReplacedHistory, otherCopy, removeStoreCopy } from "./restored.ts"

const folder = (names: Array<string>) => ({
  removed: [] as Array<string>,
  async *entries(): AsyncIterable<[string, unknown]> { for (const name of [...names]) yield [name, {}] },
  async removeEntry(name: string) { this.removed.push(name) }
})

describe("loading restored history", () => {
  it("recognises the stop that a restore causes, and no other", () => {
    assert.isTrue(isReplacedHistory({ _tag: "UnexpectedError.BackendIdMismatch" }))
    assert.isFalse(isReplacedHistory({ _tag: "Other" }))
    assert.isTrue(isReplacedHistory({ _tag: "BackendIdMismatchError", expected: "01a2", received: "01a1" }))
    // The server's answer to a change of a newer version: this copy may be the only place it is in, so nothing offers to delete it.
    assert.isFalse(isReplacedHistory({ _tag: "BackendIdMismatchError", expected: "01a2", received: "event_unreadable" }))
    assert.isFalse(isReplacedHistory(undefined))
  })

  it("removes only the entries of this workspace's store", async () => {
    const root = folder(["livestore-store-a@7", "livestore-store-b@7", "livestore-store-aa@7", "unrelated-store-a@7", "livestore-store-a@7.bak"])
    const names = await removeStoreCopy(root, "store-a")
    assert.deepStrictEqual(names, ["livestore-store-a@7"])
    assert.deepStrictEqual(root.removed, ["livestore-store-a@7"])
  })

  it("takes an entry that is no longer there as removed, and tells every other failure", async () => {
    const failing = (name: string) => ({ ...folder(["livestore-store-a@6", "livestore-store-a@7"]), async removeEntry(entry: string) {
      if (entry.endsWith("@6")) throw new DOMException("no", name)
      this.removed.push(entry)
    } })
    const gone = failing("NotFoundError")
    await removeStoreCopy(gone, "store-a")
    assert.deepStrictEqual(gone.removed, ["livestore-store-a@7"])
    const refused = await removeStoreCopy(failing("UnknownError"), "store-a").then(() => "removed", (error: DOMException) => error.name)
    assert.strictEqual(refused, "UnknownError")
  })
})

describe("a browser replica is pinned before opening the Lake", () => {
  const a = "a".repeat(64)
  const b = "b".repeat(64)
  const workspace = makeWorkspace("/")
  const served = (value: string) => new Response(null, { headers: { "x-kwiz-replica": value } })

  it("never assumes an unreadable identity is a development workspace", () => {
    assert.throws(() => replicaOf(new Response(null)))
    assert.throws(() => replicaOf(served("wrong")))
    assert.isUndefined(replicaOf(served("unmanaged")))
    assert.strictEqual(replicaOf(served(a)), a)
  })

  it("isolates the local copies without changing the wire ID or the workspace alias", () => {
    const first = browserStore(workspace, a)
    const second = browserStore(workspace, b)
    assert.notStrictEqual(first.storeId, second.storeId)
    assert.notStrictEqual(first.storeId, workspace.storeId)
    assert.deepStrictEqual(first, browserStore(makeWorkspace("/w/default/"), a))
    assert.deepStrictEqual(first.syncPayload, { store: workspace.storeId, replica: a })
    assert.deepStrictEqual(browserStore(makeWorkspace("/w/a/"), a).syncPayload, { workspace: "a", store: "workspace-a", replica: a })
    assert.strictEqual(browserStore(workspace).storeId, workspace.storeId)
  })

  it("warns about old copies and preserves them even on an explicit restore", async () => {
    const current = browserStore(workspace, b).storeId
    const here = `livestore-${current}@6`
    const old = `livestore-${browserStore(workspace, a).storeId}@6`
    const original = `livestore-${workspace.storeId}@6`
    const unrelated = `livestore-${browserStore(makeWorkspace("/w/a/"), a).storeId}@6`
    assert.isFalse(await otherCopy(folder([here, unrelated]), workspace, current))
    for (const previous of [old, original]) {
      const root = folder([here, previous, unrelated])
      assert.isTrue(await otherCopy(root, workspace, current))
      assert.deepStrictEqual(root.removed, [])
      await removeStoreCopy(root, current)
      assert.deepStrictEqual(root.removed, [here])
    }
  })
})

describe("the installation that the server now belongs to", () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.resetModules()
  })

  it("is told apart from this page's, and unknown when the server doesn't say", async () => {
    const registry = (value: string, status = 200) => async () => new Response(null, { status, headers: { "x-kwiz-replica": value } })
    vi.stubGlobal("fetch", registry("a".repeat(64)))
    vi.resetModules()
    await (await import("../replica.ts")).pinRegistry("/workspaces")
    const { servedInstallation } = await import("./restored.ts")
    assert.strictEqual(await servedInstallation(), "same")
    vi.stubGlobal("fetch", registry("b".repeat(64)))
    assert.strictEqual(await servedInstallation(), "another")
    for (const unanswered of [registry("a".repeat(64), 503), registry("wrong"), () => Promise.reject(new TypeError("offline"))]) {
      vi.stubGlobal("fetch", unanswered)
      assert.strictEqual(await servedInstallation(), "unknown")
    }
  })
})

describe("a browser that refuses its private storage", () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.resetModules()
  })

  it("says it could not check, until that is closed", async () => {
    vi.stubGlobal("navigator", { storage: { getDirectory: () => Promise.reject(new Error("refused")) } })
    vi.stubGlobal("fetch", async () => new Response(null, { headers: { "x-kwiz-replica": "a".repeat(64) } }))
    // Fresh modules: the installation is pinned for the life of a page, and the other tests here run without one.
    vi.resetModules()
    await (await import("../replica.ts")).pinRegistry("/workspaces")
    const { oldCopyNotice } = await import("./restored.ts")
    const items = new Map<string, string>()
    const memory = { getItem: (key: string) => items.get(key) ?? null, setItem: (key: string, value: string) => void items.set(key, value) }
    const workspace = makeWorkspace("/")
    const notice = await oldCopyNotice(workspace, { memory })
    assert.include(wording(notice!), "could not check whether this browser holds edits from a previous installation")
    close(notice!, memory)
    assert.isUndefined(await oldCopyNotice(workspace, { memory }))
    // A copy found once the storage opens again was never closed: it has its own entry.
    assert.isFalse(isClosed({ ...notice!, seen: ["livestore-old@6|/eventlog.db:1:1|1"] }, memory))
  })
})
