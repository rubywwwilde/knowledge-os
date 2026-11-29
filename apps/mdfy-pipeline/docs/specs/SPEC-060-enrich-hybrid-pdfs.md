---
id: SPEC-060
title: Enrich a PDF from native text and scanned pages
roadmap: R-04
status: ready
created: 2026-11-29
updated: 2026-11-29
---

## What we build

When a PDF includes native text and a scanned checklist, the note's summary and Contents can explain what the checklist requires alongside what the native pages say. With a configured text role, Describe reads verified native text and eligible saved transcriptions of scan-mode pages in their physical order. This extends [scanned PDF enrichment](SPEC-059-enrich-pdf-scans.md) to standard PDFs that also have native text or mixed-mode pages. A mixed-mode page still contributes only its verified native text to Describe.

## Acceptance criteria

### AC-1 · Describe maps verified native text and authorized OCR in page order

- **Verified by:** Submit fictional PDFs through the Door with controlled page and text transports. Interleave native text, a mixed-mode page, and successful, refused and disallowed scan pages. Use distinct sentinels, Unicode, hidden glyphs, a repeated native/OCR quote, and a scan preceding native text. Resume a pending conversion under the existing wire, including one with no saved page evidence. Compare native Contents identity rows with and without a conflicting credit from a disallowed scan, both when a native title or date is a credit and when it is supplied only by a native identity fact.
- **Passes when:** After replay verifies the original source digest, conversion epoch, saved note and complete span partition, discovery's decoded source fields have exactly the verified native slices and normalized UTF-8 bytes of approved scan-mode transcriptions in physical order. Only generated separators may join the source slices in the request. Hidden or unaligned glyphs, mixed-mode descriptions, refused scans and disallowed OCR provide no discovery bytes, evidence or grounds for reduction. Describe makes zero page-model calls. The existing native claims, credits and typed facts can still be grounded. A quote must have one eligible occurrence in its existing grounding scope and fit its section before it is published as native. An occurrence supported by OCR cannot be labeled native, including an OCR quote that would otherwise make a native match ambiguous. The opening and reference checks for native credits use the native text even when OCR comes first. Verified observations from the page role retain their `page_model` origin and exact local quote bytes. An OCR observation attaches to a section only when the page is eligible and the whole quote fits there. Saved page observations remain readable in the note header, including those whose quotes cross a section boundary. A disallowed scan credit may remain in local provenance. It cannot introduce a Contents identity row, override a native title or date, or cause the usual credit-conflict check to withhold the native credit or its native identity-fact fallback. Native-only, scan-only and mixed-mode-only controls retain their existing request and note behavior. A hybrid PDF with all OCR excluded can still enrich from its authorized native text.
- **Trace:** Match `PROVENANCE_VERIFIED`, `SECTION_MODEL_REQUEST` and `SECTION_MODEL_RETURNED` to the Convert and Describe units. Reconstruct the eligible UTF-8 ranges and compare the bytes and order with captured requests. Confirm that reduction receives the complete ordered section metadata without raw local-only text or page evidence.

### AC-2 · Bounded description and failed-attempt recovery preserve the converted note

- **Verified by:** Run controlled mixed inputs through the Door at discovery and reduction partition boundaries. Exercise tampered provenance, denied source or text role, absent eligible material or text role, model refusal or timeout, and a source change before publication. Resume a hybrid conversion saved before the PDF hyphen renderer change with a legacy U+FFFE extraction marker for a visible line-ending hyphen before the OCR and its page evidence. Check successful publication, failed description and rejection of a tampered saved legacy base.
- **Passes when:** Every eligible passage is covered in order across bounded discovery windows and reduction groups, including an OCR passage near a partition boundary. Existing per-request, 128-call and 1,200-second limits and their failure outcomes apply. Invalid provenance or authorization dispatches no text. Without eligible material or a configured text role, Describe skips with `no_eligible_text` or `model_not_configured`. A failed description publishes no partial map and returns the exact saved converted note with its reason. On hybrid legacy hyphen recovery, apply the [PDF renderer resume rule](SPEC-004-mixed-pdf-routes.md#what-we-build). Before dispatch, verify the source digest and identity, bind the saved base to its epoch and stored digest, and replay the entire previous Markdown, spans and visual evidence with the legacy renderer. Then use the current normalized body, native spans and scan ranges, with page evidence rebuilt at their current byte offsets. Successful publication rechecks source identity. Removing navigation and section markers recovers the current verified conversion body byte for byte, including local-only material. For a conversion saved by the current renderer, that body is also the exact saved conversion body. Previously saved terminal notes retain their recorded state until explicitly reprocessed.
- **Trace:** Correlate section-window and synthesis ranges, `SECTION_BODY_VERIFIED`, and the terminal note digest or `DESCRIPTION_SKIPPED`, `DESCRIPTION_FAILED` or `PUBLICATION_REFUSED`. For the legacy case, compare the recovered body and quotes to the current replay on success and the returned Markdown digest to the saved legacy base on failure.

### AC-3 · The same PDF shows the complete opening condition in the app

- **Verified by:** First use the normal upload or watched-folder route on an isolated running app with the configured page and text roles. Then run the same original fictional `synthetic-hybrid-lantern-6729.pdf` (SHA-256 `bbf63a0394e99291f5ea7e6dd3ef87e0168b976f652d94a50d578275d6f4f46b`) on the requested existing app. Open the current version's Note panel in Chrome. Read back the service's saved note and validate the export with `scenarios/pdf_note_reader.py`.
- **Passes when:** Convert and Describe finish. The summary gives the provisional Tuesday 10:00 demonstration and says to open the exhibit only if the blue frame stays upright for 17 minutes. The Contents entry that leads to the scanned checklist gives the full condition, including which frame, how long, and what the condition controls. When one entry covers both pages, that entry keeps the rule intact. The body contains the recognized checklist, including `LARK-6729` and the 17-minute condition. Each Contents row resolves to its paired section boundaries. The recovered body equals the current verified conversion representation and the export keeps its existing wire versions.
- **Trace:** Match the original digest, current epoch, Convert and Describe units, page and text dispatches, `SECTION_BODY_VERIFIED`, `SOURCE_CONFIRMED`, `RESULT_COMMITTED` and saved note digest to the browser version. Record the observed summary, Contents and body check.

## Scope of change

Reuse standard PDF replay, bounded discovery and reduction, and the current PDF section map. The existing wire labels typed facts as native, so OCR may inform section titles, summaries and keywords and supply saved page-model observations, while structured native evidence still needs native provenance. Keep Convert, the saved conversion wire, Docling, the page role, the PDF export versions and the offline reader contract. Keep the source labels of page evidence and document credits. Their quotes and ranges match the published body, including the recalculated ranges after legacy hyphen recovery. Use existing authorization with no new feature flag.

## Open questions

2026-11-29 · Independently read against the requested outcome and the verification rules. No blocking findings or corrections.

2026-11-29 · Independently reread the amendments for excluded scan credits and legacy hyphen replay. No blocking findings or further corrections.
