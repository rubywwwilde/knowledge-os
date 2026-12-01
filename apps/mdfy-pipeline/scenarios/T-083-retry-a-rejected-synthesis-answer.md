# Retry a rejected synthesis answer (T-083, SPEC-065)

**RUN 2026-11-30** by an independent Verifier (Sonnet) on the uncommitted change over base `06517fd`. Invented inputs only.
`RECON` stands for the measurement folder outside the repository (inputs, proxy records, service logs, collected notes);
`SCRATCH` for a new empty folder outside the repository; `OLD` for a copy of the module's `src` as of `06517fd`
(`git archive 06517fd`). No prompt, answer, transcript or note text is kept here; counts, digests and verdicts only.

## Procedure (repeatable)

All commands run from the module directory with its locked environment (`.venv/bin/python -B`); do not run `uv sync`.

1. **Module tests (AC-1 to AC-4, module part).**
   `.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_synthesis_retry.py tests/test_review_withholding.py tests/test_speech_trace_sample.py tests/test_speech_native_unchanged.py`
   The full suite's log is read, not rerun (`uv run --locked pytest`).
2. **Pinned digests really come from the base.** Extract `06517fd` into `OLD`, copy `tests/test_synthesis_retry.py` in,
   and run `PYTHONPATH=OLD/src python -m pytest tests/test_synthesis_retry.py -k valid_answers` from `OLD`. The digest
   assertion must hold on every case and only the later `attempt` assertion may fail (the base logs no `attempt`).
3. **Hints equal the specification.** Parse the table of SPEC-065 and compare it with `text_synthesis.HINTS` and
   `RETRY_TEXT` (nine hints, one retry text).
4. **AC-4 live.** Digest `RECON/runs/ac4-record/run1/*/note.md` and `RECON/runs/ac4-replay/run1/*/note.md`; read both service
   logs for `TEXT_SYNTHESIS_REJECTED` (none) and the `attempt` of every synthesis `SECTION_MODEL_REQUEST`; read both counts files.
5. **AC-6 and AC-8 from the records.** For each lane (`flash`, `terra`) read the proxy's bodies. A second request is
   found by: same user message, same response format and parameters, a later start, and a system text equal to the first
   one's with `RETRY_TEXT.format(check) + " " + hint` inserted (at the end, or before the dispatcher's suffix on speech).
   From the service logs read each description's `RESULT_COMMITTED step=describe` (milliseconds, outcome, reason), its
   highest `call`, every `TEXT_SYNTHESIS_REJECTED` with `check` and `attempt`, and the order of the next synthesis
   `SECTION_MODEL_REQUEST` after each `attempt=1` rejection. Per-call seconds are the gap between a request and its
   `SECTION_MODEL_RETURNED` or `SECTION_MODEL_FAILED`. Run the readers on every `done` note:
   `compact_note_reader.read_note` for text and html, `speech_note_reader.read_speech_note` for the reading. Compare a failed
   note's digest with the convert step's `note_sha256` (the base is kept).
6. **AC-5.** Install once with `pnpm install --frozen-lockfile` at the repository root (no build was needed for `pnpm start`).
   Make the meeting: `.venv/bin/python -B scenarios/speech_fixtures.py FIX`. Then, with the Whisper weights named in
   `MEMORY_OS_WHISPER_MODEL`, `MEMORY_OS_WHISPER_GPU=1` and the key in `OPENAI_API_KEY` of this process only:
   `.venv/bin/python -B scenarios/check_speech_failure.py SCRATCH/failures FIX/survey.wav --upstream https://api.openai.com/v1 --upstream-model gpt-6.1-terra`
   The nine cases run one at a time, one host each.
7. **AC-7.** Rebuild the account of a retried-and-cured description and of a twice-rejected one from the service log alone
   and compare it with the item's `result.json` and `log.json`. Search the service logs for 60 spans of 30 characters
   taken at random from the inputs. Run the host test: `cd apps/server && pnpm exec vitest run src/Pipeline.test.ts`.

## Results

### AC-1 to AC-3 · module part

106 tests of the four files pass. The new file holds 44 cases: eighteen rejected-first-answer cases cover eight of the nine
checks (all but `missing_guide`, tested through `_check_of` and the hint choice) on intermediate, final, editorial and
speech-dispatched requests; two tests count nothing for a rejected answer's omitted fact, evidence, concept or outcome; six
second-rejection cases end `section_map_invalid` after exactly two requests; truncated, timed-out, refused, budget and
transport re-dispatch cases are not retried; the 128th call and the deadline refuse the retry. The three existing
assertions edited in `test_review_withholding.py` only double the rejection count. The full suite log reads 2908 passed,
2 skipped, 1 deselected. The pinned digests equal the base's (step 2: five of five digest assertions hold on `OLD`).
The nine hints and the retry text equal the specification's table (step 3).

### AC-4 · accepted

