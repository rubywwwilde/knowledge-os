---
id: SPEC-010
title: Publish watched speech as compact Markdown linked to the original timeline
roadmap: R-03
status: ready
created: 2026-11-21
updated: 2026-11-25
---

## What we build

A watched WhatsApp Ogg/Opus voice note, meeting recording or video with speech yields a local Markdown note. The note identifies the exact host source version and selected audio stream. Its linked Contents leads to timed passages, and its embedded evidence resolves a transcript quotation to UTF-8 bytes and playback time using the export alone. Times refer to the original playable recording, including initial silence, late audio onset and gaps on its timeline. The source remains host-owned and read in place. Video processing uses audible content only. Frames, OCR, embedded captions, translation, speaker identification and diarization are deferred.

Recognition always runs locally. The base note has deterministic time navigation. An authorized transcript transfer lets the text role add the compact Brief, thematic Contents and supported Outcomes from SPEC-009, with each link grounded in the transcript and resolvable to original playback time. The complete base note remains readable if description is skipped or fails. A private recording requires separate authorization for local processing and for any transfer of transcript text. Transfer authorization names either the recording and recipient or the service instance and recipient under the automatic policy below. Synthetic inputs cover acceptance.

### Current route and reusable parts

The watcher currently supplies a text-candidate boolean, and [PipelineQueue](../../../server/src/PipelineQueue.ts) admits that hint or a PDF prefix. [PipelineClient](../../../server/src/PipelineClient.ts) submits the blob and polls the door with a 10-second per-request ceiling. The host allows 120 seconds for local observation and 35 minutes when document roles are configured. [PipelineResult](../../../server/src/PipelineResult.ts) currently admits PDF, text and unknown kinds, checks the epoch event history and validates the Markdown hash and source header. The door already verifies the host source, runs one worker and commits the result with an epoch guard and records the unit in the event history through [door_store.py](../../src/memory_os/door_store.py). Admission currently hashes synchronously on POST and again at take-in. The receipt and digest correlation are reusable. The synchronous hash and the 50 MiB document reader limit are unsuitable as the media path for long recordings.

The donor Memory OS speech path in `media.py` and `speech_child.py` uses ffprobe, ffmpeg, WebRTC VAD and pinned large-v3-turbo via pywhispercpp. It buffers the full decode, flattens Whisper segments into padded pieces and can extract subtitles. Reuse the proven local runtime, model verification, voice detection and child lifetime ideas. [DEC-008](../decisions/DEC-008-speech-timeline-and-module-boundaries.md) explains the changes needed for the host and timeline. The donor’s Whisper runtime and VAD decision records report 111 and 182 seconds for local runs against a roughly hour-long fixture on the donor machine. Those runs used a different audio path. Acceptance here measures the bundled service. A synthetic offset MP4 probe also showed that the audio stream starts about 1.23 seconds after the video stream, so audio-local zero is unsuitable.

### Admission and result

- Qualify watched placements case-insensitively for `.ogg`, `.oga`, `.opus`, `.wav`, `.mp3`, `.m4a`, `.aac`, `.flac`, `.mp4`, `.m4v`, `.mov`, `.mkv` and `.webm`. The watcher sends the verified host-owned blob path through the existing lifecycle, with authenticated HTTP `format: "media"` and `expected_sha256` set to the raw digest. A hint opts into media verification. A supported container under another advertised suffix still follows its verified byte route. PDF signature retains precedence. Text admission and existing unhinted requests retain their behavior.
- For a media hint, POST validates the request, regular-file identity and size quickly, then returns HTTP 200 with an opaque `submission.id`, supplied digest and `submission.outcome: queued`. The supplied digest is provisional. Take-in streams one complete hash in the existing worker and verifies identity before committing a receipt. For the new media request only, resolve the provisional outcome with authenticated `GET /v1/notes/{sha256}?submission_id=ID`. While queued return that outcome with no confirmed item. On success return the current item snapshot and a receipt binding `item_id`, `epoch`, `kind` and event sequence. On refusal return HTTP 409 `changed_since_submitted` (digest mismatch), or 422 `not_found`, `changed_during_read` or the applicable source reason. These refusals take precedence over a historical snapshot only for that receipt ID. Unknown, expired or pre-restart IDs return 404 `submission_not_found`. Keep IDs in the existing bounded pending/ended submission cache. Plain digest lookup retains existing behavior and cannot prove this POST was accepted. After a lost receipt, re-POST the exact hint and immutable host blob, verify its new receipt and use the matching history. A recovered durable result is reused without creating an epoch just to reconstruct a receipt. A media hint for the same path and digest joins a pending media receipt; an unhinted pending receipt remains separate. FIFO take-in commits an unhinted unknown first if present, and a verified media hint subsequently promotes it once to a new epoch. If the unhinted request arrives second, it resolves the existing verified item without downgrading it.
- A newly received digest-verified media-hinted entry has kind `media`, even when conversion later refuses the bytes. Preserve PDF signature precedence during hash take-in, even for an advertised media suffix. A verified PDF can likewise promote an existing unknown via a new receipt epoch. The observer takes expected kind and epoch from the verified receipt, so a media hint may finish as a PDF. A previously proven text or PDF item is reused without kind change. Within an epoch the worker determines `audio` or `video` for a media note by actual container and streams. Attached cover art never qualifies as video. Allow Ogg, WAV, MP3, ISO BMFF/QuickTime, ADTS AAC, FLAC and Matroska/WebM from normalized local demuxer identifiers. Refuse playlists, network references and unsupported containers before decoding. Existing unhinted, text and PDF clients receive their current responses.
- A default-disposition audio stream wins, with ascending original stream index as tiebreaker. Otherwise use the lowest audio index. Never mix tracks or fall back to a different stream. A qualifying media file without a usable audio stream ends as a stable `no_audio_stream` conversion failure. A legitimate silent or music-only selected track with no accepted speech ends as `no_speech`. A decode that returns no samples or exits unsuccessfully is `media_decode_failed`, even if it emitted PCM before failure.
- Use the existing authenticated submit, item, changes and again routes. A conversion success has `convert.state=done` and the complete base note. Run a distinct describe unit for every conversion success, using the authorization decision below to run, skip or fail description. A skip finalizes the base note with `describe.state=skipped` and its stable reason in the stage and event history. The host accepts this media-specific skip for a final base header with no guide version or enriched model. Conversion failures are terminal for that epoch and publish no note. Description failure or refusal retains the complete base note and records a distinct stage reason. In addition to the usual source identity reasons, return stable `media_not_configured`, `media_dependency_unavailable`, `media_probe_failed`, `unsupported_media`, `media_timeline_invalid`, `media_decode_failed`, `media_recognition_failed`, `media_timeout`, `media_limit`, `no_audio_stream` and `no_speech` as applicable. Map model credential, transcript and dependency diagnostics to safe reasons before returning or logging them.
- Configure `MEMORY_OS_WHISPER_MODEL` as a preinstalled absolute file path. An unset value disables recognition with `media_not_configured`. Pin the donor's model digest and pywhispercpp revision in the module. Validate weights by size and SHA-256 before use, plus file identity before reuse of a verification. Missing or mismatched weights and unavailable tools/binding use `media_dependency_unavailable` with a bounded diagnostic enum identifying the failed check. Resolve ffmpeg and ffprobe from the service PATH. Configuration comes from the host process/service environment and never from the request. Local files only and no model fetching. Restrict demuxers and protocols, and isolate probe/decode so references cannot open unrelated local files or reach the network. From the first probe open onward, use inherited verified descriptors or an equivalent seekable single-source boundary. Native tool processes may read only the verified source and their executable/runtime dependencies. Deny demuxer secondary opens, including local references, and network protocols. This isolation applies before the demuxer reports its format. Failing to establish the boundary is `media_dependency_unavailable` with isolation as the diagnostic enum. Restrict decoder input to the selected audio stream and disable video, caption, attachment and data processing.
- Permit up to 2 GiB of encoded media, 120 minutes on the playable timeline, and 16 MiB of Markdown. The caps are inclusive; any overrun returns `media_limit`. Reject a known greater duration before decode. With missing or misleading duration, stop on the first decoded sample or positive timestamp extent over 120 minutes, or cumulative decoded output over 115,200,000 samples. A missing duration may still end with `media_timeline_invalid` if it cannot be established at EOF. Enforce limits on admission reads, probe, decoded timeline/sample count and output incrementally. Take-in has a separate 2-minute monotonic budget, ending before receipt commitment, with HTTP 422 `media_timeout` on expiry. Bound each read/wait within its remaining budget. For media, allow a 20-minute monotonic convert budget starting at the convert unit's committed start including probe, decode, recognition, validation and assembly. Use the existing 20-minute describe budget for enrichment. Allocate a 55-minute host observation budget per admitted media job regardless of document configuration (including a known media reprocess). Queue wait counts against observation. Observation expiry returns a recoverable outcome with no claim of conversion failure. Existing digest recovery resumes observation with a fresh budget and never implicitly reprocesses a completed epoch. The door timeout terminates the isolated process group and finishes with `media_timeout`. Request polling stays short and independent of recognition.
- Hold source identity through conversion and recheck the exact version immediately before accepting the result. An interrupted conversion leaves no renderable partial transcript. Recover the pending epoch with a fresh unit, revalidating source, stream and recognition recipe. An explicit again request creates a new epoch and starts with no inherited checkpoints. Write the final note and events through the existing transaction. For media, guard writes by both the current epoch and the most recent started unit for the same step. On shutdown or parent death, terminate the isolated process group and prevent stale output from publishing.

After reconciling both seams of a core, commit it in a bounded SQLite staging table keyed by item, epoch and core ordinal. Store its interval, recognized segment records, cumulative PCM digest through the core, SHA-256 of the canonical staging row payload and recipe identity (parser/window algorithm, model digest, native runtime version and probe/decode version). There is no PCM checkpoint. Assign any reconciled cross-seam segment to the core containing its start, with equality assigned to the later core. Its interval may extend into the next core. Record an empty segment list for a core with no owned segments. Commits are fenced to the running unit. A core becomes durable only after the next view resolves its right seam, or verified EOS finalizes the last core. Emit its committed event after the transaction as the interruption test's trigger. On restart, decode sequentially from the verified source and rebuild core boundaries and digest until the existing contiguous checkpoint prefix validates. Reuse those recognized records and run ASR starting at the last committed core as a seam-context recomputation, taking new segments only for cores beyond the validated prefix. The durable last accepted segment remains authoritative at the resume seam. Apply the same seam rejection rule to conflicts before accepting a new segment. At an empty prefix, start ASR normally at the initial core. With a complete prefix through verified EOS, assemble without ASR. If a new segment disagrees with a durable seam in a way that cannot be reconciled without altering accepted text, invalidate the prefix and restart cleanly once under the same deadline. A repeated irreconcilable seam in clean processing fails with `media_recognition_failed`. If recipes, boundaries, PCM digest or stored row hash/structure disagree, discard the entire staged prefix transactionally and run the epoch cleanly within the same budget. Commit the whole note only after final validation. In the same transaction clear staging on successful conversion or terminal failure. Clear obsolete staging on an explicit again. Keep staging inside the same private instance and outside all item/change responses.

### Timeline and offline contract

Decode the selected stream to 16 kHz mono s16 PCM with bounded buffers. Establish the original playhead from finite format start time, with earliest finite timed nonattachment stream start as fallback. If those are absent, require an explicit zero-based format timeline or reject the origin. Treat verified format duration as elapsed from that origin; otherwise use the decoded end for audio-only media if all selected audio timestamps are available. A timestamped PCM pipeline must report each post-resampling frame's PTS and sample count from the same output path as its PCM bytes, in presentation order (for example, a structured adapter around FFmpeg's post-resample frame reporting). Preserve original timestamps and use the same FFmpeg demux/decode edit-list and skip/discard processing for the samples and their timestamps. Do not add stream start again, manually remove priming again, reset PTS or use resampling that fills or collapses gaps. Validate framing by consuming exactly two bytes per reported sample. Map each block by rational PTS relative to origin, advancing by its sample duration. Allow endpoint jitter of one output sample to join successive frames. A forward discontinuity above that tolerance is a gap with no PCM. Backward discontinuities beyond tolerance, negative audible samples outside one-sample rounding, missing frame timestamps and irreconstructible playable bounds fail `media_timeline_invalid`. Require the decoded end to fit declared duration within 50 ms for container rounding and extend within that tolerance, subject to the hard cap. Keep trailing playable silence. Round duration up to integer milliseconds, and round segment endpoints to nearest millisecond, ties upward. Fail an accepted segment whose rounded range would be empty, overlap a neighbor or cross a decoded gap. Ends and gaps are validated on the rational timeline before rounding, and integer ranges stay within duration.

Build ordered half-open core windows over the decoded timeline, including silent intervals and the final short interval. Prefer a VAD pause near the end of a window, then use a hard cut if continuous speech exceeds the limit. Core windows are at most 25 seconds. Keep up to 2 seconds of context on either side, within the 30-second ASR input ceiling and the same continuous decoded interval. The core partition is gapless and covers the start, tail and each PCM sample once. VAD chooses seams and allows skipping windows with no speech; it does not discard short voiced runs or move subsequent timestamps forward. Use continuous decoded samples rather than seeking independently for each ASR window. If source PTS skip an interval, account for it explicitly in coverage.

Retain Whisper segment timestamps and rebase them to original presentation time. At a hard seam between voiced cores, reconcile the two context views before output. Prefer the view of a crossing segment with more available context around it, with earlier window as deterministic tiebreaker. Emit a crossing phrase once and suppress only its competing overlapping interpretation from the neighboring window using matching normalized boundary tokens and intersecting timestamp ranges. Text repetition at disjoint times remains literal. For unmatched boundary disagreement that makes complete nonoverlapping evidence impossible, fail with `media_recognition_failed`. Half-open segment times must be monotonic, nonoverlapping and within duration, with nonempty text. Never stretch a recognized segment over a gap or fabricate recognized speech in silence. Times are ASR estimates, exported in integer milliseconds, with the accuracy gate below.

The note is UTF-8 with LF and one terminal LF. The opening YAML uses the existing note wrapper plus `kind: media`, raw `sha256`, `media_kind` (`audio` or `video`), normalized `container`, `audio_stream` (zero-based source stream index), `duration_ms`, `speech_timeline_version: 1`, `transcript_sha256` and `timeline_sha256`. An enriched note alone adds `speech_guide_version: 1`, the existing catalog fields when verified and `enriched_by` matching the current description model. Host verifies JSON whole-note hash, exact source identity, typed speech headers and guide-state compatibility, and validates the base timeline and guide references before returning success. The body order is optional compact guide, deterministic `## Time Contents`, `## Transcript`, then one hidden appendix. The guide opens with `<!--mdfy-speech-guide-->` and closes with `<!--mdfy-speech-guide-end-->`, each on its own line. Follow SPEC-009 visible row syntax with fixed comment prefix `mdfy-speech-` and source links `[§N](#speech-sN)`. In Time Contents, emit one line `- [H:MM:SS.mmm](#speech-sN)` per five-minute bucket with a segment starting in it. The label is the bucket's start, calculated as floor(segment start milliseconds / 300000) × 300000. The link points to that bucket's first such segment. Use the same timestamp formatting as on transcript rows.

Transcript rows have the literal grammar `- <a id="speech-sN"></a>[H:MM:SS.mmm](#speech-sN) ENCODED_TEXT`, one line per segment in ordinal order. Timestamp labels use the exact integer start from the appendix, with unpadded hours and two-digit minutes/seconds and three-digit milliseconds. Use one blank line after each heading, and one blank line after each list. Canonical segment text is the ASR string after trimming and folding whitespace runs to ASCII space. Encode ASCII punctuation, U+00B7, and markup punctuation by decimal HTML entities as in SPEC-009. Reject non-whitespace ASCII controls and U+007F. Interpret entity syntax once and validate by decoding and re-encoding byte-for-byte. The transcript joins decoded row strings by one LF with no final LF. Its digest is over the resulting UTF-8 bytes.

The single hidden appendix opens with `<!-- mdfy-speech-timeline-v1` and closes with `-->` on its own line. Consecutive timeline lines `sN START_MS END_MS START_BYTE END_BYTE` have single ASCII spaces, canonical unsigned decimal integers, and exactly one entry per transcript row. `timeline_sha256` hashes those serialized lines including their LF, followed by the canonical line `DURATION_MS AUDIO_STREAM` using the header's two decimal values, one ASCII space and a terminal LF (byte 0x0A). Half-open byte ranges are absolute in the logical transcript; the first starts at zero, each next starts at the previous end plus one, and the final end equals transcript byte length. Separator bytes are all LF. Each range consists of exactly its decoded text and must be nonempty and UTF-8 aligned.

For an enriched note append compact JSON lines inside the same appendix, after the timeline rows. Canonical `["span",ID,N,START,END]` records have consecutive IDs in segment/local-range order. Add the segment's START_BYTE to each local offset to recover global offsets; each range lies within one segment. Then serialize SPEC-009 `guide` and `guide-more` records in visible row order with normal 2048-byte limits and continuation rules. Apply the native canonical JSON escaping and field support rules. Speech has no physical fragment headers, native claims section, copied quotes or credits records. All timing labels, annotation IDs and delimiters are generated framing and outside eligible text. This wire format has its own parser dispatch rather than presenting it as a native v3 text note.

A citation resolves the segment's exact text bytes and estimated enclosing playback interval, including when it selects a narrower subrange. For example, a logical transcript containing `Café`, LF (byte 0x0A) and `Go.` with duration 9000 ms and stream 1 has timeline records `s1 2100 2700 0 5` and `s2 6100 6800 6 9`. Citation `s1 [3,5)` resolves to `é` at [2100,2700) ms. `[4,5)` fails UTF-8 alignment. Offline validation rejects bad hashes, structure, inconsistent labels or ranges and unresolved links. An internally consistent rewrite with recomputed hashes requires comparison with a separately trusted whole-note digest or the original recording to detect. Only the original permits independent verification of utterance timing.

