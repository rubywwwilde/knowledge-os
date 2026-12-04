---
id: T-093
title: The meeting claim carries evidence that code checks literally
status: done
roadmap: R-07
spec: SPEC-071
created: 2026-12-03
updated: 2026-12-04
---

## Goal

Build Revision 3 of [SPEC-071](../../docs/specs/SPEC-071-the-document-type-is-decided-by-a-grounded-meeting-claim.md), on top of T-087's accepted change. In Revision 3 the model claims a meeting with structured evidence: the row and words of the gathering, of the people, and of the date. Code checks only that those words occur in the cited rows. A failed check is retried once and then falls back to the synthesis answer's own type, which is never a meeting. The new `meeting_notes` definition names no word of any language.

T-087's rule held on Terra and broke on GLM 5.3: 12 false meetings of 56 on the risky files. Revision 3 gave 0 false meetings of 93 and 0 missed of 36 on GLM, and 0 of 24, 0 of 12 and 0 of 12 held-out non-meetings on `openai/gpt-6.1-terra` through OpenRouter.

The owner set the requirement on 2026-12-03, passed on by the product level (translation): "isn't that hardcode … cases that don't fit the script, and we'll stumble on them". That means: no word lists, regexes or language cues, and the code check is mechanical only. It is recorded at the product level in its decision of 2026-12-03.

The acceptance runs on Terra through OpenRouter, with checks kept modest (estimated before a run and capped in code).

## Acceptance criteria

From SPEC-071, in their "After Revision 3" form.

- [x] AC-1 · The final and editorial requests are those of `fbc04d2`, and one pinned type request is added per description
- [x] AC-2 · Code decides the type by the rule, from the accepted answer only
- [x] AC-4 · The decision is in the log, the host relays it, and no text leaks
- [x] AC-5 · On the gold set every meeting record is `meeting_notes` and nothing else is
- [x] AC-6 · Speech: a recorded meeting is `meeting_notes` and a voice message is not
- [x] AC-8 · The meeting evidence is checked only mechanically, and a failed check is never a meeting

## Evidence

Accepted on 2026-12-03 by two Verifiers who did not write the change: Claude Sonnet 5.5 for the live criteria and Claude Sonnet 5.5 for the criteria that need no model calls. Code state: this working copy with T-087, T-088 and T-093, after four review rounds by two reviewers (Claude Opus 5.5 and Claude Sonnet 5.5), all passed. Module suite: 3,322 passed, 2 skipped, 1 deselected. `pnpm check` and `pnpm test` pass. The detailed reports are kept with the stand on the machine.

- **AC-1: PASS.** `tests/test_doc_type.py` pins the rule, the claim, the hint and the schema against the spec's text. It pins the final, editorial and uncovered-route requests against the base digests. It confirms one type request between discovery and the final request.
- **AC-2: PASS.** The rule table is checked on the final, editorial and speech paths (36 runs). Also covered:
  - unsent and cut rows, other word forms, and date pieces alone;
  - `meeting_evidence` and `shape` rejections with one retry;
  - the three two-rejection kinds, with `meeting_refs_dropped` of 2, 0 and 1, and the fallback that is never a meeting;
  - case and white space, and the `ǰ`, `İ` and lone combining-mark boundary cases.
- **AC-4: PASS.** On the stand, the three evidence counters, `proposed` and `decided` were relayed by the host. No piece words appear in the log. The host test `Pipeline.test.ts` passed 7 of 7.
- **AC-5: PASS.** The stand ran on `openai/gpt-6.1-terra` through OpenRouter, on invented data. One enrichment each of 42 files, shared with T-088's AC-7:
  - 11 of 11 meetings were `meeting_notes`, `meeting_grounded`, `basis=type_request`;
  - 0 of 31 non-meetings were `meeting_notes`;
  - 10 of 10 chats were `chat`;
  - 0 fallbacks;
  - every `DOC_TYPE_DECIDED` equals the note's `doc_type`.
  A bench of the built type request ran 141 calls: 0 of 36 meeting calls missed, 0 of 105 non-meeting calls typed `meeting_notes`, 0 rejections.
- **AC-6: PASS.** On the stand, the recorded call was `meeting_notes`, `meeting_grounded`, `meeting_refs=3` in 3 of 3. The voice message was `note` in 3 of 3. `speech_note_reader` accepted the notes it could read: run 2's notes were overwritten by run 3.
- **AC-8: PASS.** The three tests pass: an invented language, real meeting words with no claim, and real meeting words quoted wrongly twice. Reading the diff: `text_type.py` imports only `unicodedata` and uses NFC, `casefold`, `str.find` and the combining-mark category. There are no word lists, regexes, language tests or per-format rules.

Cost: about $1.5–1.8 of real calls, the estimate split with T-088's shared gold run. The bench before the build cost $0.388.

## Work log

