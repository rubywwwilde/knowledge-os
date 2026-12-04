---
id: T-098
title: The editorial answer keeps what it may and drops what it may not
status: done
roadmap: R-07
spec: SPEC-077
created: 2026-12-03
updated: 2026-12-04
---

## Goal

T-088's AC-4 was re-run on the stand on 2026-12-03, with the invented English 47k text on Terra through OpenRouter. The description failed `section_map_invalid` in synthesis:
- Three level-2 groups passed 29,999 characters and were subdivided.
- Level 3 then sent one editorial plan of about 34 chapters.
- Terra named an ID it had not been offered, twice.
- `text_editorial._candidates` refuses a whole answer for one such ID, so the description ended.

This path is today's, not T-088's. On the bench, 4 of 20 descriptions of the 47k texts took it. In the selection variants, a slip like this came in about 1 answer in 5, and a retry repaired it 2 times out of 4.

After this task, the final editorial answer (text and speech) keeps what is valid and drops what is not:
- an ID that was not offered;
- a repeated ID;
- a foreign concept label or support ID.

Each drop is counted in the log. The answer is refused only when no chapter or overview remains. A description of the owner's kind of text no longer fails on one wrong ID.

The owner's standing rule applies: fix a defect at its root. The design is [SPEC-077](../../docs/specs/SPEC-077-the-editorial-answer-keeps-what-it-may-and-drops-what-it-may-not.md), `ready` after one reading, with its decision DEC-079. Evidence is kept with the T-088 stand on the machine.

## Acceptance criteria

From SPEC-077.

- [x] AC-1 · Each slip is dropped and counted (module tests, no cost)
- [x] AC-2 · Nothing left is refused, once and then for good (module tests, no cost)
- [x] AC-3 · Valid answers are unchanged (module tests, no cost)
- [x] AC-4 · The English 47k text is described on the stand
- [x] AC-5 · The host relays the new lines (module test, no cost)
- [x] AC-6 · Source review drops an unsupported actor or due and accepts the window (module tests, no cost)

## Evidence

Accepted on 2026-12-04 by Verifiers who did not write the change, both Claude Sonnet 5.5: one for the live AC-4 run and one for the criteria that need no model call. Reviews in rounds 7–10 by Claude Opus 5.5 and Claude Sonnet 5.5 all passed. The module suite: 3,365 passed, 2 skipped, 1 deselected; `Pipeline.test.ts` 7 of 7.

- **AC-1: PASS.** `tests/test_text_editorial.py`: 12 kinds of slip, plus all slips at once, omitted facts, the text and speech counts, and no drop line for a valid answer.
- **AC-2: PASS.** `missing_guide` for native text and for speech, `candidate_reused`, the twice-refused case (exactly 2 editorial requests), and an overview citing only an unreviewed agreement.
- **AC-3: PASS.** 200 generated valid answers, with facts and overview kinds, give the same result as a reference copy of the old function.
- **AC-4: PASS.** On 2026-12-04, on Terra through OpenRouter, through the recorder: the English 47k text was described in 410 s.
  - `TEXT_EDITORIAL_DROPPED unknown_candidate outcomes 3` (the failure of the second run, now dropped).
  - `omitted_optional_fields` 2 and 3 in source review (the failure of the third run, now dropped), with 0 review rejections.
  - 14 answers recorded; 0 abandoned, 0 incomplete, 0 upstream errors.
  - A free replay gave a byte-identical note.
  - At most $0.42.
- **AC-5: PASS.** Every key of `TEXT_EDITORIAL_DROPPED` and `omitted_optional_fields` is in the host vocabulary. A test sends the lines through the real logger.
- **AC-6: PASS.** Part 6 cases: actor, due, both, both beside another item, actor beside an unknown row, all supported, and speech. Recorder cases: full answer, close after the finish reason, mid-stream disconnect, no finish reason, error event with codes only, non-200, 200 JSON, partial lines with no key, header, body, address or time, and replay never reading the partial file.

