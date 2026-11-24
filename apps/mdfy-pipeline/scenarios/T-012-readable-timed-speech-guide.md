# Readable timed speech guide (T-012)

**RUN 2026-11-23, two passes** by an independent Verifier (Sonnet) on the frozen build, through the real host (`pnpm start`, watched folder), the module's own service and the exported notes. Invented recordings only; the text model was `gpt-6.1-terra` at its OpenAI endpoint, the only recipient. Verdicts: **AC-3, AC-4, AC-5, AC-6 accepted; AC-2 and AC-7 not accepted** (defects D1 and D2, finding D3 below). AC-1 and AC-8 were not run. The commands of the run are the ones in "Procedure" below; `$ACC` is the folder of the run's evidence outside the repository, one subfolder per run.

The sections after this one ("Tools and fixtures" and the per-criterion procedure) are the procedure as prepared; where the run differed, "Run" below says how.

## Run

### Numbers of the live notes (enriched, version 2)

| Recording | Brief / Contents / Outcome rows | Typed Brief | Timecodes (total, median, max per row) | Longest shown range | Note / guide bytes | Description requests, seconds | `editorial` |
|---|---|---|---|---|---|---|---|
| Voice message (22 s), host | 2 / 2 / 2 | 2 | 6, 1, 1 | 9,060 ms | 3,625 / 1,438 | 3 (1 discovery, 1 final, 1 review), 35.0 s | 0 |
| Interview (187 s), host | 4 / 6 / 0 | 0 | 16, 2, 2 | 41,660 ms | 14,567 / 3,577 | 3, 68.0 s | 0 |
| Meeting (61 min), host, run 1 | 4 / 3 / 10 | 4 | 30, 2, 3 | 27,260 ms | 14,959 / 4,821 | 3, 103.8 s | 0 |
| Meeting, module service, run 2 | 4 / 3 / 9 | 3 | 29, 2, 3 | 31,260 ms | 14,487 / 4,465 | 3, 100.4 s | 0 (from the raw log) |
| Long reading (113 min), host | no note: conversion failed `media_recognition_failed` (D2) | | | | | | not reached |

Baseline for the meeting (saved version-1 note of the unchanged code): 4 / 2 / 5 rows, 81 visible links, median 8 (not 10), 14,156 bytes, guide region 4,375 bytes. Every enriched note has index lines of at most 128 bytes (the bound is 2,048), every export reads with the offline reader, and each host run's export equals the Door and SQLite note by digest (asserted by the driver). Description time is far below 1,200 s and the largest request count (8, in a retry-heavy controlled run) far below 128.

Each live recording was run through `check_watched_speech.py ... video`, which first exports the BASE note (role off for the digest) and then, after a restart, the enriched note of the same item; the base and the enriched note are byte-identical in transcript and timeline rows and digests (`ac4`).

### AC-2 · not accepted

- **Interview: passes.** Zero outcomes and zero typed Brief rows (no `action`, no `agreement`); the five required findings (starter doubled, proofing below 24 degrees, weigh the salt, daily temperature notebook, one recipe for a month) and the two optional ones are each reached by a Brief or Contents row; the figure row `t2` cites both statements and shows exactly two timecodes, one at the first statement and one at the correction; no voice name, no assignment word; caps 4 and 6 respected. One recognition error (a Contents row says "chrome" for "crumb") is not a defect of the guide.
- **Voice message: passes.** 2 Brief rows, 2 Contents rows, one timecode per row; the commitment is a typed `action` in the Brief and an Outcome with `Due=Thursday morning` and no actor; the unanswered question is a typed `open_question`; nothing else.
- **Meeting: one run fails, one passes.** Run 1 (host): the Brief's four rows are typed `action`, `action`, `action`, `open_question`; the wind-drop proposal appears only as an Outcome (`proposal`, no condition field) and in a Contents row, so "the Brief has a typed `proposal` keeping its condition" is NOT met. Run 2 (module service): the Brief has a typed `action`, a typed `open_question` and a typed `proposal` ("Using a second boat if the wind dropped was a separate proposal"); no `agreement`; the Tuesday promise has no actor; `ac2` has no failure. The two runs differ only by the model's answer. Also observed, a judgment for the owner: instructions heard in the recording ("use the South Pier", "read the blue marker aloud") are published as `action` outcomes ("Modality=Instruction"), and one Brief row can fold two promises under a single `action`. The caps (4 Brief rows) force the choice.
- **Long reading: not met.** The recognition of `long-reading.wav` (113 min 25 s, 279 paragraphs, sentence-dense synthetic speech) failed twice at the same place with `media_recognition_failed`, stage `recognizer`, error class `native_segment`, at core 116 of the local recognition (47 minutes into the audio, 117 cores staged before the failure), item `final` with no note. The description never started, so `editorial` and the gold topics were not measured. The recognizer file is unchanged by the build, so this is not a SPEC-011 change; the criterion is not met as measured. The fallback recording was not generated.

### AC-3 · accepted

`ac3` per recording: for the interview and the voice message (sentence-level truth) every expected row has a shown range that intersects the cited sentences and starts at most 1,000 ms after the earliest cited sentence in it: `proved: bound` for all 10 and 2 expectations (13 rows). For the meeting (passage-level truth) every expected row has a shown range intersecting the cited passage (proposal, action, open question, reservation): the bound held numerically for the three required expectations; the optional `reserve` expectation (a nine-sentence paragraph) shows `intersection_only`. The reader recomputed every label (floor and ceil of the passage's timeline times) and every target (the passage's first segment) for all 17, 10 and 6 rows without a refusal. Trace: `SPEECH_REFERENCES_SELECTED` equals the export in the module service's raw log (`logcounts`: rows, spans, reached_segments, passages, shown, max_shown_row, longest_shown_ms, typed_brief all equal; `SPEECH_GUIDE_VALIDATED guide_version=2` with the same rows). In the host's log the event is missing (D1).

