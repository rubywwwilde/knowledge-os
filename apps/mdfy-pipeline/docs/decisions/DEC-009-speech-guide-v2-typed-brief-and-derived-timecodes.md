---
id: DEC-009
title: Speech guide version 2 types consequential Brief statements and derives a few timecodes from the evidence
status: accepted
date: 2026-11-23
decided_by: architect
amended_by: DEC-010
---

## Context

T-012 asks for two things for an enriched speech note:

- The Brief must carry the important agreements of a recording, and commitments, proposals and open questions must stay distinguishable there.
- Dozens of visible links must give way to a few labelled timecodes, while the exact bindings stay available to code.

In a private check outside the repository, version 1 showed very many links per row and answered the questions only from Outcomes. In version 1 the visible links of a row are the sorted union of every segment its spans reach (`speech/guide.py` line 144). The host requires exactly that set (`PipelineSpeech.ts` line 207). Only the editorial synthesis path, from level 2, lets the overview cite outcome candidates (`text_editorial.restore_choices`). The single final request has no such link, and neither path carries a status inside a Brief statement. The solution must be one mechanism for every kind of conversation, hold on both synthesis paths, keep earlier notes readable, and send nothing new off the machine. [SPEC-011](../specs/SPEC-011-readable-timed-speech-guide.md) holds the exact rules.

## Options

**How the few timecodes are chosen**

- **The model names one or two key passages per row, with a short label.** It reads naturally, but it changes the shared prompts and schemas. Both paths would need new validation. The model's choices and labels would need their own evidence. A reader could not check that the choice is faithful.
- **Code shows the first segment of each evidence span.** It is simple, but a row with many quotes still shows many links, and nothing bounds the count.
- **Code merges the reached segments into passages and shows a ranked selection.** Passages are runs with gaps of at most 20 seconds and a length of at most two minutes. The selection takes the heaviest passage of the primary field, then the latest one, then for an outcome the actor, due, condition, scope and attribution passages, then the earliest one, at most three in all. The label is the playback range only, as the owner decided (OWNER.md Q-009). This needs no model change and gives the same result on both paths. It is exact and can be recomputed by any reader from the index and timeline. The cost is that the same small rule exists in Python and TypeScript, and the label says when, not what. **Chosen.**

**How the Brief gets the agreements and keeps their status**

- **Prompt wording only.** It is cheap, but the status lives in free text that nobody can check. The single final path still cannot tie a Brief statement to an outcome.
- **A fixed Brief order with sections** such as goal, agreed, proposed and open. It is predictable, but it imposes the shape of a working meeting on an interview or a voice message and invites invented items to fill the sections.
- **An optional outcome kind on overview items, in the schemas of both synthesis paths and of source review.** After source review, code keeps a kind only where a published outcome of the same kind has a statement span overlapping the Brief row's statement span, and the published Brief and Contents counts are capped by transcript size. The status is visible and checkable, and the shape follows the material: with no outcomes there are no typed statements. **Chosen.**

**The wire**

- **Keep version 1 and tell the forms apart by link syntax.** The version field would no longer say which rule a note follows.
- **A new appendix marker.** The timeline did not change, so the base and enriched notes would stop sharing their appendix framing.
- **`speech_guide_version: 2`.** The timeline version, the appendix and the record grammar stay. The host dispatches on the version and keeps the version-1 rules for earlier notes. **Chosen.**

**Re-describing a stored transcript**

The comparison must not rerun recognition. Today the only reprocess, `again`, starts a full new epoch.

- **An offline harness that calls the description on a copy of the store.** It does not use the real entry point.
- **Rerun recognition and hope the base comes out byte-identical.** This goes against the owner's instruction, takes minutes, and gives no guarantee.
- **An optional `"step": "describe"` on `again`.** The new epoch keeps the current note and carries the conversion over; the description rebuilds the base from that note, checks it against `provenance.note_sha256` and runs alone. The request is refused up front when description would not run, and a later skip or failure leaves the kept note current, so a published guide is never lost. The epoch opens with `started_again` carrying `step: "describe"` and a convert unit of its own ending `done` with route `reused`, so the host's feed replay stays valid; the host reads the flag to accept the kept note after a failed description. The host's own reprocess stays as it is. This is a separate slice that can be built after the guide itself. **Chosen.**

## Decision

New enriched speech notes are written as guide version 2:

- Consequential Brief statements carry an outcome kind, checked against Outcomes on the published rows after source review. The published Brief and Contents counts are capped by transcript size.
- Each row shows the canonical selection of at most three playback ranges, derived from its indexed spans.
- The index keeps every span.
- The host validates by recomputation and accepts version 1 unchanged.

The behaviour is switched on by the speech adapter only. Native text v3 requests and notes stay as they are. The module API gains a describe-only reprocess for media that never replaces a published note with less.

## Consequences

- Readers of speech notes dispatch on `speech_guide_version`. Python and TypeScript share one documented selection rule, and a change to it needs a new guide version.
- The visible link set no longer equals the reached segments. A consumer that needs every segment reads the index.
- A stored recording can be described again after a change of guide rules without recognition.
- Native text could adopt the typed Brief later through its own specification.
- The owner chose the time-only label (Q-009); a label saying what is heard would need a new owner decision.