## Work log

- 2026-12-03, Orchestrator: opened after T-088's AC-4 re-run failed. An Architect (Claude Opus 5.5) found the cause, and a separate verifier (Claude Sonnet 5.5) checked the figures: 12 confirmed, 2 corrected. The product level has been asked whether T-088 waits for this task or accepts its own part of AC-4.
- 2026-12-03, Orchestrator: SPEC-077 set `ready` by its Verifier (Claude Opus 5.5) with 2 non-blocking findings. R1: T-088 and this task both edit `text_synthesis.py` in this working copy; T-088 and T-098 land together, and T-096's long route lands after them, on the commit that holds both. R2: AC-4's bar reads "within its logged T". Criteria cut, task active; it is built now in this working copy on top of T-088.
- 2026-12-03, Implementer (Claude Sonnet 5.5): built SPEC-077, model-free. `text_editorial.py`: `resolve_choices` returns `(choices, drops)`; an ID the plan did not offer or that repeats within one list is dropped, and so is what depends only on it (a chapter with no candidate, an overview statement with no citation, a grounded concept with no support); a foreign or repeated concept label, a foreign or repeated support ID, an agreement cited without reviewed quotes and an outcome that needs quotes it lacks are dropped and counted; `candidate_reused` still refuses; `restore_choices` is the same function returning the choices only; `_candidates` is gone. `text_synthesis.py`: `_editorial`'s `accept` logs one `TEXT_EDITORIAL_DROPPED` line per (check, field) with `count`, `level`, `first`, `last`, `attempt` before the guide is validated (so before a `missing_guide` refusal), and `TEXT_SYNTHESIS_VALIDATED` gets `count` only when something was dropped; `_answered` sets `accept.attempt` for that line. Tests: `test_text_editorial.py` (each kind of slip, all at once, text and speech, the refusal after nothing is left, 200 generated valid answers against a reference copy of the old function with no drop, the vocabulary keys), `test_synthesis_retry.py` (a drop-everything answer twice ends `section_map_invalid`; the old refusal cases now expect `missing_guide`), `test_review_withholding.py`. MAP row and SPEC-065 pointer. Deviations: (1) a repeated plain concept label uses the check `concept_repeated`, a repeated support ID `foreign_support` (the spec names no code for them); (2) `count` is added to `TEXT_SYNTHESIS_VALIDATED` only when nonzero, so a valid answer's log is unchanged; (3) the hints of `unknown_candidate`, `concept_repeated` and `outcome_unreviewed` stay in `HINTS`, unsent, as the spec says.
- 2026-12-03, Implementer (Claude Sonnet 5.5): round 7 nits, model-free. A chapter dropped as `no_candidate_left` counts its facts in `omitted_facts`; a repeated support ID is logged `concept_repeated` on field `concept_support` (a code the host vocabulary already holds); the 200-answer generator offers facts and gives overview statements a `kind`, and compares the omitted-fact count too; new cases for `concepts: ["A","A"]`, a repeated support ID and the omitted facts; a drop line goes through the real logger so the `conftest.py` collector sees it; the twice-refused test asserts exactly 2 editorial requests; SPEC-077 "Logs" has the dated line. Deviations: none.
- 2026-12-03, Orchestrator: AC-4 runs as this task's live check: one description of the English 47k text on Terra through OpenRouter, its spend capped in code. It also counts for T-088's AC-4. Reviews of this change passed in rounds 7 and 8 (Claude Opus 5.5 and Claude Sonnet 5.5). The module suite was run independently by the Orchestrator and both reviewers: 3,351 passed, 2 skipped, 1 deselected.
- 2026-12-03, Orchestrator: third AC-4 run (22:33–22:53 UTC, both fixes built, spend capped in code) **failed** `model_budget` at the 1,200 s deadline, in source review.
  - Discovery and synthesis passed: 4 windows; final at level 2 with no editorial drop, so SPEC-077's path was not exercised; the type was decided as `report`.
  - Review took about 16 minutes: 4 rejections (`unsupported_actor`, `unsupported_due`); two subdivisions; one runaway to the answer limit after 482 s, which split as SPEC-072 now says; and the last half window stopped at the deadline.
  - Spend was up to $0.65, under the cap.
  - The next finding goes to the Architect: review's time and answer limit, and a budget that counts review. No further run today.

