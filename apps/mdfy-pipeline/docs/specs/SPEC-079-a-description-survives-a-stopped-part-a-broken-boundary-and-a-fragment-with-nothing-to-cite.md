---
id: SPEC-079
title: A description survives a stopped part, a broken boundary and a fragment with nothing to cite, and a meeting claim needs a meeting proposal
roadmap: R-06
status: ready
created: 2026-12-04
updated: 2026-12-04
---

> **Frozen (product decision 351, 2026-12-07).** Its code was not merged into this branch. Harness Enrich ([SPEC-081](../specs/SPEC-081-enrich-with-the-harness-and-check-the-note-against-the-source.md)) carries Enrich forward, so no further work is done on this record. It is kept as history; do not build from it.

## What we build

[T-099](../../tasks/done/T-099-enrich-works-on-a-flash-class-model.md) brought Enrich on Flash (DeepSeek V4.1 Flash, reasoning off) to 25 of 45 invented files described. Terra describes all 45. The owner asked for the next round (relayed by the product level, translated): "Yes, the next round". The task is [T-102](../../tasks/active/T-102-enrich-on-flash-the-next-round.md). The choices are in [DEC-083](../decisions/DEC-083-the-next-flash-rules-act-where-todays-description-fails-and-a-meeting-claim-needs-a-meeting-proposal.md).

This change does five things:

1. **A stopped unit that cannot be split is asked again once.** Today a part, or a window of one candidate, whose answer is stopped (`model_answer_truncated`) ends the description.
2. **A final window answer keeps its boundaries.** An answer whose fragments break the window's candidate order is put in order and merged, instead of being refused. An over-long fragment summary with no sentence end is cut at a word end.
3. **A fragment that offers nothing to cite is cited as itself.** On a pruned second synthesis answer, an ID that names a fragment with no reference is read as that fragment's own passage.
4. **A review passage that changes nothing is not withheld** when withholding would leave no chapter or no overview statement.
5. **A meeting claim counts only beside a proposal of `meeting_notes`.** This is the meeting-type guard, for any model.

**Why Terra stays unchanged, by design.**

- Parts 1, 2 and 4 act only where today's description fails: a unit's last chance, a final answer, the review's `no_guide_left`. Wherever a description finishes today, these parts change nothing.
- Parts 3 and 5 act on paths that can finish today. They change only an answer that breaks its own request:
  - part 3, a synthesis answer rejected twice that cites an ID the request did not offer;
  - part 5, a type answer that fills the meeting claim, which the request reserves for `meeting_notes`, beside another proposal.

  An answer that follows its request passes both parts untouched (AC-8 tests this). A model that breaks its request this way gets this treatment, whichever model it is. On record Terra never reached either path: its stand log has 0 `TEXT_SYNTHESIS_DROPPED` lines (2 `TEXT_SYNTHESIS_REJECTED`, both `unknown_candidate`, then accepted), and 0 of its 53 `DOC_TYPE_DECIDED` lines have a claim beside another proposal.
- No prompt, schema, hint or note is added. No ALL-CAPS constant of a pinned module is changed or added (`tests/request_pins.py`). So every request Terra sends before one of these paths is byte-identical.

**Precondition.** This specification amends rules of [SPEC-078](SPEC-078-a-reading-window-answer-is-guarded-by-its-size-and-coverage-and-keeps-its-valid-items.md), built under T-099. T-099 was accepted by a separate Verifier on 2026-12-04, all 15 criteria, and is in `tasks/done/`. So T-102's code lands on accepted SPEC-078 code. Once built, three SPEC-078 criteria no longer hold as written, and this specification supersedes them:

- AC-2's "a stopped part is not asked again" (part 1);
- AC-7's final `start` and `fragment_count` refusals;
- AC-8's "still refused" for `start` and `fragment_count` (part 2).

Every rule reads counts, positions, identifiers and shapes. None reads a word of the document, uses a word list, or names a model.

### What was measured

All figures come from recorded answers on invented data, replayed offline through the module's code with no model call. The Architect's scripts are kept with T-102's evidence, outside this repository; each figure names its script.

- **The replay is faithful.** T-099's live Flash run, replayed through today's code, gives the same 25 of 45, with 0 unknown requests (`replay_capture.py`, `run_flash.zsh`). Terra's three AC-4 recordings replay to their note digests `64311032`, `06121dc3` and `8f6a6bda` (`run_terra.zsh`).
- **The prototype.** The rules of parts 2, 3 and 5 were prototyped on the same code and replayed (`sim_capture.py`, `run_sim.zsh`, `sim_report.out`). Part 1 cannot be replayed: its re-ask was never sent. Part 4 was read by hand from the recorded answers.
- **The estimate** is in `estimate_t102.py` and `estimate_t102.out`. The per-unit sample over three Flash runs is in `sample_units.py`, `units.jsonl` and `b4_resample.out`.

The 20 failures of T-099's run, by cause:

