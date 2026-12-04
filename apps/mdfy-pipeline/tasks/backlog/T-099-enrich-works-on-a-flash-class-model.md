---
id: T-099
title: Enrich works on a Flash-class model
status: backlog
roadmap: R-07
created: 2026-12-04
updated: 2026-12-04
---

## Goal

Enrich was measured on 2026-12-04 on `deepseek/deepseek-v4.1-flash` with reasoning off, on the invented set of 45 files that Terra describes 44 of 45 times. Of the 33 descriptions Flash finished, 15 were done. Chats were 0 of 10, and the English 47,000-character text failed. Where Flash finished, it was about three times faster than Terra; its cost was not measured per call, only bounded from above. The measurement, with every failure and its check, is kept with the T-088 bench evidence, outside this repository.

14 of the 18 failures came from reading windows (discovery), and the cause is mostly the module's, not the model's:
- **Strict fields of a fragment.** 32 of 64 rejections were `fragment_fields` on one field of one fragment: a blank text inside a `signals` row (10), a `summary` too long or blank (11), a `mentions` (6) or `passages` (5) item too long. `summary` is required; `signals`, `mentions` and `passages` are lists that may be empty. Each time the whole answer was refused, asked again, split, and often the description ended.
- **Runaway answers.** 12 discovery answers ran to the 64,000-character answer limit, 7 of them loops of the same text. Each runaway took 27–55 s and a retry. A 13th stream, also a loop, was cut when the measurement was stopped on cost.
- **Implausibly small answers pass.** Nothing checks that an answer covers its window plausibly. A GLM 5.3 answer of 1 fragment for 80 candidates, where Terra gave 18–20, was accepted (T-095).

After this task, Enrich on a Flash-class model with reasoning off finishes the kinds of text Terra finishes, or fails with a named cause, and Terra's results stay as they are:
- a near-empty or otherwise unusable window answer is caught by a model-agnostic check and takes SPEC-017's path (asked again, then split), never published silently. [T-095](T-095-a-description-with-implausibly-low-coverage-does-not-pass.md) is folded in here;
- a runaway reading-window answer is stopped early and its window is split rather than asked again at the same size, so a loop costs one short answer instead of several long ones. Whether that is a lower cap for window answers, a loop check, or both, the specification decides from the recorded answer sizes of both models: Terra's own answers on the 47,000-character text reach about 50,000 characters, so a plain cap must leave room for them;
- an invalid item of a fragment's lists (a signal with a blank field, an over-long mention or passage) is dropped and counted, by the rule of SPEC-077 (T-098): keep what is valid, drop what is not, refuse only when the minimums fail. Whether an over-long or blank `summary`, a required field, is trimmed, rebuilt or still refuses the answer, the specification decides;
- every check reads counts, sizes and shapes only, never a word of the document or a word list, and names no model.

This is groundwork for running Enrich on a local model of this class.

The owner asked for this task on 2026-12-04, answering a structured question through the product level (translation): "A task 'Enrich on Flash'". The product level recorded it in its decision on text and picture models, section "Enrich on Flash is prepared as a task of its own". Terra stays the working model.

Order: built after the change that holds T-087, T-088, T-093 and T-098 is committed. It does not depend on T-096 (the long text's synthesis): this task changes the window answers and their checks, T-096 the synthesis of a long text, so either may go first; which one the product level sets. Development runs on the recorded answers: the Flash measurement's recordings (158 answers, 13 abandoned streams), the Terra recordings of T-098's AC-4 runs and the T-088 bench answers, replayed through `scenarios/replay_provider.py` at no cost. Paid calls come only at the end, for the measurement.

## Acceptance criteria

To be cut from the specification. They will include:

- [ ] **Near-empty answers.** The recorded GLM 5.3 answer (1 fragment for 80 candidates) and the recorded near-empty Flash window answers are rejected by the new check and take SPEC-017's path. The thresholds are stated in the specification, derived from the recorded answers, and read only counts and sizes.
- [ ] **No false rejections on Terra.** Every recorded Terra window answer of the bench, all windows of the 47,000-character texts and the PDF book included, passes the new checks.
- [ ] **Runaways stopped early.** Each recorded Flash runaway, replayed, is stopped well before 64,000 characters and its window is split; the description goes on. The rule and its basis in the recorded answer sizes are stated in the specification, and no recorded Terra answer trips it. The direct summary and the later phases keep their limits.
- [ ] **Slips in a fragment's lists dropped.** Each kind of list-item slip of the measurement (a blank text in a `signals` row, an over-long `mentions` or `passages` item) is dropped and counted in the log, and the window is accepted when its minimums hold. The `summary` slips are handled as the specification decides, and a missing required key still refuses the answer.
- [ ] **Terra unchanged.** The Terra recordings of T-098's AC-4 runs, replayed, give byte-identical notes; the module's suite and the gold set of SPEC-071 pass as before.
- [ ] **Measurement.** The 45-file invented set is described once on Flash with reasoning off, on the stand, with a stop on cost that halts the whole stand. Every file is reached. The result is compared, file by file, with the 2026-12-04 measurement, and every remaining failure is named with its check. The target share of finished descriptions is set by the specification from the replayed recordings.
- [ ] Checks are kept modest: estimated before each run, capped in code and reported after it.

## Evidence

## Work log

- 2026-12-04, Orchestrator: opened at the owner's word, passed on by the product level, after the measurement of Enrich on Flash. T-095 is folded in: its near-empty answers are one of the three causes here, and one specification should set the window checks together. The synthesis rejections of the measurement (`required_evidence` 7, `shape` 3, 4 descriptions ended) are outside the owner's scope as given; the specification reports whether the window fixes remove them, and opens a task if they do not.