### Compact description

Read `MEMORY_OS_SPEECH_TEXT_AUTO` from the service environment at startup. Unset or `0` uses the existing per-digest policy. `1` authorizes transcripts of all verified eligible recordings routed to this instance without listing their digests. Any other value or `1` with a nonempty `MEMORY_OS_SPEECH_TEXT_ALLOWED_SHA256` setting fails startup with `invalid_model_config`. Other instances retain the per-digest default. Configuring a text role alone grants no transcript transfer authorization.

Before enabling `1`, the deployer must verify that recorded owner authorization names the instance, endpoint and model and covers the recordings the instance can process. This includes pending or recoverable work, existing sources eligible for admission during reconciliation, recordings selected for reprocessing and future inputs. Admit uploads and register watched folders on this instance only when their recordings fall within that scope. Keep uncovered sources, including data barred from model transfer, outside its intake and recovery paths. Any reprocessing of a completed recording requires an explicit request for that recording. Starting with `1` follows normal admission and recovery and leaves final skips and other completed descriptions in their existing epochs.

In either mode, an absent text role skips description with `model_not_configured`. With a text role, require the verified current recording's raw digest as exactly 64 lowercase hexadecimal characters. An invalid current digest fails description with `speech_authorization_invalid`. In per-digest mode, parse all nonempty entries in the comma-separated `MEMORY_OS_SPEECH_TEXT_ALLOWED_SHA256` as exact lowercase hexadecimal SHA-256. An invalid entry fails description with `speech_authorization_invalid`, including when the current digest is unlisted. A missing or empty allowlist or an unlisted digest skips with `speech_text_not_authorized`. Deployers may set the allowlist only for specifically authorized sources.

Both modes require `MEMORY_OS_SPEECH_TEXT_ENDPOINT` and `MEMORY_OS_SPEECH_TEXT_MODEL` to name the explicitly approved recipient. Once the source is eligible under the selected policy, a missing or malformed approved recipient fails description with `speech_authorization_invalid`. The approved endpoint and model must match the configured text role exactly after normalization with the existing text-role endpoint parser and exact validated model-name token, retaining scheme, authority and base path. A different recipient fails with `speech_recipient_mismatch`. Existing source restrictions apply in both modes. A restricted instance still refuses any other source digest and any speech request under page-scoped authorization with `source_not_authorized`. Recheck the same source authorization and recipient binding immediately before every dispatch, including the actual outgoing URL and model. An HTTP redirect fails description with `speech_redirect_refused` after the first response and before any followed request. All authorization skips and failures retain the validated base note in an ordinary final HTTP 200 item response.

Reuse the SPEC-009 compact text discovery, verification and synthesis path behind a speech adapter. Feed all eligible verified transcript text across ordered discovery windows, preserving segment associations. Provider payload source material is limited to recognized text and opaque local identifiers for windows/segments. No media bytes, original path, source tags, captions, frames or model-generated speech metadata are sent. Anchor guide fields to shared half-open UTF-8 spans in the logical transcript. A field may point to several spans. Split cross-segment evidence at segment boundaries, preserving all required qualifiers. Every evidence ID resolves via the base timeline tuple, including multibyte text. Keep base transcript rows and timing records byte-identical after description. Append the semantic bindings using the speech appendix grammar above, with each segment's normalized text as its virtual fragment coordinate space. Reuse the native compact format's unique-span and field support validation. The transcript hash stays identical. Guide prose remains canonical in visible Markdown; omit duplicate quotes and unsupported Outcomes. Preserve proposals, decisions, actions and open questions as distinct meanings. A promise spoken in first person may support an action without establishing a person's identity. Never infer identity, authority or responsibility from voice. Render deterministic timed navigation as a separate transcript navigation aid below the thematic guide.

Verify the exact base note, source and allowed recipient before dispatch and before publishing. A transport or contract failure keeps the base note with the existing failed description outcome. Going over the Markdown ceiling fails description atomically, keeping the base note and its timeline. Source mutation or an obsolete unit can never accept a described result.

### Log contract

Use [the logging rules](../architecture/LOGGING.md) on the actual watcher, observer, service/SQLite, media controller and isolated child boundaries. Carry timestamp, importance, function, block and operation ID. Use importance 9 for route, verified checks and other decisive normal outcomes, 7–8 for boundaries and commits, and 10 at the origin of a failed operation. Return the entry operation identifier in caller responses. Join host and service by digest and receipt/item ID, then epoch and unit. Child events inherit the convert context and bounded window ordinal; raw native stdout/stderr and untrusted exception messages remain behind the adapter. Use allowlisted enums, identifiers, timings and numeric measures. Do not log paths, file names, stream tags, transcript, subtitles, model request data, credentials or arbitrary tool output.

| Boundary | Required safe events and evidence |
|---|---|
| Watcher and observer | Hint qualifies or is skipped, offer and receipt, duplicate or promotion, observation deadline, reconnect/recovery, accepted/refused result. Include digest, operation, item/epoch when observed, bounded queue depth and terminal reason. |
| Door controller and SQLite | Source open, verified digest or refusal, receipt and unit committed with event ID, original or recovery selection, selected route, description selected or skipped, checkpoint committed/restored/invalidated/cleared with safe counts, result committed with current epoch, unit, outcome and note digest or reason. An explicit again visibly records the new epoch. |
| Probe and decode | Tool readiness, bounded container/stream counts and selected index, timeline origin representation, duration, decoded sample count, gap and silence coverage, completion or failure and elapsed time. |
| Local ASR and assembly | Model digest/version and load outcome, window ordinal and core/context bounds, VAD decision, accepted and suppressed segment counts, seam reconciliation or refusal, bounded total windows and text bytes, reason for zero speech, note hash and transcript index row count. |
| Compact description | Authorization decision without private parameters, discovery and synthesis request/response outcomes, covered segments, verified guide links, failed or kept base and publication. |
| Cancellation and errors | Once per failure boundary record stage, stable reason and error class/code. Record deadline/parent loss and child termination when observable. Terminal outcome refers to the reason and correlates to its store event. |

Summarize repetitive media progress once per processed window, with at most one additional checkpoint commit event per core and one summary per media boundary. Enforce a ceiling of 4,096 windows, 10,000 transcript segments and 64 discovered streams; log window counts and coverage arithmetic rather than per-token or per-frame events. No media failure may silently become an empty successful note.

An enriched success is recognizable as the following safe chain. Boundary names are normative for new branches; existing equivalent names may be retained. Illustrative IDs are elided here; each event carries the identifiers stated above.

```text
MEDIA_CANDIDATE_SELECTED > QUEUED > SOURCE_VERIFIED > RECEIPT_COMMITTED
START_COMMITTED step=convert > MEDIA_STREAM_SELECTED stream=1
SPEECH_CORE_READY core=0 start_ms=0 end_ms=25000 segments=3
SPEECH_CHECKPOINT_COMMITTED core=0 > SPEECH_TIMELINE_VALIDATED segments=3
RESULT_COMMITTED step=convert outcome=done
START_COMMITTED step=describe > SPEECH_DESCRIPTION_AUTHORIZED
SPEECH_GUIDE_VALIDATED > RESULT_COMMITTED step=describe outcome=done
RESULT_ACCEPTED
```

Report first failures with machine-readable `MEDIA_BOUNDARY_FAILED` (stage, reason, bounded error class). Emit `SPEECH_CHECKPOINT_RESTORED` or `SPEECH_CHECKPOINT_INVALIDATED` for recovery and `SPEECH_DESCRIPTION_SKIPPED` for authorization/configuration skips. Host expiry uses `OBSERVATION_EXPIRED` and does not emit a media failure event.

## Acceptance criteria

### AC-1 · Watched WhatsApp audio becomes an audible source-linked note

- **Verified by:** drop a genuine WhatsApp app-exported Ogg/Opus voice note of synthetic scripted speech (record fixture provenance) with known phrases and a multibyte utterance in a registered folder under normal host startup. Use the real host observer, authenticated item and changes, then query SQLite and validate the exported bytes offline.
- **Passes when:** one current media item and one final note agree across host, door, SQLite and export by exact Markdown digest. Every predeclared phrase is recovered once in order, the known multibyte text aligns as UTF-8, and at least three cited intervals begin within 1 second of scripted audible onset and intersect the scripted utterance. A second placement of identical bytes links to the same item. Rehash original bytes before and after.
- **Trace:** media offer, verified receipt, selected stream, ASR completion, assembly, atomic result and host acceptance.

### AC-2 · Long recordings preserve seam coverage and recover from interruption

- **Verified by:** watch a synthetic 60–65 minute meeting with predeclared probes at start, middle, final seconds, around a long silence and across at least two hard voiced seams. Include a genuine repeated phrase at nonadjacent times. Kill the service after observing a committed checkpoint prefix with at least one reconciled spoken core and restart through the normal host lifecycle. Observe and read SQLite independently.
- **Passes when:** the interrupted epoch has no partial note and no surviving decoder/recognizer. Recovery validates a nonempty checkpoint prefix in a fresh unit of the same epoch and publishes once. Apart from the seam-context core, previously committed cores require no recognition. Replaying PCM validates geometry and coverage. A separately corrupted checkpoint run discards its prefix and recovers cleanly. After completion and after explicit again, SQLite contains no obsolete staged rows. All frozen phrases occur at their intended positions once per scripted occurrence. In a blind comparison their times meet AC-1 tolerance. Combined checkpoint and new core logs cover the complete timeline, including the final core, with zero gaps or overlapping cores. Per-run elapsed time stays within the convert budget on the acceptance machine and completes within the host observation budget while isolated. Record hardware class, monotonic times, peak child RSS and encoded duration without private paths or content. PCM buffered at any instant is bounded by two ASR input windows plus at most 10 seconds of pipe and resampling overhead (2.24 MB as s16 mono at 16 kHz); exclude model, ASR scratch and text storage from that count.
- **Trace:** prior start without result, new recoverable unit, orderly media boundaries, complete coverage, one conversion commit and accepted verification.

### AC-3 · Video citations use original playhead time and selected audio only

- **Verified by:** watch a synthetic video with an offset audio track, a distinct second audio track, timed subtitles and visual-only cues. Put the chosen track at a higher stream index, mark it default and script markers near the beginning and end. Inspect original stream dispositions independently.
- **Passes when:** note identity and duration match the source and selected stream; the selected speech passes AC-1 tolerance against the original playhead, including the known offset. Independently inspect a real interior PTS hole in the fixture with a reference demuxer/player and use probes on each side; neither the time nor the phrase after the gap may move earlier. There is no output from the other audio track, captions or frames. Run the video with its digest absent from the speech allowlist, then deliberately reprocess with authorization. The first run shows zero provider calls despite enabled document model roles. The second adds a Brief and thematic Contents linked to the delayed audible cues while preserving the same transcript digest and timed rows.
- **Trace:** stream count, chosen index, timing coverage, local recognition, then authorization-based skip or separate description commit.

### AC-4 · Bad inputs and resource failures are observable and never publish partial output

- **Verified by:** use the real door and watcher where applicable for a false suffix, a network-referencing input, silent track, video without audio (with visual-only bait), missing configuration, bad weights, decode truncation, malformed timeline, over-limit media and a stalled child under a controlled short timeout. Include fixtures exactly at and just over configured test caps, verify rejection of incremental PCM/timeline overrun despite a smaller header, and instrument live PCM byte residency to check the bound in AC-2. Exercise HTTP polling across wrong digests, a lost receipt/service restart with an existing item, an already-durable unknown, an unhinted in-flight receipt and a media-suffixed PDF. Replace or remove a source between validation and publication in a controlled application run.
- **Passes when:** each invalid case reaches the specified terminal reason or source refusal. Receipt IDs, epochs and host acceptance match the defined transitions and historical notes cannot falsely confirm refused admissions. Exactly-at-cap valid fixtures succeed. Over-cap fixtures stop at the first measurable crossing with zero new note bytes and no dangling processes. Timeout makes the next queued operation runnable. A network tripwire and filesystem observation show no external connection, unrelated file access or original copies into the service instance. A failed item can be retried deliberately, and a superseded unit can never publish.
- **Trace:** selected route, last successful boundary, stable failure and store or refusal event; no raw stderr, source text or private parameters.

### AC-5 · The note is compact, independently readable and compatible

- **Verified by:** validate the exported notes without SQLite, host or original bytes. Mutate a segment range, timestamp, anchor, transcript digest and appendix bounds in separate copies. Round-trip adversarial recognized strings with comment syntax, bracket links, newline and multibyte text. Re-encode the same fictional sentence into each allowed container family and verify each advertised suffix through watcher admission and the base-note route, keeping the text role off for the matrix. Replay existing watched PDF and text scenarios and compare saved historical bytes before and after.
- **Passes when:** visible transcript and timeline reconstruct all validated bytes and timings, all links resolve, invalid copies are refused, and the base note's timeline appendix contains exactly one compact record per segment plus framing. Base note lines are at most twice segment count plus nonempty time-bucket count plus 32. Each appendix record is at most 96 UTF-8 bytes excluding LF. A note with 2,000 typical segments remains under the existing host Markdown ceiling; long-input measurement uses the real export. All allowed families return the intended audible sentence and equivalent placement suffixes qualify. Historical notes read byte-for-byte and current document routes pass their existing checks.
- **Trace:** assembly counts, visible bytes and digest, storage publication and host verification.

### AC-6 · Authorized compact description links meaning to original time

- **Verified by:** authorize only the genuine synthetic WhatsApp fixture and long synthetic meeting for a real configured text provider. Watch both through the host, independently audit actual request source material, save final Markdown and read SQLite. Freeze semantic probes before processing, including a qualified next step beside a voiced seam and unrelated early/middle/late themes. Repeat one source with the role off and with a controlled provider failure. Submit an invented recording in an isolated instance with automatic authorization, an empty allowlist and the approved text recipient. Repeat with a mismatched endpoint and try startup with mixed modes and with an invalid flag value.
- **Passes when:** the enriched exports recover the unchanged local transcripts and timestamps, all semantic guide links resolve to the intended playback regions, and the Brief and Contents answer the frozen probes. Outcomes appear only when evidenced and distinguish proposals from commitments. Unknown people remain unknown. Egress contains only eligible transcript and opaque identifiers as source material. The role-off and failed-description observations retain byte-identical base notes for that run. An unlisted source in per-digest mode, invalid configuration and mismatched recipient cause zero calls. An automatic run publishes the guide through the same recipient and transcript checks with no listed digest. The mismatched automatic endpoint yields `speech_recipient_mismatch`, keeps the base note and sends zero requests. Mixed modes and an invalid flag value each fail startup with `invalid_model_config` and send zero requests. A redirect produces one initial provider request and zero followed requests. Freeze a dispatch-input and evidence probe placing a timestamp and recognizer metadata exclusively in generated framing; it appears in neither sent source material nor accepted source evidence. In each enriched success, exactly one convert and one describe result commit in the current epoch, and API, host, SQLite and export match by the described note hash, and the full enriched note stays within the existing ceiling.
- **Trace:** authorized/skipped/refused decision, discovery coverage, synthesis outcome, evidence validation and final note or retained base commit.

### AC-7 · The operational narrative can be recovered from logs alone

- **Verified by:** first reconstruct AC-1 success, AC-2 recovery and AC-4 decoder failure from an allowlist-filtered log export, then compare with API replies and independently queried SQLite. Inspect module sizes and imports.
- **Passes when:** the verifier can identify admission, original source digest, selected stream, local recognition, window total, terminal reason and the exact committed unit or last successful boundary. Logs carry no private content or raw native output, and their size follows the window cap. No changed hand-maintained code file, including tests, scenarios and scripts, exceeds 1,000 lines and adapter boundaries match DEC-008.
- **Trace:** the complete log contract applies to host, service, child and durable commit.

## Scope of change

The module's media processing, dependency lock, service routing/result/trace schemas, host watch hint, observation and result validation, and synthetic verification scenarios may change. Keep the current blob ownership, authenticated API shape, single worker, SQLite lifecycle and historical PDF/TXT/Markdown wire contracts. Reuse the current worker and queue. The optional authorized text role uses the existing provider adapter. Copy no media into service storage and add no UI.

## Open questions

2026-11-25 · Independently reviewed the automatic transfer amendment. One finding was corrected by defining the authorized intake, recovery and reprocessing scope before activation.

2026-11-21 · Independently read and corrected by six findings covering the timed export, presentation clock, provisional receipts, checkpoint recovery, resource and source boundaries, and transcript authorization.

## Amendment 1 · 2026-12-09 · accepted · An irreconcilable seam is cut by time and marked, not a failed recording

Status: accepted 2026-12-09, Verifier (Opus), after reading 2, with R2-1's confirmed wording.

**History.** Written by the Architect before any code. Revised after reading 1 (2026-12-09): the reading had 1 blocking and 14 non-blocking findings, and every finding is answered in the text. Revised after reading 2 (2026-12-09): step 2 takes the Verifier's confirmed wording, and the four non-blocking findings are answered (see "Open questions of this amendment"). The front matter keeps `status: ready`. Only T-011 names SPEC-010 (T-012 names SPEC-011), and T-011 now lists AC-8 to AC-14, so the check finds every criterion in a task. If the Orchestrator sets `draft` instead, the check reports T-011 alone.

**Why.** On 2026-12-09 the owner decided, at the product level, that a seam the code cannot reconcile is cut by time and marked, and the recording is published. Until now, such a seam made the whole recording fail. His words, translated: "Cut by time, mark it". The left window owns what starts before the seam, and the right window owns what starts at or after it. The disputed phrase may lose a few words or repeat once. The recording then goes on to description like any other.

