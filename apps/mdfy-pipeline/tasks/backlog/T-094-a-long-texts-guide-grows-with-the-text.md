---
id: T-094
title: A long text's guide grows with the text
status: backlog
roadmap: R-07
created: 2026-12-03
updated: 2026-12-04
---

## Goal

**Merged into SPEC-075 on 2026-12-03; not to be built as a task of its own (see the Work log). It stays here only as the record of the owner's first answer.**

Under [SPEC-075](../../docs/specs/SPEC-075-the-synthesis-of-a-long-text-converges.md), the guide (chapters, overview and outcomes) of a long native text has a fixed size. Each level chooses from bounded selections. At 600,000 characters that gives about one chapter per 20,000 characters, against about one per 2,000 in a 47,000-character text. Every fragment still keeps its own heading, claims and concepts in the note.

After this task, a long text's guide grows with the text, for example through chapters per part of the text merged by code. It must still converge at any length.

The owner decided on 2026-12-03, in the product session, answering a structured question (translation): "Fixed now, a growing one as a task". It is recorded at the product level in its decision of 2026-12-03, "Enrich watches a model answer as it streams instead of capping the call, reads six windows at once, and its budget grows with the document instead of refusing long ones", section "The guide of a long text". The design is not done and not measured. The T-088 Architect estimated its measurement at about $1–2 on Terra through OpenRouter.

## Acceptance criteria

These will be cut from the specification. They will include:

- [ ] The invented 300,000- and 600,000-character texts get a guide whose number of chapters grows with the text, by the rule the specification sets. Each description converges within its grown budget.
- [ ] The 47,000-character texts and the gold set of SPEC-071 keep guides of today's size and kind.
- [ ] The checks are kept modest: estimated before each run, with every probe capped at the module's answer limit.

## Evidence

## Work log

- 2026-12-03, Orchestrator: opened at the owner's word, passed on by the product level. To be built after T-088 and SPEC-075's fixed-size guide.
- 2026-12-03, Orchestrator: merged into SPEC-075 the same day. The owner changed his answer, translated: "Yes, by my scheme". The product level recorded it in its decision of 2026-12-03, section "Revised: the long text follows the owner's scheme". Contents of a long text is assembled by code from the sections and grows with the text; the model writes only what spans sections. There is no separate task: the methodology has no cancelled status, so this file stays in the backlog marked as merged, and SPEC-075's criteria carry the work.
- 2026-12-04, Orchestrator: wording made general under the repository's rule on what it holds; no criterion, figure or scope changed.
