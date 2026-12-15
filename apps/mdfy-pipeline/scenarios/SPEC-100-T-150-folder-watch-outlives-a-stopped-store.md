# SPEC-100 amendment of 2026-12-15, criterion 2: a folder watch outlives a stopped store, live

Recorded scenario of the independent live check of criterion 2 of the amendment in
[SPEC-100](../docs/specs/SPEC-100-the-lake-keeps-its-memory-flat-as-one-object-gathers-links.md). Invented data only (the
persona Dauren Alzhanov). No models file, no model key, no Harness profile, search off, graph off: no model call is
possible. Run on 2026-12-15 by an agent that did not write the change.

## Stand

- `$STAND`: a new, empty data directory (`$STAND/root` is `DATA_DIR`); the server started from the working copy of the
  change with the preview tool, stderr teed to `$STAND/logs/server.log`; stdout is the tool's own log.
- Start log shows `MODEL_JOB_NOT_CONFIGURED` for each job and `jobs":0,"cloud_jobs":0`.
- Workspaces: the default one (the control) and `<b>` (`POST /workspaces`, `id` `<b>`).
- `$STAND/watch-default` and `$STAND/watch-b`, each with 3 short invented `.md` files, added with `POST /folders` and
  `POST /w/<b>/folders`. All 6 end `ready_base`.
- `$LAKE_B` is workspace b's store folder: `$STAND/root/workspaces/<b>/lake/<backend>/workspace-<b>`.

## Steps and expected result

1. `chmod a-w "$LAKE_B"`. Drop `stop-1.md` into `watch-b` (and one file into `watch-default`).
   - stderr: one `LAKE_STORE_ERROR` (`via` `watch`, `tool` `folder_watch`, `sqlite_code` `14`, `workspace` `<b>`).
   - stdout: "Folder watch made no pass over the watched folder `$STAND/watch-b`: The Lake store of this workspace has
     stopped; the server must be restarted. It changed nothing, and tries again in a minute." (the first may name
     `CommitNotApplied` when the stop is not yet seen).
2. About 70 s and 135 s later drop `stop-2.md` and `stop-3.md`. Each minute brings one more sentence for `watch-b` (gaps of
   62 to 69 s observed); a new file may bring one more `LAKE_STORE_ERROR`.
3. No `FOLDER_WATCH_ENDED` in either stream. The default workspace records its new files, `POST /processing` answers 200
   with `ready_base`, an upload to it answers 200.
4. `chmod u+w "$LAKE_B"`, stop and start the server with the preview tools.
   - `START_BEGUN`, `READY_VALIDATED` and one `RECONCILED` per workspace (`lookup_failed` 0, `aborted` false); no
     `STARTUP_FAILED`, no `LAKE_STORE_ERROR`.
   - `HANDOFF_ENQUEUED` with `mode` `watch` three times for `<b>` (the files dropped during the stop).
   - Counts: workspace b holds 6 files and its folder, all 6 `ready_base`; the default holds 5 files and its folder.
5. No `PROVIDER_CALL` in the log.

## Result of the run

All five steps held. Observed sentences at `T+0`, `T+69 s`, `T+131 s`, `T+193 s` from the first drop; two
`LAKE_STORE_ERROR` lines (the second for the file dropped at about `T+70 s`).

## Notes

- The watch's sentences are written by the Effect logger to stdout, not to the stderr trace file: a check that reads only
  the stand's `server.log` finds the `LAKE_STORE_ERROR` lines and not the sentences. Read the tool's log for them.
- A stopped store is not reopened by `chmod u+w`; only the restart recovers it.

## Recheck

Run on 2026-12-15 after the watch's tests, the reason classes, the partial reconciliation after a failed pass (point 4)
and the `FOLDER_REOFFER_FAILED` trace changed. A new empty `$STAND`, the same steps 1 to 4 and the same expectations.

- Steps 1 to 4 held again. First `LAKE_STORE_ERROR` (`via` `watch`) and the first sentence, with the stopped-store reason,
  at `T+6 s` from the chmod and the first drop. Sentences then came at `T+70 s`, `T+132 s`, `T+194 s`, `T+256 s` and
  `T+318 s` (gaps of 62 to 69 s); a second `LAKE_STORE_ERROR` came with the file dropped at `T+70 s`.
- After `chmod u+w`, with no restart, passes kept failing with the same sentence for another two minutes: a stopped
  store is not reopened, so no pass succeeded and the reoffer of point 4 was not asked.
- Neither `FOLDER_WATCH_ENDED` nor `FOLDER_REOFFER_FAILED` appeared in a normal run (0 lines), and no line mentioning a
  reoffer stood beside `RECONCILED` after the restart (the reoffer writes a trace only when it fails).
- After the restart every file dropped during the stop (4, the one dropped after the restore included) was handed over
  (`HANDOFF_ENQUEUED`, `mode` `watch`), and the counts matched the disk: b 7 files, the default 5.
- Point 4 live: not reproduced. It needs a commit that lands and a pass that dies before the hand-off while the store
  keeps running; a `chmod` stops the store at its first failing commit, and the hand-off is an in-memory enqueue that
  follows the commit at once. The unit tests cover it.
