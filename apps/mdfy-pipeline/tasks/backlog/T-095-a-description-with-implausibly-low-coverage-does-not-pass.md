---
id: T-095
title: A description with implausibly low coverage does not pass silently
status: backlog
roadmap: R-07
created: 2026-12-03
updated: 2026-12-04
---

## Goal

**Folded into T-099 on 2026-12-04; not to be built as a task of its own (see the Work log). Its criteria are carried by T-099.**

A GLM 5.3 discovery answer for a Russian window of 80 candidates returned 1 fragment, with no claims, concepts or facts, where Terra's recorded answers to the same window gave 18–20 fragments. The module's checks accepted it. A description built from such answers would publish a near-empty guide with no failure and no trace of why.

The defect is the module's, not the model's: nothing checks that an answer covers its window plausibly. After this task, a model-agnostic coverage check catches a discovery answer whose coverage is implausibly low for its window. The check may count fragments or cited spans against the window's candidates or size, by a rule derived from measured answers. Such an answer is then retried or split by SPEC-017's path, and is never published silently. The rule reads only counts and sizes, never a word of the document. That is the owner's standing requirement against content rules (recorded in SPEC-071's Revision 3).

The owner's standing rule applies: a defect is fixed at its root. The product level asked for this task on 2026-12-03. The bench evidence is kept with the T-088 bench evidence, outside this repository.

## Acceptance criteria

These will be cut from the specification. They will include:

- [ ] The recorded near-empty answer (1 fragment for 80 candidates) is rejected by the new check and takes SPEC-017's path.
- [ ] The recorded Terra answers of the bench, all windows of the 47,000-character texts and the PDF book included, pass the check: 0 false rejections on them.
- [ ] The rule's thresholds are derived from those recorded answers, stated in the specification, and read only counts and sizes.
- [ ] Checks are kept modest, with recorded answers replayed where possible.

## Evidence

## Work log

- 2026-12-03, Orchestrator: opened at the product level's request after the GLM 5.3 trial. It is its own task, not part of T-088. A threshold needs a measured basis over the recorded answers, and a wrong threshold would reject legitimate sparse windows. That calls for its own specification and reading. To be designed right after T-088's acceptance, mostly from recorded answers.
- 2026-12-04, Orchestrator: wording made general under the repository's rule on what it holds; no criterion, figure or scope changed.
- 2026-12-04, Orchestrator: folded into T-099, "Enrich works on a Flash-class model", opened at the owner's word after the measurement of Enrich on Flash. Near-empty answers are one of that task's three window defects, so one specification sets the window checks together. Both criteria on the near-empty answer and on Terra's 0 false rejections are carried there. The methodology has no cancelled status, so this file stays in the backlog marked as folded.
- 2026-12-04, Orchestrator: second pass of the repository's rule on what it holds, before the commit: the owner's consent to runs, spend caps, the names of serving providers and "on the machine" are written in general terms. No criterion, figure of a result, design or status changed.
