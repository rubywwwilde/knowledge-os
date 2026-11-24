# Give other server code a pipeline service (the read part)

Other server code reads the pipeline through the Effect service `PipelineView` (`availability`, `states`, `note`). The independent Verifier drives the running server: no browser is involved, because the consumer is server code. The server runs `node --import scenarios/check_pipeline_view.mjs src/main.ts` (the driver is its own preload and takes `view` from the private diagnostics channel), with a new data directory and blob store, no `OPENAI_API_KEY` and no `MEMORY_OS_*` of its own, and the text role pointed at `scenarios/slow_model_stub.py` (an `http` loopback model that answers 503 after a fixed delay). Files are invented. The host's trace is the server's stderr; the service's state is `door.sqlite3`, read-only.

## AC-9 · The running server answers the page's polling within its bounds

1. From `apps/mdfy-pipeline`, with `uv` on the PATH, run `node scenarios/check_pipeline_view.mjs NEW_WORK_DIR --delay 60`. The directory must not exist. The driver starts the stub and the server, adds a new folder of 50 invented files (40 TXT, 4 MD, 2 one-page PDF, 1 PDF without a suffix, 2 PNG, 1 MP3-named file that is not audio) and uploads one more file, then asks `states` about all 52 versions, 50 files, the upload and one made-up file ID.
2. Expect every `handOff` to be the predicted one: 48 candidates `given`, the 2 PNG `not_handed_over not_a_candidate`, the upload `not_watched`, the made-up ID `unknown_version`.
3. The driver polls all 52 every 2 seconds until every candidate is final. Expect no failure with a defect, the 95th percentile of call times at most 1 s while at most 10 are not final, and no `VIEW_READ_FAILED`.
4. Read the host's log and `door.sqlite3` independently. Expect exactly one `HANDOFF_ENQUEUED` and one `OUTCOME` per candidate (the reads add none), and no host line from the view except failures. The view's own service requests should number one per not-final version per call: the sum of the driver's `notFinal` counts over its polls against the host log's `REQUEST_RECEIVED` lines less the queue's own `REQUEST_SENT` lines (`read`, `changes`, `submit`, `receipt`).
5. With everything final, 30 more calls should cause no relayed service request line and no other host line. Then `note` for 5 TXT versions returns Markdown whose `sha256` equals the `note` digest in `door.sqlite3` for that item, and `note` for a PNG returns `found: false`.
6. `kill -KILL` the worker (the pid of the last `READY_VALIDATED`). Expect `availability` to read `starting` within 2 s, calls during the outage to answer every version with `handOff` and no `service`, `note` to give `pipeline_unavailable`, and, after the next `READY_VALIDATED`, every candidate to be answered with a `service` part again.

## After a server restart (checked with the Verifier's own probe)

1. Stop the server and start it again on the same data directory and blob store with a clean environment and no model role. Wait for the worker's `READY_VALIDATED`.
2. Call `states` on the 50 files. Expect the 48 candidates `given` with `known: true, final: true` at the first call and on the following ones, the PNG `not_a_candidate`, and `RECONCILED versions=48 final=48 observed=0 submitted=0 reported=0`.
3. Call `states` 30 times more once the caches are filled. Expect no line of any kind in the host's log for that window. Expect more than a hundred service reads by the view, over the whole probe, to have caused no `HANDOFF_ENQUEUED`, `OUTCOME`, `SUBMITTED` or `OBSERVATION_STARTED` line.

## Repeat the run

Suites: `pnpm check` and `CI=1 pnpm test` at the repository root (alone, so that no other browser run shares `apps/web/test-results`), `uv run --locked pytest -q -rs` and `python3 methodology/gm.py check .` in the module. AC-1 to AC-8 are the tests in `apps/server/src/PipelineView.test.ts` and `PipelineProcess.test.ts`. The live run takes about 50 minutes at a 60 s stub delay, since the module converts one version a minute.

## Observed on 2026-11-24

| Check | Observation |
| --- | --- |
| Hand-off views | 48 `given`, 2 PNG `not_a_candidate`, the upload `not_watched`, the made-up ID `unknown_version`. 47 versions ended `done` and the fake MP3 `failed`. |
| Call times | 1,402 polls, maximum 69 ms, 95th percentile 24 ms over all polls and 10 ms over the 300 with at most 10 not final. No defect, no `VIEW_READ_FAILED`. |
| Request cost | The sum of not-final counts over the polls is 33,771. The host log has 51,064 `REQUEST_RECEIVED` lines, of which the queue's own requests are 17,196 (9,925 `read`, 7,222 `changes`, 48 `submit`, 1 `receipt`); the remaining 33,868 are the view's, which is one per not-final version per call plus the note reads. |
| What reads change | 48 `HANDOFF_ENQUEUED` and 48 `OUTCOME` for 48 candidates, none from the view. |
| Notes | The 5 TXT notes carry the digest `door.sqlite3` holds; the PNG gives `found: false`. |
| Outage | `starting` 251 ms after the kill; 4 calls during the outage answered all 52 versions with a `handOff` and no `service`; `note` gave `pipeline_unavailable`; afterwards 48 versions with a `service` part. |
| Quiet window | The driver counted 1 relayed line in its 25 ms window: the reply line of the last poll's own request, relayed late. After a restart the Verifier's probe saw 0 lines of any kind around 30 calls. |
| After a restart | 48 of 48 candidates `given`, `known: true, final: true` at the first call, `RECONCILED versions=48 final=48 observed=0 submitted=0 reported=0 skipped=2`; no `HANDOFF_ENQUEUED`, `OUTCOME`, `SUBMITTED` or `OBSERVATION_STARTED` from the reads. |

## Re-check after the review fixes (2026-11-24)

The same run, as written (60 s stub, new data directory and blob store, clean environment): all checks passed and the driver exited 0, about 52 minutes. 48 candidates `given`, 2 PNG `not_a_candidate`, upload `not_watched`, made-up ID `unknown_version`; p95 11 ms over 301 calls with at most 10 not final; the quiet window (now opened after a settling gap) counted 0 lines; 48 `HANDOFF_ENQUEUED` and 48 `OUTCOME`; notes equal `door.sqlite3`'s digests; `starting` 251 ms after the kill and the calls answered again after the restart. The restart probe again read 48 of 48 candidates `given` with `known: true, final: true`, `RECONCILED versions=48 final=48 observed=0 submitted=0`, no hand-off or outcome line from the reads, and 0 lines around 30 further calls. The new AC-3 tests (a pass that has committed a version and not handed it off keeps it `given`; a pass starting during the read, or an admission or job during the 404, keep it `given`) pass.
