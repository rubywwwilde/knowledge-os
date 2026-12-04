---
id: SPEC-077
title: The editorial answer keeps what it may and drops what it may not, instead of being refused for one wrong ID
roadmap: R-07
status: ready
created: 2026-12-03
updated: 2026-12-04
---

## What we build

The final editorial request (text, from level 2 on, and speech, which shares it) keeps what is valid in its answer and drops what is not, instead of refusing the whole answer for one ID it was not offered. Each drop is counted in the log. An answer is refused only when no chapter or no overview statement remains. The task is [T-098](../../tasks/done/T-098-the-editorial-answer-keeps-what-it-may-and-drops-what-it-may-not.md); the choice and the options weighed are in [DEC-079](../decisions/DEC-079-the-final-editorial-drops-a-wrong-id-instead-of-refusing-the-answer.md); the owner's standing rule is to fix a defect at its root.

### The defect (stand, invented data, Terra through OpenRouter, 2026-12-03)

T-088's AC-4 was re-run on the stand with the invented English 47k text. The description ended `failed / section_map_invalid` after about 8 minutes. The editorial request at level 3 (records 1–31) was refused twice with the check `unknown_candidate`, and SPEC-065 then ended the description.

How it got there:
- Discovery found 31 fragments in 4 windows. Level 1 gave 5 groups and one single fragment; one group had 13 chapters.
- At level 2 the editorial plan over the 6 records did not fit 60,000 characters. Three reductions passed the intermediate limit (39,869, 42,949 and 35,667 characters against 29,999) and were subdivided down to single records, which pass on unchanged.
- So level 3's editorial plan offered nearly every level-1 candidate, about 34 chapter candidates, and its answer named something it was not offered, twice.

**This is today's path, not T-088's or T-093's.**

| | This run (stand, 2026-12-03) | The bench, same text, today's code (`b3`, 3 descriptions, Terra) |
|---|---|---|
| Fragments | 31 | 32 |
| Level-1 groups and chapters each | 5 groups: 4, 6, 6, 13, 4 chapters; one single fragment passed on | 5 groups: 5–9, 5–12 and 4–12 chapters; the largest 12 |
| Level-2 reductions over 29,999 characters, subdivided | 3: 39,869, 42,949, 35,667 | 0, 0 and 3 (34,814, 40,117, 42,851 in run 3) |
| Final | editorial at level 3, refused twice | editorial at level 2, level 2, and level 3 (run 3), all validated |

The re-run's level-1 sizes are within the bench's for the same text. The bench's run 3 took exactly this path (three subdivisions, an editorial at level 3) and passed. On the bench as a whole, 4 of 20 descriptions of the 47k texts took a non-final level 2 and a final at level 3. Nothing of T-088 or T-093 enters the record counts:
- T-088's runner sends a level's groups six at once but keeps their results in order, so the records are those a one-at-a-time run builds (SPEC-072, AC-3); it changed none of `INTERMEDIATE_LIMIT`, `INPUT_LIMIT`, `QUOTE_BUDGET` or `FACT_BUDGET`; no stall or retry touched these requests, and the review fix comes after synthesis.
- T-093's type request runs after the final guide (`_decide_type`) and offers nothing to the plan.

Level 3 came from Terra's level-1 contributions on this run being as large as on the bench's run 3: a matter of the model's answer, not of a change. Evidence: the stand's log and the Architect's note kept with T-088's stand, outside this repository; counts by `s8_editorial_rejections.py` in the bench, checked by a separate verifier (12 confirmed, 2 corrected).

### What the check refuses today (`text_editorial.restore_choices`, `_candidates`)

`unknown_candidate` refuses the whole answer when, in any one list:
- an ID was not offered: a chapter candidate `cN`; an overview citation, which may be an overview candidate `sN` or an outcome candidate `oN` except an agreement without reviewed `source_quotes`; an outcome `oN`;
- an ID appears twice in the same list (repeats are judged per list);
- a chapter's concept label is not a label of the chapter candidates selected for that chapter;
- a grounded concept's `concept_support` ID `eN` belongs to a chapter candidate not selected for that chapter.

`_candidates` does not tell these cases apart, and the answer is not logged, so the stand's case cannot be named. The other refusals of `restore_choices` are:
- `candidate_reused`: a chapter candidate in two chapters;
- `concept_repeated`: a grounded concept repeating a label of the same chapter;
- `outcome_unreviewed`: an agreement, or an action with no actor, selected as an outcome without reviewed `source_quotes`.

