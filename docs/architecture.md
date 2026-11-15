# Architecture

How Knowledge OS is put together, and why. The words for what the app holds (object, type, property, value) are the ones in [model.md](model.md); the events are in [events.md](events.md), the MCP tools in [mcp-schema.md](mcp-schema.md).

The shape is teloi's (Ruby's earlier LiveStore and Solid app, described in its `docs/web-architecture.md`), adapted to what Knowledge OS has and teloi doesn't: MCP, and a server with its own copy of the Lake. It came in with MAR-138.

```
key or click → KeyEventBus → CommandBus (screen command)
                               ├─→ screen service → client documents (this tab, this browser)
                               └─→ operations (packages/lake) → events → LiveStore
MCP tool (apps/server) ────────────→ operations
read_file, an MCP tool ────────────→ queries, and the file's bytes ← blob store
folder watch (apps/server) ────────→ operations, and the file's bytes → blob store
a file's content on its page ──────→ GET /content/<content ID> (apps/server) → blob store
a file uploaded in the web app ────→ POST /files (apps/server) → blob store, and operations
LiveStore → components subscribe to queries and client documents
```

## The Lake: operations and queries (`packages/lake`)

Every device runs the same package: the browser, and the server for MCP and its own copy.

**Operations** (`src/operations/`) are the only way to change the Lake, for the web app, MCP and the folder watch alike. There is one file per operation, in a folder per kind of thing: `Objects/rename.ts`, `Properties/create.ts`, `Values/add.ts`. Each runs alone on its device (no other operation commits between its checks and its commit), checks every rule against this device's tables, then commits all its events in one commit, or refuses and commits nothing. A change that used to be put together from several calls is one operation: `Properties.create` makes the relation class, both properties and the record on the type or object; `Values.add` can create the value's object too; `Properties.setExpectedType` can create the type. Which events each one commits is in [events.md](events.md#operations-and-the-events-they-commit).

**Results and refusals.** An operation returns what it made, typed, such as the new property's ID. A refusal is a typed error from `src/Errors.ts` with a message written for people and agents, naming what was wrong. MCP returns that message with `isError: true`; the web app's screen commands keep it with the field or picker that asked (below). Anything else that fails is a bug.

**Saving: local or disk.** The composition root chooses when an operation returns: `LakeStore.layer(adapter, { durability })`. The web app passes `"local"`: an operation returns once its events are in this tab's tables, so it runs synchronously and a key press is handled before the next one. The server and the tests pass `"disk"`: an operation waits until LiveStore's leader has the events on disk, because a process can exit right after it. In the browser, LiveStore warns before the page is left while events are still on their way to the disk, and a store that stops (a materializer failing, the server's history replaced) shows an alert on every page (`apps/web/src/lake/runtime.ts`, `Layout.tsx`).

**Built-in objects.** The server's copy creates the built-in objects (`#thing`, `#type`, *fields*, ...) when it first boots. A browser receives them by sync instead (`builtIns: "receive"`) and shows the app once it has `#object`. Creating them in a browser that hadn't synced yet raced its first pull, and in LiveStore 0.5 a push refused in that race stayed unsent until another device changed something.

**Queries** (`src/queries/`) are functions over a `Read` (`src/Read.ts`), the one place with the rules for reading the tables, such as which type an object keeps after two devices each removed one. Operations, MCP and the web app read through them. `LakeStore.live(query, ...args)` makes a LiveStore live query of one; it runs again after every change to the Lake's tables, from this tab, another tab or sync. Invalidation is that coarse: every live query runs again after every Lake commit, and what keeps the page fast is that an unchanged result changes nothing on the page (below).

**Exports** (`package.json`), each for a reason:

| Export | For |
|---|---|
| `./LakeStore` | opening the Lake on a device, running and subscribing to queries, client documents; nothing in it that apps can call commits a Lake event (it commits only the built-in objects, when a device that creates them boots) |
| `./operations` | every change, for the web app's screen commands and the MCP tools |
| `./queries` | every read |
| `./Caller` | who makes a change: the channel, the MCP client, the person, and the run of the folder watch it is part of |
| `./SystemObjects` | the built-in objects' IDs |
| `./File` | the rules for a file's path and version, and the form of a content's ID and of a modification time, for the server's folder watch, upload and blob store |
| `./MediaType` | the media type a file's name gives, and which ones a page or an agent gets shown as a picture, a PDF, sound, video or text |
| `./Schema` | the web app's schema: the Lake's with the web app's client documents (`apps/web/src/lake/schema.ts`), which its page and its LiveStore worker both load; the server opens its copy through `./LakeStore` and doesn't need it |
| `./testing` | tests only: it gives raw `commit` and the tables, which apps never get |

MCP's descriptions stay on the tools (`apps/server/src/Mcp.ts`): they are wording for agents, and the compiler checks each tool's input against its operation's. `read_file` (`apps/server/src/ReadFile.ts`) is apart from them: it answers with a file's bytes as text, a picture or a resource, which a toolkit tool can't, so it is registered on the MCP server directly.

## Files on the server (`apps/server`)

The words are defined under File, Folder, Folder watch and Blob store in [model.md](model.md). Only the server has the watched folders and the bytes; every other device has the files' objects, versions and placements by sync.

**Which folders are watched** (`src/FolderWatches.ts`). The service holds one running watch per folder, by the folder's real path: the folders a person added in the web app, which the server's list marks `asked` so that they are watched again after a restart. No setting names a folder. The watches run side by side: the files of two folders are different files, and each Lake operation is one commit, so two passes don't meet in the Lake. They share the list (`WatchedFolders.ts`), which one reader or writer has at a time. Adding a folder checks it first: it can be listed, the server's data isn't inside it, and it neither holds nor is inside a watched folder. Then it records the folder in the Lake, marks it in the list, and starts the watch.

How a folder is doing is what its watch last reported: its last pass, with what that pass couldn't read, or why no pass could be made. The service keeps that in memory, and *for now* it goes no further: the web app doesn't ask for it and the Lake doesn't record it. What a pass couldn't read is in the server's log. The service can stop a watch too, and nothing in the web app asks for that yet.

**The folders for the web app** (`src/FolderRoutes.ts`). `POST /folders` adds a folder and answers with the ID of its object, and `GET /folders/browse` lists the folders inside a folder of the server's disk, which is what the app's window for picking a folder shows: a browser can't hand a server the path of a folder picked in its own window. A refusal is status 400 with a message for the person. The routes are behind `LocalOnly.ts` as every other. They widen what a caller can reach: the names of the folders the server's user may read, and, by adding a folder, the bytes of its files through `/content`.

**Folder watch** (`src/FolderWatch.ts`). The watch on one folder. One pass has five steps, each in a file of its own:

1. `FolderListing.ts` lists the folder: every file with its path, size and modification time and how it looks (`Look.ts`: inode number, size, modification time and change time in nanoseconds), and what it couldn't read.
2. `WatchedFolders.ts` says which folder of the Lake this is, and records a new one through `Folders.record` the first time the server watches it.
3. `BlobStore.ts` takes in the bytes the Lake doesn't know yet, of the files that are settled (below), and says which content they are.
4. `Reconcile.ts` compares the files the Lake has in that folder with the files in it on the disk and returns the changes, as calls of the file operations. It reads no disk and changes nothing, so its rules are tested with plain values.
5. `FolderWatch.ts` makes each change through `Files.record`, `Files.newPlacement`, `Files.newVersion` and `Files.markGone` in `packages/lake`, with the channel `folder` and one run ID for the pass.

What the file system reports about a change is used only as a sign that it is time to look. Every pass is the same full comparison, so a report that is late, doubled or missing can't mislead it, and the pass at start needs no code of its own. The cost is that every pass lists the whole folder; it reads a file's bytes only when its size differs from what the Lake has at that path, or its modification time from the time its version there started.

**Settled files.** While a program writes a file through one open handle, the file system reports nothing, so a folder looks quiet in the middle of a download. A pass therefore records a file only when two checks say that its bytes are whole:

1. Its age. A file that was written to less than 5 seconds before the start of the pass isn't settled. "Written to" is the earlier of its change time and its modification time (`Look.ts`, `writtenAt`). A write moves both to the moment of the write. The change time alone also moves at a rename, a tag or a change of permissions, which leave the bytes alone, and the modification time alone is whatever a program last set it to, so neither says by itself when the bytes were written.
2. Before and after. `BlobStore.put` is given how the file looked when it was listed. It copies the file into `incoming/`, asks `lstat` again, and keeps the copy only if the inode number, size, modification time and change time are all the same. Otherwise it fails with `Changed`, the copy is deleted, and the file isn't settled. Here the change time decides: every write moves it, and no program can set it.

A file that isn't settled goes to `Reconcile.ts` as a hidden path, as one that couldn't be read does: the file the Lake has there stays as it is. The pass's result lists these files with the time each was written to. From it `FolderWatch.ts` works out when the first of them is old enough, together with those written within 2 seconds of it, so that files saved together are recorded in one pass. A file that the pass before left too isn't waited for in this way: it is being written slowly, and would put a save beside it off with every write. The folder watch then gives itself one more reason for a pass, timed 2 seconds before that moment, because a write that has ended may bring no further report from the file system. That reason goes through the same wait for a quiet folder as the file system's reports, so every pass still comes only after the folder has been quiet for 2 seconds, and it comes just when the file is old enough if the folder stays quiet. The two times are the options `quiet` and `settle` of `FolderWatch.layer`, which the tests shorten.

The change time alone was the first choice for the age, since no program can set it. It was dropped because on APFS a rename moves it: a renamed file then looked half-written for 5 seconds, its old path looked empty meanwhile, and an edit in those 5 seconds made it a new file with the old one gone.

The cost: an ordinary save takes two passes, one 2 seconds after it, which leaves the file, and one 5 seconds after it, which records it. While a file is being written and the folder is otherwise quiet there is a pass, so a listing of the whole folder, every 5 seconds. A pass that bypassed the wait for a quiet folder was tried and dropped: it came in the middle of other changes, and marked as gone files that a program had deleted and was about to write again.

What it doesn't catch is listed under Folder watch in [model.md](model.md). Two more cases: a program that changes a file through memory it has mapped, where the file system moves both times only when the memory is written out; and a file written at a time ahead of the server's clock, as after the clock was set back, which isn't settled until the clock has passed that time. The log warns of that one, and the folder watch looks again at least once a minute.

The rule that tells a file from its neighbours, which path or content makes it the same file, is in `Reconcile.ts` alone. The operations in `packages/lake` hold the rules of a file whoever calls them: a file is placed only in a folder, two files are never at one path in one folder, a file that is gone gets no version, and only other bytes start a version. What a file's name says of its bytes, its media type, is worked out in `packages/lake` too (`src/MediaType.ts`), when a file is read, so devices that run the same code show the same one.

Before a folder is watched the server checks that neither its data directory nor the blob store is inside it (`src/Inside.ts`), and refuses the folder when one is. A folder for which that became so while the server was stopped isn't watched after the start, and the log says why. It compares directories and not paths: each directory from the data's up to the root is compared with the watched folder by device and inode number, which are the same whatever spelling or link led there. Two cases get past it. A watched folder that isn't there when its watch starts isn't checked when it turns up later. And a data directory that is mounted a second time on its own, as a container's volume can be, isn't seen to be inside the folder it is also in.

**Watched folders** (`src/WatchedFolders.ts`). The Lake has an object for each folder the server has watched, and no path for it: where a folder is on the disk is true on one machine only. So the server keeps the list itself, in `watched-folders.json` in the data directory: each folder's object, its real path, and its inode number and creation time. The real path is worked out in every pass, for the watched folder and for each path in the list, so a path written by hand finds its folder however it is spelled. The rule that tells a folder, the same directory or else the same path, is there alone, in a pure function tested with plain values. Because it is in the server's file and not in the history, it can change without a new event. A list that can't be read or written, or that doesn't name a folder the Lake has files in, as a lost one doesn't, fails the pass before any change: without it the folder would be taken for a new one, and every file recorded a second time. The list is written once before a new folder is recorded, to find that out in time. A server that stops between recording the folder and writing it to the list records the folder once more when it starts, and leaves one folder without files in the Lake.

**Blob store** (`src/BlobStore.ts`). A directory of plain files, each named by the SHA-256 of its bytes. A file's bytes are copied in first and the copy is hashed, so a blob's name matches its bytes even when the file changes meanwhile. The copy is kept only if the file looks the same after the copy as when it was listed ("Settled files" above), so a blob never holds bytes from the middle of a write. A copy on its way in is in `incoming/` and moves to its name in one step, so a blob is never half-written.

What a copy costs depends on the file system. Where it can clone, as APFS can within one volume, the copy is a clone: another file that shares the file's blocks. It takes no time and no room, and when the file is written to later the blob keeps the bytes it had. Everywhere else the copy is a full one, which takes the file's size in room and the time to write it: when the blob store is on another volume than the file, even another volume of the same disk, and on a file system that can't clone, such as ext4, HFS+ and exFAT. The server's log says so at the first such file, once for each reason and not for every file. Either way the copy is read through once, to hash it. Measured on a Mac's internal disk with a 600 MB file: as a clone the pass took about half a second and no room, as a full copy about a second and 606 MB. Onto a slower disk a full copy takes longer.

`@reflink/reflink` makes the clone. It is the server's one dependency with native code, a prebuilt binary for each platform. Node's own `copyFile` clones only on Linux, and elsewhere makes a full copy without saying so. The library fails where it can't clone, so the blob store knows when to make a full copy and say so, and a test can tell the two apart. Where the library has no build for the platform, or its build isn't installed, it can't be loaded: the server starts all the same, the blob store makes full copies, and the log gives Node's reason with the first of them.

A clone on a Mac brings more than the bytes to the blob: the file's permission bits, as a full copy does, and also its extended attributes, such as Finder tags, the quarantine mark of a download and the mark that keeps a file out of Time Machine, and its flags, such as Finder's Hidden. The blob store leaves them there: none is part of the bytes or of the blob's name, and none keeps the server from reading the blob. Taking them off would need a program started for every file, since Node has no call for them. The cost is that a blob is hidden, or left out of a backup, when its file was. A locked file, one with Finder's Locked set, is the exception. Its clone would be locked too, and a locked copy can be neither renamed to its hash nor removed, so the blob store asks first whether the file can be opened for writing, and copies a locked one in full. A copy that can't be removed all the same is left in `incoming/` with a warning in the log. It doesn't keep the server from starting, as long as the server can write to `incoming/` and to the blob store's own directory; when it can't, the server refuses to start.

The check on how the file looks is the same for a clone as for a full copy. A clone is made in a moment, so it holds the file as it was at that moment, but that moment can be in the middle of a write: what the check then finds is a write between the listing and the clone.

**A file's bytes for its page** (`src/Content.ts`). `GET /content/<content ID>` answers with the blob of that content. The address names the content, not the file, for two reasons. A page links to the content of the version it shows, from its own copy of the Lake, so what comes down is what the page says even when the server's copy is ahead or behind. And the handler needs only the blob store: it reads nothing from the Lake, and an earlier version's bytes are at the same kind of address. Without more, the response is an attachment of type `application/octet-stream` with `nosniff`, so no file's bytes run as a page on the app's origin; the link's `download` attribute gives the file its name (`apps/web/src/files.ts`). With `?type=<media type>` the bytes go out under that type, to show in the page, and only for the types `MediaType.shown` in `packages/lake` calls a picture, a PDF, sound or video; any other type is refused. That one table decides both what the page tries to show (`apps/web/src/fileRows.tsx`) and what the server sends in place, so the two can't drift apart. The address doesn't say which file the bytes belong to, so the type is the asker's word, and `nosniff` keeps the browser to it: the bytes of an HTML page asked for as a picture are a broken picture. Text is never sent in place: the page fetches the first 64 kB with `Range` and puts them in the page as text. `Range` also lets a video be sought through. `main.ts` builds one blob store and gives it to the folder watch, this route and the upload.

**An uploaded file** (`src/Upload.ts`). `POST /files?name=…&modified=…` takes one file: its bytes are the request's body, `name` is its name on the device it comes from, and `modified` its modification time there in milliseconds since 1970, as a browser gives it. The route writes the bytes to a file of their own as they arrive, one part at a time, so the server never holds a whole file in memory. Then `BlobStore.put` takes that file in as it takes one from a watched folder, and `Files.record` records a file with no placement, with the channel `ui`: the person in the web app made the change, though the server's copy of the Lake commits it. The answer is the new object's ID. The web app doesn't wait for more: the file reaches it by sync, as every change made on the server does.

The files on their way in are in `uploads/` in the data directory, not in the system's temporary directory, which some systems keep in memory. So with the blob store in the data directory the two are on one disk, and taking the file in can be a clone. The cost of going through a file: where it can't be a clone, as with `BLOB_DIR` on another disk, the bytes are written twice. Writing the request straight into the blob store's `incoming/`, hashing as it goes, would write them once; that needs a way into the blob store that takes a stream. The directory is emptied at every start, and it is made ready by a service of its own (`Uploads`) before the server listens: a request that arrives while a route waits for the disk to be attached is accepted and never answered.

Nothing is recorded unless every byte arrived: a connection that breaks ends the request, and when the request said how many bytes it has, fewer are refused. A refusal is `{ "message": … }` in words for the person, with status 400 when the request is at fault and 500 when the server couldn't keep the file, such as on a full disk. There is no limit on a file's size, so whoever reaches the route can fill the server's disk; it is behind `LocalOnly.ts` as every other. *For now* a request that takes longer than Node's limit for one request, five minutes, is cut off.

**What a refusal does.** A file the watch can't read, or an operation that refuses, takes that one path out of the pass: it is logged with the reason, and the Lake's file at that path stays as it is. A watched folder that can't be read at all fails the whole pass before any change, so an unplugged disk marks nothing as gone.

## The web app (`apps/web`)

### Reading

A component reads with `live(Queries.valuesOf, id)` (`src/lake/live.ts`), which returns the result and subscribes the computation that called it. One LiveStore subscription serves every computation reading the same query with the same arguments, and it ends once none does. Each new result shares every part that didn't change with the one before (`src/lake/share.ts`): an unchanged result is the same value, so nothing that reads it runs again, and in a changed one only the changed rows are new, so only the components that read them redraw.

### Screen commands (`src/commands/`)

Whatever a key press or a click asks the app to do is a screen command: a value, a class per command in its scope's folder, `Data.TaggedClass("value:add")` with a static `handle`, as in teloi. Its handler changes the tab's state through the screen service and the Lake only through its operations. Components dispatch commands; they never call an operation or `commit`.

- **`CommandBus.dispatch`** (`src/screen/CommandBus.ts`, its rules in `src/screen/bus.ts`) runs the handler at once and draws its whole change in one render. Handlers are synchronous; an effect that would wait is a bug. A command dispatched while another runs comes from that command's own render (a blur, a focusout) and is dropped: commands don't nest. One dispatched while LiveStore draws a change from elsewhere waits until it is drawn.
- **Refusals** are the handler's to show: it keeps the refusal's message with the field or picker that asked, with the text it refused (`refusals` below). A refusal with no field to show it, such as a value that couldn't be removed, goes to the shell's alert. Anything else that fails a command is a bug: it is logged with its details, the command's changes to the tab are thrown away, and the alert says something went wrong.
- **`KeyEventBus.onKey`** (`src/screen/KeyEventBus.ts`) takes an editor's key presses with its keymap: the keys it answers and the command each dispatches. A key in the keymap has its default prevented; keys while an input method composes, and keys with Command, Control or Option, are left alone.
- A choice in a picker is the command it dispatches: `{ key, label, command }`. Each choice's command does the whole job: the operation, then either closing the picker and moving focus, or keeping the refusal.

### Screen state (`src/screen/`)

What the app decides lives in LiveStore client documents (`src/screen/tables.ts`), per tab by default. They stay on this device: LiveStore shares them between this browser's tabs and never syncs them anywhere else. Only the screen service (`src/screen/Screen.ts`) writes them: a command works on a copy of the tab's document and writes what changed in one commit at the end, so a command makes at most one screen write besides its one Lake commit, and none when nothing changed. Components read them through Solid stores that take each new document with `reconcile` (`src/screen/tab.ts`), so a component runs again only when the part it reads changed. That only the screen service writes client documents is kept by review: `LakeStore.setDocument` refuses Lake events, not callers.

| State | Where | After a reload | In a duplicated tab | First render |
|---|---|---|---|---|
| Open pickers (a value's, a new property's row, a property's type), each with where focus goes when it closes | the tab's document, `pickers` | still open, focused | closed | open as soon as the page draws |
| A refused save, with the text refused and why, for a field or a picker | the tab's document, `refusals` | shown, with the text | none | shown |
| The Library's unsaved new type rows; a type's unsaved new object row | the tab's document, `newTypes`, `newObjects` | still there | none | there |
| Where the app wants focus | the tab's document, `focus` | focused again | none | focused when the element draws |
| The shell's alert | the tab's document, `alert` | still shown | none | shown |
| Which types the Library shows expanded | one document per type, for the whole browser, `expandedTypes` | kept | the same, as in every tab, at once | after the Lake opens, as the Library itself |
| The theme | `localStorage` | kept | the same | before boot: `index.html` reads it, so the first paint has the right colours |
| What is being typed in a field or picker, and the choice Up and Down marked | the component | lost, as before | none | |
| Table sort, column widths, hidden columns | TanStack, in the component | reset, as before (MAR-122) | reset | |
| Hover, the caret, animation | the browser | | | |
| Which page | the URL | kept | the same | |

The Library's expansion moved from `localStorage` to client documents; what browsers had stored there isn't carried over, so each type starts as its default once.

**Typing stays in the component.** The issue asked to measure one client-document write per keystroke, with "keep the typed text in the component and write on close" as a fallback. The fallback is taken, for storage rather than speed: every client-document write stays in LiveStore's eventlog for good and is replayed when the tables are rebuilt (about 500 bytes each, measured with LiveStore 0.5's Node adapter), so a write per keystroke grows the eventlog without end for text that matters to no one once saved. A field hands what was typed to its save command, which renames or creates, or keeps the refused text in `refusals`, so a refusal survives a reload. A field that leaves the page with something typed saves it, as leaving it would.

**Keys** (`src/screen/keys.ts`) name a place on the page: `values/sheet/<object>/<property>` is a value picker on an object's page, `values/cell/...` the same property's in a type's table, `addValue/...` the button that opens it, `newType/<row>`, `typeButton/card/<type>/<property>`. The tab's document holds editors, refusals and focus under these keys, and the elements register under them.

**Focus follows the state**, as in teloi. A command says which element should have focus by its key; the element with that key focuses itself, when the key becomes its own or when it draws while it is (`src/screen/element.ts`, `focus.ts`). Opening a picker gives it focus; closing it with focus in it (Escape, or a choice that worked) sends focus to its `returnTo`, such as the button that opened it, or a new property's first "Add a value". When the person moves focus away from the element the app had put it on, the app stops wanting it there, so the element never takes focus again later. Nothing else calls `focus()`, except `focusFromCell` (`src/dataTable.tsx`), which makes a press anywhere in a name cell land in its field as a press on the field would, and the render guard: a render can move or remove the element that has focus, and Chrome then blurs it, so editors ignore blurs while a render runs, and when it ends the element that had focus gets it back if it is still in the page (`src/lake/updates.ts`). That is how Enter on a rename that re-sorts its row keeps you in the field. An element that leaves the page (navigation, its row gone) and whose key nothing takes again ends what the tab holds under it; a reload doesn't unmount anything, so it keeps it all.

**One rule commands keep:** a command closes only the editor that dispatched it, or editors that have already lost focus, whose typed text their blur has handed over. Otherwise the text typed in the other editor would be lost.

**A session per tab** (`src/lake/session.ts`). LiveStore keeps a session ID per tab in `sessionStorage`, which survives a reload, but the browser copies `sessionStorage` when a tab is duplicated, so two tabs would share it: the same tab document, and the same device ID in the Lake's clock. So the app keeps its own ID there and holds it with an exclusive Web Lock while the page lives. A reloaded page takes its ID back once the page before it has let go; a duplicated tab finds its copied ID held and starts a new one.

## Tests

`pnpm check` type-checks everything with the Effect language service; `pnpm test` runs every package's tests:

- `packages/lake`: the operations (one commit each, refusals commit nothing, no table read from end to end by a rename or a file operation), the queries, the clock, sync.
- `apps/server`: MCP, the sync server, and the folder watch: its rules with plain values (`Reconcile.test.ts`), whole passes over a real temporary folder with a real blob store (`FolderWatch.test.ts`), which folders are watched, with the routes the web app calls (`FolderWatches.test.ts`), an upload through its route, with what it records and what it refuses (`Upload.test.ts`), and whether a directory is inside a folder, on a real disk (`Inside.test.ts`). The two tests that start the watch on another spelling of the folder run only where the disk takes the spellings for one name, as macOS's default does and the CI's Linux doesn't. The blob store's own tests (`BlobStore.test.ts`) take files in on the temporary directory. The test that a file is taken in as a clone runs only where that directory can clone, as a Mac's APFS can, and is skipped on the CI's Linux, whose ext4 can't: it tells a clone by the log having no line of a full copy and, on a Mac, by the blob having the file's modification time, where a full copy has the time it was made. A copy that set the file's time on the blob would pass it. The tests of the full copy run everywhere, on a store that is given a library whose clone fails or that can't be loaded. The two tests with a locked file run only on a Mac, which has `chflags`. No test measures the room a copy takes, since other programs fill and free the disk meanwhile.
- `apps/web`, unit (vitest, `src/**/*.test.ts`): the screen commands on an in-memory Lake with the web app's schema (one Lake commit and at most one screen write each, refusals kept with their editor, nothing written when nothing changes), the command bus's rules (commands don't nest, one dispatched during a render from elsewhere waits, a bug alerts, a focus meant for no element is dropped), and structural sharing on a live query across commits.
- `apps/web`, end-to-end (Playwright, `e2e/*.spec.ts`): the production build in the installed Chrome, headless but drawn as a visible page, against a real server started for each test with an empty Lake in a temporary data directory. A test about files has its server watch an empty temporary folder, and every test has a second one that its server watches only once the test adds it in the app. Tests drive only the page, by role and label, as a person does, and call MCP over HTTP. They cover creating types, objects, properties and values, refusals, Escape, leaving a field and where focus goes, typing faster than saves, navigation and Back, reload, two tabs, a duplicated tab, two browsers syncing, changes from MCP showing in the page and the reverse, and a file written to the watched folder: its page, its content shown in the page (text, a picture, and an HTML file shown as its source without running), its download, and the same after it is deleted there, and a folder added in the app's window, with a second one beside it (`e2e/folders.spec.ts`), and a file uploaded with the button: its row, its page, its download, and an upload that doesn't get through (`e2e/upload.spec.ts`). They were written before the move, against the app as it was, and passed before and after it. More than about four workers time out on a machine with few cores; CI uses two.

## The speed check

The issue's bar: Enter on 'Create "name"' opens the new property's type picker in under 16 ms, one frame. `pnpm -F @knowledge-os/web perf` runs it (`apps/web/e2e/perf/`); it isn't part of `pnpm test`, since timings on shared CI machines say little.

**Protocol.** The production build, in Chrome, headless with the page drawn as visible, one test at a time, no Playwright trace. The Lake is seeded through MCP with 40 types, 60 properties and 300 objects, and the page measured is Dune's, with 8 properties, once the browser has the whole history. 5 warm-up runs, then 30. Each run is a Chrome timeline trace. A run passes when both hold:

1. The picker is in the first frame after the keydown: the first animation-frame callback after it finds it in the page, visible, and that frame is painted.
2. The work fits in one frame: the main thread's busy time from the keydown to the end of that frame's task is under 16 ms. It sums the top-level tasks, so it counts every task in that window, the app's or not, and leaves out the time the main thread waits for the frame clock.

The check passes when all 30 runs pass. The time from the keydown to the paint is reported too, but isn't the bar: Chrome draws on a 60 Hz frame clock, so a key waits up to 16.7 ms for the next frame however little it does. A letter typed with 0.2 ms of work took from 1.6 to 17.4 ms to paint. The second check, a letter typed in a value picker on the same page, shows that.

**Results** (Apple M4 Pro, macOS 26.5, Chrome 156, 2026-10-27):

| | Main-thread work, median / worst | Keydown to paint, median / worst |
|---|---|---|
| Enter on 'Create', before MAR-138 (`main`), coarse measure | | about 90 to 120 ms |
| Enter on 'Create', domain operations and subscribed reads | 9.0 / 10.1 ms | 9.0 / 9.7 ms |
| Enter on 'Create', with the screen layer | 9.0 / 10.2 ms | 8.7 / 9.9 ms |
| A letter typed in a value picker, with the screen layer | 2.6 / 4.1 ms | 8.3 / 16.8 ms |

The structural side of the check is in the unit tests: Enter on 'Create' is one command, one Lake commit and one screen write (`apps/web/src/commands/commands.test.ts`), and an unchanged result stays the same value (`apps/web/src/lake/share.test.ts`).

## The speed of a change

The bar (MAR-177): a change to a Lake that holds 10,000 files takes about as long as the same change to an empty Lake. Two things keep it so. The clock learns the latest timestamp from one row ([events.md](events.md#the-clock)), and neither a rename nor a file operation reads a table from end to end.

`pnpm -F @knowledge-os/lake perf` measures it (`packages/lake/perf/commits.ts`). Like the speed check, it isn't part of `pnpm test`.

**Protocol.** A Lake in memory on Node's adapter, where an operation returns once the leader has its events, as on the server. It syncs with LiveStore's mock backend in the same process, as every real device syncs with the server. 50 renames of one object for warm-up, then 50 that are timed; then 10,000 files recorded with `Files.record`, each with a placement; then the same 50 renames again. A rename's time is the median of the 50. The check fails when a rename takes more than twice as long with the files as without.

The backend matters. Without one, LiveStore 0.5 keeps every event as not yet sent and goes through them all at each commit, so a commit takes longer with every event in the history. The Lakes of the unit tests have no backend, and the first measurements of MAR-177 were made on one, so they show this growth on top of the clock's: after the fix a rename there still went from 2 ms to 6 ms. A real device has that cost only for the changes it hasn't sent yet, such as those made offline.

**Results** (Apple M4 Pro, macOS 26.5, Node 24.16, 2026-11-14):

| | Before, at `cf7416a` | After |
|---|---|---|
| A rename in an empty Lake | 2.2 ms | 2.3 ms |
| A rename with 10,000 files | 9.9 ms | 2.0 ms |
| Recording 10,000 files | 65 s, from 3.0 ms each for the first thousand to 10.1 ms for the last | 27 s, 2.7 to 2.9 ms each throughout |
| The server's first pass over a folder of 12,000 small files, blob store included | 105 s | 48 s |

The last row is the real server (`apps/server`) watching a folder of 12,000 files of some 30 bytes, timed from its log: from the line that says the folder is new to the line that sums up the pass.

About 2 ms of every change here is the wait for the leader to have the events, which is checked every millisecond. The web app doesn't wait for it.

**In a browser.** Measured once with the speed check above, Enter on 'Create', in the same Lake of 300 objects, with one addition that isn't kept in the repository: the test's server watched a folder of 10,000 small files, and the page was measured once the server had recorded them and the browser had pulled them all (Chrome 157, same machine and day).

| | Main-thread work, median / worst | Runs of 30 under 16 ms |
|---|---|---|
| No files, after | 9.5 / 10.9 ms | 30 |
| 10,000 files, before, at `cf7416a` | 15.8 / 17.2 ms | 19 |
| 10,000 files, after | 9.3 / 9.7 ms | 30 |

The structural side of the check is in the unit tests: SQLite's plan for every read that a rename and the four file operations make, the clock's included, names no table that is read from end to end (`packages/lake/src/Lake.test.ts`), and the clock's row is right after events from another device, a restart, a rebuild from the history, a sync after working offline, and LiveStore's undo of an event (`Clock.test.ts`, `Sync.test.ts`).

## Known limits

- The folder watch lists the whole watched folder on every pass. It hasn't been measured on a folder with tens of thousands of files.
- A file edited and moved between two passes of the folder watch is recorded as a new file, and the old one as gone.
- A file that moved or was renamed is taken into the blob store again, because the folder watch tells a moved file only by its bytes: the pass reads the whole file to hash it, about half a second for 600 MB. As a clone that takes no room. Where the file system can't clone, it is a full copy once more, which then takes the place of the blob with the same bytes. Telling a moved file without reading it needs the server to remember each file's inode number, which it doesn't yet.
- A file whose modification time changed while its bytes didn't is read into the blob store again at every pass: a version keeps the modification time it was first seen with, and the server remembers nothing else about what the file looked like.
- What a folder's watch couldn't read is only in the server's log.
- Whether a folder is watched, where it is on the server's disk and how its watch is doing is known to the server alone: it isn't in the Lake, and the web app doesn't show it. The web app has no way to stop the watching of a folder.
- Whoever reaches the web app can list the folders on the server's disk and have the server take one in. There is no authentication yet, so this rests on `LocalOnly.ts` and on `ALLOWED_HOST` being a name only the owner's devices reach.
- A folder added by mistake can be stopped, and stays in the Lake with the files recorded until then, and their bytes in the blob store: nothing removes them.
- A watched folder that was renamed or moved is known again only on the same disk, and only where the file system gives a creation time, as APFS does. Otherwise it is taken for a new folder, and its files are recorded a second time, unless its path is changed in the server's list by hand first.
- Another folder put at the path of a watched one is taken for that folder: the folder watch can't tell it from a folder restored from a backup. The log says that another directory is there.
- The Lake doesn't say which of its folders is watched now.

- Every live query runs again after every Lake commit; only the results are compared. Finer invalidation would mean queries that say which rows they read.
- A device's commit goes through every event it hasn't sent yet (LiveStore 0.5), so a commit takes longer the more changes are waiting, about 0.15 ms more for every 1,000 events on Node's adapter: a device that works offline for long, or a Lake opened without a sync backend, as in the unit tests.
- Each tab ever opened leaves its document behind in the browser: LiveStore 0.5 client documents can be set but not deleted. They are small; clearing the documents of sessions whose lock nobody holds is a follow-up.
- A reloaded page waits up to 500 ms for the page before it to let go of the tab's session; a duplicated tab always waits that long before it starts a session of its own. A page before it that holds on longer (rare) leaves the reloaded tab with a new session, so its open pickers and refusals are gone.
- A field added to the tab's document later needs its default in `emptyTab` (`src/screen/tables.ts`): LiveStore fills a document written before the field from the defaults when it reads it.
- Two sync bugs found while measuring, both older than MAR-138: a reload during a new browser's first pull stops the pull (MAR-137), and a change made during that first pull can stay unsent (MAR-140). The speed check waits for the first pull to finish, since it measures a page in steady use.
