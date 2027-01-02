// The workspaces of one server (SPEC-102, DEC-087, DEC-088): the registry, the construction of each workspace's stack and
// the dispatcher that sends each request to the workspace its address names.
//
// - The root data directory is DATA_DIR, as before workspaces. It is the data directory of the default workspace, served at
//   the unprefixed addresses; nothing of an existing install moves. Every other workspace lives in `<root>/workspaces/<id>/`,
//   is listed in `<root>/workspaces.json` and is served under `/w/<id>/`, with the same paths after the prefix.
// - Each workspace is today's whole stack (`app`: the Lake, its sync history, the blob store, the folder watch, the pipeline
//   and search children, the graph run and inbox, and the routes), built in a memo map of its own, so no two workspaces
//   share a service. A forked memo map would hand a second workspace whatever the first one built (Effect's
//   `Layer.CurrentMemoMap.forkOrCreate`), which is why `HttpRouter.serve`, `toHttpEffect` and `LayerMap` are not used here.
// - A workspace's stack is built with `CurrentWorkspace` provided (Workspace.ts) and, for one other than the default, its
//   data directories put before the server's own configuration, so every module reads its own DATA_DIR, BLOB_DIR and
//   GRAPH_DATA_DIR with no change of its own; its requests run in the context its stack was built with.
//
// The wall protects against an accident: no route, tool, page or child of one workspace reads another's stores. It is not a
// wall against the server's own user, who owns every workspace. Once access keys are on (Access.ts), the dispatcher asks each
// request for one before it looks anything up, so an agent's key opens its own workspace alone.
//
// A workspace's handler is its router's (`asHttpEffect`): it fails with whatever its routes fail with, a route not found
// included, and the HTTP server turns that into the answer, as under `HttpRouter.serve`. So its error channel is `unknown`.
// @effect-diagnostics anyUnknownInErrorContext:off
import { NodeCrypto, NodeHttpServer, NodeServices } from "@effect/platform-node"
import { firstSpaceId, workspaceStoreId } from "@knowledge-os/lake/LakeStore"
import { Cause, Clock, Config, ConfigProvider, Context, DateTime, Effect, Exit, Layer, Option, Path, Schema, Scope, Semaphore } from "effect"
import { HttpRouter, HttpServer, HttpServerRequest, HttpServerResponse } from "effect/http"
import { randomInt, randomUUID } from "node:crypto"
import * as fs from "node:fs/promises"
import * as Access from "./Access.ts"
import { AppUpdateRoutes } from "./AppUpdate.ts"
import { BlobStore, blobDir } from "./BlobStore.ts"
import { acceptsBrowserWrite, browserReplica, fromBrowser, protectedReplica } from "./BrowserReplica.ts"
import { ContentRoutes } from "./Content.ts"
import * as DataDir from "./DataDir.ts"
import { EnrichAgain } from "./EnrichAgain.ts"
import { EnrichAgainRoutes } from "./EnrichAgainRoutes.ts"
import * as FirstFolder from "./FirstFolder.ts"
import { FolderRoutes } from "./FolderRoutes.ts"
import { FolderWatches } from "./FolderWatches.ts"
import { GraphInbox } from "./GraphInbox.ts"
import { GraphInboxRoutes } from "./GraphInboxRoutes.ts"
import { GraphRun } from "./GraphRun.ts"
import { GraphRunRoutes } from "./GraphRunRoutes.ts"
import { isInside, isInsideAsWritten } from "./Inside.ts"
import * as LocalOnly from "./LocalOnly.ts"
import { McpRoutes } from "./Mcp.ts"
import { ModelsRoutes } from "./ModelsRoutes.ts"
import { OperationsRoutes } from "./OperationsRoutes.ts"
import { CopyDiskRoutes } from "./CopyDisk.ts"
import { RestoreCopyRoutes } from "./RestoreCopy.ts"
import * as Pipeline from "./Pipeline.ts"
import { pipelineTrace } from "./PipelineProcess.ts"
import { ProcessingRoutes } from "./ProcessingRoutes.ts"
import { ReadbackLive } from "./KwizReadback.ts"
import { requestLog } from "./RequestLog.ts"
import { SearchRoutes } from "./SearchRoutes.ts"
import * as Search from "./Search.ts"
import * as ServerLake from "./ServerLake.ts"
import { StorageRoutes, StorageWatch } from "./StorageWatch.ts"
import { SyncHistory } from "./SyncHistory.ts"
import { SyncRoutes } from "./SyncServer.ts"
import { attempt } from "./Unreadable.ts"
import { updatePaused, updatingMessage } from "./UpdatePause.ts"
import { UploadRoutes, Uploads } from "./Upload.ts"
import { WatchedFiles } from "./WatchedFiles.ts"
import { WatchedFolders } from "./WatchedFolders.ts"
import * as WebApp from "./WebApp.ts"
import { unmarked, type WatchPolicy } from "./KwizProfile.ts"
import { CurrentWorkspace, defaultWorkspaceId, defaultWorkspaceName, type Workspace } from "./Workspace.ts"
import { settingNames, workspaceEnvironment } from "./WorkspaceEnvironment.ts"

// ---- One workspace's stack ----------------------------------------------------------------------------------------------

// The sync history, and the server's copy of the Lake that syncs through it.
// The copy has caught up with the history before the workspace takes requests.
const LakeLive = ServerLake.layerConfig.pipe(
  Layer.provideMerge(SyncHistory.layerConfig),
  Layer.provide(NodeServices.layer)
)

// The watches on the folders added in the web app (FolderWatches.ts), with the server's list of
// the folders it has watched, what it remembers of their files (WatchedFiles.ts), and what a new
// library asks for before its first folder (FirstFolder.ts). They work in the background: the
// server takes requests while the first passes run.
const WatchLive = FolderWatches.layer().pipe(
  Layer.provide(WatchedFolders.layerConfig),
  Layer.provide(WatchedFiles.layerConfig),
  Layer.provide(FirstFolder.layer),
  Layer.provide([NodeServices.layer, NodeCrypto.layer])
)

