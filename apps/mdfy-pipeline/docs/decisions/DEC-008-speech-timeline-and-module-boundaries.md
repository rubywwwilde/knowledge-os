---
id: DEC-008
title: Recognize speech locally and publish a single transcript indexed by playback time
status: accepted
date: 2026-11-21
decided_by: architect
---

## Context

Watched voice notes, meetings and video sound need a readable export with evidence that survives separation from the running service. The host already owns the raw bytes and the document pipeline already handles authenticated submissions, the single worker, result validation and durable epoch fencing. Long recordings need bounded decode buffers and an explicit timeline because audio can start late, stop early or contain timestamp gaps.

## Options

- Reuse the standalone donor converter as a unit. It provides real local recognition evidence and handles child cleanup. Its whole-file PCM buffer, flattened padded chunks, subtitle path and separate derived storage would transfer behaviors that do not satisfy the timed host route.
- Persist PCM, transcript windows and an evidence sidecar. This saves decode work after interruption, but introduces private files, checkpoint fencing and export coupling.
- Reuse local recognition in a bounded controller, stage reconciled text by epoch and core, and publish one timed Markdown note through the current result transaction. Recovery checks the source, settings, core boundaries and PCM digest before reusing staged text. This redoes decode and one seam-context ASR window while discarding stale partial work.

## Decision

Choose bounded local recognition with validated epoch-bound transcript checkpoints and a single atomic conversion result. Log the source, duration, selected stream and window evidence at application boundaries. Preserve stable estimated playback intervals from native recognizer timestamps and link one visible transcript row per segment to an embedded UTF-8 evidence row. An explicitly authorized configured text role can enrich the complete accepted transcript using the compact guide. Keep the base timeline and transcript unchanged, and retain the base note if description fails.

Divide implementation by responsibility.

| Area | Owns |
|---|---|
| Python media probe/decode | Demuxer eligibility, stream selection, verified source access, subprocess isolation, absolute presentation timeline and bounded PCM reads. |
| Python speech controller and native adapter | Window partition, VAD, seam reconciliation, deadline and child supervision, local weights validation and conversion of native segments. Keep process entry and binding calls thin. |
| Python timed transcript | Validation, transcript normalization, anchors, evidence coordinates, Markdown assembly and safe parsing. Keep it independent of ffmpeg, recognizer and storage. |
| Door and TypeScript host adapters | Hint, routing, typed schema validation, trace correlation, epoch-fenced staging and publication through existing lifecycle. Keep PCM and recognition logic out of the adapters. |

Suggested paths under the module, with equivalent names permitted when the boundaries remain testable:

```text
src/memory_os/speech/
  probe_decode.py   verified source -> stream descriptor and timed PCM blocks
  recognizer.py     bounded PCM -> native speech segments and safe diagnostics
  windows.py        timed PCM + native segments -> reconciled, owned core records
  timeline.py       ordered core records -> transcript rows and evidence index
src/memory_os/door_steps.py  delegate conversion and opt-in description
src/memory_os/door_store.py  epoch/unit-fenced checkpoint and publication adapter
```

The speech description adapter hands verified segment text to the existing compact discovery and synthesis code, then resolves guide spans through the timeline. Host hint, polling and schema code stays in its existing TypeScript seams. The verifier lists every changed hand-maintained code file under the [design rule](../architecture/DESIGN.md), including tests, scenarios and scripts, and counts physical lines, including blank and comment lines, with `wc -l` on LF-terminated files. The largest must be at most 1,000 lines. An independent file owns a real responsibility before it is introduced.

The [specification](../specs/SPEC-010-watched-speech-to-timed-markdown.md) defines the exact wire and verification contract.

## Consequences

Recovery re-decodes a verified prefix and resumes recognition using stage-local checkpoints. Staged text stays private to the instance and is cleared at terminal conversion or on explicit reprocessing. There are no partial public notes or saved PCM. A transcript can be read offline, and source playback still requires the original version identified by its digest. This slice accepts one deterministic audio stream and keeps recognition evidence distinct from the waveform and from human attribution. File responsibilities and the 1,000-line ceiling are independently checked.
