---
id: T-077
title: Enrich scanned PDFs from their verified transcription
status: done
roadmap: R-04
spec: SPEC-059
created: 2026-11-29
updated: 2026-11-29
---

## Goal

Open a PDF made of scanned pages and get a summary and Contents grounded in
the text the page reader recovered. Keep the complete converted note.

## Acceptance criteria

- [x] AC-1
- [x] AC-2
- [x] AC-3

## Evidence

2026-11-29 · Independent Verifier. Accepted the uncommitted change on
base `9fd966b`.

- AC-1. Read the change and ran the controlled Door scan, Door model and
  section-model suites independently (50 tests passed). The captured UTF-8
  discovery requests contained the selected OCR ranges in page order across
  restart, including non-ASCII text and a cross-page fence. One approved
  page excluded the other page's transcription. Hidden glyphs and mixed
  visual material stayed local. A changed file, altered provenance, a
  different digest, a denied role or recipient sent zero text requests.
  Restoring a pending Describe reused the conversion without new page calls.
  Page claims straddling sections remained in the header. Page credits kept
  their original evidence. Native and mixed controls kept native discovery.
- AC-2. Through the same Door scenarios, absent text, disabled text role,
  complete OCR refusal, text refusal, timeout, discovery/call limits and a
  replacement source at publication each reported its expected reason.
  A failed Describe retained the exact base note and the unread count.
  The shared models exercised multi-round reduction, retry and deadline
  refusal with bounded inputs. The unchanged production caps are 128 text
  calls and 1,200 seconds. These limits were checked with controlled
  transports, counters and clocks. No model outage was induced live.
- AC-3. Started with empty host data, blob store and Chrome profile. In
  installed Chrome 158.0.0.0, opened File, chose Upload file and selected
  the original fictional `synthetic-scan-683.pdf` identified in the spec.
  The row reached Ready. The Note said that Niko tested three paper boats,
  the third floated for nine minutes, the next check is Friday morning, and
  a boat must float for ten minutes to pass. Its visible Markdown Contents
  listed “Fictional Paper Boat Log”, “Paper boat test” and “Next check and
  passing criterion”. The body included “Record number: 683”. The exported
  rows resolved to all three paired section boundaries. The offline PDF
  note reader recovered all 213 bytes captured directly from SQLite after
  Convert, including the final newline. Real Luna read one page, and Terra
  made one discovery and one synthesis request. Epoch 0 Convert unit
  `01a227e3-b924-7665-be10-8f47c6f64b1d` and Describe unit
  `01a227e3-cda2-762a-a4bc-85c4474a7944` both committed done. The page
  call carried the input digest. Describe traced 212 eligible bytes in
  both provenance and body verification, successful request returns and
  final source confirmation. The host note, Chrome and SQLite all had SHA-256
  `78555f7c4abe1c6843ecfa39e32d5845b91798bccc13124a240017cfe209b177`.
- AC-3 mixed control. Uploaded `synthetic-mixed-731.pdf` through the same
  button and opened its Ready note. Its single Contents row and summary
  described the Elm Observatory calibration display. The local visual block
  retained 731. The worker traced 62 eligible native bytes, one page read,
  one discovery and one synthesis, with successful commits in epoch 0.
  The reader recovered all 97 converted bytes. The host, Chrome and SQLite
  agreed on `151186acee103ff169255e6d028ea5ccbf68822e979b6102851a44fa4b4f6a05`.
  Both original PDF downloads matched their input digests. The PDF panel
  displays Contents as Markdown, and the anchors were resolved offline.

## Work log

- 2026-11-29 · Orchestrator. The owner asked to use recognized text for PDF
  scan enrichment and to repeat the same fictional scan in the app. The
  baseline exposed its transcription and ended Describe with
  `no_eligible_text`. Opened an isolated checkout of the published main.
- 2026-11-29 · Implementer. Describe replays the saved PDF body and its
  provenance before selecting scan transcriptions. It checks current model
  authorization and page eligibility, preserves conversion evidence and
  credits, and confirms the source again at publication. Discovery and
  synthesis use the PDF section map. Discovery's native-evidence entries
  are omitted for OCR. Generated spacing keeps page passages distinct in
  requests while the original inter-page bytes remain local. The focused
  Door, PDF reader and visual evidence run passed 47 tests. The independent
  app and Chrome check remains with the Verifier.
- 2026-11-29 · Implementer. The full Python suite with local fixture access
  reached 2,815 passed, 2 skipped and 1 deselected. The existing transport
  stress test reported one failure: every child exited successfully, but
  at least one returned a different payload under the test's 1 ms timer.
  Rerunning that exact case in isolation passed on both the candidate and
  published main. The stress test, its launcher and the transport source
  match main byte for byte.

- Deviations: The workspace sandbox refused loopback binds used by the module's test
  fixtures. The full-suite result above comes from the run with loopback
  access. The one intermittent transport assertion remains visible in
  that full run.
