---
id: T-074
title: Compare Terra and Luna on one-call short-source summaries
status: done
roadmap: R-04
created: 2026-11-28
updated: 2026-11-28
---

## Goal

Test whether changing only the model improves the one-call source-linked Summary
on the short frozen set, and compare both models with the working Enrich candidate.

## Acceptance criteria

- [x] Reuse the eight frozen sources and the full Luna request payload. Change
  only the model to Terra and verify one actual model send per source.
- [x] Grade the three routes blind on the same 40 checkpoints. Record partial
  answers, omissions, distortions and exact quote bindings separately.
- [x] Retain the evidence and qualify the comparison as one result per source
  and route, with the Enrich and Luna comparators taken from earlier runs.

## Evidence

Independent verification matched the captured Terra and Luna request payloads
field by field. Only the model differed. Both carried the same complete source
bytes for all eight cases. Each direct run recorded one actual HTTP send and
one HTTP 200 response per source.

| Measure | Direct Terra | Direct Luna | Enrich candidate |
| --- | ---: | ---: | ---: |
| Full / partial / omitted / distorted checkpoints | 38 / 2 / 0 / 0 | 32 / 6 / 0 / 2 | 38 / 2 / 0 / 0 |
| Actual model sends | 8 | 8 | 29 |
| Median elapsed time per source | 9.024 s | 6.508 s | 70.223 s |
| Exact source quote bindings | 57 | 67 | Unavailable |

Terra preserved both Gateway distinctions that Luna strengthened: the
benchmark before freezing the spec was a preference and the health endpoint
was a recommendation. Terra's partial answers omitted the bent spring in
Fiction and left the hypothetical framing implicit in Philosophy. The same
archived Enrich Summary scored 38 full answers on this blind pass, down from
39 in the [earlier Luna comparison](../done/T-073-compare-one-call-direct-summary.md).
The Technical checkpoint moved from full to partial because the wording
leaves it ambiguous which export owns the staging file removed on restart.

The research archive retains the frozen questions, source bytes, requests,
HTTP traces, responses, blind grades and per-case comparison. Exact byte and
line matches establish where a quote appears. Semantic support was assessed
separately. The Enrich Summary projection lacked per-statement citations.

The comparison uses one result per route and source on eight short synthetic
texts. Luna and Enrich came from earlier runs. The timing comparison includes
different work because full Enrich also produces other note fields. The sample
does not establish repeatability or quality on longer or real notes. The
experiment ran outside the product path.

## Work log

- 2026-11-28 · Orchestrator. The owner requested the same one-call experiment
  on Terra. Freeze every request field except the model; compare against the
  accepted direct Luna and Enrich candidate artifacts. Keep the product unchanged.

- 2026-11-28 · Orchestrator. Recorded the model comparison in R-04. The
  research archive retains all three outputs, sources, requests and grading.
  Its SHA-256 is `047989ad2df93f298eac003a08a07cca50211ed6b5ed6333648deb389ccff023`.
