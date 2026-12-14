---
id: SPEC-102
title: Workspaces are kept apart on one server, and today's install is the default workspace
roadmap: R-08
status: ready
created: 2026-12-14
updated: 2026-12-14
---

**Status: ready** (the Verifier's reading of 2026-12-14 — 5 blocking and 17 non-blocking findings, all answered — and its confirmation reading, whose one new blocking gap and four notes were corrected as it prescribed).
Task [T-115](../../tasks/done/T-115-workspaces-are-kept-apart-on-one-server.md) is cut from it once it is ready. The choices
the code will live with are [DEC-087](../decisions/DEC-087-one-server-builds-a-whole-separate-stack-per-workspace.md) (a whole,
separate stack per workspace in one process, children per workspace started with the server) and
[DEC-088](../decisions/DEC-088-a-workspace-lives-at-w-id-and-the-default-keeps-todays-addresses.md) (the address `/w/<id>/`,
the default unprefixed, a store ID per workspace).

## Why

The owner's roadmap item "workspaces are kept fully apart": one person keeps several workspaces (for example one per project).
Each has its own watched folders and uploads, pipeline and notes, graph and Lake, inbox of proposed types, search index, models
file and spending, and nothing of one is visible from another: not in the web app, not in the HTTP routes, not in the MCP
tools. An agent addresses one workspace. The server process is shared. This is also the first step towards a shared server for
another system's users (data per user in separate files, compute shared, an idle workspace costing disk only); sign-in, sharing
between workspaces, roles, deletion and a shared pool of children are **out of scope**.

**What the wall protects against: an accident**, under one OS user who owns every workspace. It is a wall of paths and
addresses: no route, tool, page or child of one workspace reads another's stores. It is not a wall against the server's own
user: the default's data directory physically holds the others (`<root>/workspaces/`), and `GET /folders/browse` from any
workspace lists directory names anywhere the server's user may read, those of `<root>/workspaces/` included.

## What the code is today (read at `edc0298`, 2026-12-14)

- `apps/server/src/main.ts` composes one stack of layers: the Lake (`ServerLake` on `SyncHistory`), the folder watch
  (`FolderWatches`, `WatchedFolders`, `WatchedFiles`), `BlobStore`, `Uploads`, `Pipeline` (Python child), `Search` (second
  child), `GraphRun` (a child per run), `GraphInbox` (a child per session), and the routes Mcp, Sync, Content, Folder, Upload,
  Processing, Models, Search, GraphRun, GraphInbox and WebApp under `HttpRouter.serve` (which also adds the request logger and the
  listen line, `HttpRouter.ts:1374,1395`), all behind `LocalOnly.ts`. `NodeHttpServer.layerConfig` gives both the listener and
  the `HttpPlatform`/`Etag` services that `Content.ts:65` and `HttpStaticServer` use (`main.ts:44`).
- Every store keys off `DATA_DIR`, read through Effect `Config` (`DataDir.ts:12`): `sync.sqlite`, `lake/`,
  `watched-folders.json`, `watched-files.sqlite`, `uploads/`, the upload names file, `mdfy-pipeline/` and `search/` (the
  children's instances), `models.toml` (`PipelineProcess.ts:876`, `GraphRun.ts:753`, `GraphInbox.ts:566`,
  `ModelsRoutes.ts:148`), and, unless set apart, `blobs/` (`BLOB_DIR`, `BlobStore.ts:52,260`) and `graph/`
  (`GRAPH_DATA_DIR`, `GraphRun.ts:142,511`, `GraphInbox.ts:227,530`). These are read when the layers are built; request-time
  code uses the services captured then (`Content.ts:63-66`, `Upload.ts:113-118`, `SearchRoutes.ts:95-98`, `McpSearch.ts:384-386`),
  and `FolderWatches.add` runs its work under `Effect.provideContext` of its build (`FolderWatches.ts:206`).
- `PORT` is read by `main.ts:51` to listen, and by `GraphRun.ts:141` to give the graph child `--mcp
  http://127.0.0.1:<PORT>/mcp` (`GraphRun.ts:756`): the graph module writes objects into the Lake through the app's own MCP.
  `GraphInbox.ts:226` reads it and never uses it.
- The children's environments are built from `process.env` by pure functions: the pipeline's `stepEnvironment` passes every
  `MEMORY_OS_*` name of the server (`PipelineEnvironment.ts:33,59-66`) and the names the models file refers to; search gets
  `PATH`, `HOME`, two weights variables and fixed offline flags (`Search.ts:283-298`); the graph gets the base and
  `KOS_MODELS_CONFIG` (`PipelineEnvironment.ts:87-100`). `DSH_HOME` reaches no child: the Harness containers set their own on a
  tmpfs (`harness_worker.py:1348`, `kos_graph/harness/runner.py:853`). `MEMORY_OS_RESTRICT_MODEL_ACCESS` other than `0` is
  refused beside a models file (`model_config.py:95-98,1088-1092`) and needs `MEMORY_OS_ALLOWED_*` without one
  (`model_config.py:1298-1309`).
- Spending: the Harness pilot cap `MEMORY_OS_DSH_PILOT_CAP_USD` and profile `MEMORY_OS_DSH_PROFILE` are read from the
  pipeline child's environment; the money charged is a counter in that process's memory, per process and per UTC day, reset by a
  restart, and a profile other than `owner` with no cap runs uncapped (`harness_worker.py:40-41,686-735`). Search's answer caps
  and day totals live in the search instance and its `models.toml` jobs. The graph run's cap comes from the models file's check
  row, carried as `run.spendCap` (`GraphRun.ts`).
- Process-wide: four `node:diagnostics_channel` channels (`Pipeline.ts:18,21`, `PipelineQueue.ts:167-168`) used by the module's
  scenario drivers; `SIGINT`/`SIGTERM` listeners added per layer (`Pipeline.ts:192-193`, `Search.ts:563-564`,
  `GraphRun.ts:834-835`); `pipelineTrace` writes every log line to the process's stderr (`PipelineProcess.ts:32-37`), called from
  fibers (`McpSearch.ts:31`, `McpAnswer.ts:22`, the routes) and from callbacks outside any fiber (child relays and timers in
  `PipelineProcess.ts`, `GraphRun.ts`, `GraphInbox.ts`).
- The Lake's store ID is `firstSpaceId`, set at `packages/lake/src/LakeStore.ts:185` (constant at `:40`) for the browser and the
  server alike; `ServerLake.ts:79` asks the history's backend ID for it. LiveStore accepts store IDs of `^[a-zA-Z0-9_-]+$`
  (`@livestore/livestore` `create-store.ts:502-511`). In the browser everything LiveStore keeps is named by it: the OPFS
  directory `livestore-<storeId>@<format>` (`@livestore/adapter-web` `persisted-sqlite.ts:141-142`), the shared worker and its
  locks (`persisted-adapter.ts:209-210,269`), the channels and the persisted client ID; on the server adapter-node opens a
  process-wide `BroadcastChannel` `livestore.shutdown.<storeId>` (`adapter-node/src/shutdown-channel.ts:10`). The leader worker
  syncs over `ws://<origin>/sync` (`apps/web/src/lake/worker.ts:15`); the sync client puts `storeId` and the store's optional
  sync payload into that URL's query, and the backend constructor receives both (`@livestore/sync-cf` `ws-rpc-client.ts:70-81`).
  The server's sync route accepts any `storeId` and adds a row for it (`SyncServer.ts:64-82`, `SyncHistory.ts:127-131`).
- The web app calls the server at absolute paths (`processing.ts:201`, `files.ts:28,61`, `folders.ts`, `graphRun.ts`,
  `inbox.ts`, `noteSource.ts`, `search.ts`, `models.ts`), routed in development by `apps/web/vite.config.ts`. Its pages use
  `@solidjs/router`, whose `useLocation().pathname` is the full path with any base (`dist/routing.js:312-337`); `Layout.tsx:95-147,215`
  reads it through the predicates of `paths.ts`. The sidebar's head shows "Knowledge OS" (`Layout.tsx:219-222`).
- The inbox tool `inbox_add` is not relayed over the app's MCP (`McpInbox.ts:11`); until a graph store is set up (`lake
  mark-test`, `prepare`, `owner`) every inbox call answers `graph_not_set_up` (`GraphInbox.ts:536-541`, `docs/development.md`).
- Effect 4.0.4: `Layer.CurrentMemoMap.forkOrCreate` makes a child memo map that **reuses whatever the parent already built**
  (`Layer.ts:418-441,598-603`); `HttpRouter.toHttpEffect`, `HttpRouter.serve` and `LayerMap.make` (`LayerMap.ts:185`) all fork
  the current memo map, and `LayerMap` uses one map for all its keys. Module-level layer constants are memoized by reference, so
  a second workspace built in a forked or shared map would get the first one's pipeline, Lake and blob store. A handler taken
  from `router.asHttpEffect()` runs in the fiber of whoever calls it, not in its build's context (`HttpRouter.ts:93-96,199`).
  Effect's scheduler runs many fibers' tasks in one `setImmediate` flush (`Scheduler.ts:218-263`), so `AsyncLocalStorage`
  cannot tell fibers apart.

## Choices

1. **Separation.** (a) One process, a full stack per workspace, each built in its own root memo map, with its own children;
   (b) one process per workspace behind a proxy; (c) shared services that take a workspace argument. (c) touches every module,
   search and graph included, and one forgotten argument leaks; (b) is the strongest wall but doubles the install, ports and
   supervision. **Chosen: (a)** (DEC-087): every module runs unchanged against its own `DATA_DIR`.
2. **Children.** Per-workspace pipeline and search children (chosen for v1) or a shared pool. A pool needs the pipeline and the
   search to take a workspace per request, which they do not; per-workspace children cost RAM and nothing in correctness.
3. **When they start.** At server start for every registered workspace, and at creation for a new one. Not on first request:
   folder watches and the start reconciliation must run with no page open.
4. **Browser separation.** A store ID per workspace (chosen) or a LiveStore `storage.directory` per workspace with one store
   ID. The directory option separates only OPFS; the shared worker, locks and channels stay named by the store ID.
5. **The workspace on a log line.** A `Context.Reference` read from the current fiber (chosen), with the ID passed explicitly
   where no fiber runs; `AsyncLocalStorage` is not used (Effect's scheduler mixes fibers in one flush).

## What we build

### 1. The registry

- The **root data directory** is `DATA_DIR` as today. The registry is `<root>/workspaces.json`:
  `{"version": 1, "workspaces": [{"id", "name", "created", "settings"?}]}`. With no file, the registry holds the default
  workspace alone; the file is written only when the first other workspace is created, atomically (written beside, then
  renamed), by one writer at a time.
- The **default workspace** has the ID `default`, the name `Knowledge OS` (what the sidebar shows today), its data directory
  is `<root>` itself, its store ID is `firstSpaceId`, and `BLOB_DIR` and `GRAPH_DATA_DIR` keep their meaning for it alone.
  Adopting an existing install moves, renames or rewrites nothing.
- **Another workspace** `<id>` has the data directory `<root>/workspaces/<id>/` (mode 700), its blob store always at
  `<dir>/blobs` and its graph store always at `<dir>/graph`; `BLOB_DIR` and `GRAPH_DATA_DIR` do not apply to it. Its store ID is
  `workspaceStoreId(<id>)` = the string `workspace-<id>` (new export of `packages/lake`, beside `firstSpaceId`): valid for
  LiveStore, never equal to `firstSpaceId`, computed alike by a page and the server with no request and no hashing.
- **ID**: 1 to 32 characters of `[a-z0-9-]`, starting and ending with a letter or digit. `default` and `w` are reserved. When
  the creation request gives none, the server makes one of 10 random characters of `[a-z0-9]`. **Name**: 1 to 80 characters
  after trimming, no control characters. At most 20 workspaces besides the default.
- **`settings`** of an entry: a map of exactly these names to string values, the only per-workspace variables:
  `MEMORY_OS_DSH_PROFILE`, `MEMORY_OS_DSH_PILOT_CAP_USD`, `MEMORY_OS_DSH_OWNER_DIAGNOSTICS_DAYS`,
  `MEMORY_OS_MENTION_TYPES_FILE` (an absolute path inside that workspace's data directory) and `MEMORY_OS_HARNESS_NOTE_FORMAT`.
  `MEMORY_OS_DSH_PROFILE` (any profile) requires `MEMORY_OS_DSH_PILOT_CAP_USD`. They are edited by hand while the server is
  stopped; there is no route for them in v1.
- **Creation**: `POST /workspaces` with `{"name", "id"?}` and `Content-Type: application/json` creates the directory, adds the
  entry, builds and starts the workspace, and answers `201 {"id", "name", "address": "/w/<id>/", "mcp": "/w/<id>/mcp"}` once
  its Lake is open and its routes answer. The workspace is built in a scope forked from the **server's** scope, never the
  request's. `GET /workspaces` answers `{"workspaces": [{"id", "name", "default", "address", "mcp"}]}`, the default first with
  `address "/"` and `mcp "/mcp"`, then by creation. Refusals: `400 {"message"}` for a bad body, name or ID;
  `409 {"message", "reason": "id_taken" | "workspace_limit"}`; nothing is written for a refusal. A creation that fails after the
  directory was made closes the workspace's scope first (which ends its children), then removes the directory, and leaves the
  registry as it was.
- **At start** the registry is read once. An unreadable or invalid file (bad JSON, version, ID, name, duplicate, a settings name
  outside the list, a profile without a cap, a types file outside its directory), a workspace directory that is missing, a
  default `BLOB_DIR` or `GRAPH_DATA_DIR` that resolves inside `<root>/workspaces/`, or a workspace whose stack fails to build,
  stops the server before it listens with one log line `WORKSPACES_INVALID reason=<code> workspace=<id or ->` and a message on
  stderr, as `WebAppNotBuilt` does.

### 2. Addressing

- Every route of a workspace is served under `/w/<id>/` with the path it has today after the prefix: `/w/<id>/sync`,
  `/w/<id>/mcp`, `/w/<id>/content/<contentId>`, `/w/<id>/folders`, `/w/<id>/files`, `/w/<id>/processing`,
  `/w/<id>/notes/...`, `/w/<id>/graph/...`, `/w/<id>/configuration/models`, and its pages `/w/<id>/...`. `/w/<id>` without the
  slash is its `/`.
- The unprefixed paths serve the default workspace exactly as today; `/w/default/...` is the same workspace under the uniform
  address. `GET`/`POST /workspaces` are the server's own.
- The **segment is compared raw**, never decoded: anything that is not a registered ID (`%61`, `..`, `Default`, an ID with an
  encoded slash) answers `404 {"message"}`. The `Host`/`Origin` check of `LocalOnly.ts` runs **before** the lookup, so a
  refused caller gets 403 whether the ID exists or not.
- Each workspace's sync route answers only its own store ID (`firstSpaceId` for the default, `workspace-<id>` for another);
  a pull or push naming another store ID is refused with an `UnknownError` (the one error both sync RPCs allow besides the
  protocol's own, `SyncServer.ts:33,42`), checked before `history.backendId`, so it writes no row.
- **The page.** At load the web app reads its workspace from `location.pathname` (`^/w/([a-z0-9-]{1,32})(/|$)`, else
  `default`), once: a tab is bound to one workspace for its life. A new `apps/web/src/workspace.ts` gives the base
  (`""` or `/w/<id>`), `api(path)` and `pathInWorkspace(pathname)` (the pathname with the base cut off). Every call of the server
  from `apps/web/src` goes through `api`; `<Router base>` is the base, so `<A href>` links stay as written; every reading of
  `useLocation().pathname` passes through `pathInWorkspace` before the predicates of `paths.ts` (breadcrumb, section headers,
  scroll reset in `Layout.tsx`).
- For a workspace other than `default`, the page first asks `GET /workspaces`; an ID it does not list shows a "no such
  workspace" page with a link to `/`, and no Lake is opened (so no OPFS store is made). Then LiveStore opens under
  `workspace-<id>` with the sync payload `{"workspace": "<id>"}`, and `worker.ts` builds the sync URL `/w/<id>/sync` from it.
  The default, at `/` or at `/w/default/`, opens `firstSpaceId` with no payload and syncs at `/sync`: its browser copy, shared
  worker and sync are what they are today.
- **The switcher** replaces the fixed "Knowledge OS" in the sidebar's head with the current workspace's name as a menu button.
  The menu lists every workspace from `GET /workspaces` (the current one marked), each a plain link to its address, so
  switching is a full page load and middle-click opens it in another tab; under each, its MCP address to copy; at the end,
  "New workspace…", a dialog with the name (and an optional ID) that posts and then opens the new address. Before the list
  arrives, or when it cannot be read, the head shows `Knowledge OS` for the default and the ID for another.
- **Development**: `vite.config.ts` passes `/workspaces` and, by a regular-expression key, `^/w/[a-z0-9-]+/(sync|mcp|content|
  folders|files|processing|notes|graph|configuration)(/|\?|$)` to the server (sync with `ws: true`), and leaves the pages under
  `/w/<id>/` to Vite.

### 3. Server construction

- `main.ts` becomes: read the registry; for each workspace build its **workspace app** (today's routes and services, from
  `McpRoutes` to `WebApp`, unchanged, with `NodeHttpServer.layerHttpServices` for `HttpPlatform` and `Etag`; never
  `layerConfig`, which would listen again) in a scope forked from the server's, **with a root memo map**
  (`Layer.makeMemoMapUnsafe()` and `Layer.buildWithMemoMap`, `HttpRouter.layer` included), then take the `HttpRouter` service
  from the built context and call its method `asHttpEffect()`. Never `toHttpEffect`, `HttpRouter.serve` or `LayerMap` over a
  forked map. The server listens with `HttpServer.serve(dispatcher, HttpMiddleware.logger)` piped through
  `HttpServer.withLogAddress`, so today's request lines and listen line stay.
- Each workspace app is provided, around its build:
  - `CurrentWorkspace` (new `apps/server/src/Workspace.ts`), a `Context.Reference` with `id`, `name`, `storeId`, `dataDir`,
    `base` (`""` or `/w/<id>`) and `env`, the environment its children are built from; its default value is the default
    workspace's, so code and tests that never provide it behave as today. `main.ts` provides it explicitly for **every**
    workspace, the default included, and the construction asserts that the built context's `CurrentWorkspace.id` is the one
    it built (AC-11), so a forgotten provision cannot hand a workspace the default's `env`, `base` or store ID;
  - for a non-default workspace, `ConfigProvider.layerAdd(ConfigProvider.fromUnknown({DATA_DIR, BLOB_DIR, GRAPH_DATA_DIR}),
    {asPrimary: true})` with its three directories; the default gets no override;
  - `Effect.annotateLogs("workspace", <id>)`.
- **The dispatcher** (new `apps/server/src/Workspaces.ts`, with the registry): `LocalOnly` check; `/workspaces` to the registry
  routes; `/w/<seg>` and `/w/<seg>/...` to that workspace's handler with the request's URL cut of the prefix
  (`request.modify({url})`, the query kept, as `HttpRouter` does for prefixed routes); everything else to the default's handler.
  Each handler runs under `Effect.provideContext` of **its workspace's built context** and its log annotation. The workspace
  layers are attached with `Layer.provideMerge`, so that context holds `CurrentWorkspace`, the `ConfigProvider` override and
  the services; the dispatcher provides it without its `Scope` (the request keeps its own), so request-time `Config` reads, service lookups and log
  lines are the workspace's. A WebSocket upgrade (`/w/<id>/sync`) passes the same way.
- **Log lines.** `pipelineTrace` adds `workspace` to every line: the `workspace` the caller passes in its fields when given,
  else `CurrentWorkspace` read from `Fiber.getCurrent()?.getRef(...)` (`Fiber.ts:78,776`), else `-`. The lines written inside
  fibers (`McpSearch.ts`, `McpAnswer.ts`, the routes) carry it with no edit of their files. **Every trace call that can run
  outside a fiber** (a promise callback, a timer, a child's stream) gets the ID from its constructor's options: the layers read
  `CurrentWorkspace` once when they are built and pass `workspace` down. This covers the relays and timers of
  `PipelineProcess.ts`, `GraphRun.ts`, `GraphInbox.ts` and `Search.ts`; `makePipelineQueue` (`OUTCOME`, `LOOKUP_*`,
  `RECONCILE_*`, `CHILD_UNAVAILABLE`, `INTAKE_STOPPED`), `makeUploadNames` and `makePipelineViewService`, all three given
  `workspace` by `Pipeline.ts`. Lines of the server itself (the registry, the dispatcher) carry `workspace=-`.
- Every process-wide value and how it is scoped:

| Where | What | Scope now |
|---|---|---|
| `DataDir.ts:10-12` and every `DataDir` user (`SyncHistory.ts:233`, `ServerLake.ts:78`, `WatchedFolders.ts:235`, `WatchedFiles.ts:399`, `Upload.ts:96`, `Pipeline.ts:49,81`, `Search.ts:1121`, `GraphRun.ts:136`, `GraphInbox.ts:223`, `ModelsRoutes.ts:148`) | `DATA_DIR` | Per workspace through the config override; none of these files changes |
| `ServerLake.ts:79`, `LakeStore.ts:185`; `SyncServer.ts:64-82` | the store ID | `CurrentWorkspace.storeId`, through a `storeId` option of `LakeStore.layer`; the sync route refuses any other |
| `BlobStore.ts:52,260`; `FolderWatch.ts:431-444` | `BLOB_DIR`; the "inside" check | Per workspace (above). Adding a folder: in the **default**, today's rule, plus a refusal of a folder that is inside or holds `<root>/workspaces/` or another workspace's blob store; in **another**, a refusal of a folder that is inside or holds `<root>`, any workspace's data directory or any blob store |
| `GraphRun.ts:142`, `GraphInbox.ts:227`; the search child's `KOS_GRAPH_DATA_DIR` that another line is adding to `Search.ts` | `GRAPH_DATA_DIR` | Per workspace through the config override. Instruction to whichever of the two changes lands second: `Search.ts` reads it through `Config` inside its layer, resolved as `GraphRun.ts:511` does, never from `process.env`, so a workspace's search opens only its own `graph.sqlite` |
| `GraphRun.ts:141,756` | `PORT` → the graph child's `--mcp` | `http://127.0.0.1:<PORT><base>/mcp` from `CurrentWorkspace.base`; `GraphInbox.ts:226` drops the unused read |
| `main.ts:51`, `LocalOnly.ts:25`, `WebApp.ts:23` | `PORT`, `ALLOWED_HOST`, `WEB_DIR` | Server-wide: one listener, one allowed name, one build |
| `Pipeline.ts:53`, `Search.ts:1122`, `GraphRun.ts:140` | `PIPELINE_DISABLED`, `SEARCH_DISABLED` | Server-wide: they apply to every workspace |
| `PipelineProcess.ts:728,905,948`, `Search.ts` deps `env`, `GraphRun.ts:751`, `GraphInbox.ts:565` | `process.env` as the children's source | `CurrentWorkspace.env`, through the existing `env` options. For the default it is `process.env`, unchanged. For another it is `process.env` without any `MEMORY_OS_*` name except the shared list, plus the entry's `settings` (new pure function, `apps/server/src/WorkspaceEnvironment.ts`) |
| Shared list (runtime paths, no money) | `MEMORY_OS_DOCLING_PYTHON`, `_TOKENIZER`, `_TIMEOUT_SECONDS`, `MEMORY_OS_LOCAL_DOCUMENT_PANDOC`, `MEMORY_OS_WHISPER_MODEL`, `MEMORY_OS_WHISPER_GPU`, `MEMORY_OS_HARNESS_NOTE_FORMAT` (an entry may set its own) | Shared; so are `TMPDIR` (the Python side makes uniquely named temporary folders; Docling's are in the instance), `HF_HUB_CACHE`, `SEARCH_EMBEDDING_MODEL`, `SEARCH_RERANKER_MODEL`, `PATH`, `HOME` and the key variables a models file names |
| Per workspace, from `settings` only for a non-default | `MEMORY_OS_DSH_PROFILE`, `MEMORY_OS_DSH_PILOT_CAP_USD`, `MEMORY_OS_DSH_OWNER_DIAGNOSTICS_DAYS`, `MEMORY_OS_MENTION_TYPES_FILE` | Without them the workspace's Harness describe ends `skipped / model_not_configured` and sends nothing |
| Default workspace only | Every other `MEMORY_OS_*`: `MEMORY_OS_RESTRICT_MODEL_ACCESS`, `_ALLOWED_*`, `_PAGE_*`, `_VISUAL_LANGUAGE`, `_T325_*`, `_FAULT` and the rest | Withheld from other workspaces: their models come from their own `models.toml` alone |
| — | `DSH_HOME` | Read by no server code and passed to no child; unchanged |
| `harness_worker.py:686-735` | The pilot's money charged | Per pipeline child, so per workspace, with no change |
| `Pipeline.ts:18,21`, `PipelineQueue.ts:167-168` | Diagnostics channels | Stay process-wide; every message published gains `workspace: <id>`; a subscriber that drives one workspace filters by it (today's drivers start the default alone and keep working) |
| `Pipeline.ts:192-193`, `Search.ts:563-564`, `GraphRun.ts:834-835` | Signal listeners, three per workspace and signal | Kept; the registry raises `process.setMaxListeners` by three per workspace, so 21 workspaces print no leak warning |
| `PipelineProcess.ts:32-37` | `pipelineTrace` to stderr | Shared stream; `workspace` on every line as above |
| adapter-node `livestore.shutdown.<storeId>` | A process-wide `BroadcastChannel` | Distinct per workspace because the store IDs are; a shared store ID would let one workspace's shutdown stop another's Lake |
| `GraphRun`/`GraphInbox` state (`Ref`, `Semaphore`), `Pipeline.ts:55-56`, `PipelineProcess.ts:626-698`, `Search.ts:493-503`, `McpServer` sessions | Per-layer mutable state | Per workspace by construction (built once per root memo map) |

### 4. Children and compute

- Each workspace has its own pipeline child (instance `<dir>/mdfy-pipeline`), search child (`<dir>/search`), graph runs and
  inbox sessions (`<dir>/graph`), each reading `<dir>/models.toml` (realpath, as today). They choose their own loopback ports
  (`--port 0`) and tokens, as today. They start at server start (all workspaces in parallel) and at creation; a workspace's
  child that exits is restarted by its own supervisor and no other workspace waits for it.
- **Memory.** Each search child loads its own embedder and reranker weights when local weights are configured, and each
  pipeline child its own Docling and Whisper runtimes when it uses them; nothing of these is shared in v1, so memory grows by
  that much per workspace. The live check measures the resident memory of each workspace's children and reports it. Sharing
  these runtimes (and the model server and Docker, which are already outside the server and shared) is the later step.
- **Spending** is the workspace's own: its `models.toml` sets its jobs and caps; the search answer's day total is kept in its
  own search instance; the Harness pilot's counter is its own pipeline process's, so the server-wide Harness ceiling is the sum
  of the workspaces' caps (N × cap when they are equal), each reset when its child restarts; a graph run reads its own check
  row. A new workspace has no `models.toml` and no settings: nothing of it leaves the machine until its owner puts them there.
- **A workspace's graph store** is set up as today's, against its own addresses: `kos-graph lake mark-test --url
  http://127.0.0.1:<PORT>/w/<id>/mcp --data <root>/workspaces/<id>/graph --new-empty-lake`, then `prepare` and `owner` with the
  same `--data` (the module uses the URL as given). `mark-test … --new-empty-lake` runs right after the workspace is created,
  before any folder or upload is added to it (`apps/graph/AGENTS.md`). `docs/install.md` and `docs/development.md` say so.

### 5. MCP

`/w/<id>/mcp` is that workspace's MCP server, with today's tools and instructions; `/mcp` is the default's. Every tool reads only
its own stack (Lake, blob store, pipeline view, search, inbox), so no tool of one workspace can name or reach another's
objects, files, notes, search hits or inbox entries. The graph child of a workspace writes into that workspace's Lake only,
through its address. The console search reaches a workspace with `--url http://127.0.0.1:<PORT>/w/<id>`
(`SearchCommand.ts:248,359`), which the docs say.

### 6. Logs

Besides the `workspace` field on every line: `WORKSPACE_STARTED` (`workspace`, `default`, `duration_ms`) once a workspace's
routes answer, `WORKSPACE_CREATED` (`workspace`, `operation_id`), `WORKSPACE_REFUSED` (`reason`), and
`WORKSPACE_NOT_FOUND` at importance 6 for a 404 (the raw segment is not logged, only its length). Names of workspaces are not
logged.

## Acceptance criteria

### AC-1 · An existing install is the default workspace with nothing moved

- **Verified by:** a copy of an existing data directory of invented data, with one watched folder inside `<root>` (outside
  `workspaces/`) and one outside it, started on the new server; a listing of the directory's top level (names and sizes) before
  and after; the unprefixed routes and `/mcp` as an agent.
- **Passes when:** no file of the copy is moved or renamed and no `workspaces.json` or `workspaces/` appears until a workspace
  is created; the object count over `/mcp` and the files, processing states and notes shown at `/` equal those of the old
  server on the same copy; both watched folders are still watched (a file added to each is recorded); the pipeline and search
  children's `STEP_ENVIRONMENT` names equal the old server's.
- **Trace:** `WORKSPACE_STARTED workspace=default default=true`; the pipeline's and search's start lines with `workspace=default`.

### AC-2 · The browser's existing copy of the default Lake keeps working without a new pull

- **Verified by:** a real browser profile that opened `/` on the old server; the server replaced; `/` reloaded.
- **Passes when:** the page goes to ready without the "receiving" state; the OPFS root lists the same single
  `livestore-01a16e58-66ad-76ae-9f6c-e03101e3b24b@…` directory; the sync WebSocket goes to `/sync`; an object made in the page
  reaches the server and an object made over `/mcp` reaches the page within 5 s.

### AC-3 · A workspace is created from the web app and from the route, and survives a restart

- **Verified by:** "New workspace…" in the switcher; `POST /workspaces` with `curl`; a restart; `GET /workspaces`.
- **Passes when:** each answers 201 with `id`, `address` and `mcp`; `<root>/workspaces/<id>/` exists with mode 700 and its own
  `sync.sqlite`, `lake/`, `mdfy-pipeline/` and `search/`; the registry lists the entry; after the restart both workspaces are
  listed, each with the objects it had; the page opened after creation is at `/w/<id>/` and its Lake is ready.
- **Trace:** `WORKSPACE_STARTED workspace=<id> default=false` once its stack is built, then `WORKSPACE_CREATED` once it is in the registry (corrected after the live check: a workspace is registered only after it has started).

### AC-4 · Bad addresses and requests are refused and write nothing

- **Verified by:** `curl` on the stand; the limit only in the route test, with the pipeline and search disabled.
- **Passes when:** `/w/nope/mcp`, `/w/%61/mcp` when `a` exists, `/w/../mcp`, `/w/Default/`, `/w/a%2Fb/` answer 404; with a
  foreign `Origin` or `Host`, both `/w/<existing>/mcp` and `/w/nope/mcp` answer 403; `POST /workspaces` with an empty, an
  81-character or a control-character name, or an ID of `default`, `w`, `-a`, `A`, `a/b` or 33 characters answers 400, a taken
  ID 409 `id_taken`, the 21st workspace (route test) 409 `workspace_limit`; after all of them the registry file and
  `<root>/workspaces/` are as before, byte for byte and entry for entry; a creation made to fail after its directory was made
  (route test) leaves no directory, no running child and the registry unchanged.
- **Trace:** `WORKSPACE_REFUSED reason=…` for each refused creation; `WORKSPACE_NOT_FOUND` for the 404s.

### AC-5 · The Lake of one workspace is not visible from another

- **Verified by:** over `/w/a/mcp`, `/w/b/mcp` and `/mcp`, an agent creates one object in each with a name unique to it, then
  lists and searches the objects in each; the web app at `/`, `/w/a/` and `/w/b/` in one browser, in three tabs open at once;
  a sync pull to `/w/b/sync` naming the store ID `workspace-a` (route test).
- **Passes when:** each workspace's MCP and pages show its own object and neither of the others'; the OPFS root holds
  `livestore-workspace-a@…` and `livestore-workspace-b@…` beside the default's; each tab's sync WebSocket goes to its own
  address; an object made in the tab of `a` appears over `/w/a/mcp` and not over `/w/b/mcp` or `/mcp`; the pull naming another
  store ID is refused and `b`'s `sync.sqlite` gains no store row; `/w/nope/` in the browser shows "no such workspace" and makes
  no OPFS directory.

### AC-6 · Files, notes and processing of one workspace are not visible from another

- **Verified by:** a file uploaded in `a` and a folder watched in `b`, each with an invented text file holding a word that is in
  no other file; the content ID and file ID of `a`'s file asked at `b`'s and the default's addresses; folder additions.
- **Passes when:** `/w/b/content/<a's content ID>` and `/content/<a's content ID>` answer 404; `POST /w/b/processing` for `a`'s
  version answers a state that is not ready and carries no note; `GET /w/b/notes/<a's content ID>` gives no note; `b`'s Library
  and MCP list no file of `a`; adding in `b` a folder inside `<root>` answers 400; adding in the default a folder inside
  `<root>/workspaces/` or inside `a`'s blob store answers 400, while a folder inside `<root>` outside those is still accepted.

### AC-7 · Search finds only the workspace's own notes

- **Verified by:** after both notes are ready, the word unique to `a`'s note searched over `/w/a/notes/search`,
  `/w/b/notes/search`, `/notes/search`, the MCP tool `search` of each, and the web app's search page of each.
- **Passes when:** at least one hit in `a`, 0 hits in `b` and in the default, by every way; `b`'s search status counts only
  `b`'s notes.

### AC-8 · The graph and the inbox of one workspace are not visible from another

- **Verified by:** `a`'s and `b`'s graph stores set up through `/w/a/mcp` and `/w/b/mcp` as in §4, right after each is created and before any file enters it; an invented proposed type
  seeded in `a` with `kos-graph inbox add --data <root>/workspaces/a/graph --by <who> --basis <why> --kind object_type --name
  <name> --definition <text>`; `GET /w/a/graph/inbox`, `GET /w/b/graph/inbox`, `GET /graph/inbox`; the inbox reading tools of
  each workspace's MCP; the Inbox page in each tab; the argument list of `b`'s graph child (a stub launch in `GraphRun.test.ts`).
- **Passes when:** the entry is listed in `a` and absent from `b` and the default by every way; `b`'s graph child gets `--data
  <root>/workspaces/b/graph` and `--mcp http://127.0.0.1:<PORT>/w/b/mcp`; `a`'s `graph/` holds the entry and `b`'s does not.

### AC-9 · Each workspace has its own children, started with the server

- **Verified by:** the process table and the logs after a start with the default and two workspaces; killing `a`'s pipeline
  worker.
- **Passes when:** there are three pipeline and three search children, each with its instance directory under its own
  workspace's directory; all three workspaces' children start with the server, with no request made; after `a`'s worker is
  killed, `a`'s supervisor restarts it while `b` and the default answer `/processing` with `ready` states throughout.
- **Trace:** `CHILD_EXIT` and `CHILD_RESTART_SCHEDULED` with `workspace=a` only.

### AC-10 · A non-default workspace's children get only the shared names and their own settings

- **Verified by:** unit tests of `WorkspaceEnvironment.ts`; in the live check, the `STEP_ENVIRONMENT` lines of `b`'s children
  with the server started with a Harness profile, a pilot cap, `MEMORY_OS_RESTRICT_MODEL_ACCESS`, a page model variable and a
  test `MEMORY_OS_FAULT` set.
- **Passes when:** `b`'s `serve` names hold none of `MEMORY_OS_DSH_PROFILE`, `MEMORY_OS_DSH_PILOT_CAP_USD`,
  `MEMORY_OS_RESTRICT_MODEL_ACCESS`, `MEMORY_OS_PAGE_*`, `MEMORY_OS_FAULT`, and do hold the shared names that are set; with
  `settings` giving `b` a profile and a cap, exactly those values are `b`'s; an entry with a profile and no cap fails the
  registry's validation; the default's names equal those of the server before the change; a `b` without settings describes a
  new note as `skipped / model_not_configured` with no request sent.

### AC-11 · Two workspaces are built as two separate stacks

- **Verified by:** a unit test that builds one workspace app's layers in an outer memo map, then builds a second workspace the
  way `main.ts` does, in two temporary root data directories, with the pipeline and search disabled.
- **Passes when:** the two `LakeStore`, `BlobStore`, `PipelineView`, `WatchedFolders` and `GraphRun` services are different
  instances with different directories, and the two Lakes have different store IDs.

### AC-12 · Every log line says which workspace it belongs to

- **Verified by:** the server's stderr during the live check; the route tests; the diagnostics-channel test.
- **Passes when:** every JSON line the server writes, relayed child lines included, has `workspace`; lines about `a`'s
  operations (its upload, its note, its search over MCP and over the route, its graph child, its inbox session) carry `a`; no
  line from a pipeline, search, graph or inbox block carries `-`; no line holds a workspace's name; every message on the four
  diagnostics channels carries `workspace`.

### AC-13 · A broken registry or a shared store stops the server before it listens

- **Verified by:** starts with a registry that has bad JSON, a duplicate ID, a settings name outside the list, a profile
  without a cap, a missing workspace directory; a start with `BLOB_DIR` and one with `GRAPH_DATA_DIR` inside
  `<root>/workspaces/`.
- **Passes when:** each exits non-zero before the port is open, with a message naming the problem; nothing in `<root>` changed.
- **Trace:** `WORKSPACES_INVALID reason=<code>`.

### AC-14 · The switcher lists, marks, switches and creates, and the pages work under the prefix

- **Verified by:** a real browser on the stand, at `/` and at `/w/a/library`, `/w/a/objects/<id>`, `/w/a/search`.
- **Passes when:** the sidebar's head names the current workspace; its menu lists the default and every created workspace with
  the current one marked and each MCP address; choosing another loads its address and its own Library; a reload keeps the
  workspace; under `/w/a/` the breadcrumb, the section headers and the scroll reset are the same as on the same pages at `/`;
  with the page at `/w/a/`, the network log shows no request to an unprefixed path of the workspace routes of §2.

### AC-15 · The live check, on one server with two invented workspaces and the default

- **Verified by:** an independent Verifier on a stand started from `.claude/launch.json`, on a copy of an invented data
  directory as the default, with workspace `a` holding the invented files of the persona Dauren Alzhanov and workspace `b` those
  of a second invented persona; no paid model call (conversion only, search by words, objects over MCP, inbox entries by the
  graph command line).
- **Passes when:** AC-1 to AC-10, AC-12 and AC-14 hold on that stand as described, in Chrome, with the scenario and its results
  recorded in the task; a search for each persona's name finds it only in its own workspace; the resident memory of each
  workspace's children is reported.

## Scope of change

**May change.**

- `apps/server/src`: new `Workspace.ts`, `Workspaces.ts` (registry, validation, dispatcher, routes) and
  `WorkspaceEnvironment.ts`, with their tests; `main.ts` (construction); `GraphRun.ts` (the `--mcp` address);
  `GraphInbox.ts` (the unused `PORT` read removed); `Pipeline.ts`, `PipelineProcess.ts`, `Search.ts`, `GraphRun.ts` and
  `GraphInbox.ts` only to pass `CurrentWorkspace.env` through their existing `env` options and the workspace ID into their trace
  closures and relays; `PipelineQueue.ts`, `UploadNames.ts` and `PipelineViewLive.ts` only to take `workspace` in their
  constructors' options for their trace calls; `PipelineProcess.ts:32-37` (the `workspace` field); `Pipeline.ts` and
  `PipelineQueue.ts` (the field on channel messages); `FolderWatch.ts` (the "inside" lists); `ServerLake.ts` and `SyncServer.ts` (the store ID).
- `packages/lake/src/LakeStore.ts`: `storeId` and `syncPayload` options (defaults `firstSpaceId` and none) and the
  `workspaceStoreId` export.
- `apps/web`: new `src/workspace.ts`; `index.tsx`/`App.tsx` (router base, the "no such workspace" page); `src/lake/runtime.ts`
  (store ID, sync payload) and `src/lake/worker.ts` (sync URL from the payload); `src/paths.ts` and `Layout.tsx` (paths read
  through `pathInWorkspace`); each module that calls the server, only to go through `api`; a new switcher component;
  `vite.config.ts` (proxy keys).
- Docs: `docs/architecture.md` ("Workspaces"), `docs/model.md` ("Workspace": several per server, one owner each),
  `docs/development.md`, `docs/install.md` and `docs/deployment.md` (the registry, settings by hand, a workspace's graph store,
  the MCP and console addresses), `docs/mcp-schema.md` (the address), `apps/web/public/llms.txt` (the address of a workspace's MCP).

**Must not change.** Search ranking, fusion and the answer (`apps/search` internals, `apps/server/src/McpAnswer.ts`,
`McpSearch.ts`), the graph's extraction, its store's schema and the inbox logic (`apps/graph`), the pipeline's Python
(`apps/mdfy-pipeline/src`), the Lake's events and operations, the MCP tools' names, schemas and answers, the sync protocol.
`apps/search`, `apps/graph`, `apps/mdfy-pipeline/src`, `McpSearch.ts` and `McpAnswer.ts` are not touched at all.

**Keeps working.** Every unprefixed URL and the default's browser copy (AC-1, AC-2); `pnpm check`, `pnpm test`, the pipeline's
recorded scenarios that subscribe to the diagnostics channels; the console search at the default without `--url`.

## Slices

1. **Registry and identity** (no behaviour visible yet): `Workspaces.ts` registry read, validation, atomic write and creation
   on disk; `workspaceStoreId`, `storeId` and `syncPayload` in `packages/lake`; `WorkspaceEnvironment.ts`. Unit tests (AC-4's
   validation, AC-10's function, AC-13's reasons).
2. **One process, many stacks**: `Workspace.ts`, the construction in `main.ts` with root memo maps, config overrides and
   `CurrentWorkspace.env` passed to the four launchers (so no workspace created from here on can spend on the server's
   settings), the dispatcher with its context and logger, `POST`/`GET /workspaces`, the store ID in `ServerLake` and
   `SyncServer`, the "inside" lists, the `--mcp` address. Route tests in `Workspaces.test.ts` and `GraphRun.test.ts` (AC-4,
   AC-5 and AC-6 over MCP and HTTP, AC-8's arguments, AC-11, `/w/<id>/sync` over a WebSocket).
3. **Logs**: the `workspace` field in `pipelineTrace` from the fiber and from the layers' closures, the channels, the listener
   limit. Tests with the fake children (`SearchFake.ts`, `GraphInboxFake.ts`, the pipeline test doubles) for AC-9's separation
   and AC-12.
4. **The web app**: `workspace.ts`, router base, `pathInWorkspace` in `paths.ts`/`Layout.tsx`, `api`, store ID and sync
   payload, the "no such workspace" page, the switcher, the proxy. Unit tests of the path parsing, `pathInWorkspace` and `api`
   in `apps/web/src/workspace.test.ts`; AC-2 and AC-14 in a browser.
5. **Docs and the live check** (AC-15), by a Verifier who did not build it.

## A notice for the app's author

Knowledge OS can now hold several workspaces in one server: each is today's whole stack (Lake, sync history, blob store, folder
watch, pipeline, search, graph) built separately on its own data directory and served under `/w/<id>/`, while today's data
directory is the default workspace at the unprefixed addresses, unchanged. The Lake's store ID is no longer always
`firstSpaceId`: the default keeps it and another workspace has `workspace-<id>`, so code that assumes one store per server or
one `DATA_DIR`, or that calls the server or reads the page's path in the web app, should go through `CurrentWorkspace`, `api`
and `pathInWorkspace` instead.

## Open questions

- [non-blocking] Owner: does a new workspace inherit no spending settings (recommended: it sends nothing until its own
  `models.toml` and `settings` say so) or the server's Harness profile and cap?
- [non-blocking] Owner: is a server-wide Harness ceiling needed above the workspaces' own caps? Recommended for v1: no, per
  workspace caps only, which makes the server's ceiling the sum of the caps (N × cap when equal).
- [non-blocking] Owner: are workspace IDs typed by the person or always generated (recommended: optional, generated when
  absent)? Is a limit of 20 right for v1?
- [non-blocking] Other workspaces' directories are under `<root>/workspaces/`, inside the default's data directory, so a backup
  of the default holds them; a variable to put them elsewhere is left for the shared-server step.
- [non-blocking] That `request.modify` keeps a WebSocket upgrade under the dispatcher is read from the router's own use of it
  (`HttpRouter.ts`, `sliceRequestUrl`), not yet run; slice 2's test of `/w/<id>/sync` settles it.
