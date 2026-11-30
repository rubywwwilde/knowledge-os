# Describe a two-hour recording within the Enrich budget (T-080)

**RUN 2026-11-30** by an independent Verifier (Sonnet) on the uncommitted change over base `2e01b19`, through the real host
(three isolated stands started from `.claude/launch.json` entries `kos-speech-budget-long`, `-long2` and `-voice`), the
module's own service, installed Chrome and the exported notes. Invented recordings only. `RUN_DIR` stands for the
acceptance folder outside the repository; `STAND` for a stand's data folder. No prompt, transcript or note text is kept here.

## Procedure (repeatable)

1. **Observer loader.** Outside the repository write `LOADER/sitecustomize.py`: `import os`; only when
   `SPEECH_ACCEPTANCE_AUDIT` is set, `from speech_egress_audit import install; install()`. Each stand puts `LOADER` and
   `apps/mdfy-pipeline/scenarios` on `PYTHONPATH`, sets `SPEECH_ACCEPTANCE_AUDIT=STAND/audit-report/report.json`, restricted
   mode on the one recording, the text role and speech recipient `gpt-6-luna`, `MEMORY_OS_WHISPER_GPU=1`.
2. **Put the recording in as a user does.** Start the stand with the preview tools, open the app in Chrome (Playwright from
   `apps/web`, `channel: "chrome"`, a new profile), choose type "folder", "Add folder", type the path of `STAND/watched`,
   "Watch", then copy the recording into that folder. Listen for `pageerror` and console errors; screenshot each step.
3. **Read.** `STAND/data/mdfy-pipeline/door.sqlite3` read-only (`mode=ro`: `items`, `events`), the stand's `server.log`
   (host and service trace lines), the observer's `report.json`, the host's `GET /notes/sha256:<digest>`, and the app.
4. **Checks.** From `apps/mdfy-pipeline`:
   `uv run --locked python -B scenarios/check_speech_guide.py ac2 NOTE ORACLE long-reading --show-text`, `ac3 NOTE ORACLE long-reading`,
   `ac4 NOTE --base BASE`, `logcounts NOTE LOG --epoch 0`. NOTE is the SQLite `note` JSON's `markdown`; BASE is the frozen base.
5. **Expected digests.** In a detached checkout of the change, and in one of `2e01b19`, assemble the review system prompt as
   dispatched (`PROMPT` or `ROW_PROMPT`, `AGREEMENT_REVIEW` in the agreement pass, `SpeechBrief.review_prompt`, the review retry
   and its hint, then `_SPEECH_BASE` because the review prompt holds the action rule) and the schema as canonical JSON, for the
   run's B. Compare with every review record of the observer. Remove both checkouts.
6. **Cold restart.** Stop the stand with the preview tools, start it again, open Chrome on the same profile: the Processing
   column must read Ready, and the Note panel and `/notes/` must hold the note whose digest SQLite holds.
7. **Failed call (AC-3).** In the voice stand's folder place the synthetic `.ogg` that is not allowlisted; reconstruct its
   conversion and its skipped description from the log alone, then compare with the app and SQLite.

## Results

### AC-1 · accepted (both descriptions)

Long reading `8cf974b2…0b918b09` (1:53:24.532). Run 1 on stand `-long`, run 2 on the fresh stand `-long2` (spec's alternative
for the second description); the two stands converted and described at the same time. Both bases equal the frozen base
`9fadcb33…72d2573`; transcript `e271823b…` and timeline `80e00d4c…` equal the provenance and the notes' headers.

| | Run 1 | Run 2 |
|---|---|---|
| Describe, unit start to commit (`RESULT_COMMITTED ms`) | 703.7 s | 732.0 s |
| Outcome | done, `described`, `gpt-6-luna`, guide version 3 | same |
| Calls (limit 128) | 21: 13 discovery, 1 final, 7 review, 0 intermediate/editorial/agreement | same split |
| Seconds: discovery / synthesis (estimate) / source review | 555 / 35 / 113 | 549 / 30 / 153 |
| Review windows, second attempts | 7, 0 | 7, 0 |
| Rejections (all checks, so `quote_not_found` and `quote_ambiguous`), subdivisions, withheld | 0, 0, 0 | 0, 0, 0 |
| `reviewed_bytes` / `eligible_bytes` / B (guide) / recognition bytes | 166,939 for all four | 166,939 for all four |
| `editorial` | 0 | 0 |
| Note Markdown digest, host = service/SQLite = export | `a839b448…2fae6fdc`, 481,766 bytes, all equal | `a9ed6957…b3205091`, 480,049 bytes, all equal |
| Observer | 21 dispatches = 21 `SECTION_MODEL_REQUEST` (characters equal one to one), 0 refused, `tiled` 1 | same |
| Review records | 7 of 7 `quote_form: selector`, kinds, caps 12 and 24, actor rule yes | same |
| Digests vs expected | system `beaeced8…56e7ae` (first attempt, no agreement), schema `1ae264b8…97832146`, 7 of 7 equal | same, 7 of 7 |
| Cold restart, Chrome | Processing **Ready**; Note panel opened; `/notes/` digest equals SQLite's; no new model request or commit after restart; no page error beyond a 404 for the favicon | same |

Expected digests with the full set for B = 166,939 (first attempt: agreement off `beaeced8…`, on `646046ff…`; second-attempt
variants for the hints none, output limit, actor and due) are in `RUN_DIR/expected/long-change.json`; no second attempt
occurred. Zero recognition events in the description epoch is not applicable here: both descriptions followed the conversion
in epoch 0 (the describe-only reprocess was not used).

### AC-2 · accepted