Recorded on `06517fd` and replayed on the change, one instance each: 7 requests recorded, 7 served, 0 unknown. The note
digests are equal: `meeting-1` `0dc2ffd0…304532d1c`, voice `0b1ec7c0…cbdaf58`. `TEXT_SYNTHESIS_REJECTED` 0 in both
logs, and the two synthesis requests of the replay carry `attempt=1`.

### AC-5 · accepted; duplicate-brief excluded

| Case | Verdict | What the log says |
|---|---|---|
| over-cap-overview, tampered twice | pass | `shape` attempt 1 (importance 8), `shape` attempt 2 (importance 4), `MEDIA_BOUNDARY_FAILED stage=speech_description_synthesis reason=section_map_invalid`; 2 answers tampered; base kept byte for byte |
| over-cap-chapters, tampered twice | pass | the same lines; 2 tampered |
| over-cap-overview-once | pass | `shape` attempt 1, then `SECTION_MODEL_REQUEST attempt=2`, then `TEXT_SYNTHESIS_VALIDATED`; 1 tampered; `done`; note accepted by the host and the reader |
| role-off, unlisted, unreachable, unavailable, review-over-cap | pass | outcomes as before |
| duplicate-brief | excluded: pre-existing source-review instability | see below |

`duplicate-brief` ends `done` in some runs and `failed section_map_invalid` (a source review rejected on every window, then
`unreviewed_limit`) in others, on the change and on the unchanged `src`. In every failing run the synthesis made one request,
`attempt=1`, with no `TEXT_SYNTHESIS_REJECTED`. Counted over repeated runs of this one case: the change ended `done` 3 times of 7 and `failed` 4 times; the unchanged `src` (`PYTHONPATH=OLD/src`, same driver and provider) ended `done` 5 times of 6 and `failed` once, with the same review rejections (`quote_ambiguous`, `invalid_identifier`, then `unreviewed_limit`). The final request's text differs on every run because the discovery answer does, so the two groups are not the same input; the difference is not significant at this size (about p=0.2) and no path of the change reaches the review. It is reported, not explained. The driver's own check `base_kept_no_guide` for this case also
reads false on every `done` run of both (it expects guide version 2).

### AC-6 and AC-8 · mechanism

Exactly one retry for each first rejection, and none without a rejection:

| Lane | `attempt=1` rejections | `attempt=2` requests | Pairs matched in the proxy's bodies |
|---|---|---|---|
| Flash | 8 | 8, each the next synthesis request of its range | 8 of 8; the system text is the first's plus the retry text and the hint of the logged check; user message, schema and parameters equal |
| Terra | 0 | 0 | none |

