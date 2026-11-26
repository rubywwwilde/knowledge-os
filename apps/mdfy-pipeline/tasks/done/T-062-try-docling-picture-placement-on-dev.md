---
id: T-062
title: Try Docling picture placement before enrichment on development
status: done
roadmap: R-03
spec: SPEC-052
created: 2026-11-26
updated: 2026-11-26
---

## Goal

Run the two invented comparison documents through an isolated development app with Docling
feeding the shared picture reader and existing enrichment.

## Acceptance criteria

- [x] AC-1
- [x] AC-2
- [x] AC-3

## Evidence

[Recorded scenario](../../scenarios/T-062-try-docling-picture-placement-on-dev.md).
The Verifier uploaded both fixtures in Chrome with real page and text roles. Both finished
Ready. Each of the three picture blocks has the expected placement and content. Both notes
retain their source kind and SHA-256. The Chrome, SQLite and host
note digests agree. The accepted run has four picture requests during conversion and none
during description. Each file makes three text requests. The controlled tests cover the
disabled and unlisted cases, a missing interpreter, a malformed reply and replay.
The final locked Python run had 2,610 passes, 2 skips, and 1 deselection.

## Work log

- 2026-11-26 · Implementer. Wired Docling as a digest-scoped development path in a separate
  interpreter. Reused the visual session and the source-linked compact guide. Kept the
  page coordinates in the PDF headers and the structural placement in both outputs.
  Dev is based on `a801cc4`. The application dependency lock and published branch were untouched.
  Deviations: none.
- 2026-11-26 · Verifier. Repeated live acceptance after correcting the relay of visual traces.
  Both files passed Chrome, the service trace and the SQLite comparison. The optional
  pilot is verified on these two fixtures. General format coverage remains a separate question.
- 2026-11-26 · Orchestrator. The owner asked for two reviews and a Chrome replay on the dev base
  that includes HTML and EPUB. The review found that a Docling picture ordinal could be mistaken
  for an authorized PDF page and that a malformed reply could reach a model. Restricted access
  now uses the regular reader and leaves any prior trial base available. The trial validates PDF
  coordinates and decodes every raster before model dispatch. An image-only base keeps unread
  picture markers when the page model is unavailable.