// One blob store for the workspace: the folder watch and an upload put the bytes of files in, and a file's
// page reads them.
const BlobsLive = BlobStore.layerConfig.pipe(Layer.provide(NodeServices.layer))

// Where an upload's bytes are written as they arrive, ready before the server listens.
const UploadsLive = Uploads.layerConfig.pipe(Layer.provide(NodeServices.layer))

// The pipeline reads the list of the watched folders for its reconciliation (Pipeline.ts).
const PipelineLive = Pipeline.layer.pipe(Layer.provide(WatchedFolders.layerConfig), Layer.provide(NodeServices.layer))

// The search module, a second child beside the pipeline's, fed from the pipeline's view and the Lake (Search.ts).
// It is built on the same pipeline layer, so the two share one queue and one supervisor of the worker.
const SearchLive = Search.layer.pipe(Layer.provideMerge(PipelineLive), Layer.provide(NodeServices.layer))

// The graph module's `process` command, run once for this instance by the Library's button (GraphRun.ts). It needs the
// pipeline's availability and its models check, which the same pipeline layer gives.
const GraphLive = GraphRun.layer.pipe(Layer.provide(PipelineLive), Layer.provide(NodeServices.layer))

// "Enrich again" (SPEC-114): the one request behind the Note panel's button and the MCP tool `enrich_again`, with the ledger of the agents'
// daily limit in this workspace's data directory. It reads the pipeline's view and its latest models check.
const EnrichAgainLive = EnrichAgain.layer.pipe(Layer.provide(PipelineLive), Layer.provide(NodeServices.layer))

// The graph module's inbox of proposed types, asked through its own MCP server for one session at a time (GraphInbox.ts). It reads the run's status and starts the apply through the same `GraphLive`.
const GraphInboxLive = GraphInbox.layer.pipe(Layer.provide(GraphLive), Layer.provide(NodeServices.layer))

// What keeps this workspace's stores from being written, and the way on after it (StorageWatch.ts). It asks the same pipeline to go on.
const StorageLive = StorageWatch.layer().pipe(Layer.provide(PipelineLive), Layer.provide(NodeServices.layer))

// One workspace's app: MCP, sync, the bytes of files for download (Content.ts), the server's folders for the web app
// (FolderRoutes.ts), a file uploaded there (Upload.ts), where the pipeline stands with a file and the note it made
// (ProcessingRoutes.ts), the read-only Models page's answer (ModelsRoutes.ts), the button that runs the graph
// (GraphRunRoutes.ts), the request to enrich a version again (EnrichAgainRoutes.ts, and the MCP tool of McpEnrichAgain.ts), the owner's inbox of proposed types and its apply (GraphInboxRoutes.ts, and the MCP tools of
// McpInbox.ts), and the built web app when WEB_DIR names one (WebApp.ts), on the workspace's own services. The routes
// register on the `HttpRouter` the construction gives each workspace. `HttpPlatform` and `Etag` come from
// `layerHttpServices`, never from a layer that would listen again. The services stay in what the stack gives, so a
// request of the workspace runs with them.
export const app = Layer.mergeAll(
  McpRoutes, SyncRoutes, ContentRoutes, FolderRoutes, UploadRoutes, ProcessingRoutes, EnrichAgainRoutes, ModelsRoutes, OperationsRoutes, CopyDiskRoutes, RestoreCopyRoutes, AppUpdateRoutes, StorageRoutes, SearchRoutes, GraphRunRoutes,
  GraphInboxRoutes, WebApp.layerConfig
).pipe(
  Layer.provideMerge(NodeHttpServer.layerHttpServices),
  Layer.provideMerge(EnrichAgainLive),
  Layer.provideMerge(GraphInboxLive),
  Layer.provideMerge(WatchLive),
  Layer.provideMerge(ReadbackLive),
  Layer.provideMerge(SearchLive),
  Layer.provideMerge(GraphLive),
  Layer.provideMerge(StorageLive),
  Layer.provideMerge(Layer.mergeAll(BlobsLive, UploadsLive)),
  Layer.provideMerge(LakeLive)
)

// What the construction provides around a workspace's stack: `CurrentWorkspace` always, the default included, and for
// another workspace its own data directories before the server's configuration. Everything else is read as the server's.
export const workspaceLayer = (workspace: Workspace) => {
  const current = Layer.succeed(CurrentWorkspace)(workspace)
  if (workspace.id === defaultWorkspaceId) return current
  return Layer.merge(
    current,
    ConfigProvider.layerAdd(ConfigProvider.fromUnknown(directoriesOf(workspace.dataDir)), { asPrimary: true })
  )
}

// Another workspace's data, blob store and graph store: always in its own directory, whatever BLOB_DIR and GRAPH_DATA_DIR
// say for the default.
const directoriesOf = (dataDir: string) => ({
  DATA_DIR: dataDir,
  BLOB_DIR: `${dataDir}/blobs`,
  GRAPH_DATA_DIR: `${dataDir}/graph`
})

// A built workspace: its handler of requests, in the context its stack was built with, and the scope that holds its stack.
export interface Built {
  readonly workspace: Workspace
  readonly context: Context.Context<never>
  readonly handler: Effect.Effect<HttpServerResponse.HttpServerResponse, unknown, HttpServerRequest.HttpServerRequest | Scope.Scope>
  readonly scope: Scope.Closeable
}

// What a stack needs to be built, besides the router the construction gives it.
type StackNeeds<R> = Exclude<HttpRouter.Request.Without<R>, HttpRouter.HttpRouter>
// What its routes ask of a request beyond the stack's own services: none for a stack that provides them all, as
// `HttpRouter.serve` would require of it.
type RequestNeeds<R> = HttpRouter.Request.Only<"Requires", R> | HttpRouter.Request.Only<"GlobalRequires", R>

