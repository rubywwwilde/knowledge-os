import { assert, describe, it } from "@effect/vitest"
import { SystemTables } from "@livestore/livestore"
import WaSqliteFactory from "@livestore/wa-sqlite/dist/wa-sqlite.node.mjs"
import * as WaSqlite from "@livestore/wa-sqlite/src/sqlite-api.js"
import { afterEach, vi } from "vitest"
import { browserStore } from "../replica.ts"
import { makeWorkspace } from "../workspace.ts"
import { assess, close, type Deps, isClosed, makeOpen, type Memory, type Notice, type OldCopy, wording } from "./oldCopy.ts"

const sqlite3 = WaSqlite.Factory(await WaSqliteFactory())
const reader = makeOpen(sqlite3, 100)
const open = async (bytes: Uint8Array<ArrayBuffer>) => reader(bytes)

// LiveStore's own table definitions, written as its migrations write them (schema-management/migrations.ts, `migrateTable`).
const tables = SystemTables.eventlogSystemTables.map(({ sqliteDef: { ast } }) => {
  const keys = ast.columns.filter((column) => column.primaryKey).map((column) => `"${column.name}"`)
  const columns = ast.columns.map((column) => `"${column.name}" ${column.type._tag}${column.nullable ? "" : " not null"}`)
  return `create table "${ast.name}" (${columns.join(", ")}, primary key (${keys.join(", ")})) strict`
})

interface Log {
  /** The last number the server confirmed, as saved. */
  readonly head: number | undefined
  /** The events for the server. Those up to the head carry the server's metadata, as a pull leaves them. */
  readonly globals: ReadonlyArray<number>
  /** Those of `globals` no pull has confirmed: they carry no metadata although the head is at or past them. */
  readonly unconfirmed?: ReadonlyArray<number>
  /** Those of `globals` this browser rebased: generation 1, and never any metadata, confirmed or not. */
  readonly rebased?: ReadonlyArray<number>
  /** The screen's own events, each after the event for the server with this number. */
  readonly clientOnly?: ReadonlyArray<number>
}

const SOME = '{"_tag":"Some","value":{"_tag":"SyncMessage.SyncMetadata","createdAt":"2026-01-01T00:00:00.000Z"}}'
const NONE = '{"_tag":"None"}'

// A real small event log.
const eventlog = async ({ head, globals, unconfirmed = [], rebased = [], clientOnly = [] }: Log) => {
  const db = sqlite3.open_v2Sync(":memory:")
  const row = (global: number, client: number) => {
    const generation = rebased.includes(global) ? 1 : 0
    const confirmed = client === 0 && generation === 0 && global <= (head ?? 0) && !unconfirmed.includes(global)
    return `insert into eventlog values (${global}, ${client}, ${generation}, ${client === 0 ? global - 1 : global}, 0, 0, 'e', '{}', 'device', 'session', 1, '${confirmed ? SOME : NONE}')`
  }
  const statements = [
    ...tables,
    ...(head === undefined ? [] : [`insert into __livestore_sync_status (head) values (${head})`]),
    ...globals.map((global) => row(global, 0)),
    ...clientOnly.map((global, i) => row(global, i + 1))
  ]
  // One statement at a time: the next is prepared only once the earlier ones have run.
  for (const statement of statements) await sqlite3.exec(db, statement)
  const bytes = sqlite3.serialize(db, "main")
  await sqlite3.close(db)
  return bytes
}

// A file of the access handle pool: a 4096-byte header with the logical path, flags and a digest of both, then the database.
const digest = (corpus: Uint8Array) => {
  let h1 = 0xde_ad_be_ef
  let h2 = 0x41_c6_ce_57
  for (const value of corpus) {
    h1 = Math.imul(h1 ^ value, 2_654_435_761)
    h2 = Math.imul(h2 ^ value, 1_597_334_677)
  }
  h1 = Math.imul(h1 ^ (h1 >>> 16), 2_246_822_507) ^ Math.imul(h2 ^ (h2 >>> 13), 3_266_489_909)
  h2 = Math.imul(h2 ^ (h2 >>> 16), 2_246_822_507) ^ Math.imul(h1 ^ (h1 >>> 13), 3_266_489_909)
  return new Uint32Array([h1 >>> 0, h2 >>> 0])
}
const poolFile = (path: string, data: Uint8Array, modified = 1000, damage = false) => {
  const bytes = new Uint8Array(4096 + data.length)
  bytes.set(new TextEncoder().encode(path))
  new DataView(bytes.buffer).setUint32(512, 0x100)
  bytes.set(new Uint8Array(digest(bytes.subarray(0, 516)).buffer), 516)
  if (damage) bytes[3] = 7
  bytes.set(data, 4096)
  return new File([bytes], "pool", { lastModified: modified })
}

