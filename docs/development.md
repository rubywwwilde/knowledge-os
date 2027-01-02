# Development

How to run Knowledge OS on your machine. You need Node 24 or later and pnpm (the version is in `package.json`). Run `pnpm install` once after cloning. How the code is put together is in [architecture.md](architecture.md).

## Start and restart

```sh
pnpm dev     # the server on http://127.0.0.1:8100 and the web app on http://localhost:5173
pnpm start   # only the server, which does not restart when a source file changes
```

`pnpm dev` restarts the server when a server file changes. To restart it by hand, stop it with Ctrl+C and run the command again.

Use `pnpm dev` while you change the app. To try the built app without Vite, as the installed copy runs it ([deployment.md](deployment.md)), build it and name the build in `WEB_DIR`. The path has to be absolute, because `pnpm start` runs in `apps/server`:

```sh
pnpm build
WEB_DIR=$PWD/apps/web/dist pnpm start   # the web app, sync and MCP on http://127.0.0.1:8100
```

Without `WEB_DIR` the server serves no pages. With it, the server looks up every path other than its own (`/sync`, `/mcp`, `/workspaces`, `/w/<id>/...`, `/content`, `/folders`, `/files`, `/processing`, `/notes`, `/graph`, `/configuration` and `/access`, listed in full in [deployment.md](deployment.md#what-runs)) in the build. A missing path without a file extension, such as `/types/x`, is a page of the app and gets `index.html`, but only when the request accepts HTML, as a browser's does. A plain `curl` gets 404. Any other missing file gets 404 too (`apps/server/src/WebApp.ts`). The server refuses to start when `WEB_DIR` holds no `index.html` file.

Open the web app at http://localhost:5173 with `pnpm dev`, or at http://127.0.0.1:8100 with `WEB_DIR`. The web app keeps the Knowledge Lake in the browser and syncs it through the server (see Data).

The server listens on `127.0.0.1` only. It asks nobody who they are until the owner turns on access keys on the Models page ([operations.md](operations.md#access-keys)). `PORT` changes the port.

A web page open in your browser can still send requests to `127.0.0.1`, so the server also refuses (HTTP 403) every request addressed to a host name other than `localhost`, `127.0.0.1` or `[::1]`, and every request from a web page on another host. This blocks other sites and DNS rebinding (a site pointing its own domain at `127.0.0.1`). The rule is in `apps/server/src/LocalOnly.ts`.

## The pipeline

The server starts the Python pipeline in `apps/mdfy-pipeline` with itself, under `pnpm dev` and `pnpm start`, and hands it every file a watched folder gets. What it needs on the machine:

- `uv` on the server's `PATH`. The server runs `uv sync --locked` in the module before every start of the pipeline, so the first start installs the module's environment, which takes minutes, and a later one only checks it. `uv` installs Python 3.14 when the machine has none.
- For audio and video, `ffmpeg` and `ffprobe` on the `PATH`, and the Whisper large-v3-turbo weights, named by the weights path of the `recognize_speech` provider in `models.toml` (or, with no file, by `MEMORY_OS_WHISPER_MODEL`) with an absolute path.
- Optionally models, in one file: `<DATA_DIR>/models.toml`, copied from [`models.example.toml`](models.example.toml) and edited. It names which model does which job (`read_pages`, `harness_generate`, `harness_review`, `recognize_speech`, `embed`, `rerank`, `answer`, `extract_graph`, `extract_graph_harness`; `JOBS` in `apps/mdfy-pipeline/src/memory_os/model_config.py`), which provider each one goes to (`local` on this machine, or `cloud`), where each provider's key is kept (an environment variable, a mode-600 file or the macOS Keychain; never the key itself), and what may leave the machine (`[[egress]]` rules), and each chat job may carry extra request parameters from a closed set (`reasoning`, `reasoning_effort`, `provider`, `chat_template_kwargs`, `temperature`) for a model that needs one. [`models.example.toml`](models.example.toml) shows each job with its comments. The file must be a regular file owned by you and not writable by group or others. The server passes its path to the pipeline as `KOS_MODELS_CONFIG`; `uv run --locked memory-os config check --config <DATA_DIR>/models.toml` in `apps/mdfy-pipeline` says which model does each job and what leaves the machine, and prints every reason a file is refused. With no file, the variables for pictures and recognition work as before: `MEMORY_OS_PAGE_MODEL` and `MEMORY_OS_PAGE_ENDPOINT`, `MEMORY_OS_VISUAL_LANGUAGE`, `MEMORY_OS_WHISPER_MODEL`, `MEMORY_OS_WHISPER_GPU` and `OPENAI_API_KEY` for an `https` endpoint. With a file, `MEMORY_OS_PAGE_*`, `MEMORY_OS_VISUAL_LANGUAGE`, `MEMORY_OS_WHISPER_MODEL` and `MEMORY_OS_WHISPER_GPU` override one job each (an endpoint override must equal a declared provider's address and is judged by the file's rules), `SEARCH_EMBEDDING_MODEL` and `SEARCH_RERANKER_MODEL` replace a local search runtime's weights, and the older restricted-mode variables are refused. The retired variables of the earlier Enrich do nothing: `MEMORY_OS_TEXT_MODEL` and `MEMORY_OS_TEXT_ENDPOINT` are ignored with or without a file, and `MEMORY_OS_SPEECH_TEXT_*` and `MEMORY_OS_DIRECT_TERRA_SUMMARY` are ignored without a file and refuse the start beside one (`legacy_variable_with_file`); each ignored one is logged with `reason=job_retired`. The module's [AGENTS.md](../apps/mdfy-pipeline/AGENTS.md) says what each one does. A description needs the file's two Harness jobs and the Harness on the machine (next item); with no file and no variable, everything stays on the machine and the notes carry no description.
- For descriptions, the Harness: `MEMORY_OS_DSH_PROFILE` (`synthetic` or `owner`, equal to the models file's layer; and `MEMORY_OS_DSH_PILOT_CAP_USD`, a UTC day's ceiling under `owner` (its count is kept in `mdfy-pipeline/spending.json` over a restart) and the process's under `synthetic`, required under both; the pictures that a cloud page model reads count toward it too), a local Docker whose `docker` command is on the server's `PATH`, and the pinned `linux/arm64` image ([deployment.md](deployment.md#the-harness)). Without the profile every note is converted and its description ends `skipped / model_not_configured` with nothing sent.
- For local HTML, HTM and EPUB files, set `MEMORY_OS_LOCAL_DOCUMENT_PANDOC` to the absolute path of an installed Pandoc executable. The app accepts these names through Upload file and watched folders. It reads eligible embedded pictures from the original HTML or EPUB bytes.
- For the Docling route, the default conversion of PDF, DOCX, PPTX, XLSX, CSV and TSV, HTML, EPUB and pictures: `MEMORY_OS_DOCLING_PYTHON`, the absolute path of the Docling runtime's interpreter, and `MEMORY_OS_DOCLING_TOKENIZER`, the absolute path of its tokenizer file, with the model weights in `~/.cache/huggingface/hub` ([install.md](install.md), "The Docling runtime"). Without `MEMORY_OS_DSH_PROFILE`, the earlier reader converts the file when the route is unset or unavailable, or when Docling holds the file, fails or times out (`DOCLING_FALLBACK`). With the profile, such a file fails instead: `UNIT_FAILED reason=docling_unavailable` when the route is unset or unavailable, `docling_held`, `docling_failed`, `docling_timeout` or `docling_unavailable` with `docling_reason` after an attempt. A page-limited item and the kinds Docling does not take (TXT, Markdown, media) keep the earlier readers either way. Only a file Docling converted gets a description. `MEMORY_OS_DOCLING_ALLOWED_SHA256` of the earlier trial is retired and ignored (`DOCLING_SETTING_RETIRED`).
- For the Granite runtime, which reads scanned pages and photographed pages in place of the OCR text (optional, Apple Silicon and macOS 14 or later): `MEMORY_OS_GRANITE_PYTHON`, the absolute path of the Granite runtime's interpreter, and `MEMORY_OS_GRANITE_WEIGHTS`, the absolute path of its weights folder ([install.md](install.md), "The Granite runtime"). Both or neither; without them the route is off and every page keeps its OCR text. The worker tests in `apps/mdfy-pipeline` (`tests/test_granite_child.py`, and the worker cases of `tests/test_granite_route.py` and `tests/test_docling_one_reading.py`) run only when both are set, and skip otherwise.

Without one of these the server still starts, and folders still register: a file appears in the web app at once, because the folder watch never waits for the pipeline. Conversion waits. The server starts the pipeline again after 1 second, then 2, 4 and so on up to a minute, and its log says why each start failed (`STARTUP_FAILED`, with a reason such as `environment_sync_failed`, `startup_timeout`, `invalid_model_config` (the models file is refused: `MODEL_CONFIG_REFUSED` lines say why; a missing key alone does not refuse it) or `model_config_check_failed`). Once the pipeline runs, the server finds every current version in the watched folders, asks the pipeline about each one, and gives it what it lacks (`RECONCILED` in the log). A restart of the server does the same. So the first start after an upgrade to this version converts every current file of every watched folder that the pipeline has not converted yet, and takes in every file uploaded in the web app earlier whose kind it reads, and under the Harness profile the text of those files goes to the Harness jobs' provider, if the file's rules allow it. Files uploaded from now on are handed over when they arrive, and found again at every start of the pipeline. A `STARTUP_FAILED` for a failed sync also carries `detail`, the last line of what `uv sync` said, with paths and long tokens removed.

Each step of a start gets its own environment, built from the server's, not the whole of it: every step gets the base (`PATH`, `HOME`, `USER`, `LOGNAME`, `TMPDIR`, `LANG`, `LC_ALL`, `LC_CTYPE`). Only `uv sync --locked` also gets uv's own `UV_*` settings, except names holding `PASSWORD` or `TOKEN`, `UV_PUBLISH_*`, `UV_ENV_FILE` and `UV_PROJECT_ENVIRONMENT`, so each module installs into its own `.venv`; it adds the proxy and certificate variables, and gets no model key or `MEMORY_OS_*` setting. A credential written into an index or proxy URL reaches the sync alone, and private-index credentials are not supported. The steps that run the module (`uv run --locked --no-sync --no-env-file …`) get no `UV_*` at all and never read an env file, so they use uv's default cache under `HOME` (or the `cache-dir` of the user's own uv config), which must be writable: where it cannot be created while the sync has a cache of its own (`UV_CACHE_DIR`, or none with `UV_NO_CACHE`), the step that reads the models file exits 2 and the start reads `invalid_model_config`; the log shows `CONFIG_CHECK_EXIT exit_code=2` without uv's reason, so look at the cache before the models file. Where the sync uses the same default cache, it fails first, as `ENVIRONMENT_SYNC_EXIT` with uv's reason. The migration gets the base only; the step that reads the models file (`memory-os config check --json --defer-env-keys`, limit 60 seconds, before the migration) gets `KOS_MODELS_CONFIG` and every `MEMORY_OS_*` that is set; the service gets those, its token, `HF_HUB_CACHE` and exactly the variables the file's `env` key references name (the check lists them). The log has a `STEP_ENVIRONMENT` line per step with the names, never a value. If a named variable isn't set in the server's environment the start is refused (`MODEL_CONFIG_REFUSED reason=key_missing variable=NAME`, then `invalid_model_config`); the supervisor tries again with the usual wait, so a corrected file or environment is taken without restarting the app. The pipeline's own refusals (`serve` exit status 6) read the same way.

`PIPELINE_DISABLED=true` starts no pipeline (no service, no `uv`, no restarts) and the pipeline then reads as down with the reason `disabled`. When a workspace has a store, the server still brings it to this release's schema once, at its start, with the installed interpreter (`MIGRATE_STARTED`, then `MIGRATED`, or `MIGRATE_EXIT` with the reason; the server goes on either way). Without a store it makes none; the value is read as `true`, `yes`, `on`, `1` or `y` for on and `false`, `no`, `off`, `0` or `n` for off, in lower case, and any other spelling (such as `TRUE`) stops the server at its start; and the web app's end-to-end tests set it for every server they start unless a test says `test.use({ pipeline: true })`.

`SEARCH_DISABLED=true` starts no search module (no child, no `uv`, no restarts) and `search` then answers that it is down with the reason `disabled`; it is read as `PIPELINE_DISABLED` is. The module is `apps/search`, a second Python environment started the same way (`uv sync --locked`, then `kos-search prepare`, then `kos-search serve`; its three `uv run` commands, with `kos-search capabilities`, carry `--no-env-file` and get no `UV_*`, like the pipeline's), whose first sync downloads torch. The module's two jobs and its key come from the instance's `models.toml` in the data directory (the same file the pipeline reads; the server passes its path to the search child as `KOS_MODELS_CONFIG` and reads nothing of it), through the pipeline's `model_config.py`, which the child loads from beside its own package: see `docs/models.example.toml` and `apps/search/docs/child-interface.md`. Two variables of the server's own environment override the local weights, each passed to the search child unchanged and only when set and not empty, and to no other process (the pipeline's worker gets none of the `SEARCH_*` names): `SEARCH_EMBEDDING_MODEL` (the absolute path of a local sentence-transformers folder of the multilingual model BGE-M3, the local embedding provider) and `SEARCH_RERANKER_MODEL`. `SEARCH_EMBED_JOB`, `SEARCH_RERANK_JOB`, `SEARCH_KEY_FILE` and `SEARCH_KEY_NAME` are retired: nothing reads them, and the server's log names each one still set (`SEARCH_VARIABLE_RETIRED`, never a value). The server never reads the key file or the key; only the module does, and neither the key, the file's path nor the name is logged. With no file and no override, search answers by words and exact terms only (`engines.vectors` and `engines.reranker` are `not_configured`). A cloud job sends text (notes and queries) to its provider: declare one only on an instance of invented data. The module's child never gets the server's other settings: only `PATH`, `HOME`, its token, the models file's path, the variables above that are set and the offline flags. The module's tests are `uv run --locked pytest` in `apps/search` (no CI job runs them; its contract test loads the real `model_config.py`, so run it after a change to that module's search functions). The index is `<DATA_DIR>/search/index.sqlite3`; it is derived, so deleting that directory while the server is stopped rebuilds it from the pipeline's notes and the Lake. Most of the server's tests of this module run it against a fake child (`Search.test.ts`, `SearchFake.ts`); those that start the real one need its Python environment installed, never the weights. A stand for the acceptance of search starts the server with `node --import apps/mdfy-pipeline/scenarios/search_stand_preload.mjs src/main.ts`: the preload (test-only, no port) takes `reprocess` commands as JSON files from the directory named by `KOS_SEARCH_STAND_COMMANDS` and writes each answer beside the command.

`GRAPH_DATA_DIR` names the graph module's store for the "Update graph" button (an absolute path; unset, the store is `<DATA_DIR>/graph`, and until it is set up the button reads as not set up, `graph_not_set_up`). The button runs `kos-graph process` once with the pipeline's Python environment as it is (`uv run --locked --no-sync`: the pipeline's start has synced it, and the button is offered only while the pipeline is ready), and is offered only when the instance's `models.toml` declares and enables the `extract_graph` job with its key referenced by a file or the Keychain (not by a variable), a rule lets notes go to its model, and the store was set up with `prepare`, `owner` and `lake mark-test --with-files` as described in [the graph module's commands](../apps/graph/AGENTS.md#commands). For the first graph in a workspace with user types, the operator can choose `--with-files --separate-user-types` in [First start, step 2](install.md#first-start-in-order). The server's tests use a stub command (`src/fixtures/graph-stub.mjs`) and recorded module lines (`src/fixtures/graph-runs.jsonl`, made by `apps/graph/tests/test_graph_run_lines.py` with `KOS_GRAPH_SAMPLE_OUT` set), so they need neither `uv` nor a model. With `app_spend_cap` (USD, above 0 and at most 1.00) on the models file's job `extract_graph_harness` the button runs the module's Harness route instead (SPEC-089 Amendment 1): it needs Docker and the pinned image on the server's machine, with the `docker` command on the server's `PATH` (without it the run ends `harness_runtime_unavailable` before any request), the Harness job's key referenced by a file or the Keychain, and an instance whose layer is `synthetic` or `owner`; the server passes `DOCKER_HOST` and `DOCKER_CONTEXT` to the run when it has them, and the page shows "Route: Harness, spend cap …" under the button. The run reads every note and sends its text to the job's provider.

The web app shows the pipeline's work: a folder's page and `#file`'s table have a "Processing" column, the first after the name, with each file's state, and a file's page shows the note of the version it shows. Both are read from the pipeline through the server, so they need the server and a running pipeline. While the pipeline is starting or not running, the rows say so; a finished row keeps its last state while the worker is unavailable. The page asks about the rows it draws that are not finished, never twice within a second: every 2 seconds while something moves, every 10 seconds while the pipeline is not running or a state may still change (a file outside a watched folder, bytes the server can't read now). When one row gains a note, the page also checks rows previously skipped as unsupported for the same bytes. Polling stops when no visible row needs a check or when the tab is hidden.

## Other devices

To use the development web app on another device, such as an iPhone, the Mac shares it through Tailscale Serve: a private `https` address that only devices signed in to your Tailscale account can reach. Safari keeps the Lake on the device only for an `https` address, so plain `http://192.168.…` would leave the iPhone with a copy in memory.

1. Sign in to Tailscale on the Mac and on the iPhone, with the same account.
2. On the Mac, run `tailscale serve --bg http://localhost:5173`. It prints the address, such as `https://mac-name.tail1234.ts.net`. `tailscale serve status` shows it again.
3. Start Knowledge OS with that name, without `https://`, in `ALLOWED_HOST`:

   ```sh
   ALLOWED_HOST=mac-name.tail1234.ts.net pnpm dev
   ```

4. Open the address on the iPhone.

The server still listens on `127.0.0.1` only: Tailscale passes the requests to Vite on the Mac, and Vite passes the server's own paths on to it (`/sync`, `/mcp`, `/content`, `/folders`, `/files`, `/processing`, `/notes`, `/graph`, `/configuration` and `/access`; `apps/web/vite.config.ts`; what each one does is in [deployment.md](deployment.md#what-runs)). `ALLOWED_HOST` makes the server and Vite accept requests for that one name (`apps/server/src/LocalOnly.ts`). Unless access keys are on, there is no sign-in, so every device that reaches the address can read and change everything. With keys on, a device without the owner's key gets the page and a sign-in form, and nothing of the library. `tailscale serve reset` stops sharing.

The device has to be online to open the app, because nothing keeps the page for offline use yet. Once it is open, it works offline and sends its changes when it is back online.

## Data

Knowledge OS runs on LiveStore (MAR-117): every device keeps the history of changes and builds its tables from it. The browsers and the server each keep a copy of the one Knowledge Lake and sync it through the server.

**The web app** runs `packages/lake` in the browser. LiveStore keeps the history and the tables in the browser's private file system (OPFS) for the page's origin, so `http://localhost:5173` has its own copy of the Lake, and every tab of it shares that copy. Clearing the site's data in the browser (Chrome: DevTools › Application › Storage › Clear site data) deletes this copy, with any changes it hasn't sent yet. A private window keeps the copy in memory only, and the app says so on every page.

**Sync.** Every browser syncs its copy through the server's sync endpoint, `ws://127.0.0.1:8100/sync`. The browser connects to `/sync` on the web app's own address. With `pnpm dev`, Vite passes the connection on to the server at `PORT` (`apps/web/vite.config.ts`). With `WEB_DIR`, that address is the server's own. A change shows in the browser at once and is sent when the server can be reached: with the server stopped, the web app works as before, and the changes go out once it runs again. LiveStore's client retries after 1 second, then 2, 4 and so on up to 30 seconds, so a reconnect can take that long.

The server keeps the history of every store in `sync.sqlite` in the data directory, in the order the events reached it (`apps/server/src/SyncHistory.ts`). To try sync with two separate copies, open the web app in two browser profiles, or in a normal and a private window. Deleting `sync.sqlite` gives the server a new, empty history: LiveStore then shuts down the Lake in every browser that synced with the old one, without deleting that browser's copy, and the browser's site data has to be cleared before it syncs again. A copied `sync.sqlite` (the data folder restored from a backup, or moved to another disk) is a new history in the same way: the server notices that the file is not the one it was last opened from, gives each store a new backend ID, and logs `SYNC_BACKEND_ID_NEW` with `reason=file_copied`. A device that is past the server's last event is refused the same way, as another history (`SYNC_REFUSED reason=beyond_head`).

**The server's copy.** The server is one more device: it keeps its own copy of the Lake on disk, in `lake/` in the data directory, and MCP works on that copy (`apps/server/src/ServerLake.ts`). The copy runs in the server process and syncs with the history directly, without a WebSocket. When the server starts, the copy first pulls everything the browsers sent while it was stopped, and only then does the server take requests. The copy sits in a directory named after the history's backend ID, so after `sync.sqlite` is deleted the copy starts afresh from the new history, and the old copy is deleted. When the data folder was copied as a whole, the copy comes along: its directory is renamed to the new ID (`SERVER_LAKE_READY from=carried`). Without `lake/`, the copy is rebuilt by replaying the history, and until it holds all of it the server does not answer; the log shows `SERVER_LAKE_SYNCING` every 10 seconds. Measured on an invented Lake of 100 notes (327 events), a full replay took 155 ms, about 2,100 events a second, and a carried or kept copy about 30 ms. A copy that does not hold the history when it boots stops the start (`SERVER_LAKE_NOT_CAUGHT_UP`). That copy is removed, and it is rebuilt at the next start.

The data directory is `data/` at the repository root, which is gitignored. `DATA_DIR` sets another one; the server creates it on first start.

```sh
DATA_DIR=/tmp/demo-a pnpm dev
```

**Files.** The server watches the folders added in the web app: open `#folder` in the sidebar and press "Add folder" ([model.md](model.md), "Folder watch"). The bytes go to `blobs/` in the data directory, or to `BLOB_DIR`. Neither the data directory nor the blob store can be inside a watched folder: with the default data directory, `data/` in the repository, that rules out the repository and every folder above it. On a Mac, with both on one APFS volume, a file is taken in as a clone, which takes no room; elsewhere, as on Linux's ext4, it is a full copy, and the server's output says so once ([architecture.md](architecture.md), "Blob store").

```sh
mkdir -p /tmp/demo-files && echo "# Notes" > /tmp/demo-files/notes.md
DATA_DIR=/tmp/demo-a pnpm dev
```

Then add `/tmp/demo-files` in the web app. A new, empty data directory takes no first folder while the pipeline is on until its owner and graph are set up ([install.md](install.md), "First start, in order", step 2); with `PIPELINE_DISABLED=true` it does. The server's output says what each pass found, and the file is under `#file` in the web app, in the folder under `#folder`. The data directory also holds `watched-folders.json`, the server's list of which folder on the disk each folder of the Lake is ([deployment.md](deployment.md), "The watched folders"), and which of them it was asked to watch. It holds `watched-files.sqlite` too, how each file looked when the server last read it ([architecture.md](architecture.md), "Watched files"): that one can be deleted, and the server then reads every file once. `upload-names.sqlite` holds the name each uploaded file came with, which decides whether the pipeline reads it: do not delete it, or past uploads follow their current names. The first worker start after an upgrade converts every past upload the pipeline has not converted, by its current name, and, under the Harness profile, sends its text to the Harness jobs' provider when a rule allows it. Deleting the data directory deletes the list and the blob store in it too: after the next start the server watches nothing, and a folder added again is recorded as new, with every file.

To reset the server's data, stop the server and delete the data directory (`rm -r data`). The next start creates an empty sync history and an empty copy of the Lake; clear the site data of every browser that synced, as above.

An older data directory may still hold `knowledge-os.sqlite`, the database of the model before LiveStore. Nothing reads it any more, and it can be deleted.

## Several workspaces

A server holds the default workspace and any others made in the app ("New workspace…" in the sidebar's head) or with `POST /workspaces` (`{"name": "...", "id": "..."?}`). Another workspace lives in `<data directory>/workspaces/<id>/`; the registry is `<data directory>/workspaces.json`. Its addresses are the default's with the prefix `/w/<id>`: `/w/<id>/mcp` for MCP, `/w/<id>/sync` for sync, and `/w/<id>/` for the page: on the server's port (`http://127.0.0.1:8100/w/<id>/`) only with `WEB_DIR`, and under `pnpm dev` on Vite's (`http://localhost:5173/w/<id>/`). A browser asking for the page of an ID the server does not list gets the web app's "no such workspace" page with status 404; any other caller gets a JSON 404. `pnpm dev` passes `/workspaces` and the routes under `/w/<id>/` to the server, and leaves the pages to Vite (`apps/web/vite.config.ts`).

A check of a workspace other than the default uses its own addresses: a check at `/` or `/mcp` is a check of the default only. Each workspace has its own graph store, set up after it is created ([install.md](install.md), "First start, in order"), and its own children, which the server starts with it. `PIPELINE_DISABLED` and `SEARCH_DISABLED` apply to every workspace. The server's tests and the module's scenario drivers start the default alone.

## Connect Claude Code

The MCP server is at `http://127.0.0.1:8100/mcp` while the server runs; a workspace other than the default has its own at `http://127.0.0.1:8100/w/<id>/mcp`, and an agent connects to one. With `pnpm dev`, Vite passes `/mcp` on as well, so the web app's address carries it too, as on an installed copy: `http://localhost:5173/mcp`. Add it to Claude Code once:

```sh
claude mcp add --transport http knowledge-os http://127.0.0.1:8100/mcp
```

Then start the server and, in Claude Code, ask for example "create the type books with an Author property for people, and add Dune by Frank Herbert" or "list my books". `claude mcp list` shows whether Claude Code can reach the server.

When access keys are on, an agent needs a key of its own for one workspace. Make it on the Models page (**New key…**); the page shows the address, the header `Authorization: Bearer kos_agent_…` and a ready `claude mcp add` line with `--header "Authorization: Bearer kos_agent_…"`. Use `127.0.0.1` in the address, also when the page was opened as `localhost`. If the agent was connected before, remove that connection first. The agent keeps the key in its own settings: do not put it into a file that you share. A key opens one workspace's MCP address and its `/content/<id>` bytes, and nothing else; taking it away stops it at its next request, without a restart. A graph run started by the app or by `graph_setup` gets a key of its own and needs no help.

The MCP endpoint refuses every request that carries an `Origin` header (HTTP 403). Browsers always send one, command-line clients such as Claude Code don't, so a web page can't call the tools.

The page has a line for agents, hidden from people, that points to `/mcp` and to `/llms.txt` (`apps/web/public/llms.txt`), which says how to connect. Claude Code, fetching the address with its shell, followed these to the endpoint in the runs tested for MAR-155; other clients' fetch tools are not checked. Claude Code's WebFetch switches `http://` to `https://`, so it can't reach a plain-HTTP development address. When it connects, the server sends it `instructions`, an overview of how the tools fit together, and Claude Code passes them to the model.

MCP works on the server's copy of the Lake, so an agent's change shows in every open web app, and a change made in a browser shows in the agent's next read. Every event an agent commits records the channel `mcp`, the client name that Claude Code reports (with access keys on, the name of the agent's key instead), and the owner as the person it acted for.

The tools, their inputs and results, refusals and retry rules are in [mcp-schema.md](mcp-schema.md).

## Search by hand

With the server running, ask the notes a question from the repository root:

```
pnpm --silent run search "when must the supplier deliver"
node apps/server/src/SearchCommand.ts "when must the supplier deliver"
```

The two lines do the same. Use `--silent` with pnpm, so that pnpm does not print its own command line (which holds the question) to stderr and a line such as "[ELIFECYCLE] Command failed with exit code N." to stdout when the console exits non-zero; the exit code is the console's either way. Never `pnpm search`: pnpm has a command of that name, which searches its package registry, and a built-in command wins over a script, so your question would go to the registry. A script is reached only as `pnpm run search`.

The console asks over MCP as an agent does, at `http://127.0.0.1:<PORT>` (`PORT` as the server reads it, else 8100) or at `--url`; a workspace other than the default is reached with `--url http://127.0.0.1:<PORT>/w/<id>`. It prints, for each note found, the file's name and the best passages with their place, and the `read_note` arguments that open the note at the passage. Options: `--limit N`, `--units N` (passages per note), `--all` (earlier versions too), repeatable `--kind`, `--doc-type`, `--person`, `--org`, `--place`, `--tag`, `--file` (a file ID) and `--content` (a content ID); `--json` prints the answer as JSON and nothing else; `--log` writes the console's own events to stderr. Once access keys are on, `--key-file <path>` names the file that holds the key: the owner's, or an agent's of that workspace. A question that starts with `--` is given after a lone `--` (`node apps/server/src/SearchCommand.ts -- --all`); a value that starts with `--` is read as an option left without its value. In the human output, control and escape characters in a note's text, a file's name and a message are removed before they reach the terminal; `--json` prints the answer as it is, in JSON. The file names are read with `get_object`, all within one deadline of 30 seconds; a note whose name is not read in time shows its topic and a shortened content ID.

Exit codes: 0 answered; 1 the search module is not ready (starting, turned off, stopping; the message says which); 2 the command was misused (no question, an unknown option, an option without its value, a limit that is not a whole number, a `--key-file` that can't be read or holds no key); 3 the tool refused the question or its arguments (its message is printed, naming the operation once), or access keys are on and the request had no key, a wrong one or another workspace's (the message names `--key-file`); 4 no Knowledge OS server answered at the address: it is not running, it refused this address, the connection was reset, no answer came in 30 seconds, it is not Knowledge OS, it no longer knows the session (for example it restarted meanwhile), it answered with an HTTP error, or it answered with a protocol error that is not the tool's refusal of the arguments; 130 interrupted with Ctrl-C. After `initialize` the console ends its session with `DELETE /mcp` on every one of these paths.

The request and the answer are those of the MCP tool `search`, written once in [mcp-schema.md](mcp-schema.md#searching-the-notes); the web app sends the same request to `POST /notes/search`.

## Checks

```sh
pnpm check   # type check and the Effect language service
pnpm test    # every package's tests, the web app's end-to-end tests included, the packages at the same time
pnpm test:ci # the same, one package after another, as CI runs them on its two cores
```

Some of the server's tests start the real pipeline and search modules, or make a recording with `ffmpeg`, and one of the web app's unit tests runs the pipeline's code through `uv`. Before the first run, install both environments (`uv sync --locked` in `apps/mdfy-pipeline` and in `apps/search`) and have `ffmpeg` 6 or later on the `PATH`; without them some of these tests fail, some are skipped, and two can pass without checking anything.

The web app's end-to-end tests drive the production build in the installed Google Chrome, against a server started for each test with an empty Lake ([architecture.md](architecture.md#tests)). To run them alone, or some of them:

```sh
cd apps/web
pnpm exec vitest run                          # the unit tests
pnpm exec playwright test                     # the end-to-end tests
pnpm exec playwright test e2e/values.spec.ts  # one file
pnpm exec playwright test --workers=4         # fewer browsers at once, on a machine with few cores
```

A failed test keeps a Playwright trace and the server's output in `apps/web/test-results/`; `pnpm exec playwright show-trace <trace.zip>` replays it.

The speed check is apart from the tests, since timings on shared machines say little. Run it on a quiet machine:

```sh
pnpm -F @knowledge-os/web perf
```

It runs every check in `apps/web/e2e/perf/`; to run one, name its file, as in `pnpm -F @knowledge-os/web perf tables`.

The key checks (`typePicker.perf.ts`) print each run's main-thread work and its time from the key to the paint, and fail when a run's work goes over 16 ms or what the key shows misses the next frame. `PROFILE=/tmp/run.cpuprofile` writes the last run's CPU profile for Chrome's DevTools; `TASKS=1` prints the main thread's tasks of each run. The protocol and the results so far are in [architecture.md](architecture.md#the-speed-check).

The check of a long table (`tables.perf.ts`) records 10,000 files and 1,000 more, which takes several minutes. It prints the time to the first rows of a folder's page and of `#file`'s page and the main thread's long tasks; when it fails is in its protocol. `PROFILE=/tmp/run.cpuprofile` writes a CPU profile of the time the 1,000 more files arrive. Its protocol and results are in [architecture.md](architecture.md#the-speed-of-a-long-table).

A second check measures whether a change to the Lake takes longer once the Lake holds 10,000 files; `FILES` sets another number:

```sh
pnpm -F @knowledge-os/lake perf
```

It prints the time of a rename in an empty Lake and with the files, and how long recording the files took, and fails when the rename takes more than twice as long with them. Its protocol and results are in [architecture.md](architecture.md#the-speed-of-a-change).

A third check links 50,000 new objects to one object that carries a property (`LINKS` sets another number), and prints SQLite's memory and the median time of a link every 1,000 links; it fails on an SQLite error, on SQLite memory above 4 KiB a link after the first 10,000 or growing faster late than early, or on links that slow down: `pnpm -F @knowledge-os/lake perf:hub` (`packages/lake/perf/hub.ts`, not part of `pnpm test`). It fails today on the 4 KiB bound alone, at about 8.4 KB a link, and that is known, not a regression: about 5.9 KB of it is SQL text that wa-sqlite copies into SQLite's heap for each statement LiveStore prepares without its cache, as its leader does for every event, and never frees; the rest, about 2.5 KB, is rows and statements. The time of a link stays flat and SQLite refuses nothing.

`pnpm -F @knowledge-os/lake perf:assertion` (`packages/lake/perf/assertion.ts`) writes assertions as the graph does, the object and then each value in a commit of its own, and prints SQLite's memory every 250 assertions and the bytes one adds; `ASSERTIONS` sets how many, 2,000 unless given. It checks no bound.

CI ([`.github/workflows/ci.yml`](../.github/workflows/ci.yml)) runs `pnpm install --frozen-lockfile` and `pnpm check`, installs `uv`, the Python environments of `apps/mdfy-pipeline` and `apps/search`, and `ffmpeg`, then runs `pnpm test:ci` and `pnpm build`, on every push to `main` and every pull request, on the oldest Node major that `engines.node` in `package.json` allows.

## Checking a change in the running app

Passing tests is not the same as the app working: the end-to-end tests run the production build with a few made-up objects, while the app is developed with `pnpm dev` and used with a Lake of any size. A change can pass every test and still fail there. A table once passed them all and showed no rows under `pnpm dev`, whose hot reload wraps every component in a way the build doesn't. So before a change to what runs is committed, someone who didn't write it uses the app the way its user will ([AGENTS.md](../AGENTS.md), "Before a commit"). This is how to start a copy for that.

A launch entry that starts the server must carry the variable through which `docker` reaches its daemon (`DOCKER_HOST`) when the entry's environment does not otherwise give it; check with `docker info` before pressing.

**On a copy of the data.** Never run a check on someone's own data directory. Copy it while no server is using it, since a copy taken while the server writes to its SQLite files can be inconsistent. When the person's server is running, ask them to stop it for the copy: whoever checks doesn't stop someone else's server. A blob store set with `BLOB_DIR` outside the data directory isn't in the copy: copy it too and give the copy's server its path, or the copy shows no file's bytes. The copy keeps `watched-folders.json`, so the copy's server watches the same folders on the disk. It only reads them, and what it records goes into the copy, but a check that isn't about the folder watch can empty that file's list first. On a Mac, `cp -c` makes a clone that takes no room, which matters for a data directory of many gigabytes; elsewhere leave out `-c`, which means something else in GNU `cp`:

```sh
mkdir -p /tmp/check
cp -cR <data directory> /tmp/check/data
```

  - The copy's first start gives its history new backend IDs and carries the server's copy of the Lake over (`SYNC_BACKEND_ID_NEW`, `SERVER_LAKE_READY from=carried`); the original keeps its IDs. A browser tab that synced with the original is stopped by the copy's server.

**On free ports,** so nothing already running is touched. Start the server and the web app from the worktree that holds the change, each in its own terminal:

```sh
cd apps/server && DATA_DIR=/tmp/check/data PORT=8120 node src/main.ts
cd apps/web && PORT=8120 pnpm exec vite --port 5180 --strictPort
```

This is `pnpm dev` on the copy, except that the server doesn't restart when a file changes. To check the built app as an installed copy runs it, build it and start the server with `WEB_DIR` instead (Start and restart, above).

**A check of the pipeline uses a new data directory, not a copy.** The server converts every file of the watched folders it finds, so the server of a copy would read and convert every file of the folders in the person's list. Start it with a new, empty `DATA_DIR` and `BLOB_DIR`, drop invented files into a new folder outside both, and add that folder in the web app. Start it without `OPENAI_API_KEY` and without any `MEMORY_OS_*` variable of your own, and set only the ones the check names; to use a model, give the new `DATA_DIR` its own `models.toml` (with `layer = "synthetic"`).

**In a real browser.** Drive the installed Chrome with the web app's Playwright, loaded from `apps/web` (`createRequire("<repository>/apps/web/package.json")("@playwright/test")`, `channel: "chrome"`), with a persistent profile in a temporary directory.

- A new address is a new origin, so the browser first pulls the whole history from the server. For a Lake of tens of thousands of files that takes many minutes. Stay on one page until what it counts stops changing: a reload during the first pull starts it over from what the browser has saved ([architecture.md](architecture.md), "Starting after a pull stopped halfway"). Keep the profile and the port for the next check, and the browser has the history already.
- Listen to `pageerror` and console errors from the first load.
- Measure what the change is about: the time until the rows show, the main thread's long tasks (a `PerformanceObserver` for `longtask`), whether a scroll or a key answers. Say which browser, machine and data each number is from.
- Take a screenshot of each page checked, and look at it.
