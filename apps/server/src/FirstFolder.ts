// What a new, empty library asks for before its first folder: its owner and its graph, so that every file is read with
// them from the start (docs/install.md, "First start"). The graph's own program sets both up, in a terminal
// (apps/graph, `kos_graph prepare`, `owner` and `lake mark-test`). The server only looks whether that was done.
//
// A library is new and empty while no folder is in its list and nothing is in its Lake but what is built in and the mark
// that the setup itself makes there, the trash included. One that holds anything takes its folders without a question, and
// so does one whose graph can't run here, or whose setup can't be told: the log says the last.
import { SystemTypeId } from "@knowledge-os/lake/SystemObjects"
import { LakeStore } from "@knowledge-os/lake/LakeStore"
import * as Queries from "@knowledge-os/lake/queries"
import { Context, Effect, Layer, Result } from "effect"
import { stat } from "node:fs/promises"
import { isAbsolute, join } from "node:path"
import { DatabaseSync } from "node:sqlite"
import { CantWatch } from "./FolderAdmission.ts"
import { defaultGraphLaunch, graphDirOf, settings } from "./GraphRun.ts"
import { pipelineTrace } from "./PipelineProcess.ts"
import { attempt } from "./Unreadable.ts"

// Fails when the setup has to come first. Asked while the list of folders is empty (FolderWatches.ts), with the ID of the
// request for the log.
export const FirstFolder = Context.Reference<(run: string) => Effect.Effect<void, CantWatch>>("knowledge-os/server/FirstFolder", {
  defaultValue: () => () => Effect.void
})

// The mark that the setup makes in a Lake: an object of one of these types, named after the mark in the graph's store
// (apps/graph/src/kos_graph/guard.py).
const markTypes: ReadonlyArray<string> = ["kos-graph test lake", "kos-graph separate test lake"]
const markPrefix = "test-lake:"

const isThere = (file: string) =>
  attempt(() => stat(file)).pipe(
    Effect.as(true),
    Effect.catch((error) => error.code === "ENOENT" || error.code === "ENOTDIR" ? Effect.succeed(false) : Effect.fail(error))
  )

// What the graph's store has, read only and without its lock: the graph's program may have it open, and write to it
// (GraphNotes.ts). A store that a cut-off `prepare` left without its tables has neither.
const readStore = (file: string): { readonly owner: boolean; readonly mark: string | undefined } => {
  const db = new DatabaseSync(file, { readOnly: true, timeout: 200 })
  try {
    const has = (table: string) => db.prepare("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?").get(table) !== undefined
    const mark = has("meta") ? db.prepare("SELECT value FROM meta WHERE key='test_lake_marker'").get()?.value : undefined
    return {
      owner: has("idx_objects") && db.prepare("SELECT 1 FROM idx_objects WHERE owner=1 LIMIT 1").get() !== undefined,
      mark: typeof mark === "string" ? mark : undefined
    }
  } finally {
    db.close()
  }
}

export const layer = Layer.effect(FirstFolder, Effect.gen(function*() {
  const { base, dataDir, graphDataDir, pipelineDisabled, port } = yield* settings
  const store = yield* LakeStore
  const graphFolder = graphDirOf(dataDir, graphDataDir)
  const file = join(graphFolder, "graph.sqlite")

  return Effect.fn("FirstFolder.check")(function*(run) {
    // As the button that runs the graph judges it (GraphRun.ts).
    if (pipelineDisabled || !isAbsolute(graphFolder) || !(yield* Effect.orElseSucceed(isThere(defaultGraphLaunch.mainPath), () => false))) return
    const own = store.run(Queries.firstOwnObjects)
    const types = new Set(own.filter((each) => each.typeIds.includes(SystemTypeId.type) && markTypes.includes(each.name)).map(({ id }) => id))
    if (!own.every((each) => types.has(each.id) || each.typeIds.some((type) => types.has(type)))) return

    const known = yield* isThere(file).pipe(
      Effect.andThen((there) => there ? attempt(async () => readStore(file)) : Effect.succeed({ owner: false, mark: undefined })),
      Effect.result
    )
    if (Result.isFailure(known)) {
      const reason = known.failure.code ?? "unknown"
      yield* Effect.logWarning(
        "Folder watch: the first folder of a new, empty library is taken in, though it isn't known whether the owner and the graph " +
          `are set up: the graph's store can't be read (${reason}).`
      )
      return pipelineTrace("FirstFolder", "FIRST_FOLDER_SETUP_UNKNOWN", { operation_id: run, reason })
    }
    const { mark, owner } = known.success
    const isMarked = mark !== undefined && own.some((each) => !each.trashed && each.name === markPrefix + mark)
    const missing = [...(owner ? [] : ["owner"]), ...(isMarked ? [] : ["graph"])]
    if (missing.length === 0) return
    return yield* new CantWatch({
      reason: "setup_first", step: "setup",
      message: "Set up the owner and the graph first. This library is new and empty. Set these up before the first folder, so that " +
        "every file is read with them from the start. It takes the four commands of the install guide, \"First start\", step 2. They " +
        `ask no model and cost nothing. Still missing: ${missing.map((each) => `the ${each}`).join(", ")}. Nothing was added.`,
      body: { code: "setup_first", missing, graphFolder, mcp: `http://127.0.0.1:${port}${base}/mcp` }
    })
  })
}))
