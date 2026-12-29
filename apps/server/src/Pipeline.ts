import * as Queries from "@knowledge-os/lake/queries"
import { LakeStore } from "@knowledge-os/lake/LakeStore"
import { Cause, Config, Context, Effect, FiberSet, Layer, Option, Result } from "effect"
import { randomUUID } from "node:crypto"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { channel } from "node:diagnostics_channel"
import { BlobStore } from "./BlobStore.ts"
import { makeNamesOf } from "./FileNames.ts"
import { holdersByContent } from "./FileTrash.ts"
import * as DataDir from "./DataDir.ts"
import { classOfCause, PassCounters, PipelineHandoff, PipelineReoffer, registrationFor, type PassCountersState } from "./FolderWatch.ts"
import { reader as uploadHistory } from "./UploadHistory.ts"
import { protectedUploadNames, makeUploadHandoff, makeUploadNames, fileName as uploadNamesFile, UploadedAs, UploadHandoff, uploadRegistrations } from "./UploadNames.ts"
import type { ConfigRefusal, ExtractGraphJob, ModelsCheck } from "./ModelConfigCheck.ts"
import { classOf, retrySettingsFrom } from "./FailureClasses.ts"
import { recordDiagnostic, releaseCommit } from "./OperationsDiagnostics.ts"
import { registerService } from "./ServiceControl.ts"
import { instanceDigest, sweepScratch } from "./ScratchSweep.ts"
import { disabledPipelineProcess, pipelineTrace, startPipelineProcess } from "./PipelineProcess.ts"
import { type AskWaitingKeys, keyNow, waitingKeysNow } from "./PipelineKeys.ts"
import { makePipelineQueue, type Registration } from "./PipelineQueue.ts"
import { PipelineView, type Availability, type ServiceRow } from "./PipelineView.ts"
import { makePipelineViewService } from "./PipelineViewLive.ts"
import { makeRenewal, Renewal, RenewalRefused } from "./Renewal.ts"
import { updatePaused } from "./UpdatePause.ts"
import { WatchedFolders } from "./WatchedFolders.ts"
import { CurrentWorkspace } from "./Workspace.ts"

const driver = channel("knowledge-os.pipeline.driver")
// Published once when the layer is built, before any worker is ready: a live check that runs without a worker
// (`uv` missing from its PATH) reads the view from it.
const earlyDriver = channel("knowledge-os.pipeline.driver.early")

/**
 * The `extract_graph` row of the pipeline's latest models check, and the model names that check listed (SPEC-069 amendment
 * 32): what the graph button's availability rests on. `row` is undefined until a check has run, or when it had no such row.
 * The server never parses the models file; the check is the pipeline's own answer.
 */
export class GraphJobCheck extends Context.Service<GraphJobCheck, {
  readonly latest: Effect.Effect<{ readonly row: ExtractGraphJob | undefined; readonly models: ReadonlySet<string> }>
}>()("knowledge-os/server/GraphJobCheck") {}

/**
 * The pipeline's latest models check as the Models page reads it (SPEC-092): the whole check decoded and when it was read, or
 * why there is none. It is the pipeline's own answer at its last start; the server never parses the models file.
 */
export type ModelsPageState =
  | { readonly kind: "not_checked" }
  | { readonly kind: "disabled" }
  | { readonly kind: "check_failed"; readonly reason: "invalid_model_config" | "model_config_check_failed"; readonly at: Date; readonly refusals?: ReadonlyArray<ConfigRefusal> }
  | { readonly kind: "read"; readonly check: ModelsCheck; readonly at: Date; readonly generation?: number; readonly labels?: ReadonlySet<string> }

export class ModelsPageCheck extends Context.Service<ModelsPageCheck, {
  readonly latest: Effect.Effect<ModelsPageState>
  readonly hostError?: ReturnType<typeof makePipelineQueue>["hostError"]
  readonly hostHealth?: ReturnType<typeof makePipelineQueue>["hostHealth"]
  readonly workerHealth?: ReturnType<typeof makePipelineQueue>["workerHealth"]
  readonly waitingKeys?: AskWaitingKeys
}>()("knowledge-os/server/ModelsPageCheck") {}

const serverStart = randomUUID()

/**
 * After a time in which the store's disk was away, full or closed to the app (StorageWatch.ts), `since` milliseconds since 1970: what the
 * queue let go of is offered again, and what ended for good in that time is started once more. False when the service could not be asked:
 * the caller asks again.
 */
