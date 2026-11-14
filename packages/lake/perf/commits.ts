// Measures whether a change to the Lake takes longer once the Lake holds many files (MAR-177):
// 50 renames of one object in an empty Lake, then the recording of the files, then the same 50
// renames again. `pnpm -F @knowledge-os/lake perf` runs it, with 10,000 files unless FILES names
// another number. It isn't part of `pnpm test`: timings on a busy machine say little. The
// results so far are in docs/architecture.md, "The speed of a change".
//
// The Lake is in memory, and an operation returns once the leader has its events, as on the
// server. It syncs with LiveStore's mock backend, in this process, as every real device syncs
// with the server. Without a backend LiveStore 0.5 keeps every event as not yet sent and goes
// through them all at each commit, so a commit would take longer with every event in the
// history, for a reason no real device has. The Lakes of the tests (src/testing.ts, `inMemory`)
// have none, which is fine for the few events a test commits.
import { NodeRuntime } from "@effect/platform-node"
import { makeAdapter } from "@livestore/adapter-node"
import { makeMockSyncBackend } from "@livestore/common/sync"
import { Config, Console, Effect, Schema } from "effect"
import { contentId } from "../src/File.ts"
import { Files, Folders, Objects } from "../src/operations/index.ts"
import { lakeOn } from "../src/testing.ts"

// How many times longer a rename may take with the files than without before the check fails.
const allowed = 2

class SlowerWithFiles extends Schema.TaggedError<SlowerWithFiles>()("SlowerWithFiles", {
  message: Schema.String
}) {}

const now = Effect.sync(() => performance.now())

// The median time of 50 renames of the object, in milliseconds.
const renames = Effect.fnUntraced(function*(id: string, label: string) {
  const times: Array<number> = []
  for (let i = 0; i < 50; i++) {
    const start = yield* now
    yield* Objects.rename({ id, name: `${label} ${i}` })
    times.push((yield* now) - start)
  }
  return times.sort((a, b) => a - b)[25]!
})

const measured = Effect.gen(function*() {
  const fileCount = yield* Config.Int("FILES").pipe(Config.withDefault(10_000))
  const dune = yield* Objects.create({ name: "Dune" })
  // The first commits of a process are slower, whatever the Lake holds.
  yield* renames(dune.id, "Warm-up")
  const empty = yield* renames(dune.id, "Empty")
  yield* Console.log(`A rename in an empty Lake: ${empty.toFixed(2)} ms`)

  const folder = yield* Folders.record({ name: "Books" })
  const started = yield* now
  let lap = started
  for (let i = 1; i <= fileCount; i++) {
    yield* Files.record({
      placement: { folderId: folder.id, path: `shelf ${i % 100}/book ${i}.epub` },
      version: { contentId: contentId(i.toString(16).padStart(64, "0")), size: i, modifiedAt: "2026-11-08T14:03:12Z" }
    })
    if (i % 1000 === 0) {
      const at = yield* now
      yield* Console.log(`  files ${i - 999} to ${i}: ${((at - lap) / 1000).toFixed(2)} ms each`)
      lap = at
    }
  }
  yield* Console.log(`Recording ${fileCount} files: ${(((yield* now) - started) / 1000).toFixed(1)} s`)

  const full = yield* renames(dune.id, "Full")
  yield* Console.log(`A rename with ${fileCount} files: ${full.toFixed(2)} ms`)
  if (full > empty * allowed) {
    return yield* new SlowerWithFiles({
      message: `A rename takes more than ${allowed} times as long with the files as without.`
    })
  }
})

Effect.gen(function*() {
  const backend = yield* makeMockSyncBackend({ startConnected: true })
  const adapter = makeAdapter({
    storage: { type: "in-memory" },
    sync: { backend: () => backend.makeSyncBackend, onSyncError: "shutdown" }
  })
  yield* measured.pipe(Effect.provide(lakeOn(adapter)))
}).pipe(Effect.scoped, NodeRuntime.runMain)
