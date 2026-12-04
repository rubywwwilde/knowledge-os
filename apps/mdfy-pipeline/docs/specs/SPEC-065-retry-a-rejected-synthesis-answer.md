---
id: SPEC-065
title: Retry a rejected synthesis answer once, with a hint for its check
roadmap: R-04
status: ready
created: 2026-11-30
updated: 2026-12-04
---

## What we build

A description no longer ends `section_map_invalid` because the model returned one invalid answer to one synthesis request. The rejected request is asked once more, with the same rows and schema and a fixed hint that names the violated rule. A second rejection ends the description as it does today. The task is [T-083](../../tasks/done/T-083-retry-a-rejected-synthesis-answer.md).

**The failure.** On 2026-11-30 DeepSeek V4.1 Flash was measured as the text role, with reasoning switched off, on invented inputs, through the unchanged pipeline at `f0611d8`. Seven of 24 descriptions failed. Each failure was one rejected synthesis answer with no second attempt:

- `chapter_references` 3. A chapter listed `fragment_ids` its evidence did not cover, for example `[0-1, 0-2]` with evidence only from `0-1`.
- `required_evidence` 3. A required evidence reference did not exist.
- `answer_format` 1. The answer could not be read as JSON.

Two of the seven were intermediate rounds (`final_round=0`) of the 1:53:24 long reading. The other five were final rounds of text notes: book-2 twice, mail-1 twice and doc-2 once. In each log `TEXT_SYNTHESIS_REJECTED` is followed directly by `DESCRIPTION_FAILED` or `MEDIA_BOUNDARY_FAILED`. Discovery and source review already retry, and they absorbed all 12 of Flash's review rejections. `gpt-6.1-terra` had 0 synthesis rejections in 24 descriptions. The measurement and its raw bodies stay outside the repository.

### The code today (read at `06517fd`; `src/` is unchanged since `f0611d8`)

- `text_synthesis.py` sends three request types, each through `_ask_logged`, which calls `SectionModels._ask`:
  - `_reduce(final=False)`, an intermediate request, reached through `_reduce_intermediate`;
  - `_reduce(final=True)`, the final request;
  - `_editorial`, from level 2 on.
- A rejected answer logs `TEXT_SYNTHESIS_REJECTED reason=section_map_invalid check=…` at importance 4 and raises `ModelError("section_map_invalid")`. The checks are:
  - from `_check_of`: `shape`, `required_evidence`, `chapter_references` and `missing_guide`;
  - from `text_editorial`: `unknown_candidate`, `candidate_reused`, `concept_repeated` and `outcome_unreviewed`;
  - from `_ask_logged`: `answer_format`, for an answer the request layer could not parse (`model_answer_invalid` in `_ask_once`).
- `missing_guide` cannot be reached from an answer today. The final, editorial and speech-capped schemas require at least one chapter and one overview statement, and `_check_shape` rejects an empty list as `shape` before validation. Validation and `restore_choices` never drop a chapter or an overview statement. SPEC-017 tests this code through `_check_of` alone.
- Validation keeps state per request. `_Guide` collects omitted counts and used evidence, and `restore_choices` adds `omitted_facts` to the editorial plan's `indexes`. Both are made once before the answer is checked.
- `_ask_once` appends `SHEET_EVIDENCE_PROMPT` to the system text for `xlsx` and `csv`, below `_ask`.
- The `section_map_limit` codes are `contribution_limit`, `record_limit` and `no_progress`. They are not answer rejections, and `_reduce_intermediate` handles them by subdivision or failure.
- `_ask` re-dispatches once on `model_unreachable` (SPEC-017). Every dispatch passes the gates of `_ask_once`: 128 calls (`TEXT_CALLS`), the 1,200 s describe deadline and at most `min(90 s, time left)` per call. A gate that refuses ends the description `model_budget`.
- An intermediate request that times out is subdivided. A truncated answer ends `model_answer_truncated`.
- The source review (`text_source_review.py`) retries its rejected answer with a fixed text and a hint chosen by the error. It logs `attempt` 1 or 2 on every `SECTION_MODEL_REQUEST` and `TEXT_SOURCE_REVIEW_REJECTED`, and it logs no `SECTION_MODEL_RETRY` for the answer retry.
- The speech dispatcher (`speech/guide.py`, `_Dispatch.ask`) appends `_SPEECH_BASE` or `_SPEECH_PROMPT` to every system text. Which one it appends depends on whether `ACTION_RULE` is already in that text.
- PDF reduction (`SectionModels.synthesize`) is a separate path. It has no check codes and no `TEXT_SYNTHESIS_REJECTED`.

