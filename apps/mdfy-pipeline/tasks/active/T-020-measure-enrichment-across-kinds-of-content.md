---
id: T-020
title: Measure today's enrichment across kinds of content not yet measured
status: active
roadmap: R-04
created: 2026-11-23
updated: 2026-11-23
---

## Goal

The owner sees, per kind of content, what today's enrichment gives and where it fails — measured on invented materials with questions fixed in advance — so that the choice of what to build for enrichment rests on results and not on argument.

## Acceptance criteria

- [ ] A written protocol fixes, before any run: the materials and what each one probes, the form of a gold card (frozen questions, required and forbidden items), the number of descriptions per material, how an answer is scored, the build that is measured, the budget and the stop conditions.
- [ ] Every material and its gold card exist and their digests are recorded before the first description; the author of the cards sees no output of the flow.
- [ ] Each material is described by the unchanged flow through the running service with the real text model; counts of requests and seconds are recorded per description.
- [ ] A report gives, per material: questions answered from the Brief and Contents alone, required items held and forbidden items found over the repeated descriptions, what is missing and whether the cause is a missing statement type, a wrong Brief, navigation, length or something else; and what was not run.
- [ ] Figures in the report are checked against the exported notes by an agent other than the one that scored them.

## Evidence

Kept outside the repository with the materials, gold cards, runs, scorings and checks (the measurement folder of this study); the materials and drivers move into the repository when the measurement is accepted.

- Protocol fixed before any run; the measured build is a fixed copy of the module, its freeze list recorded with its own SHA-256 before the first description.
- 18 new kinds, 3 controls, 3 one-line texts, a 5-second voice message, one book as text and as PDF; 5 descriptions for short and medium materials, 2 for the long control, 1 for the book; real text model, unchanged flow. 538 requests by the per-run observers (545 with the path proofs) against a ceiling of 1,000; largest single description 46.
- Results (final report, every figure re-derived by a separate read-only agent: 111 of 111 per-run rows and every decision-rule result confirmed; scorer and checker agreed on 350 of 363 items in pass 1 — 9 disagreements ruled by an adjudicator, 4 unruled and changing no verdict — and on 296 of 297 in pass 2):
  - Pass as written: 2 of 18 (stand-up, commercial proposal). Alternative reading: 4 of 18 (plus to-do list, email thread — the latter resting on one derived answer). The chat was not described (`section_map_limit`, 0 requests: one 300,103-character paragraph, see [T-023](../done/T-023-describe-long-text-without-blank-lines.md)).
  - Controls C1–C3 pass; one-line texts and the voice message pass the thin-input rule.
  - "The general flow is enough" is refuted in both columns.
  - Fact types (rule with two readings): per kind of content, none qualifies; across kinds, four qualify — event (5 kinds), navigation target (3), quantity (3), requirement (2). Put to the owner as [Q-017](../../docs/archive/OWNER.md).
  - Contents form by code: met or not depending on reading (by the label `navigation`: 0 kinds; by the share of locate questions: textbook and README); its kill condition is not met; the chat's inputs are missing.
  - Routing precondition met (12 of 15 failing kinds need different sets of facts); by the protocol this is no evidence for routing.
  - Length: the book as text stopped on the 1,200 s budget after 46 requests (32 discovery, 14 intermediate) — time, not calls, is the first wall for books; as PDF it failed at window 2 on one rejected model answer ([T-021](../done/T-021-absorb-an-invalid-discovery-answer.md)).

## Work log

- 2026-11-23 · Orchestrator. The owner approved the measurement (owner request Q-015), following the study of [T-016](T-016-decide-how-enrichment-adapts-to-content.md). Scope from the study's evaluator: about eighteen invented materials of unmeasured kinds, three existing ones as controls, a contract and a book also as PDF, one book-length text counted for requests and seconds, three one-line texts; five descriptions for short and medium materials, one or two for long ones; one arm — today's flow, unchanged. The code is not changed by this task. The working tree is held still for a live acceptance, so the measured build is a fixed copy of the module outside the repository and its tooling is prepared there; materials and drivers move into the repository when the measurement is accepted. Order: an agent on Opus writes the protocol; authors on Opus write the materials and their gold cards; a Verifier on Sonnet runs and scores; a separate agent checks the figures.
- 2026-11-23 · Orchestrator. Runs, scoring (five scorers, Sonnet), checks (two checkers, Sonnet), adjudication of pass 1 (Opus), assembly of the report (Sonnet) and its independent fact check (Sonnet) are done; results in Evidence. Six loose wordings of the report (no figure) are being corrected by its assembler. Open: the owner's choice of what to build ([Q-017](../../docs/archive/OWNER.md)); the budget for books and the four principles of [T-016](T-016-decide-how-enrichment-adapts-to-content.md) will follow one at a time. Criteria are left for the owner's acceptance of the measurement.
- 2026-11-23 · Orchestrator. Correction found after the report: the cause label `missing_statement_type:event` is wrong on all 7 items that carry it (34 run-item pairs). Read against the gold cards by a Verifier (Opus) during the reading of SPEC-020, they ask for the document's identity or scope (3), the sides of a thread (1), speaker roles (1), a contract's parties and made-on date (1) and a greeting (1); none is a dated event. The figure checks confirmed label counts, not label correctness. So the Evidence line "event (5 kinds)" counts mislabelled items; the other three types are unaffected. Put to the owner as [Q-018](../../docs/archive/OWNER.md).
