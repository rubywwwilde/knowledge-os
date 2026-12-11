# Deployment

How to run an installed copy of Knowledge OS for daily use on a Mac that is always on, separate from the development setup in [development.md](development.md). The installed copy has its own clone of the repository at one commit, its own data outside the repository, and changes only when its owner updates it.

## Before you start: who can reach it

Knowledge OS has no sign-in yet. Whoever reaches its address can read and change everything in the Lake, and call the MCP tools. So the address must be reachable only by the owner's devices. Don't expose it to the internet.

A name that resolves only inside a private network is not enough on its own: anyone who knows the Mac's public IP can still connect to an open port. What keeps others out is where the proxy listens. Either it listens on `127.0.0.1` and a private network such as Tailscale passes connections on to it (Tailscale Serve does this), or it listens only on the Mac's address in that private network. See "HTTPS and the reverse proxy" below.

The server itself listens on `127.0.0.1` only and answers only requests addressed to `localhost`, `127.0.0.1`, `[::1]` or the one name in `ALLOWED_HOST` (`apps/server/src/LocalOnly.ts`). A reverse proxy on the same Mac carries requests from the other devices to it.

## What runs

One server process answers everything on one port:

- the built web app, from `WEB_DIR` (`apps/server/src/WebApp.ts`)
- `/sync`, a WebSocket through which every browser syncs its copy of the Lake
- `/mcp`, the MCP endpoint for agents such as Claude Code, with a tool that searches the notes by words and meaning
- `/content/<content ID>`, where a file's page downloads the file's bytes from the blob store
- `/folders`, where the web app lists the folders on the server's disk and has the server watch one
- `/files`, where the web app uploads a file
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

## Install

The commands in this document are for bash or zsh. If the Mac's login shell is another one, such as fish, run `bash` first.

### Node and pnpm

Knowledge OS needs the Node major that `engines.node` in `package.json` names. If the Mac's default Node is older, or other services rely on it, give Knowledge OS its own Node instead of upgrading the shared one.

Homebrew's versioned formula, such as `node@24`, installs next to the default Node but shares Homebrew's libraries with it (`libuv`, `simdjson`, `sqlite` and others). Installing it can upgrade those libraries under the Node that is already there. Node's official build for macOS links against no Homebrew library, so it can't break anything else:

