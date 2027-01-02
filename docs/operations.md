# Operating the installed copy

For the person who runs Knowledge OS on a Mac without developer help. Nothing here needs Terminal except where it says so.

## What starts when, and what you see meanwhile

The app, the local model server and Docker Desktop start only after you log in to the Mac. They are a LaunchAgent and an app of your
login, not a service of the machine. So after a restart the app is not there until someone logs in. FileVault prevents automatic login:
with FileVault on (the default and the safe choice) the Mac asks for the password after every restart, and that is when everything
starts. Turning FileVault off to get automatic login lowers the protection of the whole disk; the choice is yours.

While Docker Desktop is not running yet, work that needs it (the description of a file by the Harness) is **held**: the Models page
shows it under **Workspace health**, "Processing queues", as held on the container runtime, it uses no attempt, and it goes on by itself once Docker Desktop is up. Nothing is skipped or failed.
The pipeline asks Docker itself (`docker version`), so a stopped Docker is never mistaken for a missing image; the same check runs again
every minute while it is down, once however many files wait. A local model server that stops is held the same way (the log's `DEPENDENCY_CHECKED`); a graph run asks its model's endpoint once before the first note and again after a failure (`MODEL_ENDPOINT_CHECKED`). Only a run that stops before its first note because the endpoint does not answer is not counted as a failed run; a run that finished at least one note resets the count, whatever ended it. A file that is itself the
cause of the stop is released once and then counted, so it cannot hold the others up for ever.
The same holds for speech recognition waiting for its model files: recordings wait and go on by themselves when the files are back, and the
dependencies show it as `speech_weights`. Recordings that an earlier version had already ended with `media_dependency_unavailable` do not start by
themselves: press **Retry now** on that group once.
A file whose work takes the server down three times (three starts cut short by a crash of the server, not by a stop you asked for) is ended `attempts exhausted` like any other file that fails three times, so that it cannot bring the server down for ever; **Retry now** on its group starts it again with a fresh count.

## Pictures that could not be read

When the model that reads pictures and scanned pages does not answer, a file is still converted: its text is there at once, found by search, and its row
says **Partly read**. When reading works again, that is when both the page model on this computer and Docling are up, the app reads the pictures by itself, up to three times, 1 and 5 minutes apart. The
better note replaces the first one only when it has a picture the first had not and has lost none.

**The description waits for the pictures**, so that a file is described once and with them. The Models page shows such files under **Workspace health**,
"Processing queues", as "held · pages waiting", and the graph waits too, because it takes only finished files.

- The description goes ahead with what is there when no reading by itself is left, or when the longest wait is over: by default a day after the file was
  converted. If the page model and Docling are both up by then and no reading was tried within that time, one reading goes first.
- `KWIZ_PICTURES_WAIT_MS` in the server's environment sets the longest wait, in milliseconds (`86400000`, a day, when left out); it applies from the next start.
- **Enrich again** is refused while a description waits. To have the description sooner without the pictures, remove the page model from the models file and restart
  the app.
- With a cloud page model nothing is read again by itself, because it would spend money, with one exception: pictures it was not asked for because its key was missing are read once when the key is there, and the description of such a file waits for them.

**A file that is already described is never read again by itself.** It says "Partly read" and is in the group "convert · pages unread", like every file whose pictures
nothing will read by itself, such as those the model refused.

- Press **Retry now** on that group when the page model is up. The files are converted and described anew, and each new description replaces the old one.
- If the page model cannot read again what the note already has, the note and its description stay as they are, and the pictures stay in this group. A file started again keeps its note unless the new reading is shown to be no poorer. After an outage, start it again when the page model or its key is back.
- After the update, files an earlier version left unread because the model could not be reached, and that have no description yet, are read by themselves.
  For the described ones, and those it recorded as refused by the model, which cannot be told from real refusals, press **Retry now** once.
- **Files that came in before the page model was set up**, or before a rule let them go to it, are in this group from the next start: they turn from "Ready" to
  "Partly read", and nothing is read until you press. Files whose text the OCR read well are there too, because the count does not tell them apart. If they have
  no description either, press here first: one press reads the pictures and describes the file, so the skipped descriptions need no press of their own.
- With a cloud page model a press costs money for every file in the group, for the pictures and for the description, and no figure is known before. Both count toward the spending limit, when one is set. When it is reached, the rest stay in the group with that reason; press **Retry now** when it has room again (under the owner profile, from the next day, UTC). A file whose finished paid description cannot be paid for again is not started and keeps its note. A model on this computer costs nothing and is never held up. One press
  takes at most 500 files. A PDF, web page or e-book with more than 16 pictures, or any file with a picture the model could not read, stays in the group: another press begins with its first picture again
  and is paid again.
- A Word, PowerPoint or Excel file with more than 16 pictures says "Partly read": the first 16 are read, and each further one has a line in the note, such as "Picture 17 not read: at most 16 pictures of a file are read." Such a file is not in the group for this reason, because another try would read the same 16. A file converted before this version keeps its note as it is until it is converted again: a presentation or workbook with more than 16 pictures does not say that some are missing.
- A picture beside a web page, a TIFF or another image of more than 16 frames, a picture whose text was too long to keep and one whose place on the page could not
  be read say "Partly read" too, but another try is not expected to change them: a file with only such a loss is not in the group, and the app has no button that
  converts that one file again.

## The Operations view

The Models page shows, in one place: the release, each service (pipeline, search, graph) and whether one stopped, the queues with
the oldest waiting time, the failure class of each group, when the next retry happens and how many starts of three were used, the
models and their versions, free space, the last verified backup and how old it is, the last cleanup and the last update.

- **Retry now** on a group starts that group again with a fresh count. It acts on the files of that stage and reason only. It is offered on failed, exhausted and
  skipped groups of files, and on the search index and the graph. After a description ended `attempts exhausted`, open the Models page, find
  the group "describe · attempts exhausted" and press Retry now; one press retries up to 500 files, and a second press takes the next ones.
  A group that is only *held* has no button, because it continues by itself; the one exception is the search index when its vectors are held: it has a button. A group "describe · section map unavailable" with "page model text would be lost" or "text would be lost" has no button either: rereading these files locally would lose text, so their notes are kept as they are, without a new description.
  After an update that recovers units, two presses may still be needed: **Retry now** on the skipped descriptions when the recipient is a cloud model (the update never spends money on its own), and **Retry now** on the conversion of a file whose stored base is missing.
- **Renew these files** appears when files were read or described by an earlier version whose method has improved since. It reads and describes them again, or only describes them where the reading is of the present method: one at a time, after all other work, and only when you press it. The count shows what is left. A restart goes on with it; **Stop after this file** ends it, and the rest stay offered. It uses the models: a cloud model bills for pictures and descriptions, which count toward the spending limit when one is set, and recordings are transcribed again. The text of a file stays until the new one is ready, and for good if the new one fails or lacks something that the old one has: the text of a page or picture, the transcript, the description. Each picture or page that had a text must have one again, from a page model if the old one came from a page model; in a PDF, a picture that stands in the note as a table with the words of the file's own text counts too. More texts elsewhere do not make up for it. Where the pictures of the two readings cannot be matched, there must be no fewer texts than before. Only that a text is there is compared, not its words: a new text of the same picture, or a new transcript, can be shorter or different. A file that would lose something now, because a model is not set up, not allowed for it, or has no key or weights, is not started; the page names what stands in the way, and there is no button when that holds for every file. For files that were tried and kept their text the page gives the number and the reason, and the list of files marks each one **Not renewed**; they come last at the next press, which reads and pays for them again. Three failures in a row that would meet every file, such as a model that cannot be reached, end the run, and the page names the reason.
- When a file is read again and that fails, what stood before comes back. **Reread failed**: the reading failed and the earlier text is kept. **New description failed**: the file was read, its new description failed, and the earlier text and description are kept. The file stays in the group of that step and reason until you press **Retry now** again, which reads the file from the start; pictures read by a paid model are then paid for again. If the original is gone or was changed, the earlier note does not come back.
- **Resume service** appears when a service stopped after repeating failures. It allows one new start.
- **Save diagnostics** downloads one file: the record of each stop and the current status. It holds codes, counts and times; it never
  holds names, paths, contents, keys or addresses. You may send it to whoever helps you.

Failures come in classes. A *reversible* failure (a model that did not answer in time) is retried by itself twice, after 1 and after 5 minutes.
A *dependency* (Docker is not running) is held and continues when it is back. A failure that *needs you* (a spending limit, a setting)
is never retried by itself and the view names the setting. A *permanent* failure (an unsupported file) is not retried by itself; you may press Retry now.
A service that fails five times in a row with the same reason within 30 minutes stops, so that it does not retry forever; the view says so.

**What "could not be read" means.** The view never shows a value nobody could read as an empty or a good one. When a part could not be read it says so on a line of
its own, and the value beside it is "not known": the state of search ("The state of search could not be read."), the groups of the pipeline when its worker did not answer
("failed or waiting files may be missing here"), what the updater recorded (a journal that is cut or holds no valid state, or a status file with no valid reason:
"What the updater recorded could not be read in full."; only an unreadable journal makes the update "not known") and, after **Retry now** on files, the list of files
(it starts the files it found, or says "Nothing was started", and says the list could not be read to its end). A file or folder that does not exist yet is not an error: it says "none yet".
The number of notes a graph run left is shown only when the run came to its own end; after a run that failed, was refused or was stopped by the app, it says "The number of notes left is not known", and **Retry now** stays.

### A key that is missing or refused

It stops only the jobs of its provider. Notes, new files and search by words go on. The **Models** page names the key, the place where it is expected and the jobs that wait.

- **Missing, or its file is not safe:** put the key at that place, in an ordinary file of yours that only you can read (`chmod 600`). The jobs go on by themselves within a minute.
- **Refused by the provider:** put the right key in the file: waiting work goes on within a minute. Files already tried with the refused key may wait for **Retry now**.
- **Start the app again** (log out and in) after you set a variable, after you put right a Keychain entry that was refused or that the app may not read, and in every case when `models.toml` was changed meanwhile.
- The graph does not go on by itself: start it again. Files already described keep their unread pictures until **Retry now**.
- Only a setup without a models file still does not start the pipeline without its key.

## Access keys

Update 1.0.5 adds access keys. They are **off** until the owner turns them on, and while off every answer is as in 1.0.4. They are one switch on the **Models** page, in the section **Access keys**, shown only on the Mac's own address.

**What keys stop.** While the program runs, its address gives nothing of the library to anyone without a key: no agent, program, web page, container, virtual machine, other account or other device. The owner's key opens everything. An agent's key opens the MCP address of one workspace and the bytes (`/content/<id>`) of that workspace, and nothing else. Two things need no key: the page's built files (else there is no place to sign in) and a short `GET /operations/status` with only the release, services and page counts (the updater asks it after an update).

**What keys do not stop.**
- A program that runs under your own Mac account, an agent with a shell among them, when it goes around the address: it can read the library's files, its copies and this browser's data on the disk, another agent's key in that agent's settings, and the key of a graph run while the run goes on. It can delete the keys' file, as you can, or add a key of its own (the page's list shows it). While keys are off it can turn them on itself; the way back is the one for a lost key.
- A program that takes the address while Knowledge OS is closed for an update, a copy or a restore, or that listens on `[::1]` when a page is opened as `localhost`. Open pages and agents send it their keys. In doubt: **New owner's key…** and new keys for the agents.
- Anything read before: copies made, files downloaded, pictures in the browser's cache.