**The live case.** A private recording of about 71 minutes in the deployed instance failed after 32 s of conversion. Its log, read for block names and counts only, shows a clean run with no restored prefix:
- cores 0 to 28 were committed; 10 seams were re-read, the last of them the one that failed;
- at the seam after core 29, at 738,630 ms (12 min 18.6 s), `SPEECH_SEAM_REREAD` was followed by `MEDIA_BOUNDARY_FAILED stage=windows reason=media_recognition_failed error_class=seam_conflict`;
- then the staging was cleared and `RESULT_COMMITTED outcome=failed`.

Since the re-read was logged, `bridge_view` had returned, so the raise came out of `reconcile_bridge`. That is the path this amendment covers. Recognition is deterministic, so retrying gives the same result.

This amendment replaces these parts of the text above:
- In line 33, the sentence "A repeated irreconcilable seam in clean processing fails with `media_recognition_failed`."
- In line 41, the sentence "For unmatched boundary disagreement that makes complete nonoverlapping evidence impossible, fail with `media_recognition_failed`."
- The "Local ASR and assembly" row of the log table (line 76).
- AC-5's bound on base note lines.

Part F gives the new wording.

### A. The code today, as read

This was checked by reading the main copy's tree on 2026-12-09, and the Verifier confirmed it. In the working copy, the speech code, `door_steps.py` and `PipelineProcess.ts` are identical.

`runtime.resolve` (`runtime.py` 242–254) handles one seam between the pending left view and the new right view in three steps:

1. **`windows.reconcile`** (`windows.py` 334–340) runs `reconcile_segments` (343–405). If that raises, it tries a phrase join, `join_aligned` (241–268), and then `partition_join`.
2. **The seam re-read.** If `reconcile` raises, the bridge view is read: `bridge_view` (`runtime.py` 187–204) recognizes 7 s on each side of the seam from retained PCM. The code logs `SPEECH_SEAM_REREAD` and calls `reconcile_bridge` (`windows.py` 325–331). The text above never stated this re-read. It is part of the behaviour this amendment keeps.
3. **The bridge joins.** `reconcile_bridge` joins left with bridge, then the result with right. Each join is `join_with_quiet` (303–322): a phrase join, then a split in a quiet gap. If neither works, `join_with_quiet` re-raises the phrase join's error. Nothing catches it, so the epoch fails.

`reconcile` and `reconcile_bridge` change `right.segments` only when they succeed, so after a failure both views are intact for the cut.

Every `seam_conflict` raise site:

| Site | What it detects | Reached from `run` | This amendment |
|---|---|---|---|
| `windows.py` 367 | A left segment near the seam has no matching right copy, or several | Yes: first detection inside `reconcile` | Leads to the re-read as today. Becomes a cut if the re-read fails too. |
| `windows.py` 384 | A neighbour that overlaps the chosen copy is not a one-tick adjacent boundary | Yes, as 367 | As 367 |
| `windows.py` 401 | A right segment that starts in the left core and crosses the seam overlaps an owned left segment | Yes, as 367 | As 367 |
| `windows.py` 268 in `reconcile`'s fallback | No unique word pair, corroborated in time, to splice at | Yes: every failure leaving `reconcile` exits here | As 367 |
| `windows.py` 268, re-raised at 322, in `reconcile_bridge` | Neither the left–bridge join nor the bridge–right join is corroborated, and no quiet gap splits both | Yes: the terminal raise today | **Becomes the cut** (part B) |
| `windows.py` 399, and 338–339 for a durable left | Conflict against a durable left view | No: `run` never passes a view with `durable=True` to `resolve`. It passes `resume_fresh`, a fresh read. Only tests reach these lines | Unchanged. `reconcile` still raises, so the existing tests stand. |
| `runtime.py` 190 in `bridge_view` | PCM geometry: no retained left PCM, an empty right window, or retained PCM that does not end at the right core's start | Yes, before the re-read is logged. With the real partition, only the first two can happen, beside a decoded gap | **Stays a failure**, with its own error class (below) |
| `runtime.py` 297–308 at the resume seam | A failure inside `resolve`, or a recomputed seam that differs from the durable row | Yes, on recovery | The restart rule is unchanged (part C) |

### B. Which failures become a cut, and the cut rule

**Covered.** The cut covers exactly one case. In `resolve`, `reconcile_bridge` raises `MediaFailure` with reason `media_recognition_failed`, stage `windows` and diagnostic `seam_conflict`. Any other reason or diagnostic from that call still propagates, and so does any failure of the bridge read itself, such as a recognizer refusal or a timeout. In effect, a seam is cut only when both the two context views and the independent re-read have failed to reconcile it.

**Never reaches the cut.** An empty view on either side never fails `reconcile_segments`. This covers:
- a core that voice detection found silent;
- a window over a decoded gap;
- a view whose segments all lie in its context.

The final core has no right seam.

**Not covered: the PCM geometry check in `bridge_view`.** It stays `media_recognition_failed`, stage `windows`, and its error class becomes `seam_geometry`. Today it is also called `seam_conflict`, which hides the difference in the log. The reason it stays a failure: two views can only conflict across contiguous PCM. A seam whose retained PCM is not contiguous with the right core therefore points to a defect in the partition or the decode, not to a disagreement between readings. The cut also relies on the seam lying inside continuous PCM, so that no part can span a decoded gap. Cutting there would hide the defect.

**Not covered: conflicts against a durable left.** These raise sites (`windows.py` 338–339 and 399) are not reached from `run`. Resume conflicts follow part C.

**Terms.**
- **S** is the seam: the left core's end, which is also the right core's start.
- **Words.** A segment's words are `getattr(segment, "words", ())`, read the way `lexical_anchors` and `seam_words` read them. Each word is a whole recognized word, a `(time, literal)` pair with its start time on the playback clock. `recognizer.words` gives a segment all its words or none. When present, their literals rebuild the text, their times lie in `[start, end)`, and they are nondecreasing.
- **Word-less segments.** A segment is word-less when it has no words. This includes:
  - plain tuples, such as rows stored as plain tuples or `reconcile_segments`' adjusted boundary at 389;
  - segments whose alignment was dropped;
  - native segments that `split_native` could not align.
- **Text is never rewritten.** A part's text is its words' literals joined and whitespace-folded, as `split_aligned` builds it.
- **The bridge view.** Its segments are not used.

**Precondition.** *[Now guaranteed by Amendment 3's extension, added after the second live failure: each view is put in order before any seam work.]* Within one view, the segments do not overlap one another. `split_native` keeps aligned groups apart, but its native-segment fallback does not enforce this. ~~If one view's segments overlap, the `Accumulator`'s `segment_order` failure stands, as today.~~ *[Struck after reading 5 of Amendment 3's extension.]*

**The rule.**

1. **Candidates.**
   - On the left: the left view's segments that start in the left core, `left.start ≤ start < S`.
   - On the right: the right view's segments that end after S.
   - Left segments starting at or after S lie in the trailing context, and right segments ending at or before S lie in the leading context. Neither is ever published, as today.
2. **Word-less conflicts.** Order the word-less candidates of both views by context score, largest first; ties go to the left view, then to the earlier start. Take them in that order: keep each one that overlaps no word-less candidate already kept, and drop it otherwise.
   - The context score is `context_score` against the candidate's own view's bounds. Preferring the left view on a tie follows line 41's "earlier window".
   - The result does not depend on the order in which pairs are compared, because there are no pairs: one ordered pass decides.
   - Two word-less segments that both cross S always overlap. *[Amendment 2, N2]* Step 2 may now keep both, but after Amendment 2's step 2b at most one still crosses S: the second one's start moves past the first one's end, which lies after S.
3. **Cut points.**
   - The left cut point P is S, or the start of a kept word-less right candidate that starts before S.
   - The right cut point B is S, or the end of a kept word-less left candidate that ends after S.
4. **Left side.** Taken in order:
   - A word-less candidate is kept whole. *[Amendment 2, N2]* Its start may be moved later by Amendment 2's step 2b; its text stays whole.
   - A candidate with words ending at or before P is kept.
   - A candidate with words crossing P keeps its words with time < P, over [its start, P), built by `split_aligned(segment, k, P, before=True)`. If no word lies before P, or the part would be empty after millisecond rounding, it is dropped.
   - A candidate with words starting at or after P is dropped: its speech is read by the other view.