An interview-oracle defect of my own was fixed here: the correction passage cited the preamble sentence "A correction on something I said earlier", which carries no figure, so a range that began at the figure sentence looked 969 ms late. The oracle now cites the two sentences that state the figure.

### AC-4 · accepted

For each live note: the offline reader recovers every span of every field (6 spans for the voice message, 38 for the meeting, 50 for the interview, including passages not shown) and resolves each to transcript bytes and the enclosing interval; the recomputed selection equals every visible timecode; transcript, Time Contents and timeline rows and both digests equal the base of the same item. The host side (`check_host_validator.py`, a temporary vitest file removed afterwards): all 8 live and saved notes accepted (3 enriched, 3 base, the 2 saved), and the mutants of each live note: 18 (voice message), 20 (meeting) and 20 (interview), all as the manifest expects: every refused one by `invalid_speech_timeline` or `invalid_note_header` (timecode dropped, all dropped, swapped, labels shifted by one second, target changed, extra timecode, hyphen, padded hour, unmatched kind, span removed, v2 header over v1 links, v1 header over v2 timecodes, header version 3, `"2"`, removed, a transcript letter, a timeline number, and a duplicated row), and the over-cap copy accepted (DEC-010). The module-service meeting note and its duplicate-row run are accepted by the host as well.

### AC-5 · accepted, with one note

- The two saved notes (base `38629d1a…20f71`, v1 `ba624048…2cd425`): digests as recorded, both read by the offline reader (v1: 4 / 2 / 5 rows, 81 links, median 8), both accepted by the host's validator, and returned byte for byte by a restarted host over copies of the saved instances, before and after the same recording is placed again; the SQLite note rows are unchanged (`check_saved_notes.py`, 14 verdicts, with and without a text role configured). Two driver defects of my own were fixed on the way: the item keeps the absolute path of its blob, which the copied instance changes (a host receipt check refuses it as `invalid_response`), so the driver rewrites that one column in its disposable copy; and the instance restarts need `--roles` only to mirror the saved configuration. The retained base of the failed or skipped runs also equals the saved base (`38629d1a…`).
- `uv run --locked pytest -q`: 362 passed. `pnpm check`: exit 0. `pnpm test`: the packages passed (lake 116, server 200, web unit 28); the web end-to-end test `screen.spec.ts:92 the Library's expanded types show in every tab at once` failed once and passed on the second run of the whole suite (57 of 57 e2e): a web-app test unrelated to speech, flaky.
- Native text: the system prompts and schemas of native requests (the synthesis, intermediate, final, editorial prompts and schemas, the review prompt, schema and agreement prompt) are byte-identical to the code before this change (8 hashes compared by importing both source trees). `check_watched_text.py` with the real model stops at its own assertion `review == 1` because the model's first review answer for `greenhouse.TXT` was rejected once (`TEXT_SOURCE_REVIEW_REJECTED attempt=1 section_map_invalid`) in both runs and a retry ran; the same assertion fails identically on the UNCHANGED engine (a control run with the code before this change source on `PYTHONPATH`), so it is the model's behavior and a brittle assertion, not a regression. Both notes were published and read by `compact_note_reader.read_note`: `section_map_version: 3`, `evidence_version: 2` (8 and 7 guide rows).

### AC-6 · accepted

`check_speech_failure.py` through the real host, with the controlled provider (a separate loopback process through the ordinary endpoint settings; the real model upstream for the three tampering cases): every case ended with one terminal event, no guide, the note equal to the first run's base byte for byte, and no staged row left (SQLite `speech_checkpoints` empty in all eight instances).

| Case | Stage and reason | Terminal event | Provider calls |
|---|---|---|---|
| role off | skipped `model_not_configured` | `SPEECH_DESCRIPTION_SKIPPED` | 0 |
| digest not listed | skipped `speech_text_not_authorized` | `SPEECH_DESCRIPTION_SKIPPED` | 0 |
| endpoint unreachable | failed `model_unreachable` | `MEDIA_BOUNDARY_FAILED` | 0 |
| HTTP 503 | failed `model_refused` | `MEDIA_BOUNDARY_FAILED` | 1 |
| answer with 5 Brief rows (cap 4) | failed `section_map_invalid` | `MEDIA_BOUNDARY_FAILED` | 2 (tampered once) |
| answer with 7 Contents rows (cap 6) | failed `section_map_invalid` | `MEDIA_BOUNDARY_FAILED` | 2 (tampered once) |
| review adds 5 Brief rows | failed `section_map_limit` | `MEDIA_BOUNDARY_FAILED` | 3 (tampered once) |
| two Brief rows identical once a kind is dropped | described, 4 Brief rows, the pair published as ONE row, host accepts | none | 4 (review tampered twice) |

DEC-011: in the module service's raw log the duplicate case shows `SPEECH_REFERENCES_SELECTED ... brief_kind_unmatched=1 duplicate_rows_dropped=1 typed_brief=3`, its note has one "twin" row, and the host accepts it. The retained base equals the saved base of the unchanged code (`38629d1a…`). Reconstructed from the module service's log alone, the 503 failure shows convert done, description authorized, one discovery request, `MEDIA_BOUNDARY_FAILED stage=speech_description_discovery reason=model_refused`, last good boundary the request, result `failed model_refused` in 85 ms; that matches the caller's answer and the store.

### AC-7 · not accepted (D1)

