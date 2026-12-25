# Operating the installed copy

For the person who runs Knowledge OS on a Mac without developer help. Nothing here needs Terminal except where it says so.

## What starts when, and what you see meanwhile

The app, the local model server and Docker Desktop start only after you log in to the Mac. They are a LaunchAgent and an app of your
login, not a service of the machine. So after a restart the app is not there until someone logs in. FileVault prevents automatic login:
with FileVault on (the default and the safe choice) the Mac asks for the password after every restart, and that is when everything
starts. Turning FileVault off to get automatic login lowers the protection of the whole disk; the choice is yours.

While Docker Desktop is not running yet, work that needs it (the description of a file by the Harness) is **held**: the Operations view
shows it as held on the container runtime, it uses no attempt, and it goes on by itself once Docker Desktop is up. Nothing is skipped or failed.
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

**The description waits for the pictures**, so that a file is described once and with them. The Operations view shows such files as "describe · held · pages
waiting", and the graph waits too, because it takes only finished files.

- The description goes ahead with what is there when no reading by itself is left, or when the longest wait is over: by default a day after the file was
  converted. If the page model and Docling are both up by then and no reading was tried within that time, one reading goes first.
- `KWIZ_PICTURES_WAIT_MS` in the server's environment sets the longest wait, in milliseconds (`86400000`, a day, when left out); it applies from the next start.
- **Enrich again** is refused while a description waits. To have the description sooner without the pictures, remove the page model from the models file and restart
  the app.
- With a cloud page model nothing is read by itself, because it would spend money, and no description waits.

**A file that is already described is never read again by itself.** It says "Partly read" and is in the group "convert · pages unread", like every file whose pictures
nothing will read by itself, such as those the model refused.

- Press **Retry now** on that group when the page model is up. The files are converted and described anew, and each new description replaces the old one.
- After the update, files an earlier version left unread because the model could not be reached, and that have no description yet, are read by themselves.
  For the described ones, and those it recorded as refused by the model, which cannot be told from real refusals, press **Retry now** once.
- **Files that came in before the page model was set up**, or before a rule let them go to it, are in this group from the next start: they turn from "Ready" to
  "Partly read", and nothing is read until you press. Files whose text the OCR read well are there too, because the count does not tell them apart. If they have
  no description either, press here first: one press reads the pictures and describes the file, so the skipped descriptions need no press of their own.
- With a cloud page model a press costs money for every file in the group, for the pictures and for the description, and no figure is known before. One press
  takes at most 500 files. A file with more than 16 pictures, or with one the model could not read, stays in the group: another press begins with its first picture again
  and is paid again.
- A picture beside a web page, a TIFF or another image of more than 16 frames, a picture whose text was too long to keep and one whose place on the page could not
  be read say "Partly read" too, but another try is not expected to change them: a file with only such a loss is not in the group, and the app has no button that
  converts that one file again.

## The Operations view

The Models page shows, in one place: the release, each service (pipeline, search, graph) and whether one stopped, the queues with
the oldest waiting time, the failure class of each group, when the next retry happens and how many starts of three were used, the
models and their versions, free space, the last verified backup and how old it is, the last cleanup and the last update.

- **Retry now** on a group starts that group again with a fresh count. It acts on that group only. It is offered on failed, exhausted and
  skipped groups of files, and on the search index and the graph. After a description ended `attempts exhausted`, open the Models page, find
  the group "describe · attempts exhausted" and press Retry now; one press retries up to 500 files, and a second press takes the next ones.
  A group that is only *held* has no button, because it continues by itself; the one exception is the search index when its vectors are held: it has a button.
  After an update that recovers units, two presses may still be needed: **Retry now** on the skipped descriptions when the recipient is a cloud model (the update never spends money on its own), and **Retry now** on the conversion of a file whose stored base is missing.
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

## Updating

**Where the files of a new version go.** Put them into the folder `package` inside `<state folder>/commands`, which `setup` made, and double-click
**Update** in `commands`. With nothing in `package`, **Update** says so, opens the folder in Finder and changes nothing. Put the files themselves
there, not the folder they came in, and take the files of an earlier version out first. Files whose version is already installed are refused
(`already_installed`), so leaving them there does no harm. (An install with a protected profile has its own update folder: use the **Update** in it.)

**What an update needs:**

