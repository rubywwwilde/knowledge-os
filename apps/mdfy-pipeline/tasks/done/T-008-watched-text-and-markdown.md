---
id: T-008
title: Deliver watched TXT and Markdown as enriched notes
status: done
roadmap: R-03
spec: SPEC-007
created: 2026-11-20
updated: 2026-11-20
---

## Goal

A user places a TXT or Markdown file in a Knowledge OS folder and reads an enriched Markdown note for that version. The note retains the original passages and exposes navigation, document credits and attributed evidence that consumers can resolve to the normalized text.

## Acceptance criteria

- [x] AC-1 — Follow watched placements, aliases and changed versions to the correct digest and item.
- [x] AC-2 — Validate the authenticated submission, digest hint and historical unknown-receipt transition.
- [x] AC-3 — Verify local conversion, normalization, supported inputs, limits and observable refusals.
- [x] AC-4 — Verify full-source enrichment, links, byte recovery and actual model inputs on fictional TXT and Markdown.
- [x] AC-5 — Exercise failed description, restart, interrupted work and integrity of the retained note.
- [x] AC-6 — Check existing PDF processing, stored results and recovery.
- [x] AC-7 — Resolve document credits and attributed claims to the sections and UTF-8 quotes that support them.
- [x] AC-8 — Process the supplied private examples within the approved scope and independently verify the resulting note.

## Evidence

The [ready specification](../../docs/specs/SPEC-007-watched-text-and-markdown.md) defines the observable results and required trace. The [recorded synthetic scenario](../../scenarios/T-008-watched-text-and-markdown.md) covers AC-1 through AC-7. The real text-model run read two different watched versions, converted and described each in its own durable units, then verified both notes against the host, SQLite, original inputs and the pre-send receipt. The TXT produced 5 sections and 8 attributed statements. The Markdown produced 4 sections and 6 statements. Each contained a supported title, author and date. Both author-visible exports were verified by SHA-256.

The controlled multi-window case carried the late passage across discovery windows. The running HTTP and watched-folder checks covered file aliases and version changes, historical receipt promotion, bounded inputs, refusal, process loss, restart, retained base notes and absence of fabricated page fields. The synthetic privacy rehearsal verified that diagnostic path sentinels stayed in the isolated workspace. Private acceptance ran under Q-003. Both owner-supplied documents (kept outside the repository) yielded sections and attributed claims, and each used one final synthesis.

## Work log

- 2026-11-20 · Orchestrator. The owner chose this slice ahead of MCP. The Architect traced the watched registration, extensionless host blob, versioned HTTP processing, PDF-specific result validation and donor text readers. An independent Verifier read the specification and confirmed corrections to source front-matter handling and private-run diagnostics. The implementation is queued first under R-03. Q-003 in the [owner record](../../docs/archive/OWNER.md) applies only to the private example run.
- 2026-11-20 · Orchestrator. The owner authorized development and full watched-folder acceptance using synthetic TXT and Markdown. The owner will supply private examples later. Python conversion and intake, host integration and external acceptance have separate write scopes.
- 2026-11-20 · Implementers. Added digest-bound watched text routing, strict UTF-8 conversion, separate local front matter, full-text discovery and synthesis, pageless evidence, validation and restart. The live Russian examples exposed a missed opening title and a nonliteral keyword form. Text discovery now asks for exact inflection, and an adjacent explicit byline and date can corroborate an opening TXT title. Deviations: none.
- 2026-11-20 · Verifier. Accepted the synthetic scope after independent checks against the actual host, HTTP, SQLite, event feed and exported files. PDF compatibility, the Python suite and the host tests passed. The authorized deliverables were released in local resources. The task stays active for the deferred owner-supplied examples.
- 2026-11-20 · Orchestrator. The owner supplied and authorized two sources for separate digest-restricted, text-only runs. One original was refused by the UTF-8 reader; its independently reversible UTF-8 representation was staged separately. Original bytes and all source-specific evidence stay in private storage.
- 2026-11-20 · Verifier. Checked the private exports against the normalized bodies, section boundaries, source quotes, host and SQLite. The raw TXT was refused as invalid UTF-8 before any model request. Its one legacy-encoded copyright character was transcoded in a staging file outside the repository. Reverse conversion reproduced the original bytes. The exported TXT note identifies the staged UTF-8 version. Integration remains an owner decision.
