---
id: DEC-080
title: A reading-window answer is stopped by a cap from its window and by a repetition measure, keeps its valid items on the answer that today ends the description, and is refused when it cites too little
status: accepted
date: 2026-12-04
decided_by: architect
amended_by: DEC-083
---

> **Frozen (product decision 351, 2026-12-07).** The code it describes (the guards of the earlier Enrich on Flash) was not merged into this branch. Harness Enrich ([SPEC-081](../specs/SPEC-081-enrich-with-the-harness-and-check-the-note-against-the-source.md)) carries Enrich forward, so no further work is done on this record. It is kept as history; do not build from it.

## Context

[T-099](../../tasks/done/T-099-enrich-works-on-a-flash-class-model.md) asks that Enrich on a Flash-class model with reasoning off finish what Terra finishes, or fail with a named cause, while Terra's notes stay as they are.

On the 2026-12-04 measurement, 14 of the 18 failures ended in discovery:
- 32 of 64 rejections were one bad field of one fragment;
- 12 answers ran to the 64,000-character answer limit, 7 or more of them loops;
- nothing refused an answer that cited almost nothing.

[SPEC-078](../specs/SPEC-078-a-reading-window-answer-is-guarded-by-its-size-and-coverage-and-keeps-its-valid-items.md) builds the guards, and this record keeps the choices and the options that lost. Every figure comes from the recorded answers of both models. The Architect's scripts named in SPEC-078 reproduce them, and are kept with the T-088 bench evidence outside this repository. Synthesis and review answers are decided in [DEC-081](DEC-081-a-synthesis-or-review-answer-drops-an-invalid-part-instead-of-being-refused.md).

The criteria, from the task:
- model-agnostic: counts and sizes only, with no word, no word list, no model name and no per-model switch;
- no recorded Terra answer is changed, stopped or refused;
- a runaway costs one short answer, not several long ones;
- a valid item is never lost for an invalid neighbour.

## Options

**1. Runaway answers.**

- **A lower fixed cap for window answers.** Lost.
  - Terra's discovery answers reach 60,240 characters, on a unit of 17,583. A fixed cap would have to stay above that, which saves almost nothing.
  - 8 of the 13 abandoned Flash streams ran on units under 4,000 characters, where no answer near 60,000 is plausible.
- **A cap from the unit's size:** `min(64,000, 24,000 + 4 × C)`, with C the unit's source characters.
  - None of the 2,433 Terra text discovery answers on record passes it. The largest is 0.94 of its cap.
  - The first fit, `16,000 + 4 × C`, was made on 281 answers. Two Terra answers of the full set passed it: 41,058 and 42,741 characters for C = 6,130. That reading of 2026-12-04 refit it.
  - The cap stops a loop on a short unit early: a 150-character unit at 24,600. It leaves a long unit near today's limit.
- **A repetition measure on the stream.** Every 1,000 characters of content, the last 4,000 are compressed with zlib. A ratio under 0.10 stops the answer.
  - Terra's lowest ratio is 0.157 on discovery and 0.151 on the other phases. These are 44 complete answers, in English: 13 of discovery and 31 of later phases.
  - Flash's later-phase answers, mostly Russian, stay at 0.171 or above.
  - Of Flash's complete discovery answers, it flags 6. All 6 were refused today, 5 of them for an over-long field.
  - It stops 7 of the 13 abandoned streams at 4,000–9,000 characters, and the bench's GLM runaway (133,704 characters) at 9,000.
  - It does not see a long answer that does not repeat.
  - It reads the answer's bytes, not a word: the measure is a size, compressed against raw.
- **Both.** Chosen: each catches what the other misses. On the 13 streams the cap stops 5 more at 33,768–55,128 characters. Together they cut 58% of the streamed characters.

**2. A slip in one field of one fragment.**

- **Refuse the whole answer.** This is today's rule ("nothing is dropped", SPEC-017). Lost: 32 of 64 rejections were one field, each cost a retry or a split, and 7 descriptions ended there.
- **Drop the invalid list item and count it.** Chosen, for every list of a fragment and for the facts. This is SPEC-077's rule: keep what is valid, drop what is not, refuse when the minimums fail.
  - SPEC-017 refused to keep the fragment boundary. A dropped record would leave its neighbour's prose over text it was not written for.
  - A list item is not a boundary, so that reason does not reach it.
  - An item with wrong keys or a wrong type is dropped like an item with an invalid field.
- **For a signal, only the smallest invalid part goes.**
  - A blank or over-long `modality` or `certainty` is left out, and the signal is kept. 73 of Flash's 262 signals had a blank `certainty`, and their statement and quotes are valid.
  - A fragment's signals reach only the synthesis input, not the note.