// The pipeline, the search and the graph run each listen for SIGINT and SIGTERM, once per workspace: the process's limit
// of listeners is raised by theirs while a workspace's scope is open, and lowered again when it closes, a failed build
// included. It is raised before the build, since the children add their listeners while it runs.
const listenersPerWorkspace = 3
const raiseListenerLimit = (scope: Scope.Scope) =>
  Effect.suspend(() => {
    if (process.getMaxListeners() === 0) return Effect.void
    process.setMaxListeners(process.getMaxListeners() + listenersPerWorkspace)
    return Scope.addFinalizer(scope, Effect.sync(() => {
      const limit = process.getMaxListeners()
      if (limit !== 0) process.setMaxListeners(Math.max(1, limit - listenersPerWorkspace))
    }))
  })

class WorkspaceMismatch extends Schema.TaggedError<WorkspaceMismatch>()("WorkspaceMismatch", {
  message: Schema.String
}) {}

// Builds one workspace's stack in a scope forked from `parent` and a memo map of its own, then takes its router's handler.
// A stack that fails to build has its scope closed, which ends whatever children it had started.
export const buildWorkspace = <A, E, R>(
  stack: Layer.Layer<A, E, R>,
  workspace: Workspace,
  parent: Scope.Scope,
  operationId?: string
): Effect.Effect<Built, E | WorkspaceMismatch, StackNeeds<R>> =>
  Effect.gen(function*() {
    const startedAt = yield* Clock.currentTimeMillis
    const scope = yield* Scope.fork(parent, "sequential")
    yield* raiseListenerLimit(scope)
    const layer = stack.pipe(Layer.provideMerge(HttpRouter.layer), Layer.provideMerge(workspaceLayer(workspace)))
    // The routes' markers of what a request needs are the router's to give, as `HttpRouter.toHttpEffect` treats them.
    // @effect-diagnostics-next-line unsafeEffectTypeAssertion:off
    const context = yield* (Layer.buildWithMemoMap(layer, Layer.makeMemoMapUnsafe(), scope) as Effect.Effect<
      Context.Context<HttpRouter.HttpRouter>,
      E,
      StackNeeds<R>
    >).pipe(
      Effect.annotateLogs("workspace", workspace.id),
      Effect.onExit((exit) => Exit.isSuccess(exit) ? Effect.void : Scope.close(scope, exit))
    )
    // A stack built without its own `CurrentWorkspace` would run with the default's environment, address and store.
    const built = Context.get(context, CurrentWorkspace)
    if (built.id !== workspace.id) {
      yield* Scope.close(scope, Exit.void)
      return yield* new WorkspaceMismatch({ message: `The stack of ${workspace.id} was built as ${built.id}.` })
    }
    // The request keeps its own scope.
    const services = Context.omit(Scope.Scope)(context) as Context.Context<never>
    const handler = Context.get(context, HttpRouter.HttpRouter).asHttpEffect().pipe(
      Effect.provideContext(services),
      Effect.annotateLogs("workspace", workspace.id)
    )
    const finishedAt = yield* Clock.currentTimeMillis
    pipelineTrace("Workspaces", "WORKSPACE_STARTED", {
      operation_id: operationId, workspace: workspace.id, default: workspace.id === defaultWorkspaceId, duration_ms: finishedAt - startedAt
    }, 7)
    return { workspace, context: services, handler, scope }
  })

// ---- The registry -------------------------------------------------------------------------------------------------------

export const registryFileName = "workspaces.json"
export const workspacesDirName = "workspaces"
// At most this many workspaces besides the default (DEC-087: two children each).
export const workspaceLimit = 20

const idPattern = /^[a-z0-9](?:[a-z0-9-]{0,30}[a-z0-9])?$/
const reservedIds: ReadonlySet<string> = new Set([defaultWorkspaceId, "w"])
// eslint-disable-next-line no-control-regex
const controlCharacter = /[\u0000-\u001f\u007f-\u009f]/

// Whether `id` may name a new workspace: 1 to 32 of `[a-z0-9-]`, starting and ending with a letter or digit, not reserved.
export const isValidId = (id: string): boolean => idPattern.test(id) && !reservedIds.has(id)

// The name as kept (trimmed), or undefined when it is empty, longer than 80 characters or holds a control character.
export const validName = (name: string): string | undefined => {
  const trimmed = name.trim()
  return trimmed.length >= 1 && [...trimmed].length <= 80 && !controlCharacter.test(trimmed) ? trimmed : undefined
}

const Entry = Schema.Struct({
  id: Schema.String,
  name: Schema.String,
  created: Schema.String,
  settings: Schema.optionalKey(Schema.Record(Schema.String, Schema.String))
})
export type Entry = typeof Entry.Type

const RegistryVersion = Schema.Struct({ version: Schema.Literal(1) })
const RegistryFile = Schema.Struct({ version: Schema.Literal(1), workspaces: Schema.Array(Entry) })

// Why the server refuses to start with its workspaces as they are. The log line and the message name it.
export type InvalidReason =
  | "profile_required"
  | "installation_invalid"
  | "registry_unreadable"
  | "registry_not_json"
  | "registry_version"
  | "registry_shape"
  | "id_invalid"
  | "id_duplicate"
  | "name_invalid"
  | "setting_unknown"
  | "setting_invalid"
  | "profile_without_cap"
  | "types_file_outside"
  | "workspace_limit"
  | "directory_missing"
  | "blob_dir_inside_workspaces"
  | "graph_data_dir_inside_workspaces"
  | "build_failed"

export class WorkspacesInvalid extends Schema.TaggedError<WorkspacesInvalid>()("WorkspacesInvalid", {
  reason: Schema.String,
  workspace: Schema.String,
  message: Schema.String
}) {}

const invalid = (reason: InvalidReason, workspace: string, message: string) => new WorkspacesInvalid({ reason, workspace, message })

