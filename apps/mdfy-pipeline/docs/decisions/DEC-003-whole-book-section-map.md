---
id: DEC-003
title: Prepare the complete converted PDF with paired section tags and a canonical table of contents
status: accepted
date: 2026-11-20
decided_by: owner
---

## Context

The current PDF description reads a prefix of the eligible source. The owner selected the same previously authorized PDF to judge whether the next slice captures material across a book.

Memory OS donor Q&#45;027 and T&#45;055 explored model-selected boundaries with code validating them against invented material. T&#45;055 supports trying anchored titles and summaries, and Q&#45;028 leaves evidence on coherent book chapters open. Donor DEC&#45;128, DEC&#45;129 and SPEC&#45;004 describe consecutive input parts and reducing part descriptions in rounds. Donor SPEC&#45;021 keeps conversion and description as separate steps and removes search and graph from the pipeline's remit.

## Options

Keep prefix description and add navigation mechanically. That would preserve cost and latency but leave late themes out of the model's view. Describe raw text in windows while independently making a TOC. That would need a second source-text pass, and the global header and published map could disagree. Make the canonical TOC in one section-discovery pass over consecutive windows, then use the complete TOC for the global description. That gives the header and navigation a shared basis and allows both passes to be bounded.

## Decision

The next slice takes the third option. Preserve the complete converted text between paired tags. Give each section an ID also present in the TOC and a navigable anchor to the source span. Render the contents in Markdown from the same canonical entries. Choose boundaries and extract title, summary and grounded keywords in the same model pass. Generate the whole-book description from the complete TOC, with successive reductions if it is too large for one request. Leave actual indexing and graph construction to later work.

Use the existing text-model authorization for eligible native source text across the selected PDF, including text beyond the old prefix. Keep the prior page-model authorization and text-role exclusions. Use the same PDF for future acceptance and keep its identity, excerpts, exact allowlist and machine-local paths out of the host repository. Approval here covers specifying the slice.
