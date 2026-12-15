// The pipeline's offer of one watched folder's versions again (SPEC-100, amendment of 2026-12-15, point 4): which versions it
// offers, and the line it leaves when it fails. The pipeline here is the real layer with no worker (PIPELINE_DISABLED), so
// the queue's own RECONCILED line tells how many versions were offered.
import { NodeCrypto, NodeServices } from "@effect/platform-node"
import { assert, it } from "@effect/vitest"
import { LakeStore } from "@knowledge-os/lake/LakeStore"
import { inMemory, type Provided } from "@knowledge-os/lake/testing"
import { ConfigProvider, Context, type Crypto, Duration, Effect, FileSystem, Layer, type Path, type Scope } from "effect"
import { afterEach, beforeEach, vi } from "vitest"
import { BlobStore } from "./BlobStore.ts"
import * as FolderWatch from "./FolderWatch.ts"
import * as Pipeline from "./Pipeline.ts"
import { WatchedFiles } from "./WatchedFiles.ts"
import { WatchedFolders } from "./WatchedFolders.ts"

let lines: Array<string> = []
let spy: ReturnType<typeof vi.spyOn>
beforeEach(() => {
  lines = []
  spy = vi.spyOn(process.stderr, "write").mockImplementation((chunk: string | Uint8Array) => {
    for (const line of String(chunk).split("\n")) if (line.startsWith("{")) lines.push(line)
    return true
  })
})
afterEach(() => spy.mockRestore())
const blocks = (block: string) =>
  lines.filter((line) => line.includes(`"block":"${block}"`)).map((line) => JSON.parse(line) as Record<string, unknown>)

const services = Layer.mergeAll(NodeServices.layer, NodeCrypto.layer)

// `effect` with the store's reads failing while `fail.store` is set: the pipeline holds the store it was built with.
const faulty = <A, E, R>(effect: Effect.Effect<A, E, R>, fail: { store: boolean }) =>
  Effect.updateContext(effect, (context: Context.Context<R>) =>
    Context.makeUnsafe(new Map([...context.mapUnsafe].map(([key, service]) => [
      key,
      key === LakeStore.key
        ? {
          ...(service as LakeStore["Service"]),
          run: (...args: ReadonlyArray<unknown>) => {
            if (fail.store) throw { name: "Failed on /private/invented/path: secret message" }
            return (service as { run: (...a: ReadonlyArray<unknown>) => unknown }).run(...args)
          }
        }
        : service
    ]))) as Context.Context<R>)

// A test with the pipeline layer built beside the folder watch's own services, and its offer of a folder.
type Needs = Provided | BlobStore | WatchedFolders | WatchedFiles | Crypto.Crypto | FileSystem.FileSystem | Path.Path | Scope.Scope

const withPipeline = <E>(
  name: string,
  body: (offer: (folderId: string) => Effect.Effect<void>, fail: { store: boolean }) => Effect.Effect<void, E, Needs>
) =>
  it.live(name, () =>
    Effect.gen(function*() {
      const fs = yield* FileSystem.FileSystem
      const dir = yield* fs.makeTempDirectoryScoped()
      const config = ConfigProvider.layer(ConfigProvider.fromUnknown({ PIPELINE_DISABLED: "true", DATA_DIR: `${dir}/data` }))
      const server = Layer.mergeAll(
        BlobStore.layer(`${dir}/blobs`),
        WatchedFolders.layer(`${dir}/folders.json`),
        WatchedFiles.layer(`${dir}/files.sqlite`)
      ).pipe(Layer.provideMerge(Layer.mergeAll(services, config)))
      const fail = { store: false }
      yield* inMemory(Effect.gen(function*() {
        // The store reads fail while `fail.store` is set: the pipeline holds the store it was built with.
        const built = yield* faulty(Layer.build(Pipeline.layer), fail)
        yield* body(Context.get(built, FolderWatch.PipelineReoffer), fail)
      }).pipe(Effect.scoped, Effect.provide(server)))
    }).pipe(Effect.scoped, Effect.provide(services)), 60_000)

const watchedFolder = Effect.fnUntraced(function*(name: string, files: Record<string, string>) {
  const fs = yield* FileSystem.FileSystem
  const root = yield* fs.realPath(yield* fs.makeTempDirectoryScoped())
  for (const [file, text] of Object.entries(files)) yield* fs.writeFileString(`${root}/${file}`, text)
  yield* FolderWatch.pass(root, Duration.zero)
  const folders = yield* WatchedFolders
  const listed = yield* folders.list
  return { root, name, folderId: listed.find((folder) => folder.path === root)!.folderId }
})

withPipeline("offers only the folder's current versions: not a gone file, not another folder's", (offer) =>
  Effect.gen(function*() {
    const fs = yield* FileSystem.FileSystem
    const first = yield* watchedFolder("first", { "a.md": "one", "b.md": "two" })
    yield* watchedFolder("second", { "c.md": "three", "d.md": "four", "e.md": "five" })
    yield* fs.remove(`${first.root}/b.md`)
    yield* FolderWatch.pass(first.root, Duration.zero)
    lines.length = 0
    yield* offer(first.folderId)
    const [line, ...more] = blocks("RECONCILED")
    assert.lengthOf(more, 0)
    // The one current version of the first folder, looked up (and, with no worker, not found): no gone file, nothing of the second.
    assert.deepInclude(line, { versions: 1, skipped: 0, lookup_failed: 1, aborted: false })
  }))

withPipeline("leaves one line with the class and the folder, and no path, when the offer fails", (offer, fail) =>
  Effect.gen(function*() {
    const first = yield* watchedFolder("first", { "a.md": "one" })
    lines.length = 0
    fail.store = true
    yield* offer(first.folderId)
    fail.store = false
    const [line, ...more] = blocks("FOLDER_REOFFER_FAILED")
    assert.lengthOf(more, 0)
    assert.deepInclude(line, { function: "Pipeline", folder_id: first.folderId, error_class: "unknown", importance: 6 })
    assert.notInclude(lines.join("\n"), "secret message")
    assert.notInclude(lines.join("\n"), "/private/invented")
    assert.deepStrictEqual(blocks("RECONCILED"), [])
  }))
