# SPEC-021 amendment of 2026-12-15: a repeat's limit and the reports it owes, live

Recorded scenarios of the independent live checks of changes in the host's observation of the pipeline, under
[SPEC-021](../docs/specs/SPEC-021-the-hand-off-loses-no-version-and-never-blocks-the-folder.md): the limit under part B
of its amendment of 2026-12-15, and the reports under its reconcile rules. They cover the observation limit of a repeat
(`again`) that starts only when the repeat's epoch opens, and the report of an epoch that a final failure keeps back
only for the epoch it judged. Invented data only (the persona Dauren Alzhanov). Each check was run on 2026-12-15 by an
agent that did not write the change. Times are UTC.

Four checks are recorded: the first attempt at the repeat's limit (inconclusive), the repeat's limit seen in the live
check of the file names (SPEC-113), the queue fix of reported epochs, and a dropped restart's baseline. Each says the
revision it ran on.

## Check 1: the repeat's limit, first attempt (inconclusive)

Revision: the uncommitted first form of the repeat's limit fix, before a9c4361 (the form the review rounds of the fix
later changed). Neither a pass nor a failure: steps 2 and 3 could not be done.

### Stand

- `$STAND`: an invented stand with no models (no Harness profile, no models file). The watched folder was already
  registered. The check did not start or stop the stand, and left it running.
- 3 small files, then 300 files of about 18 kB and 1,500 files of about 90 kB, about 1,800 invented files (the report
  counts 1,804), to make the service's queue long. The web app's File type page listed 1,492 objects, each "Not
  enriched", as expected with no model.

### Steps and expected result

1. Fill the queue with the files above.
2. Send an `again` for one finished item from the running app.
   - Expected: `RESTART_ACKNOWLEDGED outcome=queued`, then no `LIMIT_STARTED mode=again` until the item's new epoch
     opens.
3. Place a plain new file and read its `LIMIT_STARTED` line.

### Result of the run

