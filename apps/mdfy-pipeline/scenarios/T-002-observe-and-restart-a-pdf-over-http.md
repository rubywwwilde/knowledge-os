# Observe and restart a PDF over HTTP

Independent acceptance scenario for [SPEC-002](../docs/specs/SPEC-002-observe-and-restart-a-pdf-over-http.md). Use isolated instances, fictional extensionless PDFs and an independent HTTP client. Compute source and Markdown hashes independently. Read durable state directly with SQLite in read-only mode.

## AC-1 · Submit and observe one conversion

1. Start the documented CLI on an existing empty directory without bootstrapping. Check the single ready line, actual listener and initial status. Run the synchronized probes through a fresh harness instance with the same HTTP, worker and persistence entry points.
2. Hold the worker before take-in. Submit a known PDF twice with zero wait, and read it by digest. Expect a queued response with no receipt or note and no durable events. Read queue and worker state and confirm that the duplicate joins the waiting submission.
3. Release take-in and pause after the durable start. Compare the current item by digest and UUID, the workers’ item and unit identifiers, the feed and an independent SQL read. Expect the conversion to remain non-final with no note. Release the worker and request a bounded wait. Check finality, stage states, exact body, parsed YAML source digest and UTF-8 Markdown digest.
4. Submit the same PDF again after completion and confirm the original item and receipt, a repeat event and no new conversion. Page full and filtered feeds. Correlate HTTP, admission, reader and commit logs by operation, digest, epoch and unit.
5. Enforce and instrument write boundaries from process launch. Also compare original source identity, metadata and hash before and after the observation. Account for permitted writes, including SQLite sidecars, and verify durable files contain permitted artifacts without source bytes.

## AC-2 · Fresh conversion and distinct failures

1. Restart a successful digest and wait for completion. Confirm its event is its epoch and exceeds the baseline. Inspect history for the original and new conversion units and a fresh note publication.
2. For three separately successful items, remove the source, replace it with different bytes and remove read permission respectively. Check that the same service account cannot open the permission-denied source. Restart each and compare final HTTP state, failure reason, unit pairing, absent current note and preserved earlier events. Check that replacement bytes require their own explicit submission.
3. Submit an unsupported and a damaged fixture and check terminal states and reasons. Probe an absent path and compare the database and feed before and after. Hold before take-in, queue two valid sources, change one and remove the other. Check immediate queued replies followed by retained 409 and 422 by original digest, with no durable receipt. Submit the replacement explicitly and verify it and a separate valid fixture complete.
4. Reconstruct the failed call from logs before comparing the reconstructed stage and boundary reached with its HTTP reply and direct SQL state. Check one precise failure report and that tokens, source paths and fixture text are absent.

## AC-3 · Recovery, access and shutdown

1. Probe foreign Host, foreign Origin and missing authorization separately. Check status, codes, unique operation IDs and no state changes. Exercise a second start on the same directory and verify exit 3 with no ready line.
2. Keep a previously completed item and hold a different conversion just after its durable start. Queue a new digest and a restart of the completed item, observe both over HTTP and inspect durable state before sending SIGKILL. Reopen the instance and check that the interrupted start survives without its finish and a fresh unit completes in the same epoch. Check that the old note and events remain unchanged, the lost digest reads 404, and the lost restart leaves its original epoch. Retry both lost operations.
3. Reopen again with a completed item’s source removed. Compare the exact committed note and previous events and check that committed units did not replay.
4. Keep an admitted item non-final, enter a positive-wait GET and confirm the wait barrier. Send SIGTERM and measure the HTTP wait and process exit. Expect a successful non-final snapshot before the request deadline and exit 0 within 10 seconds. Correlate the request and shutdown trace.

## Repeat the run

From the module, install the locked environment and give the independent client a new directory under disposable scratch space.

```sh
uv sync --locked
scratch="$(mktemp -d)"
.venv/bin/python -B scenarios/check_http_service.py "$scratch/observed"
```

Run on macOS with permission to bind loopback and apply a child Seatbelt policy. The client generates a temporary token, launches the real CLI for the first startup, and uses `serve_controlled.py` for synchronized runs. It passes separate inherited control and event pipes. The service sends JSON boundary notifications `pre_take`, `post_start` and `wait_entered`. The client sends `release pre_take` and `release post_start` on the control pipe and uses OS signals for interruption and shutdown. During the run the child needs write access only to the SQLite database and its rollback journal. The output directory holds fictional fixtures, raw stderr, JSON observations and direct SQL snapshots. Keep it local. The package can be installed from an existing cache for an offline rerun.

