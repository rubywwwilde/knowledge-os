---
id: T-080
title: Describe a two-hour recording within the Enrich budget
status: done
roadmap: R-04
spec: SPEC-062
created: 2026-11-30
updated: 2026-11-30
---

## Goal

A long meeting recording, up to about two hours, gets its Brief, Contents and Outcomes from
Enrich inside the existing 1,200-second description limit on the published route. On published
`main` the invented 1:53:24 reading converted in full but its description ended with
`model_budget` after source review used 672.8 s and 31 calls; the note had no summary.

## Acceptance criteria

From [SPEC-062](../../docs/specs/SPEC-062-describe-a-long-recording-within-the-enrich-budget.md).

- [x] AC-1 · The invented two-hour recording gets its guide through the app inside the description limit
- [x] AC-2 · The long guide resolves to its source, keeps review's protections and records what the speech guide task needs
- [x] AC-3 · Short speech and native text keep their requests and still publish
- [x] AC-4 · Long-transcript review accepts only row selectors and still rejects what it rejected
- [x] AC-5 · Both readers accept keywords with escaped punctuation and refuse non-canonical writing

## Evidence

Independent live acceptance, 2026-11-30 (Verifier, Sonnet). Recorded scenario:
[T-080 scenario](../../scenarios/T-080-describe-a-two-hour-recording-within-the-enrich-budget.md); run artifacts are
outside the repository (`RUN_DIR`). Real `gpt-6-luna` requests, real host in Chrome, observer report joined one to one to the log.

- AC-1: two descriptions of the invented 1:53:24 reading (bases equal the frozen base), 703.7 s and 732.0 s of 1,200 s,
  21 calls each (13 discovery, 1 final, 7 review) of 128; 7 review windows, 0 rejections, 0 subdivisions, 0 withheld,
  `editorial` 0; `reviewed_bytes` = `eligible_bytes` = B = recognition bytes = 166,939; observer 21/21 dispatches, 0 refused,
  7/7 review records `selector` with digests equal to the expected ones; note digests `a839b448…` and `a9ed6957…` equal in
  host, SQLite and export; Ready and the same note after a cold restart.
- AC-2: `ac3`, `ac4`, `logcounts` pass on both; forbidden list none; gold topics pass. Reported: `topic:coil` fails in run 1 and
  passes in run 2; `zero_outcomes` and `zero_typed_brief` pass in both; coil and outcome data are in the scenario record.
- AC-3: voice message described in 32.4 s, 3 calls, review record `copied` with system and schema digests equal to those
  assembled from `2e01b19`; the non-allowlisted `.ogg` converted, description skipped `speech_text_not_authorized`, no model
  request, base note kept, reconstructed from the log and equal to SQLite, host and Chrome ("Not enriched").
- AC-4, AC-5: `pytest` 2,863 passed, 2 skipped, 1 deselected; `pnpm check` 0; `pnpm test` lake 131, web 124, server 513
  (a first run under load failed 9 timing tests of `PipelineProcess` and `PipelineQueue`; the idle rerun passed).