// Whether `inner` is `outer` or under it, by the paths alone (for a directory that is not there yet).
const writtenInside = (path: Path.Path, inner: string, outer: string) => {
  const relative = path.relative(path.resolve(outer), path.resolve(inner))
  return relative === "" || (!relative.startsWith("..") && !path.isAbsolute(relative))
}

// The registry's entries from the text of `workspaces.json`, checked: everything but whether each directory is there.
export const parseRegistry = Effect.fnUntraced(function*(
  root: string,
  text: string
): Effect.fn.Return<ReadonlyArray<Entry>, WorkspacesInvalid, Path.Path> {
  const path = yield* Path.Path
  const file = registryFileName
  const json = Schema.decodeUnknownOption(Schema.fromJsonString(Schema.Unknown))(text)
  if (Option.isNone(json)) return yield* invalid("registry_not_json", "-", `${file} is not JSON.`)
  if (Option.isNone(Schema.decodeUnknownOption(RegistryVersion)(json.value))) {
    return yield* invalid("registry_version", "-", `${file} is not of version 1.`)
  }
  const registry = Schema.decodeUnknownOption(RegistryFile)(json.value)
  if (Option.isNone(registry)) {
    return yield* invalid("registry_shape", "-", `${file} is not a list of workspaces with an id, a name and a creation time.`)
  }
  const entries = registry.value.workspaces
  if (entries.length > workspaceLimit) {
    return yield* invalid("workspace_limit", "-", `${file} lists more than ${workspaceLimit} workspaces.`)
  }
  const seen = new Set<string>()
  for (const entry of entries) {
    if (!isValidId(entry.id)) return yield* invalid("id_invalid", "-", `${file} lists a workspace whose ID is not valid.`)
    if (seen.has(entry.id)) return yield* invalid("id_duplicate", entry.id, `${file} lists the workspace ${entry.id} twice.`)
    seen.add(entry.id)
    if (validName(entry.name) !== entry.name) {
      return yield* invalid("name_invalid", entry.id, `${file} gives the workspace ${entry.id} a name that is not valid.`)
    }
    const settings = entry.settings ?? {}
    const unknown = Object.keys(settings).find((name) => !settingNames.includes(name))
    if (unknown !== undefined) {
      return yield* invalid("setting_unknown", entry.id, `${file} sets ${unknown} for the workspace ${entry.id}; a workspace may set only ${settingNames.join(", ")}.`)
    }
    const wrong = Object.entries(settings).find(([name, value]) => settingValues[name]?.(value) === false)
    if (wrong !== undefined) {
      return yield* invalid("setting_invalid", entry.id, `${file} gives ${wrong[0]} of the workspace ${entry.id} a value the pipeline does not take.`)
    }
    if (settings["MEMORY_OS_DSH_PROFILE"] !== undefined && settings["MEMORY_OS_DSH_PILOT_CAP_USD"] === undefined) {
      return yield* invalid("profile_without_cap", entry.id, `${file} gives the workspace ${entry.id} a Harness profile without MEMORY_OS_DSH_PILOT_CAP_USD.`)
    }
    const types = settings["MEMORY_OS_MENTION_TYPES_FILE"]
    if (types !== undefined && (!path.isAbsolute(types) || !writtenInside(path, types, dataDirOf(path, root, entry.id)))) {
      return yield* invalid("types_file_outside", entry.id, `${file} gives the workspace ${entry.id} a types file outside its data directory.`)
    }
  }
  return entries
})

const dataDirOf = (path: Path.Path, root: string, id: string) => path.join(root, workspacesDirName, id)

// The values the pipeline takes for each setting a workspace may give (apps/mdfy-pipeline: `harness_worker.py` for the cap,
// `harness_enrich.py` for the diagnostics days and the note format). A value it would refuse at its own start, or read as
// another, stops the server's start instead, where the registry is the one to blame.
const settingValues: Readonly<Record<string, (value: string) => boolean>> = {
  MEMORY_OS_DSH_PROFILE: (value) => value.length > 0,
  // A decimal of at most 64 characters, above 0: some digit of it is not 0.
  MEMORY_OS_DSH_PILOT_CAP_USD: (value) =>
    value.length <= 64 && /^(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)$/.test(value) && /[1-9]/.test(value),
  MEMORY_OS_DSH_OWNER_DIAGNOSTICS_DAYS: (value) => /^[1-7]$/.test(value),
  MEMORY_OS_HARNESS_NOTE_FORMAT: (value) => value === "1" || value === "2",
  MEMORY_OS_MENTION_TYPES_FILE: (value) => value.length > 0
}

// The workspace an entry describes, or the default one. `defaultStores` are the default's blob store and, when
// GRAPH_DATA_DIR is set, its graph store, wherever they are.
export const workspaceOf = (
  path: Path.Path,
  root: string,
  entry: Entry | undefined,
  serverEnv: NodeJS.ProcessEnv,
  defaultStores: ReadonlyArray<string>
): Workspace =>
  entry === undefined
    ? {
      id: defaultWorkspaceId, name: defaultWorkspaceName, storeId: firstSpaceId, dataDir: root, base: "", env: serverEnv,
      // A folder of the default may be inside its data directory, but not inside or around the other workspaces'.
      apart: [path.join(root, workspacesDirName)]
    }
    : {
      id: entry.id, name: entry.name, storeId: workspaceStoreId(entry.id), dataDir: dataDirOf(path, root, entry.id),
      base: `/w/${entry.id}`,
      // Its children see the same directories its stack reads through `Config`, never the default's. Today only the search
      // child resolves one from its environment (`GRAPH_DATA_DIR`, its graph store, SPEC-105); the others get theirs as
      // arguments.
      env: { ...workspaceEnvironment(serverEnv, entry.settings ?? {}), ...directoriesOf(dataDirOf(path, root, entry.id)) },
      // The root holds every workspace's data and blob store; the default's blob and graph stores may be elsewhere.
      apart: [root, ...defaultStores]
    }

// ---- The server's workspaces --------------------------------------------------------------------------------------------

