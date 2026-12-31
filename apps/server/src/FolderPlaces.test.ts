// A watched folder that isn't at its place, and the question that adding another place asks then: which folder it is
// (FolderWatches.ts, FolderRoutes.ts). FolderWatches.test.ts covers the folders that are where they were.
import { NodeCrypto, NodeHttpServer, NodeServices } from "@effect/platform-node"
import { assert, describe, it } from "@effect/vitest"
import { LakeStore } from "@knowledge-os/lake/LakeStore"
import * as Queries from "@knowledge-os/lake/queries"
import { inMemory } from "@knowledge-os/lake/testing"
import { Context, Duration, Effect, FileSystem, Layer } from "effect"
import { HttpRouter } from "effect/http"
import { chmodSync, cpSync, existsSync, mkdirSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs"
import { basename } from "node:path"
import { vi } from "vitest"
import { BlobStore } from "./BlobStore.ts"
import { FolderRoutes } from "./FolderRoutes.ts"
import { FolderAccess } from "./FolderWatchAccess.ts"
import { FolderWatches } from "./FolderWatches.ts"
import { eventually } from "./testing.ts"
import { WatchedFiles } from "./WatchedFiles.ts"
import { WatchedFolders } from "./WatchedFolders.ts"

const services = Layer.mergeAll(NodeServices.layer, NodeCrypto.layer)

// A folder in `silent` is on a disk that doesn't answer (FolderWatchAccess.ts).
const silent = new Set<string>()
const ask = Effect.fnUntraced(function*(path: string) {
  while (silent.has(path)) yield* Effect.sleep(Duration.millis(10))
})
const access = { ask, patience: Duration.millis(300) }

// The lines of the server's log, for one block of them.
const written: Array<string> = []
const lines = (block: string) =>
  written.join("").split("\n").filter((line) => line.includes(`"${block}"`)).map((line) => JSON.parse(line) as Record<string, unknown>)

// The server's watches as they are after a start, and what the web app's requests get from them. Short waits, as in
// FolderWatches.test.ts.
const started = Effect.gen(function*() {
  const watches = Context.get(
    yield* Layer.build(FolderWatches.layer({
      watch: { quiet: Duration.millis(50), settle: Duration.millis(100), retry: Duration.millis(200), recheck: Duration.millis(200) }
    })),
    FolderWatches
  )
  const { handler } = yield* Effect.acquireRelease(
    Effect.sync(() =>
      HttpRouter.toWebHandler(
        FolderRoutes.pipe(Layer.provide([
          Layer.succeed(FolderWatches, watches), Layer.succeed(FolderAccess, access), NodeHttpServer.layerHttpServices, NodeServices.layer
        ])),
        { disableLogger: true }
      )
    ),
    (web) => Effect.promise(() => web.dispose())
  )
  const post = (body: unknown) =>
    Effect.promise(async () => {
      const response = await handler(new Request("http://127.0.0.1/folders", {
        method: "POST", headers: { host: "127.0.0.1:8100", "content-type": "application/json" }, body: JSON.stringify(body)
      }))
      const json: any = await response.json()
      return { status: response.status, json }
    })
  return { watches, post }
})

// A test with a directory to make folders in, and a server whose list of folders is the file `list`.
const withServer = <E>(
  name: string,
  body: (parent: string, list: string) => Effect.Effect<
    void, E, Effect.Services<typeof started> | WatchedFolders | WatchedFiles | FileSystem.FileSystem | LakeStore
  >
) =>
  it.live(name, () =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const parent = yield* fs.realPath(yield* fs.makeTempDirectoryScoped())
      const data = yield* fs.makeTempDirectoryScoped()
      const server = Layer.mergeAll(
        BlobStore.layer(yield* fs.makeTempDirectoryScoped()),
        WatchedFolders.layer(`${data}/watched-folders.json`),
        WatchedFiles.layer(`${data}/watched-files.sqlite`)
      ).pipe(Layer.provideMerge(services))
      silent.clear()
      written.length = 0
      const spy = vi.spyOn(process.stderr, "write").mockImplementation((chunk: string | Uint8Array) => {
        written.push(String(chunk))
        return true
      })
      yield* inMemory(Effect.scoped(body(parent, `${data}/watched-folders.json`)).pipe(
        Effect.provideService(FolderAccess, access), Effect.provide(server)
      )).pipe(Effect.ensuring(Effect.sync(() => { silent.clear(); spy.mockRestore() })))
    }).pipe(Effect.scoped, Effect.provide(services)), 60_000)

