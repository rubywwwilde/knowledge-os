---
id: SPEC-059
title: Enrich a PDF scan from its recognized text
roadmap: R-04
status: ready
created: 2026-11-29
updated: 2026-11-29
---

## What we build

A PDF scan with a saved transcription can get a summary and Contents when the text role is configured, as a standalone picture can. The standard PDF reader keeps the recognized text in the original page order. Describe reuses that text and publishes the existing PDF section map. This supersedes the scan-only skip in [the whole-book section map](SPEC-005-whole-book-section-map.md) for conversions with eligible verified OCR. A PDF with usable native text keeps its existing text-model route even when some pages were scanned.

## Acceptance criteria

### AC-1 · Describe uses the saved scan text from verified page ranges

- **Verified by:** submit fictional PDFs through the Door with controlled page and text transports. Inspect actual text requests for scanned pages with hidden text, a refused scan page, two recognized pages with non-ASCII text and only one approved at Describe time, and mixed and native PDF controls with distinct sentinels. Resume a pending Describe over a conversion saved under the existing wire. Repeat with tampered conversion provenance, a mismatched digest and a denied model or recipient.
- **Passes when:** a document with at least one scan page, no text or mixed page, and no eligible native text can use its saved scan transcriptions. Before marking any OCR bytes eligible, Describe reconstructs and verifies the persisted conversion and original spans against the same source digest and epoch. It reads the exact UTF-8 ranges of the saved scan answers, in page order. Page separators, hidden or unaligned PDF glyphs, mixed-page visual descriptions, and transcriptions outside the restricted page allowlist supply no text-model input or grounds for its section metadata. Generated whitespace may delimit eligible ranges in transport and supplies no evidence. Discovery sees only the eligible slices and this formatting and synthesis sees the resulting section metadata. Existing role, recipient, source-identity and digest checks apply. Invalid provenance and denied authorization dispatch no text. A resumed Describe makes zero page-model requests. Native PDFs and PDFs containing mixed pages retain their current request contract.
- **Trace:** correlate the Convert commit, Describe unit and `PROVENANCE_VERIFIED` with eligible byte counts and `SECTION_MODEL_REQUEST` and `SECTION_MODEL_RETURNED` or the failure reason. Captured requests and replayed byte ranges must agree. Production logs carry metadata, counts and digests.

### AC-2 · Failures retain the converted note and explain the outcome

- **Verified by:** use controlled provider replies and Door readback for an unread scan, a conversion with no eligible saved text, no configured text role, a text refusal or timeout, and a source-identity change before publication. Exercise discovery and synthesis limits with a bounded controlled workload.
- **Passes when:** without eligible text, a valid converted note remains readable and Describe skips with `no_eligible_text`. With no text role, Describe skips with `model_not_configured`. A wholly unreadable scan with no converted body retains its existing Convert outcome. A failed Describe publishes no partial map and leaves the verified conversion intact, including its unread-page counts and available OCR. Dispatch and publication respect the existing PDF discovery, reduction, retry, per-call, 128-call and 1,200-second Describe limits. Stored terminal notes retain their recorded results until explicitly reprocessed through an existing operation.
- **Trace:** match `DESCRIPTION_SKIPPED`, `DESCRIPTION_FAILED` or `PUBLICATION_REFUSED` to the terminal unit and the saved conversion note digest. A scan with no eligible text sends zero text requests.

### AC-3 · The same scan shows a summary and Contents in Chrome

- **Verified by:** in an isolated app, submit the original fictional `synthetic-scan-683.pdf` from the format smoke run (SHA-256 `acc447d348a2db821ccf4025d4e5fd0ec0c117c433eb39a17db7fe6671f47ec0`). Use the configured real Luna page role and Terra text role. Open the version's Note panel in Chrome. Read back the saved note through the service and validate its export with `scenarios/pdf_note_reader.py`. Check a mixed PDF control through the same app.
- **Passes when:** Convert and Describe finish and Chrome shows a nonempty summary about the scanned source, a populated Contents and the recognized body with the pixel-only value `683`. Every Contents row in the PDF export resolves to its paired section boundaries. Removing generated navigation and markers recovers the converted body byte for byte, including normalized OCR and local-only material. OCR ranges supply titles, summaries and keywords in this fallback. Entries that the current PDF wire would label as native evidence are omitted from the scan map. The scan note retains its original page evidence and document credits with their `page_model` origin. A page quote crossing a generated section boundary remains in the note header; it is never assigned to the wrong section. The mixed control still shows its native-text enrichment and local visual block.
- **Trace:** tie the PDF digest, Convert and Describe units, page and text dispatches, `SECTION_BODY_VERIFIED`, `SOURCE_CONFIRMED`, `RESULT_COMMITTED`, saved note SHA-256 and browser version together. Report the observed summary, Contents, sentinel and recovered body comparison.

## Scope of change

Reuse standard PDF body replay and the existing PDF section map. Keep the conversion wire, note and export formats, Docling route, native and mixed egress, and browser rendering. Keep verified conversion page evidence and credits local. Attach a page record to a section only if its quote lies wholly within the section and its page is eligible. Keep the original header records even when they cannot be attached. This task uses the configured roles and adds no new flag. The live acceptance ran before publication.

## Open questions

- 2026-11-29 · Independent Verifier read the complete draft. No blocking findings or corrections.