```sh
V=v24.x.y   # the latest 24.x from https://nodejs.org/dist/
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

The server converts files to Markdown with the Python pipeline in `apps/mdfy-pipeline`, which it starts through `uv` ([development.md](development.md), "The pipeline"). Install `uv` ([docs.astral.sh/uv](https://docs.astral.sh/uv/)); nothing converts without it. For audio and video also install `ffmpeg`, which brings `ffprobe`, for example with Homebrew. Then, in a new terminal, so that a newly installed `uv` is found, print the folder each one is in, for the plist's `PATH` below. A `.` instead of a folder means the program isn't installed; leave that one out of `PATH`:

```sh
dirname "$(command -v uv)"
dirname "$(command -v ffmpeg)"   # only with audio and video
```

Install the pipeline's environment once by hand, while the Mac is online. It downloads Python 3.14 when the Mac has none, and the pipeline's packages, which takes minutes. Without this step the server's first start does the same download, logs only `ENVIRONMENT_SYNC_STARTED` while it waits, and, if that takes more than 10 minutes, gives up and starts over:

```sh
cd ~/Applications/knowledge-os/apps/mdfy-pipeline
uv sync --locked
```

### The search module

The server starts a second Python program, the search module in `apps/search`, in an environment of its own. It finds notes by words with nothing more installed; for meaning it needs a local copy of the multilingual embedding model BGE-M3 (a sentence-transformers folder), which the server never downloads: the module runs offline. Install the module's environment once by hand, while the Mac is online. **The first sync downloads torch**, a large package, besides the module's other packages, which takes minutes; without this step the server's first start does it, logs only `ENVIRONMENT_SYNC_STARTED` while it waits, and gives up after 30 minutes:

```sh
cd ~/Applications/knowledge-os/apps/search
uv sync --locked
```

Put the model's folder on the Mac and add `SEARCH_EMBEDDING_MODEL` to the LaunchAgent's `EnvironmentVariables`, below, with its absolute path (or declare a local `sentence-transformers` provider for the `embed` job in `models.toml`). `SEARCH_RERANKER_MODEL` is its counterpart for the `rerank` job; this module does not run a local reranker yet, so that job is `failed` with `job_not_run`. Without either, search answers by words and exact terms only. The path is never logged. `SEARCH_DISABLED=true` starts no search module.

**Cloud jobs.** Which models serve the module's two jobs, vectors for meaning (`embed`) and a reranker that orders the best passages (`rerank`), and with which key, is read from the instance's `models.toml` in the data directory, the same file the pipeline reads (`docs/models.example.toml` shows a cloud provider with `protocol = ["embeddings", "rerank"]`, the two jobs and the rule for search). **A cloud job sends the text of notes and of queries to its provider, so declare one only on an instance of invented data**: the file's layer must be `synthetic` and a rule must name `text`, `transcripts` and `queries`; the owner's own data and a customer's material never go to one. The provider's key is never in the server's environment or in the repository: the provider's `key` in the file names `<key file>`, a regular file (not a link) of the server's user outside the repository with mode `0600`, holding a line `<KEY_NAME>=<key>`, or a Keychain item. The server passes the file's path to the module as `KOS_MODELS_CONFIG` and nothing else of it, and never reads the file; the module reads the file and the key itself, through the pipeline's `model_config.py`, and logs neither the key, the paths nor the names. `uv run --locked memory-os config check` in `apps/mdfy-pipeline` shows search's two jobs beside the pipeline's, with the key's state and what leaves this Mac. A change of the file reaches the module at its next start. A key that is missing or unsafe fails the module's cloud jobs alone and the pipeline starts; a fault of the file fails both. A job that cannot be reached or refuses costs the answer only its part: words still answer, and `engines` says why. The variables `SEARCH_EMBED_JOB`, `SEARCH_RERANK_JOB`, `SEARCH_KEY_FILE` and `SEARCH_KEY_NAME` of the first wiring are retired: the server passes none of them, and logs `SEARCH_VARIABLE_RETIRED` with the name of each that is still set in its environment, so remove them and declare the jobs in the file. Keep real paths, key names and machine names out of the repository; write them only on the machine. The index is in `DATA_DIR/search`: it is derived from the pipeline's notes and the Lake and can be deleted while the server is stopped; it is rebuilt at the next start, which takes as long as the notes and, with the model, the vectors take (about 34 passages a second on the GPU, about 12 on the processor).

### The graph run

The "Update graph" button in the Library runs the graph module once. Set `GRAPH_DATA_DIR` in the LaunchAgent's `EnvironmentVariables` to the absolute path of the graph module's store (outside `DATA_DIR`'s own files), and declare the `extract_graph` job in `models.toml` with its key referenced by a file or the Keychain; a key given by a variable is refused for this button. Set up the store once with the module's `prepare`, `owner` and `lake mark-test` commands (SPEC-069). The button says in words why it is not offered. A run sends the text of notes to the job's provider, so use it only on an instance of invented data. The server stops a run at its own shutdown and after two hours; pressing again goes on where it stopped.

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
    <key>SEARCH_EMBEDDING_MODEL</key>
    <string>/Users/USER/Models/bge-m3</string>
    <key>PATH</key>
    <string>/Users/USER/.local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin</string>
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

launchd gives a LaunchAgent only `/usr/bin:/bin:/usr/sbin:/sbin` as its `PATH`, and expands neither `~` nor `$HOME`. So write `PATH` out in full: the folders printed in "The pipeline's tools", then those four. The example has the usual folders of `uv`'s own installer and of Homebrew; use the ones printed instead. Without `uv` on it the server runs and takes files in, but converts none: the log repeats `STARTUP_FAILED` with the reason `environment_sync_failed` and no `detail`.

Create the log folder, then load the agent:

```sh
mkdir -p ~/Library/Logs/Knowledge\ OS
plutil -lint ~/Library/LaunchAgents/<label>.plist &&
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/<label>.plist
```

The server creates `DATA_DIR` on first start. It refuses to start when `WEB_DIR` holds no `index.html`, and the log says why.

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
| `[jobs.NAME]` | `read_pages` (pictures: scans, photos and diagrams in documents, every PDF page that is a scan or holds a picture or a drawn shape, as one image of the whole page, and for HTML and EPUB the text near each picture), `harness_generate` and `harness_review` (the Harness passes that describe each note: a summary, contents and facts; the note's text goes to the provider; both are required for a description to run, and the review job may differ from the generation job), `recognize_speech` (audio and video, recognised on the Mac) and `embed` (search) and `answer` (the short answer search writes from the passages it found, with `spend_cap_per_answer` and `spend_cap_per_day` in USD; the question and the passages go to its model, so a cloud model needs a rule naming `text`, `transcripts` and `queries` with `sources = "all"` and the model, and without the job the search page shows no answer block). `use = ["provider:model"]` names one entry; `use = []` turns the job off. |
| `[[egress]]` | What may leave the Mac: to which provider and model, for which layers, which material (`text`, `pages`, `transcripts`), from `all` or `listed` sources (raw SHA-256 digests; `shasum -a 256 <file>` prints one). A job on a cloud provider needs a rule that can match it, or the start is refused. A recording's transcript reaches any model, a local one too, only by a rule that names `transcripts`; without one the recording keeps its transcript and its description ends `speech_text_not_authorized`. |

Run `uv run --locked memory-os config check --config "<DATA_DIR>/models.toml"` in `apps/mdfy-pipeline` before the start: it says which model does each job, whether each key is found, and what leaves the Mac ("Nothing leaves this Mac." when nothing does), and it prints every reason the file is refused. It never prints a key, a key file's path, a Keychain name, a weights path or an address.

A job that is not configured, or that a rule does not allow, is logged with its reason, never hidden: `MODEL_JOB_NOT_CONFIGURED` at the start, and `MODEL_JOB_NOT_RUN` for an item. Agree with the owner which recipient each job's provider is before you write the file: a text model sees the text of every file in the watched folders (the files already there at the first start, every later version, and every upload), a page model the pages and pictures above of the same files, and a model that describes recordings the transcripts the rules allow.

Download the Whisper file into the install's own folder, next to its Node, and check its digest. The last line prints `OK`:

```sh
F=~/.local/share/knowledge-os/models/ggml-large-v3-turbo.bin
mkdir -p "$(dirname "$F")"
curl -fL -o "$F" https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo.bin
echo "1fc70f774d38eb169993ac391eea357ef47c88757ef72ee5943879b7e8e2bc69  $F" | shasum -a 256 -c -
```

Then the weights of the local provider of `recognize_speech` are `/Users/USER/.local/share/knowledge-os/models/ggml-large-v3-turbo.bin` (`protocol = "whisper-cpp"`, `weights = "..."`, and `gpu = true` to recognise on the Mac's GPU: without it a recording near two hours doesn't finish inside the pipeline's 20-minute limit). The pipeline refuses any other file than exactly 1,624,555,275 bytes with SHA-256 `1fc70f774d38eb169993ac391eea357ef47c88757ef72ee5943879b7e8e2bc69`.

Keys are never written in the file, the plist or a command line. A provider names where its key is kept, and a key written as a string is refused (`key_literal_refused`). Each provider's key goes only with that provider's requests; a local provider has none. Three references:

- `key = { keychain = { service = "KEYCHAIN_SERVICE", account = "KEYCHAIN_ACCOUNT" } }`: the macOS Keychain, on a Mac with a logged-in user. Create the item so that `/usr/bin/security` may read it without a prompt. `security add-generic-password -s KEYCHAIN_SERVICE -a KEYCHAIN_ACCOUNT -w -T /usr/bin/security` asks for the key without showing it; an item that needs an access prompt is read as missing after 5 seconds, at every start, until it allows `/usr/bin/security`.
- `key = { file = "/Users/USER/.config/knowledge-os/secrets.env", var = "OPENAI_API_KEY" }`: a file with lines `NAME=value`, outside the clone, a regular file owned by the server's user with mode 600. Use this on a Mac that runs with no logged-in user. These commands ask for the key without showing it, so it stays out of the shell's history:

```sh
mkdir -p ~/.config/knowledge-os
printf 'Key: '; read -rs KEY; echo
(umask 077; printf 'OPENAI_API_KEY="%s"\n' "$KEY" > ~/.config/knowledge-os/secrets.env)
chmod 600 ~/.config/knowledge-os/secrets.env
unset KEY
```

- `key = { env = "OPENAI_API_KEY" }`: a variable in the server's own environment, such as one in the plist's `EnvironmentVariables`. The server hands the pipeline only the variables the file names, and no install step sees it; but the plist is edited, copied and shown to others while a Mac is set up, so prefer the Keychain or a file. `node --env-file` is no longer needed for a key: the file a key reference names is read by the pipeline itself.

Load the agent again after a change, as in "The LaunchAgent" above. A key that can't be obtained refuses the start, and the log says which job and provider.

With **no** `models.toml`, the older variables for pictures, recognition and the key still work. The retired text variables (`MEMORY_OS_TEXT_MODEL`, `MEMORY_OS_TEXT_ENDPOINT`, `MEMORY_OS_SPEECH_TEXT_*`, `MEMORY_OS_DIRECT_TERRA_SUMMARY`) enrich nothing and are logged `job_retired`; a description needs a models file with the Harness profile: `MEMORY_OS_PAGE_MODEL` and `MEMORY_OS_PAGE_ENDPOINT`, `MEMORY_OS_WHISPER_MODEL`, `MEMORY_OS_WHISPER_GPU`, `OPENAI_API_KEY` for an `https` endpoint, set in the plist's `EnvironmentVariables` (the server passes `OPENAI_API_KEY` to the pipeline only when a role has an `https` endpoint). The start log then says so (`origin=env`). With a file, some of them override one job each and are logged `origin=env`; the restricted-mode and speech-consent variables are refused beside a file. The [pipeline's instructions](../apps/mdfy-pipeline/AGENTS.md) describe every setting.

### Local HTML and EPUB conversion

Install Pandoc to process `.html`, `.htm` and `.epub` from uploads or watched folders. Add `MEMORY_OS_LOCAL_DOCUMENT_PANDOC` to the LaunchAgent's `EnvironmentVariables` with the absolute path to the executable. The bundled pipeline uses this setting alongside the conversion settings above. Then load the agent again.

The Docling trial for PDF and DOCX is off by default. Leave `MEMORY_OS_DOCLING_PYTHON` and `MEMORY_OS_DOCLING_ALLOWED_SHA256` unset in a normal installation.

### The watched folders

Add a folder in the web app: open `#folder` in the sidebar, press "Add folder" and pick the folder. The server starts watching it at once and watches it again after every start. The web app can't stop a watch yet. To put the bytes elsewhere than `DATA_DIR`, add `BLOB_DIR` to `EnvironmentVariables` in the plist before the first folder, then load the agent again.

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
- Back up the blob store together with `DATA_DIR`: the Lake names a file's bytes by their hash, and the bytes of earlier versions are nowhere else.
- Keep a copy of `DATA_DIR` before you update. This version migrates the pipeline's store (`mdfy-pipeline/door.sqlite3` in `DATA_DIR`) to schema 7 at its first start (`MIGRATION_STARTED` and `MIGRATION_FINISHED` in the log). A rollback to an earlier version then refuses that store (`unsupported_schema`) and the pipeline stays down: restore the copy of `DATA_DIR` taken before the update, as for any earlier schema change.
- A watched folder is an object in the Lake, under `#folder`, and every file is in it. The server remembers which object stands for which folder, and which of them it was asked to watch, in `watched-folders.json` in `DATA_DIR`. A folder that is no longer watched stays in the Lake with its files as they were.
- A folder you rename or move on the same disk stays the same folder once you add it at its new path. The log says which folder the server took it for: `the server hasn't watched ... before. It is a new folder in the Lake.`, `the folder that was at ... is at ... now.` or `another directory is at ... than when the server last watched it.`
- A folder copied or moved to another disk would be taken for a new folder, and every file recorded a second time. To keep it the same folder, stop the server, change the folder's `path` in `watched-folders.json` to the new one, and start the server.
- Don't delete `watched-folders.json`. When it doesn't name a folder the Lake has files in, the server makes no pass, and the log names each such folder with its ID: `Folder watch made no pass over the watched folder ...: The server's list of the folders it has watched, ..., doesn't name "Library" (<id>), which the Lake has files in.` If the list is lost or damaged, take it from a backup of `DATA_DIR`, or write it again: one entry for each folder the log names, with that ID as `folderId`, the folder's path, and `null` for `directory`.

  ```json
  { "folders": [{ "folderId": "<id>", "path": "/Users/<user>/Documents/Library", "directory": null }] }
  ```
