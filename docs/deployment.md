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
- `/mcp`, the MCP endpoint for agents such as Claude Code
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

With none of these set, the pipeline converts PDF, text, Word, PowerPoint and spreadsheets on the Mac, without a description, and nothing leaves it. Pictures, including pictures inside documents, stay unread, and audio and video aren't converted. Each setting below adds something, and goes into `EnvironmentVariables` in the plist.

| Setting | What it adds |
|---|---|
| `MEMORY_OS_TEXT_MODEL` and `MEMORY_OS_TEXT_ENDPOINT` | A description at the top of each note: a summary, contents and facts. The note's text goes to that endpoint. |
| `MEMORY_OS_PAGE_MODEL` and `MEMORY_OS_PAGE_ENDPOINT` | Reading pictures: scans, photos and diagrams in documents. Pictures go to that endpoint; so does every PDF page that is a scan or holds a picture or a drawn shape, such as a chart, a framed table or a shaded box, as one image of the whole page, text and all; and for HTML and EPUB the text near each picture. |
| `MEMORY_OS_WHISPER_MODEL` | Audio and video, recognised on the Mac. The absolute path of whisper.cpp's `ggml-large-v3-turbo.bin`, downloaded as below: exactly 1,624,555,275 bytes, SHA-256 `1fc70f774d38eb169993ac391eea357ef47c88757ef72ee5943879b7e8e2bc69`. The pipeline refuses any other file. |
| `MEMORY_OS_WHISPER_GPU` set to `1` | Recognition on the Mac's GPU. Without it a recording near two hours doesn't finish inside the pipeline's 20-minute limit. |
| `MEMORY_OS_SPEECH_TEXT_MODEL` and `MEMORY_OS_SPEECH_TEXT_ENDPOINT`, the same values as the text model's | A description of recordings too: a recording's transcript goes to the text model's endpoint. By default only recordings whose SHA-256 is listed in `MEMORY_OS_SPEECH_TEXT_ALLOWED_SHA256`, comma-separated; `shasum -a 256 <file>` prints a recording's. `MEMORY_OS_SPEECH_TEXT_AUTO` set to `1`, with no list, sends every recording; set it only when the owner has agreed to that for this recipient. Without these a recording gets its transcript only. |

Download the Whisper file into the install's own folder, next to its Node, and check its digest. The last line prints `OK`:

```sh
F=~/.local/share/knowledge-os/models/ggml-large-v3-turbo.bin
mkdir -p "$(dirname "$F")"
curl -fL -o "$F" https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo.bin
echo "1fc70f774d38eb169993ac391eea357ef47c88757ef72ee5943879b7e8e2bc69  $F" | shasum -a 256 -c -
```

Then `MEMORY_OS_WHISPER_MODEL` is `/Users/USER/.local/share/knowledge-os/models/ggml-large-v3-turbo.bin`.

An endpoint is a Chat Completions address, such as `https://api.openai.com/v1`, or `http://127.0.0.1:<port>/v1` for a model that runs on the same Mac (`localhost` is refused: write `127.0.0.1`). `OPENAI_API_KEY` goes with every request to an `https` endpoint, whichever company runs it. Set both of a pair or neither. A setting the pipeline can't accept, such as a model without its endpoint or an `https` endpoint without `OPENAI_API_KEY`, stops the pipeline at its start, and then nothing converts ("Check it before the other devices use it" below says how the log shows it). The [pipeline's instructions](../apps/mdfy-pipeline/AGENTS.md) describe every setting.

A text model sees the text of every file in the watched folders: the files already there at the first start, every later version, and every upload, and with `MEMORY_OS_SPEECH_TEXT_AUTO` the transcript of every recording. A page model sees the pages and pictures above, of the same files. Agree with the owner which recipient each one is before you set it.

Once these are in the plist, load the agent again, as in "The LaunchAgent" above. With an `https` endpoint, first add the key as below.

An `https` endpoint also needs `OPENAI_API_KEY`; a model on `127.0.0.1` needs none. Keep the key out of the plist: the plist gets edited, copied and shown to others while a Mac is set up. Put the key in a file outside the clone that only the server's user can read, and have Node load it. These commands ask for the key without showing it, so it stays out of the shell's history, and leave the file readable by its user only:

```sh
mkdir -p ~/.config/knowledge-os
printf 'Key: '; read -rs KEY; echo
(umask 077; printf 'OPENAI_API_KEY="%s"\n' "$KEY" > ~/.config/knowledge-os/secrets.env)
chmod 600 ~/.config/knowledge-os/secrets.env
unset KEY
```

