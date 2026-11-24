# Show every file and stage of the pipeline to a status screen

A screen-like client reads the pipeline through the Effect service `PipelineView` (`items`, `queue`, `log`, `states`, `health`, `changes`, `reprocess`, `recover`). The independent Verifier drives the running server: no browser is involved, because the consumer is server code. The server runs `node --import scenarios/check_pipeline_status.mjs src/main.ts` (the driver is its own preload and takes `view` from the private diagnostics channel), with a new data directory and blob store, no `OPENAI_API_KEY` and no `MEMORY_OS_*` of its own, the text role at `scenarios/slow_model_stub.py` and, for one file, `MEMORY_OS_FAULT=raise:<digest>:convert`. Files are invented. The host's trace is the server's stderr; the service's state is `door.sqlite3`, read-only.

## AC-8 · A screen-like client follows a watched folder from queued to done

1. From `apps/mdfy-pipeline`, with `uv` on the PATH, run `node scenarios/check_pipeline_status.mjs NEW_WORK_DIR --delay 20` (the directory must not exist). The driver starts the stub (20 s) and the server, adds a folder of 30 invented files (20 TXT, 4 MD, 3 PDF, 2 PNG, 1 poisoned TXT), polls `items`, `queue` and `states` every 2 s, follows the `log` of three items, kills the worker once in the middle of a file and reprocesses one finished TXT.
2. Expect every candidate's label to move forward (`queued`, `taking_in`, `waiting`, `running`, `idle`), the reprocess starting again at `waiting`; 27 candidates to end `done` with the description `failed / model_refused` and the note present, the poisoned one `failed / unexpected`, the 2 PNG `not_handed_over not_a_candidate`.
3. Expect the killed file to show `lost` 1 and, in its own log, a `lost` unit and then a `finished` one; `health.events` to show `exited` with `exitCode: 137`, `signal: "SIGKILL"`, `signalFrom: "exit_code"` and then the restart; the reprocessed item to show a new epoch, `running`, `idle`, with `started_again` in its feed and a second `OUTCOME mode=again`.
4. Expect 0 relayed `ROUTE_SELECTED` lines for `items`, `lookup`, `queue` or `log`, no host line from the view except `VIEW_READ_FAILED`, and the 95th percentile of a poll of `items` and of `states` within 1 s.

## AC-7 (beyond the driver) · A killer input, the exit reading and a server restart

1. New data directory, no model role. Start the server with `MEMORY_OS_FAULT=exit:<digest>:convert` for one of 11 invented TXT files and add the folder. Read `items` and the poisoned item's `log` through the view.
2. Expect the row `failed / attempts_exhausted` with `attempts.convert` 3 and `lost` 3, the log's units three `lost` convert units and a `finished` one, the other 10 rows `done`, and `health.events` with `exited` `exitCode: 70, signal: null, signalFrom: null`.
3. Stop the server and start it again on the same data directory. Expect `health.serverStartedAt` later than before and `starts` 1.

## Kept refusals (open points of the build)

