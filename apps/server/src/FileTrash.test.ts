// The one check of the trash (SPEC-094 AC-1) on an invented Lake: file A (content X) in the trash; B1 and B2 (content Y), B1 in
// the trash; C (content Z) gone from its folder; a file with no version in the trash.
import { NodeServices } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { LakeStore } from "@knowledge-os/lake/LakeStore"
import { Files, Folders, Objects } from "@knowledge-os/lake/operations"
import { events } from "@knowledge-os/lake/Schema"
import { commit, remote } from "@knowledge-os/lake/testing"
import { Context, Effect, FileSystem, type Scope } from "effect"
import { contentInTrash, fileInTrash, holdersByContent, openFileIds, reduceFileIds } from "./FileTrash.ts"
import { freshHistory, serverCopy } from "./testing.ts"

const idOf = (letter: string) => `sha256:${letter.repeat(64)}`

const live = <A, E>(effect: Effect.Effect<A, E, FileSystem.FileSystem | Scope.Scope>) =>
  effect.pipe(Effect.scoped, Effect.provide(NodeServices.layer))

const lake = Effect.fnUntraced(function*() {
  const fs = yield* FileSystem.FileSystem
  const copy = yield* serverCopy(yield* freshHistory, yield* fs.makeTempDirectoryScoped(), yield* Effect.scope)
  const store = Context.get(copy.context, LakeStore)
  const folder = yield* copy.run(Folders.record({ name: "Library" }))
  let made = 0
  const file = (contentId: string) =>
    copy.run(Files.record({
      placement: { folderId: folder.id, path: `file-${++made}.md` },
      version: { contentId, size: 10, modifiedAt: "2026-11-30T09:00:00Z" }
    }))
  const a = yield* file(idOf("a"))
  const b1 = yield* file(idOf("b"))
  const b2 = yield* file(idOf("b"))
  const c = yield* file(idOf("c"))
  yield* copy.run(Files.markGone({ id: c.id }))
  const bare = "bare-file"
  yield* copy.run(commit(
    events.objectCreated({ id: bare, typeId: "system:file", name: "", ...remote(1) }),
    events.filePlacementStarted({ id: bare, folderId: "any-folder", path: "bare.md", ...remote(2) })
  ))
  yield* copy.run(Objects.trash({ id: a.id }))
  yield* copy.run(Objects.trash({ id: b1.id }))
  yield* copy.run(Objects.trash({ id: bare }))
  return { copy, store, a, b1, b2, c, bare }
})

describe("FileTrash", () => {
  it.live("says whether a content or a file is in the trash (AC-1)", () =>
    live(Effect.gen(function*() {
      const { store, a, b1, b2, c, bare } = yield* lake()
      assert.isTrue(contentInTrash(store, idOf("a")))
      for (const content of [idOf("b"), idOf("c"), idOf("d")]) assert.isFalse(contentInTrash(store, content))
      for (const id of [a.id, b1.id, bare]) assert.isTrue(fileInTrash(store, id), id)
      for (const id of [b2.id, c.id, "no-such-id"]) assert.isFalse(fileInTrash(store, id), id)
      const holders = holdersByContent(store)
      assert.deepStrictEqual(holders.get(idOf("b")), { open: [{ id: b2.id, gone: false }], trashed: [b1.id] })
      assert.deepStrictEqual(holders.get(idOf("a")), { open: [], trashed: [a.id] })
      assert.deepStrictEqual(holders.get(idOf("c")), { open: [{ id: c.id, gone: true }], trashed: [] })
      assert.sameMembers([...holders.keys()], [idOf("a"), idOf("b"), idOf("c")])
      // Search's holders: the files outside the trash that are not gone.
      const forSearch = [...holders].flatMap(([content, held]) => {
        const files = held.open.filter((file) => !file.gone).map((file) => file.id)
        return files.length === 0 ? [] : [[content, files] as const]
      })
      assert.deepStrictEqual(forSearch, [[idOf("b"), [b2.id]]])
    })), 60_000)

  it.live("splits file IDs in the order given, and reduces a filter of them", () =>
    live(Effect.gen(function*() {
      const { store, a, b1, b2 } = yield* lake()
      assert.deepStrictEqual(openFileIds(store, [b2.id, a.id, b1.id]), { kept: [b2.id], trashed: [a.id, b1.id] })
      const filters = { kinds: ["text"], fileIds: [b1.id, b2.id] }
      assert.deepStrictEqual(reduceFileIds(store, filters), { filters: { kinds: ["text"], fileIds: [b2.id] }, dropped: 1, allTrashed: false })
      assert.deepStrictEqual(reduceFileIds(store, { fileIds: [a.id, b1.id] }), { filters: { fileIds: [] }, dropped: 2, allTrashed: true })
      const open = { fileIds: [b2.id] }
      assert.strictEqual(reduceFileIds(store, open).filters, open)
      const none = {}
      assert.deepStrictEqual(reduceFileIds(store, none), { filters: none, dropped: 0, allTrashed: false })
    })), 60_000)

  it.live("follows a restore and a new trash, and keeps one result between two changes of the Lake", () =>
    live(Effect.gen(function*() {
      const { copy, store, a, b2 } = yield* lake()
      // One map per change of the Lake: the same object comes back until the Lake changes.
      assert.strictEqual(holdersByContent(store), holdersByContent(store))
      const before = holdersByContent(store)
      yield* copy.run(Objects.restore({ id: a.id }))
      assert.notStrictEqual(holdersByContent(store), before)
      assert.isFalse(contentInTrash(store, idOf("a")))
      assert.isFalse(fileInTrash(store, a.id))
      yield* copy.run(Objects.trash({ id: b2.id }))
      assert.isTrue(contentInTrash(store, idOf("b")))
      yield* copy.run(Objects.restore({ id: b2.id }))
      assert.isFalse(contentInTrash(store, idOf("b")))
    })), 60_000)
})
