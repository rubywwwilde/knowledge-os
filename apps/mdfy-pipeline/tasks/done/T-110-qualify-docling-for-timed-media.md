---
id: T-110
title: Qualify Docling for timed audio and video transcripts
status: done
roadmap: R-03
spec: SPEC-088
created: 2026-12-06
updated: 2026-12-06
---

## Goal

Exercise the isolated timed-media trial on synthetic recordings. Preserve the existing canonical
speech base and verify the Docling VTT item map and HybridChunker proposals against playback time.

## Acceptance criteria

- [x] AC-1 · Matched watched media and original bytes
- [x] AC-2 · Exact timed cue provenance
- [x] AC-3 · Local strict assembly and coalescence
- [x] AC-4 · Bounded holds and native recovery controls

## Evidence

- The independent VTT probe accepted a controlled escaped carrier with all seven original
  cue IDs, including repeated text and a 1001 ms endpoint. The unchanged assembler and strict
  inspector accepted the native timed body as an opaque list with its timing appendix.
- The [HTTP scenario](../../scenarios/check_docling_media_comparison.py) ran 68 attempts on
  17 invented originals. Each fixture and reader began with a fresh process and empty store.
  Every warm attempt started a new epoch in its corresponding process. All thirteen watched
  aliases and the dual-audio video published byte-identical native notes on both arms.
  All 28 eligible candidate attempts produced strict local handoffs. Silence, missing audio
  and malformed media kept their native terminal reasons.
- The dual-audio video kept audio stream 2, both scripted probe times and the interior PTS gap.
  Strict assembly and the source map preserved note and logical transcript bytes. Separate
  worker repros checked seven transport edge cases and a 132-cue document whose multiple
  proposals coalesced into the protected Markdown list.
- Focused HTTP controls verified that restricted, wrong-kind and unlisted sources kept their
  native notes without sidecars. A missing worker produced a held sidecar beside the unchanged
  base, missing weights refused native recognition, and a wrong digest was refused.
  Native checkpoint and cancellation regressions and candidate stale-sidecar tests passed.
  There were zero external model requests.

## Work log

- 2026-12-06 · Architect and independent Verifier. The
  [ready specification](../../docs/specs/SPEC-088-qualify-docling-for-timed-media.md)
  keeps experimental artifacts in local rehearsal, preserves the current media path and
  records when a protected transcript list coalesces. Implementation starts using the
  existing synthetic format-qualification authorization.
- 2026-12-06 · Implementers and independent Verifier. Qualified the local timed comparison.
  The candidate keeps transport evidence bound to each conversion unit and preserves the
  original note. The full module regression suite passed 3,179 and skipped two.
  Deviations: the first matrix shared one service per arm. A fresh fixture process matrix
  replaced it for cold and warm measurements. Experimental CHUNKS stay in the local rehearsal.