### The rule

Every answer to an intermediate, final or editorial synthesis request that is rejected with `reason=section_map_invalid` gets **one second attempt**. This covers all nine checks above, `shape` included, on native text and speech alike.

- **The second request.** It has the same user message and the same schema. Its system text is the first request's system text, with every part the first had (speech options included), followed by the retry text and the hint for the check of the first rejection.
  - On speech the dispatcher still appends its suffix after that. No hint contains `ACTION_RULE`, so the suffix choice does not change. For `xlsx` and `csv` the request layer's sheet text follows in the same way. In dispatched form the retry text and hint therefore come before these suffixes.
  - **The second answer is validated from the same starting state as the first.** It gets a fresh `_Guide` and the editorial plan's `indexes` as `build_plan` made them. Nothing counted for the rejected answer reaches `TEXT_SYNTHESIS_VALIDATED`, `models.fact_counts` or `HEADER_FACTS_PUBLISHED`. Omitted facts, evidence, concepts and outcomes are such counts.
  - No source text and no answer text enters the retry. The retry text depends only on the check, so the dispatched digest of a second request can be computed from the log.
- **The retry text**, with `{check}` the closed code and `\n` one line feed:
  > `\nThe previous answer to this same request was rejected (check: {check}). Answer again in full for the same rows, following the schema and every stated limit.`
- **The hint**, one per check. It follows the retry text after one space:

| Check | Hint |
|---|---|
| `answer_format` | Return one JSON object that follows the response schema, with no text, markup or code fence before or after it. |
| `shape` | Give every required field and no other, keep each list within its stated minimum and maximum number of items, use only the listed choice values, and keep every text non-empty, free of control characters and within its stated length. |
| `required_evidence` | Cite in each chapter and each overview statement only reference IDs that appear as keys of a quotes dictionary in this request, copied exactly. Never invent, shorten or alter a reference ID. |
| `chapter_references` | Set each chapter's fragment_ids to exactly the fragment IDs of its evidence (the prefix of each reference ID before the colon): every listed fragment needs at least one cited reference, every cited reference's fragment must be listed, and each fragment ID is listed once. Drop a fragment you do not cite, or cite a reference from it. |
| `missing_guide` | Give at least one chapter and at least one overview statement, each supported by reference IDs sent with this request. |
| `unknown_candidate` | Select only candidate IDs, concept labels and concept_support quote IDs offered in this request for the chapter candidates you selected, copied exactly, each at most once in a list. An overview statement may cite an agreement candidate only when it carries source_quotes. |
| `candidate_reused` | Use each chapter candidate in only one chapter. |
| `concept_repeated` | Give each concept label once per chapter: a grounded_concepts label must not repeat a label in concepts or another grounded_concepts entry. |
| `outcome_unreviewed` | Select an agreement, or an action with no named actor, as an outcome only when its candidate carries source_quotes; otherwise leave it out of outcomes. |

- **A valid second answer** is validated, logged and used exactly as a valid first answer would be.
- **A second rejection** logs its `TEXT_SYNTHESIS_REJECTED` and raises `ModelError("section_map_invalid")`, as today. The description then fails with the same reason and stage, keeps its base and makes no further synthesis request.
- **What is not retried.** Only a rejected answer gets the second attempt. Every other outcome of a first or second request is handled as a first request is handled today:
  - `model_answer_truncated`, `model_timeout` (an intermediate timeout is still subdivided, and each part starts again at attempt 1), `model_refused` and `model_budget`;
  - `model_unreachable` after its one re-dispatch;
  - the `section_map_limit` codes;
  - the coverage check in `_synthesize_text`.
