---
id: DEC-018
title: The page model names a picture's kind and returns checked structure; code renders Mermaid, tables or prose
status: accepted
date: 2026-11-23
decided_by: owner
---

## Context

The first runs on the owner's real pictures showed one prose description fitting some pictures badly. A box-and-arrow diagram's connections came out as long prose. A labelled illustration's legend appeared twice, after a grid of bare callout numbers. Wordless drawings were well served by prose. The owner chose a form for each kind of picture: [Q-024](../archive/OWNER.md), answer (translated) "Yes, hand it over." [SPEC-014](../specs/SPEC-014-standalone-pictures-and-scans.md), section "Amended for picture kinds", specifies it.

## Options

Criteria:
- one mechanism for every picture (standalone images, DOCX, PPTX and later PDF);
- nothing in the note that code has not checked against what the model read;
- bytes that re-derivation reproduces;
- no more than two requests per picture;
- existing PDF requests unchanged.

1. **The model returns the kind and structured data in a closed schema; code checks it against the transcription and renders it (chosen, the owner's option).**
   - A diagram becomes a Mermaid `flowchart` with ids, order and escaping fixed by code.
   - Callouts and charts become Markdown tables.
   - A scene becomes prose, and a text scan keeps only its transcription.

   Labels, names and values must occur in the accepted transcription, or they are dropped and counted. What fails as a whole falls back to prose, visibly.
2. **The model writes Markdown or Mermaid itself.** Fewer lines of code, but its syntax can break the note or close a fence, its labels cannot be checked item by item, and its bytes cannot be reproduced from stored data. It lost.
3. **Keep one prose description.** The owner declined it.

Sub-choices within option 1:
- **The new request replaces `mixed` as the second request for a picture,** selected by the caller. `scan` and `mixed` stay byte-identical, so PDF's goldens and pinned digests hold until PDF opts in. A third request per picture lost on cost.
- **The accepted transcription is sent with the describe request**, as data from the same picture to the same recipient. The model can then copy labels exactly, so fewer are dropped. Leaving it out lost, because the check against the transcription would then drop more true labels.
- **The occurrence check** works in one match form: NFC, soft hyphens and zero-width characters removed, dashes unified, whitespace collapsed, case-folded as `_normalize` does, and line-end hyphenation joined or kept. A match touched by a letter, mark, digit or `_` is refused, so a label `a` or a value `12` cannot match inside a longer word or number. What is rendered is the matched span of the transcription, not the model's spelling, so case-folding cannot put a form in the note that the picture does not show. Keeping case in the match lost after the reading: it diverged from `_normalize` and dropped true labels the model re-cased.
- **The legend is shown once.** With a callout table, one legend block is replaced by the table: the region of the transcription made only of row matches (`number, separator, name`, found across wrapped lines and markup) in table order, plus punctuation and markup. Nothing outside it is removed, apart from lines made only of table numbers. Rows outside the block stay and are counted. The provenance keeps the whole transcription, and the table holds the same text verbatim. Keeping both copies lost: that was the defect. Matching whole lines lost after the reading: wrapped items and two items per line would keep the legend twice. Removing every matching span lost at the confirmation: it cut callout mentions out of running prose and picture labels. Leaving names out of the table lost: the table would no longer be readable alone.
- **Evidence stays with the transcription.** The describe answer carries no claims. Transcription claims and credits are re-grounded in the merged transcription, and those that no longer ground are dropped and counted.
- **A reading stores the answer as returned.** Re-derivation re-runs the checks, the fallback decision, the rendering and the merge, so a stored structure the transcription does not support cannot pass.
- **Checking Mermaid.** A module validator of the emitted subset runs in the tests. Mermaid 11.4.1 itself parses each block in acceptance, from an install outside the repository: measured on 2026-11-23 in scratch, it parses the subset with Cyrillic, groups, edge labels and the escapes, and rejects a broken block. A pinned JavaScript parser in the module's dependencies lost: it is a 140 MB install for a check.

## Decision

Option 1, with the sub-choices above. The checker, the renderer (`visual_render.py`, which the PPTX specification may reuse for its connectors) and the legend merge are module code. The describe prompt, the schema and the opt-in belong to the shared picture reading, so their home and timing wait for the contract owner's ruling.

## Consequences

- A picture note can hold a Mermaid block or a table.
- A reading is stored as checked structure, and re-derivation renders it again, so a change to the renderer changes the bytes and needs a criterion.
- Items the model saw but the transcription lacks are dropped. Wordless diagrams therefore fall back to prose.
- `drawn` in a callout table is the model's observation, not checked by code.
- Until the ruling lands, the model part of the new criteria waits.
