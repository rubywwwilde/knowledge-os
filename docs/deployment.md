# Deployment

How to run an installed copy of Knowledge OS for daily use on a Mac that is always on, separate from the development setup in [development.md](development.md). The installed copy has its own clone of the repository at one commit, its own data outside the repository, and changes only when its owner updates it.

## Before you start: who can reach it

Until its owner turns on access keys ([operations.md](operations.md#access-keys)), Knowledge OS has no sign-in: whoever reaches its address can read and change everything in the Lake, and call the MCP tools. With keys on, every address asks for a key but two, which give nothing of the library: the files of the built page, where a person signs in, and a short `GET /operations/status`. A key is not a reason to open the address to more devices. So the address must be reachable only by the owner's devices, and the Mac used by nobody else ([install.md](install.md#what-you-need)). Don't expose it to the internet.

A name that resolves only inside a private network is not enough on its own: anyone who knows the Mac's public IP can still connect to an open port. What keeps others out is where the proxy listens. Either it listens on `127.0.0.1` and a private network such as Tailscale passes connections on to it (Tailscale Serve does this), or it listens only on the Mac's address in that private network. See "HTTPS and the reverse proxy" below.

The server itself listens on `127.0.0.1` only and answers only requests addressed to `localhost`, `127.0.0.1`, `[::1]` or the one name in `ALLOWED_HOST` (`apps/server/src/LocalOnly.ts`). A reverse proxy on the same Mac carries requests from the other devices to it.

## What runs

One server process answers everything on one port:

- the built web app, from `WEB_DIR` (`apps/server/src/WebApp.ts`)
- `/sync`, a WebSocket through which every browser syncs its copy of the Lake
- `/workspaces`, the list of workspaces and the creation of one, and `/w/<id>/...`, every other route of this list for a workspace other than the default (see "Workspaces" below)
- `/mcp`, the MCP endpoint for agents such as Claude Code, with tools that search the notes by words and meaning and write a short answer from them
- `/content/<content ID>`, where a file's page downloads the file's bytes from the blob store
- `/folders` and `/folders/browse`, where the web app lists the folders on the server's disk, has the server watch one, and asks how the watched ones are doing
- `/files`, where the web app uploads a file
- `/processing`, where the web app asks the pipeline's state of the files it draws, and `/notes/<content ID>`, where a file's page reads the note of the version it shows
- `/notes/search` and `/notes/answer`, the search page's search and short answer
- `/graph/run`, the "Update graph" button, and `/graph/inbox`, `/graph/inbox/summary`, `/graph/inbox/entries/<entry>`, `/graph/inbox/decision`, `/graph/types/preview` and `/graph/types/apply`, the inbox of proposed types
- `/configuration/models`, the read-only page of which model does each job
- `/access`, where the Models page turns access keys on and makes them, for this Mac alone ([operations.md](operations.md#access-keys))
- the folder watch: every file in a watched folder becomes a file in the Lake, and its bytes are copied to the blob store ([model.md](model.md), "Folder watch")

The server runs its TypeScript directly with Node, without a build step. Only the web app is built.

| Variable | What it is | Example |
|---|---|---|
| `PORT` | The port on `127.0.0.1` | `8100` |
| `DATA_DIR` | The sync history, the server's copy of the Lake, its list of the folders it has watched, what it remembers of their files, and uploads while they arrive | `/Users/<user>/Library/Application Support/Knowledge OS` |
| `WEB_DIR` | The build of the web app | `/Users/<user>/Applications/knowledge-os/apps/web/dist` |
| `ALLOWED_HOST` | The name the other devices use, without `https://` | `knowledge.example.com` |
| `BLOB_DIR` | The blob store. Unset, it is `blobs/` in `DATA_DIR` | `/Volumes/<disk>/Knowledge OS blobs` |

All paths must be absolute: launchd doesn't expand `~`.

A changed `PORT` is read from the plist at each `store` command and at each Update of an ordinary install, so the commands follow it once the agent is loaded again (below). What is recorded at `setup` and can go stale needs a step of your own: the plist's path (`setup.json`, `update.conf`, `agent.json`, `launcher-config.json`), the clone's and the state folder's paths, the path of the Python that ran `setup` (`update.conf` and the plist: if that Python is removed the launcher does not start the app), and `DATA_DIR`, `BLOB_DIR` and `GRAPH_DATA_DIR` of the plist (the record of the folders in use wins, by design). The address is always `127.0.0.1`. A changed port also has to be changed outside the app: the proxy or Tailscale, and each agent's MCP address.

## Install

The commands in this document are for bash or zsh. If the Mac's login shell is another one, such as fish, run `bash` first.

### Node and pnpm

Knowledge OS needs the Node major that `engines.node` in `package.json` names. If the Mac's default Node is older, or other services rely on it, give Knowledge OS its own Node instead of upgrading the shared one.

Homebrew's versioned formula, such as `node@24`, installs next to the default Node but shares Homebrew's libraries with it (`libuv`, `simdjson`, `sqlite` and others). Installing it can upgrade those libraries under the Node that is already there. Node's official build for macOS links against no Homebrew library, so it can't break anything else. Put the latest 24.x from https://nodejs.org/dist/ in place of `v24.x.y`:

```sh
V=v24.x.y
D=~/.local/share/knowledge-os
mkdir -p $D/downloads && cd $D/downloads
curl -fsSLO https://nodejs.org/dist/$V/node-$V-darwin-arm64.tar.gz
curl -fsSLO https://nodejs.org/dist/$V/SHASUMS256.txt
grep " node-$V-darwin-arm64.tar.gz\$" SHASUMS256.txt | shasum -a 256 -c -
tar -xzf node-$V-darwin-arm64.tar.gz -C $D
ln -sfn node-$V-darwin-arm64 $D/node
```

pnpm comes through Corepack, which uses the version in `package.json`. The build scripts call `pnpm` by name, so it has to be on `PATH`:

```sh
export PATH=$D/bin:$D/node/bin:$PATH
export COREPACK_HOME=$D/corepack COREPACK_ENABLE_DOWNLOAD_PROMPT=0
mkdir -p $D/bin && corepack enable pnpm --install-directory $D/bin
```

The commands below assume this `PATH` and `COREPACK_HOME`.

### The app

```sh
git clone <repository URL> ~/Applications/knowledge-os
cd ~/Applications/knowledge-os
git checkout <commit>
pnpm install --frozen-lockfile
pnpm build
```

### The pipeline's tools

The server converts files to Markdown with the Python pipeline in `apps/mdfy-pipeline`, which it starts through `uv` ([development.md](development.md), "The pipeline"). Install `uv` ([docs.astral.sh/uv](https://docs.astral.sh/uv/)); nothing converts without it. For audio and video also install `ffmpeg`, which brings `ffprobe`, for example with Homebrew. Then, in a new terminal, so that a newly installed `uv` is found, print the folder each one is in, for the plist's `PATH` below. A `.` instead of a folder means the program isn't installed; leave that one out of `PATH`. The second line is needed only with audio and video:

```sh
dirname "$(command -v uv)"
dirname "$(command -v ffmpeg)"
```

Install the pipeline's environment once by hand, while the Mac is online. It downloads Python 3.14 when the Mac has none, and the pipeline's packages, which takes minutes. Without this step the server's first start does the same download, logs only `ENVIRONMENT_SYNC_STARTED` while it waits, and, if that takes more than 10 minutes, gives up and starts over:

```sh
cd ~/Applications/knowledge-os/apps/mdfy-pipeline
uv sync --locked
```

### The search module

The server starts a second Python program, the search module in `apps/search`, in an environment of its own. It finds notes by words with nothing more installed. For meaning it needs vectors: from a cloud `embed` job of the models file (below), or from a local copy of the multilingual embedding model BGE-M3 (a sentence-transformers folder), which the server never downloads. Install the module's environment once by hand, while the Mac is online. **The first sync downloads torch**, a large package, besides the module's other packages, which takes minutes; without this step the server's first start does it, logs only `ENVIRONMENT_SYNC_STARTED` while it waits, and gives up after 30 minutes:

```sh
cd ~/Applications/knowledge-os/apps/search
uv sync --locked
```

For the local model, put its folder on the Mac and add `SEARCH_EMBEDDING_MODEL` to the LaunchAgent's `EnvironmentVariables` with its absolute path (or declare a local `sentence-transformers` provider for the `embed` job in `models.toml`). Set it only when the models file has no cloud `embed` job: beside one, it refuses search's jobs (`override_provider_mismatch`). `SEARCH_RERANKER_MODEL` is its counterpart for the `rerank` job; this module does not run a local reranker yet, so that job is `failed` with `job_not_run`. Without either, search answers by words and exact terms only. The path is never logged. `SEARCH_DISABLED=true` starts no search module.

**Cloud jobs.** Which models serve the module's jobs, vectors for meaning (`embed`), a reranker that orders the best passages (`rerank`) and the short answer (`answer`), and with which key, is read from the instance's `models.toml` in the data directory, the same file the pipeline reads (`docs/models.example.toml` shows a cloud provider with `protocol = ["embeddings", "rerank"]`, the two jobs and the rule for search). **A cloud job sends the text of notes and of queries to its provider**, so a rule must name `text`, `transcripts` and `queries` with `sources = "all"`. On the `synthetic` layer that rule is enough; on the `owner` layer the rule also names `owner`, the job's model and, in `recorded`, where the owner's consent is written; a customer's material never goes to one. The provider's key is never in the server's environment or in the repository: the provider's `key` in the file names `<key file>`, a regular file (not a link) of the server's user outside the repository with mode `0600`, holding a line `<KEY_NAME>=<key>`, or a Keychain item. The server passes the file's path to the module as `KOS_MODELS_CONFIG` and nothing else of it, and never reads the file; the module reads the file and the key itself, through the pipeline's `model_config.py`, and logs neither the key, the paths nor the names. `uv run --locked memory-os config check` in `apps/mdfy-pipeline` shows search's two jobs beside the pipeline's, with the key's state and what leaves this Mac. A change of the file reaches the module at its next start. A key that is missing or unsafe stops the module's cloud jobs alone, and search by words goes on ([operations.md](operations.md#a-key-that-is-missing-or-refused)); a fault of the file fails both the module and the pipeline. A job that cannot be reached or refuses costs the answer only its part: words still answer, and `engines` says why. The variables `SEARCH_EMBED_JOB`, `SEARCH_RERANK_JOB`, `SEARCH_KEY_FILE` and `SEARCH_KEY_NAME` of the first wiring are retired: the server passes none of them, and logs `SEARCH_VARIABLE_RETIRED` with the name of each that is still set in its environment, so remove them and declare the jobs in the file. Keep real paths, key names and machine names out of the repository; write them only on the machine. The index is in `DATA_DIR/search`: it is derived from the pipeline's notes and the Lake and can be deleted while the server is stopped ("What can be built again, and what is lost" below says what else can); it is rebuilt at the next start, which takes as long as the notes and, with the model, the vectors take (about 34 passages a second on the GPU, about 12 on the processor).

**One upstream for meaning.** A cloud `embed` job through a router such as OpenRouter is pinned to one upstream in `models.toml`: `[jobs.embed.request]` with `provider = { order = ["DeepInfra"], allow_fallbacks = false }` (`docs/models.example.toml`). A provider that serves the model itself (an `https` host other than `openrouter.ai`) has one upstream and needs no pin: it is held to its provider's name. Through a router, unpinned, the router picks an upstream per call and the same query can give different vectors, so different candidates. The index records the upstream its vectors were made under (`meta.embed_upstream`, never part of the model's name, so a change of upstream never empties it by itself). At each start the module logs `EMBED_UNPINNED` (the job is not pinned; `routing` says why) and `EMBED_UPSTREAM_MISMATCH` (the index holds vectors made under another upstream, or under an unknown one: every index built before this check), and it keeps serving. Each search answer's `engines.vectorsUpstream` says `pinned`, `unpinned` or `mismatch`. An index that was filled for a while under another upstream, or unpinned, is marked mixed (`unpinned`) before the first such batch, so it logs the mismatch under any pin, even after the models file names the first upstream again, until the reindex below. A mismatch that follows a change of the embed model or of `dimensions` clears itself seconds later, when the first answer of the new model empties the vectors and the filler embeds everything again; no step is needed. With fallbacks off, an outage of the upstream turns meaning search `unavailable` and words still answer, and a slow spell of that upstream is not escaped by the query's hedge, which goes to the same upstream.

**Reindexing under one upstream.** To rebuild the vectors under the pinned upstream, stop the server, delete the index's database with the line below, and start the server again; the module rebuilds the index from the pipeline's notes and the Lake and records the pinned upstream before it stores a vector:

```sh
rm -f "<DATA_DIR>/search/index.sqlite3" "<DATA_DIR>/search/index.sqlite3-wal" "<DATA_DIR>/search/index.sqlite3-shm"
```

**A part put back from a copy.** Put back the whole `DATA_DIR` from one copy. If only a part of it is put back (for example the pipeline's store alone), delete its `search` folder before the start: search keeps its index while the pipeline is away and cannot tell, until the pipeline's ID is read, that the index holds later notes than the restored store; it then removes such a note and sends the store's text, but until then it can still show them. The folder is rebuilt at the start.

Deleting only the database keeps `answer_spend.sqlite3`, the answer's spend ledger of the day. Until `index.complete` is true, results may miss notes, as after any rebuild. Only the embedding is paid: measured on a small stand, about USD 0.0064 per 1,000 passages on DeepInfra at USD 0.01 per million tokens, more for longer passages or many cards; no ceiling is claimed. Count the passages with `index.units` of the `search` answer, and the real charge as the sum of `cost` on the fill's `PROVIDER_CALL job=embed purpose=fill` lines.

**An update that changes how notes are cut empties the index.** The module records its cut version in the index. When it changes, the first start after the update empties the index and rebuilds it: every note is cut again and the whole corpus is embedded again, once. With a cloud `embed` job that costs embedding calls for every passage, priced as above. With a local model it costs time, at the rate given above. Until `index.complete` is true, results may miss notes. Cut versions 15 and 16 are such updates: since 15 a passage holds at most 2,000 bytes of text, so the short answer gets every passage whole; since 16 a passage also names the headings it stands under, where the heading levels of the file are regular enough to tell; where they are not, it names fewer. An installation that skips a version rebuilds the index once, not twice. Going back as [operations.md](operations.md#going-back-to-the-previous-version-after-a-successful-update) describes puts back the index of the copy, so nothing is embedded again. Only an earlier release started on folders that the newer one has used would rebuild it once more, at the same cost.

### The graph run

**Optional local schedule.** Leave `MEMORY_OS_GRAPH_INTERVAL_MINUTES` unset to keep scheduling off.
The protected text profile requires this setting to be absent and rejects even `0`.
In ordinary workspaces `0` also keeps scheduling off.
To opt in, use decimal digits from 1 to 1440. Set the server environment variable for the default workspace only.
For any other workspace, stop the server and add the string setting to that entry in `workspaces.json`, for example
`"settings": {"MEMORY_OS_GRAPH_INTERVAL_MINUTES": "30"}`. Keep the other settings in that object. Restart after editing.
Invalid interval strings disable this schedule with `interval_invalid`. A non-string setting is a registry error.
Protected workspaces keep graph updates disabled.

The first tick comes one full interval after startup, even with the Library closed. A restart begins a fresh interval.
Each tick tries one staged update of all notes without forcing extraction. Busy or missed ticks do not queue.
The button and Inbox apply share this slot. The Library and graph status identify manual and scheduled updates.
Status and the last result are in memory. A refused tick leaves the last result alone.
Find `GRAPH_SCHEDULE_CONFIGURED`, `GRAPH_SCHEDULE_DUE` and `GRAPH_SCHEDULE_STOPPED` by workspace.
Follow the tick’s operation ID to `GRAPH_RUN_REFUSED` or `GRAPH_RUN_STARTED` and `GRAPH_RUN_FINISHED`.

Configure a single direct `extract_graph` job with a file or Keychain reference, explicit `locality = "local"`
and an endpoint on `127.0.0.1` or `::1`. Check that this endpoint processes the material locally.
The operator is responsible for the service behind the address. Automatic calls forbid forwarding, cloud,
fallbacks and the Harness route. The command checks the local route before sending and stops if the configuration
changes between passes. The same source and transcript permissions apply. A failed update can be tried on the next
tick. This schedule never requests another note description.

The "Update graph" button in the Library runs the graph module once. Its store is `<DATA_DIR>/graph` unless `GRAPH_DATA_DIR` in the LaunchAgent's `EnvironmentVariables` names another absolute path. Declare the `extract_graph` job in `models.toml` with its key referenced by a file or the Keychain; a key given by a variable is refused for this button (`key_by_variable`). For the default library after its first upgrade in Finder, use [the installer’s graph dialog](install.md#set-up-the-first-graph-in-finder). For manual setup, use the active workspace's store and loopback MCP address for `prepare`, `owner` and `lake mark-test --with-files`. For its first graph alongside user types, the operator can choose `--with-files --separate-user-types` after verifying the backup. Recover the original store and mark if a graph has already run there. After marking succeeds, export the mention types with `registry show`. See [First start, step 2](install.md#first-start-in-order). The first press reads every finished note, so with a cloud model it costs what the notes would have cost one by one, in one go; the next press does not read them again. What a person corrected in the graph stays ([operations.md](operations.md#what-an-update-makes-again)). The button says in words why it is not offered. A run sends the text of notes to the job's provider. The server stops a run at its own shutdown, and after two hours on the direct route or 240 minutes (then 30 seconds' grace) on the Harness route; pressing again goes on where it stopped. A file that is no longer in a watched folder is left out and counted by that reason; what the graph took from it stays, and the next press reads it again once it is back.

### The Harness

The description of each note (Enrich) runs only in the Harness: an agent in a sealed container on this Mac whose only way out is a broker to the provider of the `harness_generate` and `harness_review` jobs. Without the profile below, every file still converts, and its row reads "Not enriched".

- `MEMORY_OS_DSH_PROFILE` in the LaunchAgent's `EnvironmentVariables`, `synthetic` or `owner`, equal to the models file's layer. Unset, nothing is described and nothing is sent; another value, or one that differs from the layer, ends each description `egress_not_allowed`.
- `MEMORY_OS_DSH_PILOT_CAP_USD`, the most the Harness may spend, in USD (such as `5`): in a UTC day under `owner`, in the life of the process under `synthetic`. Under `owner` what was spent in the UTC day is kept in `mdfy-pipeline/spending.json` in the data folder, so a restart does not give the limit again; a limit that is raised and followed by a restart gives the difference. If that file cannot be read and was written today, the limit counts as used up until it is raised or the next UTC day begins; the log says `SPENDING_COUNT_STARTED` with `outcome` `damaged`. The pictures that a cloud page model reads count toward it too, together with the descriptions. It is required under both: without it every description ends `model_not_configured` (`pilot_cap_unset` under `owner`, `harness_budget_config` under `synthetic`).
- Both Harness jobs in `models.toml`, exactly as `docs/models.example.toml` shows them.
- Docker on this Mac, with its folder on the plist's `PATH` (`dirname "$(command -v docker)"`), whose current context is local: `docker context inspect` shows an endpoint that starts with `unix://`. A remote context is refused.
- The pinned image, for `linux/arm64`, loaded into that Docker ([install.md](install.md), "The Harness image"). The image is checked by its ID before the first description of each start of the pipeline, and again before the next one after a refusal; a missing or different image ends each description `model_not_configured` (`sandbox_unverified` in the log, with `HARNESS_SANDBOX_CHECKED outcome=refused` and the check that failed). "Missing" is said only after Docker itself answered (`docker version` names a server): a Docker that is not running is `docker_unavailable`, a dependency that is waited for, never `image_missing`. A description ended `image_missing` by an earlier release because Docker was down is opened again once at the first start of this release, when its models are local; with a cloud recipient it stays skipped until you press **Retry now** on the skipped descriptions in the Models page.

A PDF, Word, PowerPoint, spreadsheet, HTML, EPUB or picture is described only when the Docling route converted it ("The Docling route" below); a file an earlier reader converted keeps its note without a description (`section_map_unavailable`). For a DOCX, PDF or CSV, **Enrich again** rereads the original locally first and then describes it, unless the note holds text a page model read, or the reading of a DOCX reports missing text that the note has.

### The LaunchAgent

A LaunchAgent starts the server when the user's session starts (`RunAtLoad`) and starts it again whenever it stops (`KeepAlive`). Save this as `~/Library/LaunchAgents/<label>.plist`, with your own label, user name and host name:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>com.example.knowledge-os</string>
  <key>ProgramArguments</key>
  <array>
    <string>/Users/USER/.local/share/knowledge-os/node/bin/node</string>
    <string>apps/server/src/main.ts</string>
  </array>
  <key>WorkingDirectory</key>
  <string>/Users/USER/Applications/knowledge-os</string>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PORT</key>
    <string>8100</string>
    <key>DATA_DIR</key>
    <string>/Users/USER/Library/Application Support/Knowledge OS</string>
    <key>WEB_DIR</key>
    <string>/Users/USER/Applications/knowledge-os/apps/web/dist</string>
    <key>ALLOWED_HOST</key>
    <string>knowledge.example.com</string>
    <key>MEMORY_OS_DSH_PROFILE</key>
    <string>owner</string>
    <key>MEMORY_OS_DSH_PILOT_CAP_USD</key>
    <string>5</string>
    <key>MEMORY_OS_DOCLING_PYTHON</key>
    <string>/Users/USER/.local/share/knowledge-os/docling/venv/bin/python</string>
    <key>MEMORY_OS_DOCLING_TOKENIZER</key>
    <string>/Users/USER/.local/share/knowledge-os/models/bge-m3/tokenizer.json</string>
    <key>PATH</key>
    <string>/Users/USER/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin</string>
  </dict>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <true/>
  <key>StandardOutPath</key>
  <string>/Users/USER/Library/Logs/Knowledge OS/server.log</string>
  <key>StandardErrorPath</key>
  <string>/Users/USER/Library/Logs/Knowledge OS/server.log</string>
</dict>
</plist>
```

launchd gives a LaunchAgent only `/usr/bin:/bin:/usr/sbin:/sbin` as its `PATH`, and expands neither `~` nor `$HOME`. So write `PATH` out in full: the folders printed in "The pipeline's tools" and Docker's folder ("The Harness"), then those four. The example has the usual folders of `uv`'s own installer, of Homebrew and of Docker Desktop; use the ones printed instead. The Docling paths in the example are placeholders: use the ones of your Docling runtime ("The Docling route"). Without `uv` on it the server runs and takes files in, but converts none: the log repeats `STARTUP_FAILED` with the reason `environment_sync_failed` and no `detail`.

Create the log folder, then load the agent:

```sh
mkdir -p ~/Library/Logs/Knowledge\ OS
plutil -lint ~/Library/LaunchAgents/<label>.plist &&
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/<label>.plist
```

The server creates `DATA_DIR` on first start. It refuses to start when `WEB_DIR` holds no `index.html`, and the log says why.

Under the protected profile the Web root (`WEB_DIR`) is bound by directory identity, and the update's build recreates `apps/web/dist`. The updater keeps the bound directory itself (`BOUND_DIRECTORY_KEPT` in its log): the build's files are moved into the original directory, and a rollback moves the old files back into it. Keep `WEB_DIR` at `apps/web/dist` of the installed clone, or outside the clone. The updater's backup and restore commands run with the plist's own `EnvironmentVariables`, so a variable the profile binds is never missing.

launchd keeps the plist as it was when the agent was loaded, and `launchctl kickstart -k` restarts it with those old settings. After any change to the plist, such as the conversion settings below, load the agent again. These commands check the plist first, and stop the running server only when it is valid. `bootout` returns before launchd has removed the agent, so they wait for it before `bootstrap`, which otherwise fails with `5: Input/output error` and leaves the server stopped:

```sh
plutil -lint ~/Library/LaunchAgents/<label>.plist &&
launchctl bootout gui/$(id -u)/<label> &&
while launchctl print gui/$(id -u)/<label> >/dev/null 2>&1; do sleep 1; done &&
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/<label>.plist
```

### Conversion settings

With no models file and none of the variables below set, the pipeline converts PDF, text, Word, PowerPoint and spreadsheets on the Mac, without a description, and nothing leaves it. Pictures, including pictures inside documents, stay unread, and audio and video aren't converted. Which model does which job, with which key, and what may leave the Mac, is one file per instance: `<DATA_DIR>/models.toml`. `docs/models.example.toml` in this repository holds every section with comments and placeholders; copy it to `<DATA_DIR>/models.toml` and edit it. The server passes its absolute path to the pipeline, reads it at each start of the pipeline, and a change takes effect at the next start (the server starts the pipeline again within a minute after a refusal, so a corrected file is taken without restarting the app).

The file must be a regular file owned by the user who runs the server, and neither the group nor others may be able to write it:

```sh
chmod 600 "<DATA_DIR>/models.toml"
```

| Section | What it says |
|---|---|
| `[instance] layer` | Whose material the instance holds: `synthetic` (invented), `owner` or `customer`. With `customer`, a provider declared `cloud` refuses the start. |
| `[providers.NAME]` | A place requests go: `protocol`, `locality` (`local` on this Mac, on `127.0.0.1`, or `cloud`), `base_url` (a Chat Completions address such as `https://api.openai.com/v1`, or `http://127.0.0.1:<port>/v1`; `localhost` is refused), and a key as a reference. A local provider has no key. A cloud provider on `127.0.0.1` is a forwarding proxy and names `forwards_to`. |
| `[jobs.NAME]` | `read_pages` (pictures: scans, photos and diagrams in documents, every PDF page that is a scan or holds a picture or a drawn shape, as one image of the whole page, and for HTML and EPUB the text near each picture; the pictures that a cloud model reads count toward `MEMORY_OS_DSH_PILOT_CAP_USD`), `harness_generate` and `harness_review` (the Harness passes that describe each note: a summary, contents and facts; the note's text goes to the provider; both are required for a description to run, and the review job may differ from the generation job), `recognize_speech` (audio and video, recognised on the Mac) and `embed` (search) `rerank` (search's reranker), `extract_graph` and `extract_graph_harness` (the graph's extraction, see "The graph run") and `answer` (the short answer search writes from the passages it found, with `spend_cap_per_answer` and `spend_cap_per_day` in USD; the question and the passages go to its model, so a cloud model needs a rule naming `text`, `transcripts` and `queries` with `sources = "all"` and the model, and without the job the search page shows no answer block). `use = ["provider:model"]` names one entry; `use = []` turns the job off. |
| `[[egress]]` | What may leave the Mac: to which provider and model, for which layers, which material (`text`, `pages`, `transcripts`, and `queries` for the search jobs and the answer job), from `all` or `listed` sources (raw SHA-256 digests; `shasum -a 256 <file>` prints one). A job on a cloud provider needs a rule that can match it, or the start is refused. A recording's transcript reaches any model, a local one too, only by a rule that names `transcripts`; without one the recording keeps its transcript and its description ends `speech_text_not_authorized`. A rule with `listed` sources opens only the recordings it lists, for the same provider and model: the answer model, the reranker and the graph take passages recording by recording, and nothing of an unlisted recording reaches them. A cloud answer model or reranker needs `sources = "all"`. The local meaning index (`SEARCH_EMBEDDING_MODEL`) runs inside the search process on this Mac and needs no rule, for recordings too; a cloud `embed` job does. |

Run `uv run --locked memory-os config check --config "<DATA_DIR>/models.toml"` in `apps/mdfy-pipeline` before the start: it says which model does each job, whether each key is found, and what leaves the Mac ("Nothing leaves this Mac." when nothing does), and it prints every reason the file is refused. It never prints a key, a weights path or an address. The place of a key (file and name, Keychain entry or variable) is printed only when the key is missing or its file is unsafe; that is no fault of the file (exit 0), and the jobs of that provider wait.

A job that is not configured, or that a rule does not allow, is logged with its reason, never hidden: `MODEL_JOB_NOT_CONFIGURED` at the start, and `MODEL_JOB_NOT_RUN` for an item. Agree with the owner which recipient each job's provider is before you write the file: the Harness jobs see the text of every file in the watched folders (the files already there at the first start, every later version, and every upload) and the transcripts the rules allow, a page model the pages and pictures above of the same files, and the answer model the questions and the passages search found.

Download the Whisper file into the install's own folder, next to its Node, and check its digest. The last line prints `OK`. The loop tries up to six times, and each try goes on from the bytes already saved, so a broken connection loses nothing that was already downloaded:

```sh
F=~/.local/share/knowledge-os/models/ggml-large-v3-turbo.bin
mkdir -p "$(dirname "$F")"
for i in 1 2 3 4 5 6; do curl -fL -C - -o "$F" https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo.bin && break; sleep 5; done
echo "1fc70f774d38eb169993ac391eea357ef47c88757ef72ee5943879b7e8e2bc69  $F" | shasum -a 256 -c -
```

When the digest line prints `FAILED`, the file is short or damaged: paste the whole block again (`F` exists only in the window where the block was pasted, and repeating the block on a whole file does no harm). If it still prints `FAILED`, run `rm "$F"` in the same window and paste the block once more.

Then the weights of the local provider of `recognize_speech` are `/Users/USER/.local/share/knowledge-os/models/ggml-large-v3-turbo.bin` (`protocol = "whisper-cpp"`, `weights = "..."`, and `gpu = true` to recognise on the Mac's GPU: without it a recording near two hours doesn't finish inside the pipeline's 20-minute limit). The pipeline refuses any other file than exactly 1,624,555,275 bytes with SHA-256 `1fc70f774d38eb169993ac391eea357ef47c88757ef72ee5943879b7e8e2bc69`.

Keys are never written in the file, the plist or a command line. A provider names where its key is kept, and a key written as a string is refused (`key_literal_refused`). Each provider's key goes only with that provider's requests; a local provider has none. Three references:

- `key = { keychain = { service = "KEYCHAIN_SERVICE", account = "KEYCHAIN_ACCOUNT" } }`: the macOS Keychain, on a Mac with a logged-in user. Create the item so that `/usr/bin/security` may read it without a prompt. `security add-generic-password -s KEYCHAIN_SERVICE -a KEYCHAIN_ACCOUNT -w -T /usr/bin/security` asks for the key without showing it; an item that needs an access prompt counts as unreadable after 5 seconds. An entry that `/usr/bin/security` may not read is asked for once per start.
- `key = { file = "/Users/USER/.config/knowledge-os/secrets.env", var = "OPENAI_API_KEY" }`: a file with lines `NAME=value`, outside the clone, a regular file owned by the server's user with mode 600. Use this on a Mac that runs with no logged-in user. These commands ask for the key without showing it, so it stays out of the shell's history:

```sh
mkdir -p ~/.config/knowledge-os
printf 'Key: '; read -rs KEY; echo
(umask 077; printf 'OPENAI_API_KEY="%s"\n' "$KEY" > ~/.config/knowledge-os/secrets.env)
chmod 600 ~/.config/knowledge-os/secrets.env
unset KEY
```

- `key = { env = "OPENAI_API_KEY" }`: a variable in the server's own environment, such as one in the plist's `EnvironmentVariables`. The server hands the pipeline only the variables the file names, and no install step sees it; but the plist is edited, copied and shown to others while a Mac is set up, so prefer the Keychain or a file. `node --env-file` is no longer needed for a key: the file a key reference names is read by the pipeline itself.

Load the agent again after a change, as in "The LaunchAgent" above. A key that can't be obtained does not refuse the start: the jobs of its provider wait, and the log names the provider ([operations.md](operations.md#a-key-that-is-missing-or-refused)). Only a setup without a models file is refused without its key.

A description needs a models file: with **no** `models.toml` the Harness jobs are not configured and no note is described. Without a file, the older variables for pictures and recognition still work, set in the plist's `EnvironmentVariables`: `MEMORY_OS_PAGE_MODEL` and `MEMORY_OS_PAGE_ENDPOINT`, `MEMORY_OS_VISUAL_LANGUAGE`, `MEMORY_OS_WHISPER_MODEL`, `MEMORY_OS_WHISPER_GPU`, and `OPENAI_API_KEY` for an `https` endpoint (the server passes `OPENAI_API_KEY` to the pipeline only when a role has an `https` endpoint). The start log then says so (`origin=env`). With a file, `MEMORY_OS_PAGE_*`, `MEMORY_OS_VISUAL_LANGUAGE`, `MEMORY_OS_WHISPER_MODEL` and `MEMORY_OS_WHISPER_GPU` override one job each and are logged `origin=env`; the restricted-mode variables are refused beside a file (`legacy_variable_with_file`). The retired variables of the earlier Enrich do nothing: `MEMORY_OS_TEXT_MODEL` and `MEMORY_OS_TEXT_ENDPOINT` are ignored with or without a file, and `MEMORY_OS_SPEECH_TEXT_*` and `MEMORY_OS_DIRECT_TERRA_SUMMARY` are ignored without a file; each is logged `MODEL_JOB_NOT_CONFIGURED ... reason=job_retired`. Beside a file, the speech and summary ones refuse the start (`legacy_variable_with_file`): remove them. The [pipeline's instructions](../apps/mdfy-pipeline/AGENTS.md) describe every setting.

### Local HTML and EPUB conversion

Install Pandoc to process `.html`, `.htm` and `.epub` from uploads or watched folders. Add `MEMORY_OS_LOCAL_DOCUMENT_PANDOC` to the LaunchAgent's `EnvironmentVariables` with the absolute path to the executable. The bundled pipeline uses this setting alongside the conversion settings above. Then load the agent again.

### The Docling route

Docling is the default conversion of PDF, Word, PowerPoint, Excel, CSV and TSV, HTML, EPUB and pictures, once `MEMORY_OS_DOCLING_PYTHON` (the absolute path of the Docling runtime's interpreter) and `MEMORY_OS_DOCLING_TOKENIZER` (the absolute path of its tokenizer file) are in the LaunchAgent's `EnvironmentVariables`. It runs offline in a sandbox with the network denied, and reads its model weights from `~/.cache/huggingface/hub` of the server's user, so put them there while the Mac is online ([install.md](install.md), "The Docling runtime"). Without `MEMORY_OS_DSH_PROFILE`, the earlier reader converts the file when the route is unset or unavailable, or when Docling holds the file, fails or times out (`DOCLING_FALLBACK`). With the profile, such a file fails instead: `UNIT_FAILED reason=docling_unavailable` when the route is unset or unavailable, `docling_held`, `docling_failed`, `docling_timeout` or `docling_unavailable` with `docling_reason` after an attempt, or `page_limit`, `character_limit` or `source_limit` when a size limit stopped it, and `unexpected` (tried again) for a worker the system killed. The larger limits of a PDF hold with or without the profile (Docling first, the earlier reader after it). A page-limited item and the kinds Docling does not take (TXT, Markdown, media) keep the earlier readers either way. So on an instance that describes, a missing or broken Docling runtime stops PDF, Office, HTML, EPUB and pictures from converting at all: check `DOCLING_RUNTIME_CHECKED outcome=available` at every start. Only a file Docling converted gets a description (see "The Harness"). `MEMORY_OS_DOCLING_ALLOWED_SHA256` of the earlier trial is retired: it is ignored and logged `DOCLING_SETTING_RETIRED`.

**Limits of a PDF.** A PDF of up to 600 pages and 50 MiB (the size the app takes in) becomes a note; Office files and the other kinds keep 128 pages and 16 MiB. A picture that would take the pictures of one PDF over 24 MiB together is left out of the note as an image: its place, page and caption stay, and the place says "image not kept in this note; see page N of the original". The file reads "Partly read" (`image_not_kept`) only when no model or OCR text stands for the picture. The worker may take the larger of `MEMORY_OS_DOCLING_TIMEOUT_SECONDS` and 10 s a page, at most 900 s. A PDF over 600 pages, or with over 2,000,000 characters or 16,384 items, ends "Not read" with `page_limit` or `character_limit` and the way out (split it into parts); an Office file over 16 MiB ends `source_limit`. A worker that macOS killed (signal 9) is tried again, three times at most.

### The Granite runtime

Optional, and only on top of the Docling route. With `MEMORY_OS_GRANITE_PYTHON` (the absolute path of the Granite runtime's interpreter) and `MEMORY_OS_GRANITE_WEIGHTS` (the absolute path of the weights folder) both in the LaunchAgent's `EnvironmentVariables`, a scanned PDF page that the page model did not read, and a picture in which the OCR found text, are read by Granite Docling V2, a local model on the Mac's GPU, in place of the OCR text ([install.md](install.md), "The Granite runtime"; Apple Silicon and macOS 14 or later). Its worker runs in a sandbox with the network denied, so nothing leaves the Mac and no key is involved. A page in Kazakh, also one that mixes Kazakh and Russian, keeps its OCR text. The note says which text a local model read and lists the words it is unsure of, with the OCR's word beside it.

With either variable unset, nothing changes from the Docling route and the start line says `GRANITE_RUNTIME_CHECKED outcome=unavailable reason=not_configured`: unsetting them is the switch back. A Granite failure (no Metal, a changed weights file, a timeout, a reply that does not hold) never fails, holds or reroutes a conversion, with the Harness profile or without: the page keeps its OCR text, and the log says why (`GRANITE_READ_FINISHED granite_reason=...`). When the runtime itself is gone (`granite_metal_unavailable`, `granite_weights_unavailable`, `granite_weights_mismatch`, `granite_runtime_unavailable`), Granite stays off until the service restarts. Check `GRANITE_RUNTIME_CHECKED outcome=available` at every start. Files already stored are not converted again: a new version or `again` uses Granite. A worker call takes about 1 to 3 seconds per page once the model is loaded (about 1 second), and the model's memory is about 4 GB at its peak.

### The watched folders

Add a folder in the web app: open `#folder` in the sidebar, press "Add folder" and pick the folder. The server starts watching it at once and watches it again after every start. A new, empty library whose pipeline is on takes no first folder until its owner and graph are set up ([install.md](install.md), "First start, in order", step 2). The web app can't stop a watch yet. To put the bytes elsewhere than `DATA_DIR`, add `BLOB_DIR` to `EnvironmentVariables` in the plist before the first folder, then load the agent again.

- Whoever can open the web app can see the names of the folders on this machine that the server's user may read, and can have the server take any of them in, after which its files can be downloaded from the app. So `ALLOWED_HOST` has to be a name only the owner's devices reach.
- A folder inside a watched folder, or one that holds a watched folder, is refused.
- The server only reads a watched folder. It never changes anything in it.
- The blob store holds a copy of every version of every file, and nothing is deleted from it. What a copy costs depends on where the blob store is:
  - On the same APFS volume as a watched folder, a copy is a clone. It takes no time and no room while the file stays as it is. Once the file is edited or deleted, the blob alone holds the old bytes, and takes their size. Unset, `BLOB_DIR` is in `DATA_DIR`, so this is the case when `DATA_DIR` is on the folder's volume.
  - Anywhere else, every copy takes the file's full size and the time to write it, so the blob store grows to at least the size of the watched folders. That is so on another disk, on another volume of the same disk, and on a disk whose file system can't clone, such as an external disk with HFS+ or exFAT. The log says it at the first such file, once for each reason each time the server starts: `Blob store: "..." was copied in full, not cloned: the file is on another volume than the blob store.`
  - A locked file, with Locked set in Finder, is always copied in full.
  - On a Mac a clone keeps the file's Finder tags, its quarantine mark and its Hidden flag, so a blob of a hidden file is hidden in Finder too. The bytes are the same either way.
  - A clone also keeps the mark of a file that was left out of Time Machine, with `tmutil addexclusion` or by an app. So a blob taken from such a file is left out of the backup, as the file is. Nothing in the app or the log says which blobs these are. Until the blob store takes the mark off its own copies, take it off by hand: `xattr -d com.apple.metadata:com_apple_backup_excludeItem <blob>` (it fails on a blob that doesn't have the mark, and changes nothing).
- Neither `DATA_DIR` nor the blob store can be inside a watched folder. Such a folder is refused in the app, with the reason.
- Back up the blob store together with `DATA_DIR` and the graph store (`GRAPH_DATA_DIR`): the Lake names a file's bytes by their hash, and the bytes of earlier versions are nowhere else. A copy by hand names all three folders and is made with the app closed (a copy taken while it runs can hold a history older than its log); `store backup` ([operations.md](operations.md), "Backing up and restoring") copies them together and checks every original.
- After a restore from a backup, or a move of `DATA_DIR` to another disk, every browser that synced before stops syncing and shows that the server's history was replaced, until you press **Load restored history** in it and confirm. Until then what it held stays readable but can't reach the server. Confirming deletes that browser's copy, which may be the only place that has changes the restored history lacks, so copy what you need first. When the browser finds changes that never reached the server, the page says how many there are at least. Move the current folder aside and copy the backup into an empty place; never copy it over the existing files, which keeps the file the server compares. Keep `DATA_DIR` on a local disk, not on a network, File Provider or iCloud-synced folder, whose files can change identity and stop every browser for nothing.
- Keep a copy of `DATA_DIR` before you update. Make it with the app closed. An update can migrate the pipeline's store (`mdfy-pipeline/door.sqlite3` in `DATA_DIR`) to its current schema (`SCHEMA_VERSION` in `apps/mdfy-pipeline/src/memory_os/door_store.py`) at its first start (`MIGRATION_STARTED` and `MIGRATION_FINISHED` in the log). Schema 11 adds the marks of the method beside each result and changes no note. A rollback to an earlier version then refuses that store (`unsupported_schema`) and the pipeline stays down: restore the copy of `DATA_DIR` taken before the update, as for any earlier schema change.
- A watched folder is an object in the Lake, under `#folder`, and every file is in it. The server remembers which object stands for which folder, and which of them it was asked to watch, in `watched-folders.json` in `DATA_DIR`. A folder that is no longer watched stays in the Lake with its files as they were.
- A folder you rename or move on the same disk stays the same folder once you add it at its new path. The log says which folder the server took it for, by its ID: `Folder watch: new folder <id> in the Lake.`, `Folder watch: folder <id> moved.` or `Folder watch: another directory replaced folder <id>.`
- A folder copied or moved to another disk keeps its files in the Lake when you add it at its new place once the old one is gone, and press **Same folder** in the window. The window offers that when at least one of the folder's known files is at the new place. The log then has a `FOLDER_REBOUND` line with the folder's ID and how many known files were found. Added while the old one is still there, it becomes a folder of its own, and every file is recorded a second time.
- Don't delete `watched-folders.json`. When it doesn't name a folder the Lake has files in, the server makes no pass, and the log names each such folder with its ID: `Folder watch made no pass over the watched folder ...: The server's list of the folders it has watched, watched-folders.json, doesn't name <id>, which the Lake has files in.` If the list is lost or damaged, take it from a backup of `DATA_DIR`, or write it again: one entry for each folder the log names, with that ID as `folderId`, the folder's path, `null` for `directory` and `true` for `asked` (an entry without `asked` is in the list but nobody asked the app to read it: its state is `not_asked` until the folder is added again in the app). Write it with the app closed: the server reads the list when it starts. If the file is missing, damaged or lists no folder, the log names no ID; `watched_folders` over MCP shows it with the code `list_unusable`, and the address of the folder's page ends with it.

  ```json
  { "folders": [{ "folderId": "<id>", "path": "/Users/<user>/Documents/Library", "directory": null, "asked": true }] }
  ```
- `upload-names.sqlite` in `DATA_DIR` is not safe to delete, unlike the next one: it holds the name each uploaded file came with, which decides whether the pipeline reads it, and without it past uploads follow their current names. The first worker start after the upgrade that introduced it converts every past upload the pipeline has not converted, by its current name, and, under the Harness profile, sends its text to the Harness jobs' provider when a rule allows it. A file that is not a record is renamed aside to `upload-names.sqlite.unreadable` and a new one is started.
- `watched-files.sqlite` in `DATA_DIR` is another matter: it can be deleted. It holds how each file looked when the server last read it, so that a pass reads only the files that changed. Without it, and after an update that changes its shape, the server reads every file once and changes nothing in the Lake, and the log says how many: `Folder watch: read 1204 files: 1204 with no record at that path.` That takes about a second for each gigabyte in the folder where the blob store can clone; elsewhere each file is also copied in full once more. A server that is running finds the file gone when it next has something to write to it, says so in the log, and reads every file then. A file that can't be read as this record is deleted by the server itself, with a warning in the log.
- macOS lets a program read Desktop, Documents, Downloads, iCloud Drive, a removable or a network disk only with the user's permission. It asks once, on the screen of the server's Mac, and names the program the LaunchAgent starts: `python3` with a version number in an installation with the updater, `node` without it. Until someone answers, the server does everything else, the log says `Folder watch made no pass over the watched folder: It hasn't opened yet. ...`, and adding the folder is refused after 10 seconds. After "Allow" the watch goes on by itself; a folder whose adding was refused is added again. If the answer was "Don't Allow", the reason is "The server isn't allowed to read it.": allow that program in System Settings › Privacy & Security, under Files & Folders or Full Disk Access. If the log still says so two minutes later, stop and load the agent again. Until then the server changes nothing in the Lake and tries again every minute.
- `Folder watch is held up: ...` means that the watch waits, and says for what: a disk that stopped answering, a long look or read, or its turn after other folders. It goes on by itself. If a disk that does not answer holds up the end of the server, the log says `EXIT_CUT` and the server is ended from outside. Nothing acknowledged is lost.
- `Folder watch made no pass over the watched folder: An empty folder is at its place.` in the log means that the folder's disk is probably out: plug it in, and the next pass, within a minute, goes on. If you emptied and remade the folder yourself, put a file into it whose name doesn't start with a dot. A folder with nothing but folders in it counts as empty. A protected install writes only `Folder unavailable.` for this and every other reason.

After a folder's first pass the log has one line such as `Folder watch: 1204 files in the folder; 1204 new, 0 moved or back, 0 new versions, 0 gone, 2 not read, 0 written too recently to record yet.`, followed by one line for each reason with the number of paths, such as `Folder watch: 2 not read: The server isn't allowed to read it.` The log names no file. The folder's page names the first 20 of them, with the reason, and has **Look again now**. A later pass writes its line only when it changed something or when the list of what it couldn't read changed. A change whose report macOS lost is taken up within a minute or so, and within about ten minutes in a folder with very many files.

### What can be built again, and what is lost

For the person who keeps the data. Each line was tried on an invented library in a copy: the app was stopped, one item set aside, the app started and left until it was quiet, and the result compared with an untouched copy by checksums, counts and three searches. The first half of the lines was tried on release 1.0.3, the rest (the lines of two workspaces, the answers' and the agents' day counts, the graph in use, `dependencies.json`, `mention-types.json`, `docling` and the key file) on the build that became 1.0.4. The models in these tests were stand-ins that answer at once and cost nothing, so what a rebuild or a day's limit means in money was not measured. Make a `store backup` first, close the app, and set files aside rather than delete them. `DATA`, `BLOB` and `GRAPH` are the three folders of the library (`DATA_DIR`, `BLOB_DIR`, `GRAPH_DATA_DIR`).

The app **starts without a word** when the originals, `models.toml`, `workspaces.json` or a graph store are missing (a missing graph store shows only in the graph's own state). A missing `watched-folders.json` shows on the folder's page and in `watched_folders`, but not in the log (see its row). It does not start, and says what is missing, only for the history, the store marks and a workspace's directory. A failed start has no page: the reason is in the launcher's status file in the state folder, and **Status** names it.

| What | Made again? | How, what it costs | What the app says when it is missing |
|---|---|---|---|
| `DATA/sync.sqlite` (the history) | No | Only from a copy. Everything after the copy is lost. | It does not start: `history_missing`, with the file's path. It creates no empty history. |
| `knowledge-os-store.json` in `DATA`, `BLOB` or `GRAPH` | No | The app does not make it. Tried for each of the three folders. | It does not start: `store_missing`, with the path of the missing file. |
| `BLOB/<64 characters>` (the originals) | Only where the file is still in a watched folder | With all 43 set aside, 30 came back by themselves, because their files were in the watched folders. 13 did not (uploads, and files no longer in a folder): the list shows them, but the server has no bytes for them. | Nothing. The overall status and the service state were those of the untouched copy. `store backup` names the missing originals, as `operations.md` says; this was not run here. |
| `DATA/models.toml` | No | Write it again by hand ([install.md](install.md)). | Nothing at start and no file is made. Search found nothing for all three of our queries (`vectors: not_configured`), and the graph says `model_not_configured`. The overall status did not change. |
| A key file named in `models.toml` | Not by the app | Put it back from your provider or your password manager. Tried by setting aside the key file of a stand-in model. | It starts and says it: the graph is `unavailable` with `key_missing`, search vectors are `failed`, and the operations status holds the index stage with `key_missing`. Search by words goes on, with fewer results. Nothing is made again until the file is back. |
| The speech model's weights file named in `models.toml` | Not by the app | Download it again at the pinned version. | Nothing at start. Recordings were not tried: the stand-in had no speech reading. |
| `DATA/workspaces.json` | By hand | With the app stopped, write `{"version": 1, "workspaces": [{"id": "<the folder's name in DATA/workspaces>", "name": "<its name>", "created": "<a time such as 2026-12-30T10:00:00.000Z>"}]}`, one entry for each workspace's folder; add each entry's `settings` again if it had any. Tried: with it written again the second workspace was served again with its folder and its three files, and its health was as before. The name it had is gone with the file; you choose one. | Nothing. The app starts, serves the default workspace alone and says nothing in the page or the log. The other workspaces' folders stay untouched in `DATA/workspaces/`. |
| `DATA/workspaces/<id>/` (a workspace's whole folder) while `workspaces.json` lists it | No | Only from a copy. | The whole server, the default workspace too, does not start: `WORKSPACES_INVALID reason=directory_missing workspace=<id>` in the log. Remove the entry from `workspaces.json` or put the folder back. |
| `DATA/watched-folders.json` | By hand | Take it from a copy, or write it again ("The watched folders" above): one entry for each folder, `{"folderId": "<the ID that the folder's page or `watched_folders` shows>", "path": "<its path>", "directory": null, "asked": true}`. Without `"asked": true` the folder is in the list but is not read (`not_asked`). Tried: with `asked` the folder was read again at once, 6 of 6 files, with no second version of any file. | The page and `watched_folders` say it: the folder's state is `stopped` with the code `list_unusable` and the words "The list of folders can't be used. The server's log has the reason." **The log has no reason**: with the file missing it has no line about the list (the lines of "The watched folders" above come only when the file exists and does not name the folder), so the pointer leads nowhere. No file is made, the folders are not read, and the page shows no path for the folder. For the files of that folder the processing record shows `not_watched`, not final, though notes and search were the same. A hand-written entry without `directory` is refused with `can't be read. No folder is watched.` in the log. Do not delete the file. |
| `GRAPH/graph.sqlite` (a graph in use) | No, and not in the same place | Lost for good: the graph's own record of what it stated from which note, the inbox of types with your decisions, the runs. What it already wrote into the library stays: in our library 4 persons, 8 tasks and 24 statements were the same afterwards. Setting it up again in the same place does not work: `prepare` and `owner` make a new, empty store, but `lake mark-test --with-files` refuses with `other_graph` ("A graph mark already exists here"), the graph run is refused with `store_not_bound`, and an answer asked with the graph finds nothing (`not_found`, graph `empty`). The ways out are a copy, or a new workspace into which the folders are added again, with every model call made again (this was not tried). | It starts. The graph says `graph_not_set_up`, the graph run is unavailable, and an answer asked with the graph is `not_found` where it was `answered` with the graph used. No file is made. After a new `prepare` the graph shows as available, and only the run says it is refused. |
| `DATA/upload-names.sqlite` | No | The names uploaded files came with are lost. Our library had no renamed upload, so the loss was not seen. By the code a new empty file appears at the first upload, and a damaged one is set aside as `.unreadable`. | Nothing at start, and no file is made. |
| `DATA/mdfy-pipeline/door.sqlite3` (notes, descriptions) | Yes, but not alone | **Set aside the whole `DATA/mdfy-pipeline` folder and the whole `DATA/search` folder, then start.** Setting aside only `door.sqlite3` (with its `-wal` and `-shm` files) and `search` does not work: the pipeline stops with `migration_failed`, and notes and search are empty, because the other files in that folder stay and the app does not create an empty store beside them. The message that comes with it advises restoring the copy made before the update, which is not the cause here. With every original present, the whole-folder rebuild took 213 seconds: 43 of 43 notes were made again, the text of 40 differed (other words in the descriptions), search found things but in another order. Every model call is made again, so it costs what the conversion and descriptions cost. | With the whole folder set aside the app starts and makes the notes again, saying nothing. With only the file set aside the pipeline reports `migration_failed`. |
| `DATA/search/index.sqlite3` | Yes | Made again by itself in 44 seconds; the three searches gave the same. Embedding costs as in "The search module" above. | Nothing is said. Results may miss notes until `index.complete` is true. |
| `DATA/search/answer_spend.sqlite3` (what written answers cost today) | Yes, empty | Made again at the start. The day's earlier cost is not in it, so the daily limit for answers starts from zero. In our test the stand-in answered at no cost, so how much a limit was exceeded was not measured. | Nothing is said. |
| `DATA/enrich-again-mcp.sqlite3` (what agents spent on "Enrich again" today) | Yes, empty | Not made at the start; made at the next agent's request. The day's count is lost, so the agents' limit starts from zero. Tried with the limit at 0.50: with the file, the request was refused (`mcp_daily_limit`, limit 0.5, spent 0.5); with the file set aside, it was accepted again. | Nothing is said. |
| `DATA/lake/` and `DATA/watched-files.sqlite` | Yes | Made again by themselves, with no difference from the untouched copy (30 rows in `watched-files.sqlite`). | Nothing is said. |
| `DATA/mdfy-pipeline/spending.json` (what descriptions and page pictures have cost today) | Not the count | A missing file counts as nothing spent: the day's limit begins again from zero. | Nothing is said. |
| `DATA/mdfy-pipeline/model-versions.json` | Yes | Made again by itself. | Nothing is said. |
| `DATA/mdfy-pipeline/dependencies.json` | Yes | Not made at the start. It came back by itself within about a minute of the next file going through the pipeline. | Until then the operations status shows the container runtime as `not_observed` and the model endpoints of the Harness as `reported`, where the file gave `ok`. Nothing else changed. |
| `GRAPH/mention-types.json` | Yes, by the command | The app does not make it. Run the fourth command of "First start", step 2 (`registry show --data "$G" --json > "$G/mention-types.json"`): the file it wrote was the same as the original but for the run's ID. | Nothing is said. By the guide, new descriptions lack the types of mentions until it is written again (not looked at here). |
| `DATA/mdfy-pipeline/docling/` | Yes | The app made the folder again at the start (ours was empty: the test read files by the earlier readers, without the Docling environment). A version whose description had failed was described again by the agent's request with the folder set aside. What a folder with real Docling receipts would lose was not tried. | Nothing is said. |
| `DATA/mdfy-pipeline/diagnostics/harness/` | Not by themselves | Not made again at start. Notes and search were unchanged. | Nothing is said. |
| `DATA/uploads/`, `BLOB/incoming/`, `index.lock`, `graph.lock` | Not needed | Set aside; the start was the same. `graph.lock` appears only once the graph runs. | Nothing is said. |

Outside the three folders: the key file and the speech weights are in the table above. The launcher's state folder (the settings of the updater and the launcher), the Docling and Granite environments, the container image and the LaunchAgent's file were **not tried**: the test was run on a Mac where the launcher is not installed. What is kept there is in [operations.md](operations.md) and the install guide; keep a copy of the state folder, and keep every `knowledge-os-g<N>` folder until you know which one is in use.

Not tried: setting a graph up again in a new workspace, `store restore` in part, the cost of rebuilt notes and of a day's limit on real models, writing `watched-folders.json` again by hand with a folder that has several watches, and a library with real Docling receipts.

### Check it before the other devices use it

On the Mac, `curl -s -o /dev/null -w "%{http_code}\n" -H "accept: text/html" http://127.0.0.1:8100/` prints 200. From another machine, an SSH tunnel (`ssh -L 8100:127.0.0.1:8100 <mac>`) lets you open `http://localhost:8100` and try the pages, sync between two browser profiles, and MCP before any address points at the server.

Then check the pipeline. Each start runs four steps, and the log has a line for each: `ENVIRONMENT_SYNC_STARTED` and `ENVIRONMENT_SYNCED`; `CONFIG_CHECK_STARTED` and `CONFIG_CHECKED` (the pipeline read `models.toml`); `MIGRATE_STARTED` and `MIGRATED`; then `SPAWN`. Before each step a `STEP_ENVIRONMENT` line (`step=sync`, `config_check`, `migrate`, `serve`) lists the names of the variables that step was given, never a value: the install steps hold no key and no model setting. Within a minute of the start the log has `MODEL_CONFIG_LOADED` (`origin=file`, the file's `config_sha256`, the layer), one `MODEL_JOB_CONFIGURED` for each configured job and one `MODEL_JOB_NOT_CONFIGURED`, with its reason, for each job that isn't; then, for the page model when it is set, `MODEL_ROLE_CONFIGURED`, whose `recipient` (`openai`, `loopback` or `other`) says where its requests go and `key_sent` whether the key goes with them; then `READY_VALIDATED`; then `WORKER_STATUS`, whose `page_model` says whether a page model is set and `text_model` whether descriptions take the Harness (`MEMORY_OS_DSH_PROFILE` is set). The first description adds `HARNESS_SANDBOX_CHECKED` (`outcome=verified`, or `refused` with the `check` that failed: `docker_missing`, `context_not_local`, `image_missing`, `image_mismatch`, `docker_unavailable`, `docker_timeout`). A repeated `STARTUP_FAILED` instead says what is wrong:

- `environment_sync_failed` without `detail`: the server couldn't start `uv`, most often because its folder isn't on the plist's `PATH`.
- `environment_sync_failed` with a `detail`: `uv` ran and failed, for example without network; `detail` says why.
- `invalid_model_config`, after one or more `MODEL_CONFIG_REFUSED` lines: the models file is wrong. Each line has a `reason` and, where it helps, a `config_path` (where in the file) or a `variable`. For example `key_literal_refused` (a key written as a string), `config_file_unsafe` (the file isn't a regular file owned by the server's user, or the group or others can write it), `customer_layer_cloud`, `job_without_egress` (a cloud job with no rule that allows it) or `legacy_variable_with_file` (an older setting beside a file). `STARTUP_FAILED` for it comes with no `MIGRATE` or `SPAWN` for that start when the check was the cause. A key that is missing or unsafe does not stop the pipeline: `MODEL_KEY_WAITING` names the provider and the number of jobs, `MODEL_KEY_CHECKED` says when it changes. Only a setup without a models file still refuses the start: a wrong page model setting, or `OPENAI_API_KEY` missing for an `https` endpoint (`key_missing`, `variable=NAME`), is the same refusal (`START_REFUSED` with `invalid_model_config` from the pipeline, exit status 6). The app keeps serving files, folders and the Lake meanwhile; its "Processing" column shows "Pipeline not running" with the reason in the hover.
- `model_config_check_failed`: the step that reads the file didn't end with a valid answer (a failure other than a refusal, more than 60 seconds, or output that isn't the expected JSON). `CONFIG_CHECK_EXIT` has the exit status. Run `uv run --locked memory-os config check --json --defer-env-keys` in `apps/mdfy-pipeline`, with `KOS_MODELS_CONFIG` set to the file's path, to see it.

Whisper, and the weights it needs, are checked only when a recording arrives, not at the start.

Last, add a folder holding one small PDF with selectable text and, with Whisper set, one short recording. Each row's "Processing" column reaches "Ready", or "Not enriched" when no description ran, and the file's page shows the note. A new, empty library takes this first folder only after its owner and graph are set up ([install.md](install.md), "First start, in order", step 2); until then the app says so and adds nothing. Hovering "Not enriched" shows why, and the log's `HARNESS_NOT_PUBLISHED` line gives the detail (`harness_reason`): `model_not_configured` without `MEMORY_OS_DSH_PROFILE` (`profile_missing`), without one of the two Harness jobs, under `owner` without `MEMORY_OS_DSH_PILOT_CAP_USD` (`pilot_cap_unset`), or when Docker or the image fails its check (`sandbox_unverified`); `egress_not_allowed` when the profile is not the layer (`profile_refused`), a Harness job is not as the example shows it or no rule matches its model (`route_refused`), or no rule lets this file's text, or a recording's transcript, go (`source_refused`); `section_map_unavailable` for a file an earlier reader converted instead of Docling. A recording that no `transcripts` rule allows shows "Not enriched" with `speech_text_not_authorized`. A recording shown as "Not read" whose hover says `media_not_configured` means the models file has no `recognize_speech` job (or, with no file, the running agent has no `MEMORY_OS_WHISPER_MODEL`); `media_dependency_unavailable` means the Whisper file, `ffmpeg` or `ffprobe` is wrong.

Changes made during this check stay in the history. **On an install that was set up** ([install.md](install.md), "First start, in order", step 3) start empty with `store new-store` and do not use the commands below: they delete the marks the launcher looks for, and the app would not start again. On an install that was not set up, stop the agent, wait until it is gone, delete what `DATA_DIR` holds except `models.toml` (the file is yours, not history, and the agent needs it at its next start), and load the agent again. Replace `<DATA_DIR>` with the `DATA_DIR` value from the plist, such as `/Users/USER/Library/Application Support/Knowledge OS`, and keep the quotes: the path has spaces. With `BLOB_DIR` set to a folder outside `DATA_DIR`, replace `<BLOB_DIR>` the same way; otherwise leave out its line. Each line runs only when the one before it succeeded, so a wrong label stops everything before anything is deleted. A graph store outside `DATA_DIR` (`GRAPH_DATA_DIR` names it) is not in the lines below: delete its folder too, also after an earlier reset that left it, or the new Lake's graph is refused `store_already_bound`. Set the graph up again afterwards with the four commands of [install.md](install.md), "First start, in order", step 2, before the first folder: the new library takes none until then. The `chmod` lets `rm` delete blobs of read-only files without asking:

```sh
plutil -lint ~/Library/LaunchAgents/<label>.plist &&
launchctl bootout gui/$(id -u)/<label> &&
while launchctl print gui/$(id -u)/<label> >/dev/null 2>&1; do sleep 1; done &&
chmod -R u+w "<DATA_DIR>" &&
find "<DATA_DIR>" -mindepth 1 -maxdepth 1 ! -name models.toml -exec rm -r {} + &&
chmod -R u+w "<BLOB_DIR>" && rm -r "<BLOB_DIR>" &&
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/<label>.plist
```

If `bootout` says `No such process`, the rest doesn't run and nothing is deleted. Either `<label>` isn't the `Label` in the plist (`plutil -extract Label raw -o - ~/Library/LaunchAgents/<label>.plist` prints it), or the agent isn't loaded: load it with the commands under "Create the log folder, then load the agent", and run the block again. If a line after `bootout` fails, the server stays stopped; fix that line and run the remaining lines by hand.

The server then watches no folder: add the folders again. Then clear the site data of every browser that synced during the check: a browser that synced with the old history stops syncing until its copy is cleared ([development.md](development.md), "Data").

### HTTPS and the reverse proxy

The other devices need an `https` address: Safari keeps the Lake on the device only for `https`, and a plain `http` address leaves it with a copy in memory. Put a reverse proxy on the same Mac in front of the server. It must:

- end HTTPS with a certificate the devices trust
- keep the request's `Host` header, so the server sees the name in `ALLOWED_HOST`
- pass WebSocket connections on, for `/sync`
- not write the query of `/sync` into a log: with access keys on, the browser's key is in it, because a WebSocket can't carry a header. Knowledge OS's own log drops every query

It must also accept connections only from the private network ("Before you start" above). Two setups do all of this.

**Tailscale Serve alone.** `tailscale serve --bg http://127.0.0.1:8100` gives the server an `https` address under the Mac's Tailscale name, such as `mac-name.tail1234.ts.net`, with a certificate Tailscale provides. Only devices in the same Tailscale network reach it. Put that name in `ALLOWED_HOST`. This is the simplest setup and the one development uses ([development.md](development.md), "Other devices").

**Your own domain.** For a name of your own, such as `knowledge.example.com`, point its DNS at the Mac's Tailscale address, let Tailscale Serve pass TCP port 443 on to a reverse proxy on `127.0.0.1`, and let the proxy end HTTPS. Let's Encrypt's usual challenges need the name to be reachable from the internet, which a private name isn't, so the certificate has to come through the DNS challenge. With Caddy that takes a build with your DNS provider's module and an API token for that provider:

```
{
  default_bind 127.0.0.1
  https_port 9443
  auto_https disable_redirects
}

knowledge.example.com {
  tls {
    dns <provider> {env.DNS_API_TOKEN}
  }
  reverse_proxy 127.0.0.1:8100
}
```

Caddy keeps the `Host` header and passes WebSockets on by default. Keep the API token out of the Caddyfile and out of any repository.

Opening a citation into a large original can take up to 90 seconds on a slow disk. A client or a proxy with a shorter limit than that (60 seconds is usual) ends the request first.

## Workspaces

One server can hold several workspaces ([model.md](model.md), "Workspace"). The install's own `DATA_DIR` is the default workspace, and nothing in it moves.

- `<DATA_DIR>/workspaces.json` is the registry, written by the server when the first other workspace is made (from the app or `POST /workspaces`; see [install.md](install.md)). Each workspace besides the default has its directory `<DATA_DIR>/workspaces/<id>/` (mode 700) with the same contents as `DATA_DIR` has: `sync.sqlite`, `lake/`, `watched-folders.json`, `uploads/`, `mdfy-pipeline/`, `search/`, `blobs/`, `graph/` and, once its owner puts one there, its own `models.toml`.
- `BLOB_DIR` and `GRAPH_DATA_DIR` apply to the default workspace only. Another workspace's blob store and graph store are always inside its directory. The server refuses to start when the default's `BLOB_DIR` or `GRAPH_DATA_DIR` is inside `<DATA_DIR>/workspaces/`.
- The children of a workspace other than the default get the server's environment without any `MEMORY_OS_*` name except the shared runtime paths (Docling, Whisper, pandoc, the note format). The optional graph interval is described under “The graph run”. The pipeline settings are an entry's `settings` in `workspaces.json`, edited by hand while the server is stopped: `MEMORY_OS_DSH_PROFILE`, `MEMORY_OS_DSH_PILOT_CAP_USD`, `MEMORY_OS_DSH_OWNER_DIAGNOSTICS_DAYS`, `MEMORY_OS_MENTION_TYPES_FILE` (an absolute path inside that workspace's directory) and `MEMORY_OS_HARNESS_NOTE_FORMAT`, all string values. A profile needs a pilot cap in the same entry. The values are checked at the start: a cap is a positive number, a profile is not empty, the diagnostics days are 1 to 7, the note format is `1` or `2` and the types file resolves inside the workspace's directory; a bad value stops the start as below. A new workspace has no `models.toml` until its owner writes one at `<data directory>/workspaces/<id>/models.toml`, and nothing of it leaves the Mac until then. Without these settings its descriptions send nothing; its other models come from that file. There is no route for the settings.
- A file that does not follow these rules, or a workspace whose stack fails to build, stops the whole server before it listens, the default workspace included, with `WORKSPACES_INVALID reason=<code> workspace=<id or ->` in the log. To recover, stop the server, then fix what the line names (that workspace's directory or its entry's settings), or remove its entry from `workspaces.json` (its directory stays on disk and is not served), and start again. Before the next update move that directory out of `DATA_DIR`: its store is not brought to the new schema, and the check after the update would fail on it.
- A browser asking for the page of an ID that is not registered gets the web app's "no such workspace" page with status 404; other callers get a JSON 404.
- Every workspace's data is under `DATA_DIR` (and the default's `BLOB_DIR` and `GRAPH_DATA_DIR`, if set apart), so a backup of those holds all workspaces, and restoring one restores all. After a restore every browser of every workspace stops syncing until **Load restored history** is pressed and confirmed in it, which deletes that browser's copy (copy what you need first); move the current folder aside and copy the backup into an empty place.
- Memory: each workspace has its own pipeline and search children, and the search child loads its own embedder and reranker weights. Memory grows by that much for each workspace. An idle workspace costs its children's memory and its disk.
- Agents connect to a workspace at `https://<name>/w/<id>/mcp`; the default stays at `/mcp`. Spending is each workspace's own: its caps are in its `models.toml` and its settings, so the Harness's ceiling over the server is the sum of the workspaces' caps.

## After a crash or a restart

If the server stops, launchd starts it again within seconds.

A LaunchAgent runs only inside a user's session, so after a restart the server, and a reverse proxy or VPN running as LaunchAgents, start only once that user is logged in. For a Mac that should come back on its own after a power cut, turn on automatic login for that user. macOS doesn't allow automatic login while FileVault is on, so this means choosing between the two: with FileVault on, the Mac waits at the password screen after every restart until someone logs in at the machine. A planned restart can skip that once with `sudo fdesetup authrestart`.

Check the result with a real restart.

## Update

An update installs one commit of `main`. The second line prints the running commit: write it down first, as the way back.

```sh
cd ~/Applications/knowledge-os
git log --oneline -1
git fetch && git checkout <commit>
pnpm install --frozen-lockfile && pnpm build
(cd apps/mdfy-pipeline && uv sync --locked)
(cd apps/search && uv sync --locked)
launchctl kickstart -k gui/$(id -u)/<label>
```

The server restarts in a few seconds. The two `uv sync` lines, for the pipeline and the search module, are quick unless a `uv.lock` changed. When a module's `uv.lock` changed, its `uv sync` line downloads the new packages, which needs the network and can take minutes; without it, the server's start would do that download. A new Docling runtime or a new pinned Harness image is a step of its own, done before the restart ([install.md](install.md), "Update"): the pipeline refuses an image other than the pinned one. Every device loads the new version the next time it reloads the page, because the server asks browsers to check every file for changes.

### An update that changes the Lake's tables

Some updates change the tables each device builds from the Lake's history, without changing an event or a stored value; the update that made a new link cost the same however many links an object has, by adding three columns and an index to `relation_ends`, is one. The tables are kept in a file named by a fingerprint of their definition, so the new version finds no file of its own at its first start and builds its tables again from the history, on the server and in each browser at its next load. That takes as long as replaying the whole history, about 4,200 events a second on a recent laptop (61,000 events in 15 s), and the server starts answering only once it is done, so plan the start for a quiet time and measure it on a copy of `DATA_DIR` first.

The earlier version's tables stay on disk beside the new ones, in `DATA_DIR/lake/<history>/<store>/`: the files `state<fingerprint>@6.db`, the earlier one with the older modification time. It is complete as of the update, and it is no longer read. Keep room on disk for both files, and keep the earlier one until the new version has started and been checked (see "Check it before the other devices use it"). Then delete it, so that going back can't read it (see "Going back"). The first line lists the files, newest first: keep the first and delete the earlier one.

```sh
ls -lt "$DATA_DIR"/lake/*/*/state*@6.db
rm "$DATA_DIR"/lake/<history>/<store>/state<earlier fingerprint>@6.db
```

## Going back

Run the update with the commit written down before it.

The data stays as it is. A newer version may have written events that the older one can't read, and then the older one can't load the history. For a safe way back, stop the server before the update and copy `DATA_DIR`. Going back then means the older commit plus that copy, and every change made after the update is lost.

After an update that changed the Lake's tables (see "An update that changes the Lake's tables"), the older version, started again, opens its own tables file if it is still there and reads it as current, without any change made since the update. So go back only once that earlier file is deleted. The older version then finds no tables file of its own and builds its tables again from the history at its first start, with every change made since the update, which takes as long as that rebuild took after the update.

## A new device

The first time a device opens the app, it downloads the whole history, which can take minutes for a large Lake. A reload in the middle stops the download, and the device picks it up again on its next open. Changes made on that device before the download finished can be lost by such a reload, though (`docs/architecture.md`, "Starting after a pull stopped halfway"), so let it finish before making changes there.

Agents connect to `/mcp` on the same address, for example Claude Code:

```sh
claude mcp add --scope user --transport http knowledge-os https://knowledge.example.com/mcp
```

The endpoint refuses requests that carry an `Origin` header, so command-line and desktop clients work and web pages don't ([mcp-schema.md](mcp-schema.md) describes the tools).

The front page has a line for agents, hidden from people, that points to `/mcp` and to `/llms.txt` (`apps/web/public/llms.txt`), which says how to connect. In the MAR-155 runs, against a local copy over plain HTTP, Claude Code fetching the address with its shell followed these to the endpoint. Claude Code's WebFetch and other clients' fetch tools are not checked on an installed copy's HTTPS address.

## A release that the page installs

Every installation that `setup` made asks GitHub once a day for the latest release, and offers it when the installed commit is an ancestor of it. So whoever makes a release:

1. Puts a tag `v<major>.<minor>.<patch>`, without a suffix or leading zeros, on a commit of `main`, and pushes both. `main` is never rewritten: an installation on a commit that left it is offered nothing.
2. Runs `gh release create <tag> --generate-notes`. A draft or a prerelease is offered to nobody. The page links to the notes, so what a person has to know before the update stands in their first lines: the package that an installation builds for itself has no `--risk`.
3. Checks on an installation of the release before it that **Check now** offers the new one and **Update now** installs it.

The button does not install a release that needs something put in place by hand: another Harness image, another Docling or Granite runtime, or other weights for them. The page then gives only the link. `BY_HAND` in `apps/updater/release.py` names the files where these are pinned; the installed version decides by its own list, so a new kind of such a step has to stand there one release earlier. A release built with a Node or uv that the installed tools can't replace is refused at the press (`tool_unsuitable`): those go by `KWIZ.command`.

## Operations without Terminal (SPEC-324)

The person who runs the copy has [the operations guide](operations.md). For whoever builds a package and installs the updater:

- `apps/updater/build_package.py` makes a package folder: the code bundle (`git bundle` of the commits after the prerequisite), its checksum and the
  release manifest (commit, prerequisite, schema identities before and after, migrations, image and lock changes, rebuild estimate, risks,
  space and downloads).
- `apps/updater/e2e/` holds the end-to-end checks of the updater (a real update, a kill and its recovery, repeated start failures) on a fresh protected synthetic store. They need a built checkout, so `python3 -m unittest test_updater` does not collect them; `apps/updater/e2e/e2e_common.py` lists the prerequisites and how to run each (`E2E_WORKTREE` and `E2E_WORK` are optional).
- `Restore.command` (beside them, with the same `update.conf`) runs `updater.py restore`: the idempotent restore of a half restored web build folder, as the last resort before the documented backup restore.
- `Update.command` and `Status.command` (with `update.conf` beside them: clone, state directory, plist, package folder) copy the updater into
  `<state>/updates/<update ID>/` and run that copy. On an install that `setup` made (SPEC-329) they stand in `<state>/commands`, `KWIZ_PACKAGE` of its
  `update.conf` names the folder a new version is put into (`commands/package`; a second `setup` keeps the path), and an accepted package replaces the
  files of `commands` with the launcher; the former ones stay in `<state>/updates/<update ID>/former-commands`, and a rollback returns them. The first package that carries the launcher asks, once, to change the LaunchAgent's
  `ProgramArguments` (the launcher calls the server) and `KeepAlive` (`{SuccessfulExit: false}`: a graceful stop or a server that stopped
  itself for a repeating failure is not restarted). Every other key stays as it was; the old plist is kept beside it as `*.before-launcher`.
- **Update now** on the page (SPEC-360) runs the same update. The server starts `updater.py release look` once a day, which gets the latest release ready in
  `<state>/release` (a git repository of its own, the package, and `look.json`), and `updater.py release install <commit>` for a press, which writes
  `<state>/update-request.json`. The agent `<label>.backup` takes it (`take_update` in `care.py`), also where no disk was chosen for the copies: it runs
  `updater.py update --auto --over-pages` from `<state>/updates/<update ID>/`, with no window and without waiting for open pages. How it ended is in the journal
  there, or, when it was refused before that, in `<state>/update-answer.json`.
- `Update.command` copies `release.py` and `care.py` too; `care.py` is the daily copy ([operations.md](operations.md#copies-by-themselves)). Every run of the updater on an install that was set up ends by making the files that are missing in `~/Knowledge OS`; `setup` and Update also bring the LaunchAgent `<label>.backup` up to date when a disk is chosen. After an update whose updater is of an earlier version the launcher makes the files (`care.py refresh`). `updater.py disk` is the window «Копия на диск», `updater.py status --words` is «Состояние».
- While `<state>/update-incomplete` exists and no updater is running, the launcher refuses to start the server, runs recovery and
  starts the server after it. An updater, a recovery and a "Status" run take one lock (`<state>/updater.lock`, a file lock the system
  drops with the process): a second update is refused; the launcher that the updater itself started with `launchctl bootstrap`
  starts the server beside the live update (`START_DEFERRED`) and the updater checks it; a recovery that is already running is waited for.
  The recovery puts the copy back only when the new version has run on the store: the journal says so from `starting` on, or the store's files are no longer
  as they were when the copy was made (`store` in the journal's `snapshot`). Without that the disk of the copies is not asked for. A copy on a
  disk that macOS keeps from the launcher is put back by the agent `<label>.backup`, which the launcher asks for one look (`SCHEDULE_ASKED`).
  The update installs with the documented steps, `pnpm install --frozen-lockfile`, `pnpm build` and `uv sync --locked --project <module>`
  for each module with a `uv.lock` (`pnpm` and `uv` are taken from where `setup` or the upgrade recorded them in `setup.json`, else from the command's `PATH`, the LaunchAgent's
  `PATH`, `/opt/homebrew/bin`, `/usr/local/bin` or `~/.local/bin`; Node is the recorded one, else the app's own. A missing tool, or one the new
  version cannot use, is named before anything stops; the network is used),
  and the check fails when the Web build or a module's Python environment is missing.
- What the journal, the marker and the pointer of the store say is on the disk itself (`F_FULLFSYNC`, for the file and for its folder) before the next step
  begins. A new file on which such a decision rests is written with `atomic_write` of `updater.py` or `write_atomic` of `store_copy.py`.
- A package's downloads are `URL|BYTES|SHA256` in `build_package.py --download`; the updater fetches each into
  `<state>/downloads/<update ID>/`, checks size and checksum before any change (a mismatch refuses the package), and names the folder to
  the install commands as `KWIZ_DOWNLOADS`.
- The release the app shows is the commit of the clone, read by the launcher at each start and passed to the server as `KWIZ_RELEASE_COMMIT`: after a
  first install, an update and an update by `git` alike. The launcher is a copy in the state directory: an install whose launcher is older than
  this shows the last update's commit until `setup` has been run again and the app then restarted once more. The updater writes `<state>/release.json` (commit and manifest digest); while the clone is
  at that commit the launcher passes the digest too, as `KWIZ_RELEASE_MANIFEST_DIGEST`. A rollback writes the previous release back.
- While `<state>/intake-paused` exists the server accepts no upload, starts no graph run or retry, makes no pass over a watched folder and reads no file in it, sends no
  index delivery and writes no answer. A browser's change is held unacknowledged until the marker goes (`SYNC_PUSH_HELD`), and no browser is
  refused for good meanwhile. MCP changes and the other requests that store something are refused with "The app is being updated. Try again in a
  few minutes." or the same in the tool's own form. Reading and search go on. An ordinary rollback keeps a workspace's backend ID when the failed
  version added nothing to its history. A protected rollback keeps the store itself when neither the history nor a store's schema changed. In every
  other case the returned history gets a new ID, and the held change stays in the browser. A server that can't read a held change refuses it
  (`SYNC_REFUSED`, reason `event_unreadable`), and that page stops. The pipeline worker starts no unit (the server gives it the same marker as `MEMORY_OS_PAUSE_FILE`, derived from `KWIZ_UPDATER_STATE`: the protected profile refuses `MEMORY_OS_*` names in the server's own environment, so the launcher does not set it).
- The server reads `KWIZ_UPDATER_STATE` (the state directory), `KWIZ_RELEASE_COMMIT` and `KWIZ_RELEASE_MANIFEST_DIGEST` for the Operations view.
  The settings of the retries and stops are listed in `AGENTS.md`, "Logs".
- `ops.json` (beside `update.conf`, copied once into the state directory) holds what the update commands need: `clone`, `profile` (the
  first data generation's profile file), `backup_index`, `python` (the pipeline module's interpreter), `server_url` (read only by a protected install; an ordinary install takes the port from the plist at each command), `tmpdir`,
  `max_age_seconds`, `check_wait_seconds` and an optional `web_dir` (the Web build the check looks for). The first update writes `commands.json` and installs `ops.py` from the package.
  A restore writes the snapshot into new empty roots under `<state>/generations/g<N>`, then switches `<state>/generation.json`; the launcher
  starts the server with that profile and its three roots. The failed generation stays until the owner removes it.
- After a passed check the update removes the superseded Lake table files: in each store's folder under `lake/<history>/<store>/`, every
  `state<fingerprint>@6.db` but the newest, with its WAL files, from a list made afresh after the check; nothing else is removed. The check
  waits (`check_wait_seconds` in `ops.json`, 600 by default) for the server to listen, for the migrations to finish (the stores have the
  schema identities the new code pins) and for every service to report with its start count, and reads the stores through the WAL. The Harness runs of the graph keep their scratch inside containers, which the existing
  sweep of labelled containers and volumes removes; the graph run has no scratch directory on the host, so only the backup's scratch
  carries an ownership mark.
- `index` "Retry now" (SPEC-324, A5): the vector job of the search child probes at once (`POST /v1/vectors/retry` on the child,
  loopback and token as its other routes) and every note whose sending failed is sent again at once. The child answers `probing` when
  a job waited, else `nothing_to_probe`; `retry_group` answers `not_available` only when search is disabled or not running.
