# Operating the installed copy

For the person who runs Knowledge OS on a Mac without developer help. Nothing here needs Terminal except where it says so.

## What starts when, and what you see meanwhile

The app, the local model server and Docker Desktop start only after you log in to the Mac. They are a LaunchAgent and an app of your
login, not a service of the machine. So after a restart the app is not there until someone logs in. FileVault prevents automatic login:
with FileVault on (the default and the safe choice) the Mac asks for the password after every restart, and that is when everything
starts. Turning FileVault off to get automatic login lowers the protection of the whole disk; the choice is yours.

While Docker Desktop is not running yet, work that needs it (the description of a file by the Harness) is **held**: the Operations view
shows it as held on the container runtime, it uses no attempt, and it goes on by itself once Docker Desktop is up. Nothing is skipped or failed.
The same holds for speech recognition waiting for its model files.

## The Operations view

The Models page shows, in one place: the release, each service (pipeline, search, graph) and whether one stopped, the queues with
the oldest waiting time, the failure class of each group, when the next retry happens and how many starts of three were used, the
models and their versions, free space, the last verified backup and how old it is, the last cleanup and the last update.

- **Retry now** on a group starts that group again with a fresh count. It acts on that group only.
- **Resume service** appears when a service stopped after repeating failures. It allows one new start.
- **Save diagnostics** downloads one file: the record of each stop and the current status. It holds codes, counts and times; it never
  holds names, paths, contents, keys or addresses. You may send it to whoever helps you.

Failures come in classes. A *reversible* failure (a model that did not answer in time) is retried by itself twice, after 1 and after 5 minutes.
A *dependency* (Docker is not running) is held and continues when it is back. A failure that *needs you* (a spending limit, a setting)
is never retried by itself and the view names the setting. A *permanent* failure (an unsupported file) is not retried by itself; you may press Retry now.
A service that fails five times in a row with the same reason within 30 minutes stops, so that it does not retry forever; the view says so.

## Updating

Double-click **Update** in the update folder you were given. A window shows what changes, the risks, the migrations, the space it needs
and how long the app will be unavailable (including the search rebuild). It asks you to close every browser tab of the app and waits until
they are closed. It takes a backup first and verifies it; with no verified backup nothing changes. If the new version does not
pass its check, the update returns the previous code and the data by itself and the Update window says so. Double-click **Status**
to see the last update, an update that was interrupted, or why the app stopped.

After a rollback the browser offers **Load restored history**; press it once in each browser. After a successful update there is no
automatic return: going back to the previous version uses the documented restore and loses the history after its backup.

  The records are kept per workspace, outside the folders of your data: in a subfolder of the updater's state folder, or, without one, in a folder named `Knowledge OS Diagnostics` beside the app's support folder (one subfolder per data folder). A file holds only its own workspace's records, plus the install's start stops that the launcher recorded.

## If a restore keeps failing

After a failed update the app does not start while the web build folder (`apps/web/dist` of the installed copy) is only part restored; "Status" says so and retries the restore each time you run it. Never move or delete files in that folder yourself: the updater keeps a record of the old build and of the step it stopped at, and only its own restore may touch the folder.

1. Free disk space and check that the installed copy's folder is writable by your user, then run "Status" again.
2. If it still fails, double-click **Restore** (`Restore.command` beside "Update" and "Status"). It runs the same restore from whatever step it stopped at, checks the folder against the record of the old build, prints the result and the status, and clears the block only when the folder matches that record.
3. If "Restore" also fails (the status keeps `next_step`; the log says `bound_directory_incomplete` when the old build's files are no longer all there), restore the earlier backup of your data and the earlier copy of the app as described in [deployment.md](deployment.md) (the notes on restoring a copy of `DATA_DIR`), and do not start the app before that.
