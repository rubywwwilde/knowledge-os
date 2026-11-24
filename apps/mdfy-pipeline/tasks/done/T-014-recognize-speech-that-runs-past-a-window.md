---
id: T-014
title: Recognize long unbroken speech whose last segment runs past its window
status: done
roadmap: R-03
spec: SPEC-012
created: 2026-11-23
updated: 2026-11-23
---

## Goal

A long recording of continuous speech converts to its timed transcript. Today one recognized segment whose end time lies past the end of its audio window ends the whole item with `media_recognition_failed`, so a recording can be lost at any full-length window that ends inside a word.

## Acceptance criteria

- [x] AC-1
- [x] AC-2
- [x] AC-3
- [x] AC-4
- [x] AC-5

## Evidence

### Diagnosis (debugger, Sonnet, 2026-11-23, reproduced outside the host, repository read-only)

`Recognition.recognize` in `src/memory_os/speech/recognizer.py` refuses any returned segment unless `0 <= start < end <= 3001` in centiseconds of the 30-second model chunk (`native_segment`). On the invented long reading the window of core 118 holds 29.0 s of audio that ends inside a word; the recognizer returns a last segment of one short word starting 0.04 s before the end of the audio with an end time of 30.78 s, past the bound. The same window fails every time; cut to 28.5 s or shorter it passes and the segment does not appear. A few lines below the check the code already clips a segment's end to the audio and drops a segment that starts after it. Core 116 was the last one committed in both host runs; the failing window is two cores later because a core is committed only after both of its seams are reconciled. The Orchestrator read the check and the captured value and they match. Not proven: why this tail word gets an end past the chunk (a property of the binding or of its token alignment).

Who is exposed: any recording with a full-length window (25 s core and 2 s of context on each side, no pause to cut at) that ends inside speech; the failure is per window and fatal for the item, so the odds grow with the length of unbroken speech. The 61-minute invented meeting, a long private multi-speaker recording and the short recordings passed.

### Live acceptance (Verifier, Sonnet, 2026-11-23)

Run on the frozen build on invented recordings; details and numbers in [the scenario record](../../scenarios/T-014-recognize-speech-that-runs-past-a-window.md). Accepted: AC-2, AC-3, AC-4, AC-5. Not accepted: AC-1 as written.

**AC-1, not accepted.** The 113-minute reading converts through a fresh host (277 cores, 3,212 segments, `clipped_ends=72`, `dropped_after_end=0`, `alignments_dropped=6`, one conversion commit, digests agree) and again by an explicit `again` in that item. The second run the criterion names, `again` on the item that failed in the first pass's store, started and recognized but ended `media_timeout` twice (core 241 and 244 of 277) on a busy machine; a third attempt was abandoned. The long-reading runs used `MEMORY_OS_WHISPER_GPU=1`; without it a fresh run also hit the 20-minute budget at core 214.

2026-11-23 update: **AC-1 accepted.** `again` on a copy of the first pass's failed store converted (277 cores, 3,212 segments, `clipped_ends=72`, `dropped_after_end=0`, `alignments_dropped=6`, note digest equal to the fresh host's). The earlier timeouts came from the driver dropping the GPU setting, not from the product; evidence kept outside the repository (a run folder).

**AC-2.** Against the reading's script (26,901 tokens), 60 substitutions, 2 insertions, 0 deletions; no insertion within 0.5 s of the tail word or within 10 s of either seam.

**AC-3.** Meeting, interview and voice message: transcript and timeline digests and the whole base note identical to the earlier runs; the meeting's base digest equals the saved `38629d1a...`; clip counts 2, 2 and 0.

**AC-4.** 44 harness tests; the saved failing window replayed (stand-in and real recognizer): clipped to the audio end, `clipped_ends=1`; reading of the change confirms the service has no way to reach a stand-in child (fixed command, weights identity-checked, no door reference).

**AC-5.** Prefix of 81 cores committed by the pre-change sources restored by the new code, no invalidation, one conversion commit, saved note digest.

## Work log

