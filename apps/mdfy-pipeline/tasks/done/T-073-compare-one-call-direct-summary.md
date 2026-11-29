---
id: T-073
title: Compare one-call direct summary with the Enrich candidate
status: done
roadmap: R-04
created: 2026-11-28
updated: 2026-11-28
---

## Goal

Measure a single Luna request for a source-linked summary directly from a short
Markdown file. Compare with the working Enrich candidate on the same short
sources before considering a different product route.

## Acceptance criteria

- [x] Reuse the same eight invented sources and 40 frozen questions. Confirm
  that the Python runtime in the research working copy matches the recorded Enrich comparator.
  Send the full raw source and make exactly one model request per direct run.
- [x] Independently grade both summaries against the source. Distinguish full
  answers, omissions, partial answers, distortions, and exact source bindings.
- [x] Record the cost and quality tradeoff and the limits of the comparison.
  Keep the experiment outside the product path.

## Evidence

Eight frozen fictional sources and 40 source-backed Summary checkpoints were
reused. The research working copy matched all 70 non-cache files in the
recorded `memory_os` comparator snapshot byte-for-byte. The comparator
represents the unpublished Enrich candidate. Each direct request contained the
complete source; the transport records show eight actual sends, one per source.
The pipeline comparator combines its earlier discovery, synthesis and review
runs on those same sources. Both summaries were graded blind against the source.

| Measure | Direct summary | Enrich comparator |
| --- | ---: | ---: |
| Full / partial / omitted / distorted checkpoints | 32 / 6 / 0 / 2 | 39 / 1 / 0 / 0 |
| Actual model sends | 8 | 29 |
| Median elapsed time per source | 6.508 s | 70.223 s |

Provider usage across the eight direct requests totaled 12,543 tokens. The
summaries contained 35 statements. All 67 quoted ranges matched unique
source bytes and their recorded line numbers.
Exact matches do not guarantee semantic support: in Gateway the direct summary
strengthened a recommendation and a desired benchmark timing into obligations;
its citations did not support those stronger claims. Fiction also inferred what a
person was waiting for without source support. Other partial answers lost
qualifications or details. The pipeline Summary projection did not expose
per-statement citations, so its citation sufficiency could not be scored on the
same basis.

This small synthetic set, a single direct run per source and earlier comparator
runs do not establish statistical significance or performance on longer or real
notes. Timings were observed in separate runs and include different work; the
full Enrich route produces fields beyond Summary. Token usage is available for
the direct route but is not a comparable monetary cost for both routes. The
experiment ran outside the product path; no product route was changed.

## Work log

- 2026-11-28 · Orchestrator. The owner requested a single-call direct-summary
  comparison on the same short texts. Reuse the Enrich candidate notes from the
  paired study after verifying the Python runtime. Run autonomously.

- 2026-11-28 · Orchestrator. Recorded the verified result in R-04. The source,
  both outputs, model traces and independent grading are in the research archive.
  Its SHA-256 is `96f03d1d648016cb30156ed699c67fcb887262bd0ef01e9a26886858acf74966`.