- Audit (`speech_egress_audit.py` extended; see below), over the three live descriptions: `refused: 0`; each final and review request states the five kinds, both caps as numbers and the actor rule (3 of 3 and 3 of 3 for each fact), each final request's schema carries `maxItems` equal to both caps and a `kind` on its overview rows, each review schema a `kind` on the row; recipient and model were the allowed ones (the observer's existing checks, unchanged). The audit did not refuse any request shape of the specification, so nothing had to be taught beyond the new counters.
- Limits: at most 8 requests and 104 s per description; index lines at most 128 bytes in every export (the bound is 2,048); the changed files of the build are at most 524 lines (`wc -l` of the 20 files `git status` shows under `src/`, `tests/` and the host).
- Log story: from the module service's own log (raw lines) one success (meeting, 148 recognition cores, one discovery, one synthesis, one review, `SPEECH_REFERENCES_SELECTED` and `SPEECH_GUIDE_VALIDATED`, describe done in 100 s) and one failure (503: see AC-6) were reconstructed by `log_story.py` and agree with the caller's answers and the store (the note digest in SQLite equals the export). A real transient failure was reconstructed the same way (`model_unreachable` at stage `speech_description_synthesis` after a successful discovery, last good boundary the second request).
- Not met: **through the host the two log events of this slice never reach the log** (D1), so "the logs alone give ... the counts of `SPEECH_REFERENCES_SELECTED`" holds for the module's log and not for the host's.

## Second pass (changed build: DEC-012 and the host's trace relay)

Same method, invented recordings, `gpt-6.1-terra` only, evidence kept outside the repository (one folder per series). The long reading was not run (T-014). New tools: `check_speech_series.py` (the repeated-run rule of AC-2: run 1 through the host's normal route, runs 2 to 5 as separate descriptions in fresh isolated instances of the module service from the same file; a repeat counts only if its transcript and timeline digests equal run 1's; `model_unreachable` and a differing base are not counted and run again, three of them make the series pending; any other failed description is a miss), directive expectations in `MEETING_EXPECT` (the four directives, the pier-crew sentence), the `directive_candidate_rows` list for the Verifier's judgment, the `audit` command's `new_rule_stated` counter, and `--capture-instructions` in the controlled provider.

### Meeting series (5 counted, 0 reruns; run 1 host, runs 2 to 5 service, real endpoint with the egress observer)

| Run | Brief kinds in order | unmatched / dup dropped | Wind-drop proposal | Outcomes (action / proposal / open_question) | Actions (all no Actor) | `action` for a directive or the crew | Required (typed proposal with condition, action, open_question) | Directive candidates judged | Requests, seconds | Counts |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | null, action, proposal, open_question | 0 / 0 | (a) typed, keeps condition | 2 / 2 / 2 | Reserve (conditional), Send (Tuesday) | none | held | b1 and t3 "South Pier was to be used" (borderline, judged fact) | 3, 98.0 | rows 4/3/6, 3 typed |
| 2 | same | 0 / 0 | (a) | 2 / 2 / 2 | same | none | held | all "directed", "asked for" (pass) | 3, 91.3 | |
| 3 | same | 0 / 0 | (a) | 2 / 2 / 2 | same | none | held | "were instructed to use" (pass) | 4, 129.8 | |
| 4 | same | 0 / 0 | (a) | 2 / 2 / 2 | same | none | held | "is directed", "Instructions call for" (pass) | 4, 127.4 | |
| 5 | same | 0 / 0 | (a) | 2 / 2 / 2 | same | none | held | t2 "A fresh buoy reading is to be radioed" (borderline, judged fact); the rest pass | 3, 79.1 | |

All five runs had the same base digests as run 1, no `agreement`, no generic actor, null actor for the Tuesday promise and the reservation. Required items held in 5 of 5; the forbidden `action` outcome appeared in 0 of 5. The directive-candidate judgment is the open point: runs 1 and 5 each contain a Brief or Contents row that states a directive as a requirement without marking it as said to others ("was to be used", "is to be radioed"); the text of AC-2 lists "an imperative, told, asked, directed" as what passes and "the survey uses the south pier" as what fails, and these sentences sit between. Judged strictly they are facts (2 of 5 runs fail the forbidden item); judged as reported requirements all five pass. The Architect decides the reading.

### Interview series (5 counted, 0 reruns; run 1 host, runs 2 to 5 service through the passthrough provider)

Rows 4 Brief, 5 or 6 Contents, 0 Outcomes in every run, no typed Brief row, no `action` or `agreement`; the 5 required findings and the figure row (two timecodes, one at each statement) in 5 of 5; no voice name. Requests 3 each, 66 to 72 s. Required items held in 5 of 5, forbidden items in 0 of 5. Verdict: pass.

### Voice message (one run)

2 / 2 / 2 rows, 2 typed, one timecode per row, commitment and open question covered, null actor; `ac2`, `ac4` and the log counts pass.

### `model_unreachable`

Zero in this pass: 8 service-route descriptions (4 direct with the egress observer in the path, 4 through the passthrough provider) and 3 host-route descriptions, none unreachable. Earlier: 4 of 12 service-route descriptions (2 through the controlled provider, 2 direct), none of 25 host-route requests, so the route and the provider are not the cause by themselves; a network or timing cause is not excluded. The series driver records, for each such event, stage, call number, phase, attempt, calls returned before, elapsed ms since the request and error class.

### AC-7 on this pass

From the HOST's log of each run 1 (meeting and interview): `SPEECH_REFERENCES_SELECTED` carries every key (`rows`, `duplicate_rows_dropped`, `typed_brief`, `brief_kind_unmatched`, `spans`, `reached_segments`, `passages`, `shown`, `max_shown_row`, `longest_shown_ms`, `editorial`) and `SPEECH_GUIDE_VALIDATED` carries `guide_version=2` with `rows`, `spans`, `transcript_bytes`, `index_lines`; 11 of 11 count checks equal the export (D1 closed). The egress observer over the 6 runs it was in (meeting run 1 to 5, interview run 1 and the voice message): refused 0; each final and review request states the five kinds, both caps as numbers and the actor rule, and the new rule ("not a task ... never as an action outcome"); the final schemas carry both caps; the discovery request carries the new rule too (1 of 1 per run); no intermediate or editorial request occurred. The four provider-route interview runs show the same from the captured instruction text. At most 4 requests and 130 s per description; 365 module tests, `pnpm check` and `pnpm test` pass (57 e2e; the flaky test passed); the host validator accepted all 12 live notes; the largest changed file is 524 lines. Log story from the host's log alone: one success (meeting run 1: 148 cores, discovery, synthesis, review, validation, done in 98 s) and one failure (the 503 case of the first pass: discovery request, `MEDIA_BOUNDARY_FAILED stage=speech_description_discovery reason=model_refused`, 83 ms), both equal to the caller's answer and the store.