Keys close the address, not the disk. Copies hold no key, but the whole library: keep them on a disk only you can open.

**Turning on.** Close every other page of Knowledge OS in this browser first; the page asks for it and waits. Press **Turn on access keys…**, then **Turn on**. The page shows **your owner's key once**: save it in a password manager, then press **I have saved it**. Agents that are connected stop until you give each a key, and other browsers and devices must reload and sign in with your key. While an update can still be taken back, the page refuses (`update_in_progress`): wait until it is decided.

**Connecting an agent.** **New key…**, a name and a workspace. The page shows once the address (`http://127.0.0.1:<port>/w/<id>/mcp`, for the default workspace `http://127.0.0.1:<port>/mcp`), the header `Authorization: Bearer kos_agent_…` and a line for Claude Code. **Take away** stops that agent at its next request, without a restart; what it read, it keeps. Keys are never in a link, a log, a diagnostic or the history.

**A lost owner's key.** Nothing of the library is lost. On the Mac where Knowledge OS runs, open «Состояние»: while the file of keys is there it names this address and the file to delete (`<state folder>/access.json`; in Finder: Go, **Go to Folder…**). Delete it: keys are off at once. Open the page again, turn the keys on anew, and give each agent a new key. The former owner's key stays dead. While a browser on this Mac is still signed in, nothing has to be deleted: press **New owner's key…** there. Press it too when a program may have seen your key.