- the disks with the app's data and with the copies, both connected;
- free space for one more copy in the backup folder and for a second store beside the present one; without it nothing changes (`insufficient_space`);
- the network, because the new version is built on this Mac;
- time: the copy, the check and a return of the copy may each take up to 12 hours with a large store. Leave the Mac on and logged in;
- the pipeline and the search running after the start. The graph only has to be as it was: idle, busy, or not available for the reason it gave
  before. A model server or Docker that is down does not fail the update; a graph that was stopped by failures does.

A window shows what changes, the risks, the migrations, the space it needs
and how long the app will be unavailable (including the search rebuild). It asks you to close every browser tab of the app and waits until
they are closed. It takes a backup first and verifies it; with no verified backup nothing changes. If the new version does not
pass its check, the update returns the previous code and the data by itself and the Update window says so. Double-click **Status**
to see the last update, an update that was interrupted, or why the app stopped.

If the new version was started and then failed its check, the data comes back from the copy into **new folders** (`knowledge-os-g<N>` beside the
present ones). The former folders stay as they were left, and **Update** and **Status** name them; delete them by hand when you are sure. If it failed before
its first start, the folders in use stay in use. After data came back from a copy, press **Load restored history** once in each browser.

### Going back to the previous version after a successful update

There is no button for it. It takes the code of the previous version and the copy the update made before it changed anything. **What is lost:**
everything entered, uploaded or changed since that copy is not in the app any more. It stays only in the folders the newer version used, which the last
command names. Files deleted and consents withdrawn since then come back, and files that are in a watched folder now come in again as new ones.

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

