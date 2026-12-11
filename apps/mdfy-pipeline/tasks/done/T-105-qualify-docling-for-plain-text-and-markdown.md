---
id: T-105
title: Qualify Docling for plain text and Markdown
status: done
roadmap: R-03
spec: SPEC-083
created: 2026-12-06
updated: 2026-12-06
---

## Goal

Compare the current text reader and a local Docling route for TXT and Markdown on frozen
fictional files. Keep the established decoding and the exact normalized Markdown. Verify raw
byte provenance and the structured Markdown handoff through the normal conversion service.

## Acceptance criteria

- [x] AC-1 · Both modes run against the same frozen sources as their references
- [x] AC-2 · The decoded body and reported original locations are exact
- [x] AC-3 · Literal and structured handoffs preserve the same source bytes
- [x] AC-4 · Failures, local processing and per-format cost are observable

## Evidence

- The [format inventory and accepted specification](../../docs/specs/SPEC-083-qualify-docling-for-plain-text-and-markdown.md)
  distinguish admitted formats, the installed Docling capabilities and adapter work. A local
  probe observed empty Docling provenance for Markdown items and a changed code literal after
  serialization. The exact body and position mapping are explicit acceptance requirements.
- The frozen [acceptance scenario](../../scenarios/check_docling_text_comparison.py) matched all
  64 case attempts and 21 control attempts over authenticated HTTP. Each format had eight fixtures
  across two readers and two epochs. The independent audit checked 84 unique conversion units in
  SQLite. The remaining HTTP 409 refused the claimed digest before creating a unit.
- Both formats qualified on this corpus. Literal TXT emitted exact local `SOURCE` without chunks.
  The UTF-16 Markdown stress fixture retained 13 blocks, 19 Docling references and three actual
  proposals, projected to five contiguous chunks. Independent raw-byte checks covered all 63
  reported candidate ranges, including the controls. The source adapter retained the 14-underscore
  code literal after Docling's serialization shortened it. The unclosed YAML and invalid-proposal
  checks left the verified base readable and returned explicit failed handoffs.
- The stable pass refused source replacement, an unavailable worker, an oversized response and a
  malformed warm response after success. An earlier diagnostic isolated the missing-worker
  attribution and an invalid test launcher. Both were corrected before the stable pass. The
  calibrated local target showed zero reads and an independent socket probe confirmed the worker's
  enforced network denial. Recipient count was zero. The runtime source fingerprint matched at
  start, end and independent recheck.
- The Docling conversion median was 13.575 s cold and 14.512 s on a new TXT epoch, and 13.377 s
  cold and 14.430 s on a new Markdown epoch. The reference medians were 1.5 and 1.5 ms for TXT
  and 2 and 1 ms for Markdown. Sampled peak combined RSS reached 542.3 MiB for TXT and 957.7 MiB
  for Markdown in the candidate, compared with about 54 MiB for the reference. Each candidate
  conversion started a new worker child. The configured sampling interval was 50 ms. The synthetic
  run receipts and full test log are retained outside the module under the product's format evidence.

## Work log

- 2026-12-06 · Orchestrator. Opened the first comparison slice on the owner's instruction to
  begin qualifying the remaining converters. The Architect inventoried active routes and the
  independent Verifier accepted the draft. The Implementer owns the converter change. A separate
  synthetic HTTP scenario will verify both paths. The comparison leaves reader selection opt-in.
- 2026-12-06 · Implementer and independent Verifier. Implemented digest-scoped literal and Markdown
  modes beside the existing reader, with a pinned local worker and canonical-to-raw range mapping.
  The Verifier accepted AC-1 through AC-4 from the stable synthetic HTTP run, correlated logs and
  independent SQLite reads. Worker boundary tests and the module suite passed (3,089 passed, two
  skipped and one deselected). This closes the local TXT and Markdown comparison. The route remains
  opt-in and a format default would require a separate owner decision.
  Deviations: none.