### How often (bench and stands, 2026-12-03 and 2026-12-02)

- **Final editorial requests:** 28 ran on today's code in the bench's runs, 52 across all bench runs, and none was refused. The T-087 stand's 192 descriptions sent none: every gold file is final at level 1. This stand sent 2; the re-run's was refused twice.
- **Editorial-format selections** of the bench's long-text variants (not the module's code): 9 slips in 49 first-attempt selections, about 1 in 5. The rate reached 1 in 3 or more only in the variants that dropped instead of refusing. The retry with SPEC-065's hint answered in 2 of 4 cases, counting the stand's 0 of 1. The variant that dropped (`h3`) validated 11 of 11 selections.
- So a slip is rare on the 47k texts' usual plans and common on large ones, and a second identical request repairs it only about half the time.

## The behaviour

**1. Drop instead of refuse, by SPEC-075's rule.** SPEC-075 (part 3, "Validation") already settles this class of failure for its own requests: references a request did not offer are dropped, not refused, counted and logged, and an item left with none is dropped. The final editorial request follows the same rule, worded the same way. `restore_choices` (text and speech, one function) resolves the answer as today, except:

- **An ID the plan did not offer, or an ID repeated within one list, is dropped**, and so is anything that depends only on it: a chapter left with no candidate, an overview statement left with no citation. This covers chapter candidates `cN`, overview citations (`sN`, and `oN` other than an agreement without reviewed `source_quotes`) and outcomes `oN`.
- **A concept label that is not a label of the chapter's selected candidates, or that repeats one earlier in the same list, is dropped**; a `concept_support` ID that is not of the chapter's selected candidates, or repeats one in the same list, is dropped, and a grounded concept left with no support is dropped; so is a grounded concept that repeats a label of its chapter (today `concept_repeated`).
- **An overview citation of an agreement without reviewed `source_quotes` is dropped**, and a statement left with none is dropped. **An outcome that needs reviewed `source_quotes` and has none** (today `outcome_unreviewed`) is dropped; an outcome is published exactly as its candidate is worded, so nothing written depends on it.
- Each drop is counted and logged ("Logs"). The facts a chapter names that it may not keep are dropped and counted as today (`omitted_facts`).

What remains is validated as today (`_Guide.validate`): the kept candidates' evidence is restored and every kept statement cites only offered, verified references. A chapter that lost one of several candidates keeps its title and summary over the candidates it still names; source review, which follows every text and speech guide, then reads it against its passages. That is the trade-off of dropping (open question).

**2. Refuse only when the guide's own minimums fail.** Today's code sets them: the editorial and final schemas require at least one chapter and at least one overview statement (`EDITORIAL_SCHEMA` and `FINAL_SCHEMA`, `minItems` 1), and `_Guide.validate` refuses a final guide without either (`missing_guide`); outcomes may be none. After the drops, an answer with no chapter or no overview statement is refused with the check `missing_guide`. SPEC-065 then asks once more with that check's hint, and a second refusal ends the description `section_map_invalid`, as today. No new threshold is introduced.

**3. What still refuses.** `candidate_reused` stays a refusal: a candidate placed in two chapters makes two chapters claim the same fragments, and either choice of which chapter keeps it would leave the other's prose over a candidate it no longer cites. No recorded answer was refused for it. `shape`, `required_evidence`, `chapter_references` and `answer_format` are unchanged.

**4. The intermediate and final requests of `_reduce` are not changed.** They validate references through `_Guide`, not candidate IDs. The long route of SPEC-075 has its own validation, which already drops unoffered references.

**5. Valid answers are unchanged.** An answer with no slip gives exactly today's result: the same chapters, overview, outcomes, evidence, facts, counts and log lines, except the drop line, which is not written when nothing was dropped.

### Part 2 (added 2026-12-03): source review drops an unsupported actor or due

After T-088's AC-4 failed a third time (`model_budget` at 1,200 s), the same principle is applied to source review.

**6. An unsupported actor or due is dropped, not refused.** In source review (`text_source_review._materialize`), an `actor` or `due` value that is not literally in the quotes it cites is dropped from the item, which stays without that qualifier. The drop is counted in `omitted_optional_fields` on `TEXT_SOURCE_REVIEW_VALIDATED`, an existing key the host relays, and the window is accepted. This is what synthesis already does with the same fault (`_Guide.outcome` drops such a qualifier and counts it), and what the review prompt asks ("Omit an unsupported qualifier by using null"). Every other review check keeps refusing: unknown rows, quotes not found or ambiguous, invalid identifiers, additions out of range, prose ended at the output limit, and the guide left empty.

