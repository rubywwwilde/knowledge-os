---
id: T-001
title: Read a host PDF version in place
status: done
roadmap: R-01
spec: SPEC-001
created: 2026-11-20
updated: 2026-11-20
---

## Goal

Reuse the donor PDF reader and note renderer inside the Python module. Cover one text-layer PDF with an extensionless name, then damaged or changed input. Read the host version in place under DEC-002.

## Acceptance criteria

- [x] AC-1 of [the first PDF specification](../../docs/specs/SPEC-001-first-pdf-from-the-host.md).

## Plan

Start from the reader and detection paths named in SPEC-001. Record the donor revision and any uncommitted pieces selected. Use the reader through its public Python entry point on a fictional file. Set up the package and its minimal runtime dependencies in the module; record the real command in AGENTS.md and add its code paths to the map.

## Evidence

**AC-1 accepted.** The independent verifier exercised the installed module on base revision
`197aabd` through `read_host_pdf` using Python 3.14.4, PDFium 5.14.0 and PyYAML 6.0.3.
The extensionless fixture returned the expected sentence and YAML identity. The SHA-256
observed at the PDFium boundary matched the independently hashed host file, whose path,
inode and bytes stayed unchanged. An inherited macOS policy denied all filesystem writes
from the reader and its descendants. The caller received Markdown and the operation trace
through pipes.

The damaged PDF returned `malformed_pdf`. A wrong digest, atomic file replacement before
the read, and same-inode byte changes at the entry and return of the buffered read returned
`source_changed` without reaching the parser. These race probes bracketed the buffered
read. The verifier did not suspend a single kernel read syscall midway. The missing path,
symlink and named pipe were refused safely.

The normal operation `245d212c777649df8ad634a14c8fcf95` and the damaged-file operation
`a7caa51fcb2d4379861cf2c81d88bef2` each had a correlated trace with stage, reader,
digest and outcome. The public caller emitted page counts only with `--debug`.
See the [recorded scenario](../../scenarios/T-001-read-a-host-pdf-in-place.md) for exact
answers, trace examples and source readback. The independent run of the module's
pytest suite passed all 10 tests.

## Work log

- 2026-11-20 — Orchestrator: First in R-01, selected for the next implementation session. No code or acceptance evidence yet.
- 2026-11-20 — Implementer: Added the public read-only PDF reader, driven by the scenario caller. Adapted PDFium text-layer extraction, the PDF page limit, and YAML note rendering from Memory OS at `360fec7`. No uncommitted donor code was imported. Applied the donor's default 50 MiB conversion limit and a two-million-character extraction limit. Source identity is checked around conversion and PDFium parses the exact bytes passed to SHA-256. Independent verification remains pending.
  Deviations: none
- 2026-11-20 — Verifier: Accepted AC-1 on the installed runtime. The I/O boundary, source readbacks and correlated default and debug traces matched the specification.
