---
id: T-064
title: Preserve decisive rules in note summaries
status: backlog
roadmap: R-04
spec: SPEC-054
created: 2026-11-26
updated: 2026-11-27
---

## Goal

Use the normal source review to recover a decisive rule or setting in the catalog summary when native evidence establishes it. Preserve existing evidence, source fragments and agreement review.

## Acceptance criteria

From [SPEC-054](../../docs/specs/SPEC-054-preserve-decisive-rules-in-note-summaries.md).

- [ ] AC-1
- [ ] AC-2
- [ ] AC-3
- [ ] AC-4
- [ ] On the same fresh drafts, independently score the catalog summary, Brief and
  Contents against questions frozen before generation. Check that restored conditions
  retain their force, actor, scope and timing, and that the revision retains correct
  statements already in the draft. Verify that each tested Contents link reaches the
  passage that supports the claim.

## Evidence

The open baseline notes omit the gateway's certificate rejection and audit requirements and the winch memo's 38 mm threshold from their catalog summaries. Their conversion bodies and linked guide entries retain the details. The normal source review accepts catalog replacements for misstatements. It leaves an accurate summary with a material omission eligible to pass unchanged.

The frozen live comparison met the held-out gates in both repeats. On open sources the
winch threshold returned, the gateway summary still omitted the client qualifier and
audit-log destination, and the long correspondence incurred one provider timeout.
The complete candidate did not meet the frozen acceptance conditions.

A separate Luna replay compared ordinary review prompts on three fixed faulty drafts
and one correct control. The focused reviewer made no provider calls. The added checks
from source to header and from header to source corrected the warehouse's unsupported
season. Both prompts recovered the short correspondence agreement. The new prompt
kept the facts of the correct winch control and repeated a supported condition in
Contents. Its gateway summary still
omitted the audit-log destination. In this one replay per arm, provider calls went from
21 to 4 and rejected responses from 12 to 0, with zero provider timeouts in both arms.

The close-of-week paired experiment ran the built-in Python Enrich and native
publisher on four new fictional Markdown sources using `gpt-6-luna`. Each arm
received the same frozen draft and fragments. The ordinary prompt differed. The
focused agreement prompt and schemas matched. Independent blind grades counted
full answers against 12 predeclared items per section.

| Section | Draft | Published prompt | Working candidate |
|---|---:|---:|---:|
| Catalog summary | 0/12 | 1/12 | 7/12 |
| Brief | 12/12 | 12/12 | 12/12 |
| Contents | 9/12 | 10/12 | 10/12 |

Nine draft summary items were partial and three were absent. Of the 21 full draft
answers, the published prompt retained 19 and the candidate retained 20. The
candidate restored the crate hold and 46 kg shelf limit including the tray and the
meeting's admission condition. Payment triggers stayed outside the correspondence
summary. A Contents entry dropped the explicit proposal status of a comparison.
The candidate also called an earlier permission a requirement. In the receiving
summary it assigned release of a hold to the clerk. The source specifies the
document that releases the hold and leaves the actor unstated. The summary changed
from Russian to English to match the receiving input, while Brief and Contents
remained Russian. All eight notes recovered their normalized source byte for byte.
Review used nine and eight model calls respectively. This was one run per arm on
short files through Python.

External harness runs were exploratory. DSH on three different short inputs gave
8/12 full answers from Brief and Contents and recovered all three originals after
technical repairs. Paperclip with Pi passed its structural check on four inputs
and also recovered their originals. Its semantic acceptance missed a price
qualification and a Contents range that omitted the cited passage. Formats,
inputs and models differ across the relevant runs, so they establish no product
replacement. Keep the built-in route as the comparator.

The experiment archive contains the frozen questions, both prompt versions,
drafts, notes, logs and blind grades. SHA-256:
`2ce79f4eb03d76b2451afd93978cb7efc54d5bfc5a85e1b48e46ab5eff7fda2f`.

## Work log

- 2026-11-26 · Orchestrator. Started in a clean detached worktree at published main `3ae5924177a0bf50af67f4e3bab0f6cff435e164`. The independent reading marked SPEC-054 ready after a template correction. Product edits are scoped to the source review. Reliability owns the frozen live comparison.
- 2026-11-26 · Implementer. The normal source review now restores a decisive rule or setting in the catalog summary when the batch explicitly establishes it. The instructions require exact native evidence, preserve qualifications and material facts from other batches, and keep an accurate catalog topic. The request guard pins the updated normal prompt and confirms the existing four dispatches and their schemas, including the focused agreement review. `pytest -q tests/test_text_source_review.py tests/test_speech_native_unchanged.py` passed all 14 tests with controlled models. `git diff --check` passed. Independent live comparison remains pending. Deviations: none.
- 2026-11-27 · Orchestrator. Recorded the completed independent comparison and the
  subsequent ordinary-review replay. Acceptance stays open. The separate
  [distillation pilot](../done/T-065-compare-distilled-and-direct-note-headers.md) will measure
  meaning before and after header generation.

- 2026-11-27 · Orchestrator. Recorded the paired Luna replay at the week's checkpoint.
  The owner's direction moves further header polish to the backlog. The working prompt
  remains an uncommitted candidate. Resume with tests for preserving correct scope and
  force across fields and verify the candidate through the running host before acceptance.