Limits: calls 3 to 26 (limit 128); describe 24 s to 556 s (limit 1,200 s); the service-side time of every request is at
most 90.03 s (other phases) and 98.0 s (discovery, limit 120 s). Two Flash requests ran longer upstream (159 s and 458 s in the
proxy's record) and were abandoned by the service at 90.01 s and 90.03 s with `SECTION_MODEL_FAILED reason=model_timeout
child_end=parent_timeout`; the proxy's start time plus 90 s equals the service's failure time in both. All Terra discovery
calls over 90 s (up to 98 s) are discovery requests. Readers accept all 11 `done` notes (3 Flash, 8 Terra); the five failed
Flash notes equal their base's digest.

### Reported figures

| | Flash with reasoning off | Terra |
|---|---|---|
| Descriptions done of 8 | 3 (doc-2 twice, mail-1 run 2); 1 on 2026-11-30 | 8 |
| Synthesis rejections | 12: `chapter_references` 4 at attempt 1 and 1 at attempt 2; `required_evidence` 4 at attempt 1 and 3 at attempt 2 (attempt-2 check differs from attempt 1 once) | 0 (0 on 2026-11-30) |
| First rejections cured | 3 of 8: `chapter_references` 3 of 4, `required_evidence` 0 of 4 | n/a |
| Ended other than done | book-2 run 1 `model_timeout` (the retry ran past 90 s), book-2 run 2, mail-1 run 1, both readings `section_map_invalid` | none |
| Source-review rejections / discovery retries | 2 / 3 | 0 / 0 |
| Long reading | run 1 failed at 555.8 s, 26 calls; run 2 (describe only) failed at 232.6 s, 16 calls | 571.4 s, 21 calls; 518.1 s, 21 calls (744.6 s / 23 and 686.2 s / 21 on 2026-11-30) |
| Enrich seconds, text items run 1 / run 2 | book-2 104.6 f / 25.2 f; mail-1 24.4 f / 79.0; doc-2 118.9 / 69.0 | book-2 81.4 / 96.7; mail-1 348.5 / 284.1; doc-2 142.8 / 99.6 |

### AC-7 · accepted

The account from the log alone, retried and cured (doc-2, run 1): the final request of level 1, records 1 to 7, is asked
at `attempt=1`, returns and is rejected `chapter_references` at importance 8; the next request is the same range at
`attempt=2` with no `SECTION_MODEL_RETRY` between; `TEXT_SYNTHESIS_VALIDATED` with 6 chapters and 6 overview rows follows,
then the source review, `HEADER_FACTS_PUBLISHED`, `TEXT_NOTE_PACKAGED` and `RESULT_COMMITTED step=describe outcome=done
reason=described`. `result.json` and `log.json` hold `describe` done. Twice rejected (mail-1, run 1): the same range 1 to 3 is
rejected `required_evidence` at attempt 1 (importance 8) and again at attempt 2 (importance 4), then `DESCRIPTION_FAILED
phase=synthesis reason=section_map_invalid` and `RESULT_COMMITTED outcome=failed`; the item's `result.json` holds
`describe` failed with the same reason, `convert` done, and the note digest of the convert step. The second case shows a
different check at attempt 2 (book-2, run 2: `required_evidence`, then `chapter_references`). Of 60 sampled spans of the
inputs, 0 appear in the service logs. The host test passes (6 of 6) and relays the sample line that carries `attempt=2`.

## Changes to the tools during the run

None. The scratch drivers (pair matching, order and limit checks) live in `RECON/s065/verify/` and are not part of the repository.

### AC-5 · why `duplicate-brief` is excluded

The failing stage is the source review, whose file is unchanged; the change touches only `text_synthesis.py`, in none of the five helpers the review imports. `attempt` reaches the trace only, never the request body (`_ask_once` passes `coverage` to log lines; the role call takes system, user, schema and timeout). The controlled provider records only the user digest, which differs in every run (old against old too), so bodies are compared through the code, not by position. The unchanged source fails the same way in 1 of 6 runs. The change failed 4 of 7, not shown to be more than variance.

## Re-acceptance on 2721fb9

**RUN 2026-12-01** by an independent Verifier (Sonnet) on the uncommitted change over base `2721fb9` (T-082 and T-081 included),
after the review edits. Invented inputs only. `RECON` as above; this run's files are in `RECON/reaccept-2026-12-01/`,
`RECON/ac4-r2/` and `RECON/stand/ac4-{record,replay}-r2/`. The base source for AC-4 recording came from
`git archive 2721fb9 apps/mdfy-pipeline/src` into a scratch folder, named by `PYTHONPATH` in the record-service entry only.

### Module tests
Full suite `.venv/bin/python -B -m pytest -q -p no:cacheprovider`: 3054 passed, 2 skipped, 1 deselected, 267 s.

### AC-4 · accepted
Record on the unchanged base source, then replay on the change, both with `gpt-6.1-terra`, one description each of
`meeting-1.md` (57294dcb…) and `voice-message.wav` (109bf426…): 6 requests recorded, 6 served, 0 unknown. Note digests are equal:
meeting-1 `173f0ba3…15fd`, voice `47a87224…290d8`. `TEXT_SYNTHESIS_REJECTED` 0 in both logs. The base logs no `attempt` on its two
synthesis requests; the replay logs `attempt=1` on both. T-082 accepted the environment-variable text role; no models file was needed.
Note: the instance folder of a new stand must exist before `memory-os serve` (else `START_REFUSED invalid_instance`).

### AC-5 · accepted, all nine cases
One run of `check_speech_failure.py` (gpt-6.1-terra upstream, `survey.wav`): role-off, unlisted, unreachable, unavailable,
over-cap-overview, over-cap-chapters, review-over-cap, duplicate-brief, over-cap-overview-once all `pass`.
Tampered twice: `shape` attempt 1 and 2, `section_map_invalid`, 2 tampered, base kept. Tampered once: `shape` attempt 1, `done`,
1 tampered, guide published. `duplicate-brief`, run 4 times in all (1 in the full run, 3 alone): 4 of 4 `done` and `pass`
(`guide_published` true, no terminal event). The earlier source-review instability did not show in 4 runs; this is not proof it is gone.

### AC-6 · browser check, claims checked
Against `browser-check/data/mdfy-pipeline/door.sqlite3` (read only) and the four screenshots:
confirmed: book-2 `done`/`described` with model `deepseek/deepseek-v4.1-flash`, 33,087 ms; mail-1 convert `done`, describe
`failed section_map_invalid` in 94,305 ms, finished 11:24:36 as CHECK.md says, and its note digest equals the convert
step's (base kept); doc-2 convert `failed pandoc_not_configured`; the three source digests equal the inbox files; the screens show
Enriching/Queued, then Ready / Not read / Not enriched, and the book-2 note panel with front matter. `models.toml` holds the job
`enrich_text` with reasoning off. Not confirmable: the service log is gone, so the 11:24:17 `chapter_references attempt=1` rejection, the
`attempt=2` request and the `required_evidence attempt=2` rejection, the `request_params=2` line and "no synthesis rejection" for
book-2 rest on CHECK.md alone; only the 19 s gap inside the 94 s fits them. The note column of the store does not hash to `note_sha256`
(it is a different representation, 11,873 bytes against `note_bytes` 9,765), so the note digests were compared only through the event feed.
This check shows the retry on the web app path for one item; it is not an AC-6 measurement.