- `store backup` closes the app, copies the three folders with every workspace, checks each file and each database, and starts the app again, whatever the result. Exit 0: a whole copy. 3: a copy made, but some originals (a file's bytes that a history or a pipeline item names) are missing or damaged in the store; they are named, and the copy is never called complete. 1: no copy; the app runs again and the reason is printed: `stop_not_proved`, `store_in_use` with the program's name, `port_in_use` with the port, `store_changed`, `copy_mismatch`, `integrity_failed`, `symbolic_link` or `folder_unreadable` with the path, `insufficient_space` when the disk filled up, `io_error`. 2: refused before the app was closed: `busy`, `not_set_up`, `update_incomplete`, `store_missing`, `backup_folder_missing`, `backup_folder_unsuitable` (the folder overlaps one of the store's, the state folder, the clone or a watched folder), `insufficient_space`.
- **The port and the waits.** Each `store` command takes the port from `PORT` in the `EnvironmentVariables` of the plist it was given (8100 when the plist has none; the port `setup` recorded only when the plist cannot be read or `PORT` is not a number from 1 to 65535). `setup.json` and `ops.json` keep their form, so an older updater put back by a rollback still finds them; a protected install keeps `server_url` of its `ops.json`. If `PORT` was changed and the agent was not loaded again, the app still runs on the old port and the tab count cannot be read: the command ends `clients_unknown`, and its sentence names the port; load the agent again ([deployment.md](deployment.md)). An install made by a version before this one whose port was changed after `setup` is updated by its old updater, which still asks the recorded port: once, before that update, set `server_url` in `ops.json` to the new port by hand. While a command works it prints, each line at once: that the copy is being checked, that files are being written, and for each wait what it waits for (the app says how many tabs are open, up to 2 minutes; the app closes, 1 minute; the app answers after the start, 10 minutes), the port when it asks one, the time it began and the longest wait, and again every 30 seconds. A line does not say how much is left. Refusals: `store_in_use` with the program's name when a program holds a file, with "the app itself" while its agent is loaded; `port_in_use` (exit 1) when the agent is unloaded, no file is held and another program still answers on the port: quit it, or give the app another port in the LaunchAgent and load it again; after a start, `restore_check_failed` with the detail `server_not_answering` (nothing answered within 10 minutes, or the app itself answered with an error), `port_in_use` (something answers that does not hold the store's history open) or `app_on_another_store`. In each case the former data is in use again. The updater's log has `PORT_CHOSEN` (`port`, `from` = `plist`, `default` or `setup`), `WAIT_STARTED` and `WAIT_ENDED` (`what`, `port`, `limit_s`, `waited_s`, `outcome`), and `COPY_FAILED` and `RESTORE_FAILED` carry `port`.
- Room: the store's size plus 5 % must be free in the backup folder. A copy that was cut leaves `<ID>.partial`, which is never listed or used; the next backup removes it and nothing else.
- A copy is not encrypted. Anyone who can read the backup folder can read the data; keep it on a disk only you can open. Keys, the Keychain, the LaunchAgent, model weights, the Docling runtime and the container image are not in a copy; `copy.json` names each by path or name, never by value.
- Schedule: a LaunchAgent of your own runs `store backup`. Save the file below as `~/Library/LaunchAgents/<your label>.backup.plist`, put your own values in place of `YOUR.LABEL`, `STATE_FOLDER` and `USER` (whole paths: `~` does not work here), check it with `plutil -lint <that file>`, and load it with `launchctl bootstrap gui/$(id -u) <that file>`. It runs daily at 03:30; add a `Weekday` (0 is Sunday) beside `Hour` for one day a week. If the Mac sleeps then, the copy is made when it wakes. The app is closed while the copy is made. The result is the last lines of the log file.

  ```xml
  <?xml version="1.0" encoding="UTF-8"?>
  <!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
  <plist version="1.0">
  <dict>
    <key>Label</key>
    <string>YOUR.LABEL.backup</string>
    <key>ProgramArguments</key>
    <array>
      <string>STATE_FOLDER/commands/store</string>
      <string>backup</string>
    </array>
    <key>StartCalendarInterval</key>
    <dict>
      <key>Hour</key>
      <integer>3</integer>
      <key>Minute</key>
      <integer>30</integer>
    </dict>
    <key>StandardOutPath</key>
    <string>/Users/USER/Library/Logs/knowledge-os-backup.log</string>
    <key>StandardErrorPath</key>
    <string>/Users/USER/Library/Logs/knowledge-os-backup.log</string>
  </dict>
  </plist>
  ```

  The page counts a copy older than 7 days as old; `notice_after_days` in `ops.json` changes that. The page's backup line reads `last-copy.json` and does not hash the copy.
- `store restore` lists the copies. `store restore <ID>` first prints the copy's date, release and missing originals, and **what comes back**: files deleted and consents withdrawn since the copy are there again (withdraw them again), later changes and uploads are not (they stay in the former folders), changes another device has not sent yet may be lost, and files of watched folders that changed since come in again. Then it waits for every browser tab to close, closes the app, writes new folders `knowledge-os-g<N>` beside the present ones (hashed again after writing), rewrites the stored paths of the pipeline's items and the workspaces' settings, switches to them and starts the app. It checks that every workspace answers from these folders, that every database has this release's shape and that each history is at least the copy's. If the check fails (`restore_check_failed`) the former store is put back and the app starts on it. The command can be run again; it takes the next number.
- `store restore --from <copy folder>` restores a copy by its path, also one made by another install; it only reads that folder. `--to <folder>` names another place, and is needed when a disk of the present folders is gone (`place_missing`). A copy of a newer release than the installed code is refused (`copy_newer_than_app`), and a damaged one with its first path (`copy_damaged`).
- Nothing deletes the old folders; the command names them. After a restore press **Load restored history** once in each browser.
- `store back` switches to the store used before; run it again to return. `store new-store` starts an empty store beside the present one (only `models.toml` is carried) and deletes nothing; it prints every folder of earlier stores you can delete by hand.

**A command that was cut.** Closing the Terminal window does not cut `store` or **Update** on an install that was set up: they go on to their end. Ctrl-C, a failed check and a full disk put the former store back at once. If the Mac lost power, or the program was killed, the app does it by itself within seconds or at the next start, and starts on the former store. If something was entered in the new store before that, it is not lost: a notice appears, **Status** names the folders, and `store back` opens that store. **Status** also starts an app that a killed command left closed.

**A disk that is away.** With one of the three folders missing the launcher starts no server and creates nothing; it looks every 10 seconds, shows one notice, starts the app when the disk is back, and **Status** names the missing path. A failed update waits the same way, for the store's disk and the copy's, and changes nothing until both are there. If the store's disk is gone for good, `store restore <ID> --to <folder>` ends the update: it puts the earlier code back and then the copy. The same command with the ID of another copy ends an update whose own copy cannot be returned (`restore_failed`).

**The record of the folders in use cannot be read** (`pointer_unreadable`): the app does not start, because it cannot know which store is the last one. `store restore <ID>` writes a new record; `store back` then returns to the store used last.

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
