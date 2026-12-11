---
id: SPEC-088
title: Qualify Docling for timed audio and video transcripts
roadmap: R-03
status: ready
created: 2026-12-06
updated: 2026-12-06
---

## What we build

The isolated Docling comparison checks whether the installed VTT backend and HybridChunker can
add source-linked structure to the watched recordings already handled by the speech reader.
The same FFmpeg and local recognition path produces the timed Markdown base in both arms.
The candidate derives VTT from its validated base, maps the Docling items back to original
playback time and publishes comparison evidence beside the byte-identical base. The saved
transcript, captions, video frames, Enrich and ordinary service configuration retain their
existing routes. The ordinary speech handoff still omits CHUNKS. Experimental CHUNKS and
the full SOURCE with its timing appendix stay in the isolated local rehearsal. Forwarding this
artifact or changing the ordinary handoff requires a separate decision.
[Speech reader](SPEC-010-watched-speech-to-timed-markdown.md)
· [Comparison contract](SPEC-080-compare-docling-conversion-and-structural-chunks.md)

The pinned local VTT probe returned three text items. Two identical cues retained distinct
identifiers, at 2137–3202 ms and 4503–6001 ms. The backend returned escaped cue text as
`Repeat &lt;marker&gt; &amp; note`. Treat this result as a capability probe. Qualifying the
route requires exact round trips through the controlled transport and the real HTTP service.

## Acceptance criteria

### AC-1 · The watched routes and manifest select only admitted fictional media

- **Verified by:** Exercise OGG, OGA, OPUS, WAV, MP3, M4A, AAC, FLAC, MP4, M4V, MOV, MKV and
  WebM, including case handling. Use the real FolderWatch mapping and original audio or video
  bytes re-encoded through the existing fixture generator. Submit the matching extensionless
  original blob to authenticated Door, read the note and changes, then reprocess in a fresh
  epoch. Pair cold and fresh-epoch warm attempts using the same local weights.
- **Passes when:** The named media digest, candidate mode and ordinary watched kind are all
  required for admission. Wrong-kind, unlisted, historical and restricted or limited inputs
  keep their ordinary route. Restricted inputs bypass the candidate before any candidate
  artifacts or local Docling worker are created, even if the digest is listed. Original
  source identity, epoch and conversion unit are checked before publication. A wrong expected
  digest is rejected. An unavailable Docling worker has an explicit held handoff verdict
  while the verified native base remains readable.
- **Trace:** Correlate original digest, route, fixture suffix, HTTP item and operation,
  conversion unit and SQLite row. Keep source and transcript text out of operational logs.
  [Existing fixture matrix](../../scenarios/check_speech_formats.py)

### AC-2 · The original playable timeline survives the VTT round trip

- **Verified by:** Compare the ordinary base, independently opened note, the guarded media
  probe and the locally validated subtitle cue/item map against actual audio and playback.
  Include the frozen video with its higher-index default audio stream, late onset, interior
  PTS hole, second stream, embedded captions and a visual-only clue. Include timed repeated
  cues and multibyte characters, literal angle brackets, an ampersand, an arrow and markup
  delimiters. Use a separate controlled cue fixture for exact parser edge cases that the
  speech recognizer is not expected to pronounce literally.
- **Passes when:** The candidate projects only the canonical recognized cues. The map binds
  each item to an original media digest, selected stream, unique cue ordinal, exact integer
  millisecond interval on the original playhead, and both logical transcript and physical
  Markdown UTF-8 ranges. The same text at another time has its own ID. Use the deterministic
  `clip-N` cue identifier and one line containing a fixed `cue: ` prefix followed by escaped
  text. Include NOTE, STYLE, REGION and WEBVTT at the start of test text. Reconcile the
  parser's returned identifiers, raw escaped strings and timestamps with the expected cues.
  Remove exactly the fixed prefix and one level of carrier escaping. Round parser seconds
  to the nearest millisecond after checking finiteness and compare with the exact original
  values. Test a 1001 ms endpoint that would lose a millisecond if truncated. A missing,
  duplicated, substituted, out-of-order or mismatched cue is a held handoff. Timestamps
  crossing gaps, other tracks and captions stay outside the accepted map. Keep visible
  contents, transcript, digest, playback appendix and exported base bytes identical.