- **Bounds.** A synthesis request costs at most 2 answers, and so at most 4 dispatches with the transport re-dispatch. Every dispatch passes the existing gates and counts against the 128 calls and the 1,200 s deadline, and each dispatch lasts at most `min(90 s, time left)`. A second request that a gate refuses ends `model_budget`, as any request does today. No limit changes. In the measurement Flash's synthesis calls took 14–55 s, and its long reading spent 260–341 s and 16–18 calls before it failed.

### SPEC-011 AC-6 is amended

SPEC-011 AC-6 says that an over-cap final answer fails `section_map_invalid`. An over-cap answer is `check=shape`, which this rule retries. The controlled provider (`scenarios/speech_controlled_provider.py`) tampers with the first final or editorial answer only. With the retry, today's AC-6 replay would therefore end `done`. The criterion is amended rather than kept by excluding `shape`, because a cap is enforced on the second answer just as on the first.

The amended text: *an over-cap final answer, returned to the request and to its one retry, fails `section_map_invalid` after exactly two final (or editorial) requests and keeps the base. An over-cap answer returned once is retried and the description is done.*

The over-cap modes of the controlled provider gain `--tamper-answers N`, which tampers the first N final or editorial answers. The default of 1 is today's behaviour. `scenarios/check_speech_failure.py` runs the failing case with N = 2. The Orchestrator adds a dated amendment line under SPEC-011 AC-6 that points here; this is not part of the build. SPEC-017's sentence "Out: intermediate, final and editorial synthesis" is superseded for synthesis by this specification, which is the opt-in DEC-017 foresaw. PDF reduction stays out.

### Logs

No new event and no new key. `attempt` is already on the host's allowlist (`PipelineProcess.ts`).

- **On every synthesis request** (intermediate, final and editorial, not review), `SECTION_MODEL_REQUEST`, `SECTION_MODEL_RETURNED`, `SECTION_MODEL_FAILED` and `SECTION_MODEL_RETRY reason=model_unreachable` carry `attempt=1` or `attempt=2`, as the source review's lines do. The first request carries `attempt=1`, so a run with no rejection logs one key more on these lines and nothing else differs.
- **`TEXT_SYNTHESIS_REJECTED reason=section_map_invalid`** carries `attempt`:
  - with `attempt=1` it is logged at importance 8, since it no longer ends the step;
  - with `attempt=2` it keeps importance 4;
  - its other keys are unchanged.
- **The `section_map_limit` forms** of `TEXT_SYNTHESIS_REJECTED` are unchanged.
- **No `SECTION_MODEL_RETRY`** is logged for the answer retry. The rejection with `attempt=1`, followed by a request with `attempt=2` and the same `level`, `first`, `last`, `final_round` and `editorial`, tells it.
- **The shared trace sample** `tests/fixtures/speech_v2/trace_events.txt` gains `attempt=2` on its `TEXT_SYNTHESIS_REJECTED` line, which stays at importance 4. In `tests/test_speech_trace_sample.py`, `attempt` joins the optional keys of that event, because its `section_map_limit` forms do not carry it.

### Choices

- **Retry every `section_map_invalid` check, `shape` included (taken).** This costs one call per rejected request. It changes SPEC-011 AC-6 as stated above.
- **Retry all but `shape`.** This keeps AC-6 word for word. But a shape slip (Flash had one in review) would stay fatal for no reason the rule needs. Not taken.
- **Repair in code.** Code could set `fragment_ids` from the evidence, or drop unknown references. This costs no call. But the chapter's summary was written over the fragments it listed, so a repair would publish prose over fragments it does not cite. It would also change validation, which this specification keeps. Not taken; this is the reason DEC-017 rejected dropping records.
- **A hint that names the offending chapter or reference.** This is more precise. But it puts answer content into the prompt, and the retry digest could no longer be computed from the log. Not taken; the hints follow the review route's fixed hints (SPEC-062).
- **Subdivide an intermediate group on rejection, as on a timeout.** This costs more calls, and it cannot help a final or editorial request. Not taken.

