---
id: SPEC-012
title: Bound recognized speech by the audio actually sent, not by the model chunk
roadmap: R-03
status: ready
created: 2026-11-23
updated: 2026-12-09
---

## What we build

Local recognition of a watched recording no longer fails because one returned time lies past the end of the model's 30-second chunk. Every time the recognizer returns is bounded by the audio actually sent in that request, by one general rule. A reply that is malformed is still refused. The task is [T-014](../../tasks/done/T-014-recognize-speech-that-runs-past-a-window.md).

**Why here.** This is a new specification, not an amendment of SPEC-010. SPEC-010 never asks for the chunk bound: it says to clip to actual audio and never to fabricate speech (SPEC-010 line 41). The bound of 3001 centiseconds in `Recognition.recognize` is a departure of the code. Amending SPEC-010 would return it to `draft` while T-011 is still active against it. SPEC-011's "must not change: recognition" binds T-012's build only. T-012's long-reading clause is measured after this fix, and AC-3 below keeps SPEC-011's earlier evidence valid.

### The reply rule

The rule applies to every request to the recognizer, including seam rereads. Times are integer centiseconds from the start of the PCM sent. The audio end is the PCM's sample count ÷ 16,000 s, compared exactly as a fraction and never rounded to centiseconds. Steps run in this order, as the code runs them today:

1. **Reply shape.** A reply that is not a list, or that holds more than 10,000 segments, is refused.
2. **Every segment.** A segment that is not `[int, int, str, list]`, or that fails `0 <= start < end`, is refused. This includes a segment that step 3 would drop, as today. There is no upper bound on the times. *[Changed by SPEC-010 Amendment 3, 2026-12-09: only the shape is refused here; an empty, inverted or negative interval is dropped or clipped and counted, by its steps 2a–2c. Its extension also counts in `alignments_dropped` the segments that lose their word times when a view is put in order.]*
3. **Drop.** A segment whose start is at or after the audio end is dropped without further checks, and counts in `dropped_after_end`.
4. **Clip.** A kept segment whose end lies past the audio end gets the audio end, and counts in `clipped_ends`.
5. **Kept segments only.** Control characters in the text are refused (`native_text`). More than 10,000 word items, a word item that is not `[int, str]`, or a word time below 0 is refused (`native_alignment`). There is no upper bound on word times.
6. **Word anchors.** If a word time lies outside the segment's interval after clipping, or the word times are out of order or do not spell the text, the segment keeps its text and loses its word anchors, as today. `alignments_dropped` counts the segments whose returned word items were discarded this way. A segment returned with no word items has none to discard and is not counted.

All refusals are `media_recognition_failed` at stage `recognizer`, with the error classes above or, for steps 1 and 2, `native_segments` and `native_segment` as today.

For every reply accepted before this change the result is unchanged. The change affects only replies the old bound refused, and those ended the whole conversion.

### Speech in a window's trailing context

A view owns only the segments that start inside its own core (`windows.py`: `reconcile_segments` line 346, `partition_join` line 272). A segment that starts in the trailing context of the left view is never published from that view. The right view, which holds that speech inside its own core with full context, supplies the transcript there.

The fallback joins keep the same rule:

- A phrase join (`join_aligned`, lines 252–263) keeps only the left segments before a corroborated splice word, and a splice needs a following word.
- A quiet join (`quiet_halves`, lines 277–300) keeps only left segments that end before the quiet gap's midpoint.

So a word recognized from the clipped end of a window, such as the diagnosed one-word tail starting 0.04 s before the audio end, cannot enter the transcript unless the other window also supports it. This holds already; the build adds no seam logic. A clipped segment is still published wherever it starts inside a core: at the end of continuous audio, before a decoded gap or at the end of the file; and where the voiced span sent (`active_span`, the last voiced frame + 0.5 s) ends inside a core. This is SPEC-010's clip rule as applied today, not a new case. The claim above covers a view's trailing context only.

### Checkpoints and recovery

The recipe identity stored with committed cores (SPEC-010 line 33) does not change. No core committed under the old rule can differ under the new one, so a validated prefix stays valid. An epoch that failed under the old rule was terminal: its staging was cleared and it holds no prefix. It is converted again by an explicit `again`.

### Logs

`SPEECH_RECOGNITION_COMPLETED` adds the counts `clipped_ends`, `dropped_after_end` and `alignments_dropped`, summed over all requests. Following SPEC-011 "Logs", the host's trace decoder (`PipelineProcess.ts`) lists the three keys, and the shared sample of trace lines (`tests/fixtures/speech_v2/trace_events.txt`) gains this event, so the module's key check covers it like SPEC-011's two events. No text enters a log.

## Acceptance criteria

### AC-1 · The 113-minute invented reading converts

- **Verified by:** under normal host startup, place the invented long reading of T-012 (113 min 25 s) in a registered folder with the text role off, through a fresh host data directory. Then send an explicit `again` to the item that failed before, in the store of the T-012 acceptance run where it failed, through the host or the service.
- **Passes when:** both runs publish a base note with `convert.state=done` and one conversion commit. Host, service store and export agree by digest. `clipped_ends` is at least 1.
- **Trace:** in the host's log: `SPEECH_CORE_READY` for every core through the last, then `SPEECH_RECOGNITION_COMPLETED` with the three counts and `RESULT_COMMITTED step=convert outcome=done`.

