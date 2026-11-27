---
id: SPEC-054
title: Preserve decisive rules in note summaries
roadmap: R-04
status: ready
created: 2026-11-26
updated: 2026-11-26
---

## What we build

A reader of the catalog summary sees a central operating requirement and the setting needed to apply it when the source states them explicitly. During normal source review an omission warrants a correction when it changes what the reader would understand is required or under what conditions it applies. The correction cites exact native passages from the current batch, preserves attribution, force and qualifiers, and retains material supported coverage from other batches. A faithful catalog needs no replacement.

## Acceptance criteria

### AC-1 · Both open summaries recover the decisive details

- **Verified by:** submitting the frozen gateway meeting and winch memo through the host’s `POST /files` with the configured real text model. Read the final YAML summary for each submitted version and compare its claims with the native passages in the saved conversion base.
- **Passes when:** the gateway summary requires rejecting any request without a valid client certificate and logging every rejected request with its reason code. It preserves the accepted 45-second idle upstream timeout and leaves in-flight handling during certificate rotation open. The winch summary gives the temporary warning threshold of 38 mm and leaves a second test conditional on apparent instability. The verifier identifies the passage or passages supporting each detail.
- **Trace:** correlate the source digest, description unit, `TEXT_SOURCE_REVIEW_VALIDATED` and `RESULT_COMMITTED` with the note served by the host and its persisted bytes.

### AC-2 · Review edits stay within their evidence and purpose

- **Verified by:** inspecting the normal and focused review instructions, running `uv run --locked pytest tests/test_text_source_review.py` from the module, and independently grading the frozen comparison.
- **Passes when:** each restored detail has direct native support, including its actor and qualifications where applicable. Revisions retain material facts from other windows. An invalid quote cannot authorize a replacement. The focused challenge still concerns only agreements and directly related entries. Reliability applies its frozen checks for unsupported assertions, unanswered questions, Brief and Contents answers, and one-minute orientation.
- **Trace:** compare actual dispatches, retries, timeouts and description-unit timings with published main under the frozen protocol. Use the note and passages to check meaning.

### AC-3 · The exported guide resolves back to the same source

- **Verified by:** using `scenarios/compact_note_reader.py` offline on each open candidate export and comparing its recovered source with the saved conversion body and the main run for the same input.
- **Passes when:** the normalized source is recovered byte for byte, exactly once in fragment order. Its ordered slices and source locators match main. Each Brief and Contents binding resolves under the submitted version and its destination supports the linked statement.
- **Trace:** match `PROVENANCE_VERIFIED`, `TEXT_GUIDE_VERIFIED` and the terminal note digest to the captured base and export.

### AC-4 · The app serves the saved base if enrichment fails

- **Verified by:** uploading a separate fictional control on an isolated host, saving its conversion note, inducing a description failure and opening that version in the app.
- **Passes when:** the app shows the failure reason and the saved base note. The served Markdown still matches the captured base and the independently read stored bytes.
- **Trace:** correlate successful conversion and failed description outcomes at `RESULT_COMMITTED` with the version shown in the app.

## Scope of change

The runtime change is confined to `src/memory_os/text_source_review.py`. In `tests/test_speech_native_unchanged.py`, update only the checkpoint for the normal source-review prompt and its brief explanation. The test continues to pin the focused agreement request, the schemas and the dispatch count. Use the existing normal review request, catalog fields and quote validation. Keep the current review schedule, agreement challenge, conversion and export format. Reliability owns the frozen comparison, including its inputs, model, entry point, repeats, scoring and timing gates.

## Open questions

2026-11-26 — The independent Verifier confirmed one correction after reading the specification. All four criteria now use the required verification and pass-condition labels.
