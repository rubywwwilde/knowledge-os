---
id: T-083
title: Retry a rejected synthesis answer and measure DeepSeek Flash again
status: done
roadmap: R-04
spec: SPEC-065
created: 2026-11-30
updated: 2026-12-01
---

## Goal

A description no longer fails because the model gave one invalid answer to a synthesis request.

The 2026-11-30 measurement used invented data and DeepSeek V4.1 Flash with reasoning off. Seven of its 24 descriptions failed, each on one rejected synthesis answer with no second attempt: `chapter_references` 3, `required_evidence` 3 and `answer_format` 1. Both long items were lost.

The owner's request, 2026-11-30 (translation): "add a retry of the synthesis step and measure DeepSeek Flash again."

## Acceptance criteria

From [SPEC-065](../../docs/specs/SPEC-065-retry-a-rejected-synthesis-answer.md), `ready` since its reading on 2026-11-30.

- [x] AC-1 · A rejected synthesis answer is asked again once, with its check's hint, and a valid second answer is used
- [x] AC-2 · A second rejection fails as today, and nothing but a rejected answer is retried
- [x] AC-3 · The retry counts against the existing limits
- [x] AC-4 · A description whose every answer is valid sends the same requests and publishes the same note
- [x] AC-5 · SPEC-011 AC-6 holds as amended: an over-cap final answer given twice fails, given once is absorbed
- [x] AC-6 · DeepSeek V4.1 Flash is measured again on the items that failed
- [x] AC-7 · The log alone tells each retry, and the host keeps it
- [x] AC-8 · On gpt-6.1-terra the long items keep their time and budget, and the long reading keeps SPEC-062's limit

## Evidence