**2a. When the drops act.** The coordinator decided this on 2026-12-04, after the second reading of SPEC-078, under the owner's condition that Terra's notes stay byte-identical.

- **On the first answer.** This was the draft's order. Lost.
  - Today a first answer with a slip is asked again, and the retry often passes.
  - Terra has two such native-text answers on record in the T-088 bench's 600k text: run 1 window 44 (too many facts) and run 3 window 27 (`start`). Both retries were accepted.
- **On the second answer, where today the window is split.** Lost.
  - A split can still finish. A description that finishes today through a split would then keep the second answer with drops instead.
  - The draft's own count is "second" by the request's `attempt` tag, which also counts a timeout. A timeout is not an answer.
- **Only on the answer whose rejection today ends the description.** Chosen.
  - That answer is a split part's second answer, or the second answer of a window of 1 candidate, which cannot be split.
  - Answers are counted as `absorb_discovery` counts them, so a timeout is not one.
  - Every other answer keeps today's checks, retry and split.
  - Wherever a description finishes today, its windows are unchanged, for Terra and for any model. No Terra answer on record reaches a drop. The three AC-4 replays are byte-identical, with no drop event.
- **The cost of the choice.**
  - On the 78 recorded Flash answers, 9 final answers are refused today. 6 of them are accepted after drops, against 26 answers rescued in the draft's order.
  - The replay's expected done on the 45 files fell from 30.2–31.8 to 27.5–29.9. The conservative range of 20–31 stands.
  - Today's window retries cost about $0.12 on the set.
- The drops of options 2 and 3 follow this order. The stream stops and the coverage check are not drops, so they apply to every answer.

**3. The required `summary`** (on the final answer, as option 2a says).

- **Trim at the limit.** Lost: it leaves an unfinished sentence that the model did not write.
- **Rebuild it by a further request.** Lost: a new request kind for each field, and a cost on every slip.
- **Cut back to the last whole sentence within the limit, else refuse.** Chosen.
  - 13 of the 16 over-long summaries on record end a sentence within 400 characters.
  - They are long prose, not loops: compression ratios 0.24–0.62.

**4. Fragment boundaries.** These are `start` order and a count over the candidates. They are still refused, because they are the boundary SPEC-017 protects. Their retry notes stay as today, byte for byte (amended 2026-12-04 after the code review: a note naming the number of candidates would change Terra's recorded retry after a `start` slip).

**5. Near-empty answers.** A check on counts only.

- **At least `max(1, ⌈C / 2,000⌉)` quotes in the answer.** Chosen.
  - Over the 2,122 Terra windows the logs hold, the smallest margin is 1.5 times the required quotes.
  - It refuses the recorded GLM and second-provider answers and Flash's `n-minutes-template`.
- **At least two fragments for a unit of 16 or more candidates and 6,000 or more characters.** Lost at the reading of 2026-12-04.
  - It has no margin on Terra: 2 of 1,977 wide windows give exactly 2.
  - On the bench it refused a cited Flash answer.
  - It caught nothing the quotes rule misses.
- **A rule on fragments per candidate alone.** Lost: Flash's coarse but well-cited one-fragment answers would be refused, such as `qadam-memo` with 31 quotes.

**6. Which kinds of file.**

- The stops and the coverage rule apply to native text only, because every Terra figure is native text.
  - Tables, slides and transcripts can repeat their shape row after row.
  - Their Terra answers are not on record.
- The drops of option 2 apply to every route of `build_fragments`. A drop happens only on the answer whose rejection fails the description today, so wherever a description finishes today, its note is unchanged.

**7. Window size and passes.** The owner asked for a bench of small windows and of two passes per window.

- Neither won. Flash was done 3 of 9 with today's windows, 3 of 9 with small windows and 2 of 9 with two passes. Two passes cost 3 times the calls.
- On this set, 42 of 43 texts are one window.

Not built.

## Decision

Options 1 (both), 2 with 2a (drops only on the answer that today ends the description), 3, 4, 5 (quotes only) and 6, as SPEC-078 states them. No window or pass setting is added.

## Consequences

- A runaway costs one stopped answer and a split. A loop on a short unit costs about 4,000–9,000 characters instead of 64,000.
- A slip costs today's retry and split. Only the answer that today ends the description is kept with drops.
- A fragment can reach synthesis with fewer items than the model wrote, and a signal can arrive without `modality` or `certainty`. A summary may be shorter than the model wrote. The counts are in the log.
- An answer that cites nothing is refused at discovery. Before, it could pass and fail later, in synthesis (`required_evidence`).
- The thresholds are code constants, taken from the recorded answers of 2026-12-03 and 2026-12-04. If a model's valid answers fall under them, it is refused with a named check. The thresholds are then revisited from its recorded answers, never switched per model.
- Other kinds of file keep today's stops and get no coverage check until a Terra check on them is recorded.
