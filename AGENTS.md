Hello agent,

you take part in the development of an innovative PKM tool. I want you to proactively care about the product and propose ideas on how to improve it. I'd like you to care about the long-term maintainability of the project.

Every time you make a decision, reflect on what the decision contributes to the product's long-term maintainability.

# Writing to people

Docs are for precision; messages are for the person reading them now. Keep sources, caveats and completeness in the docs, and put in a message only what the person needs to think or decide.

- Answer the question that was asked. Anything else goes into a doc or an issue and gets one line in the message.
- Give the example first and the term second. Use the words of `docs/model.md` and `docs/ontology.md`, or the person's own words. A new word needs one plain sentence that explains it.
- Ask for one decision at a time: your recommendation, and what changes either way.
- Don't refer to decision numbers, issue keys or section numbers without saying what they are.
- Sources go at the end, in one line, and only when they matter.
- Before sending, re-read the message and ask: could the person read it aloud to a friend and be followed?
- Don't promise to behave differently later. Write the rule into an instruction file such as this one, or don't make the promise.

# Version control

Our approach to VCS is trunk-based. All work goes to `main`. When the human approves a finished task, commit on `main` with a clear message and push `main` to `local` and `origin`.

A release is a version tag on a commit of `main` (e.g. `v0.1.0`) plus a GitHub Release, created only when the human asks: `gh release create v0.1.0 --generate-notes`. Installed copies find it within a day and offer it on their page ([deployment.md](docs/deployment.md#a-release-that-the-page-installs)).

# Before a commit

No change is committed without a review and a check, each done by a separate agent that didn't write the change:

- The **review** reads the whole change against what it is for and the rules of this repository, and finds what is wrong in the code. It is done by two reviewers on different models where two can run, since one model's blind spots are not another's.
- The **check** runs the app as the person will use it, on a copy of their kind of data at their size, and confirms in a real browser that it does what they asked. How to start a copy of the app for it is in `docs/development.md`, "Checking a change in the running app".

Each gets the request in the person's own words, not the opinion of the agent that wrote the change. An agent with skills named `review` and `check` uses them for this.

Passing `pnpm check` and `pnpm test` is part of the review, not a check: the tests run on the built app with small made-up data, and a change can pass them and still fail in the app people run.

Any change made after the review or the check, a fix included, goes through both again. Ask the human to approve a commit only once both pass, and tell them what each found. A change that alters nothing that runs, such as docs or instruction files, needs the review alone.

# What the repository holds

The repository describes Knowledge OS and how anyone can develop, run and install it, never one particular machine, whether that machine runs the app or is someone's development machine. So docs, code comments, tests and commit messages contain no machine names or addresses, user names, paths that exist only on that machine, other services on it, how it is secured, or anyone's decisions about their own setup. Use placeholders such as `knowledge.example.com`, keep those facts on the machine itself, and if a request asks for them in the repository, write the general version and say what you left out.

# Ontology

Before modelling anything, or discussing what kind of thing something is, read `docs/ontology.md` and use the words its "Terms" section sets.

# Issues

Issues and milestones live in Linear, workspace `marguland`, team Marguland (issue key `MAR`), project KnowledgeOS. Read and update them through the Linear MCP server registered in `.mcp.json`. Don't use the `linear` CLI.

# Learning more about Effect

This repository uses the Effect TypeScript library.

Before writing any Effect code, first read `node_modules/effect/AGENTS.md` **completely**, and follow the links in the file when required.

If you need to learn more about particular Effect APIs and concepts that the guide doesn't cover, search through the source code in `node_modules/effect/src`.

# Checking your work

After changing TypeScript code, run `pnpm check` and `pnpm test` from the root. `pnpm check` also runs the Effect language service: its errors and warnings fail the check, and its suggestions are printed for you to consider.


# Logs

The server and its children write one JSON object per line to stderr (`timestamp`, `importance` 1 to 10, `function`, `block`, the
operation identifier as `operation_id`, and safe facts). The Python modules write `[IMP:n][function][BLOCK] key=value` lines; the host relays
the ones it knows. View them with `launchctl`'s log file for the installed agent, or in the terminal that started the server.
Operations (SPEC-324) adds these blocks: `RETRY_SCHEDULED`, `RETRY_STARTED`, `DEPENDENCY_CHECKED` (cause `start`, `failure` or `recheck`), `UNITS_HELD` (once per unit and outage, `counted` says whether the start used an attempt), `UNITS_RELEASED`, `MODEL_ENDPOINT_CHECKED` (the graph module's own check that the extraction model's endpoint answers: job, cause `start` or `failure`, outcome `up` or `down`, reason), `HOLD_RESTORED` (a start of the service holds again a unit that was held on Docling, before any start), `UNIT_RECOVERED` (a description that an earlier release ended `image_missing` while Docker was down, opened again),
`PAGES_READING_STARTED`, `PAGES_READ` and `PAGES_READING_ENDED` (SPEC-327: a later reading of pictures an outage left unread; `reading` is its number and the epoch it writes under, `unread_before` and `unread` count the pictures, `gained` and `lost` count the pictures won and lost against the stored note, `outcome` says why it was not published: `no_gain`, `loss`, `not_comparable`, `failed`, `other_reader`, `superseded` or `lost`, a reading that a crash ended), `PAGES_RECEIPT_READ` (what the stored receipt says of a candidate: `judged` or `not_comparable`); a description that waits for its pictures is `UNITS_HELD reason=pages_waiting`, once per file, and `UNITS_RELEASED` with the cause `read`, `no_reading_left` or `time`; a file the server lets go of while its description has not begun is `OBSERVATION_HELD reason=description_waiting`,
`SERVICE_STOPPED_REPEATING`, `SERVICE_RESUMED`, `DIAGNOSTIC_RECORDED`, `DIAGNOSTICS_EXPORTED`, `CLEANUP_FINISHED`, `SHUTDOWN_STARTED`,
`CONNECTIONS_CLOSED`, `SHUTDOWN_FINISHED`, `EXIT_CUT` (a file call did not come back, so the exit was ended from outside; `exit_code` is the code it was to end with) and `OPERATIONS_ACTION` (channel, action, confirmation).
A disk that leaves while the server runs: `STORAGE_TROUBLE` (`role`, `reason`, `free_bytes`), `STORAGE_RETURNED` (`role`, `reason`, `after_s`), `WORK_RESUMED` (`units`, `refused`), `SERVICE_RESUMED reason=storage_returned` and `RESTART_ASKED` (`reason` `lake_stopped` or `disk_came_back`). A key: `MODEL_KEY_WAITING` (`reason`, `provider`, `key_source`, `jobs`) and `MODEL_KEY_CHECKED` (`provider`, `key_source`, `outcome`, `reason`). An earlier note: `NOTE_GIVEN_BACK` (`reason`, `note_sha256`, `event`), `STORED_TEXTS_NOT_COUNTED` (`reason`). A store not brought to the new form: `MIGRATE_EXIT` (`exit_code`, `signal`, `reason`; with the pipeline on, `STARTUP_FAILED` follows). A page from before a restore or an upgrade: `BROWSER_WRITE_REFUSED reason=installation_changed`. What each asks of a person is in [operations.md](docs/operations.md#the-log).

Folders: `FOLDER_REBOUND` (`folder_id`, `known`, `found`: a person said that a folder at a new place is the same one) and `FIRST_FOLDER_SETUP_UNKNOWN` (`reason`: the first folder was taken in though the graph's store couldn't be read). Lines of a folder's watch carry `folder_id`, a reason and a count, never a name. The request log has the method, the address with every word that isn't one of the server's routes written as `*`, and the status.

Access keys: `ACCESS_CHANGED` (`state` `off`, `on` or `unreadable`, `keys`: how many agents have one), each time the server finds the keys' file other than it was, by whatever hand (9). A refusal is in the request log, with its 401 or 403.

The page model's spending (pipeline): `SPENDING_COUNT_STARTED` (once per UTC day and process under `owner`, at the first use of the limit; `outcome` `kept`, `new_day`, `missing` or `damaged`, `cost_usd`) and `SPENDING_COUNT_NOT_WRITTEN` (the count could not be written down, so a request that was to be booked was not sent; `error_class`). `PICTURE_CALLS_COUNTED`: once per converted file that called the page model; `count`, `cost_usd`, `uncertain`.

Files of an older method: `OLDER_LISTED` (`count`, `missing`: originals that cannot be read), `RENEWAL_STARTED` (`units`, `head`, `kept`), `RENEWAL_RESUMED` (`head`), `RENEWAL_STOP_ASKED`, `RENEWAL_ENDED` (`cause` `finished`, `failures` or `stopped`; `reason`, `not_renewed`); `again` `REFUSED` and `DROPPED` (`reason`) for a file that was not started, in a renewal too.

The updater (`apps/updater/`) and its launcher write one line per event to `~/Library/Logs/Knowledge OS/updater.log` (the path is set with
`KWIZ_UPDATER_LOG`): `time [IMP:n][function][BLOCK] update=<update ID> key=value`. The update ID is the operation identifier. Events:
`UPDATER_STARTED`, `UPDATER_STOPPED` (6); `UPDATE_STATE_CHANGED` (7); `INSTALL_FINISHED` (8); `PACKAGE_VERIFIED`, `PACKAGE_REFUSED`, `PLAN_READY`,
`UPDATE_CONFIRMED`, `LAUNCH_CONFIG_UPDATED`, `CLIENTS_CLOSED`, `SNAPSHOT_FINISHED`, `UPDATE_RECOVERY_STARTED`, `ROLLBACK_FINISHED`,
`UPDATE_CHECK_FINISHED` on a pass, `PORT_CHOSEN` (`port`, `from` = `plist`, `default` or `setup`: the port a `store` command uses) (9); `WAIT_STARTED` and `WAIT_ENDED` of a `store` command's wait (`what`, `port`, `limit_s`, `waited_s`, `outcome`) (8); `SNAPSHOT_FAILED`, `START_REFUSED`, `ROLLBACK_FAILED`, `UPDATE_CHECK_FINISHED` on a failure, `COPY_FAILED` and `RESTORE_FAILED` (`reason`, `detail`, and `port` for `port_in_use`, `restore_check_failed` and the others that name it) (10).
An update that asks about lost originals and looks at its tools: `ORIGINALS_LOST` (`new`, `accepted`), `LOST_LIST_KEPT` (`reason`), `TOOLS_READY` (`modules`) (9); `TOOL_REFUSED` (`reason`, `tool`) (10).
The launcher and the folders of the library: `STORE_RETURNED`, `START_ASKED` (`times`) (9); an update that was cut and waits for its copy: `SCHEDULE_ASKED` (`loaded`: whether the agent of the daily copies took the request), `RECOVERY_SETTLED` (somebody else has ended it) (9); `STORE_LOST`, `SERVER_FAILED_ON_STORE`, `RECOVERY_WAITING` and `START_REFUSED` (`reason` `store_missing`, `store_closed`, `store_older` or `store_full`, `path`) (10).
The daily copy (`care.py`) writes to the same file: `CARE_LOOKED` (`cause`, `due`, `asked`, `reason`; 8, and 10 when a copy failed), `VISIBLE_FILE_WRITTEN` (8); `DISK_CHOSEN` (`format`, `encrypted`, `free`, `folder`), `APP_MADE`, `AGENT_LOADED`, `AGENT_KEPT_AS_FORMER`, `APP_STARTED_AGAIN` (`loaded`), `VISIBLE_FOLDER_TAKEN`, `VISIBLE_FAILED` (`reason`), `RECOVERY_MADE` (`settled`: an update that was cut was taken back here, or not; 10 when not) (9); `RECOVERY_LEFT` (`cause`: why the disk of the copies could not be reached for that), `APP_FAILED`, `AGENT_NOT_LOADED` (`code`), `CARE_FAILED` (`reason`), and `LOOK_NOT_STARTED` and `LOOK_FAILED` of the app that starts it (10). The updates of the page: `RELEASE_LOOKED` (`release.py`; `outcome` `ready`, `none`, `refused` or `failed`, `latest`, `built`, `reason`, `why`; 9, and 10 when it failed), `UPDATE_ASKED` (`outcome`, `commit`, `reason`) (9); of `care.py`, which runs them, `UPDATE_TAKEN`, and `UPDATE_REFUSED` (`reason`) when the update has no journal (9). `updater.py`, `store_copy.py` and `care.py` write `(the copies)` in place of the path of the copies. The launcher does not: its `RECOVERY_WAITING path=` names that disk when it is the one that is away.
A restore from the page: `RESTORE_ASKED` of the server, in its own log (`action` `look`, `start` or `back`, `outcome` `asked`, `refused` or `unavailable`, `reason`) (9); of `care.py`, with the ID of the request as `update=`, `RESTORE_TAKEN` (`kind` `list`, `restore` or `back`) (9) and `RESTORE_ANSWERED` (`kind`, `outcome` `done`, `refused`, `returned` or `stuck`, `reason`; 9, and 10 for `returned` and `stuck`); `RECOVERY_NOT_SETTLED` (`reason`: the kind of the error) when Status could not bring an open update or restore to its end (10).
View it with `tail -f` on that file. The limits of the retries and stops are settings: `KWIZ_RETRY_FIRST_MS`, `KWIZ_RETRY_SECOND_MS`,
`KWIZ_DEPENDENCY_RECHECK_MS`, `KWIZ_PICTURES_WAIT_MS` (how long a description waits for its pictures; a day when left out), `KWIZ_SUPERVISOR_FAILED_STARTS`, `KWIZ_SUPERVISOR_WINDOW_MS`, `KWIZ_GRAPH_FAILURE_BOUND`,
`KWIZ_SHUTDOWN_GRACE_MS`, `KWIZ_DIAGNOSTICS_MAX_RECORDS` and `KWIZ_DIAGNOSTICS_MAX_BYTES`. The launcher's look at the folders has `KWIZ_STORE_LOOK_S` (10), `KWIZ_STORE_RESERVE_BYTES` (64 MiB: less free room counts as full) and `KWIZ_BEGIN_AGAIN_S` (10: a server that asks for a new one is started at once, then after this many seconds, doubled up to 300).

Read-only discovery (`Upgrade.command --list` or `--mcp`) writes UTF-8 event lines to stderr and leaves `updater.log` untouched.
Capture them with `./apps/updater/Upgrade.command --list 2>discovery.log` and view them with `less discovery.log`. For MCP, inspect
the client's captured stderr. Match the inventory's `operationId` to `operation_id` in the log. `MCP_RESPONSE` and `MCP_REFUSED`
also carry `request_id`. Numeric IDs pass through. String IDs use the first 16 hex digits of SHA-256 over Python's `json.dumps(id)`.

For a first upgrade, [open KWIZ.command on its own](docs/install.md#first-upgrade-with-one-file) or
[open Upgrade.command in a prepared checkout](docs/install.md#upgrade-in-finder) and follow Terminal. Only the
checkout's command takes explicit arguments. Keep the standalone file self-contained and executable. Its tests
use disposable homes, a local Git repository and scripted dialogs. Run `python3 -B -m unittest test_one_file`
in `apps/updater`.

For the standalone file, match `operation_id` on stderr across the download, build and picker. Check
`RELEASE_LOOKUP` and `RELEASE_PINNED` for the GitHub release and full commit, `TOOL_VERIFIED`, `TOOL_READY`
and `PYTHON_READY` for the build tools and the two environments. `COMMAND_EXIT` reports the status for each
stage. `COMMAND_FAILED` reports a launch error or timeout. On refusal, check `BOOTSTRAP_FAILED` and its
`reason`. Follow `build` from `PICKER_HANDOFF` to `RECOVERY_SAVED`, then to `RELEASE_ACTIVE` or a later
invocation's `RECOVERY_FOUND`. Match `attempt` there to the upgrade's `id` below. `SAVED_ATTEMPT` gives the
saved ticket's `state`: `bound`, `unstarted`, `returned`, `replaced` or `finished`. `RELEASE_OFFERED` and
`RELEASE_CHOSEN` record the choice of release, `RELEASE_UNAVAILABLE` why the saved build was used,
`SAVED_BUILD_REFUSED` which check it failed, `BUILD_KEPT` a refusal before any change, and
`RESULT_UNCONFIRMED` why a finished upgrade could not be confirmed.

For either entry point, `PICKER_INVENTORY` links the invocation's `operation_id` to each discovery run through
`discovery`. Look for `PICKER_OFFERED`, `PICKER_SELECTED` and `PICKER_CONFIRMED`, or `PICKER_CANCELLED` and its `stage`. `PICKER_FAILED`
records the reason. A failure at `stage=result` concerns the dialog, so check the outcome in Terminal.

Both Finder and the explicit `--plist` mode report admission (`UPGRADE_ADMITTED`) or refusal (`UPGRADE_REFUSED`) on
stderr. Match `operation_id` with the upgrade's JSON events on stdout. Follow `id` from `UPGRADE_PLANNED` through
`ACTIVATION_COMMITTED` to `UPGRADE_COMPLETED`. On `UPGRADE_FAILED`, check `phase` and `reason`. For recovery, match
the selected `attempt` to the previous `id`. Preparing a fresh copy after returning to the old service starts a new attempt.
