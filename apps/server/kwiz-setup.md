# One private workspace for original files

Use a trusted local account, exclusive launch and stable paths. Prepare the
normal server dependencies, the pipeline's locked Python 3.14 environment
and the graph sources. No provider configuration is needed. Use a new
loopback port and a fresh browser profile because browser storage survives
a server change at the same origin. The initial launch leaves processing
and search disabled. Local clients are trusted without authentication.
See the stopped backup procedure below for recovery.

Allocate every directory first. Keep the three new working directories
empty. The sole optional initial file is `models.toml` in data containing
exactly these lines.

```toml
version = 1
[instance]
layer = "synthetic"
```

Replace the sample locations and invented forms below in a private UTF-8
JSON file outside the inventory. Use mode 0600. List every protected
location and each exact folder offered for watching. Use absolute paths
in their original spelling, with no links, parent steps or trailing slash.
Use a graph path without SQLite URI delimiters (`?`, `#`, `%`). Keep
working stores, inputs and any static Web build separate from each other,
the profile and all protected directories. Only pilot, backup and output
locations may overlap one another. Keep the static build trusted. The
operator is responsible for completeness and for excluding hard links
and mount changes.

```json
{
  "version": 1,
  "owner": {"name": "Example Person", "aliases": ["E. Person"]},
  "data": "/srv/new/data", "blob": "/srv/new/blobs", "graph": "/srv/new/graph",
  "pilot": {"data": "/srv/pilot/data", "blob": "/srv/pilot/blobs", "graph": "/srv/pilot/graph"},
  "backups": ["/srv/copies"], "outputs": ["/srv/output"], "inputs": ["/srv/input"]
}
```

Run the standard entry point from the application root in a clean environment.
Leave `ALLOWED_HOST` and `MEMORY_OS_DSH_OWNER_DIAGNOSTICS_DAYS` unset.
If set, `MEMORY_OS_MENTION_TYPES_FILE` must name `mention-types.json`
in the working graph. Optionally supply `WEB_DIR` for the static build.

```sh
KWIZ_PROFILE=/srv/private/profile.json DATA_DIR=/srv/new/data \
BLOB_DIR=/srv/new/blobs GRAPH_DATA_DIR=/srv/new/graph \
PIPELINE_DISABLED=true SEARCH_DISABLED=true PORT=8100 node apps/server/src/main.ts
```

## What happens before the listener

`main.ts` runs `KwizSetup.ts` before building workspaces. `KwizProfile.ts`
validates the inventory and supplies the admission and automatic watch
checks. `KwizGraph.py` reads private instructions on stdin and uses the
graph package for the owner, the atomic metadata pair and the registry.
A private server Lake client uses normal type and object creation. It
verifies live state and the tagged durable events against the recorded
backend before binding. The default workspace alone opens after export
verification. Use Add folder for an exact input or upload a file directly.

Follow `KWIZ_SETUP_STEP` by `operation_id` for one launch and `setup_id`
across attempts. `KWIZ_SETUP` is terminal for provisioning. Confirm a
separate listener line. Folder logs use `FOLDER_ADMISSION` with the response
operation ID and `WATCH_STORAGE_CHECK` with folder ID and pass. A blocked
running watch checks again on later passes.

## Interrupted or refused start

Keep the private profile, all three `.kwiz-stamp` files and the data
directory's `.kwiz-setup.json` with their original stores. Restore the
original locations, identities, permissions and unchanged profile, then
start identically. A proven owner, marker or export is verified and skipped.
A missing derived registry can be published again after checking the pair.
A failed startup inventory check needs a corrected restart.

If identities, the recorded intent, owner forms, history, marker time or
export disagree, retain the closed stores including side files and the
logs for reconciliation. Do not reset, copy in another history, add aliases,
manually mark the Lake or edit the record to bypass refusal. A crash before
the first durable store identity or between stamps can require reconciliation.
Use independent fresh roots for a new disposable rehearsal.

## Optional local text conversion

Complete setup with both workers disabled and stop the server. Keep the
profile, paths and setup files unchanged. Restart the same entry point
with `KWIZ_CONVERSION=text`, `PIPELINE_DISABLED=false` and
`SEARCH_DISABLED=true`. Omit model, runtime and diagnostic overrides.
Use the installed pipeline environment. No package or model is installed.
The local app still trusts local clients.

The app records ownership in `.kwiz-conversion.json` under the data root
before creating its private `mdfy-pipeline` directory. Leave both absent
at first activation. Keep the generated policy, database and side files
together in place thereafter. Text gets a base note without enrichment.
Recordings stay queued even if a file appears at the reserved weights
location. Other identified formats are unsupported. To pause, stop the
app, unset `KWIZ_CONVERSION` and set both disable switches to `true`.
The next activation reconciles current versions.

Check `KWIZ_CONVERSION` together with `KWIZ_SETUP`, then `WORKER_STATUS`
for actual readiness. A storage or policy refusal ends automatic starts,
as do five failed starts with one reason within 30 minutes: the service
is then `stopped` with `repeating_failure`, as on any install, and
"Resume service" makes one new start. A refusal of the binding or policy
stops at once and is shown as stopped with its code; "Resume service"
verifies again and allows one start. An unavailable child
leaves the running host able to store and read originals. Restore the
installed dependency or the original intact binding and worker store, then
resume. A policy file or store put back as a new file fails its identity
check: use the restore below. Keep uncertain stores closed for
reconciliation. Never adopt a replacement database, delete binding records
or edit the generated policy.

