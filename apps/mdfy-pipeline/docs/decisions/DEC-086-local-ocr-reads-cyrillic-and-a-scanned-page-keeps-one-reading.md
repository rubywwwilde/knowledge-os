---
id: DEC-086
title: Local OCR reads Cyrillic, and a scanned page the page model read keeps one reading
status: accepted
date: 2026-12-13
decided_by: owner
---

## Context

The clean-install rehearsal of 2026-12-13 converted an invented Russian scan on the Docling route. The note held the
page model's reading and, after it, a tail of digits and punctuation (`:8202 , . : , , . ...`): the text Docling's local
OCR gave for the same page. The pinned recognizer, RapidOCR's `PP-OCRv6_rec_small`, has a Chinese dictionary with Latin
letters and no Cyrillic, so every Russian or Kazakh letter is lost. The tail is already kept out of the description
(the Harness masks text a page reading duplicates), but it stays in the note body, so it reaches search passages and
the Note panel. On an install without a cloud page model, the customer's local layer, a Russian scan would keep only
that tail.

Measured on 2026-12-13 on invented scans (persona Dauren Alzhanov; the full table is in
[T-114](../../tasks/done/T-114-local-ocr-reads-cyrillic-scans.md)): the pinned recognizer finds 7 of 74 words of a
Russian page and 3 of 50 of a Kazakh one. The orientation classifier `ch_ppocr_mobile_v2.0_cls` also turns one
ordinary Cyrillic line by 180°, so that line is lost whatever the recognizer.

## Options

Judged by: whether a Russian or Kazakh scan gives readable text on the customer's local layer, whether the tail leaves
the note on our stands with a cloud page model, what it costs to install, and what it changes for English text. The
recognizers were taken from the list that the pinned `rapidocr` 3.10.0 itself ships (`default_models.yaml`), checked
on 2026-12-13.

- **Drop the OCR text of a page the page model read, and nothing else.** No new weights. Clean notes where a page model
  runs; a customer install without a cloud page model keeps the tail and no readable text.
- **A Cyrillic recognizer.** `cyrillic_PP-OCRv5_rec_mobile` (8,074,092 bytes, Apache-2.0, PaddleOCR via RapidOCR)
  with the classifier off read 74 of 74 Russian words (character errors 0.2 %), 48 of 50 Kazakh words and 58 of 58
  English words (the pinned one: 53 of 58), in the same time. `eslav_PP-OCRv5_rec_mobile` was weaker on Kazakh
  (29 of 50) and on mixed text. Costs: one more weight file and its digest in the install guide; a page turned upside
  down gives no local text (no garbage either); Latin words inside Russian lines partly come out with Cyrillic
  look-alike letters (34 of 40 words of the mixed page). Alone, a page the page model also read holds two readings.
- **Both**: the Cyrillic recognizer with the classifier off, and the OCR text of a full-page scan the page model read
  leaves the note body.
- Turning OCR off, or filtering lines without letters, removes the tail but leaves a local Russian scan with no text.

## Decision

The third. The owner chose it on 2026-12-13 from a structured question, answering with the option "Cyrillic + one
reading (recommended)" (translated from «Кириллица + одно чтение»); the same day he allowed the download of the two
candidate recognizers for the measurement.

The Docling worker uses `cyrillic_PP-OCRv5_rec_mobile` with RapidOCR's orientation classifier off; the detector stays
`PP-OCRv6_det_small`. On a PDF page that is a full-page scan (no native text) whose picture the page model read, the
items Docling made from that page's OCR are not written into the note body; the page model's reading stands in their
place. Without a page model, or when the reading failed, the OCR text stays, now in Cyrillic. The contract is
[SPEC-090, amendment 2](../specs/SPEC-090-docling-is-the-default-route-for-qualified-formats.md).

It changes the Docling default route of SPEC-090 (the product's decision 350) only in the OCR models it pins and in
what the note body holds for a scanned page the page model read.

## Consequences

- An install fetches one more recognizer into RapidOCR's model folder and checks its digest; the pinned Chinese
  recognizer is no longer used by the route.
- Chinese text in scans is no longer read locally. No customer material in Chinese is known.
- A page scanned upside down gives no local OCR text; a page model, where configured, still reads it.
- Latin words inside Cyrillic text can carry look-alike letters in the OCR text and are then not found by exact search.
- Notes already stored keep their bytes; a new version of a file, or `again`, converts with the new models.
- A photographed page sent as a picture (the image route) gains the Cyrillic recognizer too, but keeps both readings
  when the page model read it: the one-reading rule covers PDF full-page scans only.