**Going back to 1.0.4 opens everything.** Version 1.0.4 knows no keys, so after a way back ("Going back to the previous version after a successful update") every program on this Mac can read and change the library again, whatever the page said before. The file of keys stays, and the next update to 1.0.5 closes the addresses with the same keys. The page of 1.0.4 that made that update then goes on saying that Knowledge OS is closed for it: reload the page. An update from 1.0.4 to 1.0.5 leaves keys off.

**Copies and restore.** A copy holds the three folders and no key; the file of keys is outside the library and stays. After a restore, a key taken away stays away and a key made after the copy still works. Another installation or another Mac has a state folder of its own: keys are off there until turned on there. A state folder brought back from Time Machine by hand brings back the keys of that day; the page's list shows them.

**Reverse proxy.** A reverse proxy in front of the server must not log the address of `/sync`: a browser's key is in its query ([deployment.md](deployment.md#https-and-the-reverse-proxy)).

**The transfer kit.** Its script needs the owner's key when keys are on. Turn keys on **after the last `transfer` and `compare`**. If they are on already, give the script the key in a file (`--key-file`), and delete that file at the end and press **New owner's key…**.

## Updating

**On the page.** Knowledge OS looks for a newer version once a day and gets it ready. Every page on this Mac then says so. Press **Update now** and keep the page
open: the app closes, makes a copy of the library, builds and checks the new version, and opens again by itself, usually within 5 to 15 minutes. An
open page does not hold it back; a running graph does. **Models → Updates** shows the installed version and when it was last checked for a newer one, and has
**Check now**. `"look_for_updates": false` in `<state folder>/ops.json` stops the daily look; **Check now** still works. The look asks GitHub and sends nothing
of the library; when there is a newer version, the app downloads it from GitHub. macOS may say once that Knowledge OS can run in the background: leave it switched on, the update runs there. A version that needs
something put in place by hand has no button: the page links to its description.

**From files.** The second way, for a version that came as files. Put them into the folder `package` inside `<state folder>/commands`, which `setup` made, and double-click
**Update** in `commands`. With nothing in `package`, **Update** says so, opens the folder in Finder and changes nothing. Put the files themselves
there, not the folder they came in, and take the files of an earlier version out first. Files whose version is already installed are refused
(`already_installed`), so leaving them there does no harm. (An install with a protected profile has its own update folder: use the **Update** in it.)

**What an update needs:**

- the disks with the app's data and with the copies, both connected;
- free space for one more copy in the backup folder and for a second store beside the present one; without it nothing changes (`insufficient_space`);
- the network, because the new version is built on this Mac;
- time: the copy, the check and a return of the copy may each take up to 12 hours with a large store. Leave the Mac on and logged in;
- the pipeline and the search running after the start. The graph only has to be as it was: idle, busy, or not available for the reason it gave
  before. A model server or Docker that is down does not fail the update, nor does a key that is waited for; a graph that was stopped by failures does.