const root = (folders: Record<string, Array<File>>) => ({
  async getDirectoryHandle(name: string) {
    const files = folders[name]
    if (files === undefined) throw new Error("not found")
    return {
      async *entries() {
        for (const [i, file] of files.entries()) yield [`f${i}`, { kind: "file", getFile: async () => file }] as [string, { kind: string; getFile: () => Promise<File> }]
      }
    }
  }
})

const copyOf = (id: string): OldCopy => ({ name: `livestore-${id}@7`, storeId: id })
const memoryOf = (): Memory & { readonly items: Map<string, string> } => {
  const items = new Map<string, string>()
  return { items, getItem: (key) => items.get(key) ?? null, setItem: (key, value) => void items.set(key, value) }
}
const deps = (extra: Partial<Deps> = {}): Deps => ({ open, held: async () => false, memory: undefined, ...extra })
const withLog = async (options: Log, extra: Array<File> = [], modified = 1000) =>
  [poolFile("/eventlog.db", await eventlog(options), modified), poolFile("/state.db", new Uint8Array(10)), ...extra]

describe("what an old copy still holds", () => {
  it("says nothing when the server took everything, and counts what it did not take", async () => {
    const folders = {
      "livestore-synced@7": await withLog({ head: 3, globals: [1, 2, 3] }),
      "livestore-empty@7": await withLog({ head: 0, globals: [] }),
      "livestore-two@7": await withLog({ head: 3, globals: [1, 2, 3, 4, 5] })
    }
    assert.isUndefined(await assess(root(folders), [copyOf("synced"), copyOf("empty")], deps()))
    // The screen's own state (client-only events) is never sent, so it is not counted.
    const screen = { "livestore-screen@7": await withLog({ head: 2, globals: [1, 2, 3], clientOnly: [2, 3] }) }
    assert.strictEqual((await assess(root(screen), [copyOf("screen")], deps()))?.unsent, 1)
    const notice = await assess(root(folders), [copyOf("synced"), copyOf("two")], deps())
    assert.strictEqual(notice?.unsent, 2)
    assert.isFalse(notice?.doubtful)
    // Never as the exact number: a copy whose edits a stopped pull passed over can look finished (see oldCopy.ts).
    assert.include(wording(notice!), "holds at least 2 changes")
    assert.include(wording(notice!), "They were not imported")
    const one = wording({ unsent: 1, doubtful: false, unchecked: false })
    assert.include(one, "holds at least 1 change from")
    assert.include(one, "It was not imported")
  })

  // LiveStore saves the head of a pull before it rolls back this browser's unsent events and writes the pulled ones.
  it("doesn't take the head of a stopped pull for the server's word", async () => {
    const stopped: Record<string, Log> = {
      // Three unsent edits after event 3, and a pull that brought more events than that, as many, or fewer.
      pastTheLast: { head: 8, globals: [1, 2, 3, 4, 5, 6], unconfirmed: [4, 5, 6] },
      atTheLast: { head: 6, globals: [1, 2, 3, 4, 5, 6], unconfirmed: [4, 5, 6] },
      insideThem: { head: 5, globals: [1, 2, 3, 4, 5, 6], unconfirmed: [4, 5] },
      // The rollback had already deleted them; a client-only event of the screen may stay, and says nothing of the server.
      rolledBack: { head: 6, globals: [1, 2, 3] },
      rolledBackButTheScreen: { head: 6, globals: [1, 2, 3], clientOnly: [3, 6] },
      nothingLeft: { head: 3, globals: [] }
    }
    for (const [name, log] of Object.entries(stopped)) {
      const notice = await assess(root({ "livestore-x@7": await withLog(log) }), [copyOf("x")], deps())
      assert.deepStrictEqual([notice?.unsent, notice?.doubtful], [0, true], name)
      assert.include(wording(notice!), "may still hold edits")
    }
  })

  it("stays silent about a copy whose events were rebased and then confirmed", async () => {
    // Two browsers that edit at once: the server has 4 and 5, but LiveStore never marks a rebased event as confirmed.
    const folders = { "livestore-x@7": await withLog({ head: 5, globals: [1, 2, 3, 4, 5], rebased: [4, 5], clientOnly: [5] }) }
    assert.isUndefined(await assess(root(folders), [copyOf("x")], deps()))
  })

  it("adds the copies up, and one that cannot be read makes the answer cautious but keeps the number", async () => {
    const folders = {
      "livestore-a@7": await withLog({ head: 0, globals: [1] }),
      "livestore-b@7": await withLog({ head: 0, globals: [1, 2] }),
      "livestore-broken@7": [poolFile("/eventlog.db", new TextEncoder().encode("not a database ".repeat(20)))]
    }
    const notice = await assess(root(folders), [copyOf("a"), copyOf("b"), copyOf("broken")], deps())
    assert.deepStrictEqual([notice?.unsent, notice?.doubtful], [3, true])
    assert.include(wording(notice!), "at least 3 changes")
    const alone = await assess(root(folders), [copyOf("broken")], deps())
    assert.deepStrictEqual([alone?.unsent, alone?.doubtful], [0, true])
    assert.include(wording(alone!), "may still hold")
  })

  it("never says nothing is unsent from a doubtful read", async () => {
    const synced = { head: 2, globals: [1, 2] }
    const folders: Record<string, Array<File>> = {
      journal: await withLog(synced, [poolFile("/eventlog.db-journal", new Uint8Array(512))]),
      wal: await withLog(synced, [poolFile("/eventlog.db-wal", new Uint8Array(512))]),
      noHead: await withLog({ head: undefined, globals: [1] }),
      noLog: [poolFile("/state.db", new Uint8Array(10))],
      damagedHeader: [poolFile("/eventlog.db", await eventlog(synced), 1000, true)],
      tab: await withLog(synced)
    }
    const names = Object.keys(folders)
    for (const name of names) {
      const notice = await assess(root(Object.fromEntries(names.map((n) => [`livestore-${n}@7`, folders[n]!]))), [copyOf(name)], deps({ held: async (id) => id === "tab" }))
      assert.isTrue(notice?.doubtful, name)
    }
    const missing = await assess(root({}), [copyOf("gone")], deps())
    assert.isTrue(missing?.doubtful)
    // An empty journal, as the pool keeps after a commit, is not a leftover.
    assert.isUndefined(await assess(root({ "livestore-ok@7": await withLog(synced, [poolFile("/eventlog.db-journal", new Uint8Array(0))]) }), [copyOf("ok")], deps()))
  })

  it("reads a copy again only when its files changed, and never trusts a read made while a tab held it", async () => {
    const memory = memoryOf()
    let opened = 0
    const counting = deps({ memory, open: async (bytes) => (opened++, open(bytes)) })
    const one = [copyOf("a")]
    const folders = { "livestore-a@7": await withLog({ head: 0, globals: [1] }) }
    await assess(root(folders), one, counting)
    await assess(root(folders), one, counting)
    assert.strictEqual(opened, 1)
    const later = { "livestore-a@7": await withLog({ head: 0, globals: [1, 2] }, [], 2000) }
    assert.strictEqual((await assess(root(later), one, counting))?.unsent, 2)
    assert.strictEqual(opened, 2)
    const held = memoryOf()
    await assess(root(folders), one, deps({ memory: held, held: async () => true }))
    assert.strictEqual(opened, 2)
    assert.notInclude(held.items.get("knowledge-os-old-copy-verdicts") ?? "", "livestore-a@7")
  })

  it("remembers a closing for these copies as they were, and for no other", async () => {
    const memory = memoryOf()
    const folders = {
      "livestore-a@7": await withLog({ head: 0, globals: [1, 2] }),
      "livestore-b@7": await withLog({ head: 0, globals: [1] })
    }
    const both = (await assess(root(folders), [copyOf("a"), copyOf("b")], deps({ memory })))!
    assert.isFalse(isClosed(both, memory))
    close(both, memory)
    assert.isTrue(isClosed(both, memory))
    // One copy less is still closed; a copy that gained a change, or a new copy, is not.
    assert.isTrue(isClosed((await assess(root(folders), [copyOf("a")], deps({ memory })))!, memory))
    const gained = { ...folders, "livestore-a@7": await withLog({ head: 0, globals: [1, 2, 3] }, [], 2000) }
    assert.isFalse(isClosed((await assess(root(gained), [copyOf("a")], deps({ memory })))!, memory))
    const added = { ...folders, "livestore-c@7": await withLog({ head: 0, globals: [1] }) }
    assert.isFalse(isClosed((await assess(root(added), [copyOf("a"), copyOf("c")], deps({ memory })))!, memory))
    // Memory that cannot be read or written never hides the notice.
    const refusing: Memory = { getItem: () => { throw new Error("no") }, setItem: () => { throw new Error("no") } }
    close(both, refusing)
    assert.isFalse(isClosed(both, refusing))
    assert.isFalse(isClosed(both, undefined))
  })

  it("keeps what another workspace of this browser closed and read", async () => {
    const memory = memoryOf()
    let opened = 0
    const counting = deps({ memory, open: async (bytes) => (opened++, open(bytes)) })
    const folders = {
      "livestore-a@7": await withLog({ head: 0, globals: [1] }),
      "livestore-b@7": await withLog({ head: 0, globals: [1] })
    }
    const look = async (id: string) => (await assess(root(folders), [copyOf(id)], counting))!
    close(await look("a"), memory)
    close(await look("b"), memory)
    assert.isTrue(isClosed(await look("a"), memory))
    assert.isTrue(isClosed(await look("b"), memory))
    assert.strictEqual(opened, 2)
    // A copy closed again, as it is now, replaces its earlier closing: one entry for each copy.
    const gained = { ...folders, "livestore-a@7": await withLog({ head: 0, globals: [1, 2] }, [], 2000) }
    close((await assess(root(gained), [copyOf("a")], counting))!, memory)
    assert.lengthOf(JSON.parse(memory.items.get("knowledge-os-old-copy-closed")!), 2)
  })
})