## Acceptance criteria

**Inputs.** All inputs are invented. Notes, logs, request bodies and provider records stay outside the repository; only counts, digests and verdicts enter it.

### AC-1 · A rejected synthesis answer is asked again once, with its check's hint, and a valid second answer is used

- **Verified by:** module tests through `synthesize_text` with a scripted model. Each test rejects the first answer of one request and answers the second validly. The cases:
  - each of the eight checks an answer can reach, all but `missing_guide`, at least once;
  - each of intermediate, final and editorial at least once;
  - one final request with the speech options (`SpeechBrief`), sent through the speech dispatcher;
  - one editorial rejection raised after `restore_choices` has counted an omitted fact, and one final rejection raised after `_Guide` has counted an omission;
  - for `missing_guide`, a test of the code's choice of retry text and hint for the error `missing required guide`, as SPEC-017 tests its code.
- **Passes when:**
  - The second request has the same user message and the same schema as the first.
  - Its `_ask`-level system text equals the first's, followed by the retry text with that check, one space and the table's hint for that check. On speech the dispatched text then ends with the same dispatcher suffix as the first request's.
  - The description completes, and its guide is the one the second answer gives.
  - The counts of its `TEXT_SYNTHESIS_VALIDATED` and of `models.fact_counts` equal those of a run where the same valid answer comes first.
  - Exactly two requests are made for that range.
- **Trace:** `TEXT_SYNTHESIS_REJECTED reason=section_map_invalid check=<check> attempt=1` at importance 8, then `SECTION_MODEL_REQUEST attempt=2` with the same `level`, `first`, `last`, `final_round` and `editorial`, then `TEXT_SYNTHESIS_VALIDATED`. No `SECTION_MODEL_RETRY` comes between them.

### AC-2 · A second rejection fails as today, and nothing but a rejected answer is retried

- **Verified by:** module tests with a scripted model, and the existing tests that assert `section_map_invalid` with a model that always returns the same invalid answer, unedited except where they count synthesis calls or events.
- **Passes when:**
  - **Two rejections.** The step raises `ModelError("section_map_invalid")` after exactly two requests for that range and sends no third. The description fails with the same reason and stage as today (`DESCRIPTION_FAILED phase=synthesis`, or `MEDIA_BOUNDARY_FAILED stage=speech_description_synthesis`), and the base is kept byte for byte.
  - **Errors that are not rejections.** A truncated final answer still ends `model_answer_truncated` after one request (SPEC-017 AC-2). A timed-out intermediate is still subdivided with no same-size request. `model_refused` and `model_budget` end the step with no second attempt.
  - **Transport re-dispatch.** `model_unreachable` gets its one re-dispatch, with the same `attempt` value as the request it repeats.
  - **Limit codes.** The `section_map_limit` codes behave as today.
- **Trace:** `TEXT_SYNTHESIS_REJECTED attempt=1`, then `TEXT_SYNTHESIS_REJECTED attempt=2` at importance 4, then the terminal failure event and the retained-base commit.

### AC-3 · The retry counts against the existing limits

- **Verified by:** module tests in which a first answer is rejected when the 128th call has been used, and when the describe deadline has passed.
- **Passes when:**
  - The second request is refused by the gate. The description ends `model_budget`, and the provider receives no request beyond 128.
  - Each second request's timeout is `min(90 s, time left)`.
  - `TEXT_CALLS`, `DESCRIBE_SECONDS` and the per-call limits are unchanged.
- **Trace:** `TEXT_SYNTHESIS_REJECTED attempt=1`, then the `model_budget` terminal event, with no `SECTION_MODEL_REQUEST attempt=2`.

### AC-4 · A description whose every answer is valid sends the same requests and publishes the same note

- **Verified by:**
  - **Module.** With scripted valid answers, the system text, user message and schema of every synthesis request are digested and compared with the digests taken from `06517fd`. The cases are native text with intermediate, editorial and final rounds, and speech with its options. `tests/test_speech_native_unchanged.py` passes unedited, and so does `uv run --locked pytest` overall.
  - **Live replay.** At `06517fd`, record with `scenarios/replay_provider.py record` on `gpt-6.1-terra` one description each of the invented `meeting-1.md` (SHA-256 `57294dcb…`) and `voice-message.wav` (`109bf426…`). A recording in which `TEXT_SYNTHESIS_REJECTED` occurs is made again. Then replay it on this change, on a fresh instance with the same configuration.
