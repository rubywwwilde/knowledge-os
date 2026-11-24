---
id: DEC-007
title: Store native text once and share evidence through local span IDs
status: accepted
date: 2026-11-21
decided_by: architect
---

## Context

The next native text format must serve a person reading a concise guide and a machine reading exact source evidence from the same Markdown file. Version 2 places guide prose in both YAML and visible Markdown and serializes exact quotes at their points of use. Its private trial also exposed gaps in the scope and meaning of several published statements. Packing the same representation into fewer lines would leave both problems in place.

## Options

- Keep the v2 layout and trim quotes or serialize YAML more densely. Existing readers would need fewer changes, but evidence would still be copied and the descending path from a claim to its qualifier would still pass through repeated records.
- Keep a separate machine artifact beside a shorter Markdown note. Each artifact could use a natural format, but an exported note would lose offline evidence recovery when separated from that artifact.
- Keep reversible source chunks in Markdown, make the visible guide canonical for reader-facing prose, and embed one index with shared byte spans. This preserves navigation and offline recovery and requires a version-aware parser and compatible rendering.

## Decision

Select the single Markdown artifact with a small host header, readable guide, one recoverable source body and a compact embedded appendix after the source. Normalize text using the existing contract. Cite half-open fragment-relative UTF-8 ranges through reusable span IDs. Keep evidence for each role and qualification attached to the field it supports. [SPEC-009](../specs/SPEC-009-compact-source-linked-markdown.md) defines the proposed v3 publication and acceptance contract.

## Consequences

Consumers dispatch by the note and evidence versions. Earlier native notes and PDF retain their published shape. New native publication needs validation of the whole reversible representation and field-level references. An offline consumer can project typed source-linked relationships from the published artifact. The verifier measures both byte and line overhead and scores the same private semantic probes used before this change. Private outputs and fixture details stay in private storage.