- **Speech too.** `_materialize` is shared, so a speech note's review follows the same rule: an actor or due not literally in the rows it cites is dropped and counted, and the window is accepted. Chosen over keeping speech refusing because synthesis already drops the same fault for speech and text alike (`_Guide.outcome`), one function keeps one rule, and the row-selector retry text for an unsupported actor or due (`text_source_review.py:603-608`) asked for exactly this outcome: "leave this field null when no supplied row establishes it". That retry text is no longer reached for these two checks; it stays for the others. An action whose actor is dropped is published without an actor, as an action the model left without one is today.

- **Why.** On the third run all 4 review refusals were `unsupported_actor` or `unsupported_due`. Each forced a second request; a second refusal subdivided the window; and both runaways (482 s, and one cut by the deadline after 213 s) were such follow-up requests. These refusals are Terra's normal behaviour on these texts: on the bench, 67 refusals in the 136 review requests of the runs that log the refusal block (49%; 67 of all 242 bench review requests, 28%, counts runs that never log it); on the stand, 8 of 78. Review's own answers are not slow on the stand: 10.3 s at the median and 66.7 s at most over 73 answers (`s9_review_times.py`).
- **Expected effect, from the recorded windows** (`s10_review_drop_effect.py`). Over 66 descriptions (16 bench runs, every `b3-`, `h-` and `a-` run, failed runs included, and 50 stand operations), the requests this removes are the second attempts after such a refusal and the windows of the subdivisions it caused: 81 of 194 review requests (42%), 6,893 of 11,726 review seconds (59%), and 3 of the 6 recorded runaways, all on the stand (482, 213.7 and 711 s). On the third run, 851 of its 977 review seconds and both runaways: review would have ended about 398 s after the description's start, at window 2's first answer, and the description would have taken an estimated 450–500 s (the agreement pass's time is not recorded, and the estimate assumes those first answers had no other fault). The first run's runaway (no refusal before it) is SPEC-072's runaway rule's, already built.
- **Valid answers are unchanged:** an answer whose actors and dues are all supported gives today's result.

### Logs

- `TEXT_EDITORIAL_DROPPED` (8), a new block with existing keys only: one line per kind of slip with at least one drop, after the answer is resolved and before `TEXT_SYNTHESIS_VALIDATED` or the refusal:
  - `check`: one of `unknown_candidate`, `repeated_candidate`, `foreign_concept`, `foreign_support`, `concept_repeated`, `unreviewed_agreement`, `outcome_unreviewed`, or `no_candidate_left` for a chapter or statement dropped because nothing it named remained;
  - `field`: `chapters`, `overview`, `outcomes`, `concepts` or `concept_support`;
  - `count`: the number dropped;
  - `level`, `first`, `last`, `attempt`.
- `TEXT_SYNTHESIS_VALIDATED` (9) as today, plus `count`, the total dropped.
- `TEXT_SOURCE_REVIEW_VALIDATED` (9) as today, plus `omitted_optional_fields`, the actors and dues dropped in that window (part 6); no `TEXT_SOURCE_REVIEW_REJECTED check=unsupported_actor|unsupported_due` is written any more.
- `TEXT_SYNTHESIS_REJECTED reason=section_map_invalid check=missing_guide`, as SPEC-065 has it, when nothing remains.
- The host relays these unchanged. `check`, `field`, `count`, `level`, `first`, `last` and `attempt` are in its vocabulary (`apps/server/src/PipelineProcess.ts`, `tests/fixtures/host_vocabulary.json`), and block names are not restricted. The `check` values are codes, not reasons, so `trace_only_reasons` does not change.

## Acceptance criteria

### AC-1 · Each slip is dropped and counted (module tests, no cost)

- **Verified by:** `tests/test_text_editorial.py`, a plan of 3 records with chapters, overview candidates, outcomes (an agreement with reviewed quotes, one without, an action with no actor) and concept support; one answer per kind of slip of part 1 (each `check` value under "Logs"), each otherwise valid; then one answer with every slip at once; the same with speech's editorial options.
- **Passes when:**
  - each answer is accepted and the slip is dropped as part 1 says, with what depends only on it;
  - the rest is restored exactly, with its evidence and facts;
  - the `TEXT_EDITORIAL_DROPPED` lines carry the check, field and count, and `TEXT_SYNTHESIS_VALIDATED` carries the total `count`;
  - speech's result follows the same rule.
- **Trace:** `TEXT_EDITORIAL_DROPPED check=… field=… count=…`, then `TEXT_SYNTHESIS_VALIDATED … count=…`.

### AC-2 · Nothing left is refused, once and then for good (module tests, no cost)

- **Verified by:** `tests/test_synthesis_retry.py`, a scripted role:
  - an editorial answer whose every chapter names only unoffered IDs, then a valid answer;
  - the same twice;
  - an answer whose every overview statement cites an unreviewed agreement;
  - an answer with a `candidate_reused`, then a valid answer.
- **Passes when:**
  - the first case ends done after 2 requests, the second request carrying `missing_guide`'s hint;
  - the second case ends `section_map_invalid` after 2;
  - the third is refused `missing_guide`;
  - the fourth is refused `candidate_reused` and then done.
- **Trace:** `TEXT_EDITORIAL_DROPPED`, then `TEXT_SYNTHESIS_REJECTED check=missing_guide attempt=1`, `attempt=2`.

### AC-3 · Valid answers are unchanged (module tests, no cost)

- **Verified by:**
  - every existing editorial test and speech golden note (`tests/test_text_editorial.py`, `tests/test_text_synthesis.py`, `tests/test_speech_golden_notes.py`, `tests/test_speech_guide_v2.py`);
  - a reference copy of today's `restore_choices`, kept in the test, run on 200 generated valid answers over generated plans, compared with the new function.
- **Passes when:** the existing tests pass unchanged; the new and the reference function give equal results for all 200 answers; no drop line is written. No real answers were recorded in the bench (only sizes), so this replaces a replay.
- **Trace:** none.

### AC-4 · The English 47k text is described on the stand, every answer recorded (about $0.56)

- **Verified by:** SPEC-072's AC-4 on a stand built from one working copy holding T-087, T-088, T-093 and this change: one description of the invented English 47k record. The estimate is about $0.56, from the tokens Terra used on it on 2026-12-03, at $1.25 per million input and $5 per million completion tokens, every request capped at the answer limit. The run goes through the module's recorder (`scenarios/replay_provider.py record`), so every answer body is kept and any failure can be replayed at no cost:
  - The recorder is started as a launch entry of the stand (the project's rule for servers), on a fixed loopback port, here written `PORT`, with the OpenRouter key in its own environment only, loaded as the project's `AGENTS.md` says:

    ```
    uv run --locked python scenarios/replay_provider.py record https://openrouter.ai/api/v1 \
      "$STAND/recordings/ac4-en47k.jsonl" --port PORT --key-env OPENROUTER_API_KEY \
      --counts "$STAND/recordings/ac4-en47k.counts.json" --timeout 900 \
      --partial "$STAND/recordings/ac4-en47k.partial.jsonl"
    ```

    `$STAND` is the stand's own folder, outside every repository, so the recording never enters one. The recorder writes, per request, only the request's digest, its occurrence, the status and the response body; never a request body, a header, the key or an address (its docstring, "record"). The counts file holds counts and digests only.
  - The stand's models file names the recorder as a loopback provider of locality `cloud` that forwards to OpenRouter, and points the text job at it. The OpenRouter provider and its egress rule stay, since a forwarding provider is judged by the rules of what it forwards to (`model_config._target`); the recorder provider has no key of its own:

    ```toml
    [providers.recorder]
    protocol = "chat-completions"
    locality = "cloud"
    base_url = "http://127.0.0.1:PORT/v1"
    forwards_to = "openrouter"

    [jobs.enrich_text]
    use = ["recorder:openai/gpt-6.1-terra"]

    [jobs.enrich_text.request]
    provider = { order = ["PROVIDER"], allow_fallbacks = false, require_parameters = true }
    ```

    `uv run --locked memory-os config check --config …` passes before the run and shows text going to `openrouter` through `recorder`.
  - **The recorder must pass the stream through** (scope). Today it forwards a streamed request without `stream` and replays the finished completion in one burst, so the service would see no progress until the whole answer arrived and would end a long call `first_content_stall` at 120 s. In `record` mode it now:
    - hashes the request without `stream`, as today (`sse_completion.strip_stream`), so digests and occurrences are those a replay computes;
    - forwards `"stream": true` and passes the upstream's events to the service unchanged, as they arrive;
    - when the upstream has sent a finish reason, records one line for the request (digest, occurrence, status and the assembled completion), whether or not the service reads on to the usage chunk and `[DONE]` (the module's transport closes the connection at the finish reason, `model_transport.stream_exchange`);
    - records **nothing** when the service closes the connection before the upstream's finish reason arrives (a stall, an answer past the limit, the deadline, or a halt after an earlier unit failed), and nothing when the upstream ends without a finish reason or sends an error event. It then stops reading the upstream and closes it, and counts the request in the counts file (`abandoned` or `upstream_incomplete`, beside today's `upstream_errors`). So the request the service asks again becomes occurrence 1 of its digest, and a replay serves it at once, as in the run. Recording the cut answer as complete would replay a stall as an answer, and the replay would take another path;
    - a reply that is not 200 (for example HTTP 429, a JSON body, not events) is passed through and recorded with its status and body, as today, and counted neither `abandoned` nor `upstream_incomplete`;
    - a 200 reply that is not an event stream (a JSON body) is recorded and passed through as JSON, as the non-streamed path does (added 2026-12-03);
    - a finish-reason chunk that cannot reach the service because the client has already left is not recorded, although the upstream finished: the service never received it, so run and replay stay in step. A finish recorded in the short window before a write to the client fails stays recorded (added 2026-12-03);
    - **a partial record for analysis** (amended 2026-12-03). An abandoned or incomplete stream also writes one line to a separate partial file, named by a new option `--partial PATH`, never to the recording. Its fields: `request_sha256`, `partial: true`, `attempt` (1 for the first abandoned or incomplete stream of that digest, then 2, …), `ended` (`abandoned`, `no_finish` or `error_event`), `status`, `content` (the content deltas received, joined), `reasoning` (the reasoning deltas received, joined), `content_chars`, `reasoning_chars` and, for an error event, `error`: its status and code and the fixed reason `upstream_error_event`, never the provider's text (the module's rule: codes only, never a message, an address or a path). It holds no key, no request body, no header, no address and no time of the recorder's own, and the file sits beside the recording in the stand's folder, outside every repository. Replay never reads it: `replay` reads only the recording, and `read_recording` refuses any line whose keys are not exactly its own, so a partial line copied into a recording fails loudly. Cost: a runaway's line holds up to the answer limit of content (64,000 characters) plus its reasoning, about 65–200 KB a line; the stand's four runaways would have made about 0.5 MB. It is for analysing runaways only;
    - the assembled completion is the JSON that `sse_completion.stream_of` replays: `id`, `created` and `model` as received, `choices[0].message` with `role` `assistant`, `content` the content deltas joined, and `refusal` when the upstream gave one, and `choices[0].finish_reason` as received. The reasoning deltas and the usage chunk are not kept.
  - **The launch entry and the key.** The recorder's launch entry in `.claude/launch.json` runs a shell that loads the OpenRouter key by the line in the project's `AGENTS.md`, inside that shell, then starts the command above, so the key is never written into the entry, the models file or the recording. `$STAND` names the stand's folder outside every repository.
- **Passes when:**
  - it ends `done / described` within 1,200 s and its note reads back;
  - the recording holds one line per request the description received an answer to; its counts file shows every abandoned or incomplete request and no upstream error; and a replay of the same description through `replay_provider.py replay` serves every request with no unknown digest and gives the same note;
  - the Verifier reports any `TEXT_EDITORIAL_DROPPED`, `TEXT_SOURCE_REVIEW_SUBDIVIDED` and `omitted_optional_fields` above 0.

  A description that never reaches a slip proves the path still works, not the drop; the drops are proved by AC-1, AC-2 and AC-6, and the recording makes any later failure replayable.
- **Trace:** as SPEC-072 AC-4, with the lines above.

### AC-6 · Source review drops an unsupported actor or due and accepts the window (module tests, no cost)

- **Verified by:** `tests/test_text_source_review.py` and `tests/test_review_withholding.py`, a scripted role over a text of 2 review windows:
  - a window whose answer replaces an outcome with an `actor` not in its quotes;
  - the same with a `due`;
  - an answer with both and another, valid item;
  - an answer with an unsupported actor and an unknown row;
  - an answer whose actors and dues are all supported;
  - a speech note's review window (row selectors) whose answer gives an actor not in the cited rows.
  And the recorder's own tests (`scenarios/replay_provider.py`, its test file): a streamed upstream answered in full; a client that closes the connection right after the finish reason, before the usage chunk and `[DONE]`, as the module's transport does; a client that disconnects mid-stream; an upstream that ends with no finish reason; an upstream that sends an error event; an upstream that answers HTTP 429 with a JSON body; and a replay pointed at the recording while the partial file sits beside it.
- **Passes when:**
  - the first three, and the speech case, are accepted at their first request: the qualifier is absent from the item, the rest is applied, `omitted_optional_fields` counts each drop, and no second request or subdivision follows;
  - the fourth is refused for the unknown row and asked again, as today;
  - the fifth gives today's guide and log;
  - the recorder records the full answer, and the answer whose client closed right after the finish reason, as one line each whose `stream_of` replay gives the same content and finish reason; it records nothing in the recording for the mid-stream disconnect, the missing finish reason and the error event, counting them `abandoned`, `upstream_incomplete` and `upstream_incomplete`, and writes one partial line for each (`partial: true`, `ended` `abandoned`, `no_finish`, `error_event`, the content received so far, and for the last the error's status, code and fixed reason `upstream_error_event`, the provider's message text absent although the test's upstream sends one), with no key, request body, header, address or time in any line; after the disconnect it reads no more from the upstream, and a later request with the same digest is recorded as occurrence 1; the 429 is passed through and recorded with its status and body, counted in neither; the replay serves from the recording only and never from the partial file.
- **Trace:** `TEXT_SOURCE_REVIEW_VALIDATED window=… omitted_optional_fields=…`, with no `TEXT_SOURCE_REVIEW_REJECTED check=unsupported_*`.

### AC-5 · The host relays the new lines (module test, no cost)

- **Verified by:** the host-vocabulary collector of the module's tests (`tests/conftest.py`) over AC-1, AC-2 and AC-6.
- **Passes when:** every key of `TEXT_EDITORIAL_DROPPED`, and `omitted_optional_fields` on `TEXT_SOURCE_REVIEW_VALIDATED`, is in `host_vocabulary.json`, no reason is new, and `PipelineProcess.ts` is unchanged.
- **Trace:** none.

## Scope of change

May change, in `apps/mdfy-pipeline`:
- `src/memory_os/text_editorial.py`: `restore_choices` and `_candidates` drop and count instead of refusing as part 1 says, and return the counts beside the choices.
- `src/memory_os/text_synthesis.py`: `_editorial`'s `accept` logs the drop lines, adds `count` to `TEXT_SYNTHESIS_VALIDATED` and refuses `missing_guide` when nothing remains. `missing_guide` becomes reachable from an answer, which SPEC-065 said it was not.
- `src/memory_os/text_source_review.py`: `_materialize` drops an unsupported `actor` or `due` and counts it; `review` reports the count on `TEXT_SOURCE_REVIEW_VALIDATED` (part 6).
- `scenarios/replay_provider.py`: `record` passes a streamed request through as a stream and records the assembled completion, and with `--partial` writes the partial record of an abandoned or incomplete stream to its own file (AC-4).
- Tests: `tests/test_text_editorial.py`, `tests/test_synthesis_retry.py`, the reference copy for AC-3, `tests/test_text_source_review.py`, `tests/test_review_withholding.py` (AC-6), and the recorder's own tests for the streamed record.
- Records: `docs/architecture/MAP.md` (the `text_editorial.py` row), a dated line in SPEC-065 that `unknown_candidate`, `concept_repeated` and `outcome_unreviewed` no longer refuse an answer from the editorial request and that `missing_guide` is reachable, and the task.

Must not change:
- the editorial prompt, schema, plan and hints (the hint of `unknown_candidate` stays for the intermediate selections of no route today, and is no longer sent);
- `_reduce`'s validation; source review other than part 6; discovery; the host (`apps/server`), including `PipelineProcess.ts` and its vocabulary;
- speech's own options other than through the shared `restore_choices`.

## Open questions

- **A decision record — written.** [DEC-079](../decisions/DEC-079-the-final-editorial-drops-a-wrong-id-instead-of-refusing-the-answer.md) records why the final editorial drops instead of refusing, as SPEC-075 does, how that departs from DEC-017's reasoning recorded in SPEC-065, and what keeps it safe.
- [non-blocking] **A guide may come out smaller than the model meant.** A chapter or statement that named only wrong IDs is dropped, so the guide can be a chapter short, where today the description fails. The counts in the log show how often.
- 2026-12-03, Architect: aligned with the product level: the drop rule is SPEC-075's (the wrong ID and what depends only on it; counted; refused only when the guide's own minimums, one chapter and one overview statement, fail), and "Why level 3" states the evidence against the bench's same text.
- 2026-12-03, Architect: DEC-079 written and linked; the decision-record question closed.
- 2026-12-03, Verifier (Claude Opus 5.5): read once against `text_editorial.py` (`build_plan`, `_candidates`, `restore_choices`), `text_synthesis.py` (`_editorial`, `_answered`, `_Guide.validate`, `HINTS`), speech's editorial options (`speech/brief.py`, which reach `restore_choices` only through `_editorial`), SPEC-065, SPEC-075's validation rule, DEC-017 and DEC-079, and the host's relay (`apps/server/src/PipelineProcess.ts`: block `[A-Z_]{1,32}`, `check` and `field` are codes of at most 30 characters; `tests/fixtures/host_vocabulary.json` holds `check`, `field`, `count`, `level`, `first`, `last` and `attempt`). The description of today's refusals is right; the drop rule is SPEC-075's; `missing_guide` is reached through `_Guide.validate` and `_check_of` with its existing hint, so SPEC-065's one retry follows without new code; valid answers take the same path; every new `check` value fits the host's code form; DEC-079 states its departure from DEC-017's reasoning, as SPEC-065 applied it, and the trade-off it keeps (prose over fewer candidates, read again by source review). Nothing blocks. Status `ready`.
  - [non-blocking] **R1 · Overlap in `text_synthesis.py`.** T-088's uncommitted changes and SPEC-075's long route (T-096) edit the same file; `_editorial` is today's route only, so the edits do not meet, but the task should name the order of landing.
  - [non-blocking] **R2 · AC-4's time.** "Within 1,200 s" holds under SPEC-072's provisional rule for 4 windows; if SPEC-075's rule lands first the logged T is 1,280 s. "Within its logged T" would hold either way.
  - Wording fixed on this reading: part 1's concept bullet now drops a foreign or repeated `concept_support` ID one by one and a grounded concept only when no support is left, as DEC-079 says, and names a repeated plain concept label; AC-1's "per slip of the table" now names the kinds of slip of part 1 (there is no table of slips).

- 2026-12-03 · Logs, as built (Implementer): `count` is written on `TEXT_SYNTHESIS_VALIDATED` only when something was dropped, so a valid answer's line is unchanged; a repeated `concept_support` ID is logged `check=concept_repeated field=concept_support` (a code the vocabulary already holds); a chapter dropped as `no_candidate_left` counts the facts it named in `omitted_facts`.
- 2026-12-03, Architect: part 2 added after T-088's AC-4 failed a third time (`model_budget`): source review drops an actor or due that is not literally in its quotes, counts it in `omitted_optional_fields` and accepts the window; every other review check keeps refusing; AC-4 runs through the module's recorder, which must pass the stream through; new AC-6. Basis: `s9_review_times.py`, `s10_review_drop_effect.py`. Status back to `draft` for a confirmation reading of the new part; DEC-079 extended.
- 2026-12-03, Verifier (Claude Opus 5.5), confirmation reading of part 2 (part 6, AC-4's recorder, AC-6, DEC-079's new section), against `text_source_review.py` (`_materialize`, `_apply`, `withhold`, `unreviewed_limit`, `review`), `_Guide.outcome`, `scenarios/replay_provider.py`'s own text and code, `scenarios/sse_completion.py`, `model_transport.stream_exchange` and `model_config.py`; the figures are left to their own verifier. Part 6 holds: `_materialize` raises `unsupported literal actor|due` only there (`text_source_review.py:316-321`), synthesis drops the same fault and counts it as `omitted_optional_fields` (`_Guide.outcome`), a quote that is not found still refuses, `withhold` and `unreviewed_limit` are untouched (fewer refusals only leave fewer passages unreviewed), and `omitted_optional_fields` is relayed (`host_vocabulary.json` and `PipelineProcess.ts`). The models-file block is valid by SPEC-064's code: a loopback `cloud` provider needs `forwards_to` (`proxy_without_forwards_to`), the target must be a non-loopback `cloud` HTTP provider (`forwards_to_invalid`), a loopback cloud provider needs no key (`model_config.py:837`), and egress is judged by the target (`_target`); `forwards_to = "openrouter"` needs the stand's OpenRouter provider to be named `openrouter`. The recorder writes only the digest, occurrence, status and response body, the counts file counts and digests, and `$STAND` keeps the recording outside every repository. Replay mode and the existing fixtures are untouched by a change to `record` alone, and the digest stays that of the body without `stream`. One finding blocks; status stays `draft`.
  - Wording fixed on this reading: "Must not change" said "source review", which part 6 changes, and now says "source review other than part 6"; AC-5 now runs over AC-6 too and names `omitted_optional_fields`.
- 2026-12-03, Architect: applied the figure check of part 6 (wording only): the refusal rate on the bench stated for the runs that log it (67 of 136, 49%) and for all runs (67 of 242, 28%); the 66 descriptions are 16 bench runs and 50 stand operations; 3 of 6 runaways saved, all on the stand; the third run's 450–500 s marked as an estimate.
- 2026-12-03, Architect: answered R3 (the recorder records only answers the upstream finished; an abandoned or incomplete stream is counted and not recorded, the upstream read stopped; the assembled completion's fields named; recorder tests added), R4 (speech review follows part 6, one speaker-label case added to AC-6) and R5 (the launch entry loads the key inside its own shell). Status `draft` for the confirmation reading.
- 2026-12-03, Verifier (Claude Opus 5.5), confirmation of R3–R5: the changed lines were read against `scenarios/replay_provider.py`, `scenarios/sse_completion.py`, `model_transport.exchange` and `stream_exchange`, and `text_source_review.py`. R3 is answered: only an answer the upstream finished is recorded, an abandoned or incomplete stream is counted and not recorded with the upstream read stopped, and occurrences stay in step with a replay. The assembled completion (`id`, `created`, `model`, `choices[0].message` with `role`, the joined `content` and any `refusal`, and `finish_reason`) is exactly what `stream_of` reads, and what the transport's non-streamed path reads, so it replays both ways; the recording line keeps its four keys, so `read_recording` and the existing fixtures are unchanged. R4 and R5 are answered. The answered lines of R3–R5 are removed; the specification was corrected by 7 findings over its readings (R1–R7, only R3 blocking). Nothing blocks. Status `ready`.
  - Wording fixed on this look: the recorder records a request once the upstream's finish reason has arrived, not at `[DONE]`, and records nothing only when the service closes before that finish reason. As first written, "ends with a finish reason and `[DONE]`" beside "closes the connection before the upstream finishes" would have recorded nothing for every normal answer, since `model_transport.exchange` closes the connection right after the finish reason.
- 2026-12-03, Architect: small amendment, status kept `ready`: the recorder also writes a partial record for an abandoned or incomplete stream to a separate file (`--partial`), for analysing runaways only, never read by replay (its fields, its size and why it cannot be mixed up named); R6 answered (a recorder test of a client that closes right after the finish reason); R7 answered (a non-200 reply is passed through and recorded as today, counted in neither).
- 2026-12-03, Verifier (Claude Opus 5.5), confirmation of the amendment: the partial record, R6 and R7 were read against `scenarios/replay_provider.py` (`read_recording` refuses any line whose keys are not exactly `request_sha256`, `occurrence`, `status`, `body`, so a partial line cannot pass as a recording line; `replay` reads only the recording) and `model_transport.exchange` (a non-200 reply is a JSON body the transport refuses at once, so passing it through and recording it as today keeps a replay in step). The partial file stays in the stand's folder, holds no key, request body, header, address or own time, and its cost is stated. R6 and R7 are answered and their lines removed. Not blocking: an error event's message is written "as sent", and an upstream message could name a provider or a URL; the Verifier of AC-4 reads the partial file before it is kept. Wording fixed: the scope's line for `replay_provider.py` now names `--partial`. Status stays `ready`.
- 2026-12-03, Architect: the partial line's `error` holds the error event's status, code and the fixed reason `upstream_error_event`, never the provider's text (the module's rule: codes only); AC-6's error-event test checks that the provider's message is absent. Status kept `ready`.
- 2026-12-03, Architect: two recorder lines added, status kept `ready`: a 200 reply that is not an event stream is recorded and passed through as JSON (opus finding N1); a finish-reason chunk that cannot reach a client that has already left is not recorded, while a finish recorded before a write fails stays recorded (sonnet finding 3, opus nit n1).
- 2026-12-04, Orchestrator: second pass of the repository's rule on what it holds, before the commit: the owner's consent to runs, spend caps, the names of serving providers and "on the machine" are written in general terms. No criterion, figure of a result, design or status changed.
