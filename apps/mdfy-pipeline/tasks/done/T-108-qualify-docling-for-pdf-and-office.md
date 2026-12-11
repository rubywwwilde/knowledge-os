---
id: T-108
title: Qualify Docling for PDF and Office
status: done
roadmap: R-03
spec: SPEC-086
created: 2026-12-06
updated: 2026-12-06
---

## Goal

Qualify PDF and the admitted Office formats, including workbook aliases, with independent
checks for the original structure, source positions, bounded processing and visual reading.

## Acceptance criteria

- [x] AC-1 · Admitted kinds and exact attempts
- [x] AC-2 · PDF geometry, OCR and table ownership
- [x] AC-3 · Word paragraph and inline ownership
- [x] AC-4 · Presentation slide and note ownership
- [x] AC-5 · Workbook display and cell ownership
- [x] AC-6 · Source-bound visual dispatch
- [x] AC-7 · Structural validation and explicit downstream verdicts

## Evidence

- The [ready specification](../../docs/specs/SPEC-086-qualify-docling-for-pdf-and-office.md) reuses
  the accepted PDF consumer proof on exact inputs. It retains separate evidence requirements for
  additional layouts, inline Word picture order, rendered Excel cached values and visual slots.
- The [HTTP scenario](../../scenarios/check_docling_office_comparison.py) verified 171 of 175
  checks in the broad run. The four failures concerned the archived diagrams PDF and malformed
  PDF in two epochs. A 32-check focused replay passed after correction. It exercised the original
  figures, malformed input, an escaped UserUnit name, oversized raster and aggregate holds.
  The escaped geometry name and both resource limits stopped before the Docling worker.
- Word retained both neighboring runs and the owning inline picture. The presentation preserved
  repeated slide headings, notes-only and hidden empty slides. The workbook tests covered
  addressed cells and merges, display formatted as 246.00, formulas with no cached value,
  aliases, and same-start picture occurrences. Disabled and local visual captures covered
  PDF, Word, PowerPoint and Excel. The unchanged local assembler and inspector verified actual
  source bytes and section isolation on admitted structural artifacts.
- On the one authorized live Word occurrence, Flash through Wafer read the board's calibration
  value `60247` with no adjacent source text sent. The verifier matched the one original PNG,
  first picture and inline byte placement. The candidate call cost USD 0.0001352008. A preceding
  page-restricted configuration took the ordinary Word route and cost USD 0.0000612808.
  Its receipt is retained with the ordinary route.
- Archived consumer acceptance remains associated with the earlier, exact stress input. The
  current Office and changed PDF inputs have local strict assembly evidence. They have an
  explicit held verdict for a fresh live consumer run.

## Work log

- 2026-12-06 · Architect and independent Verifier. Reproduced two losses on new invented files.
  Docling moves a Word picture ahead of its enclosing text and drops the authored decimal display
  of a cached workbook result. The Verifier accepted preallocation limits for workbook padded
  ranges and the PDF worker's actual intermediate raster scales. Implementation is authorized by
  the product format qualification task and starts in the isolated comparison.
- 2026-12-06 · Implementers and independent visual Verifier. Qualified the opt-in format
  adapters, traced the allocation limits and corrected the narrow PDF admission errors. An
  unrelated escaped name in a compressed PDF stream had caused a false hold. Malformed PDF
  now has the ordinary stable reason code. The focused HTTP check confirmed both fixes.
  Deviations: the first paid visual request exercised the ordinary Word route because its
  policy limited the source to picture 1. A fresh local policy capture established the candidate
  route before the second paid request. The two real calls total USD 0.0001964816. A new live
  consumer replay remains held where the archived input differs.