// The files of an invented folder, some of them in folders of it.
const names = (count: number) =>
  Array.from({ length: count }, (_, file) => file % 5 === 0 ? `letters/2026/${file}.md` : `${file}.md`)
const make = (root: string, count: number) => {
  mkdirSync(`${root}/letters/2026`, { recursive: true })
  for (const name of names(count)) writeFileSync(`${root}/${name}`, `${basename(root)} ${name}`)
  return root
}

// Every file the Lake has in a folder, as `path ID`, those that are gone marked so.
const filesIn = (folderId: string) =>
  LakeStore.use((store) => Effect.sync(() =>
    store.run(Queries.filesIn, folderId).map((file) => `${file.path} ${file.id}${file.gone ? " gone" : ""}`).sort()))
const folderNames = LakeStore.use((store) => Effect.sync(() => store.run(Queries.folders).map((folder) => folder.name).sort()))

// A folder that a server has taken in and that is then away: a copy of it is at the place given.
const takenIn = Effect.fnUntraced(function*(root: string, count: number, copy?: string) {
  make(root, count)
  const folderId = yield* Effect.scoped(Effect.gen(function*() {
    const { watches } = yield* started
    const added = yield* watches.add(root)
    yield* eventually(Effect.map(filesIn(added.folderId), (files) => files.length === count))
    return added.folderId
  }))
  if (copy !== undefined) cpSync(root, copy, { recursive: true, preserveTimestamps: true })
  rmSync(root, { recursive: true })
  return { folderId, files: yield* filesIn(folderId) }
})

const problemOf = (watches: FolderWatches["Service"], folderId: string) =>
  Effect.map(watches.list, (all) => all.find((each) => each.folderId === folderId)?.problem)
const passed = (watches: FolderWatches["Service"], folderId: string, files: number) =>
  eventually(Effect.map(watches.list, (all) => all.find((each) => each.folderId === folderId)?.lastPass?.files === files))

