import * as Queries from "@knowledge-os/lake/queries"
import { LakeStore } from "@knowledge-os/lake/LakeStore"
import { Config, Effect, FiberSet, Layer } from "effect"
import { randomUUID } from "node:crypto"
import { channel } from "node:diagnostics_channel"
import { BlobStore } from "./BlobStore.ts"
import * as DataDir from "./DataDir.ts"
import { mediaSuffix, PipelineHandoff } from "./FolderWatch.ts"
import { pipelineTrace, startPipelineProcess } from "./PipelineProcess.ts"
import { makePipelineQueue, type Registration } from "./PipelineQueue.ts"
import { WatchedFolders } from "./WatchedFolders.ts"

const driver = channel("knowledge-os.pipeline.driver")

export const layer = Layer.effect(PipelineHandoff, Effect.gen(function*() {
  const blobs = yield* BlobStore
  const dataDir = yield* DataDir.ensured
  const folders = yield* WatchedFolders
  const store = yield* LakeStore
  // Read the launch environment first. Python validates the pairs and refuses child startup if a requested role is invalid.
  const roleConfig = Config.all({
    pageModel: Config.String("MEMORY_OS_PAGE_MODEL").pipe(Config.withDefault("")),
    pageEndpoint: Config.String("MEMORY_OS_PAGE_ENDPOINT").pipe(Config.withDefault("")),
    textModel: Config.String("MEMORY_OS_TEXT_MODEL").pipe(Config.withDefault("")),
    textEndpoint: Config.String("MEMORY_OS_TEXT_ENDPOINT").pipe(Config.withDefault(""))
  })
  const {pageModel, pageEndpoint, textModel, textEndpoint} = yield* roleConfig

  // The reconciliation reads the server's copy of the Lake, which the layer captured. It runs as a fiber of
  // this set, so it ends with the layer's scope and is never a floating promise.
  const fibers = yield* FiberSet.make()
  const runFork = yield* FiberSet.runtime(fibers)<never>()

  // Every current version of every file in the folders the server watches now.
  const currentVersions = Effect.gen(function*() {
    const watched = (yield* folders.list).filter((folder) => folder.asked === true)
    const run = randomUUID()
    const found: Array<Registration> = []
    for (const folder of watched) {
      for (const file of store.run(Queries.filesIn, folder.folderId)) {
        if (file.gone || file.version === null || file.path === null) continue
        const path = file.path.toLowerCase()
        found.push({
          fileId: file.id, run, contentId: file.version.contentId,
          textCandidate: path.endsWith(".txt") || path.endsWith(".md"),
          mediaCandidate: mediaSuffix.test(path)
        })
      }
    }
    return found
  })

  const queue = makePipelineQueue(blobs.pathOf, Boolean(pageModel && pageEndpoint || textModel && textEndpoint), {
    reconcile: () => reconcileNow()
  })
  const reconcileEffect = currentVersions.pipe(
    Effect.flatMap((registrations) => Effect.promise((signal) => queue.reconcile(registrations, signal))),
    Effect.catch((error) => Effect.sync(() => pipelineTrace("Pipeline", "RECONCILE_FAILED", {
      reason: "watched_folders_unreadable", error_class: error._tag
    }, 10))),
    Effect.asVoid
  )
  const reconcileNow = () => { runFork(reconcileEffect) }

  const child = startPipelineProcess({
    dataDir,
    blobDir: blobs.directory,
    modelNames: new Set([pageModel, textModel]),
    ready: (ready) => {
      queue.ready(ready)
      // The private in-process acceptance harness subscribes before launching main.
      if (driver.hasSubscribers) driver.publish({ ...ready, again: queue.again, recover: queue.recover, recoverWatch: queue.recoverWatch })
      // Every worker start: what the Lake has as current is asked of the service, so nothing a restart dropped is lost.
      reconcileNow()
    },
    exited: queue.exited
  })

  const stop = () => {
    queue.close("host_shutdown")
    return child.close()
  }
  // Begin terminating the child on the signal itself, alongside the host's HTTP and Lake
  // finalizers. The scope also waits for termination and handles shutdown without a signal.
  const onSignal = () => { void stop() }
  process.once("SIGINT", onSignal)
  process.once("SIGTERM", onSignal)
  yield* Effect.addFinalizer(() => Effect.promise(() => {
    process.removeListener("SIGINT", onSignal)
    process.removeListener("SIGTERM", onSignal)
    return stop()
  }))

  // The hand-off the watch calls after each commit: in memory, at once, with no wait and no failure.
  return (registration: Registration) => Effect.sync(() => queue.enqueue(registration))
}))