**Lost originals.** The app keeps its own copy of each file. **Update** looks for copies that are lost, names every file in Terminal and in `Lost files.txt` beside **Update**, and asks. Press **Stop** first and bring them back ([below](#a-lost-original)); nothing was changed. **Go on without them** accepts only the files that were named. One that comes back is no longer accepted as lost.

**What can stop an update, and what to do.** The sentence it prints ends with the code. A program that is missing, does not start or does not suit the new version is named before the app is closed.

| Code | What to do |
|---|---|
| `already_installed` | Nothing: this version, or a newer one, is there already |
| `manifest` and every code that begins with `manifest_`, `checksum_mismatch`, `prerequisite_missing` | The files in `package` are not a whole new version that fits the installed one. Put the files themselves there, not the folder they came in, or ask for them again |
| `tool_missing`, `tool_broken` | Put the folder `KWIZ Releases` back as it was, or install the program it names again at the same place |
| `tool_download` and every code that begins with `download_` | Check the network |
| `tool_unsuitable` | The new version needs another Node or uv than this install has. Keep the installed version and send the updater's log to whoever gave you the new one |
| `not_taken` | Nobody ran the update for 10 minutes after **Update now**. Check that Knowledge OS is switched on in System Settings › General › Login Items, then press again |
| `not_ready`, `by_hand` | The page's version is for another installed one, or needs a step by hand. Press **Check now**, or open the release |
| `graph_running`, `app_not_running` | The graph began after **Update now**, or the app did not say whether it runs. The app was not closed. Press again when the graph has ended |
| `disk_refused`, `disk_silent`, `disk_rights`, `disk_readonly` | The disk with the copies takes none: [the table there](#why-no-copy-is-made) says what to do |
| `launch_change_declined` | Use **Update** with files once: it asks whether it may change how the app is started |
| `git_missing` | Run `xcode-select --install` and wait for its end |
| `insufficient_space` | Free space on the disk with the data and on the disk with the copies |
| `store_missing`, `backup_folder_missing` | Connect the disk with the data, or the disk with the copies |
| `history_missing` | Give access to the file that **Status** names |
| `originals_lost` | You pressed **Stop**, or the update was started on the page, which never goes on without them: bring the files back, or use **Update** with files and go on without them |
| `snapshot_incomplete` | The copy lacks files that nobody knew were lost, or a database cannot be read. Do what the lines below it say |
| `clients_still_open` | Close every page of the app in every browser |
| `processes_remain` | The app did not close within a minute. Restart the Mac, then start the update again |
| `update_incomplete`, `intake_paused` | An earlier update or restore has not ended. Double-click **Status** |
| Another code | Do what the printed sentence says. `snapshot_failed`: run `store backup` to see why. `snapshot_unverified`: check the backup disk. A code that begins with `install`: check the network and the free space. `check_failed`: keep using the installed version and send the updater's log to whoever helps you |

With files, a window shows what changes, the risks, the migrations, the space it needs
and how long the app will be unavailable (including the search rebuild). It asks you to close every browser tab of the app and waits until
they are closed. **Update now** opens no window, and the page says how it ended. Both ways take a backup first and verify it; with no verified backup nothing changes. If the new version does not
pass its check, the update returns the previous code and the data by itself and says so. Double-click **Status**
to see the last update, an update that was interrupted, or why the app stopped.

If the new version was started and then failed its check, the data comes back from the copy into **new folders** (`knowledge-os-g<N>` beside the
present ones). The former folders stay as they were left, and **Update** and **Status** name them; delete them by hand when you are sure. If it failed before
its first start, the folders in use stay in use, and the disk with the copies is not needed for the way back.

What happens to text typed meanwhile is different for the first update to this release ([install.md](install.md#update)). From the next one on, what you type in an open page while a new version is checked waits in that browser and usually arrives by itself within half a minute after the app is back. If the new version had already added something of its own, it does not arrive, and the page says that the server's history was replaced. Then press **Load restored history** once in that browser. It asks before it deletes that browser's copy, which may be the only place that has changes the restored data lacks: copy what you need first, then confirm. A change that the previous version can't read stays in that browser: the page says that it met a change of a newer version and stops syncing. Reload it when the newer version is running, and the change is sent. If the page says that some of the last changes made on it are not saved in this browser, copy them first: they are lost when you reload, and the browser asks before that. **Update now** does not wait until the other pages are closed, so finish what you type there first.

### What an update makes again

The update itself changes no note. Afterwards the app does only what stands here. Files that have no note yet, such as all files of the November version, are converted at the first start.

- **By itself, once.** The databases get the form of the new version. The search index is built anew when the new version cuts notes in another way ([deployment.md](deployment.md#the-search-module), "An update that changes how notes are cut"); the update from the pilot does so. Every passage is then embedded again: that takes time with a local model and costs money with a cloud one. Files that an outage left without their pictures and that have no description yet are read again when the page model is on this Mac; with a cloud page model, only the pictures it was not asked for because its key was missing. A description that a stopped Docker had ended is made when its model is on this Mac.
- **After your press.** The same descriptions with a cloud model, and pictures left unread in a file that is described: **Retry now** on their group. **Update graph** reads every described note once more, at the price of its model, when the new version reads notes for the graph in another way; the update from the pilot is such a one. Another note gets a new reading or a new description only when you ask for it: with **Renew these files** for what an earlier version made, or, after some descriptions that failed, were skipped or were cut short, with **Enrich again** in its Note panel. A note that is made anew is read by the next **Update graph** again, so press **Renew these files** first if you want both.
- **Finished work of the present method stays.** An update starts no conversion, description or graph reading of it again.
- **What you corrected in the graph stays.** A value you correct, a field you clear, a link you add or remove and an object put in the trash (an agent does that over MCP; the page has no button for it) stay as you left them when the graph is updated. What the note says instead is in the object's history: **Open in graph** on its page, then "History" on the right. If you set a field back to what the note says, it follows the note again. The program notices a change of yours when it next reads a note about that field, so a change you undo before that leaves no trace. If an update of the graph was interrupted, let the next one finish before you correct a field by hand.
- **What an older method made.** The Models page says under Operations how many such files there are, and **Renew these files** reads and describes them again ([The Operations view](#the-operations-view)).

### Going back to the previous version after a successful update

There is no button for it. It takes the code of the previous version and the copy the update made before it changed anything. Only that copy leads back: the previous version refuses the newer pipeline store. **What is lost:**
everything entered, uploaded or changed since that copy is not in the app any more. It stays only in the folders the newer version used, which the last
command names. Files deleted and consents withdrawn since then come back, and files that are in a watched folder now come in again as new ones.
The copy brings back its own `models.toml` and its own search index as they were before the update, so the index is not built again. If you carry later changes of
`models.toml` over by hand after going back from 1.0.4, leave out the table `[jobs.read_pages.listed_prices]`: the earlier release refuses the whole file.

**Access keys do not come along:** 1.0.4 knows none, so while it runs everything is open ([Access keys](#access-keys)).

In Terminal, with the `PATH` of [deployment.md](deployment.md) ("The app"). Use your own paths and the label of your LaunchAgent. Close every browser tab of the app first.

First list the copies, and take the one made just before the update. Its line begins with its ID and names its release:

```sh
STATE="<state folder>"
LABEL="<label>"
"$STATE/commands/store" restore
```

Then, in the same Terminal window, put that release and that ID into the lines below and paste them together. They close the app, put the code of that release
back, build it, put the copy into new folders and start the app. A line that fails stops the ones after it:

```sh
launchctl bootout "gui/$(id -u)/$LABEL" &&
cd ~/Applications/knowledge-os &&
git checkout --detach <release> &&
pnpm install --frozen-lockfile &&
pnpm build &&
(cd apps/mdfy-pipeline && uv sync --locked) &&
(cd apps/search && uv sync --locked) &&
"$STATE/commands/store" restore <ID>
```

It went well only if the output says "restored into generation" and names the new folders. If `bootout` fails because the app is already closed, paste the rest without that line.

- From `bootout` to the last command do not log out, restart the Mac or double-click **Status**: that would start the previous version on the newer data.
- If a line after `bootout` fails, or the last one ends without "restored into generation", close the app again with the `bootout` line and go
  forward: `git checkout --detach <the newer release>`, the same three build lines, then **Status**, which starts the app on the data it had.
- Afterwards `store back` is refused (`former_store_newer`): the newer version's data is not opened by the previous version. The same files in `package` can
  be installed again with **Update**.

  The records are kept per workspace, outside the folders of your data: in a subfolder of the updater's state folder, or, without one, in a folder named `Knowledge OS Diagnostics` beside the app's support folder (one subfolder per data folder). A file holds only its own workspace's records, plus the install's start stops that the launcher recorded.

## Backing up and restoring

After `setup` ([install.md](install.md), "First start, in order") the folder `<state folder>/commands` holds the command `store`. It asks no question. One command runs at a time; a second one ends `busy`. When a command refuses or fails it prints one plain sentence, what happened and what to do next, with a code in brackets for whoever helps you; the codes are those named below.

- `store backup` closes the app, copies the three folders with every workspace, checks each file and each database, and starts the app again, whatever the result. Exit 0: a whole copy. 3: a copy made, but some originals (a file's bytes that a history or a pipeline item names) are missing or damaged in the store; every file is named with its place and workspace, also when several share one original, and the copy is never called complete. 1: no copy; the app runs again and the reason is printed: `stop_not_proved`, `store_in_use` with the program's name, `port_in_use` with the port, `store_changed`, `copy_mismatch`, `integrity_failed`, `symbolic_link` or `folder_unreadable` with the path, `insufficient_space` when the disk filled up, `io_error`. 2: refused before the app was closed: `busy`, `not_set_up`, `update_incomplete`, `store_missing`, `backup_folder_missing`, `backup_folder_unsuitable` (the folder overlaps one of the store's, the state folder, the clone or a watched folder), `insufficient_space`. A copy that Knowledge OS starts by itself, or that you start on the page or in **Копия на диск**, asks once more right before it closes the app, and is refused with `graph_running`, `tab_open` or `app_not_running`. Nothing was closed then, and the next look is an hour later.
- <a id="a-lost-original"></a>**A lost original.** To bring one back, upload the same file again in the workspace that is named. If the page asks what to do with it, choose **Keep existing**, or **Cancel** when the file is in the trash. One upload brings back every file with the same content. A lost earlier version is uploaded as that version.
- **The port and the waits.** Each `store` command takes the port from `PORT` in the `EnvironmentVariables` of the plist it was given (8100 when the plist has none; the port `setup` recorded only when the plist cannot be read or `PORT` is not a number from 1 to 65535). `setup.json` and `ops.json` keep their form, so an older updater put back by a rollback still finds them; a protected install keeps `server_url` of its `ops.json`. If `PORT` was changed and the agent was not loaded again, the app still runs on the old port and the tab count cannot be read: the command ends `clients_unknown`, and its sentence names the port; load the agent again ([deployment.md](deployment.md)). An install made by a version before this one whose port was changed after `setup` is updated by its old updater, which still asks the recorded port: once, before that update, set `server_url` in `ops.json` to the new port by hand. While a command works it prints, each line at once: that the copy is being checked, that files are being written, and for each wait what it waits for (the app says how many tabs are open, up to 2 minutes; the app closes, 1 minute; the app answers after the start, 10 minutes; the app brings the data to its version, 10 minutes, only after `store restore` or `store back` to data of an earlier version), the port when it asks one, the time it began and the longest wait, and again every 30 seconds. A line does not say how much is left. Refusals: `store_in_use` with the program's name when a program holds a file, with "the app itself" while its agent is loaded; `port_in_use` (exit 1) when the agent is unloaded, no file is held and another program still answers on the port: quit it, or give the app another port in the LaunchAgent and load it again; after a start, `restore_check_failed` with the detail `server_not_answering` (nothing answered within 10 minutes, or the app itself answered with an error), `port_in_use` (something answers that does not hold the store's history open), `app_on_another_store`, or `schema:<file>` (the app answered, but did not bring that database to its version within 10 minutes, or gave up starting). In each case the former data is in use again. The updater's log has `PORT_CHOSEN` (`port`, `from` = `plist`, `default` or `setup`), `WAIT_STARTED` and `WAIT_ENDED` (`what`, `port`, `limit_s`, `waited_s`, `outcome`), and `COPY_FAILED` and `RESTORE_FAILED` carry `port`.
- Room: the store's size plus 5 % must be free in the backup folder. A copy that was cut leaves `<ID>.partial`, which is never listed or used; the next backup removes it and nothing else.
- A copy is not encrypted. Anyone who can read the backup folder can read the data; keep it on a disk only you can open. Keys, the Keychain, the LaunchAgent, model weights, the Docling runtime and the container image are not in a copy. `copy.json` names each by path or name, a Keychain item by its provider, and a key reference that is not valid by its provider only. It also holds the home folder, and of the LaunchAgent its label, its port and the values of the settings that say how the app works, such as `ALLOWED_HOST` or `KOS_LOCAL_MODELS_ONLY`. Every other variable is there by name only, because it may be a key. A models file is copied as it is: a key typed into it is in the copy in plain text. `store backup` and **Update** name the provider and the file when a key reference is not valid.
- The page does the restore too: **Models → Storage and backup**, **Restore from a copy** ([Copies by themselves](#copies-by-themselves)). If you used the page, press **Go back to the library before that** there to undo it. The commands below are the second way and do the same work.
- `store restore` lists the copies. `store restore <ID>` first prints the copy's date, release and missing originals, and **what comes back**: files deleted and consents withdrawn since the copy are there again (withdraw them again), later changes and uploads are not (they stay in the former folders), changes another device has not sent yet may be lost, and files of watched folders that changed since come in again. Then it waits for every browser tab to close, closes the app, writes new folders `knowledge-os-g<N>` beside the present ones (hashed again after writing), rewrites the stored paths of the pipeline's items and the workspaces' settings, switches to them and starts the app. It checks that every workspace answers from these folders, that every database has this release's shape and that each history is at least the copy's. If the check fails (`restore_check_failed`) the former store is put back and the app starts on it. The command can be run again; it takes the next number. Then it names each key and model file it does not find, with its workspace, path and jobs: put each back at its place ([above](#a-key-that-is-missing-or-refused)). Restoring a copy of another version needs git.
- A copy whose record is missing or changed is listed as DAMAGED and cannot be restored. `copies_away`: the disk with the copies is not connected. `copy_version_unknown`, `former_store_version_unknown`: put that version's package back first, with **Update**.
- `store restore --from <copy folder>` restores a copy by its path, also one made by another install; it only reads that folder. `--to <folder>` names another place, and is needed when a disk of the present folders is gone (`place_missing`). A copy of a newer release than the installed code is refused (`copy_newer_than_app`), and a damaged one with its first path (`copy_damaged`).
- Nothing deletes the old folders; the command names them. After a restore press **Load restored history** once in each browser and confirm. This deletes that browser's copy, which may be the only place that has changes made after the backup or never sent to the server: copy what you need first.
- `store back` switches to the store used before; run it again to return. It knows one step back: after a second restore it opens the store used between the two, and the folders from before the first stay where they are. To keep the way to those, run `store back` before the second restore. `store new-store` starts an empty store beside the present one (only `models.toml` is carried) and deletes nothing; it prints every folder of earlier stores you can delete by hand.

### Copies by themselves

**Choose a disk once.** Connect an external disk, open **Models → Storage and backup** on the page, and press **Copy to this disk** beside it. **Make a copy now** and **Choose another disk** are there later. The second way is the file **Копия на диск** in the `Knowledge OS` folder of your home folder, or in `Knowledge OS (<port>)` for a second installation. No update chooses a disk for you, so do this after the first one too. Both offer disks of their own in APFS or Mac OS Extended that can be written to, never exFAT, a network disk or an APFS volume of Time Machine, and ask again when the disk is not encrypted. An older Time Machine disk in Mac OS Extended can be in the list: do not choose it. macOS asks once, on the screen of this Mac, whether Knowledge OS may use the disk: answer "Allow".

**When a copy is made.** About once a day while the disk is connected. There is no hour to choose: the app looks at login and every hour, and a copy is due 20 hours after the last one (`copy_after_hours` in `ops.json`). Knowledge OS closes for the time of the copy and opens again by itself. It always waits for a running graph. An open page holds it back only until the last copy is 36 hours old; then the app closes although the page is open.

**When none is made.** After two days without a copy every page says so and gives the reason ([what to do](#why-no-copy-is-made)); **Models → Storage and backup** gives it at once. `notice_after_days` in `ops.json` changes the two days. Without a chosen disk the Models page counts a copy older than 7 days as old. Nothing deletes old copies: when the disk is full, copying stops. **Update** needs the same disk connected.

**Состояние** in the same folder says when the last copy was made, on which disk, and what a new one waits for. **Обновление** is **Update**. If one of the three files is missing, open Status in `<state folder>/commands`, or start Knowledge OS again: it comes back. If your home folder already has another folder of that name, ours is `Knowledge OS (<port>)`. A schedule of your own named `<label>.backup` is switched off when you choose a disk, and its file is kept with the ending `.former`.

**To restore** such a copy, connect the disk and open **Models → Storage and backup**. Under the daily copies press **Restore from a copy**, pick the copy and confirm. The page only writes the request down; the agent of the copies checks the copy, closes Knowledge OS, puts the copy into new folders and opens the app again by itself, and the former library stays on this Mac. A workspace made after the copy is not in the restored library: it leaves the list, and an open page of it says so and leads to the main page. While Knowledge OS is closed the page keeps looking; when that takes longer than half an hour, open **Состояние**: it says whether the restore still goes on. It works from this Mac's own page only, not from another device, and a running graph or an update that has not ended refuses it. Afterwards press **Load restored history** at the top of the page in each browser. If you picked the wrong copy, press **Go back to the library before that** in the same place; then reload the page in each browser first, and press **Load restored history** only where it still stands. The way back is one step: after a second restore it leads to the library used between the two, and the one from before the first can no longer be opened from the page. So go back first, then restore the other copy. `store restore` and `store back` in Terminal stay the second way ([above](#backing-up-and-restoring)).

### A command that was cut

Closing the Terminal window does not cut `store` or **Update** on an install that was set up: they go on to their end. Ctrl-C, a failed check and a full disk put the former store back at once. If the Mac lost power, or the program was killed, the app does it by itself within seconds, at the next start or at the hourly look of its update agent, and starts on the former store. If the app stays closed after an update that was cut, open **Status**: it finishes the return. After a cut `store` command, what you typed in an open page meanwhile waits in that browser and goes to the former store. If the new store recorded something of its own before that, a notice appears and **Status** names the folders. `store back` opens that store, except after a `store restore` on an install that already had a former store: then it still opens that former one. After a cut **Update** that had started the new version, the data comes back from the copy as [Updating](#updating) describes, and `store back` does not apply. **Status** also starts an app that a killed command left closed.

After a cut **Update** nothing has to be opened as a rule. With an external disk chosen for the copies, keep it connected: macOS does not let the program that starts the app read such a disk, so Knowledge OS, which makes the daily copies there, puts the copy back. That takes a minute or two, longer with a large library. Then the app is back in the earlier version, with the library as it was before the update; press **Update now** again, or open **Обновление**.

### A disk that is away, full or closed

With one of the three folders missing, or another one in its place, the launcher starts no server and creates nothing. When a start fails because the disk of the data or of the originals is full or closed to the app, the launcher waits the same way. It looks every 10 seconds, shows one notice, answers on the app's address with what is wrong, and starts the app when the folder is right again. **Status** names the path. If the disk with the originals leaves while the app runs, the app stays open, says so on every page, and goes on when the disk is back, without a restart. If the disk with the data leaves, the launcher starts a new server after its return. Less than 64 MB free counts as full. Another disk or an empty folder at the mount point is never written to. An older copy that takes the library's place while the app runs or waits is not written to either. After you log out and in, or restart the Mac, the app takes the copy that lies there, so connect the right disk first. Files that failed during the outage are started once more. No `launchctl kickstart` is needed.

An update that was cut or failed waits too, and changes nothing until it can read what it needs: the store's disk, and the copy's when the copy has to go back. The app's address says meanwhile what is waited for and which file to open. It does not answer while the copy is being put back; an open page goes on by itself after that. If the page stays although the disk is connected, open **Состояние**: it takes the update back, or names the disk and the permission that macOS refuses. If the store's disk is gone for good, `store restore <ID> --to <folder>` ends the update: it puts the earlier code back and then the copy. The same command with the ID of another copy ends an update whose own copy cannot be returned (`restore_failed`).

**The record of the folders in use cannot be read** (`pointer_unreadable`): the app does not start, because it cannot know which store is the last one. `store restore <ID>` writes a new record; `store back` then returns to the store used last.

## What the page and the log say, and what to do

### The page

| What it says | What to do |
|---|---|
| A disk or folder with the app's data, your original files or the graph is not connected or not there | Connect the disk, or put the folder back. The app goes on by itself |
| Something else, or an older copy of the library, is in its place | Connect the right disk. To go on with an older copy on purpose, log out and in |
| The app is not allowed to write to it | Give your user the right to write there again |
| The disk is full | Make room on it |
| It does not answer | Wait: the app goes on by itself when the disk answers |
| The app stopped saving when its disk could not be written | Put the disk in order, then log out and in |
| "Some jobs wait for a key" | [A key that is missing or refused](#a-key-that-is-missing-or-refused) |
| "Reread failed", "New description failed" | Correct the reason it names, then **Retry now** ([The Operations view](#the-operations-view)) |
| "Not renewed" | The earlier note is kept. Correct the reason it names, then press **Renew these files** again |
| An upload says that a lost original is back | **Keep existing**, or **Cancel** when the file is in the trash. If the file still shows the old failure, **Retry now** |
| The last copy lacks original files | [A lost original](#a-lost-original) |
| The last copy is old, with a reason | The next table |

### Why no copy is made

The page says the reason in words. The answer of `GET /configuration/models` has it as `backup.cause`, and `backup.causeReason` for a copy that failed.

| Code | What to do |
|---|---|
| `disk_away` | Connect the disk; open it with its password if macOS asks. If you erased or replaced it, choose it again in **Models → Storage and backup** |
| `disk_refused` | System Settings › Privacy & Security › Files & Folders › Knowledge OS › Removable Volumes |
| `disk_silent` | Answer macOS on the screen of this Mac. Without a question, unplug the disk and connect it again |
| `no_room` | Free space on the disk, or choose another one |
| `disk_rights`, `disk_readonly` | Choose another disk |
| `graph_running` | Nothing: when the graph has ended and the app's pages are closed, the copy is made by itself |
| `app_not_running` | Check that the app's page opens. Then the copy is made by itself |
| `tab_open` | Close all pages of the app |
| `schedule_silent` | If this Mac was not asleep or off: check the room on its own disk, and that Knowledge OS is switched on in System Settings › General › Login Items |
| `copy_failed` with `busy`, `io_error`, `store_in_use`, `port_in_use` or `interrupted` | Nothing while the backup disk is connected: it is tried again by itself |
| `copy_failed` with `backup_folder_missing` or `backup_folder_unsuitable` | Choose the disk again in **Models → Storage and backup**, or another one |
| `copy_failed` with `update_incomplete` | Open **Состояние**: it says what the update waits for |
| `copy_failed` with `pointer_unreadable` | `store restore` with the ID of the last copy |
| `copy_failed` with `launch_label_unknown` | Give the code to whoever helps you |
| `copy_failed` with another code | Press **Make a copy now** in **Models → Storage and backup**. If it fails again, give the code to whoever helps you |
| `cause_unknown` | Open **Состояние** |

### The log

`updater.log` has the lines of the updater, the launcher and the daily copy; `server.log` has the server's. The fields are in [AGENTS.md](../AGENTS.md#logs).

| Event | What it means | What to do |
|---|---|---|
| `STORAGE_TROUBLE`, `STORE_LOST`, `SERVER_FAILED_ON_STORE`, and `START_REFUSED` with `store_missing`, `store_closed`, `store_older` or `store_full` | A folder of the library is away, closed, full or another one | As the page says, above |
| `RECOVERY_WAITING`, `RECOVERY_LEFT` | An update that was cut cannot be taken back yet: a disk it needs is away or may not be read. `RECOVERY_WAITING` names the `reason` and the `path`; `cause` of `RECOVERY_LEFT` is a code of [the table above](#why-no-copy-is-made) | Connect the disk. If the page stays, open **Состояние** |
| `SCHEDULE_ASKED`, `RECOVERY_MADE`, `RECOVERY_SETTLED` | The daily copy's program was asked to put the copy back, has tried it, and the app goes on | Nothing, unless `RECOVERY_MADE` says `settled=False`: then open **Состояние** |
| `STORAGE_RETURNED`, `STORE_RETURNED`, `RESTART_ASKED`, `START_ASKED` | It is back, and the app goes on or starts again | Nothing |
| `WORK_RESUMED` | Files that failed meanwhile were started again; `refused` were not | **Retry now** on the group of those that were not |
| `EXIT_CUT` | A disk that does not answer held up the end of the server, and it was ended from outside. Nothing acknowledged is lost | Check that disk |
| `MODEL_KEY_WAITING`, `MODEL_KEY_CHECKED` | Jobs wait for a key; what the last look at it found | [A key that is missing or refused](#a-key-that-is-missing-or-refused) |
| `NOTE_GIVEN_BACK` | A new reading or description failed, and the earlier note is back | **Retry now**, once the reason is corrected |
| `MIGRATE_EXIT` | The store of a workspace was not brought to the new form. With the pipeline on, `STARTUP_FAILED` follows with the reason and the app tries again by itself | If it stays, give the line to whoever helps you |
| `Folder watch made no pass over the watched folder: …`, `Folder watch is held up: …` | The folder does not open, or the watch waits for the disk or its turn | Answer macOS on the server's Mac, or check the disk it names. The watch goes on by itself |
| `RELEASE_LOOKED` of importance 10 | The look for a newer version failed; `reason` says why: `offline` (no network), `github` or `metadata` (GitHub's answer), `git_missing`, `prepare_failed` | Press **Check now** later. If it stays, give the line to whoever helps you |
| `UPDATE_REFUSED` | An update did not begin; `reason` is a code of [Updating](#updating) | As the table there says |
| `ORIGINALS_LOST`, `TOOL_REFUSED` | An update found lost originals, or a program it cannot build with | [Updating](#updating) |
| `CARE_LOOKED` of importance 10 | A daily copy failed; `reason` says why | The table above |
| `CARE_FAILED`, `LOOK_FAILED`, `LOOK_NOT_STARTED`, `APP_FAILED`, `AGENT_NOT_LOADED` | The daily copy could not look or start | Press **Make a copy now** in **Models → Storage and backup** once. If it stays, give the line to whoever helps you |
| `PROJECTION_HELD` with `set_by_hand`, `removed_by_hand` or `object_in_trash` | The graph keeps what you corrected | Nothing |
| `TASKS_LEFT_IN_DRAFT` | Tasks without a doer about which no fact is stored are not in the graph | Nothing |
| `BROWSER_WRITE_REFUSED` | A page from before a restore or an upgrade sent a change | Copy what you need from it, then reload it |

### Known limits

Those that change what you do. The others are in [architecture.md](architecture.md#known-limits).

- Restoring on another Mac is not a supported step.
- After a copy that failed when the app was already closed, the next try can come up to 20 hours later. **Make a copy now** in **Models → Storage and backup** makes one at once.
- A key typed in `models.toml` in the form of a name or a path, or under another field than `key`, goes into the copy, and nothing says so.
- An install without `setup` may have to be started again by hand after a disk returns.
- After the last stored original was lost, or the folder of the originals was replaced by an older copy of it, the app can refuse new files. Log out and in.
- A number that a PDF breaks between table cells, blocks, columns or pages can be stored joined. A note made before this version keeps such a number until its file is read again.
- A file that does not answer holds up everything new in its own folder, and two such folders on one disk hold up the others on it. A change that macOS did not report can take up to 10 minutes.
- **Retry now** with a paid page model pays again for the pictures it already read.
- If a graph update is cut between withdrawing a fact and correcting the page, the old value can stay, also after the next update. Then correct the field by hand.

## A stored file that is missing from the list

If the app is stopped hard while a file is being taken in, the file can be saved but missing from the Library. A hard stop is a kill or a power cut. The server saves each change twice: in its tables first, then in its log. The history and every browser are fed from the log. A stop between the two saves leaves the change in the tables only.

Now the app checks this at each start, on the server and in a browser. It compares where the tables end with where the log ends. If they differ, it builds the tables again from the log. The log wins, because after a kill it holds everything that was confirmed. One line in `server.log` tells it, for example `The state (at 45.0) was not at the eventlog's last event (42.0); rebuilding it from the eventlog.` The line names no workspace and no progress follows; `SERVER_LAKE_READY` marks the end. A healthy start only reads the two ends and writes nothing.

What a person sees after a stop that cut a change:

- A watched file is recorded again by the first folder pass after the start.
- An upload by the button that showed a broken connection was not saved. Upload it again.
- A deletion, a type or an added folder that an agent sent was not done. Ask again.
- An edit in a browser that stopped in its own save is gone. Make it again; the next edits arrive.

The rebuild takes time: about 3 s without it and 7 s with it for 10,000 files, and about 34 s for 50,000 with it. Until it ends the server answers for no workspace. A new page does not load. An open tab works on its own copy and sends its edits afterwards. A rebuild that is killed starts again at the next start.

### Limits that stay

- **A file that was already missing before this update stays missing.** The update rebuilds nothing. Nothing names the file. Do the steps below once if the app was ever killed, or the Mac lost power, while files were being taken in, even if nothing looks wrong. If nothing was recorded after the missing file, the first start heals it. The first rebuild after a later hard stop takes such a file out of search and MCP too, so do the steps now and upload again what is not in the Library.
- **A stop at the moment the server takes in a browser's edit** can still leave a change of the server's own unsent, when it had at least as many unsent changes as the edit brought. The two ends then agree, no line is printed, and the change is never sent. Nothing names it and the steps below do not bring it back; restore a copy, or upload the file again under changed content. The browser's edit is then missing from search and MCP as well; make it again. This is rare.
- **A power cut** may take the last moments from the log and the history together. A confirmed upload can then leave search and MCP too. The gap should be a few milliseconds. Compare the last uploads and changes with the Library, and make the missing ones again; an upload sent again is taken.
- **A copy taken while the app runs** may hold a history older than its log. A server restored from it stops sending to browsers for good. Copy only with `store backup`, which closes the app, or by hand with the app closed. After a bad copy, restore another one.

### Healing an old gap by hand

1. Run `store backup`. Then set `STATE="<state folder>"` and `LABEL="<label>"` as in "Going back to the previous version after a successful update", and close the app with the `bootout` line of that section.
2. In Terminal, list the tables files of all workspaces with the first line below. It names one file or more for each workspace, all called `state…@6.db`. If it names nothing, the folder is wrong. Then delete them with the second line. Delete nothing else: `eventlog@6.db` beside them is the log.

   ```sh
   find "<data folder>" -path '*/lake/*/*/state*@6.db'
   find "<data folder>" -path '*/lake/*/*/state*@6.db' -delete
   ```

   The data folder is the one in use, not a folder above it. It is `data` under `roots` in `<state folder>/generation.json`; after a restore it is `knowledge-os-g<N>`. Without that file it is `DATA_DIR` of the plist.
3. Start the app with **Status**. It takes as long as a rebuild. A watched file that is still in its folder comes back, with search; its note is taken as it is, without a new conversion. **It comes back as a new object:** its old address, its earlier versions and the links made to it are gone. Make those links again. Upload again what is still not in the Library, and repeat any missing change of an agent or a browser. The bytes of a former upload stay in the blob store.

## If a restore keeps failing

After a failed update the app does not start while the web build folder (`apps/web/dist` of the installed copy) is only part restored; "Status" says so and retries the restore each time you run it. Never move or delete files in that folder yourself: the updater keeps a record of the old build and of the step it stopped at, and only its own restore may touch the folder.

1. Free disk space and check that the installed copy's folder is writable by your user, then run "Status" again.
2. If it still fails, double-click **Restore** (`Restore.command` beside "Update" and "Status"). It runs the same restore from whatever step it stopped at, checks the folder against the record of the old build, prints the result and the status, and clears the block only when the folder matches that record.
3. If "Restore" also fails (the status keeps `next_step`; the log says `bound_directory_incomplete` when the old build's files are no longer all there), restore the earlier backup of your data and the earlier copy of the app as described in [deployment.md](deployment.md) (the notes on restoring a copy of `DATA_DIR`), and do not start the app before that.
