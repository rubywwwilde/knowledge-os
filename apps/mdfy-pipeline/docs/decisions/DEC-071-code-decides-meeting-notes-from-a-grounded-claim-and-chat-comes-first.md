---
id: DEC-071
title: Code decides meeting_notes from a grounded claim in the synthesis answer; chat comes first and identity is no condition
status: accepted
date: 2026-12-02
decided_by: architect
amended_by: DEC-072
---

## Context

The header's `doc_type` is a bare enum the model fills with no definition. On invented data the record of a call was typed `note`, and a short meeting note was `meeting_notes` in one enrichment and `note` in the next. The graph module creates a Meeting only from `meeting_notes`. [SPEC-071](../specs/SPEC-071-the-document-type-is-decided-by-a-grounded-meeting-claim.md) fixes this.

The fix must meet five constraints:
- it is general, with no word lists and nothing per language;
- it adds no request;
- across enrichments of the same file, the meeting decision (`meeting_notes` or not) is stable, and so is the exact type of every chat and every meeting record. Code decides only these. The other types stay the model's choice under the definitions; their stability is measured and reported, not promised;
- the header format stays as it is;
- a document with a date and named participants is not a meeting for that reason alone. Memos, retros, plans, journals and chats all have both.

## Options

- **A. Definitions in the prompt only.** This is the cheapest option. But the published value is still the model's unchecked choice, and nothing ties `meeting_notes` to evidence. A flip between enrichments stays possible and cannot be explained from the log. Not taken.
- **B. A grounded claim, plus the identity rows' date and at least one party.** This was the direction first suggested. The identity rows come from discovery facts after caps, conflicts and withholding (`identity_dropped`, withheld roles). A row lost there would flip the type, which is a new source of instability. Speech rarely speaks its date. In the gold set every non-meeting also has a date and parties, so these rows add no discrimination. The graph module applies its own date-and-parties condition when it creates a Meeting anyway. Not taken.
- **C. A grounded claim alone, decided by code, with chat first (taken).**
  - The final and editorial answers carry `meeting_record`, a list of evidence IDs for "this document records one held meeting or call". It is given before `doc_type`.
  - Code publishes `meeting_notes` exactly when at least one ID resolves to verified evidence.
  - A proposed `chat` is kept whatever the claim says.
  - A `meeting_notes` without evidence becomes `note`.
  - This costs no request. The log shows what was proposed, what was decided and why.
- **D. A separate classification request.** This would be the most focused option. But it costs one more call for every note, and its answer would still need grounding. Not taken.

Two variants of C were also weighed:
- **Requiring both the proposal and the claim.** This guards against a claim the model makes beside another proposed type. But it leaves the decision to the unchecked enum, which is the defect. The log's `proposed`/`decided` pair measures that disagreement instead.
- **Letting the claim override `chat`.** This would type a written transcript proposed as `chat` as a meeting. But it risks turning a chat that talks about a call into a meeting. Chat-first follows the decision order the prompt gives.

## Decision

Option C, as SPEC-071 states it. The claim is not published, so readers and note versions do not change. The PDF, direct-summary and legacy routes are left as they are; SPEC-071 gives the reasons.

## Consequences

- The type of a meeting record depends on whether a quote or candidate that shows the meeting reaches the final or editorial request.
  - **Short documents.** The quotes come from discovery. A meeting note whose only sign is an unquoted heading could still be missed. The acceptance measures this.
  - **Long readings.** Intermediate rounds carry no claim.
- A meeting record without a stated date is still `meeting_notes`. The graph module then creates no Meeting for it, by its own rule.
- The final and editorial requests change. Recordings of the old requests no longer replay.
- A later change to the definitions changes the pinned `DOC_TYPE_RULE`, and it needs the gold-set measurement again.