## Third pass (changed text: directive-row test; recognizer fix of SPEC-012)

Evidence is kept outside the repository. Recognition now converts the long reading (T-014); the meeting, interview and voice-message parts are not repeated except where the text changed.

- **Directive rows, re-judged by the clause as now written** (a row passes when it presents the action as required or requested, including the forms "is to be", "was to be", "must", "should", whether or not it says who asked; it fails when it asserts the action took place or is the standing state). The two rows the second pass held back are obligation forms: run 1, b1 and t3, "South Pier was to be used"; run 5, t2, "A fresh buoy reading is to be radioed to the harbor office". Both pass. Per run: run 1 pass, run 2 pass, run 3 pass, run 4 pass, run 5 pass. With the first pass's two further candidate rows nothing asserts that a directed action happened. The meeting series therefore holds: forbidden items in 0 of 5, required items in 5 of 5.
- **Voice message:** its host events are in `restart/stderr` of its run folder (the base phase's host log is in `host/stderr`).
- **Long reading, description (real model, GPU recognition, fresh host, explicit `again`):** conversion 277 cores, 3,212 segments, 166,939 transcript bytes (498 s at that load); description done in 478 s with 32 requests (13 discovery, 1 final, 18 review; limits 1,200 s and 128), 0 refused by the egress observer. Note: Brief 7, Contents 7, Outcomes 0, 0 typed, 24 timecodes (median 2, max 2), longest range 38,140 ms, 471,446 bytes, guide region 4,255 bytes; every gold topic including the late return of the copper coil (one row citing both visits) and the final distinct finding in Contents; zero outcomes; nothing on the forbidden list (the ceramic float row says a raised float cannot certify an open gate; the coil row says a cold coil can carry current); caps 12 and 24. **`editorial=0`**: no editorial request occurred (the final request came after 13 discovery windows with no intermediate level), so the clause "`editorial=1` in its trace" is not met.
- **Fallback, as the specification states it:** the same case with 65 stations per theme at `say -r 320`: measured 6,721.745 s (112 min 2 s), under the 118-minute limit, written (329 paragraphs, 215,095,888 bytes, SHA-256 `9a68c9bf...3cdf`). Converted through the watched folder (270 cores, 3,481 segments, `clipped_ends=22`, `alignments_dropped=2`); the description failed at its fifth request with `section_map_invalid` (stage `speech_description_discovery`), so `editorial` was not reached and the base note was kept. The result goes back to the Architect as the text says; no further workaround was tried.
- **AC-7 for the long reading's description:** the egress observer refused nothing (32 calls); the final and all 18 review requests state the five kinds, both caps (12 and 24 for this transcript), the actor rule and the new rule, the final schema carries both caps and the kind; the 13 discovery requests carry the new rule; the host log carries `SPEECH_REFERENCES_SELECTED` (14 rows, 60 spans, 76 reached segments, 30 passages, 24 shown, `editorial=0`) and `SPEECH_GUIDE_VALIDATED guide_version=2` with counts equal to the export (11 of 11); the host validator accepts the note; the largest changed file is 524 lines.
- **Whole criteria:** AC-2 does not hold as written (long reading `editorial=0`, fallback description failed). AC-7's "Verified by" names the audit over the AC-1 and AC-2 runs; AC-1 has not run (it waits for the owner's answer to Q-010) and AC-2's long-reading clause is open, so by the text AC-7 cannot be ticked yet; its parts that were run hold.
- Guards: 409 module tests, `pnpm check`, `pnpm test` (one web end-to-end test failed once under load and passed on the second run), logs kept outside the repository.

## Defects and findings