- 2026-12-03, Orchestrator: opened for SPEC-071 Revision 3. The background:
  - T-087 is accepted and stays in `tasks/done/`.
  - An Architect (Claude Opus 5.5) wrote Revision 3 and measured it on GLM 5.3 and on Terra through OpenRouter: $0.388 in the bench folder, with the held-out run of $0.012 included.
  - A separate verifier (Claude Sonnet 5.5) recounted its figures and refuted none.
  - A Verifier (Claude Opus 5.5) read the spec. Its blocking finding R1 was answered, and it set the spec `ready`.
  - The models-file table for the type request is deferred to SPEC-071's open question 26, so this task does not touch `model_config.py`, which the graph working copy changes.
- 2026-12-03, Implementer (Claude Sonnet 5.5): built SPEC-071 Revision 3, model-free, on top of T-087's and T-088's uncommitted changes. `description.py`: the `meeting_notes` definition in `DOC_TYPE_RULE`, `TYPE_CLAIM` and `TYPE_SCHEMA` (`meeting_record` an object of `gathering` 0-3, `people` 0-8 and `date` 0-2 pieces of `{row, words}`), with the spec's texts verbatim; `MEETING_REFS_LIMIT` is no longer the claim's limit. `text_type.py`: `_accept` checks each piece by string comparison only (the row was sent; its words, NFC then casefold then white-space collapse, are non-empty and occur in the row's normalized text); a failed piece rejects the answer with check `meeting_evidence`; evidence is verified when every piece passes and a `gathering` or `people` piece exists (`meeting_refs` = the number of pieces, else 0, so a date-only claim is `meeting_unsupported`); `evidence_gathering`, `evidence_people` and `evidence_date` are the pieces of each part; after two rejections `TypeRows.dropped` carries the failed pieces of the second answer (0 when it failed its shape or could not be read, or on a transport failure). `text_synthesis.py`: `HINTS["meeting_evidence"]` and the fallback decision's zero counters and the carried `meeting_refs_dropped`. Host: the three counters in the allowlist (`PipelineProcess.ts`), `Pipeline.test.ts` and `host_vocabulary.json`. Tests: `test_doc_type.py` (new pins of the rule, claim, schema and hint; the table with claims that pass; unsent and cut rows, a word in another form, a failed piece among passing ones, each with the retry and its hint; case and white space; the three two-rejection kinds with 2, 0 and 1 dropped; the words never logged; AC-8's invented language, real meeting words with no claim and with a bad claim twice, and a source check that the module has no word list, regex or language test), `test_speech_native_unchanged.py` (the type request's pair of digests), `test_synthesis_retry.py` (the hint), and the scripted type answers of the other tests and drivers now give the empty claim object. Whole suite and `pnpm check` and `pnpm test`: see the report. Deviations: (1) a `words` value of white space only passes the schema and is rejected by the shared shape validator, so it is a `shape` rejection (retried once, never a meeting), not `meeting_evidence`; (2) nothing else.
- 2026-12-03, Implementer (Claude Sonnet 5.5): round 3 fixes, model-free. Tests: a bad piece rejects the answer and ends in a retry whatever type it proposes (`chat`, `report`, `note`, `plan`; the second answer decides); no piece words, rejected or accepted, appear in any log line of a rejected answer and its retry. `MEETING_REFS_LIMIT` (unused since Revision 3) and `TypeRows.ids` (used only by one test, which now reads the rows) are removed; the long lines of `text_type.py` are wrapped. Held, as asked: the normalization change and the `not words` branch, which the Architect rules on in SPEC-071. Deviations: none beyond the one already noted (a whitespace-only `words` is a `shape` rejection).
- 2026-12-03, Implementer (Claude Sonnet 5.5): the round-3 rulings of SPEC-071. `text_type._normal` is now NFC, case folding, NFC again, then white-space collapse, for the piece and for the row. A match may not cut a character: the piece's first normalized character may not be a combining mark (general category M), and the character just after a match may not be one; every occurrence is tried and one qualifying occurrence passes. The `not words` branch stays as a guard, commented (the shape check already rejects white-space-only `words`, open question 29). Tests (`test_a_match_may_not_cut_a_character`): `j` against a row with U+01F0 fails and the whole letter passes; `i` against U+0130 fails and the whole word passes; U+0307 alone against U+0130 fails; another occurrence qualifies. Note: the case folding of U+0130 is `i` plus U+0307, so `cr` against `Cr` + U+0130 + `me` passes (nothing is cut). Deviations: none.
- 2026-12-03, Implementer (Claude Sonnet 5.5): round 4, tests only. The combining-mark cases of `test_a_match_may_not_cut_a_character` use `x` + U+0301, which has no composed form (the test asserts the normalized row keeps the mark after the base), so the boundary rule alone decides them. Deviations: none.
- 2026-12-03, Orchestrator: accepted on the Verifiers' reports (see Evidence) and moved to done. The open questions 26–30 of SPEC-071 stay with the spec. 26 is the models-file table for a reasoning model, and 30 is grapheme boundaries.
- 2026-12-04, Orchestrator: wording made general under the repository's rule on what it holds; no criterion, figure or scope changed.
- 2026-12-04, Orchestrator: second pass of the repository's rule on what it holds, before the commit: the owner's consent to runs, spend caps, the names of serving providers and "on the machine" are written in general terms. No criterion, figure of a result, design or status changed.
