---
id: T-102
title: Enrich on Flash, the next round: the three remaining failure causes and the meeting-type guard
status: active
roadmap: R-06
created: 2026-12-04
updated: 2026-12-04
---

> **Frozen (product decision 351, 2026-12-07).** The task stays as it stood on 2026-12-07; its code was not merged into this branch. Harness Enrich ([SPEC-081](../../docs/specs/SPEC-081-enrich-with-the-harness-and-check-the-note-against-the-source.md)) carries Enrich forward, so no further work is done on this record. It is kept as history; do not build from it.

## Goal

T-099 brought Flash (DeepSeek V4.1 Flash, reasoning off) to 25 of 45 invented files described, against Terra's 45. The 20
failures have three causes: a reading answer cut off at its cap (7), a synthesis answer refused for `required_evidence` or
its shape (7), and a reading map refused (`fragment_count`, `start` order, fragment fields: 6). The owner asked for the next
round (relayed by the product level, translated: "Yes, the next round"; the product level's decision record, "The next round of Enrich on
Flash"). Each cause is removed by a general rule, never by a rule for one model or one file, and Terra's requests stay
byte-identical. Also: on Flash the meeting-type guard let a memo through as `meeting_notes`; that guard must hold for any
model.

## Acceptance criteria

Set by its specification (written by the Architect from the recorded Flash answers, read once by a Verifier). Its
measurement: one run of the 45-file invented set on Flash under a spend cap in code, reported against T-099's 25 of 45.

- [ ] A ready specification, read by a Verifier.
- [ ] Built, two reviews per round, Terra byte-identical.
- [ ] The 45-file measurement on Flash, its figures checked by a separate Verifier, compared file by file with T-099's run.

## Evidence

The 45-file run on Flash (reasoning off), its own stand through the app, cap $1.00 in code, 2026-12-04 21:27–21:54 UTC.
Raw report and its separate verification (Sonnet) beside the task's stand, outside this repository
(`flash-run-report-raw.md`, `flash-run-report-verification.md`); three labels of the raw report are left over from
T-099's script and are corrected here.

- 39 of 45 done, 6 failed, 0 not reached (T-099: 25; Terra: 45). Under 2 KB 28 of 28 (T-099 18); 2 KB or more 9 of 15
  (T-099 5); speech 2 of 2.
- Against T-099: 18 failed→done, 4 done→failed (`gpt-istanbul`, `gpt-teaching-format`, `homelab-journal`,
  `qadam-memo`), 21 done both, 2 failed both.
- The 6 failures: 3 at discovery, a reading answer cut off (`gpt-istanbul`, `homelab-journal`, `qadam-memo`); 3 at
  synthesis, `section_map_invalid` on `shape` (`claude-qadam-dd`, `gpt-teaching-format`, `grok-homelab`). All 2 KB or more.
- Part 1: 13 re-asks of a stopped part, 3 of them stopped again (matched by item and attempt).
- Part 5: `n7-sklad` proposed `note`, decided `note` (Terra: `note`); `sozvon-sanzhar` proposed `meeting_notes` itself
  this time and was decided `meeting_notes` (Terra: `meeting_notes`); `qadam-memo` failed before its type step.
- Spend $0.3416 by the key's own usage; 357 requests, 331 answered, 26 abandoned; 27.3 minutes.

## Work log

- 2026-12-04, orchestrator: created at the owner's word, relayed by the product level. Development uses the recorded Flash
  answers of T-099's runs (no spend); the Architect writes the specification.
- 2026-12-04, orchestrator: the owner's word on SPEC-079 part 5 (relayed by the product level, translated): "Accept the loss of one". On Flash a false meeting is worse than a missed one: the bar there is 0 false meetings, misses allowed; Terra unchanged. To be written into SPEC-079 and DEC-083 by the Architect with the reading's fixes. The 45-file Flash run gets a cap of $1.00 in code. Qwen's language slips are for the choice of the customer's model, not this task.
- 2026-12-04, orchestrator: the account's weekly Claude limit is at 95% (resets 2026-12-06 22:00 UTC). Plan kept to: the reading's fixes, the build, one review round, the 45-file run; Sonnet for routine steps. The owner's language check follows as T-103 (backlog).
- 2026-12-04, Implementer (Claude Sonnet 5.5): built SPEC-079 in the scope files (section_models, text_fragments, section_evidence, synthesis_prune, text_synthesis, text_source_review, description, text_type; scenarios/check_runaway_stops.py; tests; pointer lines in SPEC-017, SPEC-071, SPEC-078; `amended_by` in DEC-071, DEC-080, DEC-081; MAP.md, AGENTS.md). Part 1: a stop of a guarded unit that cannot be split is re-asked once with the `answer_truncated` note and is no answer (at most 2 answers, 2 timeouts, 1 stop). Part 2: a final window answer is put in order and merged (`merged`, `moved`, `ordered`), an over-long summary is cut at a word end (`cut_at_word`). Part 3: a pruned synthesis citation of a fragment with no reference reads `<fragment>:0` (`rule=fragment_passage`). Part 4: an unreviewed single passage whose second answer changes nothing is not withheld at `no_guide_left`. Part 5: reason `meeting_unproposed` (`meeting_refs=0`, `meeting_refs_dropped`); the host vocabulary fixture lists it, the relay needs no change. Offline checks: whole suite 3886 passed, 2 skipped, 2 failed on the first run (two timing tests in files outside the scope, `test_a_complete_answer_survives_a_1_ms_timer_in_300_of_300_calls` and `test_the_decision_on_fifty_mebibytes_is_bounded`; both pass alone, 2 passed); request pins pass (no ALL-CAPS name added); the recorded-stream scenario gives 14 of 14 verdicts (10 splittable windows split with no re-ask, 4 unsplittable parts exactly one re-ask and one stop each); the replays of the T-099 recordings match AC-7 and Terra's requests are byte-identical. The diff is the evidence kept outside the repository. Remains: the Verifier's pass and the 45-file run.
  Deviations: the module's T-099 changes were uncommitted, so the diff baseline is a snapshot of that state taken before the first edit; the scenario's scripted valid re-ask answer was made of distinct short quotes because a repeated quote tripped the repetition guard; `_LIST_FIELDS` and `PASSAGE_LIMIT` were inlined to keep the request pins unchanged.
- 2026-12-04, Implementer (Claude Sonnet 5.5): applied the non-blocking points of review round 1 (Opus N1-N8, Sonnet NB1-NB2) that give a code or test fix. Applied: `_read_fragments.reading` assigns the de-duplicated list only when a reading changed it (N2/NB1: an unoffered ID cited twice now counts 2 drops again); `_reduce` reads into a copy of the evidence, so `available_evidence` counts what the request offered, not the read `:0` (N3); `_merge_into` leaves a blank kept summary blank, so it is refused as blank as the spec's "Still refused" line says (N4); the passage cache is written once after the computation (N7); the last return of `text_type._accept` is wrapped (NB2). Tests (N5): the part-3 test now rejects twice on `required_evidence` so `prune` runs, compared with `passage=None` (fails on the round-1 code); a new test pins `available_evidence`; `test_review_never_materializes_unverified_source_text` asserts the outcome (review complete, no `WITHHELD`); the non-object fragment test uses 3 candidates and asserts `("fragment_fields","answer","type")` plus the order refusal beside a non-object; the extra-key case asserts `("fragment_fields","answer","keys")`; the repaired cases of `test_what_a_window_requires_is_refused_even_on_the_final_answer` assert their kept count and drops; a new test pins a blank kept summary after a merge. Figures corrected (N1): the recorded-stream scenario (`ac3_scenario.out`) shows 7 windows split and 7 parts each re-asked exactly once, not "10 splittable windows split, 4 unsplittable parts". Known limit: AC-3 asks for the 8 stopped part streams, only 7 are recorded in `units-t099-run.json`; `en47k` window 2 part 1 is not recorded, so it is not covered. Not applied: N6 in part (the `_drop_invalid` docstring is corrected; the three MAP.md rows are outside my write scope and are left to the orchestrator); N8 (needs the Architect's rule, the spec is silent). No point changes Terra's requests or an ALL-CAPS constant. The editorial AC-4 pruning stays covered by `test_an_editorial_answer_keeps_its_valid_parts_on_a_second_rejection` (it asserts no `required_evidence` or `fragment_passage` drop); no new test, because `Cite` skips editorial requests. Interdiff: the evidence kept outside the repository. Tests: touched files 703 passed (includes `test_note_header.py`, the Terra request pins, unchanged); whole suite 3890 passed, 2 skipped, 1 deselected (no failures).
  Deviations: N4 is the Architect's choice in the review; I took its first option (the blank kept summary stays blank and is refused). the three MAP.md rows (N6) and N8 left open as stated.
- 2026-12-04, orchestrator: SPEC-079 read (Opus: 6 blocking, all applied by the Architect; status ready). Built by the Implementer; one review round (Opus, Sonnet: 0 blocking), its points applied and that delta reviewed (Sonnet: 0 blocking; one docstring line over length left as is). Suite 3,890 passed; Terra's request pins unchanged. The 45-file Flash run started at about 21:28 UTC on its own stand through the app, cap $1.00 in code (recorder, then server, then child are stopped at the cap).
- 2026-12-04, orchestrator: the 45-file Flash run: 39 of 45 done for $0.3416 (see Evidence), figures confirmed by a separate Verifier. Remaining: a Verifier's acceptance of SPEC-079's criteria, then T-102 is closed; the next failures, all in files of 2 KB or more, are a reading answer cut off after a re-ask (3) and synthesis `shape` (3). Not committed: waits for the owner's word.