describe("A folder added while a watched one isn't at its place", () => {
  withServer("is asked about first, and as the same folder keeps its ID and its 25 files", (parent, list) =>
    Effect.gen(function*() {
      const [notes, moved] = [`${parent}/Notes`, `${parent}/disk/Notes`]
      const { files, folderId } = yield* takenIn(notes, 25, moved)
      const before = readFileSync(list, "utf8")
      yield* Effect.scoped(Effect.gen(function*() {
        const { post, watches } = yield* started
        const asked = yield* post({ path: moved })
        assert.deepStrictEqual(asked, {
          status: 409,
          json: {
            message: "“Notes” isn't at its place any more. Is this the same folder? 25 of its 25 known files are here.",
            away: [{ folderId, path: notes, known: 25, found: 25 }]
          }
        })
        // Nothing is recorded until there is an answer.
        assert.strictEqual(readFileSync(list, "utf8"), before)
        assert.deepStrictEqual(yield* folderNames, ["Notes"])
        assert.deepStrictEqual((yield* watches.list).map((each) => each.path), [notes])

        assert.deepStrictEqual(yield* post({ path: moved, sameAs: folderId }), { status: 200, json: { folderId } })
        yield* passed(watches, folderId, 25)
        assert.deepStrictEqual(yield* filesIn(folderId), files)
        assert.deepStrictEqual(yield* folderNames, ["Notes"])
        assert.deepStrictEqual((yield* watches.list).map((each) => [each.folderId, each.path, each.watched]), [[folderId, moved, true]])
        const [line, ...more] = lines("FOLDER_REBOUND")
        assert.lengthOf(more, 0)
        assert.deepInclude(line, { folder_id: folderId, known: 25, found: 25 })
        assert.notInclude(JSON.stringify(line), parent)
        // It is watched where it is now, and nothing looks at the place it left.
        writeFileSync(`${moved}/later.md`, "later")
        make(notes, 3)
        yield* passed(watches, folderId, 26)
        // Pressed once more, it is the folder that is watched already.
        assert.deepStrictEqual(yield* post({ path: moved, sameAs: folderId }), { status: 200, json: { folderId } })
      }))
      // A restart keeps the new place.
      const { watches } = yield* started
      yield* passed(watches, folderId, 26)
      assert.deepStrictEqual((yield* filesIn(folderId)).filter((file) => !file.startsWith("later.md ")), files)
      assert.deepStrictEqual(yield* folderNames, ["Notes"])
    }))

  withServer("is a folder of its own when a person says so, and the one that is away waits with its files", (parent) =>
    Effect.gen(function*() {
      const [notes, copy] = [`${parent}/Notes`, `${parent}/disk/Notes`]
      const { files, folderId } = yield* takenIn(notes, 25, copy)
      // Half copied.
      for (const name of names(25).slice(10)) rmSync(`${copy}/${name}`)
      const other = make(`${parent}/Recipes`, 0)
      writeFileSync(`${other}/soup.md`, "soup")
      const { post, watches } = yield* started
      const away = { folderId, path: notes, known: 25 }
      assert.deepStrictEqual((yield* post({ path: copy })).json.away, [{ ...away, found: 10 }])
      // One with none of its files can't be the same folder, whoever says so.
      assert.deepStrictEqual((yield* post({ path: other })).json.away, [{ ...away, found: 0 }])
      const refused = yield* post({ path: other, sameAs: folderId })
      assert.deepStrictEqual([refused.status, refused.json.away], [409, [{ ...away, found: 0 }]])
      assert.deepStrictEqual(yield* folderNames, ["Notes"])

      const added = yield* post({ path: other, sameAs: null })
      assert.strictEqual(added.status, 200)
      assert.notStrictEqual(added.json.folderId, folderId)
      yield* passed(watches, added.json.folderId, 1)
      assert.deepStrictEqual(yield* folderNames, ["Notes", "Recipes"])
      assert.deepStrictEqual(yield* filesIn(folderId), files)
      assert.strictEqual(yield* problemOf(watches, folderId), "It isn't there.")
      // A folder that is in the list is asked nothing.
      assert.deepStrictEqual(yield* post({ path: other }), added)
      yield* watches.stop(added.json.folderId)
      assert.deepStrictEqual(yield* post({ path: other }), added)
      // Nor one that was moved on its disk: it is known by its directory.
      renameSync(other, `${parent}/Meals`)
      assert.deepStrictEqual(yield* post({ path: `${parent}/Meals` }), added)
      // Back at its place, the first goes on as it was.
      cpSync(copy, notes, { recursive: true, preserveTimestamps: true })
      for (const name of names(25)) writeFileSync(`${notes}/${name}`, `Notes ${name}`)
      yield* passed(watches, folderId, 25)
      assert.deepStrictEqual(yield* filesIn(folderId), files)
    }))

  withServer("is asked nothing when the other is where it was, or its disk only says nothing", (parent, list) =>
    Effect.gen(function*() {
      const [notes, copy] = [`${parent}/Notes`, `${parent}/disk/Notes`]
      const { folderId } = yield* takenIn(notes, 5, copy)
      silent.add(notes)
      const { post, watches } = yield* started
      const other = yield* post({ path: make(`${parent}/Recipes`, 1) })
      assert.strictEqual(other.status, 200)
      silent.clear()
      yield* eventually(Effect.map(problemOf(watches, folderId), (problem) => problem === "It isn't there."))
      assert.strictEqual((yield* post({ path: make(`${parent}/Letters`, 1) })).status, 409)
      const before = readFileSync(list, "utf8")
      // Nor can it be a folder that this library doesn't have, such as one of another library.
      const foreign = yield* post({ path: copy, sameAs: "01a2bdcd-6ac4-79e0-b64e-7f8550e5468d" })
      assert.deepStrictEqual(foreign, { status: 400, json: { message: "The server has no such folder that this one could be." } })
      assert.strictEqual(readFileSync(list, "utf8"), before)
      assert.deepStrictEqual(yield* folderNames, ["Notes", "Recipes"])
      // Back at its place, it isn't missed.
      cpSync(copy, notes, { recursive: true, preserveTimestamps: true })
      assert.strictEqual((yield* post({ path: `${parent}/Letters` })).status, 200)
      // One that nobody watches any more isn't missed.
      yield* watches.stop(folderId)
      rmSync(notes, { recursive: true })
      assert.strictEqual((yield* post({ path: make(`${parent}/Plans`, 1) })).status, 200)
    }))

  withServer("isn't the same folder any more when that one came back before the answer, and is added only when a person says so", (parent, list) =>
    Effect.gen(function*() {
      const [notes, copy] = [`${parent}/Notes`, `${parent}/disk/Notes`]
      const { files, folderId } = yield* takenIn(notes, 5, copy)
      const { post, watches } = yield* started
      assert.strictEqual((yield* post({ path: copy })).status, 409)
      cpSync(copy, notes, { recursive: true, preserveTimestamps: true })
      const before = readFileSync(list, "utf8")
      const late = yield* post({ path: copy, sameAs: folderId })
      // No word sends the person to add the folder once more: that would record every file a second time.
      assert.deepStrictEqual(late, {
        status: 409,
        json: {
          code: "question_over",
          message: "“Notes” is at its place now, so nothing was changed. Added too, this folder becomes a folder of its own, with all its files."
        }
      })
      assert.deepStrictEqual(yield* post({ path: copy, sameAs: folderId }), late)
      assert.strictEqual(readFileSync(list, "utf8"), before)
      assert.deepStrictEqual(yield* folderNames, ["Notes"])
      yield* passed(watches, folderId, 5)
      assert.deepStrictEqual(yield* filesIn(folderId), files)
      // Nor does a request without an answer, from a window that was opened anew or whose path was typed again.
      assert.deepStrictEqual(yield* post({ path: copy }), late)
      assert.deepStrictEqual(yield* folderNames, ["Notes"])
      // What the window offers then (addFolder.tsx).
      const other = yield* post({ path: copy, sameAs: null })
      assert.strictEqual(other.status, 200)
      assert.notStrictEqual(other.json.folderId, folderId)
    }))

  withServer("is taken for the same folder by the next press when that one's disk didn't answer at the first", (parent, list) =>
    Effect.gen(function*() {
      const [notes, copy] = [`${parent}/Notes`, `${parent}/disk/Notes`]
      const { files, folderId } = yield* takenIn(notes, 5, copy)
      const { post, watches } = yield* started
      assert.strictEqual((yield* post({ path: copy })).status, 409)
      silent.add(notes)
      const before = readFileSync(list, "utf8")
      const late = yield* post({ path: copy, sameAs: folderId })
      assert.deepStrictEqual(late, {
        status: 400,
        json: {
          message: "The server can't see now whether “Notes” is at its place, so nothing was changed. If its disk doesn't answer, " +
            "connect it or take it out, then press Same folder again."
        }
      })
      assert.deepStrictEqual(yield* post({ path: copy, sameAs: folderId }), late)
      assert.strictEqual(readFileSync(list, "utf8"), before)
      assert.deepStrictEqual(yield* folderNames, ["Notes"])
      silent.clear()
      yield* eventually(Effect.map(post({ path: copy, sameAs: folderId }), ({ status }) => status === 200))
      yield* passed(watches, folderId, 5)
      assert.deepStrictEqual((yield* watches.list).map((each) => [each.folderId, each.path]), [[folderId, copy]])
      assert.deepStrictEqual(yield* filesIn(folderId), files)
      assert.deepStrictEqual(yield* folderNames, ["Notes"])
    }))

  withServer("is asked about again after a refused answer while that one's disk doesn't answer, and not taken for a new one", (parent, list) =>
    Effect.gen(function*() {
      const [notes, copy] = [`${parent}/Notes`, `${parent}/disk/Notes`]
      const { folderId } = yield* takenIn(notes, 5, copy)
      const { post } = yield* started
      const question = yield* post({ path: copy })
      assert.strictEqual(question.status, 409)
      silent.add(notes)
      assert.strictEqual((yield* post({ path: copy, sameAs: folderId })).status, 400)
      const before = readFileSync(list, "utf8")
      assert.deepStrictEqual(yield* post({ path: copy }), question)
      assert.strictEqual(readFileSync(list, "utf8"), before)
      assert.deepStrictEqual(yield* folderNames, ["Notes"])
      // A person who says that it is another one is believed, and the same request is one for that folder from then on.
      const other = yield* post({ path: copy, sameAs: null })
      assert.strictEqual(other.status, 200)
      assert.deepStrictEqual(yield* post({ path: copy }), other)
    }))

  // Two windows ask about one folder, and each gets another answer.
  withServer("isn't told to be the same folder once it was added as another", (parent) =>
    Effect.gen(function*() {
      const [notes, copy] = [`${parent}/Notes`, `${parent}/disk/Notes`]
      const { folderId } = yield* takenIn(notes, 5, copy)
      const { post, watches } = yield* started
      const other = yield* post({ path: copy, sameAs: null })
      assert.strictEqual(other.status, 200)
      const refused = {
        status: 409,
        json: { code: "question_over", message: "This folder was added meanwhile, but not as the one you chose. Nothing was changed." }
      }
      assert.deepStrictEqual(yield* post({ path: copy, sameAs: folderId }), refused)
      yield* watches.stop(other.json.folderId)
      assert.deepStrictEqual(yield* post({ path: copy, sameAs: folderId }), refused)
      assert.deepStrictEqual((yield* watches.list).map((each) => [each.folderId, each.watched]), [[folderId, true], [other.json.folderId, false]])
    }))

  withServer("is asked about when the list was written before it said which folders to watch", (parent, list) =>
    Effect.gen(function*() {
      const [notes, copy] = [`${parent}/Notes`, `${parent}/disk/Notes`]
      const { files, folderId } = yield* takenIn(notes, 5, copy)
      writeFileSync(list, readFileSync(list, "utf8").replace(/,\s*"asked": true/, ""))
      assert.notInclude(readFileSync(list, "utf8"), "asked")
      const { post, watches } = yield* started
      assert.deepStrictEqual((yield* post({ path: copy })).json.away, [{ folderId, path: notes, known: 5, found: 5 }])
      assert.strictEqual((yield* post({ path: copy, sameAs: folderId })).status, 200)
      yield* passed(watches, folderId, 5)
      assert.deepStrictEqual(yield* filesIn(folderId), files)
      assert.include(readFileSync(list, "utf8"), `"asked": true`)
    }))

  // A disk that is taken out can leave the folder behind that it was at.
  withServer("is asked about too when an empty folder was left at the other's place", (parent) =>
    Effect.gen(function*() {
      const [notes, copy] = [`${parent}/Notes`, `${parent}/disk/Notes`]
      const { files, folderId } = yield* takenIn(notes, 5, copy)
      mkdirSync(notes)
      const { post, watches } = yield* started
      yield* eventually(Effect.map(problemOf(watches, folderId), (problem) => problem === "An empty folder is at its place."))
      assert.deepStrictEqual((yield* post({ path: copy })).json.away, [{ folderId, path: notes, known: 5, found: 5 }])
      assert.strictEqual((yield* post({ path: copy, sameAs: folderId })).status, 200)
      yield* passed(watches, folderId, 5)
      assert.deepStrictEqual(yield* filesIn(folderId), files)
    }))

  withServer("leaves everything as it was when the list of folders can't be written", (parent, list) =>
    Effect.gen(function*() {
      const [notes, copy] = [`${parent}/Notes`, `${parent}/disk/Notes`]
      const { files, folderId } = yield* takenIn(notes, 5, copy)
      const { post, watches } = yield* started
      const data = list.slice(0, list.lastIndexOf("/"))
      chmodSync(data, 0o500)
      const failed = yield* post({ path: copy, sameAs: folderId }).pipe(Effect.ensuring(Effect.sync(() => chmodSync(data, 0o700))))
      assert.strictEqual(failed.status, 500)
      assert.include(failed.json.message, "can't be written")
      assert.isFalse(existsSync(notes))
      // The folder is waited for at its old place, as before.
      cpSync(copy, notes, { recursive: true, preserveTimestamps: true })
      yield* passed(watches, folderId, 5)
      assert.deepStrictEqual(yield* filesIn(folderId), files)
      assert.deepStrictEqual((yield* watches.list).map((each) => each.path), [notes])
    }))
})