- `upload-names.sqlite` in `DATA_DIR` is not safe to delete, unlike the next one: it holds the name each uploaded file came with, which decides whether the pipeline reads it, and without it past uploads follow their current names. The first worker start after the upgrade that introduced it converts every past upload the pipeline has not converted, by its current name, and sends its text to the text model when one is configured. A file that is not a record is renamed aside to `upload-names.sqlite.unreadable` and a new one is started.
- `watched-files.sqlite` in `DATA_DIR` is another matter: it can be deleted. It holds how each file looked when the server last read it, so that a pass reads only the files that changed. Without it, and after an update that changes its shape, the server reads every file once and changes nothing in the Lake, and the log says how many: `Folder watch: read 1204 files: 1204 with no record at that path.` That takes about a second for each gigabyte in the folder where the blob store can clone; elsewhere each file is also copied in full once more. A server that is running finds the file gone when it next has something to write to it, says so in the log, and reads every file then. A file that can't be read as this record is deleted by the server itself, with a warning in the log.
- macOS lets a program read Desktop, Documents, Downloads, iCloud Drive or a removable disk only with the user's permission. If adding the folder is refused with "The server isn't allowed to read it.", or the log says `Folder watch made no pass over the watched folder ...: The server isn't allowed to read it.`, give the `node` binary named in the plist Full Disk Access in System Settings › Privacy & Security, then stop and load the agent again. Until then the server changes nothing in the Lake and tries again every minute.