export interface Workspaces {
  // Every request: the local-only check, the access key, then the registry's routes or the workspace the address names.
  readonly dispatcher: Effect.Effect<HttpServerResponse.HttpServerResponse, unknown, HttpServerRequest.HttpServerRequest | Scope.Scope>
  // The workspaces running now, the default first, then by creation.
  readonly list: Effect.Effect<ReadonlyArray<Workspace>>
}

// Why a creation was refused; nothing is written for one.
type Refusal = { readonly status: 400 | 409 | 503; readonly reason: string; readonly message: string }

const notFound = (segmentLength: number) => {
  pipelineTrace("Workspaces", "WORKSPACE_NOT_FOUND", { workspace: "-", segment_length: segmentLength }, 6)
  return HttpServerResponse.jsonUnsafe({ message: "The server has no such workspace." }, { status: 404 })
}

const listed = (workspace: Workspace) => ({
  id: workspace.id,
  name: workspace.name,
  default: workspace.id === defaultWorkspaceId,
  address: `${workspace.base}/`,
  fileVersions: true,
  mcp: `${workspace.base}/mcp`
})

const CreateBody = Schema.Struct({ name: Schema.String, id: Schema.optionalKey(Schema.String) })

const idAlphabet = "abcdefghijklmnopqrstuvwxyz0123456789"
const generatedId = () => Array.from({ length: 10 }, () => idAlphabet[randomInt(idAlphabet.length)]).join("")

/**
 * Reads the registry, builds every workspace's `stack` in parallel and gives the dispatcher. A registry that cannot be
 * used, a workspace directory that is missing, a default store inside `<root>/workspaces/`, or a stack that fails to build
 * stops the start before the server listens, with one `WORKSPACES_INVALID` line.
 */
