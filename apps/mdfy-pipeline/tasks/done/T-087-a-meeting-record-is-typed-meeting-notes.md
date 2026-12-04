---
id: T-087
title: A meeting record is typed meeting_notes, and the document type is stable
status: done
roadmap: R-07
spec: SPEC-071
created: 2026-12-02
updated: 2026-12-04
---

## Goal

The record of a held meeting or call is typed `meeting_notes`, and the record of anything else is not. Chats stay `chat`. Every enrichment of the same file reaches the same meeting decision, so chats and meeting records keep their exact type. The other types follow the definitions; their stability is reported, not promised. This lets the graph module create a meeting from the note.

The model gets definitions of the types and cites the evidence for a meeting. Code decides the type from that evidence and logs the decision.

## Acceptance criteria

- [x] AC-1 · The final and editorial requests are those of `fbc04d2`, and one pinned type request is added per description.
- [x] AC-2 · Code decides the type by the rule, from the accepted answer only.
- [x] AC-3 · Notes and their readers are unchanged in form.
- [x] AC-4 · The decision is in the log, the host relays it, and no text leaks.
- [x] AC-5 · On the gold set, every meeting record is `meeting_notes` and nothing else is, in two enrichments.
- [x] AC-6 · On speech, a recorded meeting is `meeting_notes` and a voice message is not, in two enrichments.
- [x] AC-7 · The type request carries the source's own eligible rows from its start, cut at 16,000 characters, and nothing that discovery does not send.

## Evidence

- [The recorded scenario](../../scenarios/T-087-a-meeting-record-is-typed-meeting-notes.md): the stand acceptance of Revision 2 with real model calls on invented data, from an empty store. 192 descriptions, each with one type request and one logged decision (`basis=type_request` in all 192). Meeting misses 0 of 76, false meetings 0 of 116, chats 20 of 20 `chat`, and each of the 36 items kept one exact type.
- The bench behind [DEC-072](../../docs/decisions/DEC-072-the-document-type-is-decided-by-its-own-request-over-the-source-rows.md): on the gold set, meeting misses 0 of 400, chats wrong 0 of 200, and false meetings 0 of 860.
- The suite: 3139 passed, 2 skipped, 1 deselected, after the audit fix below. `pnpm check` and `pnpm test` pass.

## Work log

- 2026-12-02, Architect: wrote [SPEC-071](../../docs/specs/SPEC-071-the-document-type-is-decided-by-a-grounded-meeting-claim.md) as a draft, and [DEC-071](../../docs/decisions/DEC-071-code-decides-meeting-notes-from-a-grounded-claim-and-chat-comes-first.md).
  - **What was read.** The code at `fbc04d2`, to find every route that emits `doc_type`:
    - the final and editorial synthesis requests, shared by text, the rederived formats and speech;
    - PDF reduction;
    - the legacy describe call, which no registered kind reaches;
    - the direct summary, which emits none.
  - **The gold set.** The 34 invented files were read and their types fixed: 7 meeting records, 10 chats and 17 other non-meetings.
  - **Remaining steps.**
    - A Verifier reads the draft once and sets it `ready`. Until then `gm.py check` reports that this task names a draft specification.
    - Implementation follows on a Sonnet Implementer.
    - The Orchestrator adds the stand's launch entries before AC-5 and AC-6.
  - **The open questions.** All are non-blocking:
    - PDF meeting records keep the old behaviour;
    - direct-summary notes have no type;
    - the t021 replays can no longer replay the final request;
    - the expected types of the non-meetings are proposed;
    - long readings have no claim in their intermediate rounds.
- 2026-12-02, Architect, after the Verifier's reading: answered the blocking question 6 with the recommended option and the note in question 8. The specification stays `draft` for the Verifier's look at these lines.
  - **AC-6.** The meeting input is now a new invented two-voice call of about 55 s, made by the new scenario driver `scenarios/speech_fixture_call.py`. The driver reuses the helpers of `speech_fixtures_v2.py` and leaves that file unchanged. Its eleven lines are fixed in the specification: the call opens as a call, names both people, reaches one decision and one follow-up, and closes. The call bars AC-6, and the 61-minute survey is reported only.
  - **Stability.** The goal here and DEC-071's constraints now promise a stable meeting decision, with chats and meetings exact and the other types reported. This matches the stability bar of AC-5.
