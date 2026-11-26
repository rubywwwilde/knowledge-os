---
id: T-063
title: Accept local HTML and EPUB originals on development
status: done
roadmap: R-03
spec: SPEC-053
created: 2026-11-26
updated: 2026-11-26
---

## Goal

Read local HTML and EPUB through the normal upload and watched-folder paths on development.
Publish a source-grounded guide while keeping each picture reading at its original position.

## Acceptance criteria

- [x] AC-1
- [x] AC-2
- [x] AC-3
- [x] AC-4
- [x] AC-5

## Evidence

The development checkout was `dev` at `a801cc4265ca70815f173499833435245c1c6adf` plus the verified V2 working changes. Before the change the original HTML and EPUB entered the Lake but showed **Not supported**, with `unsupported_source` and no note. The final browser run matched all 12 runtime files in the V2 handoff. The [repeatable scenario](../../scenarios/T-063-accept-local-html-and-epub-on-dev.md) describes the independent checks and their limits.

- **AC-1.** Both original uploads reached **Ready**. Chrome, the service API and a read-only SQLite copy agreed on the final Markdown digest at epoch 0. The Lake bytes matched the original SHA-256 for each file. A separate fresh watched folder processed the Hemlock `.htm` alias and original EPUB with the same converter setting.
- **AC-2.** The original HTML and EPUB tables, chapter order, captions and labeled figure positions survived. Juniper's one visual request read the pixel-only code and flow. EPUB's second mixed request, after a copied paragraph was rejected, read the colors and arrow direction. Each request's decoded pixels matched the original. Controlled probes verified mixed-to-scan after abstention, terminal refusal after two copies, and refusal of an empty placeholder. Regression probes covered inline pictures, a table in a block quote and an image-only table.
- **AC-3.** The common Brief and Contents used native evidence. Each Contents link resolved once in the saved Markdown. Description made zero visual calls for either note. The text-role ledger excluded image bytes and the controlled picture marker. The changed-provenance and restricted-source regressions refused model dispatch. The final browser run used genuine local picture responses and controlled native-text enrichment.
- **AC-4.** An observed loopback listener and a valid external file sentinel yielded in-place external-resource reasons. A missing file and invalid bytes yielded distinct markers. External references and active content were absent from actual Pandoc input, with zero listener or model requests. Converter configuration and archive guards passed their regressions. In the watched-folder run a malformed EPUB failed, then both valid originals converted and were described.
- **AC-5.** With forced text-model refusal after successful picture reading, both rows showed **Not enriched** and the stored reason was `model_refused`. The base Markdown remained byte-identical in Chrome, the API and SQLite, including the table and picture reading. The description units made zero visual calls.

**Supplemental cloud replay, 2026-11-26.** A separately authorized Chrome run used the same 12 V2 runtime files and the same two fictional originals. Both uploads reached **Ready** with OpenAI `gpt-6.1-terra` in both roles. Each conversion made one picture request. Each Enrich made three text requests and zero picture requests. Chrome, the API and independently read SQLite agreed on both note digests, and all stand ports closed.

## Work log

- 2026-11-26 · Orchestrator. Reserved the task and specification, recorded the existing
  Docling pilot diff, checked both original files through a local converter, and handed the
  ready specification to the Implementer.

- 2026-11-26 · Implementer. Added the shared filename rules, durable HTML and EPUB
  conversion and common description. Pandoc reads sanitized markup from stdin. The EPUB
  spine and expected embedded raster bytes are read from the checked archive in memory.
  Conversion sets limits of 32 MiB for original bytes, 2,048 EPUB members, 96 MiB expanded
  package size, 24 MiB per member, 12 MiB for sanitized input and converter output, and
  30 seconds for Pandoc. A picture that returns copied neighboring prose gets one mixed
  retry with a diagram prompt and its raster. Ordinary inline paragraph pictures keep their
  position between authored runs. A picture reading in a list or table appears after its
  enclosing Markdown block so the list or table stays readable. Enrich matches the original,
  saved note and eligible spans, then reuses the recorded picture outcomes.
  The locked development environment passed 109 focused tests, including the diagram retry,
  package guards, note replay, provenance refusal, model authorization, HTTP admission and
  legacy Word rendering. Local conversion checked the exact three fictional originals against
  the specified source order. The development candidate went to independent browser verification.

- 2026-11-26 · Independent Verifier. Accepted AC-1 through AC-5 after matching the V2 handoff, original files, recorded Chrome results, request ledgers, traces and independently read SQLite. The locked Python run passed 204 focused cases. TypeScript checks completed and all 736 Vitest cases passed. Four of 69 Playwright cases timed out waiting for the Lake during the parallel run. A fresh full run with one worker passed all 69. This development acceptance included no commit, push or deployment.
  Deviations: the final browser run used controlled text enrichment. The saved Markdown supplied the Contents anchor check. Merged cells flatten, and a picture reading inside a list or table follows its enclosing block.

- 2026-11-26 · Implementer. The merged-cell amendment adds a local
  table profile. Spanning header text repeats in its covered slots.
  Data-cell and picture-only continuations point to the source grid
  coordinates. Picture placement and reading stay singular. Enrich
  receives a contiguous eligible table through an in-cell picture gap.
  Citation ranges still name exact bytes of the saved note. The new
  HTML profile handles implied ends for a head, hidden paragraphs and
  list items, and table cells and rows. Inert and nested scopes keep
  their hidden content. The pre-profile HTML and EPUB bases replayed
  exactly from original bytes and recorded outcomes. The same Word
  fixture reproduced its pre-change Markdown and provenance.
  The frozen locked regression suite passed 252 tests. The opt-in
  worst-case Word memory probe was skipped. Projection covers finite
  positive spans retained by Pandoc.

- 2026-11-26 · Orchestrator. Froze the merge and visibility correction
  with its regression tests and handed it to coordination. Both
  independent reviews found no blockers in the frozen runtime.
  The [recorded scenario](../../scenarios/T-063-accept-local-html-and-epub-on-dev.md)
  preserves the watched-folder, source replay and visible HTML evidence.