5. **Right side.** Taken in order:
   - A word-less candidate is kept whole, its start possibly moved later by Amendment 2's step 2b *[Amendment 2, N2]*. If it starts before S, it starts in the left core, so it is published by the left core and may extend into the right core. This is line 33's ownership by start, and what `reconcile_segments` 396–403 already does for a right crossing segment.
   - A candidate with words starting at or after B is kept.
   - A candidate with words crossing B keeps its words with time ≥ B, over [the first such word's time, its end), built by `split_aligned(segment, index, time, before=False)`. If no word is at or after B, or the part would be empty, it is dropped.
   - A candidate with words ending at or before B is dropped: its speech is read by the other view.
6. **Ties.** A word exactly at a cut point belongs to the right. This is line 33's "equality assigned to the later core".
7. **Output.** As `reconcile` returns:
   - the left core's owned segments are the left side's parts, plus any kept word-less right candidate that starts before S, in time order;
   - `right.segments` becomes the right parts that start at or after S, in order.

   The right core then meets its own right seam as usual.

**Invariants.**
- Every left part ends at or before P or is a kept word-less left segment, and every right part starts at or after B or is a kept word-less right segment, taken over the moved intervals of Amendment 2's step 2b *[Amendment 2, N2]*. So the result is in order and does not overlap.
- Parts lie inside their original intervals.
- The seam lies in continuous PCM. The re-read's geometry check guarantees this, so no part spans a gap.
- No text is invented: every published segment is either a whole recognized segment or a run of its own recognized words.
- Whether the result is monotonic, nonoverlapping, within the duration and nonempty is still checked by the `Accumulator` and the note writer, as today.
- A kept word-less left segment ends within the left view's PCM, at most 2 s past S. A non-final core lasts at least 22 s, and a shorter core comes only from a final flush, at the end of continuous PCM. So B never reaches into a third core's speech. The same holds for P on the left.

**What can be lost or repeated.**
- **Words two views place on opposite sides of a cut point.** This happens only within a word's timing error of that point. Such a word is lost, or read twice.
- **A word-less segment that step 2 drops, where both views lack word times.** It is lost apart from the parts the kept segments cover. In the chain of AC-8 (j), that is 0.2 s.

*[Corrected by Amendment 2, R-1.]* Words that steps 4 and 5 cut away from a segment are not always read by the other view. Where the other view publishes nothing at that time, they are lost. This happens in (c1) and in the site case where a right crossing segment overlaps an owned left segment. Such loss lies within the 2 s of context on either side of S. Amendment 2 states the full bound.

**Why this rule.** Three were weighed. All are deterministic: each depends only on the two views, their word times and S.

- **Drop the crossing segments.** This loses the most: both views' whole crossing phrases, typically 2 to 8 s of speech around the seam.
- **Keep each crossing segment whole in the window that owns its start, and suppress the other view's overlapping segment.** This loses the right view's speech up to the end of the suppressed segment, which can reach about 8 s. It also keeps the left view's reading of words after S, read in its trailing context.
- **Cut at the seam by word times (chosen).** Each view contributes the words that lie in its own core. Such a word sits inside that view's core, with more context around it than in the other view, where it falls in the 2-second edge context. So this is line 41's "prefer the view with more available context", applied word by word. Segments without word times are the one exception, handled by the keep-whole steps.

**A deliberate deviation from the owner's wording.** For word-less segments only, steps 2 to 5 depart from the owner's literal "the right window owns what starts at or after it":
- A kept word-less left segment publishes the left view's reading after S, and trims or drops the right view's segments up to B.
- A kept word-less right segment that starts before S publishes the right view's reading before S.

The reason: a segment without word times cannot be cut by time without inventing a split point in its text. There are only two alternatives:
- **Drop it whole.** The loss then has no bound, which breaks "may lose a few words". Word-less segments are likely at exactly these seams, because the phrase join needs words.
- **Split its text at a guessed point.** That fabricates a boundary.

Keeping it whole publishes every word that view recognized, read once.

### C. Checkpoints and resume

**Commit.** A cut is how the seam is resolved, so the left core is committed as usual: its `SPEECH_CHECKPOINT_COMMITTED` follows, and it becomes durable after its right seam is resolved, as before. The row of the left core of a cut seam carries one more key, `"seam_cut": true`. A row without a cut carries no such key. `stored_segments` validates a row by comparing it with `make_row(window, recipe, segments, seam_cut=row.get("seam_cut") is True)`, so a row with `"seam_cut": false` or a non-boolean value fails as `checkpoint_row`. A row with `"seam_cut": true` whose core turns out to be the last core, ending at the decoded duration, names no seam and is also `checkpoint_row`.

**Recipe.** *[Superseded by Amendment 2, B1: the recipe's window tag changes to `continuous-vad-dtw-seam-v6`.]* The recipe identity stays unchanged, for two reasons:
- a prefix committed before this change contains no cut, because such a seam failed its epoch and the staging was cleared;
- every seam that reconciles is resolved exactly as before.

So an earlier prefix stays valid, as in SPEC-012. Downgrading the code over a prefix that holds a cut makes the row mismatch. The prefix is then invalidated and that run fails at the seam as before.

**Restore.** On restore, each restored row with `seam_cut` adds its seam, the row's `end`, to the note's mark.

**The resume seam.** The seam after the last durable core is recomputed by `resolve` as today, with the cut included. The comparison in `runtime.py` 303–308 also requires the recomputed resolution's kind to match the durable row's `seam_cut`. Either a cut or a reconciliation counts as a resolution. A mismatch in kind or in segments is `InvalidPrefix("checkpoint_seam")`.

When the recomputed resume seam is a cut (`recovered=True`), it adds no item to the note's list. That seam is already in the list from the durable row of its left core.

**Line 33's resume rule.** "Invalidate the prefix and restart cleanly once" is unchanged. What changes is what happens next: in the clean run, a seam that cannot be reconciled is cut instead of failing. `bridge_view`'s geometry failure is still terminal in the clean run, now as `seam_geometry`.

### D. The mark

**In the note.**
- **The header key.** The base header gains `speech_seam_cuts` immediately after `timeline_sha256`, and only when at least one seam was cut. It is a block list, one item per cut seam in time order. Each item is the seam's time formatted exactly like a transcript row's label (`H:MM:SS.mmm` of the seam rounded to the nearest millisecond, ties upward). `yaml.safe_dump` writes each label single-quoted, because YAML 1.1 would otherwise read it as a sexagesimal number:

  ```yaml
  timeline_sha256: …
  speech_seam_cuts:
  - '0:12:18.630'
  ```
- **Who formats the label.**
  - `MediaInfo` carries the cut seams as integer milliseconds.
  - `door_steps._speech_convert` formats them with a public helper of `timeline`, the same formatter the row labels use, now public.
  - `build_base`'s `meta` holds label strings in every path: on conversion, and when a reader passes the header it read.
- **What stays unchanged.**
  - the transcript rows, the Time Contents and the guide's Contents;
  - the hidden appendix and its UTF-8/timing index;
  - `transcript_sha256` and `timeline_sha256`;
  - `speech_timeline_version: 1` and the guide versions.

  The rows and appendix grammar admit no line other than a segment. A visible marker there would need a new timeline version across the host, this module's readers and the search and graph modules.
- **Where it shows.** In Obsidian the key shows among the note's properties, with the same clock form as the rows. A reader can then find the rows near that time. An agent reading the note over MCP sees the same header.
- **Validation in `build_base`.** The key is absent, or it is a nonempty list of at most 4,095 strings. Each string is a canonical clock label: formatting its millisecond value again gives the same string. The values are nondecreasing, each from 1 to `duration_ms`. Two cut seams may round to the same millisecond, and each keeps its own item, so the header's count equals the log's. Anything else is `media_timeline_invalid`.

**Old notes stay readable.**
- A note without a cut is byte-identical to today's note from the same segments.
- `timeline.read_base`, `guide_wire.read_note` and the describe-only `again` (`guide.py` 237) rebuild the base through `build_base` from the header they read. Once `build_base` renders the key from `meta`, they read cut notes with no change of their own.
- The host decodes the header with Effect's default for unknown keys, which strips them (`SchemaAST.ts`, `onExcessProperty` default `"ignore"`). `validateSpeechBody` never looks at it. So the host needs no change to accept such a note. AC-11 proves this.
- The Harness description route copies every conversion-header key except the three timeline keys (`harness_enrich.py` 1466; `harness_validation.py` 1160, 1255 and 1273). So the key passes into a Harness note.
- An enriched note of guide version 5 keeps the base header bytes and appends its items after them, so it keeps the key.
- The offline reader and the search and graph modules ignore keys they do not know (`scenarios/speech_note_reader.py` `read_header`), so they need no change.
- Code before this amendment cannot read a note with a cut: its `build_base` omits the key, and the byte comparison fails. No reader of another version runs on the same store.

**In the log.** A new event, `SPEECH_SEAM_CUT`, is emitted at importance 9: the seam is resolved in a degraded but successful way that decides the published text. It is emitted after `SPEECH_SEAM_REREAD` and before the left core's `SPEECH_CORE_READY`.

| Field | Meaning |
|---|---|
| `core` | The left core's ordinal |
| `end_ms` | The seam, equal to that core's `end_ms` in `SPEECH_CORE_READY` and to the header's label |
| `segments` | The left core's published segments after the cut |
| `cut_split` | Segments of either view cut at a word boundary |
| `cut_kept_whole` | Word-less segments kept whole across a cut point: 0 or 1, counted on the moved intervals, because after Amendment 2's step 2b at most one still crosses S *[Amendment 2, N2]* |
| `suppressed` | Candidates of either view dropped by steps 2, 2b, 4 or 5 *[Amendment 2, N2]* |
| `recovered` | `True` when the cut is the recomputed resume seam |

The left core's `SPEECH_CORE_READY` carries the same `suppressed`. The count of cut seams, `seam_cuts`, is added to three events:
- `SPEECH_CHECKPOINT_RESTORED`: the cuts in the restored prefix;
- `SPEECH_RECOGNITION_COMPLETED`: the cuts in the published transcript, each seam once;
- `SPEECH_TIMELINE_VALIDATED`: the length of the header list.

The completed count equals the restored count plus the `SPEECH_SEAM_CUT` events with `recovered=False` in the unit.

The host's trace decoder drops a whole line that carries a key it does not list (`PipelineProcess.ts`, `pipelineFields`). So `seam_cuts`, `cut_split` and `cut_kept_whole` join its counters, and `host_vocabulary.json` together with them (the host's vocabulary test compares the two). The other fields are listed already, and `seam_geometry` passes as an error code. The event joins the shared sample of trace lines, as SPEC-012 did. No text, word or label beyond the seam's millisecond value enters the log.

### E. Limits

There is no ceiling on cut seams that would fail the recording anyway:
- The owner chose publishing over losing the recording. A ceiling would bring back that loss once it was reached, discarding every core read correctly along with it.
- Each cut is local, within part B's bound.
- The count is already bounded by the 4,096-window cap.
- Every cut is visible in the header and the log.

In the measured run, 30 seams were reached before the failure. 10 needed a re-read, and 1 of those could not be reconciled. The rest of the 71 minutes was never read.

### F. New wording for the replaced parts

- **Line 33.** Instead of "A repeated irreconcilable seam in clean processing fails with `media_recognition_failed`.", read: "In clean processing, a seam that neither reconciliation nor the seam re-read resolves is cut by time (Amendment 1)."
- **Line 41.** Instead of "For unmatched boundary disagreement that makes complete nonoverlapping evidence impossible, fail with `media_recognition_failed`.", read: "If the two views cannot be reconciled, read the seam again independently and reconcile through that reading. If that fails too, cut the seam by time and mark it (Amendment 1). A seam whose retained PCM is not contiguous fails with `media_recognition_failed`, error class `seam_geometry`."
- **The "Local ASR and assembly" row.** It adds: "seam re-read, seam cut with its counts".
- **AC-5's bound.** It becomes: base note lines are at most twice the segment count, plus the nonempty time-bucket count, plus 32. When the header carries `speech_seam_cuts`, add one line for the key and one per cut seam.

### Acceptance criteria *[Amendment 1]*

Run-level tests below drive `runtime.run` in the test process, as `test_checkpoint_replays_corrective_read_without_discarding_the_durable_core` does:
- stand-ins replace `recognize` and `bridge_view`;
- the stand-ins return constructed native views (`AlignedSegment`s with word anchors, or plain tuples where a case says so);
- a `Stage` stub stands for the store;
- a stand-in bridge view carries `voiced` spans that cover its whole overlap with both views, so that `join_with_quiet` finds no quiet gap and a case meant to reach the cut does reach it. "Fails today" detects a case that does not.

### AC-8 · A seam that neither the views nor the re-read reconcile is cut by word times, keeps word-less segments whole, and invents no text or overlap *[Amendment 1]*

- **Verified by:** run-level tests in which the failing seam is the first one, between cores 0 and 1. The cases:
  - **The first-detection sites.** One case per site in `reconcile_segments`: 367 with no match, 367 with two matches, 384 and 401. Each is combined with a bridge view that fails the left–bridge join in one case and the bridge–right join in another, at least once each.
  - **The cut's geometry:**
    - (a) a left crossing segment with words on both sides of S;
    - (b) a right segment that starts before S with words after it;
    - (c1) a word-less left crossing segment, beside one right segment with words that overlaps it and another without words that starts after S and overlaps it, with the right view's bounds starting at S − 2 as in a real view. The word-less right segment has more context, so the left segment is dropped and the left side is cut at S;
    - (c2) the same, but the word-less right segment ends within 0.2 s of the right view's bounds end, so the left segment has more context. The left segment is kept whole, the word-less right segment is dropped, and the right segment with words, which ends before B, is dropped *[erratum, Amendment 2, R-2; Amendment 2 revises this case]*;
    - (d) a word at exactly S;
    - (e) a crossing segment with words, none of them before S;
    - (f) a word-less right crossing segment, with no left crossing segment;
    - (g) the same, beside a left crossing segment that has words;
    - (h) a word-less left crossing segment and a word-less right crossing segment, once with the left having more context and once with the right;
    - (i) a left crossing segment that is a plain tuple;
    - (j) a chain, with left bounds ending at S + 2 and right bounds starting at S − 2: L, a word-less left crossing segment [S−0.5, S+1.0) with score 1.0; R1, a word-less right crossing segment [S−1.5, S+0.3) with score 0.5; R2, a word-less right segment [S+0.5, S+3.0) with score 2.5. R2 and R1 are kept, and L is dropped: core 0 publishes R1 whole, the left side is cut at P = S − 1.5, and R2 stays in the right view.

  Each case is run first on the code before this change.
- **Passes when:**
  - On today's code, every case raises `MediaFailure` with reason `media_recognition_failed`, stage `windows` and diagnostic `seam_conflict`, with no `SPEECH_SEAM_CUT` and no row in the `Stage`.
  - After the change, every case converts. The published segments, with their text and Fraction times, equal the expected list written in the test before the run.
  - In (f) and (g), the word-less right segment is published whole by core 0, and the left part ends at or before its start.
  - In (h), exactly the segment with more context is published.
  - Every published text is a whole view segment or a run of its own words.
  - Intervals are half-open, monotonic, nonoverlapping and within the duration.
  - The `SPEECH_SEAM_CUT` counts match the case, with `cut_kept_whole` 0 in (c1), and 1 in (c2), (f), (g), (h), (i) and (j).
  - The test suite before this change passes unchanged, including the `reconcile` tests that expect `media_recognition_failed`.
- **Trace:** `SPEECH_SEAM_REREAD`, `SPEECH_SEAM_CUT` with its counts, then `SPEECH_CORE_READY` and `SPEECH_CHECKPOINT_COMMITTED` for core 0.

### AC-9 · What is not a reading disagreement still fails *[Amendment 1]*

- **Verified by:** run-level tests, the failing seam first:
  - (a) a decoded gap, as in `test_recovery_accepts_crossing_beyond_left_context_only_with_right_pcm`, with stand-in views that conflict at the window beside the gap, and the real `bridge_view`;
  - (b) a bridge read whose stand-in recognizer raises `media_recognition_failed` at stage `recognizer`;
  - (c) a bridge read that raises `media_timeout`.

  A door run of case (a) goes through `door_steps._speech_convert` with the fenced checkpoints of a real `DoorStore` (`door_checkpoints.py`).
  - Here the failing seam is not the first: a 75 s fixture decodes PCM over [0, 50) s and [60, 75) s. So cores 0 and 1 end at 50 s, and the stand-in views conflict at the seam between core 1 and the window beside the gap. That way core 0's row is committed before the failure.
  - The source is a real temporary invented file with its true digest, so `_media_identity` and `verified_source` run for real.
  - `check_model`, `use_gpu`, `tool_prefix`, `probe`, `Decode.blocks` and `recognize` are stood in.
  - The unit is then finished as the door finishes a failed unit (`door_store.finish`).
- **Passes when:**
  - (a) raises `MediaFailure` with stage `windows` and diagnostic `seam_geometry`.
  - (b) and (c) raise their own reason and stage.
  - None emits `SPEECH_SEAM_CUT` or leaves a row in the `Stage`.
  - In the door run, `speech_checkpoints` holds core 0's row before the failure. Then `MEDIA_BOUNDARY_FAILED stage=windows reason=media_recognition_failed error_class=seam_geometry` appears once, no note is stored, and `speech_checkpoints` holds zero rows after the finish.
- **Trace:** `MEDIA_BOUNDARY_FAILED` once, with the stage and class.

### AC-10 · A cut seam is durable and resumes to the same note *[Amendment 1]*

- **Verified by:** run-level tests with a stage store, as in the existing checkpoint test. Six runs:
  - a clean run that cuts the seam after core 0;
  - a resume from a prefix holding only core 0's row;
  - a resume from the same prefix where the stand-in now reconciles that seam;
  - a resume from rows with `"seam_cut": false` and with `"seam_cut": 1`, each with `row_sha256` recomputed so that only the key's value is wrong;
  - a resume from a row with `"seam_cut": true` for the last core;
  - a resume from a row made exactly as the code before this change makes it: a literal JSON row, or a row built by a copy of the earlier `make_row` kept in the test, never by the current `make_row` *[Amendment 2, R-4]*.
- **Passes when:**
  - The clean run's row for core 0 has `"seam_cut": true`.
  - The first resume restores with `seam_cuts=1` and recomputes the seam as a cut with `recovered=True`. It records no invalidation and returns segments and cut seams equal to the clean run's. The list has one item, not two.
  - The reconciling resume emits `SPEECH_CHECKPOINT_INVALIDATED reason=checkpoint_seam` once, then runs cleanly once and publishes.
  - The malformed rows and the last-core row invalidate as `checkpoint_row`.
  - The row made by the earlier code restores without invalidation.
- **Trace:** `SPEECH_CHECKPOINT_RESTORED seam_cuts=…`, `SPEECH_RESUME_CONTEXT`, `SPEECH_SEAM_CUT recovered=True`, or the single invalidation.

### AC-11 · The note marks each cut seam, and every reader still reads old and new notes *[Amendment 1]*

- **Verified by:** these steps:
  - build base notes from one fixed segment list with no cut, one cut and two cuts rounding to the same millisecond;
  - read each with `timeline.read_base` and `guide_wire.read_note`;
  - enrich each to guide version 5 with `build_enriched` and read it again;
  - run the describe-only `again` path of `guide.py`;
  - render a Harness note from the cut base, on the passes route's `render_note`;
  - validate the cut base with the host's `verifyNote` in its own test;
  - feed `build_base` a list that is empty, unsorted, out of range, not canonical (`'0:12:18.63'`) or not a list;
  - pass `MediaInfo` milliseconds through `_speech_convert`.
- **Passes when:**
  - The note without a cut is byte-identical to today's, and the golden speech notes pass unchanged.
  - Cut notes carry the key right after `timeline_sha256` in the block form above.
  - Their transcript rows, appendix, `transcript_sha256` and `timeline_sha256` are byte-identical to the no-cut note's.
  - All readers return the same segments.
  - The enriched note and the Harness note keep the key's items unchanged.
  - The host accepts the note.
  - Each bad list ends with `media_timeline_invalid`.
  - `_speech_convert` writes the labels the helper formats from the milliseconds.
- **Trace:** `SPEECH_TIMELINE_VALIDATED seam_cuts=…` for the built notes.

### AC-12 · The cut is recoverable from logs, through the host *[Amendment 1]*

- **Verified by:**
  - the module's trace-sample test, with the sample extended by `SPEECH_SEAM_CUT` and the three new keys;
  - the host's pipeline-process and vocabulary tests, relaying a `SPEECH_SEAM_CUT` line and a `SPEECH_RECOGNITION_COMPLETED` line carrying `seam_cuts`;
  - a reading of the AC-8 and AC-10 traces.
- **Passes when:**
  - The emitted keys equal the sample's.
  - The host keeps both lines with numeric values. Neither line is dropped.
  - `host_vocabulary.json` agrees with the host's lists.
  - Every trace event carries only enums, identifiers, counts and times. No segment text appears.
  - From the logs alone, a reader can name each cut seam's core and time and the published count.
- **Trace:** the events of part D.

### AC-13 · Recordings without an irreconcilable seam are unchanged *[Amendment 1]*

- **Verified by:** on the acceptance machine, with local Whisper and the text role off:
  - convert again the invented 61-minute meeting, the interview and the voice message of T-012;
  - rerun the AC-2 interruption scenario (`scenarios/check_watched_speech.py NEW_DIRECTORY SOURCE interrupt`) on the invented meeting from `scenarios/speech_fixtures.py`;
  - run the format matrix (`scenarios/check_speech_formats.py`);
  - compare with runs of the code before this change.
- **Passes when:**
  - `transcript_sha256`, `timeline_sha256` and the base note digests are identical, and every run reports `seam_cuts=0`.
  - AC-2 passes again as written. Earlier AC-2 evidence stays valid.
  - AC-1 stays open in T-011, as before: this amendment does not touch its scripted gate.
- **Trace:** `SPEECH_RECOGNITION_COMPLETED seam_cuts=0`, and the AC-2 trace.

### AC-14 · The owner's failed recording is published with its cut seam marked *[Amendment 1]*

**The route and the model.** Description of his recordings runs on the Harness describe route, in its passes mode, with the jobs `harness_generate` and `harness_review` on `deepseek/deepseek-v4.1-flash` through OpenRouter. That is DeepSeek V4.1 Flash, as his decision of 2026-12-09 and his earlier decision on transcripts name.

This was established from the deployed instance log of 2026-12-08 to 2026-12-09, read for block names and configuration fields only:
- `MODEL_JOB_CONFIGURED` names those two jobs on that model;
- `MODEL_JOB_NOT_CONFIGURED` names `summarize_speech` and `enrich_text`;
- `HARNESS_DIAGNOSTICS_MODE` is `owner_7d`, which needs the owner profile on a file of layer `owner`;
- `HARNESS_ROUTE_SELECTED` is `mode=passes`.

So `model_config.describe_routes` gives media `harness`, and the earlier speech guide could not run there. No described recording lies in that log window: the failed one is its only recording. So the route is inferred from the configuration, not observed on a recording. AC-14 confirms it by observation. On this route the published note has `enrich_format_version: 1`, and `transcript_sha256` is not in its header.

- **Verified by:** after the build and its tests:
  - send an explicit `again` to the recording that failed on 2026-12-09, in the deployed instance and through its running host, on the owner's word in his decision of that day.
  - Recognition is local Whisper.
  - Description runs on the route and model named above, and no other model receives the transcript.
  - The Verifier reads nothing but these, by a script that prints only them:
    - from the log, the block names and counts of that item's new units;
    - for the base note, the convert commit's log rather than the stored note, which description replaces:
      - `SPEECH_TIMELINE_VALIDATED`, giving `seam_cuts`, `segments` and `note_sha256`;
      - the `SPEECH_SEAM_CUT` `end_ms` values, from which the labels are rebuilt with the row-label format;
      - the convert unit's stored provenance, giving `note_sha256` and `transcript_sha256`;
    - from the described note: `speech_seam_cuts`, `enrich_format_version` and its digest.

  The transcript, the description and every other header value are not read.
- **Passes when:**
  - `convert.state=done` with one conversion commit.
  - `SPEECH_SEAM_CUT` appears at `core=29` with `end_ms=738630`. Every other cut is reported by count.
  - No `MEDIA_BOUNDARY_FAILED` appears.
  - The `SPEECH_CORE_READY` events cover the whole duration with no gap or overlap.
  - `seam_cuts` is the same on `SPEECH_RECOGNITION_COMPLETED` and on `SPEECH_TIMELINE_VALIDATED`, and equals the number of `SPEECH_SEAM_CUT` events with `recovered=False`. The rebuilt labels include `'0:12:18.630'`.
  - The provenance's `note_sha256` equals `SPEECH_TIMELINE_VALIDATED`'s.
  - The host accepts both results.
  - `HARNESS_ROUTE_SELECTED` shows the passes route, and the model requests name only Flash.
  - The described note's `speech_seam_cuts` equals the rebuilt labels, in order.
  - The convert provenance's `transcript_sha256` is unchanged after description.
  - The cost stays within the project's per-task limit, estimated before the run.
- **Trace:** `START_COMMITTED step=convert`, the re-reads, `SPEECH_SEAM_CUT`, `SPEECH_RECOGNITION_COMPLETED`, `RESULT_COMMITTED step=convert outcome=done`, the describe unit with `HARNESS_ROUTE_SELECTED`, and host acceptance.

**Why the live check uses the owner's recording.** The fixture generator speaks scripted phrases with the system voice and refuses overlapping phrases. The two views agree on such clean speech, and nothing in the generator makes a seam both views and the re-read disagree on. A conflict can be constructed honestly only at the level of native views, which AC-8 does. The owner's recording is the one known input that reaches the covered path. His decision of 2026-12-09 already gives his word for converting it again.

### Scope of change *[Amendment 1]*

**Where the build runs.** The build happens in the working copy only. Several files in scope already carry uncommitted changes of other work, in both trees:
- `speech/timeline.py` (a new `eligible_ranges`);
- `door_steps.py`;
- `apps/server/src/PipelineProcess.ts`, `PipelineProcess.test.ts` and `Pipeline.test.ts`;
- `tests/fixtures/host_vocabulary.json`;
- the module's `AGENTS.md` and `docs/architecture/MAP.md`.

The Implementer keeps those changes and only adds to them. As the module's `AGENTS.md` requires, the Orchestrator agrees the release of these files with that work's writer before the build.

**May change:**
- `src/memory_os/speech/windows.py`: a new seam-cut function (part B), with no change to `reconcile`, `reconcile_segments`, `join_aligned`, `join_with_quiet`, `reconcile_bridge`, `partition_join` or `quiet_halves`.
- `src/memory_os/speech/runtime.py`, these parts:
  - in `resolve`, the cut and its event;
  - `bridge_view`'s error class;
  - `make_row` and `stored_segments` with `seam_cut`;
  - the resume comparison;
  - the `seam_cuts` counts;
  - `MediaInfo` carrying the cut seams in milliseconds.
- `src/memory_os/speech/timeline.py`: a public clock-label helper, and `_metadata` and `build_base`, for the key and its validation.
- `src/memory_os/door_steps.py`: `_speech_convert` formats the cut seams, passes them to `build_base`, and adds `seam_cuts` to `SPEECH_TIMELINE_VALIDATED`.
- `apps/server/src/PipelineProcess.ts`: three counters. Its test, the vocabulary test's fixture, and a fixture note with the key in the host's speech tests. This is a host change, so the repository's review and check rules apply.
- `tests/fixtures/host_vocabulary.json` and `tests/fixtures/speech_v2/trace_events.txt`.
- New and extended tests under `tests/`, each file under 1,000 lines. A new file such as `tests/test_speech_seam_cut.py` is preferred to growing `test_speech_runtime.py`.
- `scenarios/speech_note_reader.py`, to validate the key offline.
- The scenario record of AC-13 and AC-14.
- The speech paragraph of `AGENTS.md` and `docs/architecture/MAP.md`: one sentence each.

**Must not change:**
- the partition, VAD, the re-read and its 7-second span;
- the recipe identity *[Amendment 2, B1, changes its window tag]*;
- the timeline grammar, its hashes and the timeline and guide versions;
- the host's header schema and `validateSpeechBody`;
- the Harness and guide writers;
- the search and graph modules;
- any failure reason other than the cases of part B.

### Open questions of this amendment

- **Answered by the Orchestrator's default, open to the owner's change (2026-12-09): where the mark shows.** It shows in the header key only, which fits the owner's decision: "marked in the log and in the note". A visible line in the transcript would need timeline version 2 across the host, this module's readers and the search and graph modules. If the owner chooses that, this amendment reopens.
- **Answered by the Orchestrator's default, open to the owner's change (2026-12-09): a ceiling.** There is none (part E), which fits the owner's decision: "the recording is published". If the owner names a share or a number of cut seams at which a recording should fail, part E and AC-8 gain that case.
- **Answered: task coverage.** T-011 lists AC-8 to AC-14 (2026-12-09).
- **Revised after reading 1 (2026-12-09).** Each finding is answered in the text:
  - **F1 (blocking):** word-less segments in part B, steps 2 to 5, with the restated bound, the named deviation, and AC-8 (f) to (h).
  - **F2:** run-level assertions, the failing seam first, and AC-9 through `_speech_convert`.
  - **F3:** AC-14 names the route and model and compares through provenance.
  - **F4:** status paragraph, T-011.
  - **F5:** where the build runs.
  - **F6:** the precondition.
  - **F7:** `getattr` and AC-8 (i).
  - **F8:** "Never reaches the cut".
  - **F9:** the last-core row.
  - **F10:** the recomputed `row_sha256`.
  - **F11:** AC-9 (a) uses a decoded gap.
  - **F12:** voiced spans of stand-in re-reads.
  - **F13:** who formats the label.
  - **F14:** the deviation paragraph.
  - **F15:** the resume cut adds no item.

  `cut_kept_whole` counts 0 or 1, not 0 to 2: two word-less segments that both cross the seam always overlap, so step 2 keeps one.
- **Revised after reading 2 (2026-12-09).** Answered:
  - **R2-1 (blocking):** step 2 takes the Verifier's confirmed wording word for word, and the chain is AC-8 (j).
  - **R2-2:** AC-8 (c) is split into (c1), with real bounds and the left dropped (`cut_kept_whole` 0), and (c2), the opposite case.
  - **R2-3:** AC-9 (a)'s door run has a 75 s fixture with a decoded gap, a committed row before the failure, and named stand-ins.
  - **R2-4:** AC-14 takes the base values from the convert commit's log and the provenance.
  - **R2-5:** steps 4 and 5 and the loss paragraph say "read by the other view".

## Amendment 2 · 2026-12-09 · accepted · A word-less segment is dropped only when little of it is lost

**Status.** Accepted 2026-12-09 after reading 3, B1 and N1 taken as stated. Written by the Architect after the code review of the Amendment 1 build (review finding R-3), as a draft read once by a Verifier.

**Why.** Amendment 1's step 2 drops the losing word-less segment whatever its length. In AC-8 (c2), that drops 24.5 s of the right view's reading, [25.4, 49.9) s, although the left view covered only 0.6 s of it. The owner accepted losing or repeating "a few words", not 24 s. A segment without word times cannot be cut by time. So when dropping it would lose much, this amendment keeps both readings and repeats a little speech instead.

### The rule

This replaces Amendment 1's step 2 and adds to steps 3 and 7. Steps 1 and 4 to 6 are unchanged.

**Step 2. Word-less conflicts.**
- Take the word-less candidates in R2-1's order: context score, largest first; ties to the left view, then to the earlier start.
- A candidate is kept if it overlaps no word-less candidate already kept.
- If it does overlap, measure its uncovered part: its interval minus the union of the intervals of the word-less candidates already kept.
  - An uncovered part of at most 2 s, the context width, drops the candidate.
  - A longer one keeps it as well.
  - The measure and the comparison use exact times, the recognized `Fraction` values, before any rounding: exactly 2 s drops, anything longer keeps.

**Step 2b. Kept readings do not overlap.**
- Take the kept word-less candidates in time order, by original start, left before right on a tie. Keep the running end E of those already placed.
- A candidate whose start is before E gets its start moved to E. Its text is unchanged.
- If its moved start, rounded to milliseconds, is not before its rounded end, it is dropped. Its whole interval then lies inside the union of the earlier kept segments', so its reading is covered.
- E becomes the larger of E and the candidate's end.

**Step 3, adjusted.** P and B are taken from the moved intervals.

**Step 7, adjusted.** A moved segment belongs to the core that holds its moved start, by line 33's ownership by start. A word-less left segment moved to start at or after S is published by the right core. A word-less right segment that still starts before S is published by the left core, as before.

The left clause cannot be reached while the context is 2 s. To be moved, a left segment needs a kept segment that starts no later than it and ends at or after S. Its uncovered part is then shorter than its end minus S, which is under 2 s, so step 2 has already dropped it. The clause stays as a defensive rule; no AC can exercise it.

**Guarantees.**
- Times stay half-open, ordered and nonempty after millisecond rounding.
  - Moves only make starts later, within the segment's own interval. The kept word-less segments then do not overlap.
  - Steps 4 and 5 place segments that have words around the cut points as before.
- No text is invented or rewritten. A moved segment keeps its recognized text whole. Over its first part, that text repeats speech the earlier segment also reads.
- Moves do not change coverage. The union of the kept intervals equals the union before the moves: each moved-away span is inside the union of the earlier kept segments, and a segment dropped as empty lies wholly inside it. So a segment step 2 dropped keeps the coverage it was measured against.

**The bound.** Per cut seam, speech that no published segment reads is limited to:
- (a) words one view places beyond a cut point where the other view publishes nothing at that time. These lie within the views' shared context, [S − 2, S + 2): left bounds end at most 2 s after S, and right bounds start at most 2 s before it.
- (b) at most 2 s of each word-less segment that step 2 drops.

Repetition is limited to:
- the moved-away spans, which lie in [S − 2, S + 2) because they are overlaps of a left and a right reading;
- single words two views place on opposite sides of a cut point.

**Checkpoints.** *[Revised after reading 3, B1.]* Amendment 1 is deployed, so prefixes staged under it exist, and a conversion running when this update lands leaves one.
- On resume only the seam after the last durable core is recomputed. Earlier rows are restored by `stored_segments`, which compares each row with `make_row` under the same recipe. A cut Amendment 1 made at an earlier seam would therefore be restored as it was made, its drop included, and the note would mix the two rules.
- So the recipe's window tag in `runtime.py` changes from `continuous-vad-dtw-seam-v5` to `continuous-vad-dtw-seam-v6`. The same input now gives a different output, which is what the recipe identity is for. Amendment 1's two reasons for keeping the recipe concerned reconciled seams; this change concerns cut ones.
- Every prefix staged before the update, with or without a cut, then fails `stored_segments` on its first row as `checkpoint_row`. The run invalidates it once, traces `SPEECH_CHECKPOINT_INVALIDATED reason=checkpoint_row`, and restarts cleanly (`runtime.py` 385–390). The cost is one clean re-run of each such conversion.

**Finished notes.** The update does not change a note finished under Amendment 1. The pipeline does not re-run finished notes, and the recipe concerns only staged prefixes. A recording finished under Amendment 1, the owner's included, keeps Amendment 1's cuts until an explicit `again` runs it under Amendment 2. AC-14's addition can be met only by such a run. Whether to run it, and whether the owner's consent for this recording (transcript to DeepSeek V4.1 Flash) covers a second re-run, is for the Orchestrator to settle with the owner.

### The log

`SPEECH_SEAM_CUT` gains two fields, both integer milliseconds:
- `suppressed_ms`: the length of the union of the intervals of the segments steps 2, 2b, 4 and 5 drop, and of the parts cut away from split segments, minus what published segments cover. Overlapping lost spans count once: in (c1) the union is 1800, where a per-segment sum would be 2900.
  - A whole or moved segment covers its original interval, because its text reads all of it.
  - A split part covers its part's interval.
  - The figure is an upper estimate, since it counts pauses inside a segment's interval.
- `repeated_ms`: the sum, over the moved segments, of the moved start minus the original start.
- Both are computed on exact times and rounded to milliseconds once, by the module's `ms` helper, when logged.

Both keys join the host's counters in `apps/server/src/PipelineProcess.ts` and `tests/fixtures/host_vocabulary.json` together, and the shared trace sample. As before, no text enters the log.

### Corrections made in place by this amendment

- **R-1:** the "What can be lost or repeated" paragraph of Amendment 1.
- **R-2:** the text of AC-8 (c2).
- **R-4:** AC-10's row made before the change.

Each is marked where it stands.

### Acceptance criteria *[Amendment 2]*

**AC-8 changes.** Every case also asserts `suppressed_ms` and `repeated_ms`, with values written in the test before the run. The cases, in the build's test fixture (left bounds (0, 27), right bounds (23, 50), S = 25):
- **(c2) revised.** L [23.5, 26) is kept whole. The word-less right segment [25.4, 49.9) has 23.9 s uncovered, so it is kept, with its start moved to 26. The right segment with words, [24, 25.2), ends before B = 26 and is dropped.
  - Published: [23.5, 26) "Open the hatch" by core 0, and [26, 49.9) "Close the valve now" by the right core.
  - Counts: `cut_split` 0, `cut_kept_whole` 1, `suppressed` 1, `suppressed_ms` 0, `repeated_ms` 600.
- **(c1) and the site case `site_crossing_overlaps_owned`.** Unchanged texts and times. They now show their loss in the log: `suppressed_ms` 1800 and 2500.
- **New (k), a long word-less right crossing segment repeated, not dropped.**
  - Built with `tail=False`. With the fixture's later line, the plain [35, 37) lies inside [24, 45) and is dropped, which would give `suppressed` 1.
  - Left: word-less [23.5, 26). Right: word-less [24, 45). Both scores are 1, so the tie goes to the left.
  - The right segment has 19 s uncovered, so it is kept, with its start moved to 26.
  - Published: [23.5, 26) by core 0, and [26, 45) by the right core.
  - Counts: `cut_kept_whole` 1, `suppressed` 0, `suppressed_ms` 0, `repeated_ms` 2000.
- **New (l), the empty-after-move case.**
  - Left: word-less [21.5, 26), score 1. Right: word-less [24.2, 25.5), score 1.2, so it is kept first.
  - The left segment has 3.2 s uncovered, so it is kept as well.
  - In time order the right segment's start moves to 26, past its end, so it is dropped.
  - Published: [21.5, 26) by core 0.
  - Counts: `cut_kept_whole` 1, `suppressed` 1, `suppressed_ms` 0, `repeated_ms` 0.
- **New (m), the threshold.**
  - Left: word-less [23, 26), score 1. Right: word-less [25, 28), score 2, kept first.
  - The left segment has exactly 2.0 s uncovered, so it is dropped.
  - Counts: `suppressed` 1, `suppressed_ms` 2000.
  - The Amendment 1 build publishes the same rows with the same counts. Its fail-before is only the missing `suppressed_ms`, so (m′) carries the behavioural evidence.
- **New (m′), the threshold's other side.**
  - Left: word-less [22.9, 26), score 1. Right: word-less [25, 28), score 2, kept first.
  - The left segment has 2.1 s uncovered, so it is kept as well. In time order the right segment's start moves to 26.
  - Published: [22.9, 26) by core 0, and [26, 28) by the right core.
  - Counts: `cut_kept_whole` 1, `suppressed` 0, `suppressed_ms` 0, `repeated_ms` 1000.
  - The Amendment 1 build drops the left segment.
- **New (n), P from a moved right start.** Built with `tail=False`.
  - Left: word-less [23, 24.5), score 2.5, and a segment with words, "Hold fast", [24.6, 25.8), words at 24.6 and 25.2. Right: word-less [24, 28), score 1.
  - The left word-less segment is kept first. The right one has 3.5 s uncovered, so it is kept as well, with its start moved to 24.5. It still starts before S, so core 0 publishes it, and P = 24.5.
  - The left segment with words starts at or after P, so step 4 drops it. Its interval lies inside the right segment's original [24, 28), so nothing is lost.
  - Published: [23, 24.5) and [24.5, 28) by core 0; nothing by the right core before 28.
  - Counts: `cut_split` 0, `cut_kept_whole` 1, `suppressed` 1, `suppressed_ms` 0, `repeated_ms` 500.
  - The Amendment 1 build drops the right segment and, with P = S, keeps "Hold" over [24.6, 25).
- **Unchanged expected results.** (h1) to (h3), (j) and the other site cases give the same output under the new step 2: each dropped segment there has at most 1.5 s uncovered. (k), (l), (m′), (n) and the revised (c2) fail on the Amendment 1 build. That is their "fails before" evidence.

**AC-10 change (R-4).** The pre-change row is a literal JSON row, or a row built by a copy of the earlier `make_row` kept in the test. It is made with the recipe the run uses, because it checks the row's format, not the recipe.

**AC-10 new case (B1), a prefix staged under the old recipe.**
- **Verified by:** a run through `runtime.transcribe` with the seam-cut stand-ins, so that the recipe is computed from the constant in `runtime.py` *[corrected after the confirmation of reading 5: the door adds only the epoch-keyed load, fencing and delete, which have their own tests]*. The test first asserts that its copy of the recipe with the `-v6` tag equals the recipe the run committed. The stage store holds a valid row for core 0, with `"seam_cut": true`, whose recipe is computed exactly as the run computes it but with the window tag `continuous-vad-dtw-seam-v5`.
- **Passes when:**
  - the run emits `SPEECH_CHECKPOINT_INVALIDATED reason=checkpoint_row` once;
  - it then runs cleanly once and publishes;
  - the rows it commits carry the recipe with the `-v6` tag.
- **Fails before:** on the Amendment 1 build the test fails at its first assertion, because the committed recipe carries `-v5`; that tag is the change itself *[corrected by Amendment 4, from the review of build 23, R-4; it read "the same row restores without invalidation"]*.

**AC-12 change.** The trace sample and the host's process and vocabulary tests carry `suppressed_ms` and `repeated_ms`, and the host keeps the line.

**AC-14 addition.** *[Revised after reading 3, B1.]* The owner's recording is run again with `again` under Amendment 2. The log of that run reports `suppressed_ms` and `repeated_ms` for every cut seam, and the Orchestrator tells the owner both figures. A run under Amendment 1 stays Amendment 1's evidence and does not meet this addition.
- With the figures, the owner is told one property of a moved segment (N5): when little of it is left after the move, it still carries its whole text, for example [26, 26.01) with 1.8 s of speech. That is within the repetition bound. A reader of the note sees the timestamp, not the length.

### Scope of change *[Amendment 2]*

The build is again in the working copy, over the Amendment 1 build and other work's uncommitted changes, which the Implementer keeps.

**May change:**
- `src/memory_os/speech/windows.py`: `cut_seam` (step 2, step 2b and the two measures) and its `Cut` result;
- `src/memory_os/speech/runtime.py`: the two fields on `SPEECH_SEAM_CUT`, and the recipe's window tag, `continuous-vad-dtw-seam-v5` to `continuous-vad-dtw-seam-v6`, that one constant only (B1);
- `apps/server/src/PipelineProcess.ts` and its test;
- `tests/fixtures/host_vocabulary.json`;
- `tests/fixtures/speech_v2/trace_events.txt`;
- `tests/test_speech_seam_cut.py`, and the run-level test file of AC-10 for its new case.

**Must not change:** everything else of Amendment 1, including:
- the header mark;
- the checkpoint rows' format, and every field of the recipe other than its window tag;
- `timeline.py` and `door_steps.py`.

### Open questions of this amendment

- [non-blocking] **For the Orchestrator:** the erratum of R-2 is also noted in T-011's work log when this amendment is accepted.
- [non-blocking] **For the Orchestrator, with the owner:** whether the owner's recording is run again under Amendment 2, and whether his consent for it covers a second re-run (B1).
- **Revised after reading 3 (2026-12-09).** Answered:
  - **B1 (blocking):** the checkpoints paragraph, the recipe's window tag to `-v6`, the scope, AC-10's new case, finished notes and AC-14's run.
  - **N1:** `suppressed_ms` is the length of a union; the 2 s threshold compares exact times; both figures are rounded once when logged.
  - **N2:** Amendment 1's lines on step 2, steps 4 and 5, the invariants, `cut_kept_whole` and `suppressed`, each marked.
  - **N3:** (m′), (k) with `tail=False`, and (n) for P from a moved start. The values of (n) are the Architect's, not run through the Verifier's model; the test written before the run checks them.
  - **N4:** step 7's left clause is unreachable at a 2 s context.
  - **N5:** in AC-14's addition.
  - The "inside the earlier segment" wording now reads "inside the union of the earlier kept segments".

## Amendment 3 · 2026-12-09 · accepted · A native segment with an empty or inverted interval does not fail the recording

**Status.** Accepted 2026-12-09 after reading 4, with B1 and N1–N5 taken, on the condition that the extension added after the second live failure (at the end of this amendment) gets a reading of its delta. Reading 5 read it; the extension is accepted 2026-12-09 after the reading's fuzz confirmed B1 on the built code (READING-5-confirm). Written by the Architect after the live run of the owner's recording under Amendment 1. Amendments 1 and 2 stand as accepted; this amendment changes none of their rules, except as its extension marks.

**Why.** The live run cut two seams, so Amendment 1 works there. 77 more cores were committed. Then the recording failed with `MEDIA_BOUNDARY_FAILED stage=recognizer reason=media_recognition_failed error_class=native_segment`. That is the shape check in `recognizer.py` 131–135.
- SPEC-012's step 2 refuses a segment that fails `0 <= start < end`, "including a segment that step 3 would drop".
- So one native segment with an empty or inverted interval, or with a start below 0, fails a 71-minute recording.
- The log cannot say which check failed, but the cause is established *[revised after reading 4, N2]*. The child always sends the right types, and its worded groups always satisfy `0 <= start < end` (`child.py` 39, 58, 59–64). So the only reachable cause is a raw word-less native segment, passed through by `child.py` 41 or 62, with `t1 <= t0` or `t0 < 0`. Which of the two it was, the log cannot say; `check` and the counts below will show it in future.

This amendment changes SPEC-012's step 2. It is written here, beside the seam work it unblocks, so that SPEC-012 and T-014 stay closed. SPEC-012's step 2 carries a pointer here *[after reading 4, N4]*.

### The rule

It applies to every request to the recognizer, core reads and bridge re-reads alike. Times are integer centiseconds from the start of the PCM sent, as in SPEC-012. SPEC-012's steps run in this order, with step 2 narrowed and steps 2a to 2c added:

2. **Every segment, shape only.** A segment that is not `[int, int, str, list]` is refused as `native_segment`, as today, even when a later step would drop it. `bool` is not `int`, as today. The time order is no longer part of this step.
   - 2a. **Empty or inverted interval.** A segment with `end <= start` is dropped without further checks. It counts in `degenerate_dropped`.
   - 2b. **Wholly before the audio.** A segment with `start < end <= 0` is dropped without further checks. It counts in `dropped_before_start`.
   - 2c. **Starting before the audio.** A segment with `start < 0 < end` gets start 0. It counts in `clipped_starts`. This mirrors step 4's clip at the audio end: 0 is the start of the PCM sent, a real bound, not an invented time.
3. **Drop after the end, and steps 4 to 6.** These run on what is left, unchanged. A segment caught by 2a or 2b is counted there and not again in `dropped_after_end`.

For every segment dropped by 2a or 2b, `dropped_chars` adds the length in characters of its text after whitespace normalisation, `" ".join(text.split())`. A segment with empty text adds 0. Like step 3's drop, these drops skip the text and word checks of step 5: a dropped segment may carry control characters or a malformed word item without failing the recording.

**What still fails as `native_segment`:** a segment that is not a list, has other than 4 items, or whose items have the wrong types. A reply that is not a list, or holds more than 10,000 segments, still fails as `native_segments`. `native_text` and `native_alignment` are unchanged for kept segments.

**Why drop and not merge.** Two ways were weighed for a dropped segment that has text.
- **Merge its text into the neighbouring segment of the same reply.** Rejected for three reasons.
  - Its text has no time, so putting it before or after a neighbour's text is a guess at its place.
  - A neighbour with word times would then fail step 6, because its words would no longer spell its text, and it would lose its anchors. A word-less segment is exactly what makes a seam costly (Amendment 2).
  - The segment may be the only one in the reply, with no neighbour to take it.
- **Drop it and count its characters (chosen).**
  - No time is invented and no other segment changes.
  - The loss is bounded by the dropped segment's own text, which the model placed at no length of audio, or before the audio sent.
  - The log shows how often it happened and how many characters it lost.

There is no ceiling, as in Amendment 1's part E: the recording is published.

### The log

**Counts.** `degenerate_dropped`, `dropped_before_start`, `clipped_starts` and `dropped_chars` join `recognizer.COUNTS`. So they are summed over every request, re-reads included, through `tally`, and written on `SPEECH_RECOGNITION_COMPLETED` beside `clipped_ends`, `dropped_after_end` and `alignments_dropped`. As for those, cores restored from a prefix are not recognized again and add nothing. No text enters the log.

**Which check failed.** Yes, the log carries it. `MediaFailure` gains an optional `check`, and `door_steps.py`'s `MEDIA_BOUNDARY_FAILED` writes `check=<value>` only when the failure has one, so every other failure line is unchanged.
- For `native_segment`, `check` names the first failing test, in this order: `item_type` (not a list), `item_arity` (not 4 items), `start_type`, `end_type`, `text_type`, `words_type`.
- The failing request is the core after the last `SPEECH_CORE_READY`, the seam of the last `SPEECH_SEAM_REREAD`, or the resume recompute after `SPEECH_RESUME_CONTEXT` (`runtime.py` 307–310), as today *[revised after reading 4, N5]*.
- After this amendment no time check is left to report. Had `check` existed, today's failure would have read `check=interval` or `check=start_below_zero`.
- `check` is already a code field of the host (`host_vocabulary.json`, the `codes` set of `PipelineProcess.ts`), so it needs no host change.

**Relay.** The four counters are added to the counter allowlist of `apps/server/src/PipelineProcess.ts` and to `tests/fixtures/host_vocabulary.json` as `counter`. The `SPEECH_RECOGNITION_COMPLETED` line of `tests/fixtures/speech_v2/trace_events.txt` carries them. Without this the host drops the whole line.

### Seam cut, checkpoints and the recipe

**Seam cut.** A dropped segment never enters a view, so reconciliation, the re-read and the cut never see it. A clipped segment enters with start 0 of the PCM sent: the active span's start for a core read (`runtime.py` 165–174), S − 7 s for a re-read (`bridge_view`) *[revised after reading 4, N1]*. It is an ordinary word-less segment starting at a real bound. Amendments 1 and 2 are unchanged.

**Checkpoints.** The rule changes the output only for replies the old rule refused, and such a refusal ended the conversion. So:
- no committed row was made from a core whose reply had such a segment;
- a resume recomputes the resume seam's re-read from the same audio, so its comparison is unaffected.

**Recipe.** The rule needs no recipe tag of its own: for every input that ever produced a staged row, it gives the same output.
- If it is built together with Amendment 2, Amendment 2's `continuous-vad-dtw-seam-v6` serves both.
- If it is built later, the tag stays `-v6`. There is no `-v7`.

**The owner's recording.** *[Revised after reading 4, N3.]* Its failed run left nothing staged: `door_store.finish` clears an epoch's staging on every outcome, and `again` starts a new epoch and deletes the item's staging in any case. So `-v6` plays no part for this recording; it matters only for a prefix staged in the same epoch, as in AC-10's new case.

### Acceptance criteria *[Amendment 3]*

### AC-15 · A native segment with an empty, inverted or negative interval is dropped or clipped and counted, and a malformed one still fails with its check *[Amendment 3]*

- **Verified by:** tests in `tests/test_speech_recognizer_reply.py` with stub replies, through `direct` (one `Recognition.recognize` call) and through `convert` (a door-level run with the existing stand-ins). Expected values are written in the test before the run. The cases:
  - (a) `[[0, 100, " a", []], [500, 500, " b", []]]`: published [0, 1) "a". `degenerate_dropped` 1, `dropped_chars` 1.
  - (b) `[600, 500, " hello there", []]`: dropped. `degenerate_dropped` 1, `dropped_chars` 11.
  - (c) `[500, 500, "  ", []]`: dropped. `degenerate_dropped` 1, `dropped_chars` 0.
  - (d) `[-1, 5, " a", []]`: published [0, 0.05) "a". `clipped_starts` 1.
  - (e) `[-10, 0, " a", []]` and `[-10, -2, " a", []]`: dropped. `dropped_before_start` 1 each, `dropped_chars` 1 each.
  - (f) `[3000, 3000, " a", []]` and `[3000, 2000, " a", []]` on 10 s of audio: counted in `degenerate_dropped`, not in `dropped_after_end`.
  - (g) `[500, 500, "a\x00b", [[0, 5]]]`: dropped without a `native_text` or `native_alignment` refusal. `degenerate_dropped` 1, `dropped_chars` 3.
  - (h) Still refused as `native_segment`, with their checks: `"seg"` `item_type`; `[1]`, `["x"]`, `[0, 1, " a"]` and `[0, 1, " a", [], 1]` `item_arity`; `[True, 5, " a", []]` `start_type`; `[0, 5.0, " a", []]` `end_type`; `[0, 5, 1, []]` `text_type`; `[0, 5, " a", {}]` `words_type`.
  - (i) Through `convert`, 60 s: call 0's reply is (a)'s. The run publishes a note, emits no `MEDIA_BOUNDARY_FAILED`, and `SPEECH_RECOGNITION_COMPLETED` has `degenerate_dropped=1` and `dropped_chars=1`.
  - (j) Through `convert`: a refused reply from (h) ends the run as `native_segment`, with `check=` its value on `MEDIA_BOUNDARY_FAILED` and no staged row.
  - (k) Through `convert`, with a seam re-read: a degenerate segment in the re-read's reply is dropped and counted. The counts sum over the core reads and the re-read, as in the existing test of sums.
- **Passes when:** each case gives exactly its written rows, counts and failure.
  - The existing `REFUSED["native_segment"]` entries `[-1, 5, …]`, `[5, 5, …]`, `[6, 5, …]`, `[3000, 3000, …]` and `[3000, 2000, …]` move to the accepted cases above.
  - `test_a_malformed_segment_after_a_good_one_is_refused_too` takes a segment that is still malformed, such as `[0, 5.0, " a", []]`, and also asserts its `check`.
  - Every other existing case of the file is unchanged.
- **Fails before:** on today's build, (a) to (g), (i) and (k) end `media_recognition_failed` with `native_segment`. That is the same failure as the owner's live run, and its evidence is the current `REFUSED` table. (h) and (j) fail only for the missing `check`.
- **Trace:** `SPEECH_RECOGNITION_COMPLETED degenerate_dropped=… dropped_before_start=… clipped_starts=… dropped_chars=…`, or `MEDIA_BOUNDARY_FAILED error_class=native_segment check=…`.

### AC-16 · The host relays the new counts *[Amendment 3]*

- **Verified by:** the host's process test and the vocabulary test (`PipelineVocabulary.test.ts`) over the extended `trace_events.txt` sample, as in AC-12, and the Python test `tests/test_speech_trace_sample.py`, which adds the event to its `EVENTS` and drives a scripted refusal that emits it with `check`. The sample's `SPEECH_RECOGNITION_COMPLETED` line gains the four counters, and the sample gains one `MEDIA_BOUNDARY_FAILED` line with `error_class=native_segment check=start_type`.
- **Passes when:** the host keeps the `SPEECH_RECOGNITION_COMPLETED` line with the four counters, and keeps a `MEDIA_BOUNDARY_FAILED` line with `check`.

**AC-14, extended.** The owner's recording, run again with `again` under Amendments 2 and 3, publishes. Its `SPEECH_RECOGNITION_COMPLETED` reports the four counts, and the Orchestrator tells the owner `dropped_chars` with Amendment 2's two figures. Whether to run it, and whether the owner's consent covers it, is for the Orchestrator to settle with the owner, as in Amendment 2.

### Scope of change *[Amendment 3]*

The build is in the working copy, over Amendments 1 and 2 and other work's uncommitted changes, which the Implementer keeps.

**May change:**
- `src/memory_os/speech/recognizer.py`: `COUNTS`, and the segment checks of `Recognition.recognize` (steps 2 to 2c and the `check` value);
- `src/memory_os/speech/probe_decode.py`: `MediaFailure` gains an optional `check`, defaulting to none;
- `src/memory_os/door_steps.py`: `MEDIA_BOUNDARY_FAILED` of the speech convert writes `check` when present, and only that;
- `apps/server/src/PipelineProcess.ts` and its test;
- `tests/fixtures/host_vocabulary.json`;
- `tests/fixtures/speech_v2/trace_events.txt` and `tests/test_speech_trace_sample.py`, limited to: the four counters on the `SPEECH_RECOGNITION_COMPLETED` line; the new `MEDIA_BOUNDARY_FAILED` line with `check`, its keys and its entry in `EVENTS`; and a scripted refusal that emits it *[added after reading 4, B1]*;
- `tests/test_speech_recognizer_reply.py`.

**Must not change:**
- the child (`child.py`) and the reply it sends;
- SPEC-012's steps 1 and 3 to 6;
- `windows.py`, the seam cut and Amendments 1 and 2;
- the checkpoint rows and the recipe beyond Amendment 2's `-v6`;
- the timeline, the note and the header.

### Open questions of this amendment

- **Answered after reading 4:** SPEC-012's step 2 carries a pointer to this amendment.
- [non-blocking] **For the owner, by default none:** a ceiling on `dropped_chars` per recording at which it should fail. Reading 4 found no ceiling acceptable as the default: zero-length native segments often carry text Whisper produced with no audio behind it.
- **Revised after reading 4 (2026-12-09).** Answered:
  - **B1 (blocking):** the scope names `tests/test_speech_trace_sample.py`, limited to the new event, its keys and a scripted refusal; AC-16 says so.
  - **N1:** where a clipped segment starts.
  - **N2:** the cause is stated as established.
  - **N3:** the owner's recording has nothing staged; `-v6` plays no part there.
  - **N4:** T-011 lists AC-15 to AC-17 and the R-2 erratum; SPEC-012's step 2 points here.
  - **N5:** the resume recompute as a failing site; the ceiling remark.

### Extension · added after the second live failure (2026-12-09) · accepted 2026-12-09 after the reading's fuzz confirmed B1 on the built code (READING-5-confirm)

**Why.** A second recording of the owner's, 47 s long, failed with `MEDIA_BOUNDARY_FAILED stage=assembly reason=media_recognition_failed error_class=segment_order` before any `SPEECH_CORE_READY`. So the commit of the first core failed in `Accumulator.add` (`runtime.py` 90–96). That check fires in two cases, and the log does not say which:
- `start < self.end`: a segment overlaps the one published before it;
- `ms(start) >= ms(end)`: a segment is empty after rounding to milliseconds.

Two sources can produce such a segment inside one view:
- The child's word-less fallback (`child.py` 41 and 62) passes raw native times through. Nothing then keeps one segment from overlapping the next in the same reply.
- A clip at the end of the PCM sent (SPEC-012 step 4) can leave less than a millisecond, because that end is a sample time and the start a centisecond time.

A third source lies in the seam code itself *[added after reading 5, B1]*. `reconcile_segments` can replace a left segment with the right view's reading of it (`windows.py` 371–375). Its neighbour check (377–388) tests that reading only against right-view candidates, never against the other owned left segments, so it can start before an owned left segment ends. Reading 5 reproduced this from two ordered views; its fuzz hit it 4 times in 11,969 seams that `reconcile` resolved. The 47 s log (no `SPEECH_SEAM_REREAD`, failure at core 0's commit) fits a self-overlap and this case equally well, and cannot tell them apart.