After a folder's first pass the log has one line such as `Folder watch: 1204 files in the folder; 1204 new, 0 moved or back, 0 new versions, 0 gone, 2 not read, 0 written too recently to record yet.`, followed by one line for each path it couldn't read, with the reason. Only the log names those paths: the web app doesn't show them yet (MAR-205). A later pass writes its line only when it changed something or when the list of what it couldn't read changed.

### Check it before the other devices use it

On the Mac, `curl -s -o /dev/null -w "%{http_code}\n" -H "accept: text/html" http://127.0.0.1:8100/` prints 200. From another machine, an SSH tunnel (`ssh -L 8100:127.0.0.1:8100 <mac>`) lets you open `http://localhost:8100` and try the pages, sync between two browser profiles, and MCP before any address points at the server.

Then check the pipeline. Each start runs four steps, and the log has a line for each: `ENVIRONMENT_SYNC_STARTED` and `ENVIRONMENT_SYNCED`; `CONFIG_CHECK_STARTED` and `CONFIG_CHECKED` (the pipeline read `models.toml`); `MIGRATE_STARTED` and `MIGRATED`; then `SPAWN`. Before each step a `STEP_ENVIRONMENT` line (`step=sync`, `config_check`, `migrate`, `serve`) lists the names of the variables that step was given, never a value: the install steps hold no key and no model setting. Within a minute of the start the log has `MODEL_CONFIG_LOADED` (`origin=file`, the file's `config_sha256`, the layer), one `MODEL_JOB_CONFIGURED` for each configured job and one `MODEL_JOB_NOT_CONFIGURED`, with its reason, for each job that isn't; then, for the text model and the page model when they are set, `MODEL_ROLE_CONFIGURED`, whose `recipient` (`openai`, `loopback` or `other`) says where its requests go and `key_sent` whether the key goes with them; then `READY_VALIDATED`; then `WORKER_STATUS`, whose `text_model` and `page_model` say whether a text model and a page model are set. A repeated `STARTUP_FAILED` instead says what is wrong:

- `environment_sync_failed` without `detail`: the server couldn't start `uv`, most often because its folder isn't on the plist's `PATH`.
- `environment_sync_failed` with a `detail`: `uv` ran and failed, for example without network; `detail` says why.
- `invalid_model_config`, after one or more `MODEL_CONFIG_REFUSED` lines: the models file is wrong, or a key can't be obtained. Each line has a `reason` and, where it helps, a `config_path` (where in the file) or a `variable`. For example `key_literal_refused` (a key written as a string), `config_file_unsafe` (the file isn't a regular file owned by the server's user, or the group or others can write it), `customer_layer_cloud`, `job_without_egress` (a cloud job with no rule that allows it), `legacy_variable_with_file` (an older setting beside a file) or `key_missing` (a key the file refers to isn't in the Keychain, the file, or the server's environment; a server line with `variable=NAME` names a missing environment variable). `STARTUP_FAILED` for it comes with no `MIGRATE` or `SPAWN` for that start when the check or the key was the cause. Without a file, a wrong page model setting, or `OPENAI_API_KEY` missing for an `https` endpoint, is the same refusal (`START_REFUSED` with `invalid_model_config` from the pipeline, exit status 6). The app keeps serving files, folders and the Lake meanwhile; its "Processing" column shows "Pipeline not running" with the reason in the hover.
- `model_config_check_failed`: the step that reads the file didn't end with a valid answer (a failure other than a refusal, more than 60 seconds, or output that isn't the expected JSON). `CONFIG_CHECK_EXIT` has the exit status. Run `uv run --locked memory-os config check --json --defer-env-keys` in `apps/mdfy-pipeline`, with `KOS_MODELS_CONFIG` set to the file's path, to see it.

