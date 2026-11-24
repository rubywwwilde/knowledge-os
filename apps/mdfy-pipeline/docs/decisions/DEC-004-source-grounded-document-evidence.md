---
id: DEC-004
title: Extract attributed evidence during the existing PDF calls
status: accepted
date: 2026-11-20
decided_by: owner
---

## Context

The owner wants downstream chunking and graph updates to reuse what the pipeline already read. A topic summary and keyword list can identify a passage while omitting the participants or direction of a relationship. The reader may bring a technical manual, fiction, correspondence or a text on any subject.

## Options

A second model pass over the document could recover missing details at additional cost. A controlled vocabulary for each subject would require new routing and maintenance as topics change. The existing page and section-discovery calls already see the authorized material from which they can collect evidence.

## Decision

Record explicit document credits and a small number of source-supported statements in those existing calls. Use free-text relations and preserve the speaker, point of view, conditions and uncertainty. Let code identify the supporting bytes and keep native passages distinguishable from the page model's reading of a figure. Unknown credits and unsupported statements may be absent.

## Consequences

The returned Markdown gives consumers reusable evidence. Interpretation and identity resolution across documents remain the responsibility of the downstream consumer. A quote and a byte range allow verification of what was extracted. They do not establish that an author's assertion is true.
