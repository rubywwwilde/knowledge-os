---
id: T-010
title: Deliver one compact Markdown with reusable source evidence
status: done
roadmap: R-03
spec: SPEC-009
created: 2026-11-21
updated: 2026-11-21
---

## Goal

A reader opens one native text note at its brief and can follow a theme to the original exchange. A chunker or graph consumer can recover source evidence and field-level qualifications offline from the same file.

## Acceptance criteria

- [x] AC-1 — Read the guide and independently recover source, chunks, typed relationships and shared evidence from a single export.
- [x] AC-2 — Preserve meaning across the fictional conversation matrix, long returns and non-conversational material.
- [x] AC-3 — Pass all six frozen private questions and meet both whole-file size limits on the same exported transcript.
- [x] AC-4 — Verify historical notes, PDF behavior, failure and recovery through Knowledge OS.

## Evidence

[Independent v3 scenarios and results](../../scenarios/T-010-compact-source-linked-markdown.md) · [Specification and acceptance procedure](../../docs/specs/SPEC-009-compact-source-linked-markdown.md) · [Format decision](../../docs/decisions/DEC-007-compact-source-linked-markdown.md) · [Verified v2 baseline](../../scenarios/T-009-fragments-topics-and-synthesis.md)

## Work log

- 2026-11-21 · Orchestrator. The owner commissioned this slice specification and retained the pinned private evaluation. The Architect documented the compact format and the Verifier checked the corrected contract. Queued for implementation. Acceptance runs against the new format are pending.
- 2026-11-21 · Orchestrator. Owner authorized implementation and live end-to-end runs on the fictional conversations and the pinned transcript, followed by a size comparison and the original six-question evaluation. Separate assignments cover publication, semantics and independent verification.
- 2026-11-21 · Implementer and independent Verifier. Published compact native v3 through the watcher. An offline reader independently reconstructed source bytes, physical chunks, shared evidence and field-specific graph edges. Seven fictional fixtures covered conversation types, distant returns and sparse prose. Reopening historical notes preserved their bytes. Explicit reprocessing produced a new epoch. Absent roles, malformed output and oversize indivisible records preserved the base note.
- 2026-11-21 · Implementer. A real run exposed clipped descriptions at the provider field limit and unreliable verbatim copying of noisy speech. Added bounded retries for unfinished prose, field-specific validation feedback and a short-paragraph selector resolved against the normalized source. Exact byte ranges and literal actor and due checks still govern publication.
- 2026-11-21 · Verifier. The first compact candidate passed five frozen probes. The remaining error overstated which means had been agreed. A general agreement check now compares claims of joint selection with the competing native turns, the response and any recorded decision. The release passed all six frozen probes, up from two in v2 and zero in v1. The independent reader recovered every normalized source byte and all 95 guide links. Six brief entries, 15 themes and 12 outcomes refer to 49 physical fragments and 1,646 unique spans. No evidence quote fields or duplicate spans were serialized.
- 2026-11-21 · Orchestrator. On the owner-supplied transcript (kept outside the repository), v3 is about half the bytes of v2 and several times fewer lines, and its brief starts near the top. Host, event feed, stored note and delivered export match. The release verified 11 discovery, eight reduction, one editorial and four full-source review responses by identical complete request hashes from real provider runs. The final agreement check called the authorized provider live. The offline verifier used the frozen card separately. Technical acceptance is complete. Integration remains an owner decision.

Deviations: The verification reused provider replies only on exact whole-request matches. Coverage and provenance were checked again in a fresh host on the final build.

- 2026-11-21 · Follow-up on authored text. Discovery rejected a correctly quoted time expression across a soft line wrap. The cue validator and compact index now preserve the literal source whitespace and its UTF-8 byte range. An independent fictional reproduction also checked a blank paragraph, an ambiguous duplicate, a substring inside a word and an out-of-range offset. The full module suite passed (241 tests).
- 2026-11-21 · Long authored paragraphs revealed a second source-proof boundary: the input supplied rows larger than the whole-row evidence selector accepted. Long prose now splits at sentence or word boundaries within the same 800-character selector limit, with a character-safe split for unbroken tokens. Independent checks recovered the complete eligible UTF-8 text and its original byte offsets. The updated full suite passed (244 tests).
- 2026-11-21 · Authored text follow-up. The two owner-supplied native exports passed the standalone reader and host checks. Sizes fell and the sequential entries collapsed into topics for both (counts kept outside the repository). A separate local PDF reader export grouped 14 original sections into six themes while preserving page-level visual provenance. It is outside the native v3 wire contract.