## Stopped backup and recovery

Use this procedure on the same machine with the same application build,
local account and working clock. Keep paths stable, no other users,
processes, links or changing mounts. The filesystem must support directory
locks, SQLite byte locks, durable file and directory flushes and atomic
rename. The protected server and CLI lock the three working directories.
Other programs may ignore advisory locks. Keep a separate private
temporary directory outside all listed locations, with free space for
disposable database images and a full replay. Set `TMPDIR` to it.
Allow additional space for every retained backup and recovery attempt.

Keep a separate copy of the private profile and the installed build
including Node, its packages, the locked pipeline Python environment
and the graph sources. Keep inputs, pilot, outputs, backup locations
and optional static build at their original paths and identities.
Provision secrets, if needed for other modes, separately. This procedure
requires none. Neither the backup nor its receipt is encrypted. Use
private storage. The digest protects against mistakes and corruption
only while the receipt remains trusted independently of the copy.

### Capture

1. Finish uploads and wait for sync on every client. Close the tabs.
   Stop the server gracefully and wait for the worker to exit. Stop
   other writers. Keep database side files in place. Do not start
   another process on these roots during the operation.
2. From the application root, export the protected environment shown
   above for the source profile. Keep both disable settings at `true`
   and unset `KWIZ_CONVERSION` and `KWIZ_READBACK`. Include the same
   `WEB_DIR` if previously used. Choose the zero-based index of an existing
   dedicated private directory in `backups`. It must be separate from every
   other entry, including pilot, outputs and other backup locations.
3. Run the following command for the first directory.

```sh
apps/mdfy-pipeline/.venv/bin/python -IB apps/server/src/KwizBackup.py snapshot 0
```

Require exit zero and a terminal `KWIZ_SNAPSHOT` JSON record on stdout
with `outcome` equal to `complete`. Save it privately outside the backup.
It contains the generated `snapshot_id`, UTC `captured` time, counts and
`manifest_sha256`. Each copy is in its own new directory named by ID.
Keep that directory intact and unmodified. No automatic pruning occurs.

The CLI checks the ready binding, compares local and synced events,
verifies originals against historical versions, checks worker paths
and replays the history and graph binding in scratch space. Format 1
includes every digest blob, full sync and graph databases, registry,
optional watched folder and file records, upload names, permitted
inert config and optional worker database. SQLite images include
committed WAL data. The last file published is `manifest.json`, with
source bindings, identifiers, inventory, file roles, sizes and hashes.
Staging files, logs, locks, weights, arbitrary configuration, client
state, the server Lake cache and search indexes are excluded.

### Recover into new empty stores

Leave the old instance stopped. The old profile file and three working
directories need no longer be available. Create a new private profile
file and three new, empty, operator-owned mode 0700 directories. Change
only the three working locations in the profile. Never reuse former
paths, including renamed stores or descendants. Export the maintenance
environment again with the **destination** profile and its three paths.
Omit conversion and readback. Do not launch the server yet.

Supply the same backup index, saved ID, saved digest and your positive
whole-second maximum age in order. This example uses one day.

```sh
apps/mdfy-pipeline/.venv/bin/python -IB apps/server/src/KwizBackup.py \
  restore 0 "$SNAPSHOT_ID" "$MANIFEST_SHA256" 86400
```

Review `age_seconds` and `stale`. Only if the copy is too old, prefer
a newer receipt or explicitly accept losing any subsequent changes
by repeating with `--allow-stale` at the end. Future timestamps and
other failures cannot be overridden. Check for exit zero and
`KWIZ_RESTORE` with `outcome` equal to `complete`, matching ID and
counts. No listener starts. Follow the `_STEP` events on stderr by
`operation_id` to distinguish validation, copying and publication.

Recovery validates the copy before writing to any target. It preserves
the setup, graph and workspace identities and every history event.
It allocates a fresh sync backend, binds the restored files to the new
profile and rewrites worker source references by their own digests.
It regenerates only the established offline worker policy. Start the
normal entry point with the destination settings at a new loopback
origin and use a fresh browser profile. Old sync cursors are invalid.
The server rebuilds its Lake from history. Verify setup, Library, Graph,
original downloads and saved versions. Use the text launch above to
resume work, check existing notes and queued recordings, and rebuild
optional in-memory word search on a build supporting it. Keep one
writer for the inputs.

### Failure or interruption

On a nonzero exit, missing completion record or uncertain storage,
keep all stores closed. Preserve the source, copies and partial targets,
including any `.kwiz-restoring` guard. Never remove a guard, splice
database files, rerun provisioning or merge into a partial copy.
Resolve the reported step, check the clock, receipt, free space,
permissions, mounts, installed build and writer shutdown. Retry capture
into a new generated child or recovery into fresh empty directories.
An abrupt kill may leave no terminal event. Reconcile uncertain
history or missing originals before capture. An older backup cannot
recover events newer than its own head or unsent browser edits.
