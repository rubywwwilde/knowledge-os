---
id: DEC-083
title: The next Flash rules act only where today's description fails, and a meeting claim needs a meeting proposal
status: accepted
date: 2026-12-04
decided_by: architect; the owner for part 4(d), 2026-12-04
---

> **Frozen (product decision 351, 2026-12-07).** The code it describes (the next rules of the earlier Enrich on Flash) was not merged into this branch. Harness Enrich ([SPEC-081](../specs/SPEC-081-enrich-with-the-harness-and-check-the-note-against-the-source.md)) carries Enrich forward, so no further work is done on this record. It is kept as history; do not build from it.

## Context

[SPEC-078](../specs/SPEC-078-a-reading-window-answer-is-guarded-by-its-size-and-coverage-and-keeps-its-valid-items.md) brought Enrich on Flash to 25 of 45 invented files. Terra describes all 45. The 20 failures were replayed offline through the module's code, with no model call. Every figure here is in [SPEC-079](../specs/SPEC-079-a-description-survives-a-stopped-part-a-broken-boundary-and-a-fragment-with-nothing-to-cite.md).

- 7 files end on a **part** whose answer was stopped: 8 stopped parts, `en47k` has two. A part is never split, and a stopped answer is never asked again ([SPEC-017](../specs/SPEC-017-absorb-a-rejected-discovery-answer.md), SPEC-078).
- 6 files end on a final window answer that breaks the window's candidates. 3 are chats with no blank line, so one candidate, split by message. 2 have starts out of range or order. 1 has a summary sentence of 411 characters. [DEC-080](DEC-080-a-window-answer-is-stopped-by-a-cap-from-its-window-and-a-repetition-measure-and-keeps-its-valid-items.md) kept `start` and `fragment_count` refused.
- 6 files end at synthesis on `required_evidence`. Each has a fragment that offers no reference; 4 offer none at all. No valid answer exists then. [DEC-081](DEC-081-a-synthesis-or-review-answer-drops-an-invalid-part-instead-of-being-refused.md) refused to repair a fragment ID.
- 1 file ends at review: withholding emptied the guide.
- The meeting-type guard ([DEC-071](DEC-071-code-decides-meeting-notes-from-a-grounded-claim-and-chat-comes-first.md)) made a memo a meeting on Flash. The model proposed `report` and filled the meeting claim from the memo's section on a meeting. The claim's words occur in the source, so code promoted it.

Terra's requests must stay byte-identical (`tests/request_pins.py`), and no rule may name a model or a format.

## Options

1. **A stopped part.**
   - (a) Split it again: at least 2 requests, and impossible for a part of 1 candidate.
   - (b) Ask it again once with today's retry note.
   - (c) Leave it.
   - (d) Ask it again once, and split a part of 2 or more candidates on a second stop. 7 of the 8 stopped parts have 2 or more candidates. This helps where stops recur, as on the 47k text, but it adds a third level of units.

   In three Flash runs, the 11 stopped units under 3,000 characters were sampled 13 times. 11 answers were complete; 2 stopped again.
2. **Broken boundaries.**
   - (a) Refuse as today.
   - (b) Add line candidates to short paragraphs. This changes Terra's discovery requests.
   - (c) On the final answer only, order the fragments, merge the extra ones into the one before, and start at 1.
3. **A fragment with nothing to cite.**
   - (a) Offer a code-made passage for each such fragment in every request. Terra's base AC-4 run and its run 6 have such a fragment, so their requests would change.
   - (b) On the pruned second answer, read any cited fragment ID as its own passage. This repairs IDs where the model had real references.
   - (c) As (b), only for fragments that offer no reference.
4. **The meeting claim.**
   - (a) Keep DEC-071.
   - (b) Count only pieces in the opening rows. The memo's gathering is row 3.
   - (c) Ask the type again on a contradiction. This needs a new hint constant.
   - (d) Count the claim only beside a proposal of `meeting_notes`. DEC-071 weighed this and refused it, because it "leaves the decision to the unchecked enum".

## Decision

- **1(b):** a part or a window of 1 candidate, on guarded discovery, is asked again once after a stop. A second stop fails as today. This amends SPEC-017's and SPEC-078's "never asked again at its size" for that case only. It departs from the brief, which said to split. On small units a stop is mostly chance, and (b) is the smallest change. If the live run shows re-asks stopping again on parts of 2 or more candidates, (d) is the next step.
- **2(c):** this amends DEC-080 for `start` and `fragment_count` on a final answer. An over-long summary with no sentence end is cut at a word end.
- **3(c):** this amends DEC-081's option 2 for a fragment that offers nothing to cite. The reference is a code-made exact quote, so nothing is guessed: the model named the fragment, and the fragment is all it could name.
- **4(d):** this amends DEC-071. The claim can now only veto `meeting_notes`, never promote. DEC-071's reason for refusing (d) yields: promotion never fired on Terra, in SPEC-071's 78 decisions and the stand's 53, and on Flash it fired 3 times, 2 of them false.
- **The owner's word, 2026-12-04** (relayed by the product level, translated): "Accept the loss of one". On Flash a false meeting is worse than a missed one. The bar there is 0 false meetings, and misses are allowed. Terra stays unchanged.
- **Terra unchanged, by design.** Parts 1 and 2 and the review rule act only where today's description fails. Parts 3 and 5 change only an answer that breaks its own request: an ID the request did not offer, or a meeting claim beside another proposal. No prompt, schema or constant is added. On record Terra never reached parts 3 or 5. Its stand log has 0 `TEXT_SYNTHESIS_DROPPED` lines and 0 claims beside another proposal in 53 decisions. In three replays no rule fired and the notes kept their digests.
- **Precondition.** T-099, which built SPEC-078, was accepted on 2026-12-04 before this code lands.

## Consequences

- Expected Flash result: 30.7 to 40.3 of 45. The target is at least 30, against T-099's 25. The 47k text stays out of reach.
- Cost: about $0.30 to $0.45 for the live run, under a stop of $1.00 in code.
- On Flash, two false meetings go (`qadam-memo`, `n7-sklad`), and one true meeting proposed as `note` is lost (`sozvon-sanzhar`). Meeting recall on such a model rests on the type definitions.
- A chapter may now cite a fragment's first line instead of a model's quote. The live run's reading of notes checks that it still reads true.
- If re-asked parts stop again on the live run, splitting a part is the next option to weigh.
