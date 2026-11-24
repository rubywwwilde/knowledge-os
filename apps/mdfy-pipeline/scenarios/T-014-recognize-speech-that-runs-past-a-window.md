# Recognize speech that runs past a window (T-014)

Acceptance record of [SPEC-012](../docs/specs/SPEC-012-recognizer-reply-bounded-by-the-audio.md) for the task [T-014](../tasks/done/T-014-recognize-speech-that-runs-past-a-window.md). Run 2026-11-23 by an independent Verifier (Sonnet) on the frozen build, through the real host (`pnpm start`, watched folder), invented recordings only. Evidence outside the repository in `$ACC3` (one folder per run). `$ACC1` is the folder of the first pass of T-012, where the 113-minute reading failed. Verdict: **AC-2, AC-3, AC-4, AC-5 accepted; AC-1 not accepted as written** (its second half, `again` on the failed item, did not complete: two attempts ended `media_timeout` under machine load).

## Tools

| File | Use |
|---|---|
| `scenarios/check_watched_speech.py ... video` | the fresh host: base conversion first (the speech allowlist is empty, so no transcript is sent anywhere), then a restart and an explicit `again` |
| `scenarios/check_t014_again.py` | copies the saved host folder of the failed run, starts the host over the copy with the text role off, sends `again`, waits |
| `scenarios/check_t014_alignment.py` | AC-2: the published transcript against the reading's script, unit-cost edit distance with the stated tie rule, banded and checked against a double band |
| `scenarios/check_t014_base.py` | AC-3: one conversion with the text role off, base note and host log kept |
| `scenarios/check_t014_replay.py` | AC-4: the saved failing window replayed through the stand-in and through the real recognizer |
| `scenarios/check_t014_resume.py` | AC-5: pre-change sources on `PYTHONPATH` for the first host, a kill after a committed prefix, the changed sources for the restart |

`MEMORY_OS_WHISPER_GPU=1` was set for the long-reading runs (the setting the private-recording evidence used). A first run without it, on a busy machine, reached core 214 of 277 and ended `media_timeout`: the 20-minute convert budget of SPEC-010 is a limit, and this dense recording needs about 4 s of recognition per core on the processor.

## AC-1 · The 113-minute reading converts: first half passes, second half not obtained

- Fresh host (text role effectively off: the base phase has no authorized description): `convert.state=done`, one conversion commit, 277 cores, 3,212 segments, 166,939 transcript bytes, host, store and export agree by digest (asserted by the driver). Host log, `SPEECH_RECOGNITION_COMPLETED`: `clipped_ends=72`, `dropped_after_end=0`, `alignments_dropped=6`, after `SPEECH_CORE_READY` for every core. The explicit `again` in the same item (the restart phase of that run) converted again: 277 cores, 3,212 segments, `clipped_ends=72`, `alignments_dropped=6`.
- `again` on the item that failed in the store of the first pass (`check_t014_again.py`): started, recognized, and ended `media_timeout` twice (at 241 and 244 of 277 cores, after 20 minutes) while other work kept the machine under load; a third attempt was abandoned at 31 cores after 4 minutes. Not obtained, so AC-1 is not accepted as written. The fresh item's own `again` shows the path works when the budget holds.

## AC-2 · No word from the failing window's trailing context enters the transcript: accepted

