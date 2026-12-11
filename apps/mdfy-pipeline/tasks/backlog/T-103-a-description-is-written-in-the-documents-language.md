---
id: T-103
title: A description is written in the document's language
status: backlog
roadmap: R-06
created: 2026-12-04
updated: 2026-12-04
---

> **Frozen (product decision 351, 2026-12-07).** The task was never started; the language check now exists on the Harness route as a remark. Harness Enrich ([SPEC-081](../../docs/specs/SPEC-081-enrich-with-the-harness-and-check-the-note-against-the-source.md)) carries Enrich forward, so no further work is done on this record. It is kept as history; do not build from it.

## Goal

On the local Qwen-class model (T-099's reduced AC-14), a Russian voice note was described in Danish, and a Russian chat's
description held a stray Vietnamese word. The owner's word (relayed by the product level, translated): "I like the
proposal, only I would not run 15 files — maybe one large one, or two." So: a model-agnostic check that a description is
in the document's language, with the request asked again otherwise; then the local model on one or two large invented
files where Flash fails, compared with Flash and Terra. Terra's requests stay byte-identical. Started after T-102.

## Acceptance criteria

- [ ] A specification, read by a Verifier: how the document's language and the description's are told apart, model-free.
- [ ] Built and reviewed; Terra byte-identical.
- [ ] The local model on one or two large invented files where Flash fails, compared with Flash and Terra.

## Evidence

None yet. The cases: `qwen-six-files-report.md` beside T-099's evidence, outside this repository.

## Work log

- 2026-12-04, orchestrator: created at the owner's word relayed by the product level; waits for T-102 and for the
  account's weekly limit (reset 2026-12-06).