| Cause | Files | What the recordings show | Part |
|---|---|---|---|
| Discovery stopped | 7: `claude-qadam-dd`, `gpt-assistant-hiring`, `en47k`, `qadam-term-sheet-outline`, `potok-4-plan`, `m-minutes-no-word`, `m-standup-en` | Each ends on a **part** whose answer was stopped: 8 stopped parts, `en47k` has two. A part is never split and a stopped answer is never asked again, so the description ends. 10 stops by repetition, 6 by the cap, 16 of 126 discovery requests (T-099's stand log) | 1 |
| `fragment_count` | 3: `ilyas`, `leila`, `marat` | Telegram chats with no blank line: one Markdown block, so **one candidate**. Flash gives one fragment per message: 4, 3 and 5 fragments, starts `[1,0,0,0]`, `[1,2,3]`, `[1,2,3,4,5]` | 2 |
| `start` order | 2: `a-planerka` (part 2, starts `[0,0]`, 2 candidates), `nomad-pay-memo` (part 1, starts `[8,5,3]`, 9 candidates) | The fragments are there; their starts are out of range or out of order | 2 |
| `fragment_fields summary length` | 1: `grok-homelab` | One sentence of 411 characters, with no sentence end within 400 | 2 |
| Synthesis `required_evidence` | 6: `n-minutes-template`, `c-dogovor`, `n4-raschet`, `n5-angar`, `n2-latin`, `potok-3-retro` | Every one has a fragment whose row offers **no reference** to cite. In 4 the request offers none at all. Flash then cites the fragment ID, or invents `:1` | 3 |
| Review `no_guide_left` | 1: `aliya` | One single passage, rejected twice for a `replace` with no row, was withheld under the limit. Withholding emptied the guide | 4 |

### Tiny texts

The product level asked whether the module sets a floor or a ceiling that a very small text can hardly meet. There is one floor, and it is not about size alone. The `fragment_count` refusals are a matter of candidates, not of size.

- **The floor: one reference to cite.** A final synthesis answer needs at least one chapter and one overview statement. Each must cite at least one reference the request offers. A reference comes only from a fragment's claims, concepts, mentions, passages or signals, not from its credits, time cues or facts. On tiny texts Flash often returns fragments with only a heading's credit, a time cue or a fact. Then the request offers no reference, and no valid answer exists:
  - `c-dogovor` (139 bytes, a heading and one sentence), `n4-raschet`, `n5-angar` and `n-minutes-template`: 0 references offered, all four failed;
  - `n2-latin`: 1 of 4 fragments with none; `potok-3-retro`: 6 of 7 with none;
  - Terra gives each of these files at least one fragment with a passage or a claim (its stand log: `SECTION_WINDOW_VALIDATED`), so it always has something to cite. The local Qwen-class model described `c-dogovor` too.

  So the floor is met by a model that grounds its fragments, and missed by one that does not. A text of a few lines is where a fragment is most likely to hold nothing but a heading or a date. Part 3 lets a fragment with no reference be cited as itself, where today's description fails.
- **Not a tiny-text ceiling: fragments per candidate.** A candidate is the start of a Markdown block (`section_windows.py`). Lines inside a paragraph become candidates only for a paragraph longer than a window (60,000 characters). So a chat of lines with no blank line is one candidate, whatever its size, and an answer may hold one fragment there (`text_fragments.py`, the `fragment_count` check). Flash splits such a chat by message: `ilyas` (1,675 bytes), `leila` and `marat`. The local Qwen-class model failed `ilyas` the same way, twice: 3 fragments for 1 candidate. Terra answers with one fragment. Part 2 takes the extra fragments into the first.
- **No other floor bites.** The coverage rule (SPEC-078, one quote per 2,000 source characters) asks for 1 quote on a tiny text, and every Flash answer here meets it. The fact bound and the chapter count gave no rejection on these files.

`a-planerka` and `n2-latin`, also small, were stopped on a tiny unit too (158 and 226 characters) and split into parts. Their final failures were a broken boundary and the floor above.

### 1. A stopped unit that cannot be split is asked again once

This applies to guarded discovery only (native text, SPEC-078 part 1), where a stop comes early and costs little.

- Today a stopped answer (`answer_limit` or `answer_repetition`) splits a window of 2 or more candidates. This stays.
- A unit that cannot be split, a part or a window of one candidate, is now asked again once at its size. The request carries today's retry note with `check: answer_truncated, field: answer, rule: truncated`.
- The stop does not count as one of the unit's 2 answers. It is counted as a timeout is: on its own, at most 1 a unit. So a unit has at most 2 answers, 2 timeouts and 1 stop.
- The answer after the re-ask is judged as any answer: when it is the unit's second answer, it is the final answer (part 2 and SPEC-078 part 2 apply).
- A second stop on the same unit ends the description `model_answer_truncated`, as today.

On the recordings, 8 stopped parts in 7 files would each get one more request. 6 were the part's first answer. 2 were its second, so their re-ask is the final answer: `potok-4-plan` part 2 and `en47k` window 2 part 1.

What a re-ask can give, from three Flash runs of the same units (`b4_resample.out`):

- On small units a stop is mostly chance. The 11 stopped units under 3,000 characters were sampled 13 times in the other runs. 11 answers were complete (valid or rejected). 2 stopped again: `gpt-assistant-hiring` part 2 (2,442 characters) and `nomad-pay-memo`'s window (1,671).
- On the 47k text the cap stops recur: windows of 11,895 to 14,874 characters were stopped in two or three runs. Part 1 does not rescue `en47k`, and the estimate does not count it.

**This departs from the brief**, which said to split the window instead of losing it. Three options were weighed (DEC-083):

- split a stopped part again: at least 2 requests instead of 1, and a part of one candidate cannot be split (`m-standup-en` part 2);
- re-ask once, then split a part of 2 or more candidates on a second stop: 7 of the 8 stopped parts have 2 or more candidates, so this would help where stops recur, as on `en47k`. It adds a third level of units to `absorb_discovery`;
- re-ask once (chosen): the smallest change, and 11 of 13 resamples completed.

The live run (AC-9) counts the re-asks that stop again. If they recur on parts of 2 or more candidates, the mixed option is the next step.

### 2. A final window answer keeps its boundaries

This applies to the answer whose rejection today ends the description (SPEC-078 part 2): a part's second answer, or the second answer of a window of one candidate. It applies on every route of `build_fragments`, as SPEC-078 part 2 does. Any other answer is checked as today and asked again or split with today's note.

Before the field rules of SPEC-078 part 2, the fragments are put in order:

1. A fragment whose `start` is not an integer from 1 to the unit's number of candidates is merged into the fragment before it in the answer. When it is the first fragment, its `start` becomes 1.
2. The fragments are ordered by `start`. Fragments with the same `start` are merged into the first of them.
3. The first fragment's `start` becomes 1.

**Order of checks.**

1. Shape first. The ordering runs only when `fragments` is a non-empty list and every fragment is an object with exactly the schema's keys. Otherwise the answer goes to SPEC-078 part 2's rules unchanged, and they refuse it as today.
2. Then the ordering and merging above.
3. Then SPEC-078 part 2's field rules, on the fragments that are left. A faulty `title` or a blank `summary` of a kept fragment is refused or dropped as today.

**Merging.** The kept fragment keeps its `title` and its `start`.

- The merged fragment's `title` is not read or checked.
- Its `summary` is appended when it is a string that is not blank: the kept summary with trailing white space removed, one space, the merged summary stripped. The result is then checked by the summary rule below.
- Each list field (`credits`, `claims`, `concepts`, `mentions`, `time_cues`, `passages`, `signals`) is appended when it is a list in both fragments. Otherwise it is skipped, and that is not a refusal. SPEC-078's list limits then keep the first items.
- Grounding then checks every quote against the kept fragment's span, as today.

**Counts.** `rule=merged` counts each fragment merged away. `rule=moved` counts each fragment whose `start` was set to 1. `rule=ordered` counts 1 for an answer whose starts were out of order.

**Summary with no sentence end.** An over-long `summary` is cut back to its last sentence end within 400 characters, as today, by `cut_to_sentence`, which is not changed. With no sentence end there:

- the first 399 characters are cut at their last space (U+0020);
- trailing spaces and the characters `,`, `;`, `:`, `-` and `—` are removed;
- `…` is added.

A summary with no space in its first 399 characters is refused as today. This cut is made only in `_prune_window`, on the final answer. A fragment summary reaches only the synthesis input.

**Still refused:** 0 fragments; a fragment that is not an object or has missing or extra keys; a faulty `title` or blank `summary` of a kept fragment.

On the recordings (`sim_report.out`), every final answer refused today for these causes is accepted:

| File | Unit | Rule | After it |
|---|---|---|---|
| `ilyas` | window, 1 candidate | 3 fragments merged | Discovery done; the type request was never recorded |
| `leila` | window, 1 candidate | 2 merged | The same |
| `marat` | window, 1 candidate | 4 merged | The same |
| `a-planerka` | part 2, 2 candidates | first moved to 1, 1 merged | The same |
| `nomad-pay-memo` | part 1, 9 candidates | ordered, first moved to 1 | Part 2 was never recorded |
| `grok-homelab` | part 1, 8 candidates | summary cut at a word end | Part 2 was never recorded |

The local model's two `ilyas` answers (3 fragments for 1 candidate) would be merged the same way.

### 3. A fragment that offers nothing to cite is cited as itself

This applies only where SPEC-078 part 4 prunes a level-1 or intermediate synthesis answer: rejected twice, the second time on `shape` or `required_evidence`. A first answer, and a second answer that is accepted, are unchanged. An editorial answer cites candidates, not references, so part 3 does not act there.

It applies to every caller of `synthesize_text` without speech options: native text and the formats described as text. **Speech is out of scope:** its source and links differ, and it is answered as today.

Before the reference rules of SPEC-078 part 4, each cited ID that was not offered is read:

- When it names a fragment of the request whose row offers **no** reference, it is read as that fragment's own passage. The ID names the fragment when it equals the fragment ID, or is the fragment ID followed by `:` and anything.
- Any other ID not offered is dropped, as today. In particular a bare ID of a fragment that does offer references is not read. The model had something to cite there.

**The fragment's own passage** is one reference, made by code. `synthesize_text` already receives the `body` and its `spans`. From them it computes the passage of a fragment when one is needed, and hands that function to the pruning of level-1 and intermediate answers.

- **Where.** It is taken from the fragment's bytes, `start_byte` to `end_byte` of the body, inside eligible spans only.
- **What.** It is the first line there that holds a character other than white space. The quote runs from that character to the line's end, with trailing white space removed. It is one exact contiguous quote of the body.
- **Size.** Over 800 characters, it is cut at its last space (U+0020) within 800. With no space there, it is cut at 800. No `…` is added.
- **Not widened.** `_passage_context` is not applied.
- **Link.** It carries the fields of a grounded discovery quote on that route: `quote`, `start_byte`, `end_byte`, `source` as the span gives it (else `native`), and `page` where the span has one.
- **ID.** The fragment ID followed by `:0`. The request in which an ID is read never offered `…:0`. A passage kept by an intermediate answer then travels to the next level as any kept reference does.
- **None.** A fragment with no eligible line has no passage. Its IDs are dropped as today.

A chapter in which a reference was read gets as `fragment_ids` the fragments of its references, as a chapter that lost a reference does today (SPEC-078 part 4).

On the recordings (`sim_report.out`):

- All 6 `required_evidence` failures are accepted at level 1. Each goes on to the source review, which was never recorded.
  - `n-minutes-template`: 4 IDs read; `c-dogovor`: 8; `n4-raschet`: 2; `n5-angar`: 2.
  - `n2-latin`: 3 read; 2 chapters, 6 references and 3 overview statements dropped, because they cite bare IDs of fragments that offer references.
  - `potok-3-retro`: 17 read; 1 chapter, 2 references and 1 overview statement dropped.
- `sozvon-sanzhar`, done today, has 5 of 8 fragments with no reference. Its pruned answer now keeps 8 references read as fragment passages. Today 5 of its overview statements were dropped there, which was the main gap of T-099's reading of notes. Its review then differs and was never recorded.
- The wider reading (every fragment ID, `sim_report_fragref_all.out`) also accepts all 6, and drops nothing in `n2-latin` and `potok-3-retro`. It was not taken: it reads an ID where the model had real references to cite, which is the repair DEC-081 refused.

The prototype used a placeholder link for the passage. The built passage gives the same IDs read. The drops may differ (AC-7).

The other choice was to offer a code-made passage for every fragment with no reference in every request. It was not taken. Terra's base AC-4 run and its run 6 each have one fragment with no reference in a level-1 request, so Terra's requests would change (`capture-terra-*.jsonl`).

### 4. A review passage that changes nothing is not withheld when withholding would empty the guide

Today (SPEC-078 part 5) a single passage rejected twice is left unreviewed, and what it alone supports is withheld, up to `unreviewed_limit`. Only the passage past the limit keeps its second answer with drops. This stays.

New, at one point only: when withholding the unreviewed passages would leave no chapter or no overview statement (today `no_guide_left`, which fails the description):

- each unreviewed passage whose second answer, under SPEC-078 part 5's drop rules, changes nothing (every change it names is dropped) is not withheld. It counts as reviewed, and its drops are logged;
- the other unreviewed passages stay withheld;
- then the guide is checked as today. If it is still empty, the description fails as today.

**When "changes nothing" is judged.** It is judged when the passage is rejected the second time, against the guide and the batch's indexes at that moment, because they are gone at `no_guide_left`. The result is kept with the passage until then. Meanwhile such a passage still counts toward `unreviewed_limit`.

On the recordings, `aliya` has one such passage (r1): its second answer is `replace` with no row, for chapter `c1`. It changes nothing after drops, so it is not withheld and the drafted guide stands. Part 4 was read by hand from the recordings, not replayed. The review is the last model step of a text description, so the built replay of `aliya` ends `done` with no unknown request (AC-7).

### 5. A meeting claim counts only beside a proposal of `meeting_notes`

**Why the guard let a memo through.** The type request (SPEC-071, `text_type.py`) asks for `doc_type` and a `meeting_record`, and tells the model to fill the record only for `meeting_notes`. Code checks only that each piece's words occur in its row. Then `decide_doc_type` makes any proposal other than `chat` into `meeting_notes` when the claim holds a valid piece (DEC-071).

- On `qadam-memo`, Flash proposed `report` and still filled the claim from the memo's section on the first meeting: 2 gathering, 3 people and 2 date pieces, all valid. Code decided `meeting_notes` (`reason=meeting_grounded`).
- Terra proposed `report` with an empty claim, and the memo was a report.
- Over Terra's 53 `DOC_TYPE_DECIDED` lines on the stand (45 files and repeats) and SPEC-071's 78 decisions, no claim was ever filled beside another proposal. On Flash's 25, three were: `qadam-memo` (`report`), `n7-sklad` (`note`) and `sozvon-sanzhar` (`note`). Terra decided `report`, `note` and `meeting_notes` for them.

So the check proves that the words exist in the source. It cannot prove that the document as a whole is a meeting record. That was the model's restraint, and SPEC-071's open question 9 foresaw exactly this case.

**The rule.** `decide_doc_type` counts the claim only when the proposal is `meeting_notes`. The claim can now only veto `meeting_notes`, never promote another type to it.

DEC-071 weighed exactly this rule and refused it: it "leaves the decision to the unchecked enum". That reason yields now. Promotion never fired on Terra, in 78 and 53 decisions. On Flash it fired 3 times, and 2 of them were false.

| Proposed | Valid pieces | Decided | `reason` |
|---|---|---|---|
| `chat` | any | `chat` | `chat_first` or `proposed`, as today |
| `meeting_notes` | 1 or more | `meeting_notes` | `meeting_grounded`, as today |
| `meeting_notes` | 0 | `note` | `meeting_unsupported`, as today |
| any other | 1 or more | the proposed type | `meeting_unproposed` (new); `meeting_refs=0`, and `meeting_refs_dropped` = the valid pieces `_accept` returned |
| any other | 0 | the proposed type | `proposed`, as today |

A date-only claim gives 0 valid pieces, so it is decided `proposed`, as today. Under `meeting_unproposed`, `meeting_refs_dropped` counts pieces that were valid but not counted. That is a second meaning of the key, accepted so that the relay needs no new key.

On Flash's recorded run, `qadam-memo` becomes `report` and `n7-sklad` `note`, both as Terra decided. `sozvon-sanzhar`, a call record that Flash proposed as `note`, becomes `note`: a meeting lost on Flash. It applies on every route that calls `decide_doc_type`, speech included.

**The owner's word, 2026-12-04** (relayed by the product level, translated): "Accept the loss of one". On Flash a false meeting is worse than a missed one. The bar there is 0 false meetings, and misses are allowed. Terra stays unchanged.

The other choices were weighed. One counts only pieces in the opening rows, but `qadam-memo`'s gathering is row 3 of 32. The other asks the type again on a contradiction, but that needs a new hint constant and its gain is unknown.

### Logs

| Event | New keys or values |
|---|---|
| `SECTION_MODEL_RETRY` | `reason=model_answer_truncated check=answer_truncated` on a re-asked unit (part 1) |
| `SECTION_ITEMS_DROPPED` | `check=fragment_count field=fragments rule=merged`; `check=start field=start rule=ordered` or `rule=moved`; `check=fragment_fields field=summary rule=cut_at_word` (part 2) |
| `TEXT_SYNTHESIS_DROPPED` | `check=required_evidence field=evidence rule=fragment_passage count=…`, the number of IDs read; the IDs themselves are not logged, because the relay accepts no `-` in a code value (part 3) |
| `TEXT_SOURCE_REVIEW_DROPPED` | its usual lines for a passage kept by part 4, with `passage=…`; no `TEXT_SOURCE_REVIEW_WITHHELD` for it |
| `DOC_TYPE_DECIDED` | `reason=meeting_unproposed` (part 5) |

Every value is in the relay's code form. `apps/server/src/PipelineProcess.ts` is expected to need no change; the Implementer confirms it with the relay's own test.

### Expected result on the 45 files

The live run is a new sample: every file is asked again. So the estimate is per file and per group: the chance to pass discovery, times the chance to finish after it (`estimate_t102.out`).

| Group | Files | T-099 done | Discovery pass, low–high | After discovery, low–high | Expected done |
|---|---|---|---|---|---|
| Text under 2 KB | 28 | 18 | 0.90–0.98 | 0.85–0.97 | 21.4–26.6 |
| Text of 2 KB or more | 15 | 5 | 0.62–0.85 | 0.78–0.92 | 7.3–11.7 |
| Speech | 2 | 2 | | | 2 |
| **All** | 45 | 25 | | | **30.7–40.3** |

The basis of each rate:

- **Discovery, small:** today 23 of 28 pass. The 5 that failed are 3 rescued in the replay by part 2, and 2 stopped tiny parts left to part 1's re-ask.
- **Discovery, large:** today 7 of 15 pass. Of the 8 that failed:
  - `marat` is rescued in the replay;
  - `grok-homelab` and `nomad-pay-memo` pass part 1 in the replay and still need part 2;
  - 4 stopped parts are left to the re-ask;
  - `en47k` is not counted.
  - The file-by-file cross-check gives 0.71–0.85.
- **After discovery:** today 23 of 30 text files that reached the type request finished. The 7 that did not are the 6 synthesis failures, all accepted at level 1 in the replay, and `aliya`. The low end allows 1 in 4 of the rescued syntheses to fail later in a review that was never recorded, and new samples to fail as often as today.
- **Re-ask:** one more answer for a stopped part passes 0.45–0.80 of the time. That is a stop rate of 12.7 % a request, 2 of 13 resamples stopped again, today's unit pass rate of 43 of 56, and the final-answer rules.

- **Target:** at least 30 of 45 done, the low end of the estimate. One run of 45 files varies by about ±3 files (binomial, p ≈ 0.75). A result under 30 is reported as a finding, not explained away.
- **What stays out of reach:** `en47k` (cap stops recur on its large windows), and any file whose rescued synthesis fails later in an unrecorded review.
- **Cost:** about $0.30 to $0.45. T-099's run cost $0.2504 for 268 requests. About 136 more requests are expected in the high case: the later steps of the rescued files, and about 8 re-asks. The run's stop is $1.00, in code, as T-099's was.

### Where each rule applies

| Rule | Applies to | Why |
|---|---|---|
| Re-ask after a stop (part 1) | Guarded discovery: native text | Stops come early and cheap there. A 64,000-character runaway elsewhere is not asked again |
| Boundaries and the summary cut (part 2) | Every route of `build_fragments`, the final answer only | As SPEC-078 part 2: only the answer whose rejection ends the description |
| Fragment passage (part 3) | Every caller of `synthesize_text` except speech; the pruned level-1 or intermediate answer only | As SPEC-078 part 4; speech's source and links differ |
| Review re-admission (part 4) | `review_guide`, only at `no_guide_left` | As SPEC-078 part 5 |
| Meeting claim (part 5) | Every caller of `decide_doc_type` | The type answer's contradiction is the same on every route |

## Acceptance criteria

### AC-1 · A final window answer keeps its boundaries (module tests, no cost)

- **Verified by:** `tests/test_window_drops.py` and `tests/test_discovery_recovery.py`, with invented answers:
  - 4 fragments with starts `[1,0,0,0]` for 1 candidate;
  - `[1,2,3]` for 1 candidate;
  - `[0,0]` for 2 candidates;
  - `[8,5,3]` for 9 candidates;
  - `[1,3,3]` for 4 candidates;
  - 0 fragments;
  - a fragment with an extra key.

  Each is given as a window's first answer with a valid retry; as both answers of a window of several candidates; as both answers of a part; and as both answers of a window of 1 candidate.
- **Passes when:**
  - as a first answer, or on a window of several candidates, it is refused and asked again or split with today's note, byte for byte, and nothing is merged;
  - as a final answer, the kept fragments have starts `[1]`, `[1]`, `[1]`, `[1,5,8]` and `[1,3]`;
  - each merged fragment holds the lists of those merged into it, within the list limits, and a summary cut by the summary rule;
  - quotes outside a kept fragment's span are omitted by grounding, as today;
  - 0 fragments and the extra key are still refused with today's check.
- **Trace:** `SECTION_ITEMS_DROPPED check=fragment_count field=fragments rule=merged count=…`, `check=start field=start rule=ordered|moved`.

### AC-2 · An over-long summary with no sentence end is cut at a word end (module tests, no cost)

- **Verified by:** `tests/test_window_drops.py`: a final answer with a 411-character summary that has no sentence end within 400 characters; one with no space within 400 characters; and the same answers as first answers.
- **Passes when:**
  - as a final answer, the first is kept, cut at its last space so that the text and `…` fit in 400 characters;
  - the second is refused with today's check;
  - as first answers, both are refused and asked again as today.
- **Trace:** `SECTION_ITEMS_DROPPED check=fragment_fields field=summary rule=cut_at_word count=1`.

### AC-3 · A stopped unit that cannot be split is asked again once (module tests and scenario, no cost)

- **Verified by:**
  - `tests/test_answer_guard.py` and `tests/test_discovery_recovery.py`, with scripted stops on: a window of 3 candidates; a part; a window of 1 candidate; a part whose first answer is rejected and second stopped; a part stopped first, whose re-ask is rejected and whose next answer is final with drops; a part stopped twice; and a part with a timeout, then a stop, then a valid answer;
  - `scenarios/check_runaway_stops.py` over the recorded Flash streams, with a fake upstream that answers each re-ask from a scripted valid answer.
- **Passes when:**
  - the window of 3 candidates is split, as today, with no re-ask;
  - the part and the 1-candidate window are asked once more, with today's retry note naming `answer_truncated`, and a valid answer is committed;
  - after a rejected answer and a stop, the re-ask's answer is final and parsed with drops;
  - after a stop and a rejected re-ask, the next answer is asked with today's note, and it is final and parsed with drops;
  - a second stop ends the description `model_answer_truncated`;
  - the timeout and the stop are each counted on their own: the unit is answered;
  - an unguarded route (a PDF or speech window) is not asked again after a stop;
  - in the scenario, each of the 8 stopped part streams of T-099's run leads to exactly one re-ask of that part, and no unit is asked more than 2 answers, 2 timeouts and 1 stop.
- **Trace:** `SECTION_MODEL_FAILED child_end=…`, `SECTION_RECORD_REJECTED check=answer_truncated`, `SECTION_MODEL_RETRY reason=model_answer_truncated check=answer_truncated`.

### AC-4 · A fragment with no reference is cited as itself, only on a pruned answer (module tests, no cost)

- **Verified by:** `tests/test_synthesis_drops.py`, for a level-1 final and an intermediate answer, over native text, over a request whose rows are: one fragment with no reference; and one fragment with references. Answers cite:
  - the bare ID of the first;
  - the first's ID with `:1`;
  - its ID with `:`;
  - the bare ID of the second;
  - `:9` of the second.

  Each is given as the first answer with a valid second answer, and as both answers.
- **Passes when:**
  - as a first answer, it is asked again with today's hint, and the valid second answer gives today's result, byte for byte;
  - as both answers, the first three are read as the first fragment's own passage, `…:0`, with its exact quote and byte range;
  - the last two are dropped, as today;
  - a chapter with a read reference has `fragment_ids` recomputed;
  - an answer left with no chapter or overview statement fails as today;
  - the request in which an ID is read never offered `…:0`; a passage kept by the intermediate answer reaches the next level's request as any kept reference does;
  - the passage is the first eligible line of the fragment, exact, not widened, and a fragment with no eligible line gives no passage;
  - an editorial answer and a speech synthesis are pruned as today.
- **Trace:** `TEXT_SYNTHESIS_DROPPED check=required_evidence field=evidence rule=fragment_passage count=…`.

### AC-5 · A review passage that changes nothing is not withheld only where the guide would empty (module tests, no cost)

- **Verified by:** `tests/test_review_drops.py` and `tests/test_review_withholding.py`, with:
  - two single passages, each rejected twice with `replace` and no row, whose withholding empties the guide, judged at the second rejection;
  - the same, where withholding leaves a chapter and an overview statement;
  - one passage whose second answer has a valid change beside the slip;
  - one with `addition_out_of_range`.
- **Passes when:**
  - in the first, neither passage is withheld, the drafted guide stands and the review completes;
  - in the second, both stay withheld, as today;
  - in the third and fourth, the passage stays withheld, and the description fails `no_guide_left` when nothing else is left.
- **Trace:** `TEXT_SOURCE_REVIEW_DROPPED check=invalid_replacement … passage=…`; no `TEXT_SOURCE_REVIEW_WITHHELD` for a kept passage.

### AC-6 · A meeting claim counts only beside a proposal of `meeting_notes` (module tests, no cost)

- **Verified by:** `tests/test_doc_type.py`: the decision table of part 5, and type answers that propose `report`, `note`, `plan`, `chat` and `meeting_notes`, each with a valid claim and with an empty one.
- **Passes when:**
  - each decision and `reason` is as part 5's table says;
  - `report`, `note` and `plan` with a valid claim are decided as proposed, with `reason=meeting_unproposed`, `meeting_refs=0` and `meeting_refs_dropped` equal to the pieces;
  - the SPEC-071 gold set and `tests/test_speech_golden_notes.py` pass unchanged.
- **Trace:** `DOC_TYPE_DECIDED proposed=report decided=report reason=meeting_unproposed`.

### AC-7 · The built rules give the prototype's verdicts on T-099's Flash run (replay, no cost)

- **Verified by:** T-099's recorded Flash run (`flash-enrich.jsonl` and its partial file) replayed through the built code, in process as `replay_capture.py` does, for the 43 text files.
- **Passes when:**
  - `ilyas`, `leila`, `marat` and `a-planerka` pass discovery and stop at the type request, which was never recorded;
  - `grok-homelab` and `nomad-pay-memo` pass their part 1 and stop at part 2's request;
  - `n-minutes-template`, `c-dogovor`, `n4-raschet`, `n5-angar`, `n2-latin` and `potok-3-retro` are accepted at synthesis level 1 and stop at the source review's first request;
  - each with the merges, moves, cuts and IDs read that `sim_report.out` lists; the drops are measured with the built passage and may differ from the prototype's placeholder;
  - `aliya` ends `done` with 0 unknown requests;
  - `sozvon-sanzhar` reads 8 fragment passages and stops at the source review's first request;
  - the stopped files each send one re-ask of their first stopped part, which was never recorded, and stop there; `en47k` sends at most one re-ask per stopped part (up to 2), the others one;
  - every other file ends as in the plain replay, its note byte-identical, except `qadam-memo` (`doc_type: report`) and `n7-sklad` (`doc_type: note`), whose notes differ only in the type.

### AC-8 · Terra is unchanged (replay and suite, no cost)

- **Verified by:**
  - Terra's three AC-4 recordings replayed through the built code (`run_terra.zsh`);
  - `tests/request_pins.py`;
  - `uv run --locked pytest`;
  - Terra's stand log: its 53 `DOC_TYPE_DECIDED` lines and its `TEXT_SYNTHESIS_DROPPED` lines;
  - module tests in which a synthesis answer cites only offered references, and a type answer leaves the claim empty beside another proposal.
- **Passes when:**
  - the three notes are byte-identical, with digests starting `64311032`, `06121dc3` and `8f6a6bda`, 0 unknown requests, and none of this specification's events or values written;
  - the pins are unchanged, so no ALL-CAPS constant of a pinned module is changed or added;
  - an answer that follows its request passes parts 3 and 5 unchanged, byte for byte;
  - the suite passes;
  - tests that asserted a refusal or a failure this specification turns into a merge, a re-ask, a reading or a decision are changed to assert it, each named in the task. Expected among them: the decision table in `test_doc_type.py`; final-answer `start` and `fragment_count` refusals in `test_window_drops.py` and `test_discovery_recovery.py`; a stopped part that failed in `test_answer_guard.py`;
  - none of Terra's 53 decisions has a valid claim beside another proposal, and Terra's stand log has 0 `TEXT_SYNTHESIS_DROPPED` lines, so parts 3 and 5 leave Terra's run unchanged.

### AC-9 · Flash on the 45 files reaches the target, or names why (live, paid)

- **Verified by:** the 45-file invented set, described once on the stand:
  - on Flash with reasoning off and the job's request of T-099's run;
  - every answer recorded;
  - under a stop of $1.00 in code that halts the whole stand.
- **Passes when:**
  - every file is reached;
  - at least 30 of 45 are done;
  - every failure is named with its phase and check;
  - the result is compared file by file with T-099's run;
  - the re-asks, merges, summary cuts, fragment passages, re-admitted passages and `meeting_unproposed` decisions are counted;
  - `qadam-memo`, when done, is not `meeting_notes`;
  - a Verifier reads up to 5 done notes that carry a merge, a fragment passage or a re-admitted passage, and says whether each still reads true to its source.
- **Cost:** estimated before the run at $0.30 to $0.45 (`estimate_t102.out`), under the $3 a task and $10 a day rule. Reported after, from the key's own usage.
- **Trace:** `DESCRIPTION_FAILED phase=… reason=…` per failure, and the events of the logs table.

## Scope of change

What may change:

- **`section_models.py`.** `absorb_discovery`: the re-ask after a stop on a unit that cannot be split, for guarded requests (part 1). `RETRY_NOTE` is not changed.
- **`text_fragments.py`.** The boundary normalization and the summary cut on the final answer (part 2), and the keyword that tells `absorb_discovery` the request is guarded.
- **`section_evidence.py`.** A word-end cut beside `cut_to_sentence`, if the Implementer puts it there. `cut_to_sentence` itself is not changed: `synthesis_prune.py` imports it.
- **`synthesis_prune.py`, `text_synthesis.py`.** The reading of a fragment ID as its own passage on the pruned answer, and the passage itself, computed in `synthesize_text` from `body` and `spans` (part 3). `speech/guide.py` is not changed.
- **`text_source_review.py`.** The re-admission at `no_guide_left` (part 4).
- **`description.py`, `text_type.py`.** `decide_doc_type` and its log values (part 5).
- **`scenarios/check_runaway_stops.py`.** The re-ask (AC-3).
- **Tests,** as AC-8 says.
- **Records.** SPEC-017, SPEC-071 and SPEC-078 each get a dated line pointing here where their rule is refined. DEC-080 and DEC-081 each get `amended_by: DEC-083`. DEC-071's line becomes `amended_by: DEC-072, DEC-083`. The map and `AGENTS.md` describe the new behaviour.

What must not be touched:

- any ALL-CAPS constant of a module that `tests/request_pins.py` hashes: prompts, schemas, hints, `RETRY_NOTE`, `DOC_TYPE_RULE`, `TYPE_CLAIM`;
- the stream stops, caps and repetition measure of SPEC-078 part 1;
- `model_config.py` and the time budget;
- the note formats;
- the candidates of `section_windows.py`. Line candidates for short paragraphs would change Terra's discovery requests.

What must keep working:

- Terra's notes, byte for byte;
- every test, the SPEC-071 gold set and the speech golden notes.

## Open questions

- [non-blocking] Part 1 re-asks a stopped part instead of splitting it again, which departs from the brief. If the live run shows re-asks stopped again on parts of 2 or more candidates, the mixed option (re-ask, then split) is the next step. It is not measurable offline: no re-ask was ever sent.
- [non-blocking] Part 3's passage is the fragment's first line holding text, a heading on most tiny texts. A chapter that cites it is anchored to that line, not to the whole fragment. AC-9's reading of notes is the check.
- [non-blocking] Part 5 loses `sozvon-sanzhar`'s meeting type on Flash, which Terra decides as a meeting from its own proposal. Recall of meetings on a model that does not propose `meeting_notes` is left to the type definitions (SPEC-071).
- [non-blocking] The local Qwen-class model's run (T-099 AC-14) was still going at the time of reading. Its `ilyas` answers are covered by part 2. Its recorded requests did not match this replay's digests, so parts 1, 3 and 4 are not measured on it.

## Reading

2026-12-04. One reading by a Verifier (Claude Opus 5.5): ready after fixes, with 6 blocking and 12 non-blocking points. The Architect applied them the same day.

Blocking, all applied:

- **B1, the passage could not be built.** Part 3 now says where the passage is computed (`synthesize_text`, from `body` and `spans`), which link fields it carries, and that it is not widened. Speech is out of scope.
- **B2, AC-4 could not pass.** Part 3 and AC-4 no longer cover the editorial answer. The `:0` line now says that a kept passage travels on to the next level.
- **B3, Terra's sameness was shown only on record.** "What we build" now argues it by design: parts 1, 2 and 4 act only where a description fails; parts 3 and 5 change only an answer that breaks its own request. AC-8 adds the stand-log counts and a test that a conforming answer passes unchanged. The owner's word on part 5 is written in.
- **B4, the re-ask evidence was false.** Corrected: 8 stopped parts in 7 files; 2 of 13 resamples stopped again (`b4_resample.out`). AC-3 and AC-7 follow.
- **B5, the merge rules were unclear.** Part 2 now gives the order of checks, what is merged and how, and what each count counts. These are the prototype's semantics.
- **B6, T-099 first.** The precondition is written and met: T-099 is accepted. The three SPEC-078 criteria this specification supersedes are named.

Non-blocking:

- Applied: N1 (DEC-071's refused option, the veto-only effect, the owner's word), N2 (the key's second meaning, stated), N3 (count only), N4 (`aliya` has one passage; when "changes nothing" is judged), N5, N6, N7, N8, N9, N10, N11 and N12.
- N12 departs from the brief: the departure and the mixed option are stated in part 1 and weighed in DEC-083. The re-ask alone is kept, the smallest change, with the live run to decide.
