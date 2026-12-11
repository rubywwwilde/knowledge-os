---
id: T-011
title: Deliver timed speech notes from watched audio and video
status: active
roadmap: R-03
spec: SPEC-010
created: 2026-11-21
updated: 2026-12-09
---

## Goal

A reader opens the compact note from a watched recording, follows a topic to the supporting speech and finds that moment on the original player's clock. The operator can reconstruct a success, failure or interrupted attempt from correlated logs and verify it against independently read durable state.

## Acceptance criteria

- [ ] AC-1 — Watched WhatsApp audio becomes an audible source-linked note.
- [x] AC-2 — Long recordings preserve seam coverage and recover from interruption.
- [x] AC-3 — Video citations use original playhead time and selected audio only.
- [x] AC-4 — Bad inputs and resource failures are observable and never publish partial output.
- [x] AC-5 — The note is compact, independently readable and compatible.
- [x] AC-6 — Authorized compact description links meaning to original time.
- [x] AC-7 — The operational narrative can be recovered from logs alone.
- [ ] AC-8 — A seam that neither the views nor the re-read reconcile is cut by word times, keeps word-less segments whole, and invents no text or overlap (Amendment 1).
- [ ] AC-9 — What is not a reading disagreement still fails (Amendment 1).
- [ ] AC-10 — A cut seam is durable and resumes to the same note (Amendment 1).
- [ ] AC-11 — The note marks each cut seam, and every reader still reads old and new notes (Amendment 1).
- [ ] AC-12 — The cut is recoverable from logs, through the host (Amendment 1).
- [ ] AC-13 — Recordings without an irreconcilable seam are unchanged (Amendment 1).
- [ ] AC-14 — The owner's failed recording is published with its cut seam marked (Amendment 1).
- [ ] AC-15 — A native segment with an empty, inverted or negative interval is dropped or clipped and counted, and a malformed one still fails with its check (Amendment 3).
- [ ] AC-16 — The host relays the new counts (Amendment 3).
- [ ] AC-17 — A view is put in order before any seam work, and the assembly guard names its check (Amendment 3, extension; accepted 2026-12-09 after the reading's fuzz confirmed B1 on the built code, READING-5-confirm).
- [ ] AC-18 — A core never publishes before the previous core's end (Amendment 4).

## Evidence

See the [watched speech acceptance record](../../scenarios/T-011-watched-speech-to-timed-markdown.md) for current results. During specification preparation, in the pre-change checkout the module suite passed (244 tests). A disposable extensionless three-second MP4 reported a video start of 0 s and an audio stream start of 1.226780 s after muxing AAC with a requested 1.25 s offset. This local probe establishes the need for a playback-clock oracle. The acceptance record above supersedes this initial smoke probe.

## Work log

- 2026-11-21 · Orchestrator. The owner commissioned the slice specification, with a WhatsApp voice note, long meeting and video in acceptance and frames deferred. Recon checked the host queue and observation budgets, extensionless blobs, file and epoch fencing, current compact evidence, donor ASR/window behavior, installed tools and model availability. Implementation awaits owner approval of the specification.
- 2026-11-21 · Orchestrator. Independent specification review closed six findings, including time and wire integrity, admission, checkpoint recovery, resource limits and authorization. The specification is ready for owner review. Runtime acceptance criteria remain open.

- 2026-11-21 · Owner authorized development and watched acceptance. Implementation is split across media runtime, timed Markdown, host admission and durable recovery. The owner's consent for a WhatsApp voice export (local recognition, and its transcript to the named text role) is recorded outside the repository. Live acceptance remains open.
- 2026-11-21 · Code and independent verifier. Added verified media admission, bounded decode and local ASR, staged recovery, timed Markdown and transcript-only description. The first live voice output grouped several utterances under an early link. A general word-alignment pass produced six timed passages, with three independently located starts within one second. Proper-name recognition remains approximate. The original video clock was recovered across the two-second audio offset and interior packet gap. Both base and enriched video notes published through the watcher.
- 2026-11-21 · Independent verifier. The normal folder watcher published notes from all thirteen advertised suffixes with the cloud role disabled. Eight injected bad-input/dependency/source cases produced the expected refusal, no note and no remaining checkpoints. Native and host negative tests separately covered invalid timeline bytes, old units and receipt recovery. Full meeting acceptance requires the same authored fixture to finish and its links to pass the independent playback oracle.
- 2026-11-21 · Independent verifier. Verified all three enriched notes against the normal host, authenticated Door, SQLite and the emitted Markdown. Checked the 16 meeting cues and 3 voice cues, two video tracks, underlying packet offsets, two successive service units and ordinary/corrupt recovery. The meeting guide retains the conditional reservation, separate proposal, promised Tuesday tide table, unresolved radio and final seven-meter reading. The proposal cites more surrounding context than necessary. The ordinary and corrupt-recovery base notes match exactly. The owner has not approved integration.
- 2026-11-21 · Acceptance closeout. A private voice export, fictional hour-long meeting and multi-track video all published enriched notes. The strict AC-1 scripted WhatsApp wording gate remains open: the private recording has no original script, and the recognizer misspelled a proper name. All three independent timing probes passed. AC-6 used this same input. Existing watched PDF and text version scenarios passed on SQLite v4. A controlled real HTTP 503 retained the exact base through restart with one provider request. The host parser accepted a 2,000-segment note. A local FIFO and loopback observer recorded zero secondary opens/connections across two refused playlist fixtures. Final suites: 271 Python tests, 327 repository unit tests, 57 browser tests. Project records passed the methodology checker.
- 2026-11-21 · Private multi-speaker follow-up. Reproduced a voiced ASR seam failure and a host rejection of canonical split evidence records. Added scoped runtime and reader fixes with synthetic regression coverage. A long two-channel private recording produced a timed guide through the normal queue, with final delivery confirmed on host recovery. The private six-question comparison found the guide only partly sufficient. Speaker attribution, placement of salient outcomes in the brief and a dense citation display limit equivalence with a speaker-labelled source. See the acceptance record for the supplementary seam geometry and measured results. Integration awaits the owner.
- 2026-11-22 · Owner asked to record the state after the comparison. The scripted WhatsApp gate remains open. Navigation density, summary coverage and channel provenance are recorded as alternatives for a future slice in the roadmap. The supplemental seam read remains subject to specification review.
- 2026-12-09 · Architect. SPEC-010 Amendment 2 accepted after reading 3, Amendment 3 accepted after reading 4, its segment-order extension awaiting a reading of its delta; AC-15 to AC-17 added above. Erratum (code review R-2): Amendment 1's AC-8 (c2) said the right segment with words is cut at B; the rule drops it, because it ends before B. The case is corrected in place and revised by Amendment 2.
- 2026-12-09 · Architect. After reading 5, SPEC-010 Amendment 3's extension adds a check that every seam resolution publishes ordered, nonempty segments (`seam_conflict` otherwise), pins AC-17 (f), and adds AC-17 (d′), (e′) and (i). It is accepted on condition that reading 5's fuzz confirms the check on the built code. AC-14 now also covers the 47 s recording's `again`.