Amendment 1's precondition, "within one view, the segments do not overlap one another" (part B), was an assumption. This extension makes it a guarantee, and makes every seam resolution check its own output, so that one malformed segment never fails a recording.

**The rule: each view is put in order before anything reads it.** A view's own segments are normalised after the reply rule (SPEC-012 and steps 2a–2c above) and after the VAD filter, and before the `View` is built. In order:
1. **Sort** by start. The sort is stable, so equal starts keep the reply's order.
2. **Trim an overlap.** Keep the running end E of the segments kept so far. A segment that starts before E gets its start moved to E. This is the same move as Amendment 2's step 2b, now within one view.
   - Its text stays whole.
   - A moved segment keeps its word times when every word lies at or after its new start *[revised after reading 5, N5]*. If any word lies before the new start, the segment loses all its word times, since a word outside its interval would break the words' rule (SPEC-012 step 6). It becomes word-less and counts in `alignments_dropped`, the count of segments whose word items were discarded.
   - It counts in `self_overlap_trimmed`. `self_overlap_ms` adds the part of its original interval that lay before E, in integer milliseconds: `ms(min(E, end)) − ms(start)`. The rounding happens here, per moved segment, so the count is an integer when logged *[revised after reading 5, N4]*.
3. **Drop an empty segment.** After any move, a segment with `ms(start) >= ms(end)` is dropped. A segment wholly inside the previous one is dropped here too.
   - It counts in `subms_dropped`.
   - `subms_chars` adds the length of its text after whitespace normalisation.
