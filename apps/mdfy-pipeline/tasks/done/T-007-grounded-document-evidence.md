---
id: T-007
title: Publish document credits and attributed section evidence
status: done
roadmap: R-03
spec: SPEC-006
created: 2026-11-20
updated: 2026-11-20
---

## Goal

Give downstream consumers document credits and attributed statements they can trace to exact passages or local visual observations across genres.

## Acceptance criteria

- [x] AC-1 — Verify explicit and unknown credits in unrelated genres.
- [x] AC-2 — Resolve attributed claims to their source spans.
- [x] AC-3 — Verify separate visual evidence and unchanged model access.
- [x] AC-4 — Verify and deliver a new Markdown export through the normal host.

## Evidence

The [specification](../../docs/specs/SPEC-006-grounded-document-evidence.md) defines the contract. The [acceptance scenario](../../scenarios/T-007-grounded-document-evidence.md) covers the running service, watched-folder host, negative cases and source checks. Private input and Markdown exports stay outside version control.

Technical, literary, anonymous, mixed-page and page-number-only fixtures were exercised with the real provider. The technical claim retained its measurement conditions and duration, and the fictional claim identified the character whose words it reported. The anonymous and page-number-only fixtures had no bibliographic credits. The page-number-only fixture yielded no claims. A controlled scan yielded a byline and visual statements. Ambiguous or unsupported quotes were omitted and failed descriptions kept the base note.

The final watched-folder export matched the host and SQLite by hash. Its 14 sections covered all 15 pages. All three printed credits and 75 statements resolved to exact supporting spans (28 native and 47 from page-model readings across six pages). Four navigation probes still reached the relevant passages, and the later causal conclusion appeared in the section summary, a native claim and the document summary. An independent replay of the final validators reproduced the section catalog, rendered body and credits. The prior export and the original PDF retained their hashes. The host's audited requests comprised six image reads, one discovery and one synthesis, with zero unauthorized dispatches.

## Work log

- 2026-11-20 · Orchestrator. The owner selected document credits and supported claims for the next increment and required domain-neutral extraction. The existing MCP planning task stays in the backlog.
- 2026-11-20 · Implementers. Extended the existing discovery and page calls, verified literal quotes against UTF-8 body offsets, and published attributed claims and document credits with the note. A pending pre-evidence conversion can still complete from its original provenance. The host relays validation counts without logging document content.
- 2026-11-20 · Independent verification. An early book run passed source, credit, link and transport checks while losing the reason for a later argument in synthesis. The discovery and synthesis prompts were tightened to preserve an explicit mechanism or consequence when supported by the source. The independent multi-genre checks passed with the revised prompts.
- 2026-11-20 · Verifier. Verified all four criteria. A second candidate exposed section summaries cut off at the provider's field limit. The final prompts target shorter, complete sentences. The five synthetic fixtures passed again, and every section summary in the final private export was complete. The local module test suite, host checks and workspace tests passed.
- 2026-11-20 · Orchestrator. Delivered the verified export in private resources. Integration remains an owner decision. Deviations: none.
