# The hand-off loses no version and never blocks the folder

The independent Verifier drives the ordinary Knowledge OS server (`node src/main.ts`) and the web app (Vite) from the worktree, with the installed Chrome driven by the web app's Playwright, against a **new, empty data directory and blob store** per run. The model is only the local `scenarios/slow_model_stub.py` (an `http` loopback endpoint that answers 503 after a fixed delay; no key, no cloud model), or no model role at all. Files are invented. The server's environment is built from scratch: no `OPENAI_API_KEY`, no `MEMORY_OS_*` variable except what a run names. The host's trace is the server's stderr; the service's state is read from `DATA_DIR/mdfy-pipeline/door.sqlite3` read-only.

## Set up one run

1. Choose free ports for the server and the web app (ports not already in use); start nothing that is already running and stop only what the run started, by PID.
2. Create a new root with `data/`, `blobs/` and a watched folder `files/` as siblings (the watched folder is neither of them and holds neither). Start the stub where a run needs a slow conversion: `scenarios/slow_model_stub.py --delay SECONDS --log FILE`; it prints its port on the first line. Start the server in `apps/server` with the filtered environment, `DATA_DIR`, `BLOB_DIR`, `PORT`, and for a slow run `MEMORY_OS_TEXT_MODEL=stub-model`, `MEMORY_OS_TEXT_ENDPOINT=http://127.0.0.1:PORT/v1`. Start the web app in `apps/web` with `PORT` set to the server's port: `pnpm exec vite --port WEBPORT --strictPort`.
3. In the browser (a persistent profile in a temporary directory), open `#folder`, press "Add folder", type the folder's path, press Enter and "Watch". Listen to `pageerror` and console errors from the first load. The only console error seen on any run was `GET /favicon.ico` 404.
4. Drop invented TXT or Markdown files into `files/`. A pass records a file once nothing has written to it for 5 seconds. Count the files at `#file` (the tab's `Objects N`), take a screenshot of each page and look at it.
5. Read the host's lines from the server's stderr (JSON lines with `block`) and the service's rows from `door.sqlite3` (`items`, `events`, `attempts`).

## AC-1 · New files appear in Knowledge OS while conversions run, and none waits for them

1. Stub delay 30 s. Add the empty folder. Drop 5 TXT files and wait until the stub logs its first request (a description call in flight).
2. Drop 40 more files at once (20 TXT, 20 Markdown). Expect the pass to log `Folder watch: … 40 new …` while the first of the 5 has no `OUTCOME` yet, the browser's file page to show 45 objects, and no `ADMISSION_SUSPENDED`, `watch_interrupted` or `admission_timeout` anywhere in the log.
3. Wait for the end. Expect `HANDOFF_ENQUEUED` and `SUBMITTED` 45 times each, `OUTCOME ok=true` 45 times (`describe_state=failed`: the stub's 503), `door.sqlite3` with 45 items `convert = 'done'`, `TEXT_NORMALIZED` lines with `raw_bytes` and `frontmatter_unclosed` in the host's log and no `RELAY_DROPPED`.

## AC-3 · A worker killed in the middle of a run is restarted, and every current version is converted

1. Stub delay 10 s. Add the empty folder, drop 20 TXT files, wait for the first stub request. `kill -KILL` the `worker_pid` of the last `READY_VALIDATED`.
2. Drop 5 more files at once after the kill. When the next `READY_VALIDATED` appears, kill its worker again within 5 s.
3. Expect `CHILD_EXIT`, `OBSERVATION_SUSPENDED reason=child_exited` for each observation in progress, `CHILD_RESTART_SCHEDULED delay_ms=1000`, then `ENVIRONMENT_SYNCED`, `READY_VALIDATED`, `RECONCILED`; after the second kill `delay_ms=2000`. The 5 later files show in the browser (25 objects). At the end `door.sqlite3` holds 25 items `convert = 'done'`, one `received` event each, and the host log has an `OUTCOME` after the last `READY_VALIDATED` for every version.

## AC-4 · A host restart in the middle of a run loses no version

1. Stub delay 10 s. Add the empty folder, drop 30 files. When the host log has 3 `OUTCOME` lines and the other 27 versions have none, send SIGTERM to the server's PID. Expect `INTAKE_STOPPED reason=host_shutdown`, one `CANCELLED reason=host_shutdown` per observation in progress, `TERMINATE signal=SIGTERM`, `CHILD_EXIT exit_code=0`, `TEARDOWN`, and the service's process gone.
2. Start the server again on the same data directory and blob store (same stub, same environment). Expect `RECONCILED versions=30` with `final + observed + submitted = 30`, no `submit` route call at the service for the versions it already holds, and all 30 versions end with `convert = 'done'` and exactly one `received` event each.

## AC-5 (live part) · A worker that cannot start is retried, and what was added meanwhile is converted once it starts

1. Start the server with `uv` missing from its `PATH` (a `PATH` that holds `node` but not `uv`). Expect `STARTUP_FAILED reason=environment_sync_failed` and `CHILD_RESTART_SCHEDULED` with `delay_ms` 1000, 2000, 4000, 8000, 16000 …
2. During the failed run add the folder in the browser and drop 5 TXT files. Expect all 5 in the browser (5 objects) after a pass.
3. Stop the server, start it again with the ordinary `PATH`. Expect `ENVIRONMENT_SYNCED`, `READY_VALIDATED` and `RECONCILED versions=5 submitted=5`, and 5 items `convert = 'done'`. The 45-second sync and the 60-second cap are covered by the host tests (`PipelineProcess.test.ts`).

## AC-6 · One poisoned input fails its own unit with `unexpected`, and the others convert

1. No model role. Compute the SHA-256 of one invented TXT file. Start the server with `MEMORY_OS_FAULT=raise:<digest>:convert` (write the value so the shell does not split it: in zsh `${digest}`, not `$digest:convert`). Add the folder and drop the poisoned file and 10 others.
2. Expect `FAULT_ARMED`, `UNIT_FAILED stage=convert reason=unexpected error_class=RuntimeError`, `RESULT_COMMITTED outcome=failed reason=unexpected`, an `OUTCOME ok=false reason=unexpected` for the poisoned digest, 10 `OUTCOME ok=true`, `door.sqlite3` with one item `failed`/`unexpected` and 10 `done`, and neither `CHILD_EXIT` nor `WORK_ABORTED` after `FAULT_ARMED`.

## AC-7 · An input that kills the service is given up after 3 attempts, and the others convert

1. No model role. As AC-6, with `MEMORY_OS_FAULT=exit:<digest>:convert`.
2. Expect the service to exit with status 70 during that unit (`CHILD_EXIT exit_code=70`), restarts after 1, 2 and 4 seconds (four child starts in all), and on the fourth start the unit ends `failed` with `attempts_exhausted` (`UNIT_FAILED reason=attempts_exhausted attempt=3`, three rows in `attempts`) without a fourth fault firing; the other 10 versions end `done`.

## Repeat the run

The suites: `uv run --locked pytest -q` in the module, `pnpm check` and `pnpm test` at the repository root. The host scenarios: from the module, `.venv/bin/python -B scenarios/check_host_pipeline.py "$(mktemp -d)/observed" --only startup` (and `drain`, `exit`, `recovery`, `versions`, `failures`); all six pass on 2026-11-24 after the correction.

## Observed on 2026-11-24

The live runs used the working tree after the Implementer's build, Chrome driven by the web app's Playwright, on one machine, with new data directories under a scratch root. The evidence files (server logs, stub logs, door databases, screenshots) are kept outside the repository.

| Criterion | Observation |
| --- | --- |
| AC-1 | The folder was added empty; 5 files dropped; the stub's first call began 09:54:31 local. The 40 files dropped at 09:54:49: the pass logged `Folder watch: read 40 files … 45 files in the folder; 40 new …` at 12:54:54 UTC, while the first `OUTCOME` came at 12:55:01 and the next ones every 30 s after. The browser showed `Objects 45` at the first look (mid-run, 15 rows visible) and at the end. `HANDOFF_ENQUEUED` 45, `SUBMITTED` 45, `OUTCOME ok=true` 45 (`describe_state=failed`), 45 items `done`, one `received` each, no `ADMISSION_SUSPENDED`, `watch_interrupted`, `admission_timeout`, `RELAY_DROPPED`; `TEXT_NORMALIZED` carried `raw_bytes` and `frontmatter_unclosed` in the host log. The conversion of all 45 took about 22 minutes (one worker, 30 s per description). |
| AC-3 | Two kills of the worker (exit code 137): `CHILD_RESTART_SCHEDULED delay_ms` 1000 then 2000; each time `OBSERVATION_SUSPENDED reason=child_exited` for every observation in progress, then `ENVIRONMENT_SYNCED`, `READY_VALIDATED` and `RECONCILED versions=20 final=0 observed=1 submitted=19` (the second kill came 0.17 s after the restart's `READY_VALIDATED`). The 5 files dropped after the first kill appeared in the browser (25 objects) and were converted: 25 items `done`, one `received` event each, an `OUTCOME` after the last `READY_VALIDATED` for every one of them; no `RELAY_DROPPED`, `ADMISSION_SUSPENDED` or `HANDOFF_OVERFLOW`. |
| AC-4 | SIGTERM after 3 `OUTCOME` lines: the intake stopped, 27 observations cancelled, the service ended with `exit_code=0`. On the second start `RECONCILED versions=30 final=3 observed=27 submitted=0` in 16 ms; no `submit` route call after the restart (30 before it); 30 items `done`, one `received` each; the browser showed 30 files. |
| AC-5 | With `uv` off the `PATH`: `STARTUP_FAILED reason=environment_sync_failed` and `delay_ms` 1000, 2000, 4000, 8000, 16000; the 5 files dropped meanwhile showed in the browser (5 objects). With `uv` on the `PATH`: `RECONCILED versions=5 final=0 observed=0 submitted=5`, 5 `OUTCOME ok=true`, 5 items `done`. |
| AC-6 | The poisoned digest ended `failed`/`unexpected` with `UNIT_FAILED … error_class=RuntimeError` and `OUTCOME ok=false reason=unexpected`; the other 10 `done` with 10 `OUTCOME ok=true`; no `CHILD_EXIT` or `WORK_ABORTED`; 11 files in the browser. |
| AC-7 | First run (before SPEC-021's reporting rule): the host log had no `OUTCOME` for the given-up digest. Second run on 2026-11-24 after the correction: the service exited with status 70 three times (four child starts), the fourth start ended the unit `failed`/`attempts_exhausted` (`UNIT_FAILED attempt=3`, three `attempts` rows); at the last `READY_VALIDATED` `RECONCILE_FOUND` logged `final=True owed=True` for the three versions the host had not reported (the given-up one and two that finished between exits) and `final=True owed=False` for the two it had; `RECONCILED versions=11 final=5 observed=6 submitted=0 reported=3`; `OBSERVATION_STARTED via=reconcile` 3 times; exactly one `OUTCOME` per digest: `ok=false reason=attempts_exhausted` for the poisoned one and `ok=true` for each of the other 10; 10 items `done`; no `RELAY_DROPPED`; the browser showed 11 files. |
| AC-1, AC-3 (spot, after the correction) | AC-1: the pass logged `45 files … 40 new` at 11:08:19 with no `OUTCOME` yet, 45 `HANDOFF_ENQUEUED`, the browser showed `Objects 45` (run stopped before the conversions ended). AC-3: two kills, `delay_ms` 1000 then 2000, `RECONCILED versions=20 final=0 observed=12 submitted=8`, then `observed=1 submitted=19`; 25 files in the browser; 25 items `done`; exactly one `OUTCOME` per digest. |
