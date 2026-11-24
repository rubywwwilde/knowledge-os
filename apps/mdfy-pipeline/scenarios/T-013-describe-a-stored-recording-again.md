# Describe a stored recording again (T-013)

Acceptance record of AC-8 of [SPEC-011](../docs/specs/SPEC-011-readable-timed-speech-guide.md) for [T-013](../tasks/done/T-013-describe-a-stored-recording-again.md). Run 2026-11-23 by an independent Verifier (Sonnet) through the real host (`pnpm start`) and its module service, on the invented 61-minute meeting (`survey.wav`). Real model `gpt-6.1-terra` at `https://api.openai.com/v1` in the one success case; a controlled provider on loopback in the failure cases. Evidence in `$A4`, a folder outside the repository (one folder per run). Verdict: **AC-8 accepted.**

## Tools

`scenarios/check_t013_describe.py ROOT SAVED_HOST_FOLDER SOURCE CASE...` (cases `refusals`, `mismatch`, `failure`, `success`). It copies the saved host folder per case (the one column `items.source` is rewritten in the copy, as in `check_saved_notes.py`), starts a host over it, posts `POST /v1/notes/{sha256}/again` with `step` to the service through the host's own port and token (the host's reprocess request has no `step`), and reads the item, the feed, the service's SQLite and the host's log. The saved folder `$A4/S/host` came from `check_watched_speech.py $A4/S survey.wav voice` (conversion, real description, host and store agree).

## Cases

| Case | Request | Expected | Observed (status, reason, new epoch, host log) | Verdict |
|---|---|---|---|---|
| role off | describe | 409 `model_not_configured` | same; epoch, note, events unchanged; `again REFUSED step=describe reason=...`, no QUEUED | pass |
| digest not listed | describe | 409 `speech_text_not_authorized` | same; no epoch; REFUSED line | pass |
| text item | describe (role off) | 422 `step_not_supported` | same, kind text, epoch 0 | pass |
| conversion failed | describe (role off) | 409 `base_unavailable` | same; item convert `failed unsupported_media`; order: base_unavailable before the role check | pass |
| step other | `{"step":"other"}`, extra key, `{"step":7}` | 400 `usage` | 400 `usage` x3; no epoch, no log line | pass |
| not final | describe while the epoch runs (success run) | 409 `epoch_not_final` | same; REFUSED line; epoch unchanged | pass |
| base digest mismatch (copy, provenance edited) | describe | epoch opens, `media_timeline_invalid`, note kept | epoch 11, stage `speech_description_base`, reason `media_timeline_invalid`, 0 provider calls, note digest unchanged | pass |
| provider failure after epoch opens | describe | note kept, failure reason | `model_refused` at discovery, 1 provider call, note equal byte for byte, stage model = note's `enriched_by` | pass |
| success, real model | describe | new v2 note | `done described`, v2, 14 rows, 13,929 bytes vs 14,433 earlier; transcript and timeline digests equal; provenance moved to epoch 11 with the same `note_sha256` | pass |

Opening events in each of the three epochs, from the feed: `started_again` (`step: describe`), `step_started` (convert), `converted`, `note_written` (digest = kept note), `step_finished` (`outcome: done`, `route: reused`); then the description events. Zero recognition events in the feed and zero recognition rows in the host's log after the request.

While the epoch runs a caller sees: new epoch, `final: false`, convert `done`, describe `waiting`, the earlier note (byte-equal).

After the success and after the failure (and after the mismatch): the same file placed again, host result `ok` with the current note equal; host restarted over the same store, item note equal, the file placed again, `ok`, store note equal. Host log `RESULT_ACCEPTED` correlated by epoch and `markdownSha256` (the failure case names the kept note's digest and reason `model_refused`).

Host log keys (relayed whole): `again step=describe` (QUEUED) or REFUSED with reason; `SPEECH_BASE_REUSED` with `epoch`, `from_epoch`, `note_sha256` (= feed `note_written`), `base_note_sha256`; for the success `SPEECH_REFERENCES_SELECTED` (editorial 0), `SPEECH_GUIDE_VALIDATED guide_version=2`, `RESULT_COMMITTED`; for the failures `MEDIA_BOUNDARY_FAILED` (stage and reason) then `RESULT_COMMITTED`. Egress audit of the success run: refused 0, three requests (discovery, final, review), the final and review state kinds and caps.

## Auxiliary

- Controlled editorial pass: `pytest tests/test_speech_golden_notes.py`: 18 passed (the test goes through `door_steps.describe` with a scripted model role and only `text_synthesis._groups` replaced; read). Host: `PipelineDescribe.test.ts`, test "accepts the note of the controlled editorial pass as it stands": passed; the whole file 16 passed, including the ordinary epoch with an enriched note and a failed description refused `invalid_note_header`. The live editorial request of the speech route stays unverified.

## Findings

- Runs 2 and 3 of the same driver (`$A4/run2`, `$A4/run3`) ended in a driver error, not a product result: after the mismatch case passed, the re-placement check raised `TypeError` (a result field named `ok` collided with the verdict function's own parameter). The fix was one key name; run 4 (mismatch and failure) and run 5 (success) are the records above. Their folders hold partial evidence only.

- The success run printed one `FAIL` line, `success:outcome`: the driver expected reason `None`; the product's success reason is `described`. A driver error (expectation corrected in the file afterwards, not rerun); the observed `done described` is the specified result.
- Note: a failed describe commits with `note_sha256: '-'` in `RESULT_COMMITTED` although the kept note stays current; the feed and the host's acceptance carry the kept digest. Not required by the text.
- Not run: AC-1, `check_host_validator.py`, a describe-only restart dropped at take (log only, by design).
