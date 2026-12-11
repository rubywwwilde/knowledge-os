---
id: SPEC-078
title: A window, synthesis or review answer keeps what is valid, and a runaway window answer is stopped early
roadmap: R-07
status: ready
created: 2026-12-04
updated: 2026-12-04
---

> **Frozen (product decision 351, 2026-12-07).** Its code was not merged into this branch. Harness Enrich ([SPEC-081](../specs/SPEC-081-enrich-with-the-harness-and-check-the-note-against-the-source.md)) carries Enrich forward, so no further work is done on this record. It is kept as history; do not build from it.

## What we build

Enrich on a Flash-class model with reasoning off failed 18 of 33 finished descriptions on 2026-12-04. With the window guards of this specification, the remaining failures move to synthesis and source review. The owner extended T-099 to them on 2026-12-04 (translation): "Yes, include synthesis".

This change does four things:

- **Runaway answers.** A window answer that runs away is stopped early: by a cap from its window's size, and by a repetition measure.
- **Window answers.** Today's path first: a rejected window answer is asked again and the window split, as today. Only the answer whose rejection today ends the description, a part's last allowed answer, has its invalid items dropped and counted instead of being refused. An answer that cites too little of its window is refused, wherever it comes.
- **Synthesis answers.** Retry first, then drop. A rejected answer is asked again once, as today. Only when the second answer is rejected too, where today the description fails, is an over-long text cut back to a whole sentence and a reference that was not offered dropped.
- **Review answers.** Retry first, then drop. A rejected answer is asked again, subdivided and left unreviewed, as today. Only the passage that today ends the description, past `unreviewed_limit`, keeps its second answer: its invalid changes, and its evidence links whose quote is not in the source, are dropped.

Each drop is counted in the log. An answer is refused only when what is required cannot be kept or nothing usable is left: the same rule as [SPEC-077](SPEC-077-the-editorial-answer-keeps-what-it-may-and-drops-what-it-may-not.md).

Every rule reads counts, sizes, shapes and identifiers. None reads a word of the document, uses a word list, or names a model. A drop acts only where today's description fails: a window part's last allowed answer, a second synthesis answer, and the review passage past its limit. Never where a retry, a split or a subdivision could still finish. So a valid answer is never changed, and wherever Terra, or any model, finishes today, its notes are unchanged. No Terra answer on record reaches a drop, and Terra's notes stay byte-identical.

The task is [T-099](../../tasks/done/T-099-enrich-works-on-a-flash-class-model.md). The choices are in:

- [DEC-080](../decisions/DEC-080-a-window-answer-is-stopped-by-a-cap-from-its-window-and-a-repetition-measure-and-keeps-its-valid-items.md) for windows;
- [DEC-081](../decisions/DEC-081-a-synthesis-or-review-answer-drops-an-invalid-part-instead-of-being-refused.md) for synthesis and review.

Every figure comes from recorded answers of 2026-12-03 and 2026-12-04, all on invented data:

- the Flash measurement (78 text discovery answers, 13 abandoned streams);
- the T-099 window bench, on Flash and on a local Qwen-class model;
- Terra's AC-4 recordings of SPEC-077;
- the T-088 bench (2,421 Terra text discovery answers).

Each figure names the Architect's script that reproduces it. The scripts and the evidence are kept with the T-088 bench evidence, outside this repository.

### Where each rule applies

| Rule | Applies to | Why |
|---|---|---|
| Stream stops (part 1), coverage (part 3) | Discovery of native text: the `text` kind, TXT and Markdown | Every Terra size and count on record is native text. Tables, slides and transcripts can repeat their shape row after row, and no Terra answer of theirs is on record |
| Drops in a window answer (part 2) | Every route of `build_fragments`: native text, speech, DOCX, pictures, PPTX, XLSX, CSV, HTML, EPUB and Docling PDFs | A drop acts only on the answer whose rejection today ends the description, so an answer of any kind that finishes today is unchanged |
| Drops in synthesis (part 4) and source review (part 5) | Every route of `synthesize_text` and `review_guide`, speech included | A drop happens only where today's description fails, so an answer of any kind that finishes today is unchanged |

`build_fragments` gains a keyword that turns parts 1 and 3 on. Only the native-text route of `door_steps.describe` passes it. PDF discovery, the direct summary and every later phase keep the 64,000-character limit.

### 1. Stream stops

For a guarded request, the child transport stops the answer on either of two rules. It counts answer content only: reasoning counts as progress, as in SPEC-072. C is the unit's source characters, where a unit is a window or a part after a split.

**Cap.** The answer may not pass `min(64,000, 24,000 + 4 × C)` characters.

- Over all 2,433 Terra text discovery answers on record, none passes it (2,421 from the T-088 bench and 12 raw answers from the stand).
- The largest is 0.94 of its cap: 60,240 characters on a unit of 17,583.
- Among the 516 answers whose cap is under 64,000, the largest is 0.88 of its cap. Source: `terra_answer_sizes.py`.
- The first fit, `16,000 + 4 × C`, was passed by two Terra answers (41,058 and 42,741 characters, C = 6,130), so it lost.
- The local model's 17 discovery answers on the bench stay under the cap.

**Repetition.** Every 1,000 characters of content, from 4,000 on, the last 4,000 characters are compressed with zlib at level 6. The answer stops when compressed bytes over raw UTF-8 bytes fall under 0.10.

- Terra's lowest ratio is 0.157 on discovery and 0.151 on the other phases, over 44 complete answers: 13 of discovery and 31 of later phases (`terra_repetition_counts.py`). These are English answers of the 47k text.
- Flash's later-phase answers, mostly Russian, stay at 0.171 or above.
- On Flash's complete discovery answers, the rule flags 6. All 6 were refused today. Sources: `runaway_rules.py`, `loop_flagged.py`.