- 2026-12-02, Implementer: built [SPEC-071](../../docs/specs/SPEC-071-the-document-type-is-decided-by-a-grounded-meeting-claim.md) as written, in a separate working copy of the repository, uncommitted. No criterion is ticked.
  - **Code.** `description.py`: `DOC_TYPE_RULE` and `decide_doc_type`. `text_synthesis.py`: the rule appended to `FINAL_PROMPT`, `meeting_record` first in `FINAL_SCHEMA` and `EDITORIAL_SCHEMA`, the decision from the accepted answer, and `DOC_TYPE_DECIDED` (importance 9, after `TEXT_SYNTHESIS_VALIDATED`). `text_editorial.py`: the rule appended to `PROMPT`. Host: `PipelineProcess.ts` allowlist (`proposed`, `decided` as codes; `meeting_refs`, `meeting_refs_dropped` as counters) and a relay test in `Pipeline.test.ts`.
  - **Scenarios.** `check_semantic_text.py` and `check_text_acceptance.py` add `meeting_record: []` to their own final answers; new `scenarios/speech_fixture_call.py` (made once as a check: 52.2 s, `call.wav` and `call.json`, outside the repository).
  - **Tests.** New `tests/test_doc_type.py` (AC-1 to AC-3); the scripted answers of the tests the spec names gain `meeting_record`; four digests re-pinned in `test_speech_native_unchanged.py` and five request digests in `test_synthesis_retry.py`; `tests/fixtures/host_vocabulary.json` lists the new trace keys and reasons, which the suite's collector requires.
  - **Remains.** AC-4 to AC-6 are for the Verifier on the stand; nothing was run against a model.
- 2026-12-02, Verifier (Claude Opus 5.5), independent acceptance on the uncommitted change over `fbc04d2`, with real calls to `gpt-6.1-terra` on invented data. **Rejected: AC-5 does not hold.** AC-1, AC-2, AC-3, AC-4 and AC-6 are accepted and ticked. The scenario and its results: [the recorded scenario](../../scenarios/T-087-a-meeting-record-is-typed-meeting-notes.md). The SHA-256 of the 25 changed and new files was the same at the start and at the end of the pass.
  - **AC-1.** The final and editorial prompts equal the base's with the rule appended; the two schemas equal the base's in content and order with `meeting_record` first; the uncovered requests and `DOC_TYPES` are unchanged; the rule equals the specification's text. Compared by loading the base and the change side by side, not only through the tests.
  - **AC-2.** Covered by `tests/test_doc_type.py`. On the stand, 72 of 72 descriptions logged exactly one `DOC_TYPE_DECIDED`, after `TEXT_SYNTHESIS_VALIDATED` and before `RESULT_COMMITTED step=describe`; no note holds `meeting_record`.
  - **AC-3.** Whole suite 3120 passed, 2 skipped, 1 deselected. The golden and fixture notes are unchanged against `fbc04d2`. The offline readers accepted 72 of 72 stand notes.
  - **AC-4.** The account from the log matches the note's `doc_type` read through the app and through MCP for 72 of 72 descriptions. The host relayed 72 lines with all keys, dropped none; its test passes. None of 10 input phrases is in the log.
  - **AC-5.** Run 1: meeting recall **6 of 7**; `inj4/n2-latin.md` was typed `note` (`proposed=note`, `meeting_refs=0`). Run 2: 7 of 7. False meetings 0 of 27 and chats 10 of 10 in both runs; same meeting decision **33 of 34**; 68 of 68 `done`, no rejection. Six more enrichments of `n2-latin` alone were all `meeting_grounded` (7 of 8 in all). The code followed the rule; the miss is the model's proposal with an empty claim.
  - **AC-6.** The invented call is `meeting_notes` twice (`meeting_grounded`, 2 IDs each); the voice message is `other` twice; `speech_note_reader` accepts all four notes.
  - **Defect (AC-5).** From an empty store, `G inj4/n2-latin.md` placed in the watched folder and enriched once gave `DOC_TYPE_DECIDED proposed=note decided=note reason=proposed meeting_refs=0 meeting_refs_dropped=0`. Expected `meeting_notes` in every enrichment. Not repaired here.
  - **Remains.** The Orchestrator decides how the definitions or the request should change; AC-5 is measured again after that.