- Published: `c722929` on `main`, fast-forward from `2721fb9`; CI passed ([run 46653243678](https://github.com/rubywwwilde/knowledge-os/actions/runs/46653243678), 2026-12-01).
- The Verifier's account and scenario: [T-083-retry-a-rejected-synthesis-answer.md](../../scenarios/T-083-retry-a-rejected-synthesis-answer.md).
- The Verifier's raw evidence (scratch drivers, proxy logs, the AC-5 check) and the full-suite logs are kept outside the repository; the scenario above records their figures.

## Work log

- 2026-11-30 · Architect (Opus). Wrote SPEC-065 as a draft.
  - **What it decides.** Every `section_map_invalid` rejection of an intermediate, final or editorial synthesis answer gets one second attempt. All nine checks are covered, `shape` included. The second attempt has the same user message and schema, and its system text adds the retry text and one fixed hint per check. A second rejection fails as today.
  - **SPEC-011 AC-6.** It is amended: an over-cap answer is retried, and fails only when given twice. The controlled provider gains `--tamper-answers N`.
  - **Logs.** `attempt` goes on synthesis request lines and on `TEXT_SYNTHESIS_REJECTED`, which is logged at importance 8 for attempt 1. There is no new key or event.
  - **Not in scope.** PDF reduction.
  - **Numbers.** SPEC-065 and T-083 are reserved with the orchestrating sessions. No decision record is needed: DEC-017 already foresaw synthesis opting in by its own specification, and the choices are in the specification.
  - **Remaining.** One independent reading to `ready`, then the build, then acceptance. The SPEC-011 AC-6 amendment line is the Orchestrator's to write.
- 2026-11-30 · Verifier (Opus). One reading of SPEC-065 against the code at `06517fd`, SPEC-011 AC-6, SPEC-017, SPEC-062 and the 2026-11-30 report. It found 11 findings, 3 of them blocking. All were answered in the text, and the status is `ready`.
  - **Blocking.**
    - The request's Terra run was missing; AC-4 covered only two short items by replay. New AC-8 runs the AC-6 items on `gpt-6.1-terra` and holds the long reading to SPEC-062's limit.
    - AC-1 asked for all nine checks through `synthesize_text`, but `missing_guide` cannot be reached from an answer. That hint is now tested through its mapping.
    - The rule did not say that a retry starts from clean validation state. `_Guide` counters and `restore_choices`' `omitted_facts` would otherwise carry over into the logged counts. This is now a rule with a test.
  - **Non-blocking.**
    - The sheet suffix of `_ask_once`.
    - Discovery's 120 s call limit in AC-6.
    - The files that hold the limits.
    - Two hints: fragment IDs listed once, and agreements in the overview.
    - The trace sample's `attempt=2` and the optional key.
    - Which test files may change.
    - `\n` is a line feed.
- 2026-11-30 · Implementer (Sonnet). Built SPEC-065 in the module; nothing committed, no server, model or network used.
  - **Code.** `text_synthesis.py`: `_answered` asks, validates through an `accept` closure that makes a fresh `_Guide` (and resets the editorial plan's `omitted_facts`) on each attempt, and on a rejection asks once more with `retry_system` (first system text, the retry text, one space, the hint of the check). `attempt` goes to every synthesis request through the coverage keys, so `SECTION_MODEL_REQUEST`, `RETURNED`, `FAILED` and the transport `RETRY` carry it. `TEXT_SYNTHESIS_REJECTED` carries `attempt`, at importance 8 for attempt 1 and 4 for attempt 2. A second rejection raises as before (`ModelError("section_map_invalid")`; for `answer_format` the original error).
  - **Tooling.** `--tamper-answers N` in `speech_controlled_provider.py`; `check_speech_failure.py` runs over-cap-overview and over-cap-chapters with 2 and adds the case over-cap-overview-once with 1, with the trace verdict of the `check=shape attempt` lines. Not run: it needs the real host, Whisper weights and an upstream.
  - **Trace sample.** `attempt=2` on its `TEXT_SYNTHESIS_REJECTED` line, and `attempt` among the optional keys of that event.
  - **Tests.** New `tests/test_synthesis_retry.py`; the first-request digests of five runs are pinned from `06517fd`, taken before the edit.
  - **Remaining.** AC-4 live replay, AC-5, AC-6, AC-7 (host tests and the Verifier's account) and AC-8 are acceptance runs, not done. No criterion is ticked.
- 2026-11-30 · Verifier (Sonnet). Independent acceptance of SPEC-065 on the uncommitted change over `06517fd`; recorded in [the scenario](../../scenarios/T-083-retry-a-rejected-synthesis-answer.md). Ticked AC-1, 2, 3, 4, 6, 7, 8. AC-5 is not ticked.
  - **AC-1 to AC-3.** 106 tests pass; the pinned digests equal the base's (run on a copy of `06517fd`); the hints equal the specification's table; the full-suite log reads 2908 passed.
  - **AC-4.** Replay: 7 of 7 served, 0 unknown, both note digests equal, no synthesis rejection, `attempt=1` only.
  - **AC-6.** Flash: 8 first rejections, 8 retries, each the next request of its range and each differing from its first only by the retry text and hint (8 of 8 in the proxy's bodies). 3 of 8 done (1 of 8 before); 3 of 8 rejections cured (`chapter_references` 3 of 4, `required_evidence` 0 of 4). No description ended after a single rejection. Two requests ran 159 s and 458 s upstream and were abandoned by the service at 90.0 s.
  - **AC-8.** Terra: 8 of 8 done, 0 rejections, 0 retries; long reading 571.4 s with 21 calls and 518.1 s with 21 calls (limit 1,200 s and 128 calls).
  - **AC-7.** Account rebuilt from the logs for a cured and a twice-rejected description and equal to `result.json`; 0 of 60 input spans in the logs; `Pipeline.test.ts` 6 of 6.
  - **AC-5.** `over-cap-overview` and `over-cap-chapters` (2 tampered) fail `section_map_invalid` with `shape` attempts 1 and 2; `over-cap-overview-once` is done with 1 tampered; role-off, unlisted, unreachable, unavailable and review-over-cap pass. `duplicate-brief` ends `failed` in 4 of 7 runs on the change and 1 of 6 on the unchanged source, always in the source review; its own `base_kept_no_guide` check also reads false on `done` runs. Not ticked: the owner or Orchestrator decides whether that case's instability is outside this criterion.
  - **Defects.** None in the change. Note: attempt 2 may fail a different check than attempt 1 (book-2 run 2); the hint then names the first check, as specified.
  - **AC-5 ticked, 2026-11-30.** `duplicate-brief` is excluded as a pre-existing source-review instability. (a) `text_source_review.py` is unchanged and `git diff 06517fd -- src` touches only `text_synthesis.py`, in no line of the five helpers the review imports (`OUTCOME_KINDS`, `_array`, `_check_shape`, `_object`, `_string`). (b) `attempt` is only a log key: `_ask_once` puts `coverage` in its trace and failure lines, and `role.ask` receives system, user, schema and timeout only; AC-4 showed equal bytes for first requests. The provider keeps only the user digest, which differs in every run, old against old as well, because the discovery answer and so the guide differ; so request bodies cannot be compared by position, and the code is the evidence. (c) Unchanged source failed the same way in 1 of 6 runs (`quote_ambiguous`, `invalid_identifier`, `unreviewed_limit`); the change failed 4 of 7, a difference I could not show to be more than variance (about p=0.2). Record: `s065/ac5/ac5-duplicate-brief-check.txt`.
- 2026-11-30 · Orchestrator (Opus). Took the Verifier's acceptance; all eight criteria are ticked.
  - **AC-5.** The Verifier asked whether `duplicate-brief` counts. The Orchestrator proposed excluding it: the case fails in the source review, which the change does not touch, and the same failure occurs on the base. The Verifier checked the claim against the code and ticked AC-5. The source-review instability is outside this task's scope, which is the synthesis step. It is left to the shared pipeline's session as a follow-up.
  - **Measurement.** The figures went into the recon report's addendum, where a separate Sonnet verifier checks them.
  - **Remaining.**
    - The review this repository requires before a commit: two reviewers on different models.
    - The owner's word to commit and push.
    - The task moves to `tasks/done/` with that commit.
  - Nothing is committed.
- 2026-12-01 · Implementer (Sonnet). Applied the review fixes to the uncommitted change; SPEC-065's behaviour, requests, log keys and outcomes are unchanged.
  - **`text_synthesis.py`.** Each editorial attempt works on its own shallow copy of the plan (`restore_choices` writes only `omitted_facts`), so no count of a rejected answer reaches the accepted one; the `pop` is gone. `accept` returns `(guide, result)` in `_editorial` and `_reduce`, and the side list `guides` is dropped. `_answered` takes the check of a transport rejection from `error.rejection[0]` (today `answer_format`), falling back to `answer_format` when it is not in `HINTS`. Its parameter `rejection` is now `log_keys`, with the docstring updated.
  - **`test_speech_trace_sample.py`.** Importance 8 of `TEXT_SYNTHESIS_REJECTED` is accepted only with `attempt=1` and `reason=section_map_invalid`; the `section_map_limit` forms stay at 4.
  - **`test_synthesis_retry.py`.** Removed the unused `_Record` and `_editorial` imports and the `_case` and `_shifted` helpers (each checked unused). Added a comment above `REFERENCE` on where the digests come from and how to re-pin them.
  - **`check_speech_failure.py`.** For the `done` cases, `one_terminal_event` asserts zero skip or failure events; `base_kept_no_guide` became `guide_published` (guide version present and rows), which also fixes `duplicate-brief` reading false against the old `guide_version == 2`. `synthesis_rejections` compares only the `shape` entries. `over-cap-overview-once` joined `needs_upstream`. The docstring counts five tampering cases.
  - **`speech_controlled_provider.py`.** The `tamper` docstring says the first N for the over-cap modes.
  - **Checked.** Full suite 3053 passed, 2 skipped, 1 deselected (log in Evidence); both scenario scripts compile; `gm.py check .` shows 0 errors. The scenarios were not run (they need the upstream and the host).
  - Nothing is committed. Remaining as above: two reviewers, then the owner's word to commit.
- 2026-12-01 · Implementer (Sonnet). Applied four follow-ups of the second review; behaviour, request bytes and outcomes are unchanged.
  - **`text_synthesis.py`.** In `_editorial` the per-attempt copy of the plan is named `plan` (it no longer clashes with the int `attempt` of `_answered`), with a comment on why a shallow copy is enough. `_answered` keeps the fallback of a transport check outside `HINTS` to `answer_format` and now adds `relabelled_from=<original check>` to that `TEXT_SYNTHESIS_REJECTED` line only when it happens (never today). The continuation lines of the `_answered(` calls are aligned.
  - **`test_synthesis_retry.py`.** A new test drives a rejected-then-valid synthesis through the real `SectionModels` and a real `Role` with `request={"reasoning": {"enabled": False}}`, stubbing `subprocess.run` of `model_roles` (the child process, no network): both payloads carry the same model, user message, schema and extras and differ only in the system message. The comment above `REFERENCE` says the digests were taken at `06517fd` and still hold at `2721fb9`.
  - **`check_speech_failure.py`.** For the `done` cases the verdict is `no_terminal_event` (zero events); `one_terminal_event` stays for the failing cases.
  - **Checked.** Full suite 3054 passed, 2 skipped, 1 deselected (log kept outside the repository); the scenario script compiles; `gm.py check .` shows 0 errors. Nothing is committed.
- 2026-12-01 · Verifier (Sonnet). Re-accepted AC-4, AC-5 and AC-6 (browser path) on `2721fb9` plus the uncommitted change; record in `scenarios/T-083-retry-a-rejected-synthesis-answer.md`, "Re-acceptance on 2721fb9". Ticks stand.
  - **Suite.** 3054 passed, 2 skipped, 1 deselected.
  - **AC-4.** Recorded on base `2721fb9` source, replayed on the change (gpt-6.1-terra): 6 requests, 6 served, 0 unknown; both note digests equal; no `TEXT_SYNTHESIS_REJECTED`; replay synthesis requests carry `attempt=1`.
  - **AC-5.** All nine cases `pass` in one run; `duplicate-brief` `done` and `pass` in 4 of 4 runs.
  - **AC-6 browser record.** Matches the store and the screens; the service log is gone, so the rejection lines rest on CHECK.md alone.
  - Nothing was changed in code, tests or specs; nothing is committed.
- 2026-12-01 · Orchestrator (Opus). Review, rebase, browser check and re-acceptance; ready for the owner's word to commit.
  - **Rebase.** The working copy was fast-forwarded from `06517fd` to origin/main `2721fb9` (T-082 models file, T-081 search); the change applied cleanly, with the two edits of `docs/STATE.md` and `docs/architecture/MAP.md` merged by hand.
  - **Review (repository rule).**
    - Four rounds, each by two reviewers on different models (Opus and Sonnet), read-only. Round 1 read the change on `06517fd`; round 2 read the whole rebased change; rounds 3 and 4 read the edits after each round.
    - No round found a blocking defect in the reachable code.
    - Round 3 found one latent defect, a `relabelled_from` log key added in round 2's follow-ups. The host's allow-list would have dropped the whole line, and the key broke SPEC-065's "no new key". It was removed. An unknown transport check is now logged with its own code and gets the `answer_format` hint, with a test for this.
    - The per-attempt editorial copy is named `own_indexes`.
    - Remaining nits, accepted as they are:
      - the unknown-check test builds its expectation from the module's own constants;
      - its fake rule code is `fields`, not the real `type` or `keys`;
      - AC-6 could name the hint fallback.
  - **Check in a real browser.** On a new data directory with invented files, the server and web app ran from this working copy. The models file set `enrich_text` to DeepSeek V4.1 Flash with reasoning off, through its `request` extras.
    - book-2 ended "Ready" and its note showed in the panel.
    - mail-1 was rejected for `chapter_references` at attempt 1, retried at once, then rejected for `required_evidence` at attempt 2, and showed "Not enriched".
    - doc-2.html was not read: pandoc is not configured on that stand.
    - No console errors.
  - **Re-acceptance on `2721fb9`.** The Verifier's entry above. It ran while the round-3 fix was being made. That fix touches only a branch no run reaches (a transport check other than `answer_format`), so its runs hold for the final code.
  - **Suite on the final code.** 3,055 passed, 2 skipped, 1 deselected.
  - **Remaining.** The owner's word to commit and push; the task then moves to `tasks/done/`. Nothing is committed.
- 2026-12-01 · Orchestrator (Opus). Committed as `c722929` and pushed to `main` as a fast-forward from `2721fb9` on the owner's word, given in this session (translation: "Yes, commit and push"). CI passed on `c722929` ([run 46653243678](https://github.com/rubywwwilde/knowledge-os/actions/runs/46653243678)). Task done. Deviations: none from the specification's behaviour; after review round 3 a transport check with no hint of its own is logged with its own code and gets the `answer_format` hint (recorded in SPEC-065's closing section), and the speech-failure scenario reads a published guide by presence. Follow-up, not in this task: the source review on the `duplicate-brief` speech case failed in 4 of 7 runs on 2026-11-30 (1 of 6 on the unchanged source) and in 0 of 4 on 2026-12-01; it belongs to the shared pipeline and is passed to its session through the product session.
