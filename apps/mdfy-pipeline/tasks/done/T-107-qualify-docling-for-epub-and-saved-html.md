---
id: T-107
title: Qualify Docling for EPUB and saved HTML
status: done
roadmap: R-03
spec: SPEC-085
created: 2026-12-06
updated: 2026-12-06
---

## Goal

Qualify original EPUB, HTML and HTM bytes on the isolated Docling route, preserving the source
chapter and element positions and the existing local document contract. Attribute separate
visual and downstream results to the exact inputs and report each remaining hold.

## Acceptance criteria

- [x] AC-1 · Both arms receive the original and authenticate the result
- [x] AC-2 · EPUB keeps its chapter, table and asset locations
- [x] AC-3 · Saved HTML and HTM retain visible, addressed material on the qualified fixtures
- [x] AC-4 · Bounds, inert resources and handoff failures are observable
- [x] AC-5 · A separate visual reading can be attributed to an original slot
- [x] AC-6 · Qualification identifies the exact downstream evidence and held variants

## Evidence

- The [ready specification](../../docs/specs/SPEC-085-qualify-docling-for-epub-and-saved-html.md)
  distinguishes the prior strict resource replay and local long-table checks from the new EPUB
  adapter and separate visual proof. Its current consumer probe shows the need for a distinct
  chapter heading path in local handoff metadata, including for unheaded chapters.
- The [stable scenario](../../scenarios/check_docling_web_comparison.py) passed 107 observations,
  covering cold and repeated EPUB, HTML and HTM conversion over authenticated HTTP. The Verifier
  independently matched 106 terminals in the main run and two more in a same-process recovery
  check. One mismatched digest was refused before creating an item. The locally recorded runtime
  and scenario fingerprints were stable.
- An independent check verified the EPUB member digests, original intervals, rendered positions and
  chapter boundaries. The real local assembler rejected the loss of each mandatory chapter start.
  It restored the committed source byte for byte on valid inputs. The current long-table oracle
  matched both readers cell by cell, and the local strict check protected the entire table.
- Eleven local visual calls checked picture placement and retry behavior, including the EPUB
  sibling contract. Separately, the approved Flash route returned two abstentions for the first
  HTML diagram. A second invented HTML raster with readable labels returned all three written
  lines on one Wafer request. The checked calibration value `60247` was absent from the source
  context and present in the raster. The reading occupies bytes [253, 324) at its original slot.
  Three actual requests cost USD 0.0005218684 in total.
- The new normalized HTML resource candidate has a different `SOURCE` from the archived consumer
  input. Its strict local handoff passes, and archived consumer acceptance does not carry forward.
  The long table's real segmentation-window edge and the standalone aria-only prose policy remain
  held. The live positive visual evidence applies to the one labelled HTML slot. EPUB visual
  evidence is local. These dispositions and resource figures are in the retained evidence bundle.

## Work log

- 2026-12-06 · Architect and independent Verifier. Confirmed the pinned Docling backend reads
  HTML, HTM and XHTML and needs the existing package reader for EPUB. Inspected the retained
  original and reader receipts. The Verifier accepted corrected chapter boundaries, recipient
  and cost rules, and evidence reuse. Implementation follows with default routing opt-in.
- 2026-12-06 · Implementer and independent Verifier. Implemented the isolated `local-web` mode and
  verified the exact inputs, SQL terminal state, chapter and asset coordinates, strict local
  handoff, and the separate approved Flash proof. The first visual preflight priced two logical
  requests without reserving two provider attempts for each. The follow-up counted both possible
  attempts and the USD 0.0002594635 already spent, with a total ceiling of USD 0.0096418635. The
  trial's actual cost stayed inside the approved envelope. This closes the scoped qualification.
  Deviations: the standalone aria-only prose variant and live consumer window remain held as
  specified. No format default was selected and no commit was made.