## Observed on 2026-11-20

The independent verifier ran the working tree on base `197aabd` with Python 3.14. The documented CLI initialized an empty directory. The sole ready line named a listener verified by `lsof` to bind IPv4 loopback only. A second CLI against the same directory gave exit 3 with no ready line.

| Criterion | Independent observation |
| --- | --- |
| AC-1 | The duplicate joined one waiting submission. The digest resolved before receipt with no durable events. The durable start exposed the same unit over the feed, note reply, and independent SQLite query. The 15-second GET entered a wait while held and returned the committed epoch 0 note when released. The exact body and YAML matched fixture expectations. The source and Markdown digests were `a86b229bf436df61ac9e415307fadec23c70f70615bcf90abc61c52fa2f3ab8b` and `d33f0d2ca8ba0d312f4540b6bf904b3df9e693d8946aa4065ffc1be8c7613b07`. Full and filtered pagination agreed with SQLite. The repeat added `submitted_again` and reused the item, receipt and note. |
| AC-2 | Restart events 21, 26, 30 and 34 were the four new epochs. The first published a fresh note. The remaining restarts ended with `source_missing`, `source_changed` and `source_unreadable`, preserving their histories and clearing the current note. The process account also failed an independent open of the unreadable fixture. Damaged and unsupported fixtures yielded `malformed_pdf` and `unsupported_format`. The refused path, changed queued bytes and removed queued source had no durable effects. GET retained 409 and 422 for the two take-in refusals. Replacement bytes appeared after explicit submission, and separate valid work completed. |
| AC-3 | The foreign Host, foreign Origin and missing authorization calls yielded 403, 403 and 401 with separate operation IDs and unchanged SQLite state. SIGKILL left unit `01a1f9a6-4cf0-71ea-a61b-ee4c1cf56883` with its start alone. Unit `01a1f9a6-4d4b-70ab-a74d-049308c90cde` finished at the same epoch. The lost digest gave 404, the lost restart preserved the old epoch, and both retries completed. Another startup with one committed source removed returned the identical committed note and history. SIGTERM released the admitted 19-second GET with HTTP 200 and a non-final item, and the process exited 0 in 0.223 seconds. |

The Seatbelt policy denied all filesystem writes except the SQLite database and rollback journal. The policy check attempted write-open on the source and new scratch file creation and saw both refused. An allowed journal-path write and removal succeeded under the same policy before the service started. The live service used pipes for readiness and control, with stderr directed to a separate caller-owned log. Its native SQLite trace callback counted four schema creations, one schema-version assignment, seven inserts and two updates, with no source bytes in the traced statements. SQLite readback identified the item and events and agreed exactly with the note reply. The rollback journal records SQLite pages from that database. Source inode, modification time, size and digest were unchanged.

### Reconstruction from stderr

- **Success.** Submit operation `01a1f9a6-4aa2-71ba-840d-057f4f258ed5` authorized, read, verified and queued the source digest, then returned the non-final response. The worker reverified the digest and committed receipt 1. Unit `01a1f9a6-4aa7-71dc-8944-437e5365f7dd` committed start 2. Its reader correlation showed source open, read and identity verification, PDFium selection and extraction, then note rendering and source confirmation. The unit logged terminal commit at 5 with the Markdown digest. GET operation `01a1f9a6-4aaa-74b9-bd24-190ea0d2f5d9` logged finality and HTTP 200. The feed and SQLite contained the same receipt, unit and committed result.
- **Failure.** Again operation `01a1f9a6-4c1f-70ad-8948-9710d8fe42ee` authorized, accepted baseline 0 and committed restart 34. Unit `01a1f9a6-4c1f-70ad-8948-9712a7673fc2` opened a reader operation. Reader validation succeeded, then the only precise failure event reported `open`, `source_unreadable` and `PermissionError`. The worker committed the failure and the caller saw HTTP 200 with finality. SQLite and feed showed the failed transition and finish with no new note.
- **Shutdown.** Operation `01a1f9a6-4dc5-765e-9fcd-ff7043ef990c` logged wait entry and returned with `outcome=stopping` and `final=False`. The worker and process each logged their stop. No source path, fixture text or token appeared in operational logs.

The full independent scenario passed again after the HTTP validation and signal handling changes. The locked module regression command passed 34 tests. The project record check reported zero errors and notes.
