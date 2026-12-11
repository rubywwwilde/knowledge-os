---
id: T-109
title: Qualify Docling for standalone images
status: done
roadmap: R-03
spec: SPEC-087
created: 2026-12-06
updated: 2026-12-06
---

## Goal

Qualify the standalone image variants in the opt-in Docling comparison. Verify original picture
ordinals, display-space coordinates, resource caps, source byte ranges and the actual authorized
visual role separately.

## Acceptance criteria

- [x] AC-1 · Exact watched image attempts and receipts
- [x] AC-2 · Original image ordinals, transforms and resource limits
- [x] AC-3 · Source OCR geometry and legal handoff
- [x] AC-4 · Verified full-frame visual request
- [x] AC-5 · Separate supported, held and refused outcomes

## Evidence

- The pinned local IMAGE backend produced one page, three OCR cells and source boxes on an
  invented image. The [ready specification](../../docs/specs/SPEC-087-qualify-docling-for-standalone-images.md)
  records the fixture digest and the difference between this probe and comparative acceptance.
- The independent specification Verifier exercised the unchanged boundary owner on two
  original units with identical output. The assembled OUT passed with separate ordinal
  boundaries. A fragment spanning both units was refused.
- The [paired HTTP scenario](../../scenarios/check_docling_image_comparison.py) verified 216
  observations. Four more enrolled directly adjacent repeated TIFF pages and an empty third page.
  The independently opened stores agreed with each reported terminal and digest.
- The candidate retained the second-page code `7341-KESTREL`, each original frame ordinal and
  each eligible transformed bounding box. The unchanged assembler and strict check preserved the
  exact body on the adjacent repeated and empty-page case and refused both missing boundaries.
  Pre-worker guards held the deliberately oversized cases. In 56 candidate epochs the verified
  base remained available with a handoff hold because HybridChunker yielded no usable proposals.
- Capture checked scan and the same picture's previously accepted transcription in describe.
  The independent live check verified one full 1,200 × 820 PNG transcribed by Flash through
  Wafer, with no context and a separate exact reading range. One call cost USD 0.0001874448.
  The live describe attempt stayed within the local relay and no second request reached a provider.

## Work log

- 2026-12-06 · Architect and independent Verifier. Accepted the revised pre-worker geometry
  budget, restricted-input bypass, full-frame visual authorization and ordinal isolation.
  Implementation starts under the product format-qualification authorization.
- 2026-12-06 · Implementers and independent Verifier. Completed opt-in qualification and
  confirmed the standalone source binding with a positive Flash receipt. The worker ran
  network-isolated and metadata stripping, safe dimensions, and exact crop provenance
  were checked against the invented sources.
  Deviations: candidate handoff remains held when proposals are missing. One live scan received
  a provider response. The local capture checked describe with accepted same-unit transcription.
  The matrix records its consumer coverage separately. No default was switched or committed.
