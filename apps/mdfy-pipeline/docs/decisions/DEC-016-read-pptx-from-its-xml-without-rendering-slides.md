---
id: DEC-016
title: Read a PPTX deck from its XML with the standard library, read embedded pictures with the page model, and render no slides
status: accepted
date: 2026-11-23
decided_by: architect
---

## Context

A PowerPoint deck has to become a Markdown note with one part per slide ([the PPTX specification](../specs/SPEC-016-read-pptx-slides-from-their-xml.md), task T-019). Much of a slide's meaning sits in layout and drawn shapes: boxes and arrows, SmartArt, charts and groups, not only in embedded pictures. The owner prefers one general mechanism, ready-made parts and local processing, and wants an honest statement of what is lost. The converter contract ([SPEC-013](../specs/SPEC-013-one-registration-per-format.md)) requires a deterministic native layer for re-derivation and keeps the shared visual budgets unchanged: 16 page-model calls and 600 s per conversion.

Measured on 2026-11-23 in a scratch environment, with invented decks:
- The module cannot assume a headless office renderer such as LibreOffice on the server. The macOS preview generator is no substitute: `qlmanage` has a registered generator for PresentationML, but `qlmanage -t` on a 7-slide deck produced nothing and was killed at 60 s and again at 90 s; the same command on a PNG produced a thumbnail in under 0.1 s. `qlmanage -p -o` reported "did not produce any preview". The package's own `docProps/thumbnail.jpeg` shows only the first slide.
- A desktop presentation application is not a server component: driving one on a server is not planned without evidence.
- A standard-library reader (zipfile plus ElementTree) produced slide titles, text, a table, chart series from the chart part's cached values, box-and-arrow relations from connector endpoints, speaker notes and the hidden flag. It read a 500-slide, 1 MB deck in 111 ms. Two runs gave the same SHA-256 of the output.
- python-pptx 1.0.2 requires Pillow, lxml, XlsxWriter and typing-extensions. For a file input, its package reader inflates every ZIP member into memory when the deck is opened (`opc/serialized.py:195`), media included.
- A 568 KB ZIP that declares a 512 MiB member was refused from its central directory before any inflation.
- An OOXML deck encrypted with a password is a CFB container (prefix `d0cf11e0a1b11ae1`) holding streams named `EncryptionInfo` and `EncryptedPackage`.

## Options

Criteria: meaning a reader can use from a typical deck; a deterministic native layer; local processing and few new dependencies; what has to run on the customer's macOS server; fit with the 16-call budget; cost to build and to accept.

1. **(a) Native XML plus pictures read by the page model (chosen).** Text, tables, speaker notes and the hidden flag come from the slide XML. Chart data comes from the cached values in the chart part, without rendering it or opening the embedded workbook. Connectors attached to shapes that carry text become relation lines such as `Report → Inspect`. SmartArt gives its node text as a nested list. Embedded raster pictures go one by one to the shared visual reading through the existing `page` role. Anything else is counted and, where a reader would miss it, disclosed in the note. No new dependency, no external binary, and the native layer is a pure function of the bytes and the Python minor version. What is lost is stated in the specification: spatial layout, meaning carried only by drawn shapes, vector pictures the shared picture input refuses, and pictures beyond the budget.
2. **(b) Render each slide and send it to the page model.** It captures layout and drawn meaning. It needs a headless renderer, which the module does not assume (see above). LibreOffice would be an external application of several hundred megabytes on the server, with a version probe and its own rendering quirks. A deck of more than 16 slides exceeds the per-conversion call budget, so most decks could not be fully read without changing a shared limit. It also sends every slide's text to the model, as an image, when code can read it. It lost.
3. **(c) Convert PPTX to PDF and reuse the mixed PDF route.** It needs the same missing renderer. A PDF export usually drops speaker notes and hidden slides. Tables and charts become flowed text or vector paths, and the PDF classifier would send every slide with drawn shapes to the page model, hitting the same budget. Evidence would point at pages of a derived file, and re-derivation would bind to the renderer's version. It lost.
4. **(d) Hybrid: (a) always, slide rendering only when a renderer is present.** This is (a) plus an optional renderer behind a version probe, like ffmpeg for speech. The rendering half cannot be built or accepted without such a renderer. (a) keeps the door open: it counts per slide the drawn shapes it could not read, which is the measurement a later decision needs.

The library for (a): python-pptx would save writing a ZIP and XML walker. But it brings four dependencies, Pillow among them, it inflates every member up front, and it reads neither SmartArt nor chart caches beyond its object model. The standard library lets the reader check declared sizes before inflating, refuse a document type declaration, and leave media uninflated until a picture is actually sent. The standard library won.

## Decision

Option (a), with the standard library only. No slide is rendered. Embedded pictures use the shared picture input and visual reading owned by the images specification. Rendering slides is a later decision, after the per-slide counts of unread drawn shapes have been measured on the owner's real decks; it is recorded as a question to the owner in the PPTX specification.

## Consequences

PPTX adds no dependency and no external binary to the module, and stage A does not touch `pyproject.toml` or `uv.lock`. The converter owns its own guarded package reader and must keep pace with the OOXML features it claims; anything it does not claim is counted, not guessed. A slide whose meaning is mostly drawn arrives as its text only, with a disclosure line; that loss is the price of this choice until a renderer is added. Re-derivation before description costs one more read of the XML, measured at about 0.1 s for 500 slides. The fixtures are written by a standard-library script, so the hand-made cases (SmartArt, arrowheads, external links, broken XML) need no office application either.
