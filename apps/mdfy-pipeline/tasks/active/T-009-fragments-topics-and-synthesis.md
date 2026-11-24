---
id: T-009
title: Deliver chunkable fragments, thematic Contents and a grounded synthesis for text
status: active
roadmap: R-03
spec: SPEC-008
created: 2026-11-20
updated: 2026-11-21
---

## Goal

A Knowledge OS reader can find a topic and understand its important conclusions or unresolved questions from the enriched Markdown. A downstream consumer can independently recover source fragments, concepts and evidence for that version.

## Acceptance criteria

- [x] AC-1 — Recover ordered fragments, local concepts, timestamps and evidence from the versioned note, and follow the reader's links.
- [x] AC-2 — Verify thematic navigation and whole-source synthesis on different conversations, including topics that return after another subject.
- [x] AC-3 — Verify the meaning, attribution and qualification of important statements and supported outcomes against prewritten source probes.
- [x] AC-4 — Check compatibility, skip and failure outcomes, recovery and PDF regression through the existing interfaces.
- [ ] AC-5 — Evaluate the authorized private transcript against its pinned baseline and private probes and publish only aggregate evidence.

## Evidence

The [specification](../../docs/specs/SPEC-008-fragments-topics-and-synthesis.md) defines the running interface, expected trace and semantic acceptance for each criterion. The [design decision](../../docs/decisions/DEC-006-fragments-topics-and-synthesis.md) records the alternatives. The private baseline and six source-linked probes are held alongside the private export. The [verified scenario](../../scenarios/T-009-fragments-topics-and-synthesis.md) records the six fictional live results, controlled failures, privacy rehearsal and public-interface history checks. The private run and comparison are complete. AC-5 remains open against the predeclared standard for semantic fidelity. The scenario records aggregate evidence.

## Work log

- 2026-11-20 · Orchestrator. The owner selected this outcome for specification. The Architect inspected the current contract and wrote the specification and decision. An independent Verifier checked the specification and confirmed the corrections. Queued for development.
- 2026-11-20 · Orchestrator. Owner authorized development, real synthetic conversation runs and repeat enrichment of the pinned transcript. Separate implementation and acceptance assignments started.
- 2026-11-20 · Implementers. Added grounded discovery, source-linked grouping and synthesis, version-aware rendering, bounded reduction and host-visible counts. End-to-end tests exposed YAML aliases, ambiguous dates printed on fragment links, repeated-passage ambiguity and an intermediate reduction limit. The verifier is exercising the corrected route. Deviations: one native transport failure can be retried within the existing model budget, after source and authorization are rechecked.
- 2026-11-20 · Verifier. Accepted AC-1 through AC-4 after the six fictional watched cases, including a 19-fragment source whose seven topics survived multi-level synthesis. Checked source bytes, evidence, API, event feed, SQLite, rendering and fallback. The synthetic privacy rehearsal for AC-5 passed.
- 2026-11-20 · Verifier. The final grouped fictional replay retained all seven expected topics, the returning passage and the final finding, with zero invented actions. Confirmed both audit-verified reuse and a fresh editorial call.
- 2026-11-20 · Orchestrator. The final private note was published and compared with the pinned baseline. The host and SQLite agreed with the export and every source byte was recoverable. Some probes now pass fully, up from none. The rest remain partial across timing, responsibility, agreement scope and local concept coverage. Keep AC-5 open. Use independent fictional regressions for the missed distinctions before repeating the frozen comparison. Do not integrate on this evidence.
- 2026-11-21 · Orchestrator. AC-5 remains open on v2. The owner selected a compact single-file successor with the same six private probes. [SPEC-009](../../docs/specs/SPEC-009-compact-source-linked-markdown.md) carries the outstanding semantics into the next delivery. Preserve the v2 comparison as the baseline.