4. **Advance.** E becomes the larger of E and the end of each kept segment. A dropped segment does not move E.

**What this guarantees.** Every view's segments are ordered by start and nonoverlapping in exact time, and each has `ms(start) < ms(end)`. Exact non-overlap also holds after rounding, because `ms` never decreases. No text is invented, and no start moves earlier.

*[Added after reading 5, N3.]* A move can carry a segment's start to S or past it.
- A left-view segment moved there lies in the left view's trailing context and is never published from the left; only the right view's reading covers that time.
- A right-view segment moved from before S to S or later becomes right-owned, by line 33's ownership by start.
- The text lost this way lies within [S, S + 2), the left view's trailing context. It is not counted separately.

**Where it sits.** One pure function in `windows.py`, `order_view(segments, counts)`, is called in `runtime.py` at both places that build a view from a reply:
- `recognize`, for core reads. Through `recognize` it also covers the resume recompute (`resume_fresh`, `runtime.py` 308).
- `bridge_view`, for re-reads.

So everything that reads a view sees ordered segments, nonempty after rounding:
- `reconcile`, `reconcile_segments`, `join_aligned`;
- `reconcile_bridge`, `join_with_quiet`;
- `context_score` and `split_aligned`;
- the seam cut of Amendments 1 and 2.

A segment that was moved has no words, so `split_aligned` never splits it, and the cut keeps it whole. Amendment 1's precondition paragraph is marked in place as now guaranteed.

