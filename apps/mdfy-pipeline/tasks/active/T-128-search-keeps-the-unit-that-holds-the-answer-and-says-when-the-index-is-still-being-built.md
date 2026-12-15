---
id: T-128
title: Search keeps the unit that holds the answer, and says when the index is still being built
status: active
roadmap: R-07
spec: SPEC-068
created: 2026-12-15
updated: 2026-12-15
---

## Goal

Search keeps at most 3 units of a note before the reranker sees them. That drops the passage that answers a question
when it is the fourth or later unit of its note, as M1's term sheet showed. This task changes the cap, measures search
and the answers before and after (M1 included), and makes search and its answers say when the index is still being built.

## Acceptance criteria

Set by SPEC-068's Amendment 1.

- [ ] AC-11
- [ ] AC-12
- [ ] AC-13
- [ ] AC-14
- [ ] AC-15
- [ ] AC-16
- [ ] AC-17
- [ ] AC-18
- [ ] AC-19
- [ ] AC-20

## Evidence

## Work log

### 2026-12-15 · Orchestrator · opened
- The product session's decision of 2026-12-15: the per-note cap is line 2's next task, after T-119's commit. The
  spec is an amendment to SPEC-068, read by a Verifier before any code. A before/after search-quality measurement covers
  M1. The task also decides how search and answers say the index is still being built. The paid measurement's estimate
  goes to the product session before any run; it falls outside the spend cap of T-119's measurement.
- An Architect (Opus) is drafting Amendment 1 and DEC-094.

### 2026-12-15 · Orchestrator · the spec is ready; the build starts
- Amendment 1 and DEC-094 drafted by the Architect (Opus): rerank before the per-note cap, the answer's line when the index
  was still being built, and the before/after measurement with its cost in two parts (the charge, and the judge's estimate
  apart).
- Read twice by a Verifier (Opus): 3 blocking points in the first reading (the reranker tests at `units_per_note` 1, the
  page's line for `no_passages`, M1's evidence), all fixed; `ready` at the second reading.
- M1's evidence (the planning session, one search, charge USD 0.0011): the term sheet's section 4 is 15th of 29 units by
  fused score, inside the reranker's 20, and the reranker put it first.
- Two Sonnet implementers started: the search child's ranking with its tests and docs; the two measurement tools.
