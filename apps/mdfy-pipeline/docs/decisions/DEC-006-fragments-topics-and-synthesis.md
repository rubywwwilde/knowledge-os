---
id: DEC-006
title: Keep physical fragments separate from thematic navigation and synthesis
status: accepted
date: 2026-11-20
decided_by: architect
---

## Context

In the current text route, each discovery window must start a section and each section becomes a visible Contents row. Keyword validation requires literal strings even where the passage has no useful keyword. The reviewed transcript accumulated 108 rows across 11 windows and left follow-ups hard to locate. The same note needs to remain a verifiable source for machines and a readable guide for people. Themes can recur after unrelated material, including across discovery and reduction boundaries.

## Options

- Tune prompts and keyword selection within the existing flat map. It preserves current note consumers but still makes each physical boundary public navigation and cannot make a single chapter point to disjoint passages.
- Replace the physical map with thematic chapters and move or copy source passages beneath them. It makes themes easy to scan but breaks source-order and exact byte coverage or duplicates the body.
- Preserve physical fragments and publish a separate reference-based chapter list and synthesis. It supports exact source recovery and returning themes but adds versioned fields and cross-reference validation.

## Decision

Use a versioned fragment map and a separate thematic layer in new native text notes. Chapters cite existing fragment anchors in source order. Whole-source synthesis carries evidence and attribution across processing groups and puts supported outcomes in the visible note. Concepts may be supported paraphrases. A source mention stays an exact native quote. Source shape and substance determine chapter granularity. See [SPEC-008](../specs/SPEC-008-fragments-topics-and-synthesis.md) for the contract and acceptance gates.

## Consequences

PDF and previously stored text notes keep their existing version and render. Readers that inspect YAML dispatch on `section_map_version`. A text reprocess produces the new contract through the existing attempt lifecycle. Publication has to validate both source reconstruction and semantic references. Independent acceptance must judge whether the linked evidence supports the synthesis, including attribution, persuasion versus assent, conditions and unresolved commitments. Private acceptance remains isolated and source-authorized.
