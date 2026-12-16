---
id: T-163
title: The graph's output cap and Enrich's cut replies wait for the volume run
status: backlog
roadmap: R-07
created: 2026-12-16
updated: 2026-12-16
---

## Goal

Keep the two findings that [T-151](../done/T-151-a-cut-reply-loses-the-whole-graph.md)'s reviewers left open, each with
why it can wait and what brings it back. SPEC-104's part on cut replies (C12) names the lower cap among its rejected
options and the Enrich broker among its risks.

## Acceptance criteria

- [ ] The graph's default output cap is decided from the per-note costs of the graph's volume run: kept at 16,384 or
      lowered, with the reason.
- [ ] Each volume run's server log is counted for Enrich requests with `output_capped` true and the count is written
      here; the first such request opens its own task to hold back a cut reply and ask again, as the graph's broker does.

## Evidence

## Work log

- 2026-12-16, Orchestrator: created at the product session's word, after T-151 closed.
  - *A lower default output cap for the graph* (for example 8,192). A runaway reply would end in half the time and money.
    But the cap is in every request body, so the body pins and the broker's accepted hash change, and every note is read
    again. Why it can wait: C12 already stops a second cut with a named reason. Return trigger: the report of the graph's
    volume run (over the notes of the 100 invented files), with its per-note costs and largest replies.
  - *Enrich's broker has the same exposure* (`harness_broker.py`): a reply cut at the cap reaches the worker. Why it can
    wait: in the server log of the pipeline's volume run (100 invented files, graph off), none of 2,581 Enrich requests
    ended at the cap (`output_capped` false on all); the largest reply used 7,070 of 16,384 tokens. Return trigger: the
    first Enrich request with `output_capped` true in a volume run's log. That is then a live defect, fixed in its own
    task.