- **Passes when:**
  - The module digests are equal.
  - The replay provider counts 0 unknown requests and as many requests as were recorded.
  - Both published note digests are equal to the recorded run's.
- **Trace:** in the replay, no `TEXT_SYNTHESIS_REJECTED`. Every synthesis `SECTION_MODEL_REQUEST` carries `attempt=1`.

### AC-5 · SPEC-011 AC-6 holds as amended: an over-cap final answer given twice fails, given once is absorbed

- **Verified by:** `scenarios/check_speech_failure.py` on the fictional meeting through the real service, with the controlled provider forwarding to the real model.
  - Run `over-cap-overview` and `over-cap-chapters` with `--tamper-answers 2`.
  - Run `over-cap-overview` once more with `--tamper-answers 1`.
  - Run the other AC-6 cases as they are.
- **Passes when:**
  - **Tampered twice.** Each case fails `section_map_invalid`, the provider tampered exactly 2 answers, the base is kept byte for byte and no partial guide is published.
  - **Tampered once.** The description is `done`, the provider tampered exactly 1 answer, and the host and `read_note` accept the note.
  - **Other cases.** Every other AC-6 case keeps its outcome.
- **Trace:**
  - Tampered twice: `TEXT_SYNTHESIS_REJECTED check=shape attempt=1`, then `attempt=2`, then `MEDIA_BOUNDARY_FAILED stage=speech_description_synthesis reason=section_map_invalid`.
  - Tampered once: `TEXT_SYNTHESIS_REJECTED check=shape attempt=1`, then `TEXT_SYNTHESIS_VALIDATED`.

### AC-6 · DeepSeek V4.1 Flash is measured again on the items that failed

- **Verified by:** the stand of the 2026-11-30 measurement with this change and no other change.
  - **Service.** A standalone service with one worker and a fresh instance.
  - **Text role.** It points at the measurement's loopback recording proxy. The proxy forwards to `deepseek/deepseek-v4.1-flash` through OpenRouter, with the same routing and with `reasoning: {enabled: false}`, and keeps request and answer bodies.
  - **Speech.** The speech text role names the same recipient, and the long reading is on its allow list.
  - **Items.** Two descriptions each of `book-2.md` (`76744deb…`), `mail-1.md` (`1c58c079…`) and `doc-2.html` (`90021115…`), and of the T-080 long reading (`8cf974b2…`). That makes 8 descriptions.
  - **Second run.** Run 2 is a reprocess. For the reading it is describe-only, reusing the transcript (SPEC-011 AC-8).
- **Passes when:**
  - **Every first rejection gets its retry.** Each `TEXT_SYNTHESIS_REJECTED reason=section_map_invalid attempt=1` is followed by exactly one synthesis request with `attempt=2` for the same range, before any other synthesis request.
  - **No description ends after one rejection.** No description ends `section_map_invalid` at synthesis after a single rejection.
  - **The second request is exact.** From the proxy's bodies, each second request differs from its first only in the system message. The difference is the retry text and the hint for the logged check, inserted where "The rule" says.
  - **Limits.** Every description stays within 128 calls and 1,200 s. No call lasts beyond its own limit: 120 s for discovery and 90 s for every other request. The figures are reported, and an end with `model_budget` is reported with them.
  - **Readers.** Every described note is accepted by the module's reader for its kind: `compact_note_reader` for text, `speech_note_reader` for the reading.
  - **Report, which does not decide this criterion.** Model behaviour decides these figures; the mechanism above decides the criterion.
    - Descriptions done out of 8, against 1 of 8 on 2026-11-30 (doc-2 run 1).
    - Synthesis rejections by check and attempt, and how many first rejections the retry cured.
    - Enrich seconds and calls per description, and the long reading's time against 1,200 s.
    - Source review and discovery rejections, compared with the 2026-11-30 run.