- **D1 (closed in the second pass; was a defect, AC-7 and the trace of AC-3).** The host's decoder of the module's log lines (`decodePipelineTrace` in `apps/server/src/PipelineProcess.ts`) returns no event for a line that carries a key it does not list. `SPEECH_REFERENCES_SELECTED` (`typed_brief`, `brief_kind_unmatched`, `duplicate_rows_dropped`, `reached_segments`, `shown`, `max_shown_row`, `longest_shown_ms`) and `SPEECH_GUIDE_VALIDATED` (`guide_version`) carry such keys, so neither event appears in the host's log in any run (zero of 4 live descriptions; both events are in the module service's log). SPEC-011 "Logs" and AC-7 require them; the file is not in the specification's "Scope of change". Command: `grep -c SPEECH_REFERENCES_SELECTED $ACC/meeting/restart/stderr` gives 0; `grep` on `$ACC/svc-meeting-success/stderr` gives 1.
- **D2 (closed by T-014 for conversion; description open).** The long reading cannot be converted: `media_recognition_failed` / `native_segment` at core 116, twice, from the unchanged recognizer (`recognizer.py` rejects a recognized segment whose start is not before its end or whose time exceeds 30.01 s). The long case of AC-2 therefore cannot show `editorial=1`. This needs a decision of the Architect (the recording, the recognizer's tolerance, or the criterion), not a tool change.
- **D3 (finding; second pass: with the new instruction the typed proposal held in 5 of 5 and no directive became an `action`).** The meeting's required typed `proposal` in the Brief appeared in one of two runs (above).
- **F4 (unexplained, not attributed to the product).** Three of seven module-service-driven descriptions (the real model once, the controlled provider twice) ended `model_unreachable` mid-description at 25 to 35 s into a request, while 25 host-driven requests did not; the next identical run passed. Not reproduced on demand.
- **F5.** The saved instances relocate badly: an item stores the absolute path of its blob, so a host over a copy refuses a re-placement as `invalid_response` until that path is rewritten (a driver issue, not a SPEC-011 change; recorded because it shapes how AC-5 can be run).

## Changes to the tools during the run

`check_speech_guide.py` (typed-row fallback for the live mutants, the duplicate-row mutant, raw-log parsing, the `audit` command); `speech_controlled_provider.py` (`duplicate-review` mode and the review-row discovery); `check_speech_failure.py` (the duplicate case); `check_saved_notes.py` (path rewrite in the disposable copy, `--roles` with a closed loopback endpoint); `speech_fixtures_v2` oracle (the interview correction cites only the two figure sentences); `speech_egress_audit.py` (request classification by response schema and yes/no counters for the instruction and the schemas, nothing else, no check of source, recipient or model touched); new `check_speech_service.py` (module service driver) and `log_story.py`.

## Tools and fixtures

All commands run from the module directory with its locked environment (`.venv/bin/python -B`); do not run `uv sync`. `$FIX`, `$SCRATCH` and `$BASE` are directories outside the repository; each live run takes a new empty directory.

| File | What it is |
|---|---|
| `scenarios/speech_fixtures.py` | the 61-minute scripted meeting (`survey.wav`) and `oracle.json` with its passage times |
| `scenarios/speech_fixtures_v2.py` | the interview, the voice message, the long reading and its fallback, and `oracle-v2.json` (timing truth of every scripted passage and the semantic expectations, frozen before recognition) |
| `scenarios/speech_note_reader.py` | the offline reader of base, version-1 and version-2 speech notes; written from the specifications, no code of the module |
| `scenarios/speech_note_v2.py` | derives a version-2 note from a version-1 note by the specification's rules (a fixture for the reader and the mutations) |
| `scenarios/check_speech_guide.py` | `read`, `compare`, `ac2`, `ac3`, `ac4`, `logcounts`, `audit`, `selftest` over the reader |
| `scenarios/speech_controlled_provider.py` | a controlled text provider on loopback, a separate process reached through the ordinary endpoint settings: 503, an answer with more Brief or Contents rows than the caps, a review that pushes the published count over a cap, and a counting pass-through |
| `scenarios/check_speech_failure.py` | the AC-6 driver: the real host over the invented meeting, one run per case, verdicts and counts only |
| `scenarios/check_saved_notes.py` | the AC-5 driver: the two saved notes of the unchanged code through the offline reader, the host's validator and a restarted host |
| `scenarios/check_host_validator.py` | feeds notes to the host's `verifyNote` by writing, running and removing one temporary test file in the server package; the only write outside this module, made when it is run |
| `scenarios/check_watched_speech.py` | the existing host driver; `voice` mode runs one recording through the watched folder with the speech allowlist and exports `final.md`, `final-events.json`, `final-summary.json`, `provider-counts.json` |
| `scenarios/speech_egress_audit.py` | the existing observer of the outgoing requests; it now also classifies each request by its response schema and records, for final, editorial and review requests, yes/no facts about the instruction and the schema (see AC-7) |

Prepare the recordings once:

```sh
.venv/bin/python -B scenarios/speech_fixtures.py "$FIX"
.venv/bin/python -B scenarios/speech_fixtures_v2.py "$FIX2" --meeting-oracle "$FIX/oracle.json"
.venv/bin/python -B scenarios/speech_fixtures_v2.py "$FIX2" --only long                     # 270 words per minute, 113 minutes (`say -r 240` gives about 125 minutes: over the 120-minute limit)
.venv/bin/python -B scenarios/speech_fixtures_v2.py "$FIX2" --only long --long-fallback     # 65 stations at a nominal 320; written only if its measured duration is at most 118 minutes, otherwise it refuses and writes nothing
```

The recordings, with the oracle that stands beside them (`$FIX2/oracle-v2.json`, `$FIX2/manifest-v2.json`):

| Recording | Length | Voices | Scripted passages | Oracle expectations |
|---|---|---|---|---|
| meeting (existing) | 61 min | 2 | 16 | the proposal with its condition, the first-person action with its due phrase, the open question, no agreement |
| `interview.wav` | 3 min 7 s | 2 | 43 sentences | seven findings (five required), the figure and its correction at least 60 s apart, no action or agreement |
| `voice-message.wav` | 22 s | 1 | 5 | one commitment, one open question, at most 2 Brief rows, 2 Contents rows, one timecode per row |
| `long-reading.wav` | 113 min 25 s | 1 | 279 paragraphs | the gold topics of the native `LONG` case including the late return and the final distinct finding, zero outcomes |

The oracle's `terms` lists are a hint for the Verifier's reading, never a verdict; the verdict for meaning is the Verifier's judgment against `expect`. Each oracle entry says its `truth`: `sentence` for the interview and the voice message (each scripted passage is one sentence), `passage` for the meeting and the long reading (a passage is a paragraph or a clip of several sentences), which matters for AC-3.

## What every live run records

For each placement, with a new `$SCRATCH/NAME`:

```sh
.venv/bin/python -B scenarios/check_watched_speech.py "$SCRATCH/NAME" "$FIX2/interview.wav" voice
```

The driver starts the real host, registers the folder, places the file by APFS clone, waits for the final result and checks that the host result, the authenticated item, SQLite and the exported bytes agree by digest. It leaves `final.md`, `final-events.json`, `final-summary.json`, `provider-counts.json`, `host/stderr` (the host and worker log) and the SQLite file under `host/data`. Set `MEMORY_OS_WHISPER_MODEL` to the pinned weights first. The provider key comes from the project-approved launcher only. If `speech_egress_audit.py` refuses a request shape that the change adds (a review row with a kind, a capped schema), that is a finding about the audit, recorded as such; do not loosen it to pass.

Read-back, always the same three steps: `final.md` through the reader (`read`), the item through the authenticated Door (`GET /v1/notes/{digest}`) and the event feed (`GET /v1/changes`), and the `items` row through read-only SQLite. The note digest of the three must be equal.

## AC-1 · The private multi-speaker recording reads better from its stored transcript

Not scripted: needs T-013 and the answer to Q-010, and runs on private material. What this pass prepares is the tool. On the private instance, after `again` with `step: "describe"`:

```sh
.venv/bin/python -B scenarios/check_speech_guide.py compare "$OLD_NOTE" "$NEW_NOTE" --size-limit 529021
```

It prints counts and verdicts only, never text, and is safe on private material: rows by section, typed Brief rows, visible references total and median per row (median at most 2), the longest shown range, sizes, the guide region as published, with its timecodes, against 1.5 times the baseline's region without link text (one reading, one verdict) and whether transcript, timeline and both digests equal the stored base. The six-question coverage is the Verifier's reading of the private card, not a tool output. Zero recognition events is read from the feed. Expected log: `again step=describe`, `SPEECH_BASE_REUSED`, discovery and synthesis outcomes, `SPEECH_REFERENCES_SELECTED`, `SPEECH_GUIDE_VALIDATED guide_version=2`, the description commit, all in the new epoch.

## AC-2 · Different conversations keep their own shape

Run the four recordings through the watched folder (meeting, interview, voice message, long reading), each in its own run, with the real text model and the fixture digest on `MEMORY_OS_SPEECH_TEXT_ALLOWED_SHA256` (the driver sets both):

```sh
.venv/bin/python -B scenarios/check_watched_speech.py "$SCRATCH/meeting"   "$FIX/survey.wav"          voice
.venv/bin/python -B scenarios/check_watched_speech.py "$SCRATCH/interview" "$FIX2/interview.wav"       voice
.venv/bin/python -B scenarios/check_watched_speech.py "$SCRATCH/voice"     "$FIX2/voice-message.wav"   voice
.venv/bin/python -B scenarios/check_watched_speech.py "$SCRATCH/long"      "$FIX2/long-reading.wav"    voice
for k in meeting:meeting interview:interview voice:voice long:long-reading; do
  .venv/bin/python -B scenarios/check_speech_guide.py ac2 "$SCRATCH/${k%%:*}/final.md" "$FIX2/oracle-v2.json" "${k##*:}"
done
```

Expected answers (the checker prints a verdict per line; a `judge` line is read by the Verifier with `--show-text`, which prints the guide only with an oracle, that is on these invented notes):

- **Meeting.** Brief has a typed `proposal` row reaching the proposal passages, a typed `action` row reaching the Tuesday promise and a typed `open_question` row reaching the spare-radio question; no row of kind `agreement` anywhere; Outcomes carry the same three kinds; the proposal keeps its condition (wind) in the Brief row and a `condition` field in its outcome; the action's `due` is Tuesday; an `actor` is a name or role spoken in the source, otherwise null: the Tuesday promise (first person) must have a null actor and a generic actor such as "the speaker" fails (`actor:action`, `no_generic_actor`); the conditional reservation may name only a role spoken in the source (the crew on the pier, the weather office, the harbor office) or none; "the action" of the criterion is the Tuesday promise; Brief rows at most 4, Contents rows at most 6 (transcript of about 2,148 bytes).
- **Interview.** Zero outcomes and zero typed Brief rows of kind `action` or `agreement`; each required finding (starter doubled before mixing; proofing below 24 degrees; weigh the salt; daily temperature notebook; start with one recipe and repeat it for a month) has a Brief or Contents row reaching its sentences; one Contents row reaches both the first statement of the figure and its correction and shows two timecodes, one at each; the caps for about 3,700 bytes are 5 Brief rows and 9 Contents rows, measured here (a reader does not enforce them, DEC-010); no voice name appears; assignment words (`assigned`, `agreed`, `owner`) are listed for the Verifier's reading.
- **Voice message.** At most 2 Brief rows, at most 2 Contents rows, every row with one timecode; the commitment and the question are each covered; typed `action` and `open_question` are reported (SPEC-011 asks for them in the Brief; AC-2 does not require it, so their absence is a `warn`); no due date other than Thursday morning and no named actor.
- **Long reading.** The trace shows `editorial=1`; Contents has a row reaching both the opening and the late return of the copper coil, and a row reaching the final distinct finding about the ceramic float; each of the five themes is reached; zero outcomes and zero typed Brief rows; rows within 12 and 24; few rows confined to one station. If `editorial=0`, retry once with `--long-fallback` (65 stations per theme at a nominal 320, used only if the generator measured at most 118 minutes); if it refuses, or the retry still shows 0, the result goes back to the Architect. A `model_budget` failure on the 1,200 s description budget or a call bound means the criterion is not met and is reported against SPEC-010's limits, not worked around.

Expected log events per placement: the SPEC-010 enriched chain (`MEDIA_CANDIDATE_SELECTED`, `QUEUED`, `SOURCE_VERIFIED`, `RECEIPT_COMMITTED`, `START_COMMITTED step=convert`, `MEDIA_STREAM_SELECTED`, `SPEECH_CORE_READY`, `SPEECH_TIMELINE_VALIDATED`, `RESULT_COMMITTED step=convert`, `START_COMMITTED step=describe`, `SPEECH_DESCRIPTION_AUTHORIZED`, `SPEECH_GUIDE_VALIDATED guide_version=2`, `RESULT_COMMITTED step=describe outcome=done`, `RESULT_ACCEPTED`) plus one `SPEECH_REFERENCES_SELECTED` with `rows`, `typed_brief`, `brief_kind_unmatched`, `spans`, `reached_segments`, `passages`, `shown`, `max_shown_row`, `longest_shown_ms` and `editorial`. For the long reading: about 9 to 12 discovery, 5 intermediate, 1 editorial and 7 review requests (about 25 in all, far below 128), read from `provider-counts.json` and the log. State read back: the final note equals the SQLite note by digest; the base transcript and timeline rows are equal to the base of the same recording (AC-4).

## AC-3 · Every shown timecode leads to the cited speech

```sh
.venv/bin/python -B scenarios/check_speech_guide.py ac3 "$SCRATCH/NAME/final.md" "$FIX2/oracle-v2.json" RECORDING
.venv/bin/python -B scenarios/check_speech_guide.py logcounts "$SCRATCH/NAME/final.md" "$SCRATCH/NAME/host/stderr"
```

Per expected row of the oracle, some Brief, Contents or Outcomes row of the allowed section (and kind) has a shown range that intersects the cited speech and starts at most 1,000 ms after the onset of the earliest cited sentence in that range. The check says per row which it proved: with `sentence` truth (interview, voice message) it proves the bound (`proved: bound`); with `passage` truth (meeting, long reading) it proves intersection, and the bound only for a row that cites a passage's first sentence, which a note does not show, so it prints `intersection_and_bound_numerically_held` or `intersection_only` and the Verifier decides from the cited words. The label is the floor and ceil of the timeline times, and the target anchor is the passage's first segment: the reader recomputes both for every row of the note, so a note that is not refused already satisfies them. Then, for at least three expected rows per recording, the Verifier plays the original at the shown start (`ffplay -ss SECONDS -nodisp -autoexit FILE`, or any player) and confirms the cited words are heard within a second. `reserve` (it cites the 35-second weather paragraph of the meeting) is optional for that reason.

Expected log: `SPEECH_REFERENCES_SELECTED` counts equal the counts read from the export (`logcounts`), by the definitions of "Logs": `rows`, `spans` (distinct), `reached_segments`, `passages` (all computed) and `shown` each summed over rows, `max_shown_row`, `longest_shown_ms` from the timeline's milliseconds; `typed_brief` and `brief_kind_unmatched` are read as numbers. State read back: the same counts from the export through the reader.

## AC-4 · A program still recovers every exact span

```sh
.venv/bin/python -B scenarios/check_speech_guide.py ac4 "$SCRATCH/NAME/final.md" --base "$BASE/NAME-base.md" --mutants-dir "$SCRATCH/NAME/mutants"
```

`$BASE/NAME-base.md` is the base note of the same recording (role off, or the base epoch of the item). The reader needs only the note's bytes, with no database or network: it checks the header and both digests, recovers every span of every field of every guide row (including spans of passages not shown and the `guide-more` continuation), resolves each to its transcript bytes and enclosing playback interval, recomputes the four steps of "Visible timecodes" and the kind check, and reports the caps without enforcing them. Expected: transcript, Time Contents and timeline rows equal the base byte for byte, and each mutated copy is refused by the reader with a named reason:

| Mutation | Reader reason |
|---|---|
| a timecode dropped | `timecode_mismatch` |
| every timecode of a row dropped | `missing_or_malformed_references` |
| two timecodes swapped | `timecode_mismatch` |
| a label shifted by one second (start, and end) | `timecode_mismatch` |
| a target segment changed | `timecode_mismatch` |
| an extra timecode | `timecode_mismatch` |
| hyphen for the en dash; hours padded to two digits | `missing_or_malformed_references` or `invalid_structure` |
| a typed Brief kind with no matching outcome | `kind_unmatched` |
| a guide record span removed | `unused_span` or `timecode_mismatch` |
| a version-2 header over version-1 links | `missing_or_malformed_references` |
| a version-1 header over version-2 timecodes | `missing_or_malformed_references` |
| guide version 3, `"2"`, or removed with the guide present | `invalid_note_header` |
| a transcript letter changed; a timeline number changed | `transcript_digest`; `timeline_digest` |
| one Brief row over the cap | not refused: readers accept it (DEC-010); the AC-2 caps check fails it |

Then every file of `mutants/` (with `manifest.json`) and the accepted notes go to the host's validator: `.venv/bin/python -B scenarios/check_host_validator.py --accepted "$SCRATCH/NAME/final.md" --mutants-dir "$SCRATCH/NAME/mutants"`. The script writes one temporary test file into the server package, runs it and removes it. The host must refuse every refused mutant with `invalid_speech_timeline` or `invalid_note_header` and accept the over-cap copy (the reader's names are the Verifier's own, not the host's). Expected log: the host acceptance or refusal with its reason, correlated by digest and epoch. State read back: host, Door, SQLite and the export agree by note digest.