- Step 2 could not be sent. The running app has no control and no HTTP route for a full reprocess: the web code has no
  reprocess or repeat control, the server's routes in `ProcessingRoutes.ts` are `POST /processing` and `GET
  /notes/:contentId`, and `reprocess` and `again` exist only in `Pipeline.ts` and `PipelineQueue.ts`, reached through
  the in-process acceptance driver. So there was no `RESTART_ACKNOWLEDGED outcome=queued`, no `RESTART_*` line at all,
  and no check that the limit waits for the new epoch.
- The queue was long: roughly 900 jobs were done 100 seconds after the big drop. At the last read the log held 1,502
  `OUTCOME` lines, 1,501 of them `ok:true`. One was `ok:false`, reason `transport_failed`, retryable, during the load;
  it was not looked into. The rest of the batch was still draining when the check ended. No `deadline` anywhere.
- Step 3: not confirmed. The log held 0 `LIMIT_STARTED` lines over 1,502 finished jobs, the 3 small files included. Each
  job read the feed once and the item twice, then ended. `LIMIT_STARTED` fires only when the observation sees the item
  not final and its first unit started; with no models the stages end too fast to be caught in flight. The check could
  not tell a stand limit from a regression. The place to look is `markWorkStarted` in `PipelineClient.ts`, and a unit
  test with a slow fake service would settle it.
- The unrelated uncommitted work (the file names) ran without visible trouble.

What this left for a later check: a stand with a model profile, so that a failed description offers "Enrich again" in
the Note panel (that control is the one route a person has to a repeat). Check 2 is that run.

## Check 2: the repeat's limit, in the live check of the file names

Revision: the same run, base a9c4361 with the T-144 change uncommitted (committed later as 8f41240). The repeat's limit
is step 4 of the live check recorded in
[SPEC-113-T-144-names-beside-the-text.md](SPEC-113-T-144-names-beside-the-text.md) (stand, files, log lines and times
are there). In short: an invented stand with the Harness profile and its own models file; a data-room spreadsheet whose
first description failed `model_key_refused`; the good key put back; "Enrich again" pressed in the Note panel at
18:22:18.

### Expected result

The observation's limit starts after the repeat's epoch has opened and its first unit has started, and not at the reused
convert unit or at the first poll of the old epoch.

### Result of the run

- 18:22:18.535 the first observation (route read) returned epoch 0, no limit.
- 18:22:18.537 `RESTART_ACKNOWLEDGED outcome=queued`. 18:22:18.538 the pipeline's `RESTART_COMMITTED`, epoch 245.
  18:22:18.539 the describe step's `START_COMMITTED` (epoch 245).
- 18:22:19.548 `LIMIT_STARTED mode=again` (`limit_ms` 15720000), after the feed read showed epoch 245 (cursor 250). No
  `LIMIT_STARTED` at the reused convert unit.
- 18:23:25.214 `OUTCOME ok=true`, `describe_state=done`.
- Passes. Limit of the check: the restart and the describe start were 1 ms apart, so the request did not wait in the
  service's queue. What was seen is that the limit begins after the epoch opens; a request that waits behind a long
  queue was not seen live (it is the case check 1 could not reach).

## Check 3: a final failure keeps back only its own epoch's report

Revision: base 1aecee2 with the queue fix uncommitted (committed later as 06032e0). Live check of the queue fix: a final
failure now records the epoch it judged as reported (`digest:epoch`), and one that judged no epoch records nothing; a
refusal of a request settles no epoch. Digests are shown as eight-character prefixes.

### Stands

- Part A: an invented stand with no models. Two invented files in the watched folder: `q326-bad-a.pdf` (45 bytes of
  plain text named `.pdf`, digest `7b23a32e`) and `q326-ok-a.txt` (digest `8ca63276`). The log held about 1,800 digests
  from earlier runs on that stand.
- Part B: an invented stand with the Harness profile and its own models file, the key replaced for the run by one the
  provider refuses (USD 0), and put back byte for byte afterwards (compared). One invented file, `q326-ok-b.txt` (digest
  `84e2286b`). The part A stand was stopped first. No key was read.
- Both stands were started and stopped with the preview tools. The browser held stale local state for the stand's
  address ("the server's history was replaced"); the app's own OPFS and localStorage were cleared once.

### Steps and expected result

1. A file that fails for good (`q326-bad-a.pdf`). Expected: one `FAILED` and one failed `OUTCOME` at epoch 0, reason
   `unsupported_source`, not retryable; the object page says the file is not read.
2. Stop and start the stand (the app has no restart control for the pipeline service). Expected: `RECONCILE_FOUND` with
   `final=true owed=false` for that digest and no second `OUTCOME`.
3. Ask again after a final failure and fail at a later epoch. Not reachable on part A: the only repeat control is
   "Enrich again", offered only when a description failed or hit its spend cap on a stored base, and without a Harness
   profile no description can fail. Moved to part B (step 3').
4. A normal file (`q326-ok-a.txt`). Expected: one `OUTCOME ok=true epoch=0`; after the restart `owed=false` and no new
   `OUTCOME`.
5. Refusal `epoch_not_final` for a repeat asked while the version is still worked on. Not reachable on part A for the
   same reason. Moved to part B (step 5').
3'. Part B: ask again after a failed description. Expected: the failed epoch is reported once, the repeat's epoch once,
    a restart reports neither again.
5'. Part B: two presses of "Enrich again" within a few milliseconds. Expected: the host refuses the second with
    `digest_busy`; the service's `epoch_not_final` does not occur; the running epoch is reported once.

### Result of the run

1. 19:04:07.646 `FAILED` (pipelineObserve) `7b23a32e` `epoch=0 reason=unsupported_source retryable=false`. 19:04:07.646
   `OUTCOME` (PipelineQueue) `7b23a32e ok=false epoch=0 reason=unsupported_source`. The object page showed "Knowledge OS
   doesn't read this kind of file...", matching the log. Passes.
2. 19:06:21.066 `RECONCILE_FOUND 7b23a32e epoch=0 final=true owed=false`. `RECONCILED versions=1806 final=1806
   submitted=0 reported=0`. One `OUTCOME` for `7b23a32e` in the whole log. Passes.
3. Not reachable (see above); no epoch 1 was produced.
4. 19:04:07.710 `OUTCOME 8ca63276 ok=true epoch=0`, one only. After the restart `RECONCILE_FOUND 8ca63276 epoch=0
   final=true owed=false` (19:06:21.067) and no new `OUTCOME`. The file was listed, "Not enriched". Passes.
5. Not reachable; zero `epoch_not_final` lines.
3'. 19:08:29.961 `OUTCOME 84e2286b ok=true epoch=0 describe_state=failed describe_reason=model_key_refused`, once; the
    Note panel said "Enrichment failed (the model provider did not accept the key)..." with an "Enrich again" button.
    Pressed at 19:09:55.191 (`ENRICH_AGAIN_ACCEPTED`). 19:09:58.234 `OUTCOME mode=again ok=true epoch=280
    describe_state=failed model_key_refused`, once. After the restart 19:10:47.155 `RECONCILE_FOUND 84e2286b epoch=288
    final=true owed=false` (288 is the last epoch, see 5'); `RECONCILED versions=31 submitted=0 reported=0`; no new
    `OUTCOME` for epochs 0, 280 or
   288. Passes.
   - Observation: the repeat's epoch is 280, not 1, and the next is 288. The numbers are not consecutive. The report
     reads this as the service's own epoch counter and not a defect of the change, but asks for a glance.
5'. The epoch lasts about 3 s, so the two presses were scripted clicks in two tabs on the same Note panel: tab A at
    19:10:28.177, tab B at 19:10:28.181. 19:10:28.189 `OFFER_REJECTED 84e2286b mode=again reason=digest_busy
    retryable=true` and `ENRICH_AGAIN_REFUSED reason=digest_busy status=409` (origin web). Tab B's panel read "This
    version is already being processed or asked. Wait for that to end." and the button stayed offered. The running epoch
    ended at 19:10:31.520 with one `OUTCOME ok=true epoch=288 describe_state=failed model_key_refused`. Passes.
   - The host also wrote an `OUTCOME` for the refused request, 19:10:28.189 `OUTCOME 84e2286b mode=again ok=false
     reason=digest_busy retryable=true`, with no epoch. After the restart `owed=false` for epoch 288 held, so the
     refusal neither suppressed nor faked the running epoch's report, and nothing recorded `digest:?`. Decided: the host
     writes an `OUTCOME` for every request, a refused one included (its own answer), and that line records no epoch as
     reported.

Overall, the report's verdict is that the change behaves as stated on both stands (steps 1, 2, 4, 3' and 5').

Not covered: a final failure that has no epoch at all, the original `digest:?` case. `unsupported_source` carries epoch
0, and no run produced a failure without one, so that case rests on the unit tests.

## Check 4: a dropped restart records nothing at its baseline

Revision: base 06032e0 with the baseline fix uncommitted (it is committed together with these records). Run on
2026-12-15 on the invented stand with the Harness profile and a refused key (USD 0), on the change that makes
`base_unavailable` and `restart_unresolved` carry no epoch.

- Regression of check 3's repeat: an invented `.txt` (digest prefix `92472fd3`) gets one `OUTCOME` `ok=true epoch=0
  describe_state=failed describe_reason=model_key_refused`; "Enrich again" gives `ENRICH_AGAIN_ACCEPTED` and one
  `OUTCOME` `mode=again ok=true` at the new epoch (304), the same failure; after a stop and start of the stand,
  `RECONCILE_FOUND` says `epoch=304 final=true owed=false`, `RECONCILED` `submitted=0 reported=0`, and no second
  `OUTCOME` for either epoch. Passed.
- A dropped restart could not be reached from the app: the service drops a describe-only restart only when no stored
  base remains, every version on this stand has one, and the button is offered only after a failed or capped
  description. No `RESTART_DROPPED`, `base_unavailable` or `restart_unresolved` line appears. The client tests that
  failed before the change (a dropped describe-only restart, a recording unresolved at its baseline) and the queue test
  that owes the baseline epoch's report cover it.