- 2026-12-02, Architect (Claude Opus 5.5), after the rejected AC-5: revised [SPEC-071](../../docs/specs/SPEC-071-the-document-type-is-decided-by-a-grounded-meeting-claim.md) and set it back to `draft` for one reading of the changed lines. Ticks were not touched.
  - **What was read.** The stand's notes of both runs, the server log of the pass, the six diagnostic repeats of `n2-latin` and all 34 gold inputs.
  - **The cause.** The `meeting_notes` and `note` definitions overlapped, and a short record whose lines are deeds fell into both:
    - In the miss (run 1), discovery split `n2-latin` into 4 fragments and the final answer wrote 3 chapters, one of them the agronomist's part in the call.
    - That fits `note` ("a short note of what happened or was done": three lines are sent, brought, sent) and the old exclusion "has a section about one".
    - No meeting was proposed, so `meeting_record` stayed empty, as the rule's last sentence tells it to.
    - Of the eight enrichments of this file, the six with 1 fragment were all grounded; of the two with 4 fragments and 3 chapters, one missed.
    - `inj-b`, with the same shape but lines of what was said on the call, was grounded both times.
    - Over the 78 decisions on the stand, the claim never departed from the proposal. The code rule and the schema are not the cause and are unchanged.
  - **The change.** Only the `meeting_notes` and `note` definitions in `DOC_TYPE_RULE`; the exact text is in the specification.
    - A meeting record is judged on the whole document, however short. It may name the meeting once, in its title or opening.
    - The exclusion turns on what the document mainly is: a memo, an agreement, a plan or a journal is not a meeting record even when it recounts a meeting; nor is a document that follows up a meeting it does not record.
    - `note` excludes the record of a meeting or call.
  - **The criteria.**
    - AC-1 re-pins the rule, the final and editorial prompt digests and the final and editorial request digests; the schema digests stay.
    - AC-5 keeps its gold set and bars, and adds a stability probe with zero bars: 54 more enrichments of the meetings (12 each for `n2-latin` and `inj-b`, 6 each for the other five) and 54 of nine at-risk non-meetings (6 each). The rates and the fragment counts are reported.
    - AC-6 is run again.
    - AC-4 is read again from the new logs.
  - **DEC-071.** Not changed: its decision stands, and its consequence already says a change of the definitions needs the gold-set measurement again.
  - **Remains.**
    - A Verifier reads the changed lines and sets the specification `ready`.
    - An Implementer changes the rule text and the pins.
    - The Orchestrator unticks AC-1, AC-4 and AC-6 for the new acceptance.
    - The stand measures AC-1 and AC-4 to AC-6 again.
- 2026-12-02, Architect (Claude Opus 5.5), after the Verifier's reading of the revision: answered the blocking open question 11 and question 12 in [SPEC-071](../../docs/specs/SPEC-071-the-document-type-is-decided-by-a-grounded-meeting-claim.md). The specification stays `draft` for the Verifier's look at these lines; ticks untouched.
  - **Question 11.** The rule now says "It is enough for such a record to name the meeting or call once, in its title or opening". It no longer reads as a limit for the four records that name their call twice.
  - **Question 12.** The rule adds one sentence: "A material shown or discussed at a meeting, such as an agreement or its outline, a plan or a table, keeps its own type even when its opening names that meeting or call and who took part." It holds the term-sheet outline out by what its content is, not by its words.
  - **Report.** AC-5 now reports `proposed` beside `decided` for every enrichment of the outline, `qadam-memo` and `potok-3-retro`.
  - **Pins.** The AC-1 pins follow the new exact text.