Core ordinals 117 to 119 hold 11, 11 and 10 segments. The diagnosed tail word is at `context_start_ms` of core 118 plus 28,960 = 2,898,600 ms; the seams are at 2,871,640 ms (117|118) and 2,896,640 ms (118|119). Normalization: case folded, punctuation removed, numbers as words (`2.17` as `two point seventeen`, both texts through one function). Alignment: 26,901 reference tokens, 26,903 transcript tokens, cost 62 (identical with a doubled band): 26,841 matches, 60 substitutions (55 of them `floor` heard as `flow`), 2 insertions, 0 deletions. The two insertions are at 8.7 s ("wind" for "windscreen") and 5,946 s; none within 0.5 s of the tail word, none within 10 s of either seam. Token times are an estimate (segment start plus the token's share of the segment).

## AC-3 · Earlier recordings keep their transcripts byte for byte: accepted

Converted again with the text role off, the same machine and settings as the earlier runs: transcript and timeline digests identical and the whole base note identical to the earlier base for the meeting (note `38629d1a...720f71`, equal to the saved digest), the interview and the voice message. `SPEECH_RECOGNITION_COMPLETED` counts in the host's log: meeting `clipped_ends=2`, interview `clipped_ends=2`, voice message 0; `dropped_after_end` and `alignments_dropped` 0 in all three. The clips do not change the published text.

## AC-4 · A malformed reply is still refused, and the rule holds on its edges: accepted

- Harness (`tests/test_speech_recognizer_reply.py`, 44 tests, the controller built inside the test process with a stand-in recognizer child): every refused form ends `media_recognition_failed` with its class, publishes no note and leaves no staged row; the dropped, clipped and alignment cases convert with the implied counts; the diagnosed reply is clipped and the window converts with its tail word absent.
- Saved window replay (`diagnosis-d2/fail_call119.pcm`, `offender_call119.json`, not typed values): the captured segment (28.96 s to 30.78 s of a 29.0 s window) through the stand-in becomes one segment ending exactly at the audio end, `clipped_ends=1`, nothing dropped; the real recognizer on the same PCM converts (14 segments), last segment the one-word tail starting at 28.96 s, `clipped_ends=1`.
- Reading the change for a stand-in route: `start_recognition` builds one fixed command (`guard-fd` ... `memory_os.speech.child recognize`) from the interpreter, the inherited model descriptor and a flag; the only settings read are `MEMORY_OS_WHISPER_MODEL`, whose file is accepted only if its size and SHA-256 equal the pinned weights, and `MEMORY_OS_WHISPER_GPU`, a switch for the same child. The door has no reference to the recognizer; the diff of `runtime.py` and `recognizer.py` adds counts and removes two bounds and nothing else.

## AC-5 · A prefix committed before the change resumes: accepted

The first host ran with the pre-change sources (snapshot `build-t014/orig`: no `COUNTS`, bound `<= 3001` present, import path checked) and was killed after core 76 with 81 committed cores and no note; the restart on the same store with the changed sources emitted `SPEECH_CHECKPOINT_RESTORED` (81 cores), no `SPEECH_CHECKPOINT_INVALIDATED`, one conversion commit, and a base note equal to the saved digest `38629d1a...720f71`; counts `clipped_ends=2`, the rest 0.

## Guards

`uv run --locked pytest -q`: 409 passed (log kept). `pnpm check`: passes. `pnpm test`: server 202, packages and web unit pass; one web end-to-end test (`objects.spec.ts:156`) failed once under load and the whole suite passed on the second run (57 of 57).

## Not run

The describe-only reprocess and anything private. A third `again` on the failed store was abandoned (see AC-1).

## AC-1, second half, fourth attempt (Verifier, Sonnet, 2026-11-23; evidence kept outside the repository)

`check_t014_again.py` on a disposable copy of the first pass's failed store (the saved folder untouched), text role off, `MEMORY_OS_WHISPER_GPU=1`. The machine was not otherwise idle (other work was running). Result: `media_timeout` at the 1,200 s conversion budget after 239 of 277 cores (1,189 s from the first to the last core), the same ending as the two earlier attempts (241, 244). The fresh-host conversion of the same recording converted all 277 cores in 410 s (first to last core), so this run recognized about 3.3 times slower per core while other work kept the machine busy; so this is not recorded as a clean product finding and AC-1 is not accepted. Not tried: the same run on a machine with no other load during recognition.

## AC-1, second half, fifth run: converts (Verifier, Sonnet, 2026-11-23; evidence kept outside the repository)

**Correction.** The three earlier `media_timeout` results of this clause (and the abandoned run) were caused by the driver, not by the product and not by machine load: `check_t014_again.py` removed every `MEMORY_OS_*` variable except `MEMORY_OS_WHISPER_MODEL`, so `MEMORY_OS_WHISPER_GPU=1` never reached the host and those runs recognized on the processor (about 5 s per core). The driver now keeps `MEMORY_OS_WHISPER_MODEL` and `MEMORY_OS_WHISPER_GPU` (as `check_t013_describe.py` does) and prints the `MEMORY_OS_*` names the host receives before it starts (this run: `MEMORY_OS_WHISPER_GPU`, `MEMORY_OS_WHISPER_MODEL`).

Run on a disposable copy of the first pass's failed store (original untouched), text role off, the Whisper weights given by `--whisper-model` / `MEMORY_OS_WHISPER_MODEL`. Accelerator check: 115 `SPEECH_CORE_READY` lines in the first about 100 s (about 20 would mean CPU). Result: `convert=done`, 277 cores, 3,212 segments; first to last core 16:44:40 to 16:51:25 UTC (405 s, about 1.5 s per core, far inside the 1,200 s budget). `SPEECH_RECOGNITION_COMPLETED`: `clipped_ends=72`, `dropped_after_end=0`, `alignments_dropped=6`. The machine was not otherwise idle. Published base note sha256 `9fadcb33...` equals the fresh-host base note; transcript digest `e271823b...` and timeline digest `80e00d4c...` equal the fresh host's. AC-1 holds as written.

**Note for the author of the specification (not fixed).** The trace carries no field saying whether the accelerator is in use, which is why four CPU runs went unnoticed. The natural carrier is the `SPEECH_RECOGNITION_COMPLETED` event (or the start of recognition in the child), with a field such as `accelerator: gpu|cpu` taken from the same flag the child read.