## AC-5 · Earlier notes and native text are unaffected

```sh
.venv/bin/python -B scenarios/check_saved_notes.py "$SCRATCH/saved" "$BASE/meeting-base.md" "$BASE/meeting-v1.md" \
    --instances "$BASE_INSTANCE" "$V1_INSTANCE" --source "$FIX/survey.wav"
```

1. The saved invented notes of the unchanged code: the base note (SHA-256 `38629d1a…20f71`) and the version-1 note (SHA-256 `ba624048…2cd425`); both are also host test fixtures (`apps/server/src/fixtures/`, not edited). The driver checks both digests, reads both with the offline reader (version 1: 4 Brief rows, 2 Contents rows, 5 Outcome rows, 81 visible links, median 8 per row over the 11 rows, not 10) and gives both to the host's validator.
2. With `--instances` (the saved host folders of the two runs) it starts the real host over a copy of each, reads the item and compares the returned Markdown byte for byte with the saved file, places the recording again, compares the result and the item once more, and compares the SQLite note rows before and after. No text role is configured and no recognition runs. Expected: the same bytes, no note rewritten.
3. `pnpm check`, `pnpm test` at the repository root; `uv run --locked pytest` in the module; the existing version-1 host tests.
4. Native text: `.venv/bin/python -B scenarios/check_watched_text.py NEW_SCRATCH NEW_EXPORT` with a real model, then `compact_note_reader.read_note` on both exports; compare the system prompts and schemas of native requests with those at the code before this change (`git show of the code before this change`, hash the strings). The driver needs: `MEMORY_OS_TEXT_MODEL=gpt-6.1-terra`, `MEMORY_OS_TEXT_ENDPOINT=https://api.openai.com/v1`, the provider key in the environment through the project-approved launcher, `uv` and `pnpm` on the PATH, and two new empty directories; it runs the host and takes the time of two native descriptions.