Whisper, and the weights it needs, are checked only when a recording arrives, not at the start.

Last, add a folder holding one small PDF with selectable text and, with Whisper set, one short recording. Each row's "Processing" column reaches "Ready", or "Not enriched" without a text model, and the file's page shows the note. "Not enriched" with a text model set means the description didn't run or failed; hovering the label shows why. With a text model set, a recording that no `transcripts` rule allows shows "Not enriched" too, and its hover says it isn't approved for the text model. A file that no rule allows shows "Not enriched" with `egress_not_allowed` in the hover. A recording shown as "Not read" whose hover says `media_not_configured` means the models file has no `recognize_speech` job (or, with no file, the running agent has no `MEMORY_OS_WHISPER_MODEL`); `media_dependency_unavailable` means the Whisper file, `ffmpeg` or `ffprobe` is wrong.

Changes made during this check stay in the history. To start empty, stop the agent, wait until it is gone, delete what `DATA_DIR` holds except `models.toml` (the file is yours, not history, and the agent needs it at its next start), and load the agent again. Replace `<DATA_DIR>` with the `DATA_DIR` value from the plist, such as `/Users/USER/Library/Application Support/Knowledge OS`, and keep the quotes: the path has spaces. With `BLOB_DIR` set to a folder outside `DATA_DIR`, replace `<BLOB_DIR>` the same way; otherwise leave out its line. Each line runs only when the one before it succeeded, so a wrong label stops everything before anything is deleted. The `chmod` lets `rm` delete blobs of read-only files without asking:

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

