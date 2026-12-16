---
id: DEC-102
title: Granite Docling V2 500M reads scanned pages and pictures with text in a second pinned runtime, with the OCR as cross-check and fallback
status: accepted
date: 2026-12-15
decided_by: owner
---

## Context

[T-114](../../tasks/done/T-114-local-ocr-reads-cyrillic-scans.md) and
[DEC-086](DEC-086-local-ocr-reads-cyrillic-and-a-scanned-page-keeps-one-reading.md) gave the Docling default route
(SPEC-090) RapidOCR's Cyrillic recognizer for scanned pages. A scanned page that the page model (the paid `read_pages`
job) does not read keeps that OCR text. The OCR reads each line as plain text: it loses table structure and writes
Latin look-alikes inside Russian words (`Кпоwlеdgе`, `АРІ`).

On 2026-12-15 the owner asked to plan a switch (relayed by the product session, translated): "Plan the switch now".
The plan is a second pinned runtime in which Granite Docling V2 (MLX) reads scans, with the current Docling runtime
left as it is.

Two measurements on invented pages decided the choice. The first is `tests/measure/granite_scans/REPORT.md`; the
second is SPEC-115's part 8, with its bars B1 to B10. Separate Verifiers recomputed both.
- **Russian (B1):** the 500M reads 99.10 % of the words against the OCR's 96.76 %.
- **Tables and look-alikes (B2, B3):** it beats the OCR, with 56 of 56 exact table cells against 47 of 56, and 2
  wrong Latin words against 9.
- **Substitutions (B4):** none on the pages the route sends to it.
- **Guard (B6):** its own token probabilities and a cross-check with the OCR catch most of its wrong words.
- **Photographed page (B7)** and the **Kazakh rule (B10):** both pass.
- **Kazakh small print (B5):** it fails. It drops the marks of `ғ қ ң ө ү`; for example, on `kk-small` it keeps 29 of
  63 Kazakh words against the OCR's 53.