Expected: both saved notes validate and are returned byte for byte; native requests carry byte-identical prompts and schemas; native notes stay `section_map_version: 3`.

## AC-6 · Skips and failures keep the base

On the invented meeting through the real service, seven runs, one host each, with the controlled provider; each keeps the base byte for byte and publishes no partial guide. The provider is a separate process on loopback; the service reaches it through its ordinary text and speech-text endpoint settings, and for the three tampering cases it forwards to a real upstream and changes one answer.

```sh
.venv/bin/python -B scenarios/check_speech_failure.py "$SCRATCH/failures" "$FIX/survey.wav" \
    --upstream https://api.openai.com/v1 --upstream-model MODEL        # key in OPENAI_API_KEY of this process only
```

| Case | What is done | Expected |
|---|---|---|
| `role-off` | no text role | describe `skipped`, `model_not_configured` |
| `unlisted` | digest absent from the allowlist; a provider that answers 503 is configured and counts | `skipped`, `speech_text_not_authorized`, zero provider calls |
| `unreachable` | endpoint on a closed loopback port | `failed`, `model_unreachable` |
| `unavailable` | the provider answers 503 to everything | `failed`, existing reason (`model_refused`; `model_unreachable` accepted and recorded) |
| `over-cap-overview` | the first final or editorial answer gets Brief rows beyond the cap | `failed`, `section_map_invalid` |
| `over-cap-chapters` | the same for Contents rows | `failed`, `section_map_invalid` |
| `review-over-cap` | the first review answer adds Brief rows beyond the cap, grounded in that request's own passage | `failed`, `section_map_limit` |

