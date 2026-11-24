---
id: T-016
title: Decide how enrichment adapts to the kind and length of content
status: active
roadmap: R-04
created: 2026-11-23
updated: 2026-11-23
---

## Goal

The owner chooses, from measured facts and scored alternatives, how the enrichment of a note adapts to what the content is — a meeting, an interview, technical documentation, a book, a chat, notes — and to how long it is, so that quality holds across kinds while the pipeline stays one maintainable mechanism as kinds multiply.

## Acceptance criteria

- [ ] A map of how enrichment is organised today, measured in the code and the records: paths by size, differences by source kind, what the header holds per kind, what is known about quality per kind.
- [ ] A map of the kinds of content the pipeline can meet, stated as axes rather than one flat list, with what a reader and a downstream consumer need from the header for each.
- [ ] At least three structurally different ways to build it, produced independently of one another, each scored by a separate evaluator against stated criteria, with the cases where each fails.
- [ ] The owner's choice recorded as a decision, with what is measured first and what is built first.

## Evidence

### Study (2026-11-23; nothing built, nothing run against a model)

Facts. A read-only reconnaissance (Sonnet) mapped enrichment as built; a second read-only agent (Sonnet) checked the pivotal claims against the code and records. Confirmed: the description branches by size in code and by source kind through adapters, never by genre; the PDF path publishes no Brief and no Outcomes, while text and speech publish Brief, Contents and Outcomes with different evidence models; the shared instruction sends standing rules, procedures and manual, recipe or score instructions to the overview, so obligations, requirements, quantities and definitions have no typed home; the final wording leans towards meetings; a document type of eleven values is produced by the model on every path, defined by no instruction and read by nothing; a new statement kind touches schema lists in five places, the editorial and review logic, the instructions of four files, the host's kind list and tests. The earlier rejections on record are narrower than they were taken to be: one decision rejected a subject vocabulary, one rejected fixed Brief sections, both on argument; a genre classifier is excluded by one sentence of a specification with no ground and no measurement.

Alternatives. Three generators (Opus) worked independently from three starting points — the reader and the downstream consumer, the engineering system, the sceptic — and a separate evaluator (Opus) merged their proposals into ten options and scored them against eight weighted criteria (quality across kinds 30 of 100). Weighted totals: traits observed per fragment steering later steps 3.70; the form of the Contents chosen by code from the file's own structure 3.70; one general flow improved in place 3.60; additional specialist passes 3.45; self-report for display only 3.30; a pre-pass of traits 3.20; measure only 3.10; universal typed statements 2.95; classify then route to prepared flows 2.40; a model-written reading plan 2.20. The Orchestrator recomputed the totals. The scores separate the first four from the last three under every variant of the weights tried; they do not order the first four (a spread of 0.25, most cells reasoned rather than measured, the leader resting on one guessed cell). Classify-then-route is last or next to last under every variant; the evaluator proposes faithfulness as a gate rather than a weight, which removes it and the reading plan. Its strongest recorded counter-evidence is this project's own: a rule applied outside its scope published four spoken directives as tasks in every description of the invented meeting until the instruction was corrected.

What the study does not show. No comparison of one general instruction against per-genre instructions exists, here or in the published work found; nothing is known about any option on a locally hosted model; a book of 600 pages is estimated, not measured, to exceed the call budget; a one-line text was not run; the agreement of the three generators is not independent evidence, since all read the same two fact files. The desk study of published practice was made from search summaries and is used as leads only.

The evaluator's recommended path: decide now that faithfulness is a gate, that PDF, text and speech share one header skeleton, that adaptation to content stays outside a format's registration, and that no router or pre-pass is built yet; measure today's flow unchanged on about eighteen invented materials of the unmeasured kinds with frozen questions (about 450 to 550 requests, an estimate) plus one book-length run; then improve the general flow and add only the statement kinds the measurement shows missing; choose the form of the Contents by code if navigation fails on reference, chat, table or code content; return to classify-then-route when at least three kinds still fail and need different sections, an instruction conflict between kinds is measured, and a smaller model of the class chosen for deployment either loses with the long general instruction or classifies at 95 percent or better.

The working files of the study and the document for the owner, in Russian, are kept outside the repository.

## Work log

- 2026-11-23 · Orchestrator. The owner asked (translated): "I need from you a study, a brainstorm with forks, with the widest coverage of which genres and which kinds of context the raw Markdown will hold, so that we choose the structure and the pipelines or prompts needed; lay out the positions with scoring — how to build it from the engineering side so that it is scalable, elegant and, above all, of high quality." Today enrichment branches by size (in code) and by source kind (adapters) and not by genre; no model chooses a flow; the PDF header differs from the header of text and speech. Order of work: facts first — a read-only reconnaissance of the enrichment code and records and a desk study of published practice, both on Sonnet; then independent generators of alternatives and a separate evaluator, on Opus; figures and sources checked before they are shown as facts. The result for the owner is a document in Russian outside the repository; the decision record follows his choice.
- 2026-11-23 · Orchestrator. The study is done as above and the document was given to the owner. The first three criteria are met by reading; the content map has 26 rows on axes of function, voices and density. Open: the owner's choice. Nothing in the code changed.
