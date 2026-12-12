---
id: DEC-005
title: Admit watched TXT and Markdown through one digest-bound text route
status: accepted
date: 2026-11-20
decided_by: architect
amended_by: DEC-084
---

## Context

The owner chose TXT and Markdown as the next input slice from a Knowledge OS watch through enrichment in Q-002. The watch knows the placement name, while the host submits an extensionless blob named from its digest. Plain prose can be identically valid TXT and Markdown, and the pipeline has one receipt per digest. The Memory OS donor reads named intake copies and uses the original names for route and fallback metadata. This pipeline reads the host version in place under DEC-002.

## Options

- Infer text from any decodable blob. The HTTP request would stay unchanged, while ordinary configuration files, structured text and extensionless bytes could become candidates for model dispatch.
- Persist separate TXT and Markdown kinds from the placement suffix. The two kinds would give different results for the same digest, or require the first alias submitted to choose the behavior for both.
- Use the placement suffix only for the watch's text candidate signal. Send that signal together with the expected digest. Use one validated text route with common normalized body and enrichment rules for both suffixes. This adds one backward-compatible request option pair and keeps a single result per version.

## Decision

Use the shared text route with an explicit candidate signal and expected digest. The service validates source bytes and scope before model use, gives PDF signatures precedence and keeps the ordinary path-only HTTP behavior. Treat a leading source front-matter block as opaque local source. Its fields cannot alter the generated YAML or authorize dispatch. Describe accepted text through the bounded existing discovery and reduction flow, and give its sections and attributed evidence byte positions in the normalized source body. See [SPEC-007](../specs/SPEC-007-watched-text-and-markdown.md) for the exact contract.

## Consequences

A trusted watched name selects a candidate for inspection. It contributes neither a second item identity nor title or other catalog metadata. Older unknown receipts can acquire the text route through one verified promotion while keeping their receipt and processing history. A valid Markdown source with unsafe marker boundaries or text requiring a legacy codec still has the explicit outcomes specified for the slice. Source selection and permission for a private model run remain separately recorded in Q-003.
