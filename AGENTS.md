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

A release is a version tag on a commit of `main` (e.g. `v0.1.0`) plus a GitHub Release, created only when the human asks: `gh release create v0.1.0 --generate-notes`.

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
`CONNECTIONS_CLOSED`, `SHUTDOWN_FINISHED` and `OPERATIONS_ACTION` (channel, action, confirmation).

The updater (`apps/updater/`) and its launcher write one line per event to `~/Library/Logs/Knowledge OS/updater.log` (the path is set with
`KWIZ_UPDATER_LOG`): `time [IMP:n][function][BLOCK] update=<update ID> key=value`. The update ID is the operation identifier. Events:
`UPDATER_STARTED`, `UPDATER_STOPPED` (6); `UPDATE_STATE_CHANGED` (7); `INSTALL_FINISHED` (8); `PACKAGE_VERIFIED`, `PACKAGE_REFUSED`, `PLAN_READY`,
`UPDATE_CONFIRMED`, `LAUNCH_CONFIG_UPDATED`, `CLIENTS_CLOSED`, `SNAPSHOT_FINISHED`, `UPDATE_RECOVERY_STARTED`, `ROLLBACK_FINISHED`,
`UPDATE_CHECK_FINISHED` on a pass, `PORT_CHOSEN` (`port`, `from` = `plist`, `default` or `setup`: the port a `store` command uses) (9); `WAIT_STARTED` and `WAIT_ENDED` of a `store` command's wait (`what`, `port`, `limit_s`, `waited_s`, `outcome`) (8); `SNAPSHOT_FAILED`, `START_REFUSED`, `ROLLBACK_FAILED`, `UPDATE_CHECK_FINISHED` on a failure, `COPY_FAILED` and `RESTORE_FAILED` (`reason`, `detail`, and `port` for `port_in_use`, `restore_check_failed` and the others that name it) (10).
View it with `tail -f` on that file. The limits of the retries and stops are settings: `KWIZ_RETRY_FIRST_MS`, `KWIZ_RETRY_SECOND_MS`,
`KWIZ_DEPENDENCY_RECHECK_MS`, `KWIZ_PICTURES_WAIT_MS` (how long a description waits for its pictures; a day when left out), `KWIZ_SUPERVISOR_FAILED_STARTS`, `KWIZ_SUPERVISOR_WINDOW_MS`, `KWIZ_GRAPH_FAILURE_BOUND`,
`KWIZ_SHUTDOWN_GRACE_MS`, `KWIZ_DIAGNOSTICS_MAX_RECORDS` and `KWIZ_DIAGNOSTICS_MAX_BYTES`.