- **Trace:** per description, correlated by digest and epoch:
  - each `SECTION_MODEL_REQUEST` and `SECTION_MODEL_RETURNED` with `phase` and `attempt`;
  - `TEXT_SYNTHESIS_REJECTED` with `check` and `attempt`;
  - `TEXT_SYNTHESIS_VALIDATED`;
  - then `RESULT_COMMITTED step=describe`, with `done`, or with the failure reason after a second rejection.

### AC-7 · The log alone tells each retry, and the host keeps it

- **Verified by:**
  - **Story from the log.** From the service logs of AC-5 and AC-6 alone, the Verifier writes, for each rejected synthesis request, which request it was (level, range, final or editorial), the check, the retry and its outcome. The Verifier then compares that account with the provider records and the stored outcome.
  - **Tests.** The module's trace-sample test and the host's `apps/server/src/Pipeline.test.ts` run with the updated sample line.
  - **Leaks.** The logs are searched for 10 distinctive phrases of the invented inputs.
- **Passes when:**
  - The account matches the records.
  - Both tests pass, and the host relays `TEXT_SYNTHESIS_REJECTED` with `attempt`.
  - None of the 10 phrases is found in a log.
- **Trace:** as in "Logs".

### AC-8 · On gpt-6.1-terra the long items keep their time and budget, and the long reading keeps SPEC-062's limit

The request asks for a Terra run that shows no loss of time or budget. AC-4 proves this only for two short items, and only by replay.

- **Verified by:** the AC-6 stand on this change, with both the text role and the speech text role set to `gpt-6.1-terra` at OpenAI, through the same recording proxy, as the 2026-11-30 Terra lane was set. Its items are the same 8 descriptions as AC-6. Run 2 is a reprocess, and for the reading it is describe-only.
- **Passes when:**
  - **The long reading keeps SPEC-062's limit.** Both of its descriptions are `done`. Each takes under 1,200 s from the describe unit's start to its commit and makes at most 128 calls. `model_budget`, or any bound exceeded, fails the criterion.
  - **The retry adds only its own requests.**
    - In every description, the synthesis requests with `attempt=2` match the `TEXT_SYNTHESIS_REJECTED reason=section_map_invalid attempt=1` lines one to one.
    - A description with no such rejection has no `attempt=2` synthesis request.
  - **The other items.** The other six descriptions are `done` within 128 calls and 1,200 s. Each is accepted by `compact_note_reader`.
    - Some descriptions may end otherwise. Each is traced by its codes, and one caused by this change fails the criterion.
    - A description whose end lies outside this change is run once more. An example is `model_unreachable` after its re-dispatch. Both runs are reported.
  - **Calls.** No call lasts beyond its own limit.
  - **Report, which does not decide this criterion.** With unchanged requests (AC-4), time is the model's own.
    - Enrich seconds and calls per description, against the Terra lane of 2026-11-30:
      - long reading 744.6 s with 23 calls, and 686.2 s with 21;
      - mail-1 329.7 s and 350.8 s;
      - book-2 91.9 s and 69.3 s;
      - doc-2 82.5 s and 89.1 s.
    - Synthesis rejections by check and attempt. There were 0 on 2026-11-30.
- **Trace:** as in AC-6, and for the reading also SPEC-062 AC-1's chain up to `RESULT_COMMITTED step=describe outcome=done`.

## Scope of change

**May change:**

- `src/memory_os/text_synthesis.py`:
  - the two-attempt rule in `_reduce` and `_editorial` (and `_ask_logged`);
  - the retry text and the nine hints;
  - `attempt` on the synthesis request facts and on `TEXT_SYNTHESIS_REJECTED`;
  - importance 8 for `attempt=1`.
- **Tests.**
  - New cases, in `tests/test_text_synthesis.py`, `tests/test_text_editorial.py` or a new test file.
  - Existing tests in any file, only where they count synthesis requests or events, or script the answer that follows a rejected synthesis answer. Examples are `tests/test_header_facts.py`, `tests/test_speech_guide_v2.py` and `tests/test_door*.py`. No expected outcome changes, except under SPEC-011 AC-6 as amended.
  - The shared trace sample line, and the optional keys in `tests/test_speech_trace_sample.py`.