- 2026-11-23 · Orchestrator. Found by the live acceptance of [T-012](../active/T-012-improve-timed-note-reading.md): the long reading of its second criterion never reached description. Recognition is outside that task's specification ("must not change"), so the defect has this task of its own. The Architect (Opus) writes the short specification before any code; the build is then accepted on the long reading through the watched folder, and T-012's long-reading clause is measured after it.
- 2026-11-23 · Implementer (Python module). Built SPEC-012 in a copy. `speech/recognizer.py`: `recognize` and `words` drop the bounds tied to the 30-second chunk (`item[1] <= 3001`, word time `<= 3001`), keep every refusal, error class and the order of checks, drop a segment starting at or after the exact audio end (`dropped_after_end`), clip a later end (`clipped_ends`) and count a segment that loses its word anchors (`alignments_dropped`); the reply is a `Replies` list that carries the three counts, and `speech/runtime.py` sums them over every request (also seam rereads) into `SPEECH_RECOGNITION_COMPLETED`. Recipe identity, windows, seams, checkpoints and decode are untouched. Tests: `tests/test_speech_recognizer_reply.py` (the AC-4 harness is test code only: it replaces `runtime.start_recognition` inside the test process; the service reads nothing for it); the shared trace sample gained the event's line and the module's key check covers it. Not run: any real recognition or live acceptance.
  After the Verifier's reading: `runtime.tally` now requires the counts on the reply (`result.counts[key]`), so a reply that lost them (a copy, a slice, a plain list) fails with an `AttributeError` instead of counting zeros; the counts stay on the `Replies` list rather than changing `recognize`'s return type, which fewer callers and tests depend on.
  Deviations: none. One choice of mine, confirmed by SPEC-012's step 6 wording: an empty alignment list (no word items) is not counted in `alignments_dropped`, because no anchors were lost; only a segment that had word items and lost them is counted. A kept segment whose text is empty after folding is skipped as before.
- 2026-11-23 · Implementer (host), trace decoder. `SPEECH_RECOGNITION_COMPLETED` now carries `clipped_ends`, `dropped_after_end` and `alignments_dropped` (checked against `COUNTS` in `speech/recognizer.py`). They are added to the counters allowlist of `decodePipelineTrace` in `apps/server/src/PipelineProcess.ts`; every other key is still refused. The existing sample test (`Pipeline.test.ts`) passes for all three lines of `trace_events.txt`, which was not edited.
  Deviations: none.
- 2026-11-23 · Verifier (Sonnet). Live acceptance of SPEC-012: AC-2 to AC-5 ticked; AC-1 not ticked (the `again` on the previously failed store ended media_timeout twice under machine load); record scenarios/T-014-recognize-speech-that-runs-past-a-window.md.
- 2026-11-23 · Verifier (Sonnet). Fourth attempt at AC-1's second half (`again` on the failed item, GPU recognition, other work kept the machine busy): `media_timeout` at core 239 of 277 after 1,200 s, 3.3 times slower per core than the 410 s fresh-host conversion; not ticked. See the scenario record.
- 2026-11-23 · Verifier (Sonnet). AC-1 second half obtained and ticked: `again` on the failed item with the GPU switch actually reaching the host (driver corrected) converted 277 cores in about 405 s, counts 72/0/6, base note equal to the fresh-host base note. The four earlier `media_timeout` results were CPU runs caused by the driver removing `MEMORY_OS_WHISPER_GPU`. Record: scenarios/T-014-recognize-speech-that-runs-past-a-window.md.
- 2026-11-23 · Orchestrator. Closed: all five criteria are accepted by Verifiers other than the Implementers, on the running host. The last clause of AC-1 — `again` on the store where the recording first failed — converted in 405 s (277 cores, 3,212 segments, `clipped_ends=72`, `dropped_after_end=0`, `alignments_dropped=6`), with the same base note, transcript and timeline digests as the fresh-host conversion. Its three earlier `media_timeout` results were not a product result and not machine load: a debugger (Sonnet) showed by reading the driver that the acceptance driver removed the accelerator setting before starting the host, so those runs used the processor alone (about 5 s per core against about 1.5 s); the driver is corrected and now prints the settings the host receives. The Orchestrator had reported those stops to the owner as an effect of load; that reading was wrong and is corrected in the owner request Q-016. What stands as measured: without the accelerator a recording of 113 minutes does not convert inside the 1,200 s budget (214 to 244 of 277 cores). Left for the author of the speech specification: the trace has no field saying whether the accelerator is in use, which is how three processor-only runs went unnoticed; `SPEECH_RECOGNITION_COMPLETED` is the natural carrier. Figures of the third pass were checked against the logs by a separate read-only agent; the figures of this last run are the Verifier's and were not re-checked. Not committed: the commit is the owner's word.
