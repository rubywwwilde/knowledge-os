---
id: SPEC-052
title: Try Docling picture placement before enrichment on development
roadmap: R-03
status: ready
created: 2026-11-26
updated: 2026-11-26
---

## What we build

The owner requested a dev run of the same invented DOCX with one inline Russian scan and the
two-page PDF with a bitmap diagram and a vector diagram used in the extraction comparison.
Enable the trial only in an isolated instance, for an explicit list of source digests and a
separate, already installed Docling interpreter. Use verified bytes and the ordered text and
picture objects. Preserve the source digest and kind. In Word a picture is located by its
position among the blocks. For PDF, keep the picture's source page and box.

Pass the three PNG blocks through the shared visual session. The mixed request may fall back
once to scan on abstention, in the same budget and language. Insert escaped readings at their
picture markers before the existing source-grounded guide. Ineligible model-generated readings
stay visible in the note body. If a picture cannot be read, keep its marker and reason.
The describe unit verifies the source, rederives its native blocks, and reuses the recorded
picture readings without calling the picture model again. Keep failures visible.

Direct import into the locked application would add its ML runtime there. A separate interpreter
lets the trial use its existing environment and cached layout weights. It gets only the verified
invented bytes and no cloud credentials. Use only bounded text and image outputs; complex
structures outside the fixture slice may refuse. Unlisted files and instances without the trial
settings keep their usual readers.

Restricted model access always uses the usual readers. PDF page authorization is based on
the source page, while this trial identifies individual pictures by their extraction order.
When restricted access is enabled after a trial conversion, keep the trial's base note and
refuse its description with `source_not_authorized` before any Docling or model dispatch.

## Acceptance criteria

### AC-1 · All three readings are placed before the right next paragraph

- **Verified by:** submit the two invented files via the real development app, wait for them,
  open their notes, and check the committed notes against the Chrome view.
- **Passes when:** the Word reading contains the scan's control code between its two surrounding
  paragraphs. The PDF has bitmap and vector readings between their respective paragraphs on
  pages 1 and 2. Their labels and arrows are visible in the reading blocks.
- **Trace:** conversion records Docling extraction and existing PAGE_MODEL events with picture
  ordinals, then description starts for the same source digest.

### AC-2 · The common Enrich consumes a verified base and keeps the body

- **Verified by:** inspect both notes and service traces after description.
- **Passes when:** both notes show Brief and Contents. The three output blocks remain present
  at the checked positions. No new picture model request is made during description.
- **Trace:** the service logs provenance verification, text synthesis and a publish per file.

### AC-3 · The trial stays inside its configured boundary

- **Verified by:** try no settings, an unlisted digest, an invalid interpreter or response,
  and the exact configured trial digest with restricted access. Reopen a saved trial base
  with restricted access enabled.
- **Passes when:** unconfigured, unlisted and restricted conversions use the regular reader.
  An invalid interpreter or response fails before any model request. Description of the
  existing trial base with restricted access leaves it available and makes no Docling or
  model request. The service still runs on its committed dependency lock.
- **Trace:** the trial's success and failure carry the digest and a compact outcome.

## Scope of change

The development checkout, the two existing invented fixtures, and the development evidence.
Use current visual and text role configuration. No application dependency or release change.

## Open questions

2026-11-26 · One independent Verifier read the specification against the two extraction fixtures
and the module's existing conversion and enrichment contracts. Zero blocking findings.

2026-11-26 · An independent Verifier read the restricted-access amendment and its acceptance
criteria. The amendment resolves one blocking finding about PDF page authorization.