Then add `--env-file` to `ProgramArguments`, before the script:

```xml
  <array>
    <string>/Users/USER/.local/share/knowledge-os/node/bin/node</string>
    <string>--env-file=/Users/USER/.config/knowledge-os/secrets.env</string>
    <string>apps/server/src/main.ts</string>
  </array>
```

Then load the agent again, as in "The LaunchAgent" above. Node refuses to start when that file is missing, and the log says so.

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

Then check the pipeline. Within a minute of the start the log has, for the text model and the page model when they are set, `MODEL_ROLE_CONFIGURED`, whose `recipient` (`openai`, `loopback` or `other`) says where its requests go and `key_sent` whether the key goes with them; then `READY_VALIDATED`; then `WORKER_STATUS`, whose `text_model` and `page_model` say whether a text model and a page model are set. A repeated `STARTUP_FAILED` instead says what is wrong:

- `environment_sync_failed` without `detail`: the server couldn't start `uv`, most often because its folder isn't on the plist's `PATH`.
- `environment_sync_failed` with a `detail`: `uv` ran and failed, for example without network; `detail` says why.
- `child_exited`, after a line `START_REFUSED` with `invalid_model_config`: a text or page model setting, or `MEMORY_OS_SPEECH_TEXT_AUTO`, is wrong, or `OPENAI_API_KEY` is missing for an `https` endpoint (check `--env-file` in `ProgramArguments`, and that the agent was loaded again). `AUTO` set to `1` together with an allow-list is refused too.

Whisper, and the speech model and endpoint, are checked only when a recording arrives, not at the start.

Last, add a folder holding one small PDF with selectable text and, with Whisper set, one short recording. Each row's "Processing" column reaches "Ready", or "Not enriched" without a text model, and the file's page shows the note. "Not enriched" with a text model set means the description didn't run or failed; hovering the label shows why. With a text model set, a recording without the speech settings shows "Not enriched" too, and its hover says it isn't approved for the text model. A recording shown as "Not read" whose hover says `media_not_configured` means the running agent has no `MEMORY_OS_WHISPER_MODEL`; `media_dependency_unavailable` means the Whisper file, `ffmpeg` or `ffprobe` is wrong.

Changes made during this check stay in the history. To start empty, stop the agent, wait until it is gone, delete `DATA_DIR`, and load the agent again. Replace `<DATA_DIR>` with the `DATA_DIR` value from the plist, such as `/Users/USER/Library/Application Support/Knowledge OS`, and keep the quotes: the path has spaces. With `BLOB_DIR` set to a folder outside `DATA_DIR`, replace `<BLOB_DIR>` the same way; otherwise leave out its line. Each line runs only when the one before it succeeded, so a wrong label stops everything before anything is deleted. The `chmod` lets `rm` delete blobs of read-only files without asking:

```sh
plutil -lint ~/Library/LaunchAgents/<label>.plist &&
launchctl bootout gui/$(id -u)/<label> &&
while launchctl print gui/$(id -u)/<label> >/dev/null 2>&1; do sleep 1; done &&
chmod -R u+w "<DATA_DIR>" && rm -r "<DATA_DIR>" &&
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

## Going back

Run the update with the commit written down before it.

The data stays as it is. A newer version may have written events that the older one can't read, and then the older one can't load the history. For a safe way back, stop the server before the update and copy `DATA_DIR`. Going back then means the older commit plus that copy, and every change made after the update is lost.

## A new device

The first time a device opens the app, it downloads the whole history, which can take minutes for a large Lake. A reload in the middle stops the download, and the device picks it up again on its next open. Changes made on that device before the download finished can be lost by such a reload, though (`docs/architecture.md`, "Starting after a pull stopped halfway"), so let it finish before making changes there.

Agents connect to `/mcp` on the same address, for example Claude Code:

```sh
claude mcp add --scope user --transport http knowledge-os https://knowledge.example.com/mcp
```

The endpoint refuses requests that carry an `Origin` header, so command-line and desktop clients work and web pages don't ([mcp-schema.md](mcp-schema.md) describes the tools).

The front page has a line for agents, hidden from people, that points to `/mcp` and to `/llms.txt` (`apps/web/public/llms.txt`), which says how to connect. In the MAR-155 runs, against a local copy over plain HTTP, Claude Code fetching the address with its shell followed these to the endpoint. Claude Code's WebFetch and other clients' fetch tools are not checked on an installed copy's HTTPS address.
