---
id: T-106
title: Qualify Docling for delimited tables
status: done
roadmap: R-03
spec: SPEC-084
created: 2026-12-06
updated: 2026-12-06
---

## Goal

Compare CSV and TSV conversion on immutable invented sources. Preserve the addressed sheet
contract and trace real Docling table proposals to those addresses and the committed Markdown.
Report the tested envelope and any reference-valid sources it holds.

## Acceptance criteria

- [x] AC-1 · Both aliases and both arms use the same immutable sources
- [x] AC-2 · Decoding, dialect and addressed values survive worker and renderer
- [x] AC-3 · Valid handoffs are owned by the verified table and failures keep their stage
- [x] AC-4 · Reference refusals and candidate bounds remain distinguishable
- [x] AC-5 · Local cost, egress and qualification are measured

## Evidence

- The [ready specification](../../docs/specs/SPEC-084-qualify-docling-for-delimited-tables.md)
  records direct Docling 2.99.0 probes. The native CSV decoder retains source dialect and logical
  record addresses. The worker reads normalized transport and must reproduce each addressed value.
- The [paired scenario](../../scenarios/check_docling_delimited_comparison.py) passed 140 corpus
  attempts and 33 control observations with the same runtime fingerprint. Nine CSV and five TSV
  inputs qualified on both epochs. Eight reference-valid inputs held at an explicit candidate
  limit, and both readers matched the reference refusal on thirteen other inputs. The Verifier
  reconstructed the original addressed values independently and checked 172 durable conversion
  units. The remaining observation refused a mismatched source digest before creating a unit.
- A multiblock TSV produced eight real proposals for a single Docling table. Its local chunk
  contained two protected Markdown tables and an addressed paragraph. The real Harness assembler and
  strict validator accepted a cut between physical blocks and recovered 12,152 source bytes. Both
  rejected a cut within a rendered table. A separate Verifier reproduced these properties on its
  own TSV. Replacement, malformed warm output and receipt identity controls refused stale results.
- An independent socket probe confirmed enforced network denial. The calibrated local target
  observed zero opens. The candidate sent zero requests and materialized zero assets. The median
  cold wall time was 8.135 s in each candidate format, against 29 ms for CSV and 31 ms for TSV in
  the reference. Candidate peak sampled combined RSS reached 1,001.3 MiB, against 109.0 MiB in the
  reference. The stable report, source snapshot and independent check are retained in the product
  evidence outside this repository.

## Work log

- 2026-12-06 · Orchestrator and Architect. Opened the delimited-table slice of the product format
  comparison after the owner authorized work across admitted formats. The Architect froze the
  CSV/TSV route findings and produced the draft for independent review. Runtime work follows a
  ready verdict. The trial is isolated and no format default has been selected.
- 2026-12-06 · Independent Verifier. Required separate ranges for the physical rendered tables
  and paragraphs, and the current consumer's reserved marker check. Both were resolved and the
  specification is ready. The Implementer can start the bounded comparison.
- 2026-12-06 · Implementer and independent Verifier. Added the bounded comparison and source-owned
  item map. The stable synthetic scenario accepted AC-1 through AC-5 through HTTP, SQLite and the
  strict local handoff check. This qualifies CSV and TSV within the tested compact envelope. Large,
  profiled and other out-of-envelope cases retain their explicit held dispositions in this trial.
  A separate default decision remains open. Nothing committed.
  Deviations: none.