On a real Door (the module's own `running` helper) with `ENDED_LIMIT` set to 3: a take-in refused because the file changed after its submission, then a successful take-in of the same digest; and four more refused digests. Expect `lookup` to answer `{refused}` and then the item's row with `refusal: null`, and the kept-refusal index to hold the same digests as the list of ended submissions, never more than 3.

## Repeat the run

Suites: module `uv run --locked pytest -q -rs` (and with `MDFY_REFERENCE_SRC` naming a copy of the module's `src/` from before SPEC-020), `pnpm check`, `CI=1 pnpm test` alone (no other Playwright run in the tree) and `python3 methodology/gm.py check .` in the module. AC-1 to AC-7 are the tests in `tests/test_status_routes.py`, `apps/server/src/PipelineView.test.ts` and `PipelineProcess.test.ts`. The AC-8 run takes about 15 minutes at a 20 s stub delay.

## Observed on 2026-11-24

| Check | Observation |
| --- | --- |
| AC-8 end states | 27 candidates `done` with the note and the description `failed / model_refused`; the poisoned one `failed / unexpected`; the 2 PNG `not_a_candidate`. |
| Queue order | The queue's order equals the order the worker took the files (27 files compared); no position repeated within an answer. |
| Killed file | `p2.pdf` killed in its description: `lost` 1, log `convert finished`, `describe lost`, `describe finished`; `exited` `exitCode: 137`, `signal: "SIGKILL"`, `signalFrom: "exit_code"`, then `ready`; 2 starts. |
| Reprocess | Acknowledged at `baseline: 0` (epoch `null` at the acknowledgment), then a new epoch, `running`, `idle`; `started_again` in the feed; a second `OUTCOME mode=again ok=true` four minutes later. |
| Quiet reads | 0 relayed `ROUTE_SELECTED` for the four routes over 281 polls, no `VIEW_READ_FAILED`; `items` p95 6 ms, `states` p95 5 ms. |
| Forward-only check | FAIL, 15 of 16 pass: `t00.txt` went `idle` to `waiting` at its old epoch while its reprocess was queued (as SPEC-031 A defines `waiting`), and the driver only allows a step back for a new epoch or the killed file; `m0.md`, taken by the worker before the first poll, was first seen `running`. With the first case allowed, no violation remains. |
| Killer input | `failed / attempts_exhausted`, `attempts.convert` 3, `lost` 3, three `lost` units then `finished`; 10 others `done`; `exitCode: 70`, `signal: null`, `signalFrom: null`; after the server restart `serverStartedAt` later and `starts` 1. |
| Kept refusals | `{refused: changed_since_submitted}`, then the row with `refusal: null` after a receipt; with `ENDED_LIMIT` 3 the index and the ended list held the same 3 digests. |

## Re-acceptance after SPEC-031's amendments (2026-11-24)

AC-8 run again as written (`--delay 20`, new data directory, clean environment): 15 of 15 checks passed, exit 0; the label check applies the spec's five exceptions by row data (the run used the first-observation and the reprocess `idle` to `waiting` steps), the killed file's own log read `convert finished`, `describe lost`, `describe finished`, and items p95 7 ms, states p95 6 ms. The AC-1 timer (`pytest -m benchmark -s`) read p95 9.7 ms for `items`, 1.34 for `lookup`, 0.03 for `queue` and 0.12 for `log` on 10,000 items and 100,000 events. With `MEMORY_OS_FAULT=exit` the two restarts that died before ready read `start_failed status_failed` with `exitCode: 70, signal: null, signalFrom: null`. In the running app (Chrome through the web app's Playwright, new data directory, 8 invented `.txt` files in an added folder, the stub at 10 s) the Processing column moved from `Queued` and `Enriching` to `Not enriched`, and a file's page showed its Content and Note panels, with no page or console error besides the missing favicon.

## Short re-acceptance on the merged tree (2026-11-24)

AC-8 again as written (`--delay 20`): 15 of 15 checks passed, with the start steps sync, migrate, serve in the server log (`MIGRATE_STARTED`, the relayed `MIGRATION_STARTED` and `MIGRATION_FINISHED`, `MIGRATED`, `SPAWN`, `READY_VALIDATED`) and `MIGRATION_NOT_NEEDED` at the restart after the worker kill. Migration probe: a schema 5 instance of 10 invented TXT notes (built with the module's test helper, the schema 6 columns dropped, `user_version` 5), started by the host on a new data directory and blob store, logged `MIGRATION_STARTED from_version=5 items=10` and `MIGRATION_FINISHED to_version=6 items=10` (source python) between `MIGRATE_STARTED` and `MIGRATED`, then `READY_VALIDATED`; the store read `user_version` 6 with the notes' digests and sizes filled. `check_host_pipeline.py --only startup` passed (the contested case asserts `instance_in_use`). The app's Processing column and Note panel worked in Chrome.