- **Trace:** Record pinned FFmpeg, recognition model and tokenizer identity, actual Docling
  backend and transport digests, segment and item counts and checked spans. Use the ordinary
  `speech.timeline` reader as one oracle and the staged expected fixture timings as another.
  Report recognition tolerance separately from the exact VTT/Markdown round trip.

### AC-3 · Hybrid proposals preserve the existing Markdown boundary contract

- **Verified by:** Run the actual HybridChunker on the validated Docling VTT document.
  Reconcile all proposed references against the item map. Read the exact committed Markdown
  body with the existing conversion header split. Use the unchanged `boundary_plan`,
  `assemble` and `check_out` on positive and deliberately altered artifacts.
- **Passes when:** Each proposal resolves to timed cues and can be projected only onto
  complete legal Markdown blocks. Coalesce proposals sharing an indivisible transcript list
  or another protected block and preserve legal section starts, if any. Attach the Time
  Contents and timing appendix with explicit generated ownership. They supply no additional
  evidence of spoken content. Never add separators or change the timed note to fit a cut.
  Report a whole-list coalescence as reduced chunk granularity. It is a valid positive
  outcome when the unchanged assembler and inspector accept it. A protected span above a
  verified hard limit or a required recut with no legal boundary receives an explicit hold.
  Soft window guidance supplies no hard rejection on its own. If the
  unchanged consumer cannot accept the speech appendix, retain the base and report the
  consumer hold. A row split, corrupted source range, swapped repeated cue, omitted required
  boundary, stale epoch/unit, marker substring or report with altered bytes never reaches
  accepted OUT. The existing ordinary speech route can still publish the unchanged base.
- **Trace:** Report actual item proposals, coalescences, eligible spoken-text ranges,
  protected ranges, verified CHUNKS, local assembly and strict validation as distinct stages.
  Where the unchanged segmenter/consumer has not been run, record its status separately.

### AC-4 · Refusals, execution bounds and recipient isolation hold

- **Verified by:** Exercise silence, no audio, unsupported or truncated media, changed
  source, bad weights, cancellation or a recoverable stopped worker, stale checkpoint
  and invalid VTT. Compare native terminal states, note bytes, unchanged durable checkpoint
  behavior and the candidate evidence directory. Run a long timed fixture and a synthetic
  cue matrix immediately inside and outside the adapter's chosen bounded VTT size/cue
  limits. Run both arms with the existing roles disabled and a capture control.
- **Passes when:** Native validation, time, decode, memory, checkpoint and model limits
  still govern recognition. The candidate additionally bounds cue count, serialized UTF-8
  size, worker subprocess time and output before dispatching or accepting the corresponding
  artifact. Unread or refused native media starts no VTT worker. Post-recognition candidate
  failure never turns an established native note into a conversion failure. The Docling
  worker runs network-isolated and without provider keys using pinned local assets. Only
  checked synthetic VTT reaches that worker. Model egress, external resource opens and
  visual/caption reader calls are zero. Parser warnings can contain raw cue text. Keep
  subprocess diagnostics private and publish only fixed reason codes.
- **Trace:** Freeze scoped inputs and replay cold and warm through Door. Measure elapsed
  stage time and peak sampled process-tree RSS, after verifying positive and held attempts,
  locally observed recipients and zero cloud calls. Record supported, held and refused
  outcomes separately for conversion, timed positions, structural handoff and consumer.
  Adoption is a separate product decision.

## Scope of change

The implementation can add an opt-in timed comparison adapter, worker transport, item map,
structural evidence, fixtures and tests. The ordinary timed wire, selected stream, recognition,
checkpoint behavior, host service APIs, authority rules and default remain existing contracts.

## Open questions

The byte-identical native transcript list may coalesce to one indivisible block. A different
consumer input that supports shorter segments would require its own contract and evidence.

## Independent review

2026-12-06 · Ready for implementation. The Verifier checked the host aliases, media hint,
stream selection, playback time, timed Markdown and local-only comparison boundary. On seven
synthetic cues the pinned VTT backend retained every identifier and payload with the fixed
prefix, including repeated text and reserved leading words. HybridChunker returned references
to all seven items. The 1001 ms check distinguishes rounding from truncation. The worker
must keep raw parser warnings private.

On a canonical timed body with three transcript rows, the unchanged assembler and strict
checker preserved the transcript and timing appendix byte for byte. Internal list rows
had no legal split. The accepted local rehearsal leaves ordinary transcript dispatch
unchanged. HTTP qualification on the frozen recordings remains pending.
