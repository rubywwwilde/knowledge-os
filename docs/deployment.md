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

Create the log folder, then load the agent:

```sh
mkdir -p ~/Library/Logs/Knowledge\ OS
plutil -lint ~/Library/LaunchAgents/<label>.plist
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/<label>.plist
```

The server creates `DATA_DIR` on first start. It refuses to start when `WEB_DIR` holds no `index.html`, and the log says why.

### Local HTML and EPUB conversion

Install Pandoc to process `.html`, `.htm` and `.epub` from uploads or watched folders. Add `MEMORY_OS_LOCAL_DOCUMENT_PANDOC` to the LaunchAgent's `EnvironmentVariables` with the absolute path to the executable. The bundled pipeline uses this setting alongside its [usual runtime and model settings](development.md#the-pipeline).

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

Changes made during this check stay in the history. To start empty, stop the agent with `launchctl bootout gui/$(id -u)/<label>`, delete `DATA_DIR`, and load the agent again. Then clear the site data of every browser that synced during the check: a browser that synced with the old history stops syncing until its copy is cleared ([development.md](development.md), "Data").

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
launchctl kickstart -k gui/$(id -u)/<label>
```

The server restarts in a few seconds. Every device loads the new version the next time it reloads the page, because the server asks browsers to check every file for changes.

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