// "Load restored history" on a page of an installation: `unsent` events of its own copy that the server never took, or a
// copy that can't be read. The page's own shared worker holds the store's lock all the while.
describe("loading a restored history", () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    vi.resetModules()
  })

  const page = async (verdict: { value: number | "unreadable" }) => {
    const replica = "a".repeat(64)
    const removed: Array<string> = []
    const here = `livestore-${browserStore(makeWorkspace("/"), replica).storeId}@6`
    let modified = 1
    const root = {
      async *entries() { if (!removed.includes(here)) yield [here, {}] as [string, unknown] },
      async getDirectoryHandle() {
        if (verdict.value === "unreadable") throw new Error("unreadable")
        const log = await eventlog({ head: 1, globals: [1, 2, 3, 4].slice(0, verdict.value + 1) })
        const file = poolFile("/eventlog.db", log, modified)
        return { async *entries() { yield ["f", { kind: "file", getFile: async () => file }] as [string, { kind: string; getFile: () => Promise<File> }] } }
      },
      async removeEntry(name: string) { removed.push(name) }
    }
    vi.stubGlobal("navigator", { storage: { getDirectory: async () => root }, locks: { query: async () => ({ held: [{ name: `livestore-shared-worker-termination-lock-${browserStore(makeWorkspace("/"), replica).storeId}` }] }) } })
    vi.stubGlobal("fetch", async () => new Response(null, { headers: { "x-kwiz-replica": replica } }))
    vi.resetModules()
    await (await import("../replica.ts")).pinRegistry("/workspaces")
    const { loadRestoredHistory } = await import("./restored.ts")
    return {
      removed, here,
      touch: () => void modified++,
      load: (confirmed?: Notice) => loadRestoredHistory(makeWorkspace("/"), confirmed, { open })
    }
  }

  // What the first press returns: always a question, so a test that gets another answer fails here.
  const question = async (answer: Promise<string | Notice>) => {
    const asked = await answer
    if (typeof asked === "string") throw new Error(`expected a question, not "${asked}"`)
    return asked
  }

  it("always asks first, and deletes the copy once that is confirmed", async () => {
    for (const [value, unsent, doubtful] of [[0, 0, false], [2, 2, false], ["unreadable", 0, true]] as const) {
      const { here, load, removed } = await page({ value })
      const asked = await question(load())
      assert.deepStrictEqual([asked.unsent, asked.doubtful], [unsent, doubtful])
      assert.deepStrictEqual(removed, [])
      assert.strictEqual(await load(asked), "reload")
      assert.deepStrictEqual(removed, [here])
    }
  })

  it("asks again when the copy holds other unsent changes than when the person was asked", async () => {
    for (const [first, then] of [[0, 1], [1, 2]] as const) {
      const verdict = { value: first as number }
      const { load, removed, touch } = await page(verdict)
      const asked = await question(load())
      verdict.value = then
      touch()
      assert.strictEqual((await question(load(asked))).unsent, then)
      assert.deepStrictEqual(removed, [])
    }
  })

  it("doesn't ask again when nothing is unsent any more", async () => {
    const verdict = { value: 1 }
    const { here, load, removed, touch } = await page(verdict)
    const asked = await question(load())
    verdict.value = 0
    touch()
    assert.strictEqual(await load(asked), "reload")
    assert.deepStrictEqual(removed, [here])
  })
})