## After a crash or a restart

If the server stops, launchd starts it again within seconds.

A LaunchAgent runs only inside a user's session, so after a restart the server, and a reverse proxy or VPN running as LaunchAgents, start only once that user is logged in. For a Mac that should come back on its own after a power cut, turn on automatic login for that user. macOS doesn't allow automatic login while FileVault is on, so this means choosing between the two: with FileVault on, the Mac waits at the password screen after every restart until someone logs in at the machine. A planned restart can skip that once with `sudo fdesetup authrestart`.

Check the result with a real restart.

## Update

An update installs one commit of `main`. Write down the running commit first, as the way back:

```sh
cd ~/Applications/knowledge-os
git log --oneline -1                       # the running commit
git fetch && git checkout <commit>
pnpm install --frozen-lockfile && pnpm build
(cd apps/mdfy-pipeline && uv sync --locked)  # quick unless uv.lock changed
launchctl kickstart -k gui/$(id -u)/<label>
```

The server restarts in a few seconds. When `apps/mdfy-pipeline/uv.lock` changed, the `uv sync` line downloads the pipeline's new packages, which needs the network and can take minutes; without it, the server's start would do that download. Every device loads the new version the next time it reloads the page, because the server asks browsers to check every file for changes.

### An update that changes the Lake's tables

Some updates change the tables each device builds from the Lake's history, without changing an event or a stored value; the update that made a new link cost the same however many links an object has, by adding three columns and an index to `relation_ends`, is one. The tables are kept in a file named by a fingerprint of their definition, so the new version finds no file of its own at its first start and builds its tables again from the history, on the server and in each browser at its next load. That takes as long as replaying the whole history, about 4,200 events a second on a recent laptop (61,000 events in 15 s), and the server starts answering only once it is done, so plan the start for a quiet time and measure it on a copy of `DATA_DIR` first.

The earlier version's tables stay on disk beside the new ones, in `DATA_DIR/lake/<history>/<store>/`: the files `state<fingerprint>@6.db`, the earlier one with the older modification time. It is complete as of the update, and it is no longer read. Keep room on disk for both files, and keep the earlier one until the new version has started and been checked (see "Check it before the other devices use it"). Then delete it, so that going back can't read it (see "Going back"):

```sh
ls -lt "$DATA_DIR"/lake/*/*/state*@6.db   # newest first: keep the first, delete the earlier one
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