export const start = <A, E, R>(stack: Layer.Layer<A, E, R>, checkInput?: WatchPolicy) =>
  Effect.gen(function*() {
    const path = yield* Path.Path
    const serverScope = yield* Effect.scope
    const startupId = randomUUID()
    const root = yield* DataDir.dataDir
    const workspacesDir = path.join(root, workspacesDirName)
    const registryPath = path.join(root, registryFileName)
    const blobSetting = yield* blobDir
    const defaultBlobs = Option.isSome(blobSetting) ? blobSetting.value : path.join(root, "blobs")
    const graphSetting = yield* Config.String("GRAPH_DATA_DIR").pipe(Config.withDefault(""))
    const defaultStores = graphSetting === "" ? [defaultBlobs] : [defaultBlobs, graphSetting]
    const webRoot = yield* WebApp.webDir
    // The server's environment is the default workspace's, as before workspaces.
    const serverEnv = process.env

    const refuse = (error: WorkspacesInvalid) => {
      if (error.reason === "profile_required") {
        pipelineTrace("Kwiz", "KWIZ_SETUP", {
          operation_id: startupId, step: "inventory", outcome: "refused", reason: error.reason,
          recovery: "Restore access to ordinary stores or launch the marked stores separately with their matching profile."
        }, 10)
      }
      pipelineTrace("Workspaces", "WORKSPACES_INVALID", { operation_id: startupId, reason: error.reason, workspace: error.workspace }, 10)
      return Effect.fail(error)
    }
    // A stack can already clear staging and start workers before the other
    // stacks finish building. Check every selected root on the registry side
    // of that parallel boundary, including the ordinary workspace defaults.
    const ordinary = (id: string, data: string, dirs: NodeJS.ProcessEnv) =>
      Effect.try({
        try: () => unmarked(data, dirs),
        catch: () => invalid("profile_required", id, "Cannot confirm these stores are available for ordinary startup.")
      })
    const startChecks = Effect.gen(function*() {
      if (!checkInput) {
        yield* ordinary(defaultWorkspaceId, root, { BLOB_DIR: defaultBlobs, GRAPH_DATA_DIR: graphSetting })
      }
      // The default's stores must not be inside another workspace's place.
      const insideWorkspaces = (directory: string) =>
        writtenInside(path, directory, workspacesDir)
          ? Effect.succeed(true)
          : isInside(directory, workspacesDir).pipe(Effect.orElseSucceed(() => false))
      if (Option.isSome(blobSetting) && (yield* insideWorkspaces(blobSetting.value))) {
        return yield* invalid("blob_dir_inside_workspaces", defaultWorkspaceId, `BLOB_DIR is inside ${workspacesDir}, where the other workspaces keep their data.`)
      }
      if (graphSetting !== "" && (yield* insideWorkspaces(graphSetting))) {
        return yield* invalid("graph_data_dir_inside_workspaces", defaultWorkspaceId, `GRAPH_DATA_DIR is inside ${workspacesDir}, where the other workspaces keep their data.`)
      }
      const text = yield* attempt(() => fs.readFile(registryPath, "utf8")).pipe(
        Effect.asSome,
        Effect.catchIf((error) => error.code === "ENOENT", () => Effect.succeedNone),
        Effect.mapError((error) => invalid("registry_unreadable", "-", `${registryPath} can't be read. ${error.reason}`))
      )
      const entries = Option.isNone(text) ? [] : yield* parseRegistry(root, text.value)
      for (const entry of entries) {
        const data = dataDirOf(path, root, entry.id)
        yield* ordinary(entry.id, data, directoriesOf(data))
        const there = yield* attempt(() => fs.stat(data)).pipe(
          Effect.map((stats) => stats.isDirectory()),
          Effect.orElseSucceed(() => false)
        )
        if (!there) {
          return yield* invalid("directory_missing", entry.id, `The directory of the workspace ${entry.id} is missing: ${dataDirOf(path, root, entry.id)}.`)
        }
        // The types file by the file system too: a link inside the workspace's directory may point anywhere.
        const types = entry.settings?.["MEMORY_OS_MENTION_TYPES_FILE"]
        if (types !== undefined && !(yield* isInside(types, dataDirOf(path, root, entry.id)).pipe(Effect.orElseSucceed(() => false)))) {
          return yield* invalid("types_file_outside", entry.id, `The types file of the workspace ${entry.id} is outside its data directory.`)
        }
      }
      // Joining a filename to the graph store normalizes the path. The
      // graph and search children also use the absolute setting verbatim.
      if (path.isAbsolute(graphSetting)) {
        // Before the reserved directory exists, the earlier normalized
        // check has no inode to compare. Check both future locations too.
        const normalized = path.resolve(graphSetting)
        const locations = normalized === graphSetting ? [graphSetting] : [graphSetting, normalized]
        const results = yield* Effect.forEach(locations, (location) =>
          isInsideAsWritten(location, workspacesDir).pipe(Effect.result))
        // A confirmed overlap wins. Other lookup errors retain the existing startup policy.
        const blocked = results.some((result) => result._tag === "Success" && result.success)
        const failed = !blocked && results.some((result) => result._tag === "Failure")
        pipelineTrace("Workspaces", "GRAPH_DIRECTORY_CHECK", {
          operation_id: startupId, workspace: defaultWorkspaceId,
          outcome: blocked ? "blocked" : failed ? "failed" : "clear",
          reason: blocked ? "graph_data_dir_inside_workspaces" : failed ? "lookup_failed" : "clear",
          error_class: failed ? "Unreadable" : undefined
        }, failed ? 10 : 9)
        if (blocked) {
          return yield* invalid("graph_data_dir_inside_workspaces", defaultWorkspaceId,
            "Move GRAPH_DATA_DIR outside the reserved workspaces directory.")
        }
      }
      return entries
    })
    let entries: ReadonlyArray<Entry> = yield* startChecks.pipe(Effect.catch(refuse))
    const state = yield* Config.String("KWIZ_UPDATER_STATE").pipe(Config.withDefault(""))
    const replica = yield* attempt(async () => checkInput ? protectedReplica(checkInput.setupId) : browserReplica(root, state)).pipe(
      Effect.mapError(() => invalid("installation_invalid", "-", "Cannot verify the installation for browser sync.")),
      Effect.catch(refuse)
    )
    pipelineTrace("Workspaces", "BROWSER_REPLICA", {
      operation_id: startupId, replica: replica?.slice(0, 12) ?? "unmanaged"
    }, 7)
    yield* DataDir.ensured

    // What the stack needs from the server, kept for the workspaces created later.
    const needs = yield* Effect.context<StackNeeds<R>>()
    // What the routes may ask of a request beyond their stack, from the server, under the request's own context: the
    // request keeps its Scope, so what a route ties to it ends with the request (a WebSocket's client, an MCP session's
    // stream), not with the server.
    const serverServices = Context.omit(Scope.Scope)(yield* Effect.context<RequestNeeds<R>>()) as Context.Context<RequestNeeds<R>>
    const build = (workspace: Workspace, operationId: string) =>
      buildWorkspace(stack, { ...workspace, replica }, serverScope, operationId).pipe(Effect.provideContext(needs))
    const all = [undefined, ...entries].map((entry) => ({ ...workspaceOf(path, root, entry, serverEnv, defaultStores), checkInput }))
    // All at once: each workspace's children start with the server, and none waits for another's.
    const started = yield* Effect.forEach(all, (workspace) =>
      build(workspace, startupId).pipe(
        // A failure or a defect of its own; not the interruption of the others when one fails.
        Effect.onExit((exit) =>
          Exit.isFailure(exit) && !Cause.hasInterruptsOnly(exit.cause)
            ? Effect.sync(() => pipelineTrace("Workspaces", "WORKSPACES_INVALID", { operation_id: startupId, reason: "build_failed", workspace: workspace.id }, 10))
            : Effect.void
        )
      ), { concurrency: "unbounded" })
    // Looked up by the raw segment of the address: `default` too, at `/w/default/`.
    const running = new Map(started.map((built) => [built.workspace.id, built] as const))
    const defaultBuilt = started[0]!

    const list = Effect.sync(() => [...running.values()].map((built) => built.workspace))

    // No workspace has this address. A page asked for by a browser, when the server serves the web app, gets the app's
    // page with 404, which shows that there is no such workspace and leads to the default; any other caller gets JSON.
    const unknownWorkspace = (request: HttpServerRequest.HttpServerRequest, segmentLength: number) =>
      Effect.gen(function*() {
        const json = notFound(segmentLength)
        const page = request.method === "GET" || request.method === "HEAD"
        if (Option.isNone(webRoot) || !page || !(request.headers["accept"] ?? "").toLowerCase().includes("text/html")) return json
        const index = yield* attempt(() => fs.readFile(path.join(path.resolve(webRoot.value), "index.html"), "utf8")).pipe(Effect.option)
        if (Option.isNone(index)) return json
        return HttpServerResponse.text(index.value, {
          status: 404, contentType: "text/html; charset=utf-8", headers: { "cache-control": "no-cache" }
        })
      })
    const one = Semaphore.makeUnsafe(1)
    const extraHost = yield* LocalOnly.allowedHost
    const access = Access.make(state)
    const pages = Option.isNone(webRoot) ? undefined : yield* WebApp.pages(webRoot.value)

    // A request that may not have its address: the built page where the build has one for it, so that a person can sign in, else
    // the refusal. Another local server's page may not show ours in a frame and lay its own buttons over it.
    const closed = (request: HttpServerRequest.HttpServerRequest, asker: Access.Asker) => {
      const { inner } = Access.inWorkspace(request.url)
      const isRegistry = request.url === "/workspaces" || request.url.startsWith("/workspaces?")
      const refusal = Effect.sync(() => {
        const answer = Access.refusal(asker)
        return isRegistry && answer.status === 401 ? access.withCookie(request, answer) : answer
      })
      if (pages === undefined || !Access.mayBePage(request.method, request.url)) return refusal
      return pages.pipe(
        Effect.provideService(HttpServerRequest.HttpServerRequest, request.modify({ url: inner.startsWith("/") ? inner : `/${inner}` })),
        Effect.map(HttpServerResponse.setHeader("x-frame-options", "SAMEORIGIN")),
        Effect.catch(() => refusal)
      )
    }

    const refused = (refusal: Refusal) => {
      pipelineTrace("Workspaces", "WORKSPACE_REFUSED", { workspace: "-", reason: refusal.reason }, 8)
      return HttpServerResponse.jsonUnsafe(
        refusal.status === 409 ? { message: refusal.message, reason: refusal.reason } : { message: refusal.message },
        { status: refusal.status }
      )
    }
    const creationFailed = (reason: string, message: string) => {
      pipelineTrace("Workspaces", "WORKSPACE_CREATE_FAILED", { workspace: "-", reason }, 10)
      return HttpServerResponse.jsonUnsafe({ message }, { status: 500 })
    }

    // The registry written beside and synced to the disk, then renamed over the old one: a reader sees the old file or the
    // new, never a part, and a power loss after the rename leaves the new one whole. The directory's own sync, which makes
    // the rename itself durable, is asked for and not required: not every file system takes it.
    const writeRegistry = (next: ReadonlyArray<Entry>) => {
      const temporary = `${registryPath}.${randomUUID()}.tmp`
      const text = JSON.stringify({ version: 1, workspaces: next }, null, 2) + "\n"
      return attempt(async () => {
        const handle = await fs.open(temporary, "wx", 0o600)
        try {
          await handle.writeFile(text)
          await handle.sync()
        } finally {
          await handle.close()
        }
      }).pipe(
        Effect.andThen(attempt(() => fs.rename(temporary, registryPath))),
        Effect.tapError(() => attempt(() => fs.rm(temporary, { force: true })).pipe(Effect.ignore)),
        Effect.andThen(attempt(async () => {
          const directory = await fs.open(root, "r")
          try {
            await directory.sync()
          } finally {
            await directory.close()
          }
        }).pipe(Effect.ignore))
      )
    }

    // One creation at a time, whole: a client that goes away does not leave half a workspace.
    const create = (name: string | undefined, askedId: string | undefined) =>
      Effect.gen(function*() {
        if (name === undefined) {
          return refused({ status: 400, reason: "name_invalid", message: "A workspace's name is 1 to 80 characters with no control characters." })
        }
        if (askedId !== undefined && !isValidId(askedId)) {
          return refused({
            status: 400, reason: "id_invalid",
            message: "A workspace's ID is 1 to 32 lowercase letters, digits and hyphens, starting and ending with a letter or digit; default and w are taken."
          })
        }
        const fresh = () => {
          let generated = generatedId()
          while (running.has(generated)) generated = generatedId()
          return generated
        }
        let id = askedId ?? fresh()
        if (running.has(id)) return refused({ status: 409, reason: "id_taken", message: `The server already has the workspace ${id}.` })
        if (entries.length >= workspaceLimit) {
          return refused({ status: 409, reason: "workspace_limit", message: `The server holds at most ${workspaceLimit} workspaces besides the default.` })
        }
        const operationId = randomUUID()
        const hadParent = yield* attempt(() => fs.stat(workspacesDir)).pipe(Effect.as(true), Effect.orElseSucceed(() => false))
        // A creation that fails leaves nothing: the workspace's directory, and the folder of workspaces when it made it.
        const removeParent = hadParent ? Effect.void : attempt(() => fs.rmdir(workspacesDir)).pipe(Effect.ignore)
        const parent = yield* attempt(() => fs.mkdir(workspacesDir, { recursive: true, mode: 0o700 })).pipe(Effect.result)
        if (parent._tag === "Failure") {
          return creationFailed("directory_failed", `The folder of workspaces can't be made. ${parent.failure.reason}`)
        }
        // A generated ID that meets a directory left behind is generated again; an asked one is taken.
        for (let attempts = 1; ; attempts++) {
          const made = yield* attempt(() => fs.mkdir(dataDirOf(path, root, id), { mode: 0o700 })).pipe(Effect.result)
          if (made._tag === "Success") break
          if (made.failure.code === "EEXIST" && askedId === undefined && attempts < 5) {
            id = fresh()
            continue
          }
          yield* removeParent
          if (made.failure.code === "EEXIST") {
            return refused({ status: 409, reason: "id_taken", message: `A directory for the workspace ${id} is already there.` })
          }
          return creationFailed("directory_failed", `The workspace's directory can't be made. ${made.failure.reason}`)
        }
        const entry: Entry = { id, name, created: DateTime.formatIso(yield* DateTime.now) }
        const workspace = workspaceOf(path, root, entry, serverEnv, defaultStores)
        const removeDirectory = attempt(() => fs.rm(workspace.dataDir, { recursive: true, force: true })).pipe(
          Effect.ignore,
          Effect.andThen(removeParent)
        )
        // Nobody comes into a new workspace with the key of an earlier one of its ID.
        if (!access.forgetWorkspace(id)) {
          yield* removeDirectory
          return creationFailed("keys_not_written", "The former access keys of this ID can't be taken away; nothing was kept.")
        }
        // Any end but success, a defect included, leaves nothing. A failed build has closed its own scope, which ends
        // whatever children it had started.
        const built = yield* Effect.exit(build(workspace, operationId))
        if (Exit.isFailure(built)) {
          yield* removeDirectory
          return creationFailed("build_failed", `The workspace ${id} could not be started; nothing was kept.`)
        }
        const written = yield* Effect.exit(writeRegistry([...entries, entry]))
        if (Exit.isFailure(written)) {
          yield* Scope.close(built.value.scope, Exit.void)
          yield* removeDirectory
          return creationFailed("registry_not_written", "The list of workspaces can't be written; nothing was kept.")
        }
        entries = [...entries, entry]
        running.set(id, built.value)
        pipelineTrace("Workspaces", "WORKSPACE_CREATED", { workspace: id, operation_id: operationId }, 7)
        return HttpServerResponse.jsonUnsafe({ id, name, address: `${workspace.base}/`, mcp: `${workspace.base}/mcp` }, { status: 201 })
      }).pipe(one.withPermit, Effect.uninterruptible)

    const registryRoutes = (request: HttpServerRequest.HttpServerRequest) =>
      Effect.gen(function*() {
        if (request.method === "GET" || request.method === "HEAD") {
          const headers = checkInput?.setupId ? {
            "cache-control": "no-store", "x-kwiz-upload": "1", "x-kwiz-setup": checkInput.setupId
          } : { "cache-control": "no-store" }
          return access.withCookie(request, HttpServerResponse.jsonUnsafe({ workspaces: (yield* list).map(listed) }, {
            headers: { ...headers, "x-kwiz-replica": replica ?? "unmanaged" }
          }))
        }
        if (request.method !== "POST") {
          return HttpServerResponse.jsonUnsafe({ message: "Only GET and POST are taken here." }, { status: 405, headers: { allow: "GET, POST" } })
        }
        if (checkInput) return HttpServerResponse.jsonUnsafe({ message: "This profile supports one workspace." }, { status: 403 })
        if (updatePaused()) return refused({ status: 503, reason: "update_in_progress", message: updatingMessage })
        // Made only when the body is refused: `refused` writes its log line.
        const malformed = () => refused({ status: 400, reason: "body_invalid", message: "Send JSON with a name and, if you like, an id." })
        if (!(request.headers["content-type"] ?? "").toLowerCase().startsWith("application/json")) return malformed()
        const body = yield* HttpServerRequest.schemaBodyJson(CreateBody).pipe(Effect.orElseSucceed(() => undefined))
        if (body === undefined) return malformed()
        return yield* create(validName(body.name), body.id)
      })

    const dispatcher = Effect.gen(function*() {
      const request = yield* HttpServerRequest.HttpServerRequest
      // Before any lookup: a refused caller learns nothing of which workspaces exist.
      if (!LocalOnly.isAllowedRequest(request.headers, extraHost)) return LocalOnly.forbidden
      const url = request.url
      // MCP accepts native agents only. Keep the Origin refusal even when
      // a page sends the current replica ID. Native requests with an explicit
      // replica still have to match, just like other HTTP writes.
      if (/^\/(?:w\/[a-z0-9-]+\/)?mcp(?:\?|$)/.test(url) && fromBrowser(request.headers)) return LocalOnly.forbidden
      // Before any lookup too: whoever has no right key never reaches a workspace's routes.
      const asker = access.ask(request)
      if (!Access.mayAsk(asker, request.method, url)) return yield* closed(request, asker)
      if (request.method === "POST" && !acceptsBrowserWrite(replica, request.headers)) {
        const operationId = randomUUID()
        pipelineTrace("Workspaces", "BROWSER_WRITE_REFUSED", {
          operation_id: operationId, reason: "installation_changed"
        }, 9)
        return HttpServerResponse.jsonUnsafe({
          operationId, message: "The installation changed. Copy any unsaved edits and reload the page."
        }, { status: 409 })
      }
      if (url === "/workspaces" || url.startsWith("/workspaces?")) return yield* registryRoutes(request)
      if (/^\/access(?:[/?]|$)/.test(url)) return yield* access.routes(request, (id) => running.has(id))
      // The registry's own place and `/w` alone are no page of the default's.
      if (url.startsWith("/workspaces/")) return HttpServerResponse.jsonUnsafe({ message: "Nothing is here." }, { status: 404 })
      if (url === "/w" || url.startsWith("/w?")) return yield* unknownWorkspace(request, 0)
      const handled = (built: Built) => Effect.provideService(built.handler, Access.CurrentAsker, asker)
      if (!url.startsWith("/w/")) return yield* handled(defaultBuilt)
      // The segment as sent, never decoded: `%61`, `..` or `Default` is no workspace's ID.
      const rest = url.slice(3)
      const end = rest.search(/[/?]/)
      const segment = end === -1 ? rest : rest.slice(0, end)
      const built = running.get(segment)
      if (built === undefined) return Access.isOpen(asker) ? yield* unknownWorkspace(request, segment.length) : notFound(segment.length)
      const after = end === -1 ? "" : rest.slice(end)
      // The path after the prefix, the query kept; `/w/<id>` alone is the workspace's `/`.
      const inner = after.startsWith("/") ? after : `/${after}`
      return yield* handled(built).pipe(Effect.provideService(HttpServerRequest.HttpServerRequest, request.modify({ url: inner })))
    }).pipe(Effect.updateContext((request: Context.Context<HttpServerRequest.HttpServerRequest | Scope.Scope>) =>
      Context.merge(serverServices, request)
    ))

    const protectedDispatch = Effect.gen(function*() {
      const { url } = yield* HttpServerRequest.HttpServerRequest
      const response = yield* dispatcher
      return /^\/(?:w\/default\/)?(?:content\/|mcp(?:\?|$)|files\/versions(?:\?|$))/.test(url)
        ? HttpServerResponse.setHeader(response, "cache-control", "no-store") : response
    })
    return { dispatcher: checkInput ? protectedDispatch : dispatcher, list } satisfies Workspaces
  })

/**
 * The server: its workspaces started, then `listen` built and the dispatcher served on it with the request log and the
 * listen line. The server listens only once every workspace's Lake is open, so no request waits on a stack being built.
 */
export const serve = <A, E, R, LE, LR>(stack: Layer.Layer<A, E, R>, listen: Layer.Layer<HttpServer.HttpServer, LE, LR>, checkInput?: WatchPolicy) =>
  Layer.unwrap(Effect.map(start(stack, checkInput), (workspaces) =>
    (checkInput ? HttpServer.serve(workspaces.dispatcher) : HttpServer.serve(workspaces.dispatcher, requestLog)).pipe(
      HttpServer.withLogAddress,
      Layer.provideMerge(listen)
    )))
