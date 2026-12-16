---
id: T-163
title: The graph's output cap and Enrich's cut replies wait for the volume run
status: backlog
roadmap: R-07
created: 2026-12-16
updated: 2026-12-16
---

## Goal

Keep the findings that [T-151](../done/T-151-a-cut-reply-loses-the-whole-graph.md)'s reviewers left open, each with
why it can wait and what brings it back. SPEC-104's part on cut replies (C12) names the lower cap among its rejected
options and the Enrich broker among its risks.

## Acceptance criteria

- [ ] The graph's default output cap is decided from the per-note costs of the graph's volume run: kept at 16,384 or
      lowered, with the reason.
- [ ] Each volume run's server log is counted for Enrich requests with `output_capped` true and the count is written
      here; the first such request opens its own task to hold back a cut reply and ask again, as the graph's broker does.
- [ ] The graph passes that end `harness_repeat` with no cut in the pass are counted over the volume run, and the next
      step is decided from the count: leave them, or open a task to measure a sampling change against them.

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
- 2026-12-16, Orchestrator: a third finding, at the orchestrating session's word.
  - *Graph passes that loop by whole turns.* In the first press of the volume run's stage 1b (14 note runs, 37 passes, at
    the defaults: temperature 0), 8 passes ended `harness_repeat`: the agent repeated whole turns until the repeat rule
    stopped it, and the pass kept nothing. Two of the 8 came after a reply cut in the same pass, and
    [T-165](../done/T-165-after-a-cut-the-pass-keeps-the-retrys-sampling.md) reaches those (after a first cut the
    pass keeps B's sampling). The other 6 had no cut, and nothing changes for them. It is likely the same loop at
    temperature 0 as the cut replies, in another form. Why it can wait: the pass stops with a named reason, the note's
    other passes still run, and the default sampling stays A by T-147's rule, which only the owner changes. Return
    trigger: the volume run's report, with the count of `harness_repeat` passes with no cut over all its notes and the
    notes that kept nothing because of them.