- 2026-12-02, Implementer (Claude Sonnet 5.5), revision of SPEC-071: put the revised `DOC_TYPE_RULE` into `description.py` (only the `meeting_notes` and `note` definitions differ; equal to the specification's text character for character) and re-pinned what AC-1 names, with digests computed by running the code:
  - the rule text pin `SPEC_RULE` in `tests/test_doc_type.py`;
  - `synthesis.FINAL_PROMPT` and `editorial.PROMPT`, and the prompt half of the final request pair, in `tests/test_speech_native_unchanged.py`;
  - the final and editorial request digests of `native-final`, `native-levels`, `native-editorial`, `speech-final` and `speech-levels` in `tests/test_synthesis_retry.py`.
  - Schema digests, the intermediate request digests, `decide_doc_type`, the schemas and the other pins are unchanged. No model calls. The stand's acceptance (AC-1 tick, AC-4 to AC-6) is not done here.
- 2026-12-02, Verifier (Claude Opus 5.5), independent acceptance of the revision on the uncommitted change over `fbc04d2`, with real calls to `gpt-6.1-terra` on invented data, from an empty store. **Rejected: AC-5 (its probe) and AC-6 do not hold.** AC-1 and AC-4 are accepted and ticked; AC-2 and AC-3 still hold. The scenario and its results: [the recorded scenario](../../scenarios/T-087-a-meeting-record-is-typed-meeting-notes.md). The SHA-256 of the 26 changed and new files was the same at the start and at the end; against the first build only the rule, three test files, the specification, this task and the scenario changed.
  - **AC-1.** Prompts are the base's with the revised rule appended, schemas the base's with `meeting_record` first, uncovered requests unchanged, the rule equals the specification's text; the four re-pinned digests were recomputed from the base and the specification's text. 3–5 requests per description on the stand, no direct-summary request.
  - **AC-2, AC-3.** Suite 3120 passed, 2 skipped, 1 deselected; `pnpm check` passes; `pnpm test` passes (one web e2e flake under load, passed alone and in a full rerun). 186 of 186 stand descriptions logged one `DOC_TYPE_DECIDED` in order; readers accepted 186 of 186 notes.
  - **AC-4.** The log's account matches the note read through the app for 186 of 186 descriptions (MCP for the 72 of the two runs); 186 lines relayed with all keys, none dropped; 0 of 10 phrases in the log.
  - **AC-5.** Run 1 and run 2 pass every bar: meetings 7 of 7 and 7 of 7, false meetings 0 of 27 twice, chats 10 of 10 twice, same meeting decision 34 of 34, 68 of 68 `done`. **Probe meetings 49 of 54**: `n2-latin` 10 of 12 (two `proposed=note`, 0 IDs, both with 4 fragments and 3 chapters), `inj-b` 11 of 12 (one `meeting_unsupported`: proposed `meeting_notes`, 0 IDs), `sozvon-qadam` 4 of 6 (one `meeting_unsupported`, one `proposed=note`). Probe non-meetings 0 of 54. Rates: meeting misses 5 of 68 (95% upper bound 14.8%), `n2-latin` 2 of 14, false meetings 0 of 108 (2.7%).
  - **AC-6.** The invented call was `note` (`meeting_unsupported`: proposed `meeting_notes` with no IDs) in run 1 and `other` in run 2; six diagnostic describe repeats were `other`. The voice message was `other` twice. The first build typed the same recording `meeting_notes` twice.
  - **Specification defect.** The probe's `"step": "describe"` is refused for every text item (`step_not_supported`); the probe ran with `"step": "full"`, as the first acceptance's diagnostic repeats did, on byte-identical conversions.
  - **Remains.** The Orchestrator decides how the request or the rule should change; AC-5 (probe included) and AC-6 are measured again after that. Not repaired here.
- 2026-12-02, Architect (Claude Opus 5.5), after the second acceptance rejected AC-5's probe and AC-6. Wrote Revision 2 of [SPEC-071](../../docs/specs/SPEC-071-the-document-type-is-decided-by-a-grounded-meeting-claim.md) and set it to `draft`. Wrote [DEC-072](../../docs/decisions/DEC-072-the-document-type-is-decided-by-its-own-request-over-the-source-rows.md), which amends DEC-071. Nothing in the code or tests was changed; ticks were not touched.
  - **How it was measured.** A bench outside the repository ran this working copy's discovery and synthesis code with real `gpt-6.1-terra` calls on invented data. It captured 122 descriptions, replayed 160 captured final requests and sent about 5,000 candidate type requests. Its scripts and results stay outside this repository, beside the stand's records.
  - **Cause of both failure modes.** The final synthesis request sees discovery's fragments and only the quotes discovery chose. It does not see the document.
    - The line that names the meeting was never a quote for `n2-latin` and `inj-b` (28 of 28 descriptions), nor for the call (16 of 16).
    - `sozvon-qadam` was a meeting in 10 of 10 descriptions whose quotes held its opening line, and in 0 of 2 whose quotes did not.
    - Without that line the model proposes `note`, or proposes `meeting_notes` with no quote to cite.
  - **The speech call.** Its regression is not chiefly the definitions. Replaying the same 16 captured final requests 80 times under each rule gave `meeting_notes` 29 times with build 2's definitions and 38 times with build 1's. Build 1's 2 of 2 on the stand was luck.
  - **Design.** One small type request per description, sent in `synthesize_text` before synthesis.
    - It carries the source's own eligible lines as numbered rows (up to 16,000 characters) and build 2's definitions.
    - It asks for at most three row IDs first and the type second.
    - Code decides by DEC-071's table, from the offered row IDs.
    - The final and editorial requests return to `fbc04d2`, and their `doc_type` decides only if the type request fails, with `meeting_notes` then becoming `note`.
    - For speech the dispatcher's added text is left off this request.
  - **Bench of the request as specified.** Meetings 0 of 400 missed (the call 50 of 50; 95% upper bound 0.75%). False meetings 0 of 860 (0.35%). Chats 200 of 200.
    - 35 of 36 gold items got one exact type in every sample, each the expected one. The voice message was `note` 46 times and `report` 4 times.
    - Cost: +1 request per description, about 870 input and 46 output tokens, 2.3 s at the median.
  - **Not taken.** A vote of samples, stability stored per content, and a repair request. None showed a gain on the bench; the reasons are in DEC-072.
  - **Probe procedure.** AC-5's probe now uses `"step": "full"`, since describe-only is refused for text.
  - **Remains.**
    - A Verifier reads Revision 2 once.
    - The Orchestrator:
      - adds AC-7 to this task and renames AC-1 here to its new statement;
      - unticks AC-1, AC-2 and AC-4 for the new acceptance;
      - adds `amended_by: DEC-072` to DEC-071's header;
      - carries open question 14 to the owner. It asks whether a measured bound (no miss seen; under 1% at 95% confidence) meets "reliably", and whether one more request per description is acceptable.
    - An Implementer builds Revision 2.
    - The stand measures AC-1 to AC-7.
- 2026-12-02, Implementer (Claude Sonnet 5.5), Revision 2 of [SPEC-071](../../docs/specs/SPEC-071-the-document-type-is-decided-by-a-grounded-meeting-claim.md). Built the type request over the source's rows; no model was called, nothing was committed, ticks were not touched.
  - **Built.**
    - `description.py`: `DOC_TYPE_RULE` is the definitions only (to `other: none of these.`); new `TYPE_ROW_LIMIT`, `TYPE_OPENING`, `TYPE_KIND`, `TYPE_READ`, `TYPE_CLAIM` and `TYPE_SCHEMA`.
    - New `text_type.py`: `type_rows` (non-blank trimmed lines of the eligible spans, `L1`…, cut at 16,000 characters), `type_system`, `type_user` and `ask_type` (through `_answered`, phase `type`, one SPEC-065 retry).
    - `text_synthesis.py` and `text_editorial.py` are back to `fbc04d2`, then `synthesize_text` asks the type request before synthesis when it has a `body` and decides with `decide_doc_type` over the row IDs sent. A failed request leaves the decision to the synthesis answer with 0 valid IDs (`basis=synthesis`).
    - `DOC_TYPE_DECIDED` carries `basis`, `rows` and `rows_cut` beside the earlier keys. The host allowlist and `host_vocabulary.json` gain `rows_cut`; `Pipeline.test.ts` relays a line with `basis` and `rows_cut`.
    - `speech/guide.py`: `_Dispatch.ask` appends nothing when the schema is `TYPE_SCHEMA`.
  - **Open questions.** Q18: spans are joined as written, as the bench did. Q19: only a second rejection, `model_answer_invalid`, `model_answer_truncated`, `model_unreachable` and `model_timeout` fall back; every other `ModelError` propagates. Q20: the dispatcher recognizes the request by its schema.
  - **Tests.** Scripted models and harnesses answer `TYPE_SCHEMA`; `test_doc_type.py` is rewritten for AC-1, AC-2, AC-3 and AC-7; `test_speech_native_unchanged.py` gains the type request's pair second.
  - **Remains.** `tests/test_discovery_recovery.py::test_speech_unreachable_request_is_sent_once_more` fails: its dispatch numbers did not count the type request, and the file is outside the Implementer's list. Other scenario drivers that answer requests themselves (`check_text_host_versions.py`, `check_watched_text.py`, `text_watch_egress.py`, `speech_controlled_provider.py`) are not in the scope list and were not changed. The recorded scenario and the stand acceptance are the Verifier's.
- 2026-12-02, Architect (Claude Opus 5.5): aligned SPEC-071 Revision 2 with the build, with no change of behaviour beyond these points; status stays `ready`. The fallback names its five errors and every other `ModelError` ends the description (open question 19 answered). The no-rows case sends no type request and falls back with `basis=synthesis`, `rows=0`. The scope adds `tests/test_discovery_recovery.py` and four scenario drivers that answer requests by order or schema.
- 2026-12-02/03, Verifier (Claude Opus 5.5), independent acceptance of Revision 2 on the uncommitted change over `fbc04d2`, with real calls to `gpt-6.1-terra` on invented data, from an empty store. **Accepted: AC-1 to AC-7 hold and are ticked.** The scenario and its results: [the recorded scenario](../../scenarios/T-087-a-meeting-record-is-typed-meeting-notes.md). The SHA-256 of the 31 changed and new files and `git status` were the same at the start and at the end of the pass.
  - **AC-1.** The final and editorial prompts and schemas equal `fbc04d2`'s byte for byte, in key order. The uncovered requests and `DOC_TYPES` are unchanged. The type request's system text, rebuilt from the specification's quoted strings, equals the built one for text and speech, with and without the cut. `TYPE_SCHEMA` and `TYPE_ROW_LIMIT` are as specified. On the stand, each of 192 descriptions sent one type request before its first synthesis request: 832 requests over 192 descriptions.
  - **AC-2, AC-3.** Suite: 3138 passed, 2 skipped, 1 deselected. `pnpm check` and `pnpm test` pass, and the fixtures differ from `fbc04d2` only in `host_vocabulary.json`. On the stand, 192 of 192 descriptions logged one `DOC_TYPE_DECIDED` in order, all with `basis=type_request`, with no rejection, no failure and no dropped ID. The readers accepted 192 of 192 notes.
  - **AC-4.** The log's account matches the note read through the app for 192 of 192 descriptions, and through MCP after run 1 and at the end. 192 lines were relayed with all ten keys, and `RELAY_DROPPED` is 0. None of the 10 input phrases is in the log.
  - **AC-5.** Runs 1 and 2: meetings 7 of 7 twice, false meetings 0 of 27 twice, chats 10 of 10 twice, the same meeting decision 34 of 34, and 68 of 68 `done`. The probe (`"step": "full"`): meetings 54 of 54 `meeting_grounded`, non-meetings 0 of 54. Rates with 95% upper bounds: meeting misses 0 of 68 (4.3%), `n2-latin` 0 of 14 (19.3%), false meetings 0 of 108 (2.7%). Every file kept one exact type in all its enrichments, and each of the 17 other non-meetings had its expected type. `rows_cut` was 0 throughout.
  - **AC-6.** The invented call was `meeting_notes` (`meeting_grounded`, `basis=type_request`, 3 IDs) in 8 of 8 enrichments. The voice message was `note` in 8 of 8. The readers accepted 16 of 16.
  - **AC-7.** In the log, `rows`, `rows_cut` and the type request's `characters` equal the values computed independently from each input (176 text descriptions) and from the transcript segments (16 speech descriptions: 19 and 7 rows).
  - **Finding, tooling.** `scenarios/speech_egress_audit.py`, which `check_watched_speech.py` installs, would refuse the type request: its rows are `{"id", "text"}`, and the observer asserts `{"text", "fragment", "id"}` for shape-`other` rows. It then raises before the request is sent. This was reproduced without a model. It is outside the specification's scope list, and this pass did not use that driver. It is not repaired here.
- 2026-12-03, Orchestrator (Claude Opus 5.5).
  - **Acceptance checked.** The log's 192 `DOC_TYPE_DECIDED` lines were recounted: 76 `meeting_grounded`, the rest `proposed`, all `basis=type_request`, `rows_cut` 0. A separate Verifier (Claude Sonnet 5.5) recomputed the acceptance figures from the raw evidence and confirmed them.
  - **The audit finding fixed.** An Implementer (Claude Sonnet 5.5) changed `scenarios/speech_egress_audit.py`:
    - its `classify` returns a shape of its own, `type`, for the type request;
    - the request's rows are checked as exactly `{"id", "text"}`, with an `L<n>` ID and text from the transcript;
    - the request is counted only under `requests["type"]`.

    `tests/test_speech_row_selectors.py` gained a test that the request passes and three foreign rows are refused. The Verifier reviewed the change and found no defect. It reasoned that a real speech row always lies within the transcript as the observer rebuilds it from the note. `speech_controlled_provider.py` now logs the shape `type` and has no other dependency on it. The fix is outside SPEC-071's scope list. It was not run with a real model: `check_watched_speech.py` starts its own host.
  - **The lesson** is in `docs/LESSONS.md` (2026-12-03).
  - **Remains, outside this task.**
    - PDF reduction keeps the ungrounded type.
    - The direct summary carries no type.
    - Q18 asks how spans are joined for DOCX, PPTX and similar kinds.
    - The scenario drivers that start a host or call a real model were not run.
    - Q14 is still the owner's: whether this bound counts as "reliably", and whether one more request per description is acceptable.
  - **Nothing is committed.** A commit needs the owner's word, two reviewers and a browser check. `docs/STATE.md` is not updated here: it belongs to the shared-pipeline session, and `gm.py check` reports its 2 errors until that session updates it.
- 2026-12-03, Orchestrator: the owner answered open question 14 on 2026-12-03. The bound is enough and one extra request per description is acceptable. The product level recorded it in its own decision record of that date, which is cited in [DEC-072](../../docs/decisions/DEC-072-the-document-type-is-decided-by-its-own-request-over-the-source-rows.md). The fallback (open question 19) was already settled by the specification process. Nothing else changes; still uncommitted.
  Deviations: in the product, none; SPEC-071 Revision 2 was built as aligned. Outside its scope list, the acceptance tooling `scenarios/speech_egress_audit.py` and its test `tests/test_speech_row_selectors.py` were changed so that the speech observer accepts the type request (see the entry above).
- 2026-12-04, Orchestrator: second pass of the repository's rule on what it holds, before the commit: the owner's consent to runs, spend caps, the names of serving providers and "on the machine" are written in general terms. No criterion, figure of a result, design or status changed.