**The guard stays.** `Accumulator.add` keeps both checks as a last guard on what the seam code publishes. Its failure gains the `check` of Amendment 3:
- `check=overlap` when `start < self.end`;
- `check=zero_ms` when `ms(start) >= ms(end)`.

Overlap is tested first. Its `from_prefix` path, `InvalidPrefix("checkpoint_segments")`, is unchanged. The next such failure is then diagnosable from the log alone.

**Every seam resolution checks its own output** *[added after reading 5, B1]*. One pure function in `windows.py`, `check_resolution(owned, following, seam)`, raises `MediaFailure("media_recognition_failed", "windows", "seam_conflict")` when either of these holds:
- the owned segments, sorted, overlap one another, or one has `ms(start) >= ms(end)`;
- a following segment that starts at or after S starts before the last owned end, overlaps another such segment, or has `ms(start) >= ms(end)`.

It is called at two places, each before `right.segments` is replaced, so `right` stays untouched for the next path:
- at the end of `reconcile_segments`, before line 404;
- in `partition_join`, before it sets `right.segments`. This covers both `reconcile`'s fallback through `join_aligned` and `reconcile_bridge`, whose result `partition_join` returns.

A seam this check refuses goes on as any `seam_conflict` does:
- from `reconcile`, to the re-read;
- from `reconcile_bridge`, to the cut of Amendments 1 and 2, whose output is ordered by construction;
- at the resume seam, to `InvalidPrefix("checkpoint_seam")` and one clean run, as today.

The check changes only inputs that failed before, because their overlap reached the `Accumulator`. So it needs no recipe tag. Reading 5's fuzz, with this check after `reconcile` and after `reconcile_bridge`, fired the guard in 0 of 40,000 seams.

**The log.** `self_overlap_trimmed`, `self_overlap_ms`, `subms_dropped` and `subms_chars` join the run's counts (`runtime.py` 216–217), so they appear on `SPEECH_RECOGNITION_COMPLETED`. They are summed over core reads, re-reads and the resume recompute. `self_overlap_ms` is rounded per trimmed segment, in `order_view`, as step 2 says, so the count is an integer; it can differ from an exact sum by at most 1 ms per trimmed segment *[corrected after the confirmation of reading 5]*. No text enters the log.

**Relay.** The four keys join the counter allowlist of `apps/server/src/PipelineProcess.ts` and `tests/fixtures/host_vocabulary.json` as `counter`. They also join the `SPEECH_RECOGNITION_COMPLETED` line of `tests/fixtures/speech_v2/trace_events.txt`.

**Checkpoints and the recipe.** Unlike steps 2a–2c, this changes the output of some inputs that succeeded before. For example, a view whose self-overlap lay in its context, or was settled by reconciliation, now reconciles over trimmed segments. So it needs a recipe tag change:
- If it lands in the same build as Amendment 2, that build's `continuous-vad-dtw-seam-v6` serves both.
- If Amendment 2's `-v6` is already deployed when it lands, the tag becomes `continuous-vad-dtw-seam-v7`.

As reading 4 established, the tag matters only for a prefix staged in the same epoch. `finish` clears an epoch's staging on every outcome, and `again` deletes it, so neither of the owner's failed recordings has anything staged.

### AC-17 · A view is put in order before any seam work, and the assembly guard names its check *[Amendment 3, extension]*

- **Verified by:** run-level tests in a new file, `tests/test_speech_view_order.py`, under 1,000 lines. They reuse the stand-ins of `tests/test_speech_recognizer_reply.py`'s `convert`, with one change: the child's `recognize` returns crafted segments, a `Replies` with exact `Fraction` times and `AlignedSegment` word times where named, in place of a parsed reply. So each view is stubbed, and the run goes through `run`. Expected values are written in the test before the run. Times are in seconds.
  - (a) **Self-overlap, one core, 20 s.** Word-less [0, 5) "a" and [3, 8) "b". Published: [0, 5) "a" and [5, 8) "b". `self_overlap_trimmed` 1, `self_overlap_ms` 2000.
  - (b) **Wholly inside, 20 s.** Word-less [0, 8) "a" and [3, 5) "b". "b" moves to 8, which is past its end, so it is dropped. Published: [0, 8) "a". `self_overlap_trimmed` 1, `self_overlap_ms` 2000, `subms_dropped` 1, `subms_chars` 1.
  - (c) **Sub-millisecond, 20 s.** Word-less [0, 5) "a" and [10, 10 + 1/4000) "b". `ms` gives 10000 for both ends, so "b" is dropped. Published: [0, 5) "a". `subms_dropped` 1, `subms_chars` 1, `self_overlap_trimmed` 0.
  - (d) **A worded segment moved, 20 s.** Word-less [0, 5) "a", then [4, 7) "b c" with word times 4 " b" and 6 " c". Word " b" lies before the new start 5. Published: [0, 5) "a" and [5, 7) "b c", word-less. `self_overlap_trimmed` 1, `self_overlap_ms` 1000, `alignments_dropped` 1.
  - (d′) **A worded segment moved, anchors kept, 20 s.** Word-less [0, 5) "a", then [4.5, 7) "b c" with word times 5 " b" and 6 " c". Both words lie at or after the new start 5. Published: [0, 5) "a" and [5, 7) "b c" with its word times. `self_overlap_trimmed` 1, `self_overlap_ms` 500, `alignments_dropped` 0. On today's build it fails with `segment_order`.
  - (e) **Two cores, 47 s, the shape of the second live failure.** Core 0's view holds (a)'s pair inside its core, and nothing else near the seam, so the seam reconciles. The run publishes, and `SPEECH_CORE_READY` for core 0 has 2 segments.
  - (e′) **Two cores, 50 s, the cross-view overlap of reading 5 (B1).** The test first asserts S = 25 s, core 0's bounds (0, 27) and core 1's bounds (23, 50). All segments are word-less.
    - Call 0, core 0: [22, 24.75) "one" and [24.75, 25.6) "beta". Call 1, core 1: [24.7, 24.78) "beta" and [26, 28) "two". Call 2, the re-read: no segments.
    - `reconcile_segments` swaps in the right "beta" (score 1.7 against 1.4), which overlaps "one", so `check_resolution` raises `seam_conflict`. The `join_aligned` fallback finds no words. The re-read follows (`SPEECH_SEAM_REREAD segments=0`). `reconcile_bridge` finds no quiet gap in the all-voiced stub and raises. The seam is cut.
    - The cut: the three candidates are word-less and none overlap one another, so all are kept and none moves. P = 25, B = 25.6. The right "beta" [24.7, 24.78) ends before S, so it is not a candidate; it stays context and is not counted as suppressed *[corrected after the confirmation of reading 5]*.
    - Published: core 0 [22, 24.75) "one" and [24.75, 25.6) "beta"; core 1 [26, 28) "two".
    - `SPEECH_SEAM_CUT core=0 end_ms=25000 segments=2 cut_split=0 cut_kept_whole=1 suppressed=0 suppressed_ms=0 repeated_ms=0 recovered=False`.
    - On today's build it fails at core 0's commit with `segment_order`, with no `SPEECH_SEAM_REREAD` and no `SPEECH_CORE_READY`. That is the live log's shape. (e) and (e′) together bracket the live failure.
  - (f) **A re-read, through the real `bridge_view`** *[pinned after reading 5, N1]*. This is a unit-level test in the same file. It does not use the seam-cut `Rig`, which replaces `runtime.bridge_view` and `runtime.recognize` and would bypass `order_view`.
    - Views, all segments word-less: left `View(0, 25, (0, 27), [[10, 12) "early", [23, 24.2) "alpha"])`; right `View(25, 50, (23, 50), [[23.5, 25.3) "gamma", [29, 31) "delta"])`.
    - `reconcile(left, right)` raises `seam_conflict`: "alpha" overlaps "gamma", which crosses S, and the texts do not match.
    - `runtime.bridge_view` is called with a right `Window` (number 1, start 25, end 50, origin 25, 25 s of zero PCM), `left_pcm = (18, 7 s of zero PCM)`, and fresh run counts. `runtime.voice_frames` is stubbed (`runtime.py` imports it by name, so `bridge_view` calls that binding) to mark every 30 ms frame of the 14 s bridge PCM voiced, except frames 200–215 and 334–349, that is [24.0, 24.48) and [28.02, 28.5). The stand-in child returns a `Replies` of [24.3, 24.9) "x" and [24.6, 24.95) "y".
    - The bridge view is [24.3, 24.9) "x" and [24.9, 24.95) "y". Counts: `self_overlap_trimmed` 1, `self_overlap_ms` 300, `recognition_calls` 1.
    - `reconcile_bridge(left, right, bridge)` joins at the two quiet gaps, with midpoints 24.24 and 28.26. It returns owned [10, 12) "early", [23, 24.2) "alpha", [24.3, 24.9) "x", [24.9, 24.95) "y", and leaves `right.segments` = [29, 31) "delta". `Accumulator().add(owned)` succeeds.
    - Fails before: on today's build, the bridge view keeps "y" at [24.6, 24.95). The same calls return it owned, and `Accumulator().add(owned)` raises `segment_order`. With `check_resolution` alone, `reconcile_bridge` raises `seam_conflict`.
  - (g) **The guard.** `Accumulator().add([(0, 5, "a"), (3, 8, "b")])` raises `segment_order` with `check` `overlap`. `add([(10, 10 + 1/4000, "b")])` raises `segment_order` with `check` `zero_ms`. With `from_prefix=True`, each still raises `InvalidPrefix("checkpoint_segments")`.
  - (h) **Unchanged.** Every existing run-level speech test passes unchanged. The four new counts are asserted at 0 in every unstubbed `convert` and `converted` run; runs that stub `recognize` through the seam-cut `Rig` do not exercise `order_view` and prove nothing about them *[restated by Amendment 4, R-3]*.
  - (i) **The resolution check alone.** `check_resolution` raises `seam_conflict` on owned [0, 5), [4, 6); on owned [0, 5) with following [4.9, 7) at S = 4; and on a following segment [30, 30 + 1/4000) at S = 25. It passes on owned [0, 5) with following [5, 7) at S = 5.
- **Passes when:** each case gives exactly its written rows and counts.
- **Fails before:** on today's build, (a) to (e′) end `MediaFailure("media_recognition_failed", "assembly", "segment_order")`. (e) and (e′) do so with no `SPEECH_CORE_READY`, as in the live run. (f) fails as written in its case. (g) fails only for the missing `check`.
- **Trace:** `SPEECH_RECOGNITION_COMPLETED self_overlap_trimmed=… self_overlap_ms=… subms_dropped=… subms_chars=…`, or `MEDIA_BOUNDARY_FAILED error_class=segment_order check=overlap|zero_ms`.

**AC-16, extended.** The host keeps the `SPEECH_RECOGNITION_COMPLETED` line with these four counters as well.

**AC-14, extended.** *[Revised after reading 5.]* The 47 s recording also gets `again`, under Amendments 2 and 3 with this extension. It publishes. If it fails, `check=` on its `MEDIA_BOUNDARY_FAILED` names the cause, and the Orchestrator reports that cause to the owner. The Orchestrator reports its four counts with the others. Whether to run it, and whether the owner's consent covers it, is for the Orchestrator to settle with the owner.

### Scope of the extension

It adds to Amendment 3's scope and overrides its "Must not change" only where named.

**May change:**
- `src/memory_os/speech/windows.py`: the new functions `order_view` and `check_resolution`, and the two calls of `check_resolution`, at the end of `reconcile_segments` and in `partition_join` *[added after reading 5, B1]*;
- `src/memory_os/speech/runtime.py`:
  - the calls in `recognize` and `bridge_view`;
  - the four count keys;
  - the `check` on `Accumulator.add`'s failure;
  - the recipe tag, if `-v7` applies;
- `apps/server/src/PipelineProcess.ts` and its test, `tests/fixtures/host_vocabulary.json` and `tests/fixtures/speech_v2/trace_events.txt`: the four keys;
- `tests/test_speech_view_order.py`, new.

**Must not change:**
- the child;
- the reply rule beyond steps 2a–2c;
- `reconcile`, `reconcile_bridge`, `cut_seam` and their callers, apart from the two calls of `check_resolution`;
- `stored_segments` and the row format.

### Revised after reading 5 (2026-12-09)

- **B1 (blocking):** `check_resolution` at the end of `reconcile_segments` and in `partition_join`, the third source in "Why", the scope, and AC-17 (e′) and (i).
- **N1:** (f) pinned, through the real `bridge_view`.
- **N2:** (e′) beside (e).
- **N3:** a move past S; the loss lies within [S, S + 2).
- **N4:** `self_overlap_ms` is rounded per moved segment, in `order_view`.
- **N5:** a moved segment keeps its word times when all lie at or after its new start; (d′).
- **N6:** line 224's last sentence struck; T-011 lists AC-17; SPEC-012's pointer notes `alignments_dropped`.
- AC-14: the 47 s recording also gets `again`.
- The expected values of (d′), (e′), (f) and (i) are the Architect's, not run through the Verifier's model. Reading 5's fuzz on the built code is the condition of acceptance.
- **Confirmation of reading 5 (2026-12-09, READING-5-confirm).** On the built code the guard fired 0 times in 40,000 seams, and (d′), (e′), (f) and (i) hold; the condition is lifted. Corrected: (e′) has three candidates, not four; (f) stubs `runtime.voice_frames`; AC-10's new case runs through `runtime.transcribe`; `self_overlap_ms` is rounded per trimmed segment.

## Amendment 4 · 2026-12-09 · accepted · A core never publishes before the previous core's end

**Status.** Accepted 2026-12-09 after reading 6, B1 and N1–N3 taken. Written as a draft by the Architect after the Opus review of build 23 (`-v6`), finding R-1, with R-2 and R-3 of the same review. Amendments 1 to 3 stand as accepted and built. Until this amendment is built and read, the Orchestrator does not tell the owner that the assembly guard cannot fire.

**Why.** Amendment 3's extension guarantees order within a view and within one seam resolution. It does not compare a core's owned segments with what the previous core already published. So the guard is still reachable across three cores, as the review reproduced on the built code (75 s, every frame voiced):
- At seam 25, a word-less right-view segment [24, 48.5) crosses the seam and is owned by core 0. Core 0 publishes up to 48.5, and `check_resolution` pushes core 1's following segments past 48.5.
- At seam 50, core 2's crossing segment [48.2, 51) is appended to core 1's owned segments, by `reconcile_segments`' "genuine crossing" step or as a kept word-less right candidate of the cut. Nothing at seam 50 knows the floor of 48.5.
- `Accumulator.add` raises `segment_order` with `check=overlap` at core 1's commit.

The trigger is a word-less native segment of about 20 s or more that crosses a seam. The child's word-less fallback passes raw times through, so this can happen, and it could before build 23.

**Bounds used below.** Write S′ for core k's end, the seam it is committed at. The floor F is the previous cores' published end, `result.end`, when core k is committed. Both bounds rest on one premise *[added after reading 6, N2]*: every view's segments start within that view's own PCM. This holds because the recognizer's origin is the start of the PCM sent, and Amendment 3's step 2c clips a start below it to it.
- A segment owned by core k − 1 ends within the view that read it. That view ends at most 2 s past core k's end, so F ≤ S′ + 2.
- *[Restated after the review of build 24, R-1.]* A span that step F drops or moves lies inside the previous cores' last published segment, [its start, F). When F lies past core k's start, that segment started before core k and ends at F, while every owned segment of core k starts at or after core k's start.
  - The first text of this bullet said such a span starts at or after S′ − 2. Two paths break that, and both are real:
    - **Path A, the seam re-read.** At seam S′, `reconcile_bridge` lets core k own segments of the re-read, which starts at S′ − 7 (`SEAM_CONTEXT`). The previous seam's check never saw them, so they can start before F and well before S′ − 2.
    - **Path B, a floor set two cores back.** Core k − 2 owns a word-less segment that crosses two seams while core k − 1 publishes nothing. At the seam before core k, `check_resolution` sees an empty owned list and cannot push core k's own segments past F, so a drop or move happens near core k's start, not near S′.
  - In the build's fuzz, 14 of 20,000 runs dropped outside [S′ − 2, S′ + 2): 11 by path A and 3 by path B. 57 moved spans started before S′ − 2. In every case the span lay inside [its start, F), so the invariant above held.

### The rule: the floor is applied at commit

Two places were weighed.
- **(A) Carry the floor into each seam resolution.** `check_resolution` would start its running end at F, and `cut_seam` would start step 2b's running end at F.
  - The floor would have to be threaded through `reconcile`, `reconcile_bridge`, `check_resolution`, `cut_seam` and the resume seam.
  - Every affected seam would turn into a re-read, a model call, and then a cut, where a trim of a few hundred milliseconds suffices.
  - The final core's commit would still need its own check.
- **(B) Apply it in `commit` (chosen).** F is `result.end`, which `commit` already holds. One step there covers every path that publishes: `reconcile`, its fallback, the bridge, the cut and the final core. It is the same move as `order_view` and the cut's step 2b, and it leaves the seam code as built.