- **Acceptance tooling.** `--tamper-answers N` in `scenarios/speech_controlled_provider.py`, and the over-cap expectations in `scenarios/check_speech_failure.py`.
- **Records.** The map's line on synthesis, the scenario record, and the dated amendment line under SPEC-011 AC-6, written by the Orchestrator.

**Must not change:**

- **The request layer and the limits.**
  - `section_models.py`: `_ask`, `_ask_once`, its gates and `TEXT_CALLS`.
  - `model_transport.py`.
  - `model_roles.py`, including `CALL_SECONDS` and `DISCOVERY_CALL_SECONDS`.
  - `DESCRIBE_SECONDS` in `door_steps.py`.
- **First requests.** Every first synthesis request, byte for byte: `PROMPT`, `INTERMEDIATE_PROMPT`, `FINAL_PROMPT`, `text_editorial.PROMPT`, the speech options and dispatcher suffixes, and every schema.
- **Validation.** `_Guide`, `_check_shape`, `restore_choices`, the check codes and their mapping, and evidence and fact rules.
- **Other paths.** Discovery and its recovery, the source review, PDF reduction, the direct summary and the catalog request.
- **Recovery in synthesis.** Subdivision on `model_timeout` and `section_map_limit`, and the truncated-answer rule.
- **Outcomes and notes.** Failure reasons and stages, and the base kept on failure. The host's reason list gains nothing. Published and stored notes and the wire formats are unchanged.

**Has to keep working:** every accepted criterion of SPEC-011 (AC-6 as amended), SPEC-017 and SPEC-062, `uv run --locked pytest`, and `pnpm check` and `pnpm test` at the repository root.

## Open questions

- [non-blocking] PDF reduction (`SectionModels.synthesize`) has no check codes and no retry. It was not seen to fail in the measurement. It needs a specification of its own if it does.
- [non-blocking] The pipeline sends no reasoning field. AC-6 relies on the measurement's proxy to switch Flash's reasoning off. A model setting for this is a separate change. Resolved by T-082 (SPEC-064, 2026-12-01): a job's `request` extras in the models file carry `reasoning`, and the retry's second request goes through the same job and extras as the first.
- [non-blocking] Two runs of four items are a small sample. AC-6 therefore requires the mechanism and only reports the done rate and the cure rate by check.
- [non-blocking] `scenarios/speech_egress_audit.py` marks a second attempt for review requests only. A synthesis retry appears there as one more intermediate, final or editorial request. AC-6 and AC-8 read the retry from the proxy's bodies and the log, so the audit is left as it is.

Read on 2026-11-30 by one Verifier; corrected by 11 findings (3 blocking).

## After the rebase onto the models file (2026-12-01)

The change was moved onto the main that holds T-082 (SPEC-064) and T-081. `_ask_logged` is replaced by `_answered`; the section "The code today" describes the code as read when this specification was written. A later run of AC-6 sets reasoning in the text job's `request` extras of the instance's models file; the requests still go through the loopback recording proxy, declared as a `cloud` provider with `forwards_to`, so that its bodies judge the exact second request. A transport check that has no hint of its own is logged with its own code and gets the hint of `answer_format`; no such check reaches synthesis today. The acceptance criteria are unchanged.

- 2026-12-03 · In-place pointer (Implementer of [SPEC-077](SPEC-077-the-editorial-answer-keeps-what-it-may-and-drops-what-it-may-not.md)). From the final editorial request `unknown_candidate`, `concept_repeated` and `outcome_unreviewed` no longer refuse an answer: the slip is dropped and counted (`TEXT_EDITORIAL_DROPPED`), and `missing_guide` is reachable from an answer when no chapter or overview statement remains. `candidate_reused` still refuses.
- 2026-12-04, Architect: wording made general under the repository's rule on what it holds: the measurement of 2026-11-30 is stated as what was measured, not as anyone's choice. Status and design unchanged.