**After a stop.**

- Either stop ends the call `model_answer_truncated`, with `child_end` set to `answer_limit` or `answer_repetition`. `CHILD_ENDS` gains `answer_repetition`.
- SPEC-017's path follows: the unit is split, never asked again at its size. A unit that cannot be split fails as today.
- A provider that sends one JSON body instead of a stream is judged by the same two rules once its content is read.

**On the 13 abandoned Flash streams** (`simulate_guards.py`):

- 7 are stopped by repetition at 4,000–9,000 characters.
- 5 are stopped by the cap at 33,768–55,128 characters.
- 1 runs to 64,000 as today, because its cap is the ceiling.
- 469,449 of the 806,837 streamed characters (58%) come after the stop point.

The bench's GLM runaway (133,704 characters) stops at 9,000.

### 2. What a window answer keeps

The parse of a window answer (`_parse_window`, `_parse_facts`) keeps what is valid.

**Order: today's path first, then drop at its end.** `absorb_discovery` gives a unit at most 2 answers; a timeout is not an answer. A window's second rejected answer splits it into 2 parts, and a part is never split again. Today a rejection ends the description (`section_map_invalid`) in two places:

- a part's second answer;
- the second answer of a window of 1 candidate, which cannot be split.

That answer is the unit's final answer. Every other answer is parsed by today's checks: a slip refuses it, and it is asked again or the window split, as today.

- **The final answer is parsed with the drops below.** It is counted as `absorb_discovery` counts answers, not by the request's `attempt` tag. A timed-out request is sent again with the next tag, but its answer is still the unit's first answer.
- A window's second answer is not final: today it is split, and the split can still finish.
- The stream stops (part 1) and the coverage check (part 3) are not drops: they apply to every answer.

So wherever a description finishes today, its windows are unchanged. Terra's two recorded window slips on native text show this (`terra_synthesis_rejections.py`). Both were first answers, asked again and accepted:

- the 600k text of the T-088 bench, run 1, window 44, with too many facts;
- the same text in another run, run 3, window 27, with `start` out of order.

**Still refused, as today:**

- a wrong type, or a missing or extra key, of the answer, of a fragment, of `facts` or of a fact list;
- 0 fragments, or more fragments than candidates;
- a `start` out of order;
- a faulty `title`;
- a blank `summary`;
- an over-long `summary` with no sentence end within 400 characters.

A fragment is a boundary (SPEC-017), so these stay refusals. Of the 9 recorded Flash final answers refused today, 3 are still refused: `start`, `fragment_count` and `fragment_fields` 1 each (`ac8_final.py`; `start_slips.py`). Every retry note stays as today, byte for byte, whatever the check. A note that named the window's number of candidates would change Terra's recorded retry after its `start` slip (T-088 run 3, window 27), where Terra finishes today.

**Dropped and counted** (the final answer only):

- **Over-long `summary`.** Cut back to its last sentence end at or before 400 characters. A sentence end is `.`, `!`, `?`, `…` or `。` followed by a space or the end. 13 of the 16 over-long summaries cut this way (`summary_trim.py`).
- **Lists of a fragment.** In `credits`, `claims`, `concepts`, `mentions`, `time_cues` and `passages`, an item with a wrong type, wrong keys or an invalid field is dropped. Over a list's limit, the first items up to the limit are kept.
- **Signals.**
  - A blank or over-long `modality` or `certainty` is left out, and the signal is kept. 73 of Flash's 262 signals have a blank `certainty` (`field_slips.py`).
  - An invalid quote is dropped. Over 4 quotes, the first 4 are kept. A signal left with no quote is dropped.
  - An invalid qualifier (`attribution`, `actor`, `due`) is emptied.
  - A wrong type or wrong keys, a bad `kind` or a bad `statement` drops the signal.
  - Over 12 signals, the first 12 are kept.
- **Facts.**
  - A row with a wrong type, wrong keys or an invalid field is dropped.
  - Over a list's limit, the first rows are kept.
  - Over the window's bound `min(16, 6 + C // 1,000)`, content facts are kept in read order: requirement, quantity, event, target.

Grounding and synthesis accept a signal without `modality` or `certainty`. A fragment's signals reach only the synthesis input, never the note.

### 3. Coverage

After the drops, a guarded answer must cite its unit. Count every `quote` string and every item of a `quotes` list in the kept fragments and facts. The total must be at least `max(1, ⌈C / 2,000⌉)`. A failure is the rejection `check=coverage field=answer rule=quotes`. It takes SPEC-017's path: asked again once, then split.

Over the 2,122 Terra windows the logs hold, none fails. The smallest margin is 1.5 times the requirement. The 2,122 include 6 speech windows (`terra_window_counts.py`, `simulate_guards.py`).

The rule refuses:

- GLM 5.3's 1 fragment for 80 candidates;
- the same shape from a second provider;
- Flash's `n-minutes-template`: 2 fragments, no quote. It had failed synthesis twice, citing references that were never offered.

The draft's second rule (at least 2 fragments for a unit of 16 or more candidates and 6,000 or more characters) is removed. It had no margin on Terra: 2 of 1,977 wide windows gave exactly 2 fragments. On the bench it refused a cited Flash answer. And it caught nothing that the quotes rule misses.

### 4. What a synthesis answer keeps

This covers every synthesis answer: level 1, intermediate, final and editorial.

**Order: retry first, then drop.** `_answered` asks a rejected answer once more with the hint for its check, as today, for every check. The rules below apply only to the second answer, when it is rejected too. Today the description fails there (`section_map_invalid`). A first answer is never pruned, so wherever a description finishes today, its synthesis is unchanged.