- Margins (Orchestrator, read independently from the stands' logs and SQLite): description 703.7 s and 732.0 s are
  59–61 % of the 1,200 s limit; discovery took about 550 s of each (13 calls) against about 350 s in the candidate's
  run, with both long stands running at once. Conversion took 747.8 s and 755.0 s (two recognitions sharing the
  accelerator), 62–63 % of the 1,200 s conversion limit, against 376.0 s alone on 27 November.
- Deviations: second description on a fresh stand; the two stands ran at the same time; the service's item, log and feed were
  read from SQLite and the trace, the host through `/notes/` and Chrome.

## Work log

- 2026-11-30 · Orchestrator (module, Opus). Task created in the working copy
  `formats/speech-budget` cut from `origin/main` `2e01b19`. Inputs copied outside the
  repository: the invented recording (SHA-256 `8cf974b2…0b918b09`, 1:53:24.532), its
  frozen base note (`9fadcb33…72d2573`), the oracle (`cc9b9969…742740f4`) and the
  candidate's checked patch (`ff0b3317…40fdc0d8`). The patch's code hunks apply cleanly
  to `2e01b19`; its record hunks do not, and are not taken. The candidate's working tree
  carries the same code hunks; its other records (spreadsheet tasks, state) are left out.
- 2026-11-30 · Architect (Opus). SPEC-062 drafted: take the candidate's row selectors for
  speech review above 60,000 transcript bytes and the entity-aware keyword reader in both
  production readers; leave out the native "catalog omissions" clause (SPEC-054) and the
  candidate's records; carry the coil split and the stray `goal` outcome to T-012 as
  findings, with the data each run must now record.
- 2026-11-30 · Verifier (Opus; the module's rule puts spec readings on Opus). One reading
  in three rounds: first "not ready" with two blocking findings (the request observer
  was bound to `gpt-6.1-terra` and recorded no digests; the selector prompt rule was not
  checkable) and eight non-blocking ones; the Architect revised; second round left one
  blocking finding (expected review digests could not be computed as written); third
  round found the content ready and only the heading `**Passes when:**` of AC-1 malformed
  for `gm.py`. The Orchestrator corrected that punctuation and set `status: ready` on the
  reader's verdict. `gm.py check` then reports only the T-080 criteria (now listed) and
  `docs/STATE.md`, which this working copy does not edit by the session's brief.
- 2026-11-30 · Implementer (Sonnet). Built SPEC-062 on `formats/speech-budget` (base `2e01b19`), uncommitted.
  Part 1: `text_source_review.py` gets `row_selector_schema()`, `ROW_PROMPT` (native `PROMPT` with the two
  replacements, derived by string replacement and asserted once each), `RETRY` and `ROW_RETRY`, and the new
  actor/due hint on the selector route (no quote hint there); `speech/brief.py` gets `ROW_SELECTOR_BYTES = 60_000`
  and `SpeechBrief.review_row_selectors` (B > 60,000). Native `PROMPT`, `AGREEMENT_REVIEW` and `SCHEMA` are
  unchanged. Part 2: `_keywords` in `guide_wire.py` and `readKeywords` in `PipelineSpeech.ts` split at `; ` outside a
  decimal entity. Observer: `scenarios/speech_egress_audit.py` rewritten per the contract (model binding to the three
  variables, endpoint binding, per-dispatch records with digests, review records, `row_ranges`, `fragment_ranges`,
  `tiled`, rewritten after each dispatch, answer fields read from the transport's stdout). `check_speech_guide.py
  logcounts --epoch` now also selects `SPEECH_GUIDE_VALIDATED` by epoch. MAP line on source review updated.
  Tests: new `tests/test_speech_row_selectors.py` (AC-4: boundary at literal 60,000/60,001 with multibyte text,
  instruction removal-and-compare, order of parts, retry and hints, rejections, subdivision and withholding, short
  speech digests, and an offline observer test); AC-5 in `tests/test_speech_golden_notes.py` and
  `apps/server/src/PipelineSpeech.test.ts` with the new shared fixture
  `tests/fixtures/speech_v3/keywords_escaped.md` (33 escaped characters, each before a space and at a keyword's end).
  Both new keyword tests fail on the old readers (checked). Results: `uv run --locked pytest -q` 2,862 passed,
  2 skipped, 1 deselected (baseline 2,834); `pnpm check` exit 0; `pnpm test` exit 0 (lake 131, web 124, server 513);
  `gm.py check` only the two known `docs/STATE.md` errors. Expected `2e01b19` digests of AC-4's short-speech clause
  come from running the same scripted scenario on a detached checkout of `2e01b19` (scratch, removed after) and
  are the `SHORT` table of the test file; the same scenario on this tree gives identical digests. Not done here:
  live runs, `check_watched_speech.py` model option (optional). Deviations: none. Note: the separator before the
  actor/due hint is a space, like the native hints; the spec does not state it.
- 2026-11-30 · Reviewers, pre-commit, first round (both read only; request in the owner's
  terms, not the Implementer's account). Sonnet: no blocking or should-fix finding; two
  nits (the observer's fail-closed model binding gives no hint; a rare self-repeating row
  gets a blind second attempt on the selector route, as specified); pytest 2,862 passed,
  2 skipped, 1 deselected; `pnpm check` 0 errors; `pnpm test` server 513/513, web 69/69.
  Opus: product code correct (short-speech requests byte-identical to `2e01b19` checked on
  an extracted copy of that commit; `ROW_PROMPT`, retry text, selector schema, boundary
  and both keyword readers as specified); one should-fix in acceptance tooling: the
  observer's `prefix_sha256` cannot equal the first-attempt digest because the speech
  dispatcher appends its suffix after the retry text (`speech/guide.py`), and the test's
  `SHORT` digests are taken before that suffix; two nits (answer identifiers not limited
  to known ID forms; `second_attempt` sees only the review retry). Same test counts; lake
  131/131, web 124/124 and 69 browser tests. Next: the Architect corrects the digest form
  in SPEC-062, a reader checks the changed lines, the Implementer fixes the observer, and
  both reviewers read the delta.
- 2026-11-30 · Architect (Opus) and Verifier (Opus). SPEC-062 corrected after the review:
  the dispatched review prompt ends with the speech dispatcher's suffix; the observer's
  `system_sha256` and the expected digests of AC-1 and AC-3 are in dispatched form;
  `prefix_sha256` removes only the retry span; AC-4's short-speech digests stay at the
  `_ask` level against `2e01b19`; answer identifiers are stored only in the review's ID
  forms; `second_attempt` flags review retries only. Set back to draft, the changed lines
  read against `speech/guide.py`, `text_source_review.py` and the observer, `ready` again.
- 2026-11-30 · Implementer (Sonnet), observer fix after the pre-commit review. `speech_egress_audit.py`:
  `prefix_sha256` is now the dispatched prompt without the retry span (from the retry line feed through the hint,
  ending where `_SPEECH_BASE` begins), suffix kept, so it equals the same pass's first-attempt `system_sha256`;
  `second_attempt` flags review retries only; identifiers from an answer are stored only in the review's forms
  (`r[1-9][0-9]*`, `f[0-9]+`, `[cso][1-9][0-9]*` or `new`, the four edit names), else `?`. The offline observer
  test now feeds dispatched-form prompts (the real review `_ask` prompt plus `_SPEECH_BASE`) for B=5,000 and
  B=60,001, asserts prefix equals the first attempt's digest and that non-ID tokens become `?`; the `SHORT`
  digests are marked as `_ask`-level. Deviations: none.
- 2026-11-30 · Implementer (Sonnet). Observer test gap closed: the offline observer test now uses one-word non-ID
  answer values (edit id "Zeta", cited rows "x1" and "g7") and asserts each is stored as `?` and none occurs
  in the report. Against a scratch copy of the observer with the old rule (any 1-24 of `[A-Za-z0-9_:.-]`) the
  test fails for both routes; on the current observer the file passes (22 passed). Deviations: none.
- 2026-11-30 · Reviewers, pre-commit, second and third rounds (deltas only; product code
  unchanged since the first round, checked by a digest of the source files). Observer
  fix: Opus replayed all 8 scripted rejections on both routes and both passes with the
  dispatcher's suffix (16 cases, 0 mismatches), confirmed the new test fails on the old
  prefix logic, and found that loading the observer through `sitecustomize` causes no
  circular import; one should-fix test gap (the old, looser identifier rule still passed).
  Sonnet: no findings. After the Implementer closed the gap, both confirmed the test fails
  on the old identifier rule and passes on the current observer (22 passed in that file).
  One full-suite run during the live acceptance gave 2 failures in PPTX wall-time asserts
  (`tests/test_pptx_bounds.py`, 5.25 s and 6.72 s against 2 s) on a machine loaded by
  recognition; rerun alone they pass. Recorded as an observation, not caused by this change.
- 2026-11-30 · Verifier (Sonnet), live acceptance of AC-1 to AC-5. All five criteria accepted and ticked; evidence above and in
  the recorded scenario. Two long descriptions finished in 703.7 s and 732.0 s with 21 calls and no rejection. Open for T-012:
  `topic:coil` failed in one of two runs (stochastic), 2 Contents rows per run repeat a keyword label. Not done: the
  describe-only reprocess path (a fresh stand was used) and the live `MEDIA_BOUNDARY_FAILED` trace of a refused note.
  Task left in `tasks/active/` for the Orchestrator to move.
- 2026-11-30 · Orchestrator (module, Opus). Checked the Verifier's decisive figures against
  the stands' logs and SQLite (describe 703.676 s and 731.985 s; 21 requests each; no
  rejection; `done / described`; note digests equal; conversion 747.8 s and 755.0 s;
  discovery 555.3 s and 549.1 s; review 112.8 s and 153.2 s) and corrected the Evidence
  line naming the Verifier's model (Sonnet). All criteria accepted: task moved to
  `tasks/done/`, links updated. Not done here: the commit (owner's word), `docs/STATE.md`
  and `docs/ROADMAP.md` (another session writes them; `gm.py check` reports only that
  `docs/STATE.md` is older than this task's edit). Findings carried on: the coil and
  `goal` checks to T-012 (logged there); discovery is now the largest share of the
  description time (about 550 s of 13 calls), the next limit for denser meetings.
- 2026-11-30 · Orchestrator (module, Opus). The owner approved the commit and the push to
  `main` (the owner's words of 2026-11-30, relayed by the product session and checked
  in its transcript). Before the commit, at the product session's request: `docs/STATE.md`,
  `docs/ROADMAP.md` and two lessons in `docs/LESSONS.md` brought in line with this result;
  the invented edit identifier of the observer test (and of the Implementer's work-log
  entry above) became the neutral token `"Zeta"`, so that the identifier is not a personal
  name; the live-acceptance entry above and the scenario now name the Verifier's model,
  Sonnet, as the Evidence does.
  Live re-check on the tree being committed (a fresh stand, `gpt-6-luna`, the app in a
  browser): the invented voice message `109bf426…` placed in a folder added through the
  app converted and was described `done / described` in 57.5 s with 3 requests
  (discovery, final, review); their system, schema and prefix digests equal those of the
  accepted voice run, 0 refused; the host's outcome digest `771267c9…` equals the stored
  note's; the Note panel shows Brief, Contents and Outcomes. Finding, not caused by this
  change (system prompts and schemas identical, by equal digests): this run wrote the catalog and part of the guide in
  French, though the transcript (`d8f53fc7…`, as accepted) is English and the accepted run
  wrote English. The language of a speech guide is not tied to the transcript's; for T-012.
  Checks on this tree: pytest 2,863 passed, 2 skipped, 1 deselected, and the observer
  test file, edited while that run was going, again alone after the edit (22 passed); `pnpm check` passed;
  `pnpm test` passed (Lake 131, server 513, web 124, browser 69); `gm.py check` 0 errors.