- 2026-12-03, Implementer (Claude Sonnet 5.5): part 6 and the recorder, model-free. Part 6: `text_source_review._materialize` takes the window's `counts`; an `actor` or `due` that is not literally in its quotes is dropped from the item and counted in `omitted_optional_fields` on `TEXT_SOURCE_REVIEW_VALIDATED` (written only when above 0, so a valid window's line is unchanged), the window is accepted, and every other review check still refuses; speech's row-selector review shares the function. Tests: `test_review_withholding.py` (actor, due, both, both beside another valid item, an unsupported actor beside an unknown row still refused for the row, all supported = today's guide and log), `test_speech_row_selectors.py` (the speech case; the old tests that used an unsupported actor as their scripted rejection now use `output_limit`, and the SHORT digest table lost its two unreachable entries). Recorder (`scenarios/replay_provider.py`, record mode, streamed requests): the upstream is asked to stream and its events are passed to the service as they arrive; once the finish reason has arrived one line is recorded (digest, occurrence, 200, the assembled completion: `id`, `created`, `model`, the message with joined content and refusal, the finish reason), whether or not the client reads on; a client that leaves before the finish reason, an upstream that ends with none, and an error event record nothing, are counted (`abandoned`, `upstream_incomplete`), and the upstream socket is shut down at once; with `--partial PATH` each writes one analysis line (`request_sha256`, `partial`, `attempt`, `ended`, `status`, `content`, `reasoning`, the two lengths and, for an error event, `{status, code, reason: upstream_error_event}` with the code kept only when it looks like a code, never the provider's text, no key, body, header, address or time); a non-200 reply is passed through and recorded as before; the occurrence is counted when a line is recorded, so the request asked again after an abandoned one is occurrence 1; replay is unchanged and never reads the partial file. Tests: `tests/test_replay_provider.py` (full answer, client closing after the finish reason, mid-stream disconnect with the upstream no longer read, no finish reason, error event with a URL and a provider name in its message, a non-code code, 429, no forbidden content in any line, replay with the partial file beside it). No launch entry was added. Deviations: none.
- 2026-12-03, Implementer (Claude Sonnet 5.5): round 9 closes, model-free. Recorder: a 200 reply whose `Content-Type` is not `text/event-stream` is now recorded and passed through as the non-streamed path does (counted `recorded`, not `upstream_incomplete`), with a test that also checks its replay serves it; the recorder docstring says the finish reason can still be recorded after the client has gone, in the short window before a write fails, and that run and replay stay in step. Comments at the two unsupported actor or due retry hints and at the `counts is None` raise say they are kept on purpose and no longer reached in production (SPEC-077 part 6). Replay test: the abandoned stream now has a different digest than the recorded one and replay answers 503 for it, proving it never reads the partial file; the close-after-finish test asserts the `stream_of` replay gives the finish reason. Sonnet 3: left, behaviour unchanged. Deviations: none.
- 2026-12-04, Orchestrator: one AC-4 description of the invented 47k text on Terra through OpenRouter, through the recording proxy (SPEC-077 AC-4), on the code with all fixes, its spend capped in code.
- 2026-12-04, Orchestrator: accepted on the Verifiers' reports and moved to done, together with T-088.
- 2026-12-04, Orchestrator: second pass of the repository's rule on what it holds, before the commit: the owner's consent to runs, spend caps, the names of serving providers and "on the machine" are written in general terms. No criterion, figure of a result, design or status changed.