On a second rejection of `shape` or `required_evidence`, a prune step walks the second answer against its schema. Both rule sets below apply together, whichever of the two checks fired: `_check_of` names only the first fault. Any other check fails as today.

**`shape`** (today `TEXT_SYNTHESIS_REJECTED check=shape`, from `_check_shape` and `_value`):

- A prose text over its limit (`title`, `summary`, `statement`) is cut back to its last sentence end within the limit. With no sentence end there, the item that holds it is dropped.
- An item with any other fault is dropped: a blank text, a control character, a wrong type, wrong keys or a choice not listed. This applies to a chapter, an overview statement, an outcome, a concept, an editorial chapter or overview row, an evidence reference or a fact alias. A qualifier (`attribution`, `actor`, `due`) with a fault is set to null. A speech statement's `kind` is a choice, not a qualifier: null is valid, and a `kind` not listed drops the statement.
- A list over its maximum keeps its first items.
- An item whose required list (`evidence`, `fragment_ids`, `candidates`) is left with fewer items than its minimum is dropped.
- In the catalog, a list item with a fault is dropped. An over-long `topic` or `summary` is cut back like prose. Any other catalog fault refuses: a blank or uncuttable `topic` or `summary`, or a `doc_type` not listed.
- A wrong type, or a missing or extra key, of the answer or of `synthesis` refuses.

**`required_evidence`** (`_Guide.links(required=True)`):

- A reference ID that was not offered is dropped.
- A chapter or overview statement left with no reference is dropped.
- A chapter whose references were dropped gets as `fragment_ids` the fragments of the references it keeps. Without a drop, today's `chapter_references` check holds.
- No ID is repaired. `:1` or a bare fragment ID is not read as a reference.

Terra's 23 `required_evidence` rejections on the T-088 bench all came from one bench emulation, `capschema`: a synthesis schema with lower list maxima that was never built (`terra_synthesis_rejections.py`). Of them:

- 14 were first answers, asked again as today;
- 9 were second answers, in the 3 runs of the 300k text, which all failed today.

Only those 9 would meet the drop rules. Their answers were not recorded. With today's schema, no Terra synthesis answer on record is rejected for `shape` or `required_evidence`.

**Nothing usable left** on the second answer:

- a final or editorial answer with no chapter or no overview statement (today's `missing_guide`);
- an intermediate answer that had items and has none left.

Either fails as today (`section_map_invalid`).

**What the description publishes.** The note is built from what is kept, in today's format. The drops are counted in the log.

What this does to the recorded rejections (`retry_then_drop.py`, over `replay_synthesis.py` runs of every recording with the module's own events; the faults themselves are judged by `synthesis_rules.py`). The Flash counts are answers over the 45-file measurement and the three bench runs, so one file can count more than once.

| Synthesis rejections | Flash | Local model | Terra |
|---|---|---|---|
| First answer rejected, retry accepted, as today | 5 | 3 | 0 |
| Second answer rejected (today the description fails): accepted after drops | 10 | 0 | 0 |
| Second answer rejected: refused | 3 | 0 | 0 |

- **Accepted after drops:** 9 `shape` answers and 1 `required_evidence` answer. In each `shape` answer, over-long texts are cut back: chapter summaries, overview statements, the catalog summary. The `required_evidence` answer has 2 references dropped. The files are `gpt-teaching-format`, `c-dogovor`, `potok-4-plan`, `gpt-assistant-hiring`, `text-en-12k` (variant c) and `claude-qadam-dd`.
- **Refused:** 3 answers.
  - 2 `required_evidence` answers whose items cited only references never offered: `n-minutes-template`, which the coverage rule now stops at discovery, and `c-dogovor` under variant (c).
  - 1 `shape` answer, `text-en-12k` under variant (b). Its 7 unoffered overview references are dropped, but one chapter lists `fragment_ids` that its evidence does not cover. No reference of that chapter was dropped, so today's `chapter_references` check holds and refuses it, as the `required_evidence` rules above say.
- The steps after an accepted answer were never asked in the recordings. Whether those descriptions finish is measured live (AC-13).

### 5. What a source-review answer keeps

This covers `review_guide`: `_apply`, `_materialize` and `_links`.

**Order: retry first, then drop.** Today a rejected review answer is asked again once. A second rejection subdivides a unit of several passages. A single passage rejected twice is left unreviewed, and its items are withheld, up to `unreviewed_limit`. The passage past the limit fails the description (`check=unreviewed_limit`). All of this stays.

The drop rules apply at that one point only. The passage past the limit keeps its second answer, with the drops below, if anything usable is left, and counts as reviewed. Otherwise the description fails as today. The review's other failures, `coverage` and `no_guide_left`, are unchanged.

So wherever a description finishes today, its review is unchanged.

**`invalid_replacement`.** A `replace` or `extend` with no row is a change that cannot be applied. The change is dropped. The item stays as drafted, as if the answer had not named it, which is how an unnamed item is treated today.

**`quote_not_found`, `quote_ambiguous`, `row_quote_invalid`, `unknown_row`.** The evidence link is dropped.

- A row left with no link drops its change. For `add`, nothing is added. For `replace` and `extend`, the item stays as drafted.
- A qualifier or concept left with no link is dropped.
- A catalog revision left with no link is dropped, and the catalog stays.

**Still refused, as today:** `invalid_addition`, `addition_out_of_range`, `invalid_identifier`, `invalid_removal`, `invalid_local_concept`, `output_limit`, the answer's shape, and `missing_guide`. So are the cases with no usable answer: `answer_format`, `answer_limit` and `answer_truncated`.

- These say that the answer misread the batch, an ID or a range not offered, or prose cut by the provider, or that there is no answer to keep.
- Passages exhausted before the limit stay withheld, as today, while the one past it is kept with drops. A note can therefore hold a reviewed passage after withheld ones.
- Terra itself hit `addition_out_of_range` once (AC-4 run 6, window 2, attempt 1), and its retry was accepted. Under retry first that note is unchanged either way, but the check stays a refusal: it says the answer misread its batch.

**`unreviewed_limit` is not an answer fault.** It is the limit on passages left unreviewed after a unit was refused twice: `min(3, max(1, passages // 10))`. It stays, and the passages under it are withheld as today. Only the passage that passes it is now judged by the drop rules.

**Nothing usable left:** no chapter or no overview statement after the changes (today's `missing_guide`).

On the recordings (`retry_then_drop.py`):

| Review rejections | Flash | Local model | Terra |
|---|---|---|---|
| First answer rejected, retry accepted, as today | 5 | 0 | 1 |
| Second answer rejected, unit subdivided, as today | 2 | 1 | 0 |
| Second answer rejected, passage left unreviewed, as today | 2 | 1 | 0 |
| Past `unreviewed_limit` (today the description fails): accepted after drops | 2 | 1 | 0 |

- The three accepted at the limit are `arman` (45-file measurement), `ilyas` under Flash variant (c), and `ilyas` on the local model's variant (a). In each, the dropped changes were `replace` with no row, and a chapter and an overview statement are left.
- The review windows after them were never asked in the recordings, so whether those descriptions finish is measured live.

### 6. Logs

| Event | Keys |
|---|---|
| `SECTION_MODEL_FAILED` | `child_end=answer_repetition` or `answer_limit`, `limit=<cap>` |
| `SECTION_RECORD_REJECTED` | `check=coverage field=answer rule=quotes` |
| `SECTION_ITEMS_DROPPED` (new) | `check`, `field`, `rule`, `count`, `window`, `part`, `attempt` |
| `TEXT_SYNTHESIS_DROPPED` (new) | `check`, `field`, `rule`, `count`, `level`, `first`, `last`, `attempt` |
| `TEXT_SOURCE_REVIEW_DROPPED` (new) | `check`, `field`, `rule`, `count`, `window`, `passage`, `attempt` |

The new events write one line per check and field.

- **`check`:** `shape`, `required_evidence`, `invalid_replacement`, `quote_not_found`, `quote_ambiguous`, `row_quote_invalid`, `unknown_row`, `fragment_fields` or `fact_shape`.
- **`rule`:** `dropped`, `cut`, `omitted`, `emptied` or `count`.
- **`field`:**
  - window answers: `summary`, `credits`, `claims`, `concepts`, `mentions`, `time_cues`, `passages`, `signals`, `signal_quotes`, `modality`, `certainty`, `attribution`, `actor`, `due`, `facts`, `identity`, `requirement`, `quantity`, `event`, `target`;
  - synthesis and review answers: the schema key of the dropped or cut value, for example `summary` or a qualifier key; among them `chapter`, `overview`, `outcome`, `concept`, `evidence`, `facts`, `fragment_ids`, `title`, `statement`, `topic`, `tags`, `people`, `organizations`, `places`, `catalog`, `chapters`, `outcomes`.

Every value matches the relay's code form, with no dot. Every key is in the relay's vocabulary. `apps/server/src/PipelineProcess.ts` needs no change.

### 7. The models file

T-099 needs nothing new from `model_config.py`.

- The window variants are not built (see the bench, below).
- A `temperature` key is not needed. The live runs use the job's request as the 2026-12-04 measurement did, so the two compare directly.

### 8. The time budget on a slow model

SPEC-072's budget stays the same for every model: `max(1,200, 250 + 230 × windows)` seconds, at most 4 hours. There is no per-model value.

- On the bench, the module's budget ended no description, and the local model never reached it. Both local-model `model_budget` lines were the bench's own 20-minute stop, logged with 0 ms elapsed (`bench_failures.py`; `bench-report.md`, corrected).
- The local model took 110–520 s per file of up to 8 KB, under the 1,200 s floor.
- At about 43 characters a second it would reach the budget on larger texts, which the bench did not run. The 47k text's 4 windows have 1,200 s in all.

The local run (AC-14) reports each file the module's budget ends. If that matters, a budget derived from measured throughput is a follow-up for the owner, not part of this change.

## What the bench showed and what it leaves

The window bench ran on 2026-12-04 at the owner's word, on invented files. Flash used reasoning off and temperature 0. The local Qwen-class model used thinking off and temperature 0. Report: `bench-report.md`. Tables: `bench_failures.py`.

**The variants.** Small windows and two passes did not win.

| Variant | Flash done | Calls |
|---|---|---|
| (a) | 3 of 9 | 40 |
| (b) | 3 of 9, stopped on its spend cap during the 47k | 58 |
| (c) | 2 of 9 | 119 |

- Every file done was 600 bytes or less.
- (c) moved failures from discovery to synthesis and source review.
- The local model reached 4 files under (a) and 3 under (c), with no runaway and no field rejection.

**(b) and (c) are not built.** The guards are built.

The bench ran the draft's order: window drops on the first answer. With drops only on the final answer, its window results are an upper bound, and its ledger lacks today's window retries; the targets below allow for both.

**Failures left after the guards** (bench (a); Flash 9 files, local model 4):

| Model | Phase | Check | Files | Under this specification |
|---|---|---|---|---|
| Flash | discovery | `fragment_count` (3 fragments for 1 candidate) | `ilyas` | Still refused (a boundary) |
| Flash | discovery | stopped, then parts stopped again | `claude-qadam-dd`, `text-en-12k` | The refit cap lets these answers run 8,000 characters longer. Not measured |
| Flash | discovery | coverage `fragments` twice, cap stops, `fragment_fields` 4 | `en47k` | The fragments rule is removed. Its parts' complete answers (36,125–48,994 characters) fit the refit cap. Not measured |
| Flash | synthesis | `shape` | `potok-4-plan`, `gpt-assistant-hiring` | Asked again as today; the second answer, rejected too, is accepted with prose cut. Source review not yet measured |
| Local | source review | `invalid_replacement` 5, `unknown_row` 1, then `unreviewed_limit` | `ilyas` | The passage past the limit is accepted with its changes dropped (part 5). Later windows not recorded |
| Local | synthesis | `required_evidence` (bare fragment IDs) | `standup`, `potok-4-plan` (variant c) | Both passed on the retry, as today |
| Local | — | the bench's own time stop | `claude-qadam-dd`, `potok-4-plan` (c) | Not a module failure |

Discovery under (c) and the 2026-12-04 run add `invalid_replacement` and `quote_not_found` in review, and `required_evidence` in synthesis. Part 4 and part 5 decide all of them.

**What is left after this specification**, for a later task if the owner wants it:

1. Chats of one candidate. Flash splits a chat that has no paragraph break into several fragments, and the window offers one. This is the `fragment_count` refusal.
2. Long non-repeating answers on the large windows of the 47k text, up to 64,000 characters. The refit cap stops them later than the first fit did.
3. References the model invents, such as bare fragment IDs or `:N`. Nothing usable is left there.
4. The time budget on a slow model (part 8).
5. The quality of what is kept. Cut prose and dropped changes are counted, not judged. A Verifier reads a sample of the notes (AC-13).

**Honest targets** (`live_estimate.py`).

Flash, 45 files: expected 20–31 done. The replay of 2026-12-04 alone, under this specification, expects 27.5–29.9 (`estimate_done_share.py`). With window drops only on the final answer, fewer windows are rescued than in the draft: 6 answers instead of 26 (AC-8), and the replay's expectation fell from 30.2–31.8.

| Files | Rate expected | Basis |
|---|---|---|
| 28 text files under 2 KB | 0.68–0.82 | 0.68 from the replay of 2026-12-04 under this specification (`estimate_done_share.py`), with `c-dogovor` (second synthesis answer) and `arman` (past the review limit) carried on by parts 4 and 5; up to 0.82 if every small file not failed in it is done |
| 15 text files of 2 KB or more | 0.00–0.40 | 0 of 5 on bench (a); 3 of 15 on 2026-12-04, plus up to 3 whose discovery completes from recorded answers in the replay: `gpt-teaching-format`, `aliya` and `marat`. `gpt-assistant-hiring`, turned on the bench, now fails at discovery: its part's retry runs past the answer limit |
| 2 speech files | 1–2 | |

- **Target:** at least 20 of 45, the low end of the range. It is a floor: a result under it means the estimate was wrong, and is reported as a finding. On 2026-12-04, 15 were done.
- **Cost:** estimated at about $0.46, with a ledger upper bound of $0.64. That is well under the cost cap the owner set for the run.
  - The bench's ledger ran with window drops on the first answer. Today's window path restores today's window retries: 26 on 2026-12-04, about $0.12, added.
  - The synthesis and review retries are today's, so their calls are already in the measured cost: about $0.02 on this set.
  - 9 files whose failure the drops carry past go on to their later steps. They are counted again at a larger file's cost: about $0.11. Three are past synthesis or review: `c-dogovor`, `arman`, `gpt-teaching-format`. Six are past discovery's final answer: `claude-qadam-dd`, `grok-homelab`, `aliya`, `marat`, `qadam-term-sheet-outline`, `potok-4-plan`.

Local model: about 276 s per small file and at least 600 s per larger one. The whole set takes about 5 hours.

- **Target:** of the files it reaches, at least 3 in 4 are done, and none fails on a field slip or a runaway.
- On the bench, every file the local model finished in the module was done, except `ilyas` under (a). There, the passage past `unreviewed_limit` is now accepted with drops, and the review windows after it were not recorded. The bench's own time stop ended the rest.

## Acceptance criteria

### AC-1 · A runaway is stopped by the rule that fits it (module tests, no cost)

- **Verified by:** `tests/test_model_transport.py`. Scripted answers for a unit of a given C:
  - a stream that repeats a 300-character block;
  - a varied stream longer than the cap;
  - each of the two as a single JSON body;
  - the same answers on an unguarded request.
- **Passes when:**
  - the repeating answer ends `answer_repetition` at the first check where the ratio is under 0.10;
  - the long answer ends `answer_limit` at `24,000 + 4 × C`;
  - the single-body answers end the same way;
  - an unguarded request ends only at 64,000.
- **Trace:** `SECTION_MODEL_FAILED reason=model_answer_truncated child_end=answer_repetition` or `child_end=answer_limit limit=…`.

### AC-2 · The recorded runaways stop where the rule says, and are split (scenario, no cost)

- **Verified by:** a scenario driver.
  - A loopback fake upstream streams each of the 13 abandoned Flash streams and the GLM bench runaway, as recorded, to the built transport.
  - It runs through the service's describe path on the input each stream belongs to.
- **Passes when:**
  - each stream stops by the rule `simulate_guards.py` lists for it, at the first check at or after the listed point;
  - each stopped window is split, not asked again at its size.
- **Parts:** all 13 streams are reached through the describe path, the part streams included, such as `gpt-assistant-hiring` part 2 and `en47k` window 3 part 1 (the built run, `ac2_built.out`). A part is never split: a stopped part passes when it is not asked again, and it ends its description, as today.
- **Trace:** `SECTION_MODEL_FAILED child_end=…`, then `SECTION_WINDOW_SPLIT`.

### AC-3 · No Terra answer is stopped (recorded answers, no cost)

- **Verified by:** the built stop rules, run over every Terra answer of record:
  - the sizes of the 2,421 bench and 12 stand discovery answers, for the cap;
  - the 44 complete answers, for repetition: 13 of discovery (12 raw stand answers and 1 raw bench answer) and 31 of later phases (`terra_repetition_counts.py`).
- **Passes when:** none is stopped. `terra_answer_sizes.py` gives the reference: largest share 0.94, lowest ratio 0.151.

### AC-4 · An answer that cites too little is refused (module tests and replay, no cost)

- **Verified by:** `tests/test_text_fragments.py`, with invented answers:
  - 1 fragment with no quote for 80 candidates and 13,824 characters;
  - 2 fragments with no quote for a short window.

  Then the recorded GLM, second-provider and `n-minutes-template` answers, replayed.
- **Passes when:** each is refused on `rule=quotes`, asked again once, then split.
- **Trace:** `SECTION_RECORD_REJECTED check=coverage field=answer rule=quotes`, `SECTION_MODEL_RETRY check=coverage`.

### AC-5 · No Terra window is refused for coverage (recorded answers and logs, no cost)

- **Verified by:** the coverage rule, run over the 13 raw Terra discovery answers (the 12 of the stand recordings and the bench's 1, `text-en47k-w1`) and the 2,122 logged Terra windows.
- **Passes when:** none is refused (`simulate_guards.py`).

### AC-6 · Each kind of window slip is dropped and counted only on the final answer (module tests, no cost)

- **Verified by:** `tests/test_text_fragments.py` and `tests/test_discovery_recovery.py`. One otherwise valid answer per kind of slip of part 2, including an item of each list with wrong keys and a signal with 5 quotes. Then one answer with every slip at once. Each is given:
  - as a window's first answer, with a valid retry;
  - as both answers of a window of several candidates, with valid parts;
  - as both answers of a split part;
  - as both answers of a window of 1 candidate;
  - on a part, after a timeout: a timeout, then the slip, then a valid answer.
- **Passes when:**
  - a slip in a window's first answer is refused and asked again with today's retry note, and the valid retry gives today's result, with no drop;
  - a slip in both answers of a window of several candidates splits it as today, with no drop;
  - a slip in both answers of a part, or of a window of 1 candidate, is accepted on the second answer, with exactly what part 2 says dropped or cut;
  - after a timeout, the slip is the part's first answer: it is refused and asked again, with no drop, although its request carries `attempt=2`;
  - the grounded fragment and the synthesis input carry a signal without `modality` or `certainty`;
  - the counts are logged with the field values of part 6.
- **Trace:** `SECTION_ITEMS_DROPPED check=… field=… rule=… count=…`.

### AC-7 · What a window answer requires still refuses (module tests, no cost)

- **Verified by:** `tests/test_text_fragments.py` and `tests/test_discovery_recovery.py`, one answer per refusal of part 2.
- **Passes when:**
  - each is refused with today's check, field and rule;
  - every retry, after `start` and `fragment_count` included, carries today's note, byte for byte.

### AC-8 · The built window rules give the prototype's verdicts on Flash (replay, no cost)

- **Verified by:** each of the 78 recorded Flash text discovery answers, parsed by the module's code with its window and its place in its unit. 12 are final answers (the recording holds no discovery timeout).
- **Passes when:** the verdicts equal `ac8_final.py`:
  - 26 pass as today;
  - 36 are refused as today: 25 asked again (`fragment_fields` 11, `fact_shape` 6, `start` 5, `fragment_count` 3) and 11 split (`fragment_fields` 7, `fact_shape` 2, `start` 2);
  - 9 final answers that today end the description: 6 accepted after drops; 3 still refused, `start`, `fragment_count` and `fragment_fields` 1 each;
  - 1 passing today is refused for coverage;
  - 6 are stopped for repetition;
  - the drops match its list.

### AC-9 · Terra, speech and every other kind are unchanged where their answers are valid (replay and suite, no cost)

- **Verified by:**
  - the 3 Terra recordings of SPEC-077's AC-4 runs, replayed through the built code;
  - `uv run --locked pytest`, the SPEC-071 gold set and `tests/test_speech_golden_notes.py`.
- **Passes when:**
  - the 3 notes are byte-identical, with digests starting `64311032`, `06121dc3` and `8f6a6bda`, and no unknown request;
  - run 6's `addition_out_of_range` is still refused and retried, and its retry accepted;
  - no `SECTION_ITEMS_DROPPED`, `TEXT_SYNTHESIS_DROPPED` or `TEXT_SOURCE_REVIEW_DROPPED` event is written in the 3 runs (`replay_guards_v4.zsh`);
  - the suite, the gold set and the golden notes pass;
  - tests that asserted a refusal this specification turns into a drop are changed to assert the drop, each named in the task.

### AC-10 · Each kind of synthesis slip is dropped and counted (module tests, no cost)

- **Verified by:** `tests/test_synthesis_retry.py` and `tests/test_text_synthesis.py`. For level 1, intermediate, final and editorial answers, one otherwise valid answer each with:
  - an over-long summary that has a sentence end;
  - an over-long statement without one;
  - a blank title;
  - an unknown reference beside a known one;
  - a chapter whose only reference is unknown;
  - a list over its maximum;
  - an over-long catalog summary.

  Each is given as the first answer, with a valid second answer; then as both answers. Then second answers with nothing usable left: every chapter citing only unknown references; an intermediate emptied by drops.
- **Passes when:**
  - a slip in the first answer is asked again with its hint, as today, and a valid second answer gives today's result, byte for byte, with no drop;
  - a slip in both answers is accepted on the second, with exactly what part 4 says cut or dropped, and `fragment_ids` recomputed where a reference was dropped;
  - a second answer with nothing usable left fails `section_map_invalid`, as today;
  - a second rejection on any other check fails as today.
- **Trace:** `TEXT_SYNTHESIS_REJECTED attempt=1`, then `TEXT_SYNTHESIS_REJECTED attempt=2` and `TEXT_SYNTHESIS_DROPPED check=shape|required_evidence field=… rule=… count=… attempt=2`.

### AC-11 · A review slip is dropped only past the unreviewed limit (module tests, no cost)

- **Verified by:** `tests/test_review_withholding.py` and `tests/test_speech_row_selectors.py`, one review answer each with:
  - a `replace` with no row;
  - an `extend` with no row;
  - a quote not found beside a valid one;
  - a row whose only quote is not found;
  - an unknown row in a qualifier;
  - an `addition_out_of_range`.

  Each is given four ways: once, then a valid answer; twice on a unit of several passages; twice on single passages under the limit; and twice on the passage past it.
- **Passes when:**
  - once: asked again as today, and today's result, with no drop;
  - twice on several passages: subdivided as today;
  - twice under the limit: the passage left unreviewed and its items withheld as today;
  - past the limit: the first five are accepted on the second answer, each named item staying as drafted or keeping its valid links, as part 5 says, and the passage counts as reviewed; `addition_out_of_range` fails `unreviewed_limit` as today.
- **Trace:** `TEXT_SOURCE_REVIEW_DROPPED check=… field=… count=… passage=…`; `TEXT_SOURCE_REVIEW_REJECTED check=unreviewed_limit` only where nothing usable is left or the check is not covered.

### AC-12 · The built synthesis and review rules give the prototype's verdicts (replay, no cost)

- **Verified by:** every recorded synthesis and review rejection of the Flash measurement, the bench runs and Terra's AC-4 runs, replayed through the built code with `replay_synthesis.py`.
- **Passes when:** each rejection takes the path `retry_then_drop.py` gives it, and each drop equals its list. Its judge applies the `shape` and the `required_evidence` rules together, as part 4 says:
  - Flash synthesis: 5 accepted on the retry; of the second answers, 10 accepted after drops and 3 refused (`text-en-12k` under (b) on `chapter_references`);
  - Flash review: 5 accepted on the retry, 2 subdivided, 2 left unreviewed, 2 accepted past the limit;
  - the local model: synthesis 3 accepted on the retry; review 1 subdivided, 1 left unreviewed, 1 accepted past the limit;
  - Terra: 1 review answer accepted on the retry, and no drop.

### AC-13 · Flash finishes the set, or names why (live, paid)

- **Verified by:** the 45-file invented set, described once on the stand:
  - on Flash with reasoning off and the job's request as on 2026-12-04;
  - every answer recorded;
  - under the cost cap the owner set, with a stop that halts the whole stand.
- **Passes when:**
  - every file is reached and at least 20 of 45 are done, the floor of the estimate (the replay expects 27–30);
  - every failure is named with its phase and check;
  - the result is compared file by file with 2026-12-04;
  - the drops of parts 2, 4 and 5 are counted per check;
  - a Verifier reads up to 5 done notes whose drops include cut prose or dropped changes, and says whether each still reads true to its source.
- **Cost:** estimated before the run at about $0.46, with an upper bound of $0.64 (`live_estimate.py`). Today's window, synthesis and review retries are in the estimate, and so are the later steps of the files the drops carry on. Reported after.
- **Trace:** `DESCRIPTION_FAILED phase=… reason=…` per failure; the three `…_DROPPED` events.

### AC-14 · The local model finishes what it reaches (live, no cost)

- **Verified by:** the same set on a local Qwen-class model with thinking off, recorded:
  - under a wall-time limit the owner sets;
  - with a transcripts rule in its instance for the two recordings.
- **Passes when:**
  - of the files it reaches, at least 3 in 4 are done;
  - none fails on a window field slip or a runaway;
  - every failure is named;
  - each file the module's time budget ends is listed (part 8).

### AC-15 · The bench is done (recorded)

- **Verified by:** `bench-report.md` and its raw data (`bench-flash-{a,b,c}/`, `bench-qwen-{a,c}/`), kept with the T-088 bench evidence. The runs were variants (a), (b) and (c) on Flash over 9 files, and (a) and (c) on the local model over 4 of them. A Verifier checked its figures against the raw data, and the report was corrected (the local `model_budget` lines were the bench's own stop).
- **Passes when:** its figures are confirmed against the raw data. Done. One run per variant cannot separate (a) from (b) on the 4 inputs where they differ. The decision stands on (c)'s cost and on the failures moving to synthesis.
- **Inputs:**
  - Flash: `inj-b-kokzhiek`, `c-dogovor`, `ilyas`, `m-standup-en`, `potok-4-plan`, `claude-qadam-dd`, `gpt-assistant-hiring`, `text-en-12k` and `en47k`;
  - the local model: `ilyas`, `m-standup-en`, `potok-4-plan` and `claude-qadam-dd`.

## Scope of change

What may change:

- **`model_transport.py`, `model_roles.py`.** The two stops, switched on per request with the unit's C, for streamed and single-body answers.
- **`section_models.py`.** The cap passed for guarded discovery, and the final answer of part 2 in `absorb_discovery`. The retry note is not changed.
- **`scenarios/`.** The AC-2 driver with its fake upstream.
- **`text_fragments.py`, `facts.py`, `door_steps.py`.** The guarded parse, coverage, grounding without `modality` or `certainty`, and the keyword from the native-text route.
- **`text_synthesis.py`.** The prune step and the reference drops of part 4.
- **`text_source_review.py`.** The change and link drops of part 5.
- **Tests,** as AC-9 says.
- **SPEC-017, SPEC-072 and SPEC-077.** Each gets a dated line pointing here, where its rule is refined.

What must not be touched:

- PDF discovery, the direct summary and the limits of the later phases;
- the time budget;
- `model_config.py`;
- `PipelineProcess.ts`;
- the note formats.

What must keep working:

- Terra's notes, byte for byte;
- every test and gold set.

## Open questions

- [non-blocking] A dropped `replace` keeps the drafted item, which the reviewer named but did not rewrite. The other choice was to withhold the item. It would leave 17 of the 20 recorded answers with no chapter or no overview statement (`synthesis_rules.py`). AC-13's reading of notes is the check.
- [non-blocking] On a slow local model, the 120 s limit for the first answer content (SPEC-072) may be reached on a window near 60,000 characters (speech). The local run reports it.
- [non-blocking] A title slip did not occur in any recording. An over-long title is cut back like prose, else its item is dropped. In the catalog it refuses.

Reading of 2026-12-04 (Verifier, Opus: not ready, 11 findings). This revision answers them:

1. The cap is refit on all 2,433 Terra answers, and AC-3 covers them.
2. The window setting is gone with variants (b) and (c).
3. The table "Where each rule applies"; the fragments rule is removed.
4. Single-body answers are in part 1 and AC-1.
5. Field values without dots, and `CHILD_ENDS`, are in part 6 and part 1.
6. Item faults and the quote limit are in part 2; with one coverage rule there is no order.
7. AC-2 names its driver and the "at or after" stop.
8. DEC-080 gives 60,240.
9. AC-15 names its inputs and its power.
10. AC-13 sets the cost under the owner's cap and adds the later phases (`live_estimate.py`).
11. Part 1 gives the languages of the ratios.

Second reading of 2026-12-04 (Verifier, Opus: not ready, 9 findings). This revision answers them:

1. A unit's answers are counted as `absorb_discovery` counts them, so a timeout is not an answer (part 2). AC-6 adds a timeout, then a slip.
2. Both synthesis rule sets apply to a pruned second answer, whichever check fired (part 4). The `text-en-12k` line is corrected, and AC-12's figures stand.
3. At the coordinator's decision, window drops act only on the answer whose rejection today ends the description: a part's second answer, or a 1-candidate window's. The guarantee is restated at the top. AC-8, the estimate and the cost are recomputed.
4. `answer_format`, `answer_limit` and `answer_truncated` are in part 5's still-refused list. The note on passages withheld before the limit is added.
5. Covered by 3: a part's second answer is the final answer.
6. Two Terra window slips, both first answers.
7. `scenarios/` is in the scope. AC-3 says sizes.
8. The bench table notes (b)'s spend cap. AC-15's check is done.
9. AC-13's target is stated as the estimate's floor, and the notes read are up to 5.

Amended after the build (2026-12-04, status kept `ready`), from the Implementer's findings:

1. AC-12 and part 4: Flash second synthesis answers 10 accepted and 3 refused. `text-en-12k` under (b) is refused on `chapter_references`, as part 4's text requires. AC-13's estimate does not move: that input is not in the 45-file set.
2. Part 6: `facts` is added to the synthesis and review field list.
3. AC-3 counts 44 complete Terra answers, and AC-5 names its 13 raw discovery answers as 12 stand and 1 bench answer.
4. AC-2 states the limit of its 2 part streams.
5. SPEC-017, SPEC-072 and SPEC-077 carry a dated pointer line to this specification.
6. From the code review (finding 1), at the coordinator's ruling: the retry note gains nothing. Part 2, AC-7 and the scope no longer add the window's number of candidates after `start` or `fragment_count`, because that changed Terra's recorded retry (T-088 run 3, window 27). No figure moves: the prototype and every replay sent today's note (`guards.py`, `offline_replay.py`, `capture_digests.py`).
7. From the code review's second round (N5 and N2): AC-2 no longer says its 2 part streams cannot be reached; the built run reached both through the describe path, and both pass. Part 4 names the synthesis qualifiers (`attribution`, `actor`, `due`) and says that a speech statement's `kind` is a choice, so a `kind` not listed drops the statement, as part 4 already required. No figure moves.

Confirmed on 2026-12-04 by the same Verifier (Claude Opus 5.5), reading the changed lines after the second reading: all nine answers hold against the code at `eb873f8`, and the figures of AC-8, AC-9 and AC-13 re-run as stated. Three non-blocking notes go to the build: the prototype writes no drop event, so AC-9's "no drop event" is proven by the built code; AC-8 compares drop counts under part 6's names; DEC-080's line on where a drop happens is corrected. Status set to `ready` by the Orchestrator on the Verifier's verdict.

Confirmed on 2026-12-04 by the same Verifier (Claude Opus 5.5), reading the post-build amendments: they hold against the built code. Its two wording notes (AC-2's limit; part 6's synthesis field is the schema key) were applied by the Orchestrator.

- 2026-12-04, Implementer of [SPEC-079](SPEC-079-a-description-survives-a-stopped-part-a-broken-boundary-and-a-fragment-with-nothing-to-cite.md): a stopped part is re-asked once, an over-long summary is cut at a word end, a pruned synthesis citation of a fragment with no reference reads that fragment's own passage, and an unreviewed passage whose second answer changes nothing is not withheld.