**Step F, in `commit`, before `result.add`.** It applies to the owned segments of core k, which are already sorted and nonoverlapping (R-2 below). One pure function in `windows.py`, `above_floor(segments, floor, core_end, counts)`, returns `(kept, handed)`. In order, with E starting at F:
1. A segment that starts at or after E is kept as it is.
2. A segment that starts before E has its start moved to E with `moved` (Amendment 3's extension). Its text stays whole. It keeps its word times only when every word lies at or after E; otherwise it becomes word-less and counts in `alignments_dropped`.
3. If the moved segment is empty in milliseconds, `ms(E) >= ms(end)`, it is dropped. It then lies wholly before the floor. It counts in `floor_dropped`, and `floor_chars` adds its normalised text length.
4. If the moved segment starts at or after `core_end`, it is handed over: it belongs to core k + 1 by ownership by start (line 33, as in Amendment 2's step 7). `commit` puts it into the right view's segments, which stay sorted. Its start is at least S′, and every following segment that starts at or after S′ starts at or after its end, by `check_resolution` or the cut. It counts in `floor_handed`.
5. Each moved segment that is kept or handed counts in `floor_trimmed`. `floor_ms` adds `ms(min(E, end)) − ms(start)` per moved segment, an integer as for `self_overlap_ms`.
6. E becomes the larger of E and the end of each kept segment.

Because the owned segments are nonoverlapping and sorted, at most one segment straddles F. Those wholly before F are dropped, and the rest start at or after F.

`commit` takes the right view as one more argument, so that it can hand over. For the final core there is no right view. There, a handed segment cannot arise: the final core's end is the decoded duration, and every published end lies within it. If one did arise, it would be dropped and counted, never published past the duration.

**Guarantees.**
- No text is invented or rewritten, and no start moves earlier. Every move goes to E ≥ F, which is later than the start moved.
- After step F, the first segment `commit` adds starts at or after `result.end`, and none is empty in milliseconds. So neither `Accumulator` check can fire on a commit. Order within the owned list comes from `check_resolution` (now in the order given, R-2) or from the cut's construction.
- A committed row's segments all start within its core: kept segments start before `core_end`, and handed ones go to the next core. So `stored_segments`' `window.start <= start < window.end` holds on restore.
- **Loss.** *[Restated after the review of build 24, R-1.]* A dropped segment lies wholly inside the previous cores' last published segment, [its start, F), with F ≤ S′ + 2. That time is already published as that segment's reading, so a drop removes a second reading of the same audio. Its characters are counted in `floor_chars`. It is not bounded to [S′ − 2, S′ + 2): see paths A and B under "Bounds used below".
- **Repetition.** *[Restated after the review of build 24, R-1.]* A moved span, [original start, min(F, end)), lies inside the same published segment, [its start, F). It is counted in `floor_ms`.

**The guard stays.** `Accumulator.add` keeps both checks and their `check` values (Amendment 3's extension) as a last guard.

**The resume seam.** On resume, the seam after the last durable core k is recomputed, and its owned segments are compared with core k's row. Core k's row was committed after step F, so the comparison applies step F to the recomputed owned segments first:
- the floor is `result.end` just before core k's row was restored, which the run records while restoring;
- a handed segment goes into the fresh right view, as in the original run;
- the counts of this step are not added, because it repeats work already done.

Without this, a resumed run over a moved segment would invalidate once as `checkpoint_seam`. With it, a resumed run may still invalidate once, safely, when the previous seam reshaped core k's view near its right seam *[qualified after reading 6, N1]*. The fresh view lacks that reshaping; when F lies inside the comparison window, a segment that straddles F is moved by step F where the original resolution may have dropped it. The mismatch is `checkpoint_seam`, followed by one clean run. The check of `runtime.py` 336 (a right view starting before the restored end) still holds, because a handed segment starts at the floor, which equals the restored end.

**The recipe tag stays `continuous-vad-dtw-seam-v6`.** Step F acts only on a segment that starts before `result.end` or is empty in milliseconds. Today the `Accumulator` refuses exactly such a segment (`segment_order`), and a refused run ends and clears its staging.
- So step F changes the output only of inputs that failed before.
- No staged row can hold a segment it would have moved.
- The resume comparison changes only where step F moved something.

R-2 below changes no output for any current input. So no `-v7` is needed, and the `-v6` being deployed now stays valid.

### The log

`floor_trimmed`, `floor_ms`, `floor_handed`, `floor_dropped` and `floor_chars` join the run's counts (`runtime.py` 220), so they appear on `SPEECH_RECOGNITION_COMPLETED`. They count first-run commits only; restored cores and the resume comparison add nothing. They join the counter allowlist of `apps/server/src/PipelineProcess.ts`, `tests/fixtures/host_vocabulary.json` as `counter`, and the `SPEECH_RECOGNITION_COMPLETED` line of `tests/fixtures/speech_v2/trace_events.txt`. No text enters the log.

### R-2 and R-3 of the review

- **R-2 · the check tests what the guard tests.** *[Revised after reading 6, B1.]*
  - `check_resolution` checks the owned segments in the order given, not sorted, so each caller passes the list in the order it publishes it.
  - `reconcile_segments`' existing call becomes `check_resolution(sorted(owned), following, seam)`. Its internal `owned` list is often out of time order, because a processed segment is re-appended at the end and a genuine crossing segment is appended last; it already returns `sorted(owned)`.
  - `partition_join` sorts its owned segments, checks the sorted list, and returns it.
  - So the check tests exactly the list the `Accumulator` receives, and no current output changes: an owned list that is out of order only as handed over still reconciles. R-2's only effect is on a join output that is out of order as published, which the `Accumulator` refuses today.
  - The build's extra pass case in AC-17 (i), "an unsorted owned list passes", becomes a refusal for `check_resolution` and a sorted result for `partition_join`.
- **R-3 · zero counts are asserted where `order_view` really runs.** *[AC-17 (h) is restated in place.]* `completed(...)` in `tests/test_speech_recognizer_reply.py` asserts the four counts of Amendment 3's extension and the five of this amendment, all at 0, unless a case names other values. It is used by every unstubbed `convert` run, and the same holds for `converted` in `tests/test_speech_view_order.py`. Runs that stub `recognize` through the seam-cut `Rig` prove nothing about these counts, and the text no longer claims they do.

### Corrections made in place by this amendment

- **AC-10's new case (B1), "Fails before"** (review of build 23, R-4): on the Amendment 1 build the test fails at its first assertion, because the committed recipe carries `-v5`. That is the change itself.
- **AC-17 (h)** (R-3).

### AC-18 · A core never publishes before the previous core's end *[Amendment 4]*

- **Verified by:** run-level tests through `converted` in `tests/test_speech_view_order.py`, or a new file `tests/test_speech_floor.py` under 1,000 lines. The audio is 75 s with every frame voiced and all segments word-less unless named. Each test first asserts the partition: seams at 25 and 50, with core bounds (0, 27), (23, 52) and (48, 75). Expected values are written in the test before the run.
  - (a) **The review's repro.**
    - Calls: core 0 [1, 3) "a"; core 1 [24, 48.5) "long"; core 2 [48.2, 51) "x".
    - Published: core 0 [1, 3) "a" and [24, 48.5) "long"; core 1 [48.5, 51) "x"; core 2 nothing.
    - Counts: `floor_trimmed` 1, `floor_ms` 300, others 0. Three `SPEECH_CORE_READY`, core 1 with `segments=1`.
  - (b) **Wholly before the floor.**
    - Calls: core 0 [1, 3) "a"; core 1 [24, 51.5) "long"; core 2 [49, 51) "x" and [53, 55) "w".
    - Published: core 0 "a" and [24, 51.5) "long"; core 1 nothing; core 2 [53, 55) "w".
    - Counts: `floor_dropped` 1, `floor_chars` 1, `floor_trimmed` 0. The time of "x" lies inside "long".
  - (c) **Handed to the next core.**
    - Calls: core 0 [1, 3) "a"; core 1 [24, 51.5) "long"; core 2 [49, 53) "x" and [54, 56) "w".
    - Published: core 0 "a" and "long"; core 1 nothing; core 2 [51.5, 53) "x" and [54, 56) "w".
    - Counts: `floor_trimmed` 1, `floor_handed` 1, `floor_ms` 2500. Core 2's row holds "x" at [51.5, 53).
  - (d) **Word times kept.** As (a), but "x" [48.2, 51) carries the words 48.6 " x" and 49 " y", with the text "x y". Published: core 1 [48.5, 51) "x y" with both word times. Counts: `floor_trimmed` 1, `floor_ms` 300, `alignments_dropped` 0.
  - (e) **Resume.** A stage store holds the rows of cores 0 and 1 from (a)'s clean run, in the same epoch. The stand-in returns segments by the request's origin, not by its call number, because the resumed run reads core 1 first. The resumed run restores both and recomputes seam 50, with step F at floor 48.5. It emits no `SPEECH_CHECKPOINT_INVALIDATED`, and its published rows equal (a)'s.
  - (f) **R-2.**
    - `check_resolution([(5, 7, "b"), (0, 3, "a")], [], 10)` raises `seam_conflict`.
    - `partition_join` over the same segments returns them sorted, and `check_resolution` passes on its output.
  - (g) **R-3.** Every unstubbed `convert` and `converted` run asserts the nine counts at 0, unless its case names them.
  - (h) **R-2 keeps reconciling seams** *[added after reading 6, B1]*. A unit test of `reconcile_segments` at seam 50, all segments word-less.
    - Left: `View(25, 50, (23, 52), [[48.4, 48.6) "zeta", [48.7, 49.2) "eta"])`. Right: `View(50, 75, (48, 75), [[48.44, 50.5) "zeta", [51, 53) "w"])`.
    - "zeta" overlaps the right "zeta", which crosses the seam, and matches it exactly. The left reading has more context (3.4 against 0.44), so it is chosen, removed and re-appended after "eta". "eta" then has no candidate left and stays. The internal list ends ["eta", "zeta"], out of time order.
    - Expected: owned [48.4, 48.6) "zeta", [48.7, 49.2) "eta", suppressed 1, and `right.segments` [51, 53) "w". No `seam_conflict`.
    - The same result on build 23. `check_resolution` on the internal, unsorted list raises `seam_conflict`, which is what R-2 as first written would have done.
  - (i) **Path A, a drop on the re-read path** *[added after the review of build 24, R-2]*. Unit-level, through the real `runtime.bridge_view`, `reconcile_bridge` and `above_floor`, as in AC-17 (f).
    - Seam 50. Left (core 1, after the previous seam): `View(25, 50, (23, 52), [])`. Right (core 2): `View(50, 75, (48, 75), [[54, 56) "w"])`.
    - `bridge_view` gets a right `Window` (number 2, start 50, end 75, origin 50, 25 s of zero PCM) and `left_pcm = (43, 7 s of zero PCM)`. `runtime.voice_frames` marks every frame of the 14 s bridge PCM voiced except frames 34–49 and 334–349, that is [44.02, 44.5) and [53.02, 53.5). The stand-in child returns [44.3, 45.44) "r".
    - `reconcile_bridge` joins at the quiet midpoints 44.26 and 53.26. It returns owned [44.3, 45.44) "r" and leaves `right.segments` [54, 56) "w".
    - `above_floor(owned, 49.06, 50, counts)`: "r" moves to 49.06, past its end, so it is dropped. Kept and handed are empty; `floor_dropped` 1, `floor_chars` 1.
    - The span [44.3, 45.44) lies inside a published [24, 49.06) and outside [48, 52).
  - (j) **Path B, a floor set two cores back** *[added after the review of build 24, R-2]*. A run case, 75 s.
    - Calls: core 0 [1, 3) "a"; core 1 [24.5, 51.3) "long"; core 2 [50.2, 51) "x" and [53, 55) "w".
    - At seam 25, "long" is a genuine crossing segment and core 0 owns it; core 1's view keeps nothing. At seam 50, core 1 owns nothing, so `check_resolution` passes "x". At core 2's final commit, F = 51.3, and "x" moves past its end and is dropped.
    - Published: core 0 "a" and [24.5, 51.3) "long"; core 1 nothing; core 2 [53, 55) "w".
    - Counts: `floor_dropped` 1, `floor_chars` 1, `floor_trimmed` 0. The span [50.2, 51) lies inside "long" and outside [73, 77).
    - Fails before: on build 23 it ends `segment_order` with `check=overlap` at core 2's commit, after two `SPEECH_CORE_READY`.
  - (k) **A resume after a hand-over** *[added after the review of build 24, R-2]*.
    - The stage store holds the rows of cores 0 and 1 from (c)'s clean run (prefix 2): core 0 "a" and "long", core 1 empty. The stand-in returns segments by origin, as in (e).
    - The resumed run restores both and recomputes seam 50. "x" [49, 53) is owned by core 1 again, and step F at the recorded floor 51.5 hands it to the fresh core-2 view as [51.5, 53). Core 1's recomputed owned list is empty and matches its row.
    - It publishes rows equal to (c)'s, with "x" at [51.5, 53) in core 2, and no invalidation. As in (e), an invalidation would surface as `InvalidPrefix` raised out of `run` (review R-4).
- **Passes when:** each case gives exactly its rows and counts. Every existing speech test, AC-8 to AC-17, passes unchanged, apart from AC-17 (i)'s unsorted pass case (R-2). The AC-10 B1 test passes, and its recipe is still `-v6`.
- **Fails before:** on build 23:
  - (a) to (d) end `MediaFailure("media_recognition_failed", "assembly", "segment_order")` with `check=overlap` at core 1's commit, with one `SPEECH_CORE_READY` (core 0).
  - (e) cannot build its prefix there. With step F but without the resume step, it invalidates once as `checkpoint_seam`.
  - (f) passes the unsorted list today.
- **The reader's fuzz, three-core mode.**
  - **Generator.** Three cores of 25 s each, with views drawn as in reading 5's generator. In addition, word-less segments of up to 27 s cross each seam, in either view.
  - **Path.** Each view goes through the built `order_view`. Seam 25 is resolved by the built `reconcile`, falling back to `reconcile_bridge` and then `cut_seam`, as in the run. Core 0 is committed through the built commit step with `result.end` as its floor. Then seam 50 is resolved the same way, and core 1 is committed. Finally core 2's owned segments are committed.
  - **Expected on the build of this amendment:**
    - the guard fires 0 times;
    - every committed row's segments start within its core;
    - every span step F drops or moves lies inside the previous cores' last published segment, [its start, F), with F ≤ S′ + 2 *[restated after the review of build 24, R-1; it read "every dropped span lies in [S′ − 2, S′ + 2)"]*.
  - **Fail-before:** on build 23, the same mode fires the guard at least once.
- **Trace:** `SPEECH_RECOGNITION_COMPLETED floor_trimmed=… floor_ms=… floor_handed=… floor_dropped=… floor_chars=…`.

### Scope of change *[Amendment 4]*

The build is in the working copy, over build 23 and other work's uncommitted changes, which the Implementer keeps.

**May change:**
- `src/memory_os/speech/windows.py`:
  - the new function `above_floor`;
  - `check_resolution`, which now checks the owned segments in the order given;
  - `partition_join`, which now returns `sorted(owned)`.
- `src/memory_os/speech/runtime.py`:
  - `commit`: step F, the right view as a new argument, and the hand-over;
  - its two call sites;
  - the resume comparison: step F at the recorded floor;
  - the floor recorded while restoring;
  - the five count keys.
- `apps/server/src/PipelineProcess.ts` and its test, `tests/fixtures/host_vocabulary.json` and `tests/fixtures/speech_v2/trace_events.txt`: the five keys.
- Tests:
  - `tests/test_speech_view_order.py` or a new `tests/test_speech_floor.py`;
  - `tests/test_speech_recognizer_reply.py`, the `completed` helper only;
  - AC-17 (i)'s unsorted pass case.

**Must not change:**
- `cut_seam`, `reconcile_segments` (apart from its existing call of `check_resolution`, which now passes `sorted(owned)`), `reconcile_bridge`, `join_aligned`, `join_with_quiet` and `order_view`;
- the recognizer and the child;
- the `Accumulator` and its `check` values;
- the recipe, which stays `-v6`;
- the row format, the timeline, the note and the header.

### Open questions of this amendment

- **Answered after reading 6, N3:** T-011 lists AC-18.
- **Revised after reading 6 (2026-12-09).** B1: `reconcile_segments` checks `sorted(owned)`, with AC-18 (h). N1: a resumed run may still invalidate once, safely. N2: the premise of the bounds. N3: T-011 lists AC-18.
- [non-blocking] **For the owner, through the Orchestrator:** none. The amendment publishes what used to fail, within the stated loss and repetition bounds, and counts both. The loss is reported to the owner in the restated words: a dropped reading lies inside time already published by the previous segment, and its characters are counted. "[S′ − 2, S′ + 2)" is not quoted.
- **Decided after the review of build 24, R-3: step F's silent repair of an out-of-order owned list stays as built.** Refusing it with its own `check` would bring back a failing recording for an upstream defect that was never observed: every commit in both reviewers' fuzz had ordered input. Every path that feeds `commit` is already checked: `order_view`, `check_resolution` in the order given, or the cut by construction. Such a repair is not invisible either: it shows in `floor_trimmed` and `floor_ms`. A separate count would need a new relay key and a new build for a case not seen. If a run ever shows `floor_trimmed` where no floor could explain it, a later amendment adds the count.
- **Revised after the review of build 24 (2026-12-09).** R-1: the second "Bounds" bullet, "Loss", "Repetition" and AC-18's fuzz expectation are restated as the invariant "inside the previous cores' last published segment, [its start, F), with F ≤ S′ + 2", with paths A and B named. R-2: AC-18 (i), (j) and (k). R-3: left as built, with the reason above. The code of build 24 is unchanged.
