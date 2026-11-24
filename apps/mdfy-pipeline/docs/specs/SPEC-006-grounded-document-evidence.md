---
id: SPEC-006
title: Read document credits and attributed statements from the existing conversion passes
roadmap: R-03
status: ready
created: 2026-11-20
updated: 2026-11-20
---

## What we build

The section map already provides navigation and literal keywords. People mentioned in the catalog have no authorship role, and a consumer must interpret prose to recover who did or asserted what. The owner requested reusable evidence across subject areas and genres.

Use the existing discovery call to identify the document's explicit title, credited authors and date as written, plus a small optional list of salient claims per section. A claim carries subject, relation, object, attribution and evidence. The relation and attribution are phrases in the source language. Preserve direction, conditions, uncertainty, negation, and whose perspective or fictional world is represented. An instruction, observation, quotation, narrative event or proposition may be useful. A section may yield zero claims. No domain vocabulary, character name, filename, topic-based dispatch or mandatory theory of the text determines these fields.

Code resolves evidence to an exact quote, page ordinal and half-open UTF-8 byte range in the unmarked base body. Native quotes must lie within the contributing section and one eligible native span. A unique match after layout-whitespace normalization may recover the original spelling and whitespace. Drop ungroundable optional records and count them in the log. Closed-schema violations remain visible failures. Collect supported document credits across all windows. A person mentioned or cited is insufficient to establish authorship. Preserve approximate dates as written. Omit unknown or conflicting scalar values rather than infer a date or choose an arbitrary title.

Use the existing page-reading call for information visible only in an image. Its evidence points into the accepted local description or transcription with source `page_model` and the image page ordinal. This is evidence of what the model read. Keep all visual text and claims out of text-model calls. Page-only processing exposes the evidence even when no section map can be produced. With a full map attach visual claims to their containing section. The final YAML exposes `evidence_version`, `document_credits` and section `claims`. An absent document field means unknown. Knowledge OS can resolve a statement against the exact returned note version before deciding how to represent it in its graph.

## Acceptance criteria

### AC-1 · Credits distinguish the document from the people and works it mentions

- **Verified by:** Submit fictional technical, literary and sparse material through the running service with the configured model. Inspect the returned YAML and source passages.
- **Passes when:** Explicit credits, including an approximate date when supplied, have supporting text and correct locations. Character names and referenced people do not become authors. Unspecified author and date remain absent.
- **Trace:** Count accepted and omitted evidence records without exposing their text.

### AC-2 · Attributed statements resolve to their own source

- **Verified by:** Extract different forms of statements in the genre fixtures, and exercise an invalid quote, nested source instructions, repeated material and Unicode offsets.
- **Passes when:** Each published quote can be sliced from the base body, with correct section and page. The result keeps meaningful participants, direction and attribution. The anonymous sparse fixture can return empty claims. A false quote cannot enter the published evidence.
- **Trace:** Correlate discovery, validation and publication with the durable unit.

### AC-3 · Visual evidence is usable without expanding model access

- **Verified by:** Inspect a scan and a mixed page in isolated processing and capture the model requests.
- **Passes when:** Visual statements point to accepted page-model text with its own provenance. Mixed native and visual quotes remain distinguishable. Model selection, eligible text policy, number of passes and retry behavior are preserved.
- **Trace:** Page request count, optional evidence count and describe outcome identify the processing route.

### AC-4 · The ordinary caller receives one verifiable Markdown file

- **Verified by:** Process the previously authorized book in a fresh watched-folder instance, compare the source, stored and exported results, and check the older export remains readable.
- **Passes when:** One file exposes grounded bibliographic credits and an attributed claim, including a later passage. All anchors, byte ranges and host note hashes verify. Existing versions and model-free behavior remain usable.
- **Trace:** Link both finished units and the verified note digest to the same epoch.

## Scope of change

PDF reading, the existing page and discovery calls, optional YAML metadata, packaging, tests, acceptance scenarios and project records. Source ownership and model authorization remain as agreed. Actual graph writes, indexing, new file formats and the MCP interface stay in their existing project homes.

## Open questions

Independent review complete. Byte verification establishes the quote and its location.
Genre fixtures verify the model’s interpretation of the document credits and attributed
statements; literal matching alone cannot establish semantic entailment.