### AC-2 · No word from the failing window's trailing context enters the transcript

- **Verified by:**
  - Take core ordinals 117, 118 and 119 from `SPEECH_CORE_READY`, and the seams 117|118 and 118|119 between them.
  - Normalize the published transcript and the reading's known text: case folded, punctuation removed, spoken numbers written as words. Split both into tokens.
  - Align them by unit-cost edit distance. Among alignments of minimal cost, prefer a match or substitution over an insertion, and an insertion over a deletion, tracing back from the end.
- **Passes when:**
  - No transcript word starting within 0.5 s of the diagnosed tail word's time (the window of core 118, 28.96 s after its start) is an insertion.
  - Within 10 s on either side of each of the two seams there are zero insertions.
  - Over the whole recording, insertions, deletions and substitutions are reported as counts.
- **Trace:** `SPEECH_CORE_READY` for cores 117 to 119, with their segment counts.

### AC-3 · Earlier recordings keep their transcripts byte for byte

- **Verified by:** convert again, on the same machine and settings, the 61-minute meeting, the interview and the voice message of T-012, with the text role off. Compare with runs of the code before this change.
- **Passes when:** `transcript_sha256` and `timeline_sha256` are identical. For the meeting, the base note digest equals the one saved in T-012's work log (`38629d1a…720f71`). Any difference is a defect, unless the same difference appears between two runs of the old code.
- **Trace:** `SPEECH_RECOGNITION_COMPLETED` with all three counts at 0 for these recordings, or the nonzero counts reported.

### AC-4 · A malformed reply is still refused, and the rule holds on its edges

- **Verified by:** a test harness that builds the speech controller (`runtime.run`) inside the test process, with the recognizer child replaced there by a stand-in that returns given replies. The service reads no setting, variable or argument for it, and `start_recognition` keeps its fixed command. The change is read to confirm that no such setting exists. The given replies are:
  - each refused form listed under "The reply rule", and a dropped segment carrying a control character or a malformed word item (accepted, as today);
  - a segment starting exactly at the audio end;
  - an end past the 30-second chunk;
  - a word time outside its segment;
  - the captured reply of the diagnosed window replayed on its saved PCM.
- **Passes when:** each refused form ends `media_recognition_failed` with its error class, publishes no note and leaves no staged row. The other cases convert, with the dropped, clipped and alignment counts that each case implies. The replayed window yields the clipped segment in the trailing context, and it is absent from the published transcript.
- **Trace:** `MEDIA_BOUNDARY_FAILED stage=recognizer` with the error class once, or the completion counts.

### AC-5 · A prefix committed before the change resumes

- **Verified by:** interrupt the 61-minute meeting with the code before this change after a committed prefix, as in the T-011 interruption scenario. Restart with the new code on the same store.
- **Passes when:** the fresh unit emits `SPEECH_CHECKPOINT_RESTORED` and no `SPEECH_CHECKPOINT_INVALIDATED`. It publishes once, and the transcript equals AC-3's.
- **Trace:** the restore, the resume context, and one conversion commit.

## Scope of change

**May change:**

- `speech/recognizer.py` (`recognize`, `words`).
- The counts in `speech/runtime.py`.
- The trace allowlist in `PipelineProcess.ts` and the shared trace sample.
- Tests, the AC-4 harness (test code only), and the scenario record.

**Must not change:**

- Windows, VAD, seam reconciliation, checkpoints and the recipe identity.
- Decode, the base note format and the guide.

**Out of scope:**

- Why the binding returns an end past its chunk.
- Channel-aware recognition.

## Open questions

2026-11-23 · Independently read and corrected by 3 findings: the order of the reply rule, a decidable AC-2, and the test-only substitution of the recognizer child. Four notes were also answered: where a clipped segment is published, the store of AC-1's `again`, the shared trace sample, and the exact audio end. Checked in the working-tree code:
- the reply steps against `speech/recognizer.py` lines 97–132; a word time above 3001 was a refusal and now loses only its anchors, which the "unchanged for every reply accepted before" sentence allows;
- seam ownership in `speech/windows.py`; the recipe identity in `speech/runtime.py` lines 339–343;
- the saved base digest against `apps/server/src/fixtures/speech-meeting-base.md`.

2026-11-23 · Read again after the build's reading: step 6 now defines `alignments_dropped` as the build counts it, which is a non-empty returned word list that fails the alignment check. An empty list is not counted. A segment skipped for empty text never reaches step 6. One reading, against `words()` and the build's `if item[3] and not words`. Corrected by 1 more finding.

- [non-blocking] AC-3 assumes local recognition is repeatable on the same machine and settings. SPEC-010's interruption evidence (identical bases across runs) supports this. If AC-3 finds otherwise, the comparison is made against two runs of the old code.
- [non-blocking] **For the Implementer, recorded under `Deviations:`.** Three details the code or the record already settles:
  - A kept segment whose text is empty after folding whitespace is skipped, as today (`recognizer.py`, `if text:`). It is not a refusal and not a published segment.
  - AC-2's "diagnosed tail word's time" on the recording clock is `context_start_ms` of core 118's `SPEECH_CORE_READY` plus 28,960 ms. That field is the start of the PCM sent, and core boundaries do not depend on recognition, so the value is the same in every run.
  - "Spoken numbers written as words" uses one stated conversion for both texts, named in the scenario record.