`ac3`, `ac4` and `logcounts` pass on both exports (238 and 189 spans resolve; counts of the log equal the export; rows within
caps). Forbidden list: none found in either (the coil caveat is kept as a warning, the raised float is said not to prove the
gate open, no testing procedure is an action, rows are by theme, 8 Contents rows). Gold topics `theme1`…`theme5` and `final`
pass in both. `check_speech_guide.py ac2` exits 1 on run 1 only because the reported-only `topic:coil` fails there.

Reported, not deciding:

| | Run 1 | Run 2 |
|---|---|---|
| `topic:coil` | fail (`t1` reaches `open`, `t7` reaches `return`) | pass (`t1` reaches both) |
| `zero_outcomes`, `zero_typed_brief` | pass, pass (outcomes 0, typed Brief 0) | pass, pass |
| `open` in fragment, `return` in, `final` in | `f1`; `f39`–`f40`; `f40`–`f41` | `f1`; `f19`–`f20`; `f20`–`f21` |
| Draft chapter in the first review request citing both | no (`c1` `f1`; `c6` `f37`–`f39`; `c7` `f40`) | `c1` cites `f1` and `f20` (not `f19`) |
| Review edits of chapters citing either fragment | window 7 replaced `c6` (rows 222, 232); `c1`, `c7` untouched | window 1 extended `c1` (row 1); window 6 extended `c3`, `c7`; window 7 replaced `c3`, `c7` |
| `return` and `final` in one review row | yes (row 241 holds both) | yes (row 236) |
| Kinds in `TEXT_SYNTHESIS_VALIDATED`; `outcomes` edits | goal/action/proposal/open_question all 0; 0 in every window | same |
| Contents rows repeating a keyword label | 2 | 2 |
| Published keywords with an escaped character followed by a space | 7 of 33 (host accepted: part 2 ran live) | 6 of 23 |
| `tiled` | 1 | 1 |

The coil verdict differs between two runs of the same change and model: the split is stochastic, not fixed by this change.

### AC-3 · accepted

Voice message `109bf426…80c1d59`, stand `-voice`: conversion done; description done, `described`, 3 calls (1 discovery, 1 final,
1 review), 32.4 s; B = 327 (guide, review complete and recognition all 327). Note `7af1238e…2292e440` equal in host, SQLite
and `/notes/`; header transcript `d8f53fc7…` and timeline `76591a7d…` equal the provenance. `ac2 voice`: `max_brief`,
`max_contents`, `one_timecode_per_row` pass; the other verdicts (kinds, coverage, actors) pass or are for judgement;
`ac3 voice` passes. Observer: 3 dispatches, 0 refused; the review record has `quote_form: copied`, schema `06c0d082…05f99e`
and system `023edaa7…73e083e`, equal to the expected digests assembled from `2e01b19` (and, as a cross-check, from the
change: identical). Native tests: pytest below, with `tests/test_speech_native_unchanged.py` unedited (not in `git status`).

**Failed call.** The synthetic `.ogg` (`97a79b9c…a5847`, not allowlisted), same folder. Log alone: source checked, queued,
converted (`SPEECH_RECOGNITION_COMPLETED` 7 segments), `RESULT_COMMITTED step=convert done`; `START_COMMITTED step=describe`,
`SPEECH_DESCRIPTION_SKIPPED reason=speech_text_not_authorized`, `RESULT_COMMITTED step=describe outcome=skipped ms=0`; no
`SECTION_MODEL_REQUEST`, no new observer record (still 3). SQLite: convert done, describe `skipped`
`speech_text_not_authorized`, base note digest `f0f67fd9…`, no guide version, no previous note rewritten; host `/notes/` state
`ready_base`, same digest; Chrome shows **Not enriched** and the base note. All agree.

### AC-4, AC-5 · accepted

- `uv run --locked pytest -q -p no:cacheprovider`: 2,863 passed, 2 skipped, 1 deselected, exit 0.
- `pnpm check`: exit 0. `pnpm test`: lake 131, web 124, server 513, all passed. A first run, made while a stand and the
  module's tests ran on the same machine, failed 9 server tests in `PipelineProcess.test.ts` (timing and environment-sync
  tests) and `PipelineQueue.test.ts`; none touches this change. The rerun on an idle machine passed.
- AC-4: `tests/test_speech_row_selectors.py` states the boundary as the literal 60,000 / 60,001 with multibyte text, the
  schema and instruction as the criterion words them (native prompt minus the two replaced spans, inserted sentences, nine
  absent, two kept, order of parts), the retry and hints, `@row` resolution at 800 characters, `unknown_row` and
  `invalid_local_concept`, subdivision and withholding, short-speech digests of `2e01b19`. It checks what the criterion says.
- AC-5: shared fixture `tests/fixtures/speech_v3/keywords_escaped.md` read by the module's writer, reader and by
  `PipelineSpeech.test.ts`; mutations `&#044;`, `&#x2c;`, empty keyword, separator without a space are refused by both
  (`media_timeline_invalid`, `invalid_speech_timeline`). Live, 13 published keywords with an escape before a space were
  accepted by the host. The `MEDIA_BOUNDARY_FAILED` trace for a refused note is covered by tests, not exercised live (zero such events).

## Findings and deviations

- The service's item, log and feed were read from SQLite (`items`, `events`) and the host and service trace in `server.log`,
  and the host through `GET /notes/` and Chrome; `PipelineView` has no HTTP route and its token is per process, so it was not called.
- The second description used a fresh stand, not a describe-only reprocess.
- Two stands ran at once, so discovery latency may be higher than a solo run (candidate: 350 s discovery, 499.7 s total).
- `ac4` for the voice message was not run: its conversion note is not kept after the description commits.