- **Controls (B8):** passed in its first wording (the blank page and `no-text`). With the noisy blank scan `multi-p6`
  added (SPEC-115's AC-14), it passed on the built route: the worker returns three words under 0.80 on that page, the
  route drops them because the page has no OCR word, and on the live stand page 6 of `multi.pdf` ends `empty` with
  `dropped=3`.
- **Time and memory (B9):** passes as amended.
- **One real-word substitution** (`поставке` → `подрядке`) appeared on the density router's coarse route; the fine
  route read that word right.

## Options

Criteria: as good or better than the OCR on what it reads, nothing leaves the Mac, no change to the current Docling
runtime, every reading marked as a model's, and the OCR kept where the model is weaker.

- **Keep the OCR alone.** Rejected: it gives up the table structure and the look-alike fixes measured above.
- **Add Granite to the current Docling runtime.** Not possible without changing its pins. mlx-vlm 0.8 needs
  transformers 5.14 or later, and docling-ibm-models 3.15 holds that runtime below 5.9.
- **Docling 2.159 with its V2 preset.** Rejected for two reasons:
  - its MLX preset turns on the MTP drafter, and under the drafter mlx-vlm returns no token probabilities, which the
    guard needs;
  - it brings docling and torch, a larger install and a slower import (2.7 to 3.1 s against 1.1 s).
- **The 2B model.** Measured and rejected. It also fails Kazakh small print (43 of 63 words on `kk-small`). It is 2.19
  times slower and peaks at 5.58 GB.
- **A second runtime with mlx-vlm and docling-core only, the 500M on the fine route.** Chosen.

## Decision

The 500M (`GRANITE_MODEL = "500m"`) reads two kinds of input:
- scanned PDF pages that the page model did not read;
- standalone pictures in which the OCR found text.

What it reads:
- It reads on the fine route (`GRANITE_ROUTE = "fine"`), which was measured better than the density router's coarse
  route on six of seven pages.
- Its reading replaces the page's OCR text.
- The note carries a label saying a local model read the text, and a list of uncertain words, each with the OCR's word
  beside it where the two disagree.

What stays on the OCR:
- A Kazakh-bearing page or picture keeps its OCR text. A page counts as Kazakh-bearing when it has at least 3 words
  with `ә ғ қ ң ө ұ ү һ`, making up at least 2 % of its Cyrillic words (`GRANITE_KAZAKH = false`).
- Pages with native text, mixed pages and figures stay as today.

The runtime:
- It runs in its own environment from a separate hashed lock (`granite-runtime/requirements.txt`: 81 packages, no
  torch, macOS 14 floor), under the same network-denying sandbox as the Docling worker.
- The owner approved the lock and its install on 2026-12-15 (Q-071, translated): "Yes, approve it". The current
  `docling-runtime/requirements.txt` and the pipeline's `uv.lock` are unchanged.

Switching it on:
- Two variables turn it on, both absolute paths: `MEMORY_OS_GRANITE_PYTHON` (the interpreter) and
  `MEMORY_OS_GRANITE_WEIGHTS` (the folder of the eight pinned weight files).
- Without them the route is off (`not_configured`), and notes are byte-identical to those of a build without Granite.
- A Granite failure never fails, holds or reroutes a conversion: the page keeps its OCR text.

The specification is [SPEC-115](../specs/SPEC-115-granite-docling-reads-scans-in-a-second-pinned-runtime.md), and the
task is [T-146](../../tasks/done/T-146-granite-docling-reads-scans-in-a-second-pinned-runtime.md).

## Consequences

**The known limit.** Some pictures never reach Granite. The image route's raster guard (SPEC-090) holds a picture
whose normalized frame is over 1,733 pixels on its longer edge or about 1.78 megapixels, and this decision does not
change the guard. Typical phone photos are such pictures.
- Each one ends `DOCLING_FALLBACK reason=docling_held docling_reason=comparison_image_raster_limit` and takes the
  earlier route: the picture model where one is configured. It is not lost.
- Letting phone photos reach Granite is a candidate for the owner after the volume run. It would be a new path under
  the current freeze.
- **Update, 2026-12-15.** This limit ends with [SPEC-118](../specs/SPEC-118-a-picture-over-the-raster-limit-is-read-at-a-lower-ocr-scale.md): the guard held such pictures for an OCR
  render at scale 3 that the OCR never reads, and the route now reads them at a lower OCR scale, so phone photos
  reach Granite under this decision's rule, unchanged (the product session's decision). Measured: on small print in a
  photo Granite reads 0.949 of the words against 0.995 from the OCR alone, on a screenshot 0.999 against 0.990.
  Whether to route photos to the OCR and screenshots to Granite stays the owner's question after the volume run.

**What it costs.**
- About 1.0 GB for the installed runtime.
- 1.10 GB for the eight pinned weight files (1.17 GB for the downloaded folder, which also holds the model card, the
  MTP heads and the download cache).
- A peak memory footprint of about 3.4 to 3.7 GB while reading: 3.41 GB on the photo and 3.73 GB on the A4 set,
  measured on the built worker.
- In the part 8 measurement a median of 2.2 s per page and at most 6.5 s (`ru-kk-lines`, a Kazakh-bearing page the route does
  not send); about 1 s to load. On the live stands a page took 0.35 to 1.9 s.
- Apple Silicon with macOS 14 or later.
- Nothing is sent off the Mac, and no key is involved.

**What it needs.**
- The weights are downloaded once, at a pinned revision, and checked by their SHA-256 at every run.
- A new docling-core or mlx-vlm means a new lock, which is the owner's step.

**How to undo it.**
- Unset the two variables and restart the service; the start line then says `not_configured`.
- New conversions read scans with the OCR again.
- Notes Granite already read keep their text until a new version of the file or `again` converts them again.
- The runtime and the weights can then be removed from the Mac. Removing `granite-runtime/` and the Granite code from
  the module is a separate change.

**Open.**
- Whether the page model should give way to Granite on a page both could read (SPEC-115 open question 1).
- Sending fewer pages to the page model because Granite read them is a cost decision for the owner.