export class AfterOutage extends Context.Service<AfterOutage, (since: number) => Effect.Effect<boolean>>()("knowledge-os/server/AfterOutage") {}

// What a worker says of an original that leaves before it is opened or while it is read. An original never changes: it is stored by its content.
const originalLeft: ReadonlySet<string> = new Set(["source_missing", "source_unreadable", "source_changed"])
const endedMeanwhile = (stage: { readonly state: string; readonly at?: string | undefined }, since: number) =>
  stage.state === "failed" && stage.at !== undefined && Date.parse(stage.at) >= since
/** Which step of a version to start again. A conversion reads the original, so whatever ended it in that time gets another start. A
 * description is a model's work: only one that ended for the original's sake, or for a cause that passes. */
export const stepAfterOutage = (row: Pick<ServiceRow, "convert" | "describe">, since: number): "full" | "describe" | undefined =>
  endedMeanwhile(row.convert, since) ? "full"
    : endedMeanwhile(row.describe, since) && (originalLeft.has(row.describe.reason ?? "") ||
      classOf(row.describe.reason ?? "") === "reversible") ? "describe"
    : undefined

// One construction gives both services, so they share one queue and one supervisor (SPEC-030).
export const layer = Layer.effectContext(Effect.gen(function*() {
  const blobs = yield* BlobStore
  const dataDir = yield* DataDir.ensured
  const folders = yield* WatchedFolders
  const store = yield* LakeStore
  // `PIPELINE_DISABLED=true` starts no pipeline: no child, no environment sync, no restart loop (docs/development.md).
  const disabled = yield* Config.Boolean("PIPELINE_DISABLED").pipe(Config.withDefault(false))
  // SPEC-324, B4: the marked scratch directories of earlier starts of this instance go; nothing unmarked does.
  const scratchRoot = yield* Config.String("TMPDIR").pipe(Config.withDefault(tmpdir()))
  yield* Effect.sync(() => sweepScratch([scratchRoot], instanceDigest(dataDir), serverStart, randomUUID()))
  // The workspace this pipeline serves (SPEC-102): its child is built from the workspace's environment, and the queue, the
  // record of upload names, the view and the supervisor name it on every line they write outside a fiber, and on every
  // message of the diagnostics channels.
  const { env, id: workspace, checkInput, storeId } = yield* CurrentWorkspace

  let modelsPage: ModelsPageState = disabled ? { kind: "disabled" } : { kind: "not_checked" }
  let graphCheck: { readonly row: ExtractGraphJob | undefined; readonly models: ReadonlySet<string> } = { row: undefined, models: new Set() }

  // The reconciliation reads the server's copy of the Lake, which the layer captured. It runs as a fiber of
  // this set, so it ends with the layer's scope and is never a floating promise.
  const fibers = yield* FiberSet.make()
  const runFork = yield* FiberSet.runtime(fibers)<never>()
  // The same set runs the view's own effects too, so nothing here runs on the default runtime.
  const runPromise = yield* FiberSet.runtimePromise(fibers)<never>()

  // Every current version of every file in the folders the server watches now.
  const currentVersions = Effect.gen(function*() {
    const watched = (yield* folders.list).filter((folder) => folder.asked === true)
    const run = randomUUID()
    const found: Array<Registration> = []
    for (const folder of watched) {
      for (const file of store.run(Queries.filesIn, folder.folderId)) {
        if (file.gone || file.version === null || file.path === null) continue
        found.push(registrationFor(file.id, run, file.version.contentId, file.path))
      }
    }
    return found
  })

  // What the host keeps of the uploaded files' names (UploadNames.ts). The first read of its file happens here, so the
  // hand-off, reconciliation and the view all use the one record.
  const cache = makeUploadNames(join(dataDir, uploadNamesFile), {
    currentName: (fileId) => store.run(Queries.object, fileId)?.name,
    workspace
  })
  yield* Effect.addFinalizer(() => Effect.sync(cache.close))
  const origins = checkInput ? protectedUploadNames(cache) : undefined
  const names = origins?.names ?? cache
  const history = yield* uploadHistory(storeId, store)

  // Resolve both name and current content ID from one confirmed history
  // before starting the worker. A worker restart in the same server must
  // also see a version whose commit outlived its upload response.
  const confirmedUploads = Effect.fnUntraced(function*() {
    if (!origins) return
    const snapshot = yield* history()
    if (!snapshot) {
      pipelineTrace("Pipeline", "UPLOAD_ORIGINS_UNCONFIRMED", {
        operation_id: randomUUID(), workspace, reason: "history_unconfirmed"
      }, 10)
      return
    }
    const counts = origins.load(snapshot.files)
    pipelineTrace("Pipeline", "UPLOAD_ORIGINS_VERIFIED", {
      operation_id: randomUUID(), workspace, head: snapshot.head, ...counts
    }, 8)
    return snapshot.current
  })
  if (origins && !(yield* confirmedUploads())) return yield* Effect.die(new Error("Cannot confirm upload history."))

  // The view forgets what it kept for a digest the moment the queue admits it.
  const forgetting = { forget: (_digest: string) => {} }
  const queue = makePipelineQueue(blobs.pathOf, false, {
    holdMedia: !!checkInput?.worker,
    reconcile: () => reconcileNow(),
    admitted: (digest) => forgetting.forget(digest),
    workspace,
    namesOf: makeNamesOf(store, names.nameFor)
  })
  // The watched folders' versions first, then every upload's. The walk of uploads waits for the first read of the
  // record of their names, and the watched folders' does not: while it waits, the first call says it is not complete.
  const reconcileEffect = Effect.gen(function*() {
    const watched = yield* currentVersions
    if (origins) {
      let current = yield* confirmedUploads()
      while (!current) {
        // Never complete a pass using an unconfirmed name or version.
        yield* Effect.sleep("1 second")
        current = yield* confirmedUploads()
      }
      const run = randomUUID()
      const uploads = [...current.values()].map(({ id, contentId }) =>
        registrationFor(id, run, contentId, names.nameFor(id)))
      yield* Effect.promise((signal) => queue.reconcile([...watched, ...uploads], signal, {
        uploads: uploads.length, byCurrentName: 0
      }))
      return
    }
    const uploads = () => uploadRegistrations({ names, files: () => store.run(Queries.allFiles) })
    if (names.read()) {
      const found = uploads()
      yield* Effect.promise((signal) => queue.reconcile([...watched, ...found.registrations], signal, {
        uploads: found.uploads, byCurrentName: found.byCurrentName
      }))
      return
    }
    yield* Effect.promise((signal) => queue.reconcile(watched, signal, { complete: false }))
    yield* Effect.promise(() => names.whenRead)
    const found = uploads()
    yield* Effect.promise((signal) => queue.reconcile(found.registrations, signal, { uploads: found.uploads, byCurrentName: found.byCurrentName }))
  }).pipe(
    Effect.catch((error) => Effect.sync(() => pipelineTrace("Pipeline", "RECONCILE_FAILED", {
      reason: "watched_folders_unreadable", error_class: error._tag, workspace
    }, 10))),
    Effect.asVoid
  )
  const reconcileNow = () => { runFork(reconcileEffect) }

  // For the live check only: the service as promise-returning functions, which `runPromise` runs on the layer's own fibers.
  const driverView = () => ({
    availability: () => runPromise(view.service.availability),
    states: (versions: ReadonlyArray<{ readonly fileId: string; readonly contentId: string }>) => runPromise(view.service.states(versions)),
    note: (contentId: string) => runPromise(view.service.note(contentId)),
    health: () => runPromise(view.service.health),
    items: (page: { readonly after?: number; readonly limit?: number }) => runPromise(view.service.items(page)),
    queue: (limit?: number) => runPromise(view.service.queue(limit)),
    log: (contentId: string, page?: { readonly after?: number; readonly limit?: number }) => runPromise(view.service.log(contentId, page)),
    changes: (after: number, limit?: number) => runPromise(view.service.changes(after, limit)),
    reprocess: (contentId: string, step: "full" | "describe") => runPromise(view.service.reprocess(contentId, step)),
    recover: (fileId: string) => runPromise(view.service.recover(fileId))
  })

  // A disabled pipeline never reaches `ready`, so the queue holds what the watch gives it and sends nothing: the
  // view then answers `held` for it, which is true, as it does while the pipeline is down.
  const child = disabled ? disabledPipelineProcess(workspace, { dataDir, env }) : startPipelineProcess({
    dataDir,
    blobDir: blobs.directory,
    conversion: checkInput?.worker,
    env,
    workspace,
    // The models file is read by the pipeline, not here: its check tells the queue whether a model job is configured.
    configured: (modelsConfigured, graph) => {
      queue.setModelsConfigured(modelsConfigured)
      if (graph !== undefined) {
        graphCheck = { row: graph.row, models: graph.models }
        modelsPage = { kind: "read", check: graph.page, at: graph.at, generation: child.health().starts, labels: graph.models }
        // SPEC-114, S3: the agents' "Enrich again" setting of this check, told once per check read. EnrichAgain.ts reads it
        // from `ModelsPageCheck`, so the latest check is its only source.
        pipelineTrace("EnrichAgain", "ENRICH_AGAIN_MCP_SETTING", {
          enabled: graph.page.mcpEnrichAgain.enabled, limit_usd: graph.page.mcpEnrichAgain.limitUsd ?? "-"
        }, 9)
      }
    },
    stopBound: { failedStarts: retrySettingsFrom(env ?? process.env).supervisorFailedStarts, windowMs: retrySettingsFrom(env ?? process.env).supervisorWindowMs },
    stoppedRepeating: (stopped) => {
      const settings = retrySettingsFrom(env ?? process.env)
      try {
        recordDiagnostic(dataDir, { stage: "pipeline", code: stopped.code, counts: { failed_starts: stopped.failedStarts }, release: releaseCommit() },
          { maxRecords: settings.diagnosticsMaxRecords, maxBytes: settings.diagnosticsMaxBytes })
      } catch {
        pipelineTrace("Pipeline", "DIAGNOSTIC_FAILED", { reason: "unwritable" }, 10)   // the supervisor goes on
      }
    },
    checkFailed: (reason, at, refusals) => { modelsPage = { kind: "check_failed", reason, at, ...(refusals === undefined ? {} : { refusals }) } },
    ready: (ready) => {
      queue.ready(ready)
      // The private in-process acceptance harness subscribes before launching main.
      if (driver.hasSubscribers) {
        driver.publish({
          ...ready, workspace, again: queue.again, recover: queue.recover, recoverWatch: queue.recoverWatch,
          // For the live check only: the same service, as promise-returning functions.
          view: driverView()
        })
      }
      // Every worker start: what the Lake has as current is asked of the service, so nothing a restart dropped is lost.
      reconcileNow()
    },
    exited: queue.exited
  })

  const availability = (): Availability => child.phase()
  // The operations tools (SPEC-324) find the supervisor here to see that it stopped and to resume it.
  const unregisterControl = registerService(workspace ?? "-", "pipeline", {
    stopped: () => {
      const stopped = child.stopped?.()
      return stopped ? { code: stopped.code, at: stopped.at, count: stopped.failedStarts } : null
    },
    resume: () => child.resume?.() ?? false
  })

  // The folder watch writes these and the view reads them: one instance, provided in the context this layer returns.
  const counters: PassCountersState = { passesStarted: 0, passesHandedOff: 0 }
  const view = makePipelineViewService({
    workspace,
    availability,
    passes: () => ({ started: counters.passesStarted, handedOff: counters.passesHandedOff }),
    health: () => child.health(),
    holdings: () => queue.holdings(),
    drops: () => queue.drops(),
    reprocess: (contentId, step, renewal) => queue.reprocess(contentId, step, renewal),
    // Not a full reconciliation: it must not say that every candidate has been passed by.
    reoffer: (registration) => queue.reconcile([registration], new AbortController().signal, { complete: false }),
    queue,
    uploads: { nameFor: names.nameFor, hasRow: names.hasRow, read: names.read },
    fileOf: (fileId) => store.run(Queries.file, fileId),
    watchedFolders: () => runPromise(folders.list.pipe(
      Effect.map((list) => list.filter((folder) => folder.asked === true).map((folder) => folder.folderId))
    )),
    hasBlob: (contentId) => runPromise(blobs.has(contentId))
  })
  forgetting.forget = view.forget

  if (earlyDriver.hasSubscribers) earlyDriver.publish({ workspace, view: driverView() })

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
    unregisterControl()
    process.removeListener("SIGINT", onSignal)
    process.removeListener("SIGTERM", onSignal)
    return stop()
  }))

  // The hand-off the watch calls after each commit: in memory, at once, with no wait and no failure.
  const handoff = (registration: Registration) => Effect.sync(() => queue.enqueue(registration))
  const uploadHandoff = makeUploadHandoff({ names, enqueue: (registration, origin) => queue.enqueue(registration, origin) })
  // The watch's offer of one folder's current versions again after a pass that died: a partial reconciliation, as `reoffer` makes.
  const reofferFolder = (folderId: string) =>
    Effect.gen(function*() {
      const run = randomUUID()
      const found: Array<Registration> = []
      for (const file of store.run(Queries.filesIn, folderId)) {
        if (file.gone || file.version === null || file.path === null) continue
        found.push(registrationFor(file.id, run, file.version.contentId, file.path))
      }
      yield* Effect.promise((signal) => queue.reconcile(found, signal, { complete: false }))
    }).pipe(Effect.catchCauseIf(
      // A stop of the watch interrupts the offer: that is no failure. Any other end leaves one line, with the class only.
      (cause) => !Cause.hasInterruptsOnly(cause),
      (cause) => Effect.sync(() => pipelineTrace("Pipeline", "FOLDER_REOFFER_FAILED", {
        folder_id: folderId, error_class: classOfCause(cause), workspace
      }, 6))
    ))
  const afterOutage = Effect.fnUntraced(function*(since: number) {
    if (availability().state !== "ready") return false
    yield* reconcileEffect
    const again: Array<readonly [string, "full" | "describe"]> = []
    for (let after = 0, more = true; more;) {
      const page = yield* view.service.items({ after, limit: 100 }).pipe(Effect.option)
      if (Option.isNone(page)) return false
      for (const row of page.value.rows) {
        const step = stepAfterOutage(row, since)
        if (step !== undefined) again.push([row.contentId, step])
      }
      after = page.value.next
      more = page.value.more
    }
    let started = 0
    let whole = true
    for (const [contentId, step] of again) {
      const answer = yield* Effect.result(view.service.reprocess(contentId, step))
      if (Result.isSuccess(answer)) started += 1
      else if (answer.failure._tag === "PipelineView/ReprocessRefused" && answer.failure.retryable) whole = false
    }
    pipelineTrace("Pipeline", "WORK_RESUMED", { workspace, reason: "storage_returned", units: started, refused: again.length - started }, 9)
    return whole
  })
  // A key that was not there at the pipeline's start may have come since: then the worker is asked, so that the button is offered
  // again without a restart. Nothing is asked while every key was found.
  const graphCheckNow = Effect.gen(function*() {
    const { row, models } = graphCheck
    const unfound = (state: string | undefined) => state === "missing" || state === "unsafe"
    if (row === undefined || !unfound(row.key) && !unfound(row.harness?.key)) return graphCheck
    const waiting = yield* waitingKeysNow(queue.waitingKeys, randomUUID())
    return { models, row: {
      ...row, key: keyNow("extract_graph", row.key, waiting),
      harness: row.harness && { ...row.harness, key: keyNow("extract_graph_harness", row.harness.key, waiting) }
    } }
  })
  const renewal = yield* makeRenewal({
    older: (whenIdle) => Effect.tryPromise({
      try: async (signal) => await queue.olderFiles(randomUUID(), signal, whenIdle),
      catch: () => new RenewalRefused({ reason: "not_available" })
    }).pipe(Effect.flatMap((reply) => reply === undefined ? Effect.fail(new RenewalRefused({ reason: "not_available" })) : Effect.succeed(reply))),
    here: (contentId) => holdersByContent(store).get(contentId)?.open.some((file) => !file.gone) ?? false,
    ready: () => availability().state === "ready",
    held: () => queue.holdings().length > 0,
    paused: updatePaused,
    reprocess: (contentId, step) => view.service.reprocess(contentId, step, true),
    notDescribed: (contentId) => view.service.note(contentId).pipe(
      Effect.map((note) => note.found && note.describe.state === "failed" ? note.describe.reason ?? "unexpected" : undefined),
      Effect.catch(() => Effect.succeed(undefined))
    ),
    // Beside the worker's own small files, where a protected workspace may hold it. The worker makes the folder before it is ready.
    marker: join(dataDir, "mdfy-pipeline", "renewal.json"),
    trace: (block, facts, importance = 9) => pipelineTrace("Renewal", block, { workspace, ...facts }, importance)
  })
  return Context.make(PipelineHandoff, handoff).pipe(
    Context.add(Renewal, Renewal.of(renewal)),
    Context.add(PipelineReoffer, reofferFolder), Context.add(AfterOutage, afterOutage),
    Context.add(UploadHandoff, uploadHandoff), Context.add(UploadedAs, names.nameFor), Context.add(PassCounters, counters), Context.add(PipelineView, PipelineView.of(view.service)),
    Context.add(GraphJobCheck, GraphJobCheck.of({ latest: graphCheckNow })),
    Context.add(ModelsPageCheck, ModelsPageCheck.of({ latest: Effect.sync(() => modelsPage), hostHealth: queue.hostHealth, hostError: queue.hostError, workerHealth: queue.workerHealth, waitingKeys: queue.waitingKeys }))
  )
}))
