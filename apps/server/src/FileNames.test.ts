// The names of a content's open holders (SPEC-113, AC-1) on an invented Lake: two watched files with one content, a trashed
// holder, a gone holder, an upload, and the names the door would refuse.
import { readFileSync } from "node:fs"
import { NodeServices } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { LakeStore } from "@knowledge-os/lake/LakeStore"
import { Files, Folders, Objects } from "@knowledge-os/lake/operations"
import { Context, Effect, FileSystem, type Scope } from "effect"
import { listNames, makeNamesOf, maxNameBytes, passesDoorRules } from "./FileNames.ts"
import { freshHistory, serverCopy } from "./testing.ts"

const idOf = (letter: string) => `sha256:${letter.repeat(64)}`

const live = <A, E>(effect: Effect.Effect<A, E, FileSystem.FileSystem | Scope.Scope>) =>
  effect.pipe(Effect.scoped, Effect.provide(NodeServices.layer))

const lake = Effect.fnUntraced(function*() {
  const fs = yield* FileSystem.FileSystem
  const copy = yield* serverCopy(yield* freshHistory, yield* fs.makeTempDirectoryScoped(), yield* Effect.scope)
  const store = Context.get(copy.context, LakeStore)
  const folder = yield* copy.run(Folders.record({ name: "Invented folder" }))
  const place = (contentId: string, path: string) =>
    copy.run(Files.record({
      placement: { folderId: folder.id, path },
      version: { contentId, size: 10, modifiedAt: "2026-11-30T09:00:00Z" }
    }))
  const upload = (contentId: string, name: string) =>
    copy.run(Files.record({ name, version: { contentId, size: 10, modifiedAt: "2026-11-30T09:00:00Z" } }))
  return { copy, store, place, upload }
})

describe("FileNames", () => {
  it.live("sends both holders' paths, sorted, and leaves out a holder in the trash and a gone one", () =>
    live(Effect.gen(function*() {
      const { copy, store, place } = yield* lake()
      yield* place(idOf("a"), "b/y.csv")
      yield* place(idOf("a"), "a/x.csv")
      const trashed = yield* place(idOf("a"), "t/trashed.csv")
      const gone = yield* place(idOf("a"), "g/gone.csv")
      yield* copy.run(Objects.trash({ id: trashed.id }))
      yield* copy.run(Files.markGone({ id: gone.id }))
      const namesOf = makeNamesOf(store, () => "")
      assert.deepStrictEqual(namesOf(idOf("a")), { names: ["a/x.csv", "b/y.csv"], leftOut: 0 })
      assert.deepStrictEqual(namesOf(idOf("z")), { names: [], leftOut: 0 })
    })))

  it.live("gives an upload the name UploadNames gives, also after a rename in the app", () =>
    live(Effect.gen(function*() {
      const { copy, store, upload } = yield* lake()
      const file = yield* upload(idOf("b"), "Original.pdf")
      const recorded = new Map([[file.id, "Original.pdf"]])
      const namesOf = makeNamesOf(store, (fileId) => recorded.get(fileId) ?? "")
      yield* copy.run(Objects.rename({ id: file.id, name: "Renamed.pdf" }))
      assert.deepStrictEqual(namesOf(idOf("b")), { names: ["Original.pdf"], leftOut: 0 })
    })))

  it.live("leaves out a name the door would refuse and counts it, and sends nothing of the folder's location", () =>
    live(Effect.gen(function*() {
      const { store, place, upload } = yield* lake()
      yield* place(idOf("c"), "ok/fine.csv")
      yield* place(idOf("c"), `${"x".repeat(maxNameBytes)}.csv`)
      yield* place(idOf("c"), "bad\u0001name.csv")
      const slash = yield* upload(idOf("c"), "/etc/upload.csv")
      yield* upload(idOf("c"), "")
      const namesOf = makeNamesOf(store, (fileId) => fileId === slash.id ? "/etc/upload.csv" : "")
      assert.deepStrictEqual(namesOf(idOf("c")), { names: ["ok/fine.csv"], leftOut: 4 })
      assert.isFalse(JSON.stringify(namesOf(idOf("c"))).includes("Invented folder"))
    })))

  it.live("keeps eight names and counts the ninth", () =>
    live(Effect.gen(function*() {
      const { store, place } = yield* lake()
      for (let index = 9; index >= 1; index--) yield* place(idOf("d"), `f${index}.csv`)
      const found = makeNamesOf(store, () => "")(idOf("d"))
      assert.deepStrictEqual(found.names, [1, 2, 3, 4, 5, 6, 7, 8].map((n) => `f${n}.csv`))
      assert.strictEqual(found.leftOut, 1)
    })))

  it.live("follows the Lake: a later placement shows at the next call", () =>
    live(Effect.gen(function*() {
      const { store, place } = yield* lake()
      const namesOf = makeNamesOf(store, () => "")
      assert.deepStrictEqual(namesOf(idOf("e")).names, [])
      yield* place(idOf("e"), "late/file.csv")
      assert.deepStrictEqual(namesOf(idOf("e")).names, ["late/file.csv"])
    })))
})

describe("the door's rules", () => {
  it("accepts the names a person keeps and refuses the rest", () => {
    for (const good of ["a.csv", "invest/qadam/dataroom-metrics.csv", "Поток 1–3.csv", "..hidden", "a..b/c", "é".repeat(512)]) {
      assert.isTrue(passesDoorRules(good), good)
    }
    const bad = ["", "/a", "a/../b", "./a", "a/.", "..", "a\u0000b", "a\nb", "a\u007fb", "a\u0085b", "a\u2028b", "a\u2029b", "\ud800x",
      "é".repeat(513), "x".repeat(maxNameBytes + 1)]
    for (const name of bad) assert.isFalse(passesDoorRules(name), JSON.stringify(name))
  })

  it("agrees with the door on the shared fixture", () => {
    const fixture = JSON.parse(readFileSync(new URL("../../mdfy-pipeline/tests/fixtures/name_rules.json", import.meta.url), "utf8")) as {
      accepted: ReadonlyArray<string | { unit: string; times: number; suffix: string }>
      refused: ReadonlyArray<string | { unit: string; times: number; suffix: string }>
    }
    const text = (item: string | { unit: string; times: number; suffix: string }) =>
      typeof item === "string" ? item : item.unit.repeat(item.times) + item.suffix
    for (const item of fixture.accepted) assert.isTrue(passesDoorRules(text(item)), text(item).slice(0, 40))
    for (const item of fixture.refused) assert.isFalse(passesDoorRules(text(item)), JSON.stringify(text(item).slice(0, 40)))
  })

  it("sorts by UTF-8 bytes and removes duplicates", () => {
    // By UTF-16 units U+1F600 (D83D ...) would sort before U+FF5E; by UTF-8 bytes (F0 after EF) it sorts after it.
    const found = listNames(["\u{1F600}", "～", "b", "a", "b"])
    assert.deepStrictEqual(found.names, ["a", "b", "～", "\u{1F600}"])
    assert.strictEqual(found.leftOut, 0)
  })
})