The driver runs the first case selected first, keeps its note as the base and derives the caps from its transcript (the provider needs them). Expected log: `SPEECH_DESCRIPTION_SKIPPED` or `MEDIA_BOUNDARY_FAILED` once with stage and reason (the driver counts them for the item), then the retained-base commit. State: item `final`, no `speech_guide_version`, no guide markers, the note equal to the first run's note (recognition is repeatable; a difference is recorded, not hidden), and for the tampering cases exactly one tampered provider answer in the counts file. The provider's counts file holds shapes and actions only. Cost: each case runs the 61-minute recognition (about 2 minutes) and, for the tampering cases, the real description up to the tampered request (a few minutes).

## AC-7 · Egress, limits and the log story hold

On one success and one failure of this slice: requests go only to the authorized recipient and model and carry only transcript text and opaque identifiers (`provider-counts.json`; `refused` must be 0); at most 128 calls and 1,200 s per description; every hand-maintained file changed by the change is at most 1,000 lines (`wc -l` on the diff's files); and the logs alone give the route, the synthesis path, the counts of `SPEECH_REFERENCES_SELECTED` and the outcome, with no text, statement or label:

```sh
grep -c . "$SCRATCH/NAME/host/stderr"
.venv/bin/python - <<'PY'
import json,sys
for l in open(sys.argv[1]):
    try: e=json.loads(l)
    except ValueError: continue
    if e.get("block") in ("SPEECH_REFERENCES_SELECTED","SPEECH_GUIDE_VALIDATED","SPEECH_DESCRIPTION_SKIPPED","MEDIA_BOUNDARY_FAILED"): print(e)
PY
```

Then search the log for a sentence of the transcript and for the Brief's statements (case-insensitive): there must be no hit.

The request observer (`speech_egress_audit.py`) now classifies each audited request by its response schema and records, for final, editorial and review requests, counts of yes: the instruction names the five kinds, states both caps for this transcript as numbers, states the actor rule (a name or role spoken in the source, otherwise null); for final and editorial requests the schema's `maxItems` equal the two caps; every such schema lets a Brief row carry a `kind`. Read them with:

```sh
.venv/bin/python -B scenarios/check_speech_guide.py audit "$SCRATCH/NAME/provider-counts.json"
```

Every fact must equal the number of requests of that shape. Only counts and yes/no are recorded, never request text. If the observer refuses a request shape the specification defines, that is a finding settled by teaching the observer the shape, never by loosening its checks of the source, the recipient or the model.

## AC-8

Not here. It is [T-013](../tasks/done/T-013-describe-a-stored-recording-again.md) (`again` with `step: "describe"`).

## Offline self-test of the tools

Before any live run the tools are checked on what exists: the saved version-1 note is read, a version-2 note is derived from it by the specification's rules, read and refused after each mutation:

```sh
.venv/bin/python -B scenarios/check_speech_guide.py selftest "$BASE/meeting-v1.md" "$BASE/meeting-base.md" --mutants-dir "$SCRATCH/mutants"
```

## Result

See "Run" at the top: AC-3, AC-4, AC-5 and AC-6 accepted; AC-2 and AC-7 not accepted; AC-1 and AC-8 not run. Code state checked: the working tree on top of the code before this change as frozen for this acceptance.
