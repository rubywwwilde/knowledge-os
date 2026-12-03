---
id: DEC-075
title: The header that holds everything Enrich knows is compact section map version 6, speech guide version 5 and PDF fact version 2; earlier versions are read by their own rules and moved only by `again`
status: accepted
date: 2026-12-03
decided_by: architect
---

## Context

The owner decided on 2026-12-03, at the product level, that the new note form is "one format change
with a new version: earlier notes are read by their own rules and moved by `again`"
([T-089](../../tasks/done/T-089-the-note-header-holds-everything-enrich-knows.md)). Three writers
produce enriched notes today, each with its own marker:

- the shared fragments writer (native text and Markdown, the direct summary, DOCX, pictures, PPTX,
  XLSX, CSV, HTML, EPUB, the development Docling route) writes `section_map_version: 4`
  (`evidence_version: 2`); readers still accept 3;
- the speech writer writes `speech_guide_version: 3`; readers accept 1, 2 and 3;
- the PDF writer writes `section_map_version: 1` with `fact_version: 1` (`evidence_version: 1`).

An archived, never committed candidate that removed Brief (the product layer's decision of
2026-12-02 archived it) used `section_map_version: 5` and `speech_guide_version: 4` with a different
grammar: one summary, `## Contents` then `## Outcomes`. Its tests and notes from its trial runs may
exist outside the repository. The tests on `main` use `speech_guide_version: 4` as the example of an
unknown version that every reader refuses.

## Options

1. **Reuse 5 and 4.** Contiguous numbers. A stray candidate note would be read by the new grammar
   and refused for the wrong reason or, worse, partly read; the tests that pin "4 is unknown" all
   change. Lost.
2. **One new marker for all families** (`note_header_version: 1`). Uniform, but every reader already
   dispatches on its family's own marker; a second marker beside the first gives two sources of
   truth per note and still needs the family markers to move. Lost.
3. **Next free number per family, skipping the candidate's.** Compact `section_map_version: 6`,
   speech `speech_guide_version: 5`, PDF `fact_version: 2` (its `section_map_version` stays 1,
   `evidence_version` stays 1). A candidate note is refused as an unknown version; the tests that
   refuse 4 keep their meaning. The gap is documented here. Chosen.

## Decision

Option 3.

- The writers produce only the new versions: compact 6 (with `evidence_version: 2`), speech 5,
  PDF fact version 2.
- Every reader accepts an explicit list: compact 3, 4 and 6; speech 1, 2, 3 and 5 (and the base note
  without a version); PDF fact versions 1 and 2. Compact 5 and speech 4 are refused as unknown.
- An earlier note is read by its own rules, byte for byte as today. Nothing rewrites a stored note
  in place; `again` describes the source anew and publishes the new version.
- Numbers 5 (compact) and 4 (speech) stay unused, so they never mean two grammars.

## Consequences

- Each reader carries one more branch; the older branches are frozen and their golden fixtures stay.
- A reader that dispatches by a range (`>= 4`) is a defect; dispatch is by the list above.
- The archived candidate's notes, if any exist, are refused and can be moved by `again`.
